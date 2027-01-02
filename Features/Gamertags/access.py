"""The questions every Gamertags answer asks first: is the feature on, and may this be stored."""
from __future__ import annotations

from typing import Any

import discord

from admin.setup_notice import send_setup_notice
from storage.settings.config_manager import get_config
from storage.settings.gamertag_rules import ROLE_SETTINGS
from storage.settings.layout import label

FEATURE_KEY = "gamertags"
FEATURE_NAME = label(FEATURE_KEY)

SWITCHED_OFF_TEXT = (
    f"{FEATURE_NAME} are switched off in this server. The ones members saved are kept. An admin "
    f"can switch them back on in `/admin panel` -> **{FEATURE_NAME}**."
)

#: Said for a pause and for a choice that could not be read alike, so it claims neither.
PAUSED_TEXT = (
    "That was not saved. Either you paused all data collection, or your choice could not be "
    "checked just now. `/privacy` shows your choice. You can still see, post and remove your "
    "gamertags, and share them with fewer people."
)

#: The same two reasons for somebody who only wanted to start: nothing was typed yet.
PAUSED_ADD_TEXT = (
    "You cannot add gamertags right now. Either you paused all data collection, or your choice "
    "could not be checked just now. `/privacy` shows your choice."
)


async def gamertag_settings(guild_id: Any) -> dict:
    """The server's Gamertags settings. Raises when they could not be read: the config then
    answers its defaults, and "switched off" would be a guess told as a fact."""
    config = await get_config(int(guild_id))
    if getattr(config, "_load_failed", False):
        raise RuntimeError("the server's settings could not be read")
    return config.gamertags


async def switched_on(guild_id: Any) -> bool:
    return bool((await gamertag_settings(guild_id)).get("enabled", False))


async def answer_switched_off(interaction: discord.Interaction, settings: dict) -> None:
    """Answer a command run while the feature is off. A platform role that is set means an
    admin has used the feature and switched it off; without one it reads as never set up."""
    if any(settings.get(name) for name in ROLE_SETTINGS):
        await send_private(interaction, SWITCHED_OFF_TEXT)
        return
    await send_setup_notice(
        interaction, what="gamertags", path=FEATURE_NAME,
        detail="Members can save and share their gamertags here once it is switched on.")


async def storing_paused(client: Any, user_id: Any, guild_id: Any) -> bool:
    """Whether nothing new about the member may be stored: "Pause all data collection",
    everywhere or in this server, or a choice nobody could read."""
    prefs = getattr(client, "privacy_prefs", None)
    if prefs is None:
        return True
    return bool(await prefs.is_globally_opted_out(str(user_id), guild_id=str(guild_id)))


async def send_private(interaction: discord.Interaction, text: str) -> None:
    none = discord.AllowedMentions.none()
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True, allowed_mentions=none)
    else:
        await interaction.response.send_message(text, ephemeral=True, allowed_mentions=none)
