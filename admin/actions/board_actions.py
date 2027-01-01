"""
Info Board Actions - the Info Board panel group's View Status.

The board itself, from the upload to the channel it is posted in, is one publishing screen
(``board_content.py``).
"""

from __future__ import annotations

from typing import Any, Dict

import discord

from Features.Board.board_record import last_saved
from Features.Board.board_schema import validate_board_schema
from Features.Board.board_store import board_store
from Features.Board.board_transport import guild_poster
from storage.publishing import State, item_from_doc
from storage.settings.layout import describe, label as layout_label, readout
from storage.settings.publishing import BOARD

from ..actions.structure import info_action
from ..views.panel_engine import PanelNode

#: The publishing screen here and the builder on the dashboard, one name for both.
BUILDER_LABEL = layout_label("board_settings/board_builder")


class BoardActions:
    """Static methods for info board admin panel operations."""

    @staticmethod
    async def get_status(guild_id: int) -> Dict[str, Any]:
        """Collect board status for the admin panel. The layout described is the one members
        get, and with none published the one that waits."""
        doc = await board_store.get_document(guild_id)
        item = item_from_doc(doc, BOARD)
        board_data = item.live if item.live is not None else item.editable

        status: Dict[str, Any] = {
            "has_board": item.state is not State.EMPTY,
            "state": item.label,
            "published": item.live is not None,
            "component_count": 0,
            "response_count": 0,
            "valid": False,
            "error": None,
            "saved_at": last_saved(doc, item)[0],
        }

        if board_data:
            status["component_count"] = len(board_data.get("components", []))
            status["response_count"] = len(board_store.list_responses(board_data))
            valid, msg = validate_board_schema(board_data)
            status["valid"] = valid
            status["error"] = None if valid else msg

        return status


async def _place_line(guild: discord.Guild, published: bool) -> str:
    """Where the message is, as Discord answers now."""
    poster = guild_poster(guild)
    place = await poster.look()
    if place.here is not None and published:
        return (f"**{readout('board_settings', 'posted_in')}:** <#{place.here.channel_id}> - "
                f"[jump]({poster.link(place.here)})")
    if place.up:
        where = ", ".join(dict.fromkeys(f"<#{m.channel_id}>" for m in place.up))
        return (f"**Posted:** a message is still in {where} - remove it under **{BUILDER_LABEL}**.")
    if not published:
        return f"**Posted:** no - publish it under **{BUILDER_LABEL}**."
    if place.stored.message is not None:
        return (f"**Posted:** the stored message is gone - use **{BUILDER_LABEL}** to put it back.")
    return f"**Posted:** not yet - pick a channel under **{BUILDER_LABEL}**."


def build_board_status_node() -> PanelNode:
    """A read-only ``action`` node showing board status (via the shared info_action)."""

    async def _render(cog, guild, ctx) -> str:
        status = await BoardActions.get_status(guild.id)

        if not status["has_board"]:
            return (
                "**No board configured.**\n\n"
                f"Build one in the dashboard's **{BUILDER_LABEL}**, or upload a JSON layout "
                f"with **{BUILDER_LABEL}** above."
            )

        lines = [
            f"**Status:** {status['state']}",
            f"**Blocks:** {status['component_count']}",
            f"**Private responses:** {status['response_count']}",
        ]

        if status["valid"]:
            lines.append("**Layout:** valid")
        else:
            lines.append(f"**Layout:** invalid - {status['error']}")

        lines.append(await _place_line(guild, status["published"]))

        if status["saved_at"]:
            lines.append(f"**{readout('board_settings', 'last_saved')}:** "
                         f"<t:{status['saved_at']}:R>")

        return "\n".join(lines)

    return info_action(
        "board_status",
        label=layout_label("board_settings/board_status"),
        render=_render,
        description=describe("board_settings/board_status"),
    )
