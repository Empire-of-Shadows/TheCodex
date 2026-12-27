"""The Embed Settings switch (``embed.enabled``): one rule and one message for all of it.

Owner ruling 2026-12-26: off covers everything. While it is off ``/embed create``,
``/embed edit``, ``/embed colors``, ``/embed features`` and Clone Embed are refused, for
admins too, and so is every later step of a screen opened while it was on (the builder's
presses and forms, the clone picker). Only closing such a screen still works. Nothing
stored is touched: drafts, edit rights, settings and posted embeds stay as they are.
"""

from __future__ import annotations

from typing import Optional

import discord
from discord import app_commands

from admin.setup_notice import send_setup_notice
from storage.settings.config_manager import get_config

#: What every refusal says once an admin switched embeds off (an expected refusal, so no
#: support line).
EMBEDS_SWITCHED_OFF_NOTICE = (
    "Embed creation is switched off on this server. An admin can switch it back on "
    "in /admin panel -> Embed Settings."
)

SWITCHED_OFF = "switched_off"
NOT_SET_UP = "not_set_up"


class EmbedsOff(app_commands.CheckFailure):
    """An embed command run while the switch is off. ``state`` says which answer it gets."""

    def __init__(self, state: str):
        super().__init__(f"Embeds are off on this server ({state}).")
        self.state = state


async def embeds_off_state(guild_id: int) -> Optional[str]:
    """None while embeds are on; else ``SWITCHED_OFF`` or ``NOT_SET_UP``.

    Tiers mapped but off means an admin used the switch: that is a choice, not missing
    setup, so the setup notice (which points at Role Tier Mapping) would be untrue.

    Raises when the settings could not be read: ``get_config`` then answers the defaults
    (off, no tiers), which would tell a server with embeds on that they are off. The
    caller's error handler says something went wrong, and nothing goes past the switch.
    """
    config = await get_config(guild_id)
    if getattr(config, "_load_failed", False):
        raise RuntimeError("the server's settings could not be read")
    if config.embed.get("enabled", False):
        return None
    return SWITCHED_OFF if config.embed.get("role_tier") else NOT_SET_UP


async def embeds_off_notice(guild_id: int) -> Optional[str]:
    """What a screen that is already open says while embeds are off, or None while on.

    Always the switched-off message: the screen could only be opened while embeds were on,
    so somebody switched them off since, whether or not a tier is mapped.
    """
    return EMBEDS_SWITCHED_OFF_NOTICE if await embeds_off_state(guild_id) else None


async def answer_embeds_off(interaction: discord.Interaction, state: str) -> None:
    """Answer an embed command run while embeds are off, privately."""
    if state == SWITCHED_OFF:
        await interaction.response.send_message(EMBEDS_SWITCHED_OFF_NOTICE, ephemeral=True)
        return
    await send_setup_notice(
        interaction,
        what="embed creation",
        path="Embed Settings -> Role Tier Mapping",
        detail=(
            "Embeds unlock once at least one role is mapped to a tier, "
            "which is what decides who can build embeds and how long "
            "their descriptions can be."
        ),
    )
