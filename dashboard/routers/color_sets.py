"""Color Sets on the web dashboard (round G3b step 4, 2026-12-23).

Owner rulings 2026-12-23: the dashboard gets all of the panel's Embed Settings with the
panel's names, limits, rules and refusal wording, and Color Sets are edited there as a
DRAFT with one Save button (the panel saves each action as it is taken). Everything the
section knows is declared once and shared with the panel:

- ``storage/settings/color_rules.py``: the limits, the words and ``plan_color_save``, which
  judges the whole draft against the state read FRESH for the save before anything is
  written, so every refusal is the panel's;
- ``storage/settings/color_store.py``: every read and write of the two Color Sets
  collections, over the raw collections ``dashboard/db.py`` hands out (this process never
  imports the bot's ``db_manager``), including ``claim_seed_and_seed``, the starter
  palettes handed out at most once per server.

The routes:

- ``GET /guilds/{id}/settings`` carries ``color_sets`` (``color_sets_answer`` below) beside
  ``config``. The server default color and the Free colors switch stay out of
  ``config.embed`` (``routers/settings.py`` ``_SECTION_EXCLUDED_KEYS``), so the Embed
  Settings save never carries them. Nothing is ever seeded inside a GET.
- ``PUT /guilds/{id}/settings/color-sets`` saves the draft: the write gate (fresh panel
  access, as the settings save), the planner's refusal (400), a role the save gives a set
  that is not one of the server's (400, failing closed), the confirmation of what cannot be
  undone (409 with the server's own words, nothing written; the page resends with
  ``confirmed: true``), then the writes in a fixed order (config, deleted sets, new sets,
  color changes as compare-and-set, assignment removals, assignment additions), the
  starter palettes when the default color was set for the first time, and one change
  history entry per write that happened, as the panel records them.
- ``POST /guilds/{id}/settings/color-sets/seed`` hands a server whose default color is set
  its starter palettes (the panel does it when Color Sets is opened); idempotent.

A write that fails midway never reaches the page as a raw error: it answers 503 with what
was applied and the state as stored now, and a retry is safe because the planner judges
the retry against that state. A race lost during the writes (another admin took a new
set's name, or changed a set's colors) answers 400 in the panel's words with the same two
additions.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from pymongo.errors import DuplicateKeyError

from dashboard import db
from dashboard._engine.discord_cache import discord_cache
from dashboard._engine.permission_save import (
    ROLE_LIST_UNREADABLE,
    ROLE_NOT_HERE,
    refuse_foreign_roles,
)
from dashboard.auth.dependencies import get_current_user
from dashboard.auth.panel_role import require_panel_access
from storage.log import get_logger

_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from Features.ce_utilities.color_normalizer import color_int_to_hex  # noqa: E402
from storage.settings import color_store  # noqa: E402
from storage.settings.color_rules import (  # noqa: E402
    CANNOT_SAVE,
    COLORS_CHANGED,
    COLORS_TEXT_MAX,
    DEFAULT_COLOR_TEXT_MAX,
    FREE_OFF_STATUS,
    FREE_ON_STATUS,
    MAX_COLORS_PER_SET,
    MIN_COLORS_PER_SET,
    SET_NAME_MAX,
    SET_NAME_MIN,
    SET_NOT_FOUND,
    SET_ROLE_PICK_MAX,
    SETUP_TEXT,
    TARGET_ROLE,
    TARGET_TIER,
    UNNAMED_SET,
    UNREADABLE_TEXT,
    ColorSaveRefused,
    missing_targets,
    name_already_used,
    plan_color_save,
)
from storage.settings.embed_rules import TIERS, plain, resolve_embed  # noqa: E402

logger = get_logger("dashboard.routers.color_sets")

router = APIRouter(tags=["settings"])

#: Where a Color Sets change is recorded in the change history: the panel's own section and
#: node key (``color_set_nodes._ColorSetsSection``: ``audit_section`` "embed_settings", node
#: ``color_tiers``), so a change made on either side reads the same in one history.
AUDIT_SECTION = "embed_settings"
AUDIT_KEY = "color_tiers"

#: The numbers the page uses, from the one declaration (the page hard-codes none).
LIMITS = {
    "max_colors_per_set": MAX_COLORS_PER_SET,
    "min_colors_per_set": MIN_COLORS_PER_SET,
    "set_name_min": SET_NAME_MIN,
    "set_name_max": SET_NAME_MAX,
    "colors_text_max": COLORS_TEXT_MAX,
    "default_color_text_max": DEFAULT_COLOR_TEXT_MAX,
    "set_role_pick_max": SET_ROLE_PICK_MAX,
}

#: What the page says when a save could not finish or a read failed (plain words, no detail
#: of the failure).
WRITE_FAILED = (
    "Some of your Color Sets changes could not be saved. What was saved is shown below; "
    "the rest of your changes are still here, so press Save Color Sets to try them again."
)
READ_FAILED = "Color Sets could not be read just now, so nothing was saved. Try again in a moment."
SAVED_NOT_READ = "Your Color Sets changes were saved, but they could not be read back. Reload the page."
SEED_FAILED = "The starter palettes could not be added just now. Try again in a moment."


def _words() -> dict:
    """The panel's texts the page shows, without their Discord marks."""
    first, _, rest = SETUP_TEXT.partition("\n")
    return {
        "setup_title": plain(first),
        "setup_body": [plain(p) for p in rest.split("\n\n") if p.strip()],
        "free_on": plain(FREE_ON_STATUS),
        "free_off": plain(FREE_OFF_STATUS),
        "colors_hint": plain(UNREADABLE_TEXT.split(". ", 1)[1]),
        "unnamed_set": UNNAMED_SET,
    }


def _hex(value: Any) -> Optional[str]:
    if isinstance(value, int) and not isinstance(value, bool):
        return color_int_to_hex(value)
    return None


def _actor(session: dict) -> tuple[Any, str]:
    """The saver as the settings save records them."""
    user_data = session.get("user_data") or {}
    actor_id = user_data.get("id") or session.get("user_id")
    actor_name = (
        user_data.get("global_name")
        or user_data.get("username")
        or str(actor_id or "unknown")
    )
    return actor_id, actor_name


# -- Reading ---------------------------------------------------------------------------------


async def _read_state(gid: str) -> dict:
    """The stored state, read fresh: the config document, its ``embed`` as the bot reads it,
    the sets (by name) and every assignment."""
    doc = await db.guild_config().find_one({"guild_id": gid})
    return {
        "doc": doc,
        "embed": resolve_embed((doc or {}).get("embed")),
        "sets": await color_store.list_color_sets(db.color_sets(), gid),
        "assignments": await color_store.list_assignments(db.color_set_assignments(), gid),
    }


async def _live_role_ids(gid: str, assignments: list[dict]) -> Optional[set[str]]:
    """The server's role ids, read only when an assignment names a role (an empty set when
    none does); None when Discord's role list could not be read."""
    if not any(a.get("target_type") == TARGET_ROLE for a in assignments):
        return set()
    roles = await discord_cache.guild_roles_raw(gid)
    if not roles:
        return None
    return {str(r["id"]) for r in roles}


def _role_missing(live: Optional[set[str]]):
    """The panel's rule for a role assignment that no longer gives anyone the set: an id
    that is not a role id, or a role gone from the server. When the role list cannot be
    read, no role is called missing (only an id that could never be a role)."""
    if live is None:
        return lambda rid: not str(rid).isdigit()
    return lambda rid: not str(rid).isdigit() or str(rid) not in live


def color_sets_payload(state: dict, live: Optional[set[str]]) -> dict:
    """The section as the page draws it, the panel's view of the same data: each set's
    tiers as its tier picker is drawn (the five tiers it holds), its roles as its role
    picker is drawn (roles still on the server) and what Remove missing would remove."""
    embed = state["embed"]
    role_missing = _role_missing(live)
    by_set: dict[str, list[dict]] = {}
    for a in state["assignments"]:
        by_set.setdefault(a.get("color_set_id", ""), []).append(a)
    sets = []
    for color_set in state["sets"]:
        mine = by_set.get(color_set["set_id"], [])
        tiers = [a["target_id"] for a in mine if a.get("target_type") == TARGET_TIER]
        role_ids = [str(a["target_id"]) for a in mine if a.get("target_type") == TARGET_ROLE]
        sets.append({
            "id": color_set["set_id"],
            "name": color_set.get("name", ""),
            "colors": [{"name": c["name"], "value": c["value"]} for c in color_set.get("colors", [])],
            "tiers": [t for t in tiers if t in TIERS],
            "roles": [rid for rid in role_ids if not role_missing(rid)],
            "missing": [{"type": kind, "id": str(target), "label": plain(label)}
                        for kind, target, label in missing_targets(mine, role_missing)],
        })
    return {
        "default_color": _hex(embed.get("default_color")),
        "free_color_access": bool(embed.get("free_color_access", False)),
        "seeded": bool((state["doc"] or {}).get("color_tiers_seeded", False)),
        "sets": sets,
        "limits": dict(LIMITS),
        "words": _words(),
    }


async def _fresh(gid: str) -> dict:
    state = await _read_state(gid)
    return color_sets_payload(state, await _live_role_ids(gid, state["assignments"]))


async def _fresh_or_none(gid: str) -> Optional[dict]:
    try:
        return await _fresh(gid)
    except Exception:
        logger.warning("Color Sets could not be read back for guild %s", gid, exc_info=True)
        return None


async def color_sets_answer(gid: str) -> Optional[dict]:
    """``color_sets`` of the settings GET: the section, or None when it could not be read
    (the rest of the settings page still loads). Never seeds."""
    return await _fresh_or_none(gid)


# -- Refusals --------------------------------------------------------------------------------


def _refusal(set_key: Optional[str], title: str, body: str, code: str, *,
             status_code: int = 400, **extra: Any) -> HTTPException:
    """The page's refusal: the set it is about (None for the section), the panel's words
    without their Discord marks, the rule."""
    return HTTPException(status_code=status_code, detail={
        "set": set_key, "title": plain(title), "body": plain(body), "code": code, **extra,
    })


async def _refuse_foreign_roles(gid: str, plan, key_by_id: dict, order: dict) -> None:
    """Every role this save gives a set must be one of the server's, failing closed when the
    role list cannot be read (the dashboard engine's ``refuse_foreign_roles``, as the Embed
    Settings save asks it), judged set by set in the draft's order so the refusal names
    the set. Together the sets ask exactly ``plan.added_roles``."""
    picks: list[tuple[Optional[str], list[str]]] = [
        (ins["key"], list(ins["roles"])) for ins in plan.set_inserts if ins["roles"]]
    by_set: dict[str, list[str]] = {}
    for set_id, target_type, target in plan.assignment_upserts:
        if target_type == TARGET_ROLE:
            by_set.setdefault(set_id, []).append(str(target))
    picks += [(key_by_id.get(set_id), roles) for set_id, roles in by_set.items()]
    picks.sort(key=lambda pick: order.get(pick[0], len(order)))
    for key, roles in picks:
        try:
            await refuse_foreign_roles(gid, [(roles, ROLE_NOT_HERE)], status_code=400)
        except HTTPException as exc:
            code = "role_list_unreadable" if exc.detail == ROLE_LIST_UNREADABLE else "role_not_here"
            raise _refusal(key, CANNOT_SAVE, str(exc.detail), code) from None


# -- Writing ---------------------------------------------------------------------------------


class _RaceLost(Exception):
    """A write found the stored state changed since the save was judged."""

    def __init__(self, refused: ColorSaveRefused):
        super().__init__(str(refused))
        self.refused = refused


async def _write_config(gid: str, doc: Optional[dict], sets: dict, now: datetime) -> None:
    """The config ``$set`` of the default color and the Free colors switch, stamped and
    written as the settings save writes the config document (an upsert that creates a
    missing document). An ``embed`` stored as something that is not an object cannot take
    a field, so it is written whole with these values."""
    if doc is not None and "embed" in doc and not isinstance(doc["embed"], dict):
        update_set: dict[str, Any] = {"embed": {path.split(".", 1)[1]: value
                                                for path, value in sets.items()}}
    else:
        update_set = dict(sets)
    update_set["updated_at"] = now
    ops: dict[str, Any] = {"$set": update_set}
    if doc is None:
        ops["$setOnInsert"] = {"guild_id": gid, "created_at": now}
    await db.guild_config().update_one({"guild_id": gid}, ops, upsert=True)


async def _write_audit(gid: str, session: dict, entries: list[tuple], now: datetime) -> None:
    """One change history entry per write that happened, in the settings save's document
    shape, under the panel's section and key for Color Sets. Never fails the save."""
    if not entries:
        return
    actor_id, actor_name = _actor(session)
    if actor_id is None:
        return
    try:
        await db.audit_log().insert_many([
            {
                "guild_id": gid,
                "actor_id": str(actor_id),
                "actor_name": str(actor_name)[:128],
                "source": "dashboard",
                "section": AUDIT_SECTION,
                "key": AUDIT_KEY,
                "old_value": old_value,
                "new_value": new_value,
                "action": action,
                "created_at": now,
            }
            for action, old_value, new_value in entries
        ])
    except Exception:
        logger.warning("Audit log write failed for guild %s", gid, exc_info=True)


async def _seed(gid: str, default_color: Optional[int]) -> int:
    return await color_store.claim_seed_and_seed(
        db.guild_config(), db.color_sets(), db.color_set_assignments(), gid, default_color)


def _config_audit(plan, stored_default: Any, stored_free: bool) -> list[tuple]:
    """The panel's entries for the config writes (``plan_color_save`` writes the same)."""
    out: list[tuple] = []
    if "embed.default_color" in plan.config_sets:
        out.append(("set", _hex(stored_default), _hex(plan.config_sets["embed.default_color"])))
    if "embed.free_color_access" in plan.config_sets:
        free = plan.config_sets["embed.free_color_access"]
        out.append(("free_colors_on" if free else "free_colors_off", stored_free, free))
    return out


@router.put("/guilds/{guild_id}/settings/color-sets")
async def save_color_sets(
    guild_id: str,
    body: Any = Body(...),
    session: dict = Depends(get_current_user),
):
    # A save asks Discord now, not the cached answer, as the settings save does (owner
    # ruling 2026-12-19).
    await require_panel_access(session, guild_id, fresh=True)
    gid = str(int(guild_id))

    sent = dict(body) if isinstance(body, dict) else body
    confirmed = sent.pop("confirmed", False) if isinstance(sent, dict) else False
    if not isinstance(confirmed, bool):
        raise _refusal(None, CANNOT_SAVE, "Confirmed can only be true or false.", "invalid")

    try:
        state = await _read_state(gid)
        live = await _live_role_ids(gid, state["assignments"])
    except Exception:
        logger.warning("Color Sets could not be read for a save in guild %s", gid, exc_info=True)
        raise HTTPException(status_code=503, detail={
            "message": READ_FAILED, "applied": [], "color_sets": None})

    embed = state["embed"]
    stored_default = embed.get("default_color")
    stored_free = bool(embed.get("free_color_access", False))
    role_targets = {str(a.get("target_id")) for a in state["assignments"]
                    if a.get("target_type") == TARGET_ROLE}
    stored = {
        "default_color": stored_default,
        "free_color_access": stored_free,
        "sets": state["sets"],
        "assignments": state["assignments"],
        "role_tier": embed.get("role_tier"),
    }
    # An unreadable role list calls no stored role missing (the GET says the same), so
    # Remove missing then removes only what can never be a role or a tier.
    planner_live = live if live is not None else role_targets
    try:
        plan = plan_color_save(stored, sent, live_role_ids=planner_live)
    except ColorSaveRefused as refused:
        raise _refusal(refused.set_key, refused.title, refused.body, refused.code) from None

    entries = [e for e in (sent.get("sets") or []) if isinstance(e, dict)]
    key_by_id = {e["id"]: e["key"] for e in entries if e.get("id")}
    entry_by_id = {e["id"]: e for e in entries if e.get("id")}
    order = {e["key"]: i for i, e in enumerate(entries)}
    by_id = {s["set_id"]: s for s in state["sets"]}

    await _refuse_foreign_roles(gid, plan, key_by_id, order)

    if plan.confirmations and not confirmed:
        # Nothing is written: the page shows these words in one dialog and sends the same
        # draft again with ``confirmed``, so what it asks is always what will be done.
        raise HTTPException(status_code=409, detail={"confirmations": plan.confirmations})

    notices = [{"tone": tone, "text": text} for tone, text in plan.notices]
    if plan.empty:
        return {"color_sets": color_sets_payload(state, live), "notices": notices}

    # Each changed set's color entries, as the panel records them (judged now, written only
    # if its color write lands).
    color_audit: dict[str, list[tuple]] = {}
    for update in plan.color_updates:
        raw = entry_by_id[update["set_id"]]
        only_colors = {"key": raw["key"], "id": raw["id"],
                       "removed": raw.get("removed"), "add_text": raw.get("add_text")}
        color_audit[update["set_id"]] = plan_color_save(
            stored, {"sets": [only_colors]}, live_role_ids=planner_live).audit

    now = datetime.now(timezone.utc)
    applied: list[str] = []
    audit: list[tuple] = []
    race: Optional[ColorSaveRefused] = None
    failed = False
    sets_coll, assignments_coll = db.color_sets(), db.color_set_assignments()
    try:
        # 1. The default color and the Free colors switch.
        if plan.config_sets:
            await _write_config(gid, state["doc"], plan.config_sets, now)
            applied.append("config")
            audit += _config_audit(plan, stored_default, stored_free)
            if plan.seed:
                # The panel stocks the starter palettes once the default color is first
                # set. A failure here is not the save's: the page asks the seed route
                # while the answer says ``seeded`` is false.
                try:
                    await _seed(gid, plan.config_sets["embed.default_color"])
                except Exception:
                    logger.warning("Seeding the starter palettes failed for guild %s", gid,
                                   exc_info=True)

        # 2. Deleted sets (each set's assignments first, then the set), before the new
        # sets, so a name a delete frees can be taken in the same save.
        for set_id in plan.set_deletes:
            if await color_store.delete_color_set(sets_coll, assignments_coll, gid, set_id):
                audit.append(("delete", by_id[set_id].get("name", ""), None))
            applied.append(key_by_id[set_id])

        # 3. New sets, each with its tiers and roles.
        for new in plan.set_inserts:
            try:
                set_id = await color_store.create_color_set(sets_coll, gid, new["name"], "",
                                                            new["colors"])
            except DuplicateKeyError:
                raise _RaceLost(ColorSaveRefused(
                    new["key"], *name_already_used(new["name"]), "name_used")) from None
            applied.append(new["key"])
            audit.append(("create", None, f"{new['name']} ({len(new['colors'])} colors)"))
            for target_type, targets in ((TARGET_TIER, new["tiers"]), (TARGET_ROLE, new["roles"])):
                for target in targets:
                    if await color_store.upsert_assignment(assignments_coll, gid, set_id,
                                                           target_type, target):
                        audit.append(("assign", None, f"{target_type}:{target}"))

        # 4. Color changes, only over the colors as they were judged.
        for update in plan.color_updates:
            key = key_by_id[update["set_id"]]
            done = await color_store.update_color_set_colors_if(
                sets_coll, gid, update["set_id"], update["colors_before"], update["colors"])
            if done is None:
                raise _RaceLost(ColorSaveRefused(key, *SET_NOT_FOUND, "set_not_found"))
            if done is False:
                raise _RaceLost(ColorSaveRefused(key, *COLORS_CHANGED, "colors_changed"))
            applied.append(key)
            audit += color_audit[update["set_id"]]

        # 5. Assignments: removals, then additions. Each is judged against what is stored,
        # so these are never listed as applied: the page re-applies them over the fresh
        # state and a retry writes only what is still missing.
        for set_id, target_type, target in plan.assignment_deletes:
            if await color_store.delete_assignment(assignments_coll, gid, set_id, target_type, target):
                audit.append(("remove", f"{target_type}:{target}", None))
        for set_id, target_type, target in plan.assignment_upserts:
            if await color_store.upsert_assignment(assignments_coll, gid, set_id, target_type, target):
                audit.append(("assign", None, f"{target_type}:{target}"))
    except _RaceLost as lost:
        race = lost.refused
    except Exception:
        logger.error("A Color Sets save failed midway for guild %s (applied: %s)", gid, applied,
                     exc_info=True)
        failed = True
    finally:
        await _write_audit(gid, session, audit, now)

    if race is not None:
        raise _refusal(race.set_key, race.title, race.body, race.code,
                       applied=applied, color_sets=await _fresh_or_none(gid))
    if failed:
        raise HTTPException(status_code=503, detail={
            "message": WRITE_FAILED, "applied": applied,
            "color_sets": await _fresh_or_none(gid)})

    fresh = await _fresh_or_none(gid)
    if fresh is None:
        # Everything was written; only the read back failed. The page reloads.
        raise HTTPException(status_code=503, detail={
            "message": SAVED_NOT_READ, "applied": applied, "color_sets": None})
    return {"color_sets": fresh, "notices": notices}


@router.post("/guilds/{guild_id}/settings/color-sets/seed")
async def seed_color_sets(guild_id: str, session: dict = Depends(get_current_user)):
    """The starter palettes for a server whose default color is set and that never had
    them (the panel hands them out when Color Sets is opened). Idempotent: the claim is
    one conditional write, so two calls at once seed once and a later call does nothing."""
    await require_panel_access(session, guild_id, fresh=True)
    gid = str(int(guild_id))
    try:
        doc = await db.guild_config().find_one({"guild_id": gid})
        default_color = resolve_embed((doc or {}).get("embed")).get("default_color")
        if doc is not None and default_color is not None and not doc.get("color_tiers_seeded"):
            await _seed(gid, default_color)
    except Exception:
        logger.warning("Seeding the starter palettes failed for guild %s", gid, exc_info=True)
        raise HTTPException(status_code=503, detail={
            "message": SEED_FAILED, "color_sets": await _fresh_or_none(gid)})
    fresh = await _fresh_or_none(gid)
    if fresh is None:
        raise HTTPException(status_code=503, detail={"message": SEED_FAILED, "color_sets": None})
    return {"color_sets": fresh}
