"""Admin panel actions for the bot's artwork (bot-owned, not vendored).

One setting today: Holiday Artwork, the per-server switch for the holiday versions of the
bot's pictures. The dates and the stored key live in ``utils/holiday_art.py``; this module
only adapts them to the panel's list-of-strings option contract.
"""

from __future__ import annotations

from utils.holiday_art import holiday_art_enabled, set_holiday_art_enabled


class ArtworkActions:
    """Static async methods the Holiday Artwork panel entry is bound to."""

    @staticmethod
    async def get_holiday_art_as_list(guild_id: int) -> list:
        return ["true" if await holiday_art_enabled(guild_id) else "false"]

    @staticmethod
    async def set_holiday_art_from_list(guild_id: int, values: list) -> bool:
        enabled = values[0] == "true" if values else True
        return await set_holiday_art_enabled(guild_id, enabled)
