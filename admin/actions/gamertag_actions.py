"""Gamertags settings for the admin panel: the feature's switch, and the platform roles' check."""

from storage.settings.config_manager import get_config, get_guild_config_manager
from storage.settings.gamertag_rules import EVERYONE_ROLE_REFUSED


class GamertagActions:
    @staticmethod
    async def get_enabled(guild_id: int) -> bool:
        return bool((await get_config(guild_id)).gamertags.get("enabled", False))

    @staticmethod
    async def set_enabled(guild_id: int, enabled: bool) -> bool:
        manager = await get_guild_config_manager()
        config = await manager.get_config(guild_id)
        config.gamertags["enabled"] = enabled
        return await manager.save_config(config)


async def refuse_everyone_role(guild, values) -> str | None:
    """A platform role's ``value_validator``. The bot only reads these roles, so nothing else
    about them is checked: not its own role's place, not what the role may do."""
    return EVERYONE_ROLE_REFUSED if str(guild.id) in {str(v) for v in values or ()} else None
