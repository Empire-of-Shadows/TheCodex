"""Audit Log read endpoint - admin-only.

The bot writes audit entries to Settings.AuditLog via the engine AuditLog service
on every successful admin-driven config mutation. This router exposes those
entries to admins (admin tier only; mods are excluded).

The panel and the dashboard store one setting under different section and key pairs. Every
entry is named here, when it is read, from the settings layout both sides share
(``storage/settings/layout.py`` through the dashboard engine's ``ChangeHistory``, round J3,
2026-12-25, owner ruling 2026-12-23): the stored entries never change, and one the layout
does not know keeps its stored section and key.
"""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from dashboard import db
from dashboard._engine.history import ChangeHistory, json_safe
from dashboard.auth.dependencies import get_current_user
from dashboard.auth.panel_role import require_panel_access
from storage.log import get_logger
from storage.settings.layout import LAYOUT

logger = get_logger("dashboard.routers.audit_log")

router = APIRouter(tags=["audit_log"])

# The AuditLog TTL is declared bot side in storage/settings/collections.py (index
# `created_at_ttl`, expireAfterSeconds=31536000). It is mirrored here as whole days
# so the dashboard can state how long history is kept without importing the bot's
# collection registry, which builds db_manager at import time.
AUDIT_RETENTION_SECONDS = 31_536_000
AUDIT_RETENTION_DAYS = AUDIT_RETENTION_SECONDS // 86_400

#: What the history calls each entry. "discord" is no settings feature: the roles and
#: channels made with a settings picker's Create button (``routers/discord_objects.py``).
HISTORY = ChangeHistory(LAYOUT, sections={"discord": "Roles and channels created"})


def _serialize(doc: dict) -> dict:
    """One entry as the page reads it: named from the layout, with ids as text (the panel's
    pickers store them as integers, which a browser would round)."""
    out: dict[str, Any] = {}
    for k, v in doc.items():
        if k == "_id":
            continue
        if isinstance(v, datetime):
            out[k] = v.isoformat()
        elif k in ("guild_id", "actor_id") and isinstance(v, int):
            out[k] = str(v)
        else:
            out[k] = json_safe(v)
    return {**out, **HISTORY.name(doc.get("section"), doc.get("key"))}


@router.get("/guilds/{guild_id}/audit-log")
async def list_audit_log(
    guild_id: str,
    limit: int = Query(50, ge=1, le=200),
    before: str | None = Query(None, description="ISO timestamp cursor"),
    feature: str | None = Query(None, description="A key of the answer's features"),
    session: dict = Depends(get_current_user),
):
    role = await require_panel_access(session, guild_id)
    if role != "admin":
        raise HTTPException(status_code=403, detail="Change History is admin-only")

    try:
        # Validate as a snowflake; the collection is string-keyed (migration m8).
        gid = str(int(guild_id))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid guild_id")

    query: dict = {"guild_id": gid}
    if before:
        try:
            query["created_at"] = {"$lt": datetime.fromisoformat(before)}
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid 'before' timestamp")
    if feature:
        # Every change of that feature, whichever side made it. guild_id and created_at
        # stay the index's (guild_created_desc); this is tested on the rows it finds.
        query.update(HISTORY.filter(feature))

    cursor = (
        db.audit_log()
        .find(query)
        .sort("created_at", -1)
        .limit(limit + 1)
    )
    docs = [doc async for doc in cursor]
    has_more = len(docs) > limit
    docs = docs[:limit]
    next_cursor = (
        docs[-1]["created_at"].isoformat()
        if has_more and docs and isinstance(docs[-1].get("created_at"), datetime)
        else None
    )
    return {
        "entries": [_serialize(d) for d in docs],
        "next_cursor": next_cursor,
        "features": HISTORY.features(),
    }


@router.get("/guilds/{guild_id}/audit-log/summary")
async def audit_log_summary(
    guild_id: str,
    session: dict = Depends(get_current_user),
):
    """Totals behind the change history, for the summary tile above the table.

    Same gate as the listing route above - admin tier only. One aggregation, so
    the tile costs a single round trip: how many entries are held, where they came
    from, which settings feature they touched, how many distinct people are
    represented, and the oldest entry still kept.
    """
    role = await require_panel_access(session, guild_id)
    if role != "admin":
        raise HTTPException(status_code=403, detail="Change History is admin-only")

    try:
        # Validate as a snowflake; the collection is string-keyed (migration m8).
        gid = str(int(guild_id))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid guild_id")

    cursor = await db.audit_log().aggregate([
        {"$match": {"guild_id": gid}},
        {
            "$facet": {
                "total": [{"$count": "n"}],
                "by_source": [{"$group": {"_id": "$source", "n": {"$sum": 1}}}],
                "by_pair": [{"$group": {
                    "_id": {"section": "$section", "key": "$key"}, "n": {"$sum": 1}}}],
                "actors": [{"$group": {"_id": "$actor_id"}}, {"$count": "n"}],
                "oldest": [{"$group": {"_id": None, "at": {"$min": "$created_at"}}}],
            }
        },
    ])
    rows = [doc async for doc in cursor]
    # $facet emits one document even when nothing matched (every sub-pipeline just
    # returns an empty array), so this is a guard rather than an expected branch -
    # a guild with no entries still has to answer 0, not 500.
    facets: dict[str, Any] = rows[0] if rows else {}

    def _counts(facet: str) -> dict[str, int]:
        # An entry written without that field groups under None. It is still a
        # real change, so it is counted under "unknown" rather than dropped.
        out: dict[str, int] = {}
        for row in facets.get(facet) or []:
            out[str(row.get("_id") or "unknown")] = int(row.get("n") or 0)
        return out

    total_rows = facets.get("total") or []
    actor_rows = facets.get("actors") or []
    oldest_rows = facets.get("oldest") or []
    oldest_at = oldest_rows[0].get("at") if oldest_rows else None

    return {
        "total": int(total_rows[0].get("n") or 0) if total_rows else 0,
        "by_source": _counts("by_source"),
        # One row per feature, the layout's order; a change the layout does not know is
        # counted under its stored section.
        "by_feature": HISTORY.counts(
            {**(row.get("_id") or {}), "n": row.get("n")} for row in facets.get("by_pair") or []),
        "distinct_actors": int(actor_rows[0].get("n") or 0) if actor_rows else 0,
        "oldest_at": oldest_at.isoformat() if isinstance(oldest_at, datetime) else None,
        "retention_days": AUDIT_RETENTION_DAYS,
    }
