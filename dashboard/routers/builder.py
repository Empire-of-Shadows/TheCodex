"""Builder API routes - GET/PUT guide, greeting & board data per guild."""

import os
import sys
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from dashboard import db
from dashboard._engine.permission_save import permission_values, resolve_sections
from dashboard._engine.permissions import (
    LOCKED_MESSAGE,
    clear_absent_target_incidents,
    dashboard_facts,
    detail_for,
    permission_problem_detail,
    refusal_message,
)
from dashboard.auth.panel_role import require_guild_admin, require_guild_admin_for_write
from dashboard.routers.discord_objects import _actor
from storage.log import get_logger

# Make project-root feature modules importable (Features.* lives above dashboard/).
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from Features.Guide.guide_schema import (  # noqa: E402
    normalize_pages,
    validate_guide_schema,
)
from Features.Guide.starter_guide import load_starter_guide  # noqa: E402
from Features.NewMembers.greeting_schema import validate_greeting_schema  # noqa: E402
from Features.Board.board_schema import validate_board_schema  # noqa: E402
from storage.permissions import Problem, Verdict, active_locks  # noqa: E402
from storage.settings.config_manager import DEFAULT_CONFIG  # noqa: E402
from storage.settings.permissions import MANIFEST  # noqa: E402
from storage.settings.role_buttons import judge_role_buttons, role_targets  # noqa: E402

logger = get_logger("dashboard.routers.builder")

router = APIRouter(tags=["builder"])


# ── Locked while the feature is off (round E2, 2026-12-22) ───────────────────
#
# Owner rule "to edit a feature's settings, that feature needs to be on first", as the
# panel's Greeting Message Builder and Guide uploads are locked since round E1: the
# greeting builder saves nothing while New Members Processing is off, the guide builder
# nothing while the Guide is off. The words are the manifest ``SettingsLock``'s (the same
# lock the settings page and the panel draw), the refusal the engine's "Setting Locked"
# 422 detail; each GET answers the lock line (``locked``, None when unlocked) so the
# builder page is disabled under it. The Info Board has no switch and is never locked.
_GREETING_SWITCH = "new_members.enabled"
_GUIDE_SWITCH = "guide.enabled"


async def builder_lock_text(guild_id: str, switch: str) -> str | None:
    """The lock line of ``switch``'s ``SettingsLock`` while that switch is off as stored
    (resolved as the settings save resolves it: the defaults, then the stored document),
    else None."""
    gid = str(int(guild_id))
    doc = await db.guild_config().find_one({"guild_id": gid})
    values = permission_values(MANIFEST, resolve_sections(MANIFEST, doc or {}, defaults=DEFAULT_CONFIG))
    for lock in active_locks(MANIFEST, values):
        if lock.switch == switch:
            return lock.message(bold=False)
    return None


async def _refuse_while_locked(guild_id: str, switch: str, setting: str | None) -> None:
    """422 "Setting Locked" in the lock's words while ``switch`` is off: nothing to grant,
    so nothing is read from Discord."""
    text = await builder_lock_text(guild_id, switch)
    if text is None:
        return
    verdict = Verdict(problems=(Problem(text, (), "setting", False, "", setting),))
    raise HTTPException(status_code=422, detail=permission_problem_detail(
        verdict, guild_id=str(int(guild_id)), client_id=None, self_role_perms=None,
        message=LOCKED_MESSAGE,
    ))


# ── Role buttons: the bot must be able to give the role (2026-12-21) ─────────
#
# The rule itself (which roles are judged, against what, failing closed) is
# ``storage/settings/role_buttons.py`` ``judge_role_buttons``, which the panel's Guide
# Builder and Board Builder uploads ask too since 2026-12-26. Here its refusal is the
# engine's 422 detail, with a Grant permissions link when the bot lacks Manage Roles
# server-wide. A save that went through closes the incidents of the role buttons it no
# longer has (B12, the engine's ``clear_absent_target_incidents``), as the panel's page
# does when drawn.


async def _stored_content(guild_id: str, feature_key: str) -> Any:
    """The stored guide, board or greeting content (``{}`` when there is none). Raises when
    it cannot be read."""
    gid = str(int(guild_id))
    if feature_key == "guide":
        doc = await db.guide_content().find_one({"guild_id": gid})
        return (doc or {}).get("guide_data") or {}
    if feature_key == "board":
        doc = await db.board_content().find_one({"guild_id": gid, "board_id": _DEFAULT_BOARD_ID})
        return (doc or {}).get("board_data") or {}
    if feature_key == "greeting":
        doc = await db.guild_config().find_one({"guild_id": gid})
        return ((doc or {}).get("new_members") or {}).get("greeting_components") or {}
    return {}


# ── Change history (owner ruling 2026-12-29) ─────────────────────────────────
#
# A save that changed something leaves one entry under the pair the panel's upload of the
# same content stores, so Change History names both alike. Like the panel's (a file name),
# the entry says that it changed and never holds the content, which can be large.
HISTORY_PAIRS = {
    "guide": ("guide_settings", "guide_upload"),
    "greeting": ("new_members", "nm_greeting_builder"),
    "board": ("board_settings", "board_builder"),
}
HISTORY_VALUE = "Saved in the dashboard builder"


async def _differs_from_stored(guild_id: str, feature_key: str, data: Any) -> bool:
    """Whether ``data`` differs from what is stored, read before the write. Content that
    cannot be read counts as different: an entry too many beats a change nobody sees."""
    try:
        return await _stored_content(guild_id, feature_key) != data
    except Exception as exc:
        logger.warning("Stored %s unreadable before a save (%s)", feature_key, type(exc).__name__)
        return True


async def _record_save(guild_id: str, session: dict, feature_key: str) -> None:
    """One change history entry for a builder save that went through, in the settings
    save's document shape. Never fails the save."""
    actor_id, actor_name = _actor(session)
    if actor_id is None:
        return
    section, key = HISTORY_PAIRS[feature_key]
    try:
        await db.audit_log().insert_one({
            "guild_id": str(int(guild_id)),
            "actor_id": actor_id,
            "actor_name": actor_name,
            "source": "dashboard",
            "section": section,
            "key": key,
            "old_value": None,
            "new_value": HISTORY_VALUE,
            "action": "set",
            "created_at": datetime.now(timezone.utc),
        })
    except Exception as exc:
        logger.warning("Audit log write failed for guild %s (%s)", guild_id, type(exc).__name__)


async def present_role_targets(guild_id: str, feature_key: str) -> set[str] | None:
    """The roles the stored guide (``guide``) or board (``board``) hands out, for the
    incidents route's ``present_targets`` (B12): a target's incident whose role is on no
    button any more is left out of the answer. None for any other feature, and when the
    content cannot be read (nothing is left out then)."""
    if feature_key not in ("guide", "board"):
        return None
    try:
        return role_targets(await _stored_content(guild_id, feature_key))
    except Exception as exc:
        logger.warning("Stored %s unreadable for the incidents route (%s)",
                       feature_key, type(exc).__name__)
        return None


async def _refuse_unusable_role_buttons(guild_id: str, feature_key: str, data: Any) -> None:
    """422 with the engine's detail when the bot could not give a role button's role
    (``feature_key`` is ``guide`` or ``board``); every problem of the layout at once.
    Judged by ``judge_role_buttons``, as the panel's upload is."""
    gid = str(int(guild_id))
    facts = None

    async def _facts():
        nonlocal facts
        facts = await dashboard_facts(gid, need_channels=False)
        return facts

    verdict = await judge_role_buttons(
        feature_key, data, read_stored=lambda: _stored_content(guild_id, feature_key), read_facts=_facts,
    )
    if not verdict.ok:
        raise HTTPException(status_code=422, detail=await detail_for(
            verdict, gid, facts=facts, message=refusal_message(MANIFEST, verdict)))


async def _clear_dropped_role_buttons(guild_id: str, feature_key: str, data: Any) -> None:
    """After a save that went through: close the incidents of the role buttons the saved
    content no longer has (B12). Never fails the save."""
    await clear_absent_target_incidents(
        MANIFEST, str(int(guild_id)), feature_key, role_targets(data),
        incidents_collection=db.permission_incidents,
    )

# Boards are keyed by (guild_id, board_id). One board per guild today; the key
# leaves room for more without a storage change.
_DEFAULT_BOARD_ID = "main"


class GuidePutBody(BaseModel):
    guide_data: dict = Field(..., description="Guide payload (pages, components)")


class GreetingPutBody(BaseModel):
    greeting_data: dict = Field(..., description="Greeting payload (components, accent_color)")


class BoardPutBody(BaseModel):
    board_data: dict = Field(..., description="Board payload (components, responses, accent_color)")


# ── Guide ─────────────────────────────────────────────────────────────────


@router.get("/guilds/{guild_id}/guide")
async def get_guide(guild_id: str, _session: dict = Depends(require_guild_admin)):
    """Fetch guide data for a guild, and the lock line while the Guide is off.

    A server with no guide of its own gets the starter guide the bot serves its members
    (``starter`` True, owner ruling 2026-12-26). Nothing is stored here: the bot saves it
    when a member first opens the guide, the builder when the admin presses Save."""
    doc = await db.guide_content().find_one({"guild_id": str(int(guild_id))})
    locked = await builder_lock_text(guild_id, _GUIDE_SWITCH)
    guide_data = (doc or {}).get("guide_data")
    if guide_data is None:
        return {"guide_data": load_starter_guide(), "starter": True, "locked": locked}
    return {"guide_data": guide_data, "starter": False, "locked": locked}


@router.put("/guilds/{guild_id}/guide")
async def put_guide(
    guild_id: str,
    body: GuidePutBody,
    session: dict = Depends(require_guild_admin_for_write),
):
    """Validate and save guide data for a guild (refused while the Guide is off)."""
    await _refuse_while_locked(guild_id, _GUIDE_SWITCH, None)
    guide_data = normalize_pages(body.guide_data)
    ok, error = validate_guide_schema(guide_data)
    if not ok:
        raise HTTPException(status_code=422, detail=error)
    await _refuse_unusable_role_buttons(guild_id, "guide", guide_data)

    user_id = int(session["user_data"]["id"])
    changed = await _differs_from_stored(guild_id, "guide", guide_data)
    logger.info("Saving guide for guild %s by user %s", guild_id, user_id)
    await db.guide_content().update_one(
        {"guild_id": str(int(guild_id))},
        {"$set": {
            "guild_id": str(int(guild_id)),
            "guide_data": guide_data,
            "updated_at": datetime.now(timezone.utc),
            "updated_by": str(user_id),
        }},
        upsert=True,
    )
    if changed:
        await _record_save(guild_id, session, "guide")
    await _clear_dropped_role_buttons(guild_id, "guide", guide_data)
    return {"ok": True, "guide_data": guide_data}


# ── Greeting ──────────────────────────────────────────────────────────────


@router.get("/guilds/{guild_id}/greeting")
async def get_greeting(guild_id: str, _session: dict = Depends(require_guild_admin)):
    """Fetch greeting components from GuildConfig, and the lock line while New Members
    Processing is off."""
    doc = await db.guild_config().find_one({"guild_id": str(int(guild_id))})
    locked = await builder_lock_text(guild_id, _GREETING_SWITCH)
    if doc is None:
        return {"greeting_data": None, "locked": locked}
    new_members = doc.get("new_members", {})
    components = new_members.get("greeting_components")
    return {"greeting_data": components, "locked": locked}


@router.put("/guilds/{guild_id}/greeting")
async def put_greeting(
    guild_id: str,
    body: GreetingPutBody,
    session: dict = Depends(require_guild_admin_for_write),
):
    """Validate and save greeting components for a guild (refused while New Members
    Processing is off)."""
    await _refuse_while_locked(guild_id, _GREETING_SWITCH, "new_members.greeting_components")
    greeting_data = body.greeting_data
    ok, error = validate_greeting_schema(greeting_data)
    if not ok:
        raise HTTPException(status_code=422, detail=error)

    user_id = int(session["user_data"]["id"])
    changed = await _differs_from_stored(guild_id, "greeting", greeting_data)
    logger.info("Saving greeting for guild %s by user %s", guild_id, user_id)
    # upsert + guild_id in $set so the save still lands if the config doc was
    # never seeded (or was removed by guild-data cleanup) - matches put_guide.
    await db.guild_config().update_one(
        {"guild_id": str(int(guild_id))},
        {"$set": {
            "guild_id": str(int(guild_id)),
            "new_members.greeting_components": greeting_data,
            "updated_at": datetime.now(timezone.utc),
        }},
        upsert=True,
    )
    if changed:
        await _record_save(guild_id, session, "greeting")
    return {"ok": True}


# ── Info Board ────────────────────────────────────────────────────────────


@router.get("/guilds/{guild_id}/board")
async def get_board(guild_id: str, _session: dict = Depends(require_guild_admin)):
    """Fetch board data for a guild, plus where it is currently posted."""
    doc = await db.board_content().find_one(
        {"guild_id": str(int(guild_id)), "board_id": _DEFAULT_BOARD_ID}
    )
    if doc is None:
        return {"board_data": None, "posted": None}
    return {
        "board_data": doc.get("board_data"),
        # Read-only context for the builder: it can say where the board lives,
        # but posting and moving stay in the admin panel
        # (/admin panel -> Info Board -> Post / Update Board).
        "posted": {
            "channel_id": doc.get("channel_id"),
            "message_id": doc.get("message_id"),
        } if doc.get("message_id") else None,
    }


@router.put("/guilds/{guild_id}/board")
async def put_board(
    guild_id: str,
    body: BoardPutBody,
    session: dict = Depends(require_guild_admin_for_write),
):
    """Validate and save board data for a guild.

    Deliberately does not touch channel_id / message_id: editing the layout must
    not lose track of where the board is already posted. The saved layout goes
    live when someone uses the admin panel's Info Board -> Post / Update Board
    screen.
    """
    board_data = body.board_data
    ok, error = validate_board_schema(board_data)
    if not ok:
        raise HTTPException(status_code=422, detail=error)
    await _refuse_unusable_role_buttons(guild_id, "board", board_data)

    user_id = int(session["user_data"]["id"])
    changed = await _differs_from_stored(guild_id, "board", board_data)
    logger.info("Saving board for guild %s by user %s", guild_id, user_id)
    await db.board_content().update_one(
        {"guild_id": str(int(guild_id)), "board_id": _DEFAULT_BOARD_ID},
        {"$set": {
            "guild_id": str(int(guild_id)),
            "board_id": _DEFAULT_BOARD_ID,
            "board_data": board_data,
            "updated_at": datetime.now(timezone.utc),
            "updated_by": str(user_id),
        }},
        upsert=True,
    )
    if changed:
        await _record_save(guild_id, session, "board")
    await _clear_dropped_role_buttons(guild_id, "board", board_data)
    return {"ok": True}
