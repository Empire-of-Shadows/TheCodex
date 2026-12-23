"""Admin panel actions for the Suggestions Admin Channel (bot-owned, not vendored).

The Admin Channel (``server.admin_channel_id``) is where the bot sends the staff copy of
each new suggestion (``Features/suggestion/suggest.py``); unset, no copy is sent. It was a
dashboard-only setting until round G2 (2026-12-23, owner ruling "every setting on both
sides"), when the panel's Suggestions page got its picker.

Clear stores None through the config manager's channel helper rather than removing the
key, because the bot reads ``config.server["admin_channel_id"]`` directly.
"""

from __future__ import annotations

from storage.settings.config_manager import get_config, get_guild_config_manager


class AdminChannelActions:
    """Static async methods the Admin Channel panel picker is bound to."""

    @staticmethod
    async def get_admin_channel_as_list(guild_id: int) -> list:
        config = await get_config(guild_id)
        cid = config.server.get("admin_channel_id")
        return [str(cid)] if cid else []

    @staticmethod
    async def set_admin_channel(guild_id: int, channel_id) -> bool:
        manager = await get_guild_config_manager()
        return await manager.set_channel(guild_id, "admin", channel_id)

    @staticmethod
    async def set_admin_channel_from_list(guild_id: int, values: list) -> bool:
        return await AdminChannelActions.set_admin_channel(guild_id, int(values[0]))

    @staticmethod
    async def clear_admin_channel(guild_id: int) -> bool:
        return await AdminChannelActions.set_admin_channel(guild_id, None)
