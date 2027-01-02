"""Builder API routes: the guide, the greeting and the info board (draft, publish, recall,
restore, clear).

The routes are the dashboard engine's (``_engine/publishing_routes.py``) over the same
declaration the bot and the panel use (``storage/settings/publishing.py``), with the panel's
checks (``admin/actions/published_content.py``, ``board_content.py``): ``GET /guilds/{id}/guide``
(or ``greeting`` or ``board``), ``PUT .../draft``, ``POST .../publish | recall | restore | clear``.
The board is also posted: ``POST .../board/step/board_message_update`` and
``.../board_message_remove`` put its message right without changing what is published.
"""

import os
import sys
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter

from dashboard import db
from dashboard._engine.permissions import (
    clear_absent_target_incidents,
    dashboard_facts,
    detail_for,
    refusal_message,
)
from dashboard._engine.publishing_routes import (
    DRAFT,
    STEP_DONE,
    Outcome,
    OwnItems,
    OwnStep,
    PublishedItem,
    add_publishing_routes,
)
from dashboard.auth.panel_role import require_guild_admin, require_guild_admin_for_write
from dashboard.routers.discord_objects import _actor
from dashboard.services.board_discord import dashboard_poster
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
from Features.Board import board_steps  # noqa: E402
from Features.Board.board_posting import Result  # noqa: E402
from Features.Board.board_schema import validate_board_schema  # noqa: E402
from storage.publishing import Action, Item  # noqa: E402
from storage.settings.config_manager import greeting_is_on  # noqa: E402
from storage.settings.layout import label  # noqa: E402
from storage.settings.permissions import MANIFEST  # noqa: E402
from storage.settings.publishing import (  # noqa: E402
    BOARD,
    GREETING,
    GUIDE,
    board_also,
    board_key,
    document_key,
    greeting_also,
    guide_also,
)
from storage.settings.role_buttons import judge_role_buttons, role_targets  # noqa: E402

logger = get_logger("dashboard.routers.builder")

router = APIRouter(tags=["builder"])


# ── Role buttons: the bot must be able to give the role (2026-12-21) ─────────
#
# The rule itself (which roles are judged, against what, failing closed) is
# ``storage/settings/role_buttons.py`` ``judge_role_buttons``, which the panel's Guide
# Builder and Board Builder ask too. Here its refusal is the engine's 422 detail, with a Grant
# permissions link when the bot lacks Manage Roles server-wide. The guide and the board are judged
# against the published copy when they go live (Publish, Restore); on a draft the same check only
# advises. Once what
# members get has changed, the incidents of the role buttons it no longer has are closed (B12,
# the engine's ``clear_absent_target_incidents``), as the panel's page does when drawn.


async def _stored_content(guild_id: str, feature_key: str) -> Any:
    """What members get: the published guide or board (``{}`` when there is none).
    Raises when it cannot be read."""
    gid = str(int(guild_id))
    if feature_key == "guide":
        doc = await db.guide_content().find_one({"guild_id": gid})
        return (doc or {}).get("guide_data") or {}
    if feature_key == "board":
        doc = await db.board_content().find_one(board_key(gid))
        return (doc or {}).get("board_data") or {}
    return {}


# ── Change history (owner ruling 2026-12-29) ─────────────────────────────────
#
# Each step that changed something leaves one entry under the pair the panel stores for the same
# content, so Change History names both alike, with the panel's action and words ("publish",
# "Published"). None ever holds the content, which can be large.
HISTORY_PAIRS = {
    "guide": ("guide_settings", "guide_upload"),
    "greeting": ("new_members", "nm_greeting_builder"),
    "board": ("board_settings", "board_builder"),
}


async def _record_step(session: dict, guild_id: str, feature_key: str, action: str,
                       words: str) -> None:
    """One change history entry for a step that went through, in the settings save's document
    shape. Never fails the step."""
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
            "new_value": words,
            "action": action,
            "created_at": datetime.now(timezone.utc),
        })
    except Exception as exc:
        logger.warning("Audit log write failed for guild %s (%s)", guild_id, type(exc).__name__)


async def present_role_targets(guild_id: str, feature_key: str) -> set[str] | None:
    """The roles the published guide (``guide``) or board (``board``) hands out, for the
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


async def _role_button_refusal(guild_id: str, feature_key: str, data: Any,
                               read_stored: Callable[[], Awaitable[Any]]) -> dict | None:
    """The engine's 422 detail when the bot could not give a role button's role (``feature_key``
    is ``guide`` or ``board``), every problem of the layout at once, else None. Judged by
    ``judge_role_buttons``, as the panel's upload is: only the buttons ``read_stored`` lacks."""
    gid = str(int(guild_id))
    facts = None

    async def _facts():
        nonlocal facts
        facts = await dashboard_facts(gid, need_channels=False)
        return facts

    verdict = await judge_role_buttons(
        feature_key, data, read_stored=read_stored, read_facts=_facts)
    if verdict.ok:
        return None
    return await detail_for(verdict, gid, facts=facts, message=refusal_message(MANIFEST, verdict))


async def _clear_dropped_role_buttons(guild_id: str, feature_key: str, data: Any) -> None:
    """Once what members get is ``data``: close the incidents of the role buttons it no longer
    has (B12). Never fails the step before it."""
    await clear_absent_target_incidents(
        MANIFEST, str(int(guild_id)), feature_key, role_targets(data),
        incidents_collection=db.permission_incidents,
    )


# ── The three builders: drafted, published and recalled (2026-12-31) ─────────
#
# None is locked while New Members Processing is off (owner ruling 2026-12-30: preparing
# content is not locked, and Recall and Clear always work).


def _recorder(feature_key: str) -> Callable[..., Awaitable[None]]:
    async def record(session: dict, guild_id: str, step: str, words: str) -> None:
        await _record_step(session, guild_id, feature_key, step, words)
    return record


async def _guide_may_go_live(guild_id: str, content: Any, item: Item) -> dict | None:
    async def published() -> Any:
        return item.live or {}
    return await _role_button_refusal(guild_id, "guide", content, published)


async def _after_guide(guild_id: str, step: str, item: Item) -> None:
    """The bot sees the guide's new edit stamp by itself. A draft changes nothing members get."""
    if step != DRAFT:
        await _clear_dropped_role_buttons(guild_id, "guide", item.live or {})


async def _greeting_note(guild_id: str) -> str | None:
    """Why a published greeting is not sent, by the bot's own rule (``greeting_is_on``)."""
    doc = await db.guild_config().find_one({"guild_id": str(int(guild_id))}, {"new_members": 1})
    new_members = (doc or {}).get("new_members") or {}
    if not new_members.get("enabled"):
        return ("New Members Processing is off, so a published greeting is not sent. You can still "
                "prepare one here.")
    if not greeting_is_on(new_members):
        return (f"No {label('new_members/nm_greeting_channel')} is set, so a published greeting is "
                "not sent.")
    return None


GUIDE_ITEM = PublishedItem(
    name="the server guide",
    path="guide",
    spec=GUIDE,
    collection=lambda: db.guide_content(),
    key=document_key,
    also=guide_also,
    record=_recorder("guide"),
    normalize=normalize_pages,
    schema_validator=validate_guide_schema,
    go_live_check=_guide_may_go_live,
    starter=load_starter_guide,
    after=_after_guide,
)

#: No role check: no greeting button gives a role of this bot's (as on the panel).
GREETING_ITEM = PublishedItem(
    name="the greeting",
    path="greeting",
    spec=GREETING,
    collection=lambda: db.guild_config(),
    key=document_key,
    also=greeting_also,
    record=_recorder("greeting"),
    schema_validator=validate_greeting_schema,
    page_note=_greeting_note,
)


# ── Info Board: published, and posted ────────────────────────────────────────
#
# ``Features/Board/board_steps.py`` holds the words and the rules, ``board_posting.py`` what is done
# on Discord; the panel's screen (``admin/actions/board_content.py``) is the other reader of both.


def _outcome(result: Result) -> Outcome:
    return Outcome(result.title, result.text, ok=result.ok, unexpected=result.unexpected)


async def _board_roles(guild_id: str, content: Any, item: Item, *, pick: str | None) -> dict | None:
    async def published() -> Any:
        return item.live or {}
    return await _role_button_refusal(guild_id, "board", content, published)


async def _board_may_go_live(guild_id: str, content: Any, item: Item, *,
                             pick: str | None) -> dict | str | None:
    refused = await _board_roles(guild_id, content, item, pick=pick)
    if refused is not None:
        return refused
    return await board_steps.refusal_to_go_live(dashboard_poster(guild_id), content, pick)


async def _board_may_leave(guild_id: str, action: Action, item: Item, *, pick: str | None) -> str | None:
    return await board_steps.refusal_to_leave(dashboard_poster(guild_id), action)


async def _after_board(guild_id: str, step: str, item: Item, *, pick: str | None) -> Outcome | None:
    if step == DRAFT:
        return None
    await _clear_dropped_role_buttons(guild_id, "board", item.live or {})
    result = await board_steps.follow(dashboard_poster(guild_id), Action(step), STEP_DONE[step], pick)
    return None if result is None else _outcome(result)


async def _board_items(guild_id: str, item: Item, pick: str | None) -> OwnItems:
    screen = await board_steps.screen(dashboard_poster(guild_id), item, pick)
    return OwnItems(screen.text, screen.members_see, screen.placeholder, tuple(
        OwnStep(button.key, button.label, danger=button.key == board_steps.REMOVE_STEP)
        for button in screen.buttons), attention=screen.attention)


async def _show_board(guild_id: str, item: Item, pick: str | None) -> Outcome:
    return _outcome(await dashboard_poster(guild_id).show(pick))


async def _take_board_down(guild_id: str, item: Item, pick: str | None) -> Outcome:
    return _outcome(await dashboard_poster(guild_id).take_down())


BOARD_ITEM = PublishedItem(
    name="the info board",
    path="board",
    spec=BOARD,
    collection=lambda: db.board_content(),
    key=board_key,
    also=board_also,
    record=_recorder("board"),
    schema_validator=validate_board_schema,
    go_live_check=_board_may_go_live,
    draft_advice=_board_roles,
    leave_check=_board_may_leave,
    after=_after_board,
    own_items=_board_items,
    own_steps={board_steps.UPDATE_STEP: _show_board, board_steps.REMOVE_STEP: _take_board_down},
)

for _item in (GUIDE_ITEM, GREETING_ITEM, BOARD_ITEM):
    add_publishing_routes(router, _item, guild_admin=require_guild_admin,
                          guild_admin_for_write=require_guild_admin_for_write)
