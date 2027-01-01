"""The Info Board as the panel's publishing screen takes it (2026-12-31).

Unlike the guide and the greeting a published board also has to be posted. The screen writes the
state first and asks ``Features/Board/board_posting.py`` to put the message right afterwards; the
buttons here repeat that part, because it can fail, or never run, on its own. The words and the
rules are ``Features/Board/board_steps.py``'s, which the dashboard draws and runs too.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

import discord

from Features.Board import board_steps as steps
from Features.Board.board_posting import Result
from Features.Board.board_schema import validate_board_schema
from Features.Board.board_store import board_documents
from Features.Board.board_transport import guild_poster
from storage.error_text import describe_error
from storage.log import get_logger
from storage.publishing import Action, Item
from storage.settings.publishing import BOARD, board_also, board_key
from storage.settings.role_buttons import role_targets

from ..publishing_flow import DRAFT, STEP_DONE, Outcome, OwnItems, OwnStep, PublishedContent
from .role_button_uploads import role_button_live_check

logger = get_logger("BoardActions")


def _picked(pick: tuple) -> Optional[str]:
    return str(pick[0]) if pick else None


def _outcome(result: Result) -> Outcome:
    return Outcome(result.title, result.text, ok=result.ok, unexpected=result.unexpected)


# -- the steps that repeat the posting ---------------------------------------------------


async def _show(interaction, guild: discord.Guild, item: Item, pick: tuple) -> Outcome:
    return _outcome(await guild_poster(guild).show(_picked(pick)))


async def _take_down(interaction, guild: discord.Guild, item: Item, pick: tuple) -> Outcome:
    return _outcome(await guild_poster(guild).take_down())


# -- what the screen shows ---------------------------------------------------------------


def _button(button: steps.Button) -> OwnStep:
    if button.key == steps.REMOVE_STEP:
        return OwnStep(button.key, button.label, _take_down, style=discord.ButtonStyle.danger, shows=False)
    return OwnStep(button.key, button.label, _show)


async def _own_items(guild: discord.Guild, item: Item, pick: tuple) -> OwnItems:
    picked = _picked(pick)
    screen = await steps.screen(guild_poster(guild), item, picked)
    picker = None if screen.placeholder is None else _picker(screen.placeholder, picked)
    return OwnItems(screen.text, screen.members_see, picker, tuple(map(_button, screen.buttons)))


def _picker(placeholder: str, picked: Optional[str]) -> discord.ui.ChannelSelect:
    chosen = [] if picked is None else [discord.SelectDefaultValue(
        id=int(picked), type=discord.SelectDefaultValueType.channel)]
    return discord.ui.ChannelSelect(
        placeholder=placeholder, min_values=1, max_values=1, default_values=chosen,
        channel_types=[discord.ChannelType.text, discord.ChannelType.news])


# -- the checks and what follows a step --------------------------------------------------


_check_roles = role_button_live_check("board")


async def _advise(interaction, guild: discord.Guild, content: Any, item: Item, pick: tuple):
    return await _check_roles(interaction, guild, content, item)


async def _may_go_live(interaction, guild: discord.Guild, content: Any, item: Item, pick: tuple):
    roles = await _check_roles(interaction, guild, content, item)
    if roles[0] is not True:
        return roles
    refusal = await steps.refusal_to_go_live(guild_poster(guild), content, _picked(pick))
    return None if refusal is None else (False, refusal)


async def _may_leave(interaction, guild: discord.Guild, action: Action, item: Item, pick: tuple):
    refusal = await steps.refusal_to_leave(guild_poster(guild), action)
    return None if refusal is None else (False, refusal)


async def _after(guild: discord.Guild, step: str, item: Item, pick: tuple) -> Optional[Outcome]:
    if step == DRAFT:
        return None
    await _close_incidents(guild, item)
    result = await steps.follow(guild_poster(guild), Action(step), STEP_DONE[step], _picked(pick))
    return None if result is None else _outcome(result)


async def _close_incidents(guild: discord.Guild, item: Item) -> None:
    """The permission incidents of role buttons the published board no longer has. A failure is
    logged only: the message must still follow the state."""
    # Lazy: the store's module builds its client on import.
    from storage.settings.incidents import get_incidents

    try:
        await get_incidents().clear_targets_except(guild.id, "board", role_targets(item.live or {}))
    except Exception as exc:
        logger.warning(f"Could not close board incidents of guild {guild.id} ({describe_error(exc)})")


def board_content(template_data: Callable[[], tuple]) -> PublishedContent:
    return PublishedContent(
        name="the info board",
        file_name="board",
        spec=BOARD,
        collection=board_documents,
        key=board_key,
        also=board_also,
        schema_validator=validate_board_schema,
        go_live_check=_may_go_live,
        upload_advice=_advise,
        leave_check=_may_leave,
        template_data=template_data,
        after=_after,
        own_items=_own_items,
    )
