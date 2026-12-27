"""User-scoped data API: the logged-in user's privacy toggles, export and delete."""

import json
import re
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from dashboard.auth.dependencies import get_current_user
from dashboard.services import user_data

router = APIRouter(tags=["user-data"])


def _resolve_scope(session: dict, guild_id: str | None) -> int | None:
    """Validate an optional guild_id against session membership. Returns int or None."""
    if not guild_id:
        return None
    try:
        gid = int(guild_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid guild_id")
    member = any(str(g.get("id")) == str(guild_id) for g in session.get("guilds", []))
    if not member:
        raise HTTPException(
            status_code=404,
            detail="You are not a member of this guild (or session is stale).",
        )
    return gid


@router.get("/user/data/guilds", summary="Guilds where the user has Codex data")
async def user_data_guilds(session: dict = Depends(get_current_user)):
    """Guilds where the user has Codex data, for the privacy scope picker."""
    user_id = int(session["user_data"]["id"])
    ids = await user_data.distinct_guild_ids(user_id)
    name_map = {str(g["id"]): g for g in session.get("guilds", [])}
    return [
        {
            "id": gid,
            "name": name_map.get(gid, {}).get("name"),
            "icon": name_map.get(gid, {}).get("icon"),
        }
        for gid in ids
    ]


# ── Privacy preferences ──────────────────────────────────────────────────────


#: A Discord snowflake as text: ASCII digits only (``str.isdigit`` also accepts other
#: scripts' digits, which no guild id contains).
_SNOWFLAKE = re.compile(r"[0-9]{1,20}")


def _privacy_payload(session: dict, choices: dict) -> dict:
    """The GET/PUT answer: account-wide toggles plus one entry per server with its own.

    Server names come from the session's guild list (no Discord call); a server the
    user is no longer in reports a null name and the page shows the id.
    """
    names = {str(g.get("id")): g.get("name") for g in session.get("guilds", [])}
    servers = [
        {"id": gid, "name": names.get(gid), "features": flags}
        for gid, flags in choices["guilds"].items()
    ]
    servers.sort(key=lambda s: (s["name"] is None, (s["name"] or "").casefold(), s["id"]))
    return {"features": choices["features"], "servers": servers}


def _toggle_changes(raw: Any, where: str) -> dict[str, bool]:
    """One map of toggle changes: known toggle names only, true/false values only."""
    if not isinstance(raw, dict):
        raise HTTPException(status_code=400, detail=f"{where} must be an object of toggles.")
    for name, value in raw.items():
        if name not in user_data.PRIVACY_FEATURES:
            raise HTTPException(status_code=400, detail=f"Unknown privacy toggle: {name}")
        if not isinstance(value, bool):
            raise HTTPException(status_code=400, detail=f"{name} must be true or false.")
    return dict(raw)


@router.get("/user/privacy", summary="The logged-in user's data-collection opt-outs")
async def get_privacy(session: dict = Depends(get_current_user)):
    """Read the user's opt-out toggles.

    ``features`` holds the account-wide toggles; ``servers`` lists each server the
    user set toggles for with ``/privacy`` in Discord (``id``, ``name``,
    ``features``). Every toggle defaults to false when the user has never saved a
    preference, so a first visit returns all five as false and no servers rather
    than 404ing.
    """
    user_id = int(session["user_data"]["id"])
    return _privacy_payload(session, await user_data.get_privacy_choices(user_id))


@router.put("/user/privacy", summary="Save the logged-in user's data-collection opt-outs")
async def put_privacy(
    body: Any = Body(None),
    session: dict = Depends(get_current_user),
):
    """Save the toggles the user changed and return everything as stored afterwards.

    The body names only what changed: ``{"features": {toggle: bool}, "servers":
    {guild id: {toggle: bool}}}``, either part optional, at least one toggle in all.
    Each toggle is written as its own key, so a change made with ``/privacy`` in
    Discord while the page was open is kept. Anything else is a 400: an unknown field
    or toggle, a value that is not true/false, a guild id that is not digits, or a
    server the user is neither in (per the session) nor already has toggles for.
    The user is always the session's; nothing in the body can name another.

    Forward-only: a toggle stops Codex collecting new data (account-wide, or in that
    one server) and never deletes anything already stored. Use DELETE /user/data
    for erasure.
    """
    user_id = int(session["user_data"]["id"])
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Send the changed toggles as an object.")
    unknown = sorted(set(body) - {"features", "servers"})
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown field: {unknown[0]}")
    features = _toggle_changes(body.get("features", {}), "features")
    raw_servers = body.get("servers", {})
    if not isinstance(raw_servers, dict):
        raise HTTPException(status_code=400, detail="servers must be an object keyed by server id.")
    servers: dict[str, dict[str, bool]] = {}
    if raw_servers:
        member_of = {str(g.get("id")) for g in session.get("guilds", [])}
        # A server already holding toggles stays editable after the user left it, so a
        # choice made there can still be turned off; it only ever touches their own.
        stored = set((await user_data.get_privacy_choices(user_id))["guilds"])
        for gid, raw in raw_servers.items():
            if not _SNOWFLAKE.fullmatch(gid):
                raise HTTPException(status_code=400, detail="Invalid server id.")
            if gid not in member_of and gid not in stored:
                raise HTTPException(
                    status_code=400,
                    detail="You are not a member of that server (or your session is out of date).",
                )
            servers[gid] = _toggle_changes(raw, f"servers.{gid}")
    if not features and not any(servers.values()):
        raise HTTPException(status_code=400, detail="Nothing to save.")
    servers = {gid: changes for gid, changes in servers.items() if changes}
    choices = await user_data.set_privacy(user_id, features, servers)
    return _privacy_payload(session, choices)


# ── Export / delete ──────────────────────────────────────────────────────────


@router.get("/user/data/export", summary="Download everything Codex stores about the user")
async def export_data(
    guild_id: str | None = Query(None),
    session: dict = Depends(get_current_user),
):
    """Download the user's Codex data as a JSON attachment, optionally one guild only.

    Includes their WYR leaderboard row, individual WYR votes, question submissions,
    WYR notification preferences, the bank questions they submitted, their
    suggestions with the votes and queued notifications attached to them, their
    account-wide suggestion stats (full export only), their boost record and boost
    event history, their member snapshot rows, their whitelist entries, the admin
    audit entries where they were the actor, their new-account DM limit records,
    their open ``/embed edit`` rights, their unposted embed builder drafts, their
    join and leave records, their open guide sessions, and their own privacy
    preferences.

    Whitelist entries, audit entries and privacy preferences are read-only
    inclusions: they appear here but are never removed by the delete route.
    """
    user_id = int(session["user_data"]["id"])
    gid = _resolve_scope(session, guild_id)
    payload = await user_data.export_all(user_id, gid)
    body = json.dumps(payload, indent=2, default=str).encode("utf-8")

    suffix = f"-guild-{gid}" if gid is not None else ""
    filename = f"the-codex-data-{user_id}{suffix}.json"
    return StreamingResponse(
        iter([body]),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class DeleteRequest(BaseModel):
    confirm: bool = False
    guild_id: str | None = None


@router.delete("/user/data", summary="Erase the user's Codex data")
async def delete_data(
    body: DeleteRequest,
    session: dict = Depends(get_current_user),
):
    """Erase the user's Codex data, optionally in one guild only.

    Must be confirmed by sending ``{confirm: true}``.

    Removes their WYR leaderboard row, WYR votes, question submissions and
    notification preferences, their suggestions with the votes and queued
    notifications attached to them, their suggestion stats (full erasure only),
    their boost record and boost event history, their member snapshot rows, their
    new-account DM limit records, their ``/embed edit`` rights, their unposted
    embed builder drafts, their join and leave records and their open guide
    sessions. Bank questions they submitted stay - they are the server's content now - but
    the submitter attribution is stripped from them.

    Kept on purpose: whitelist entries (a staff moderation record), admin audit
    entries, the privacy preferences themselves (an erasure must not switch data
    collection back on), and anonymous suggestions, which store no user id at all.

    The returned counts are per collection; ``wyr_questions_unattributed`` counts
    questions kept with the attribution removed, not questions deleted.
    """
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Delete must be confirmed by sending {confirm: true}.",
        )
    user_id = int(session["user_data"]["id"])
    gid = _resolve_scope(session, body.guild_id)
    deleted = await user_data.delete_all(user_id, gid)
    return {
        "user_id": str(user_id),
        "guild_id": str(gid) if gid is not None else None,
        "deleted": deleted,
    }
