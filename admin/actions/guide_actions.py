"""
Guide Admin Actions

Business logic for guide configuration in the admin panel.
"""

from storage.settings.config_manager import get_guild_config_manager, get_config


class GuideActions:
	"""The guide's settings. Its content is drafted and published on its own screen
	(``published_content.py``)."""

	@staticmethod
	async def get_guide_channel_as_list(guild_id: int) -> list:
		config = await get_config(guild_id)
		ch = config.guide.get("channel_id")
		return [str(ch)] if ch else []

	@staticmethod
	async def set_guide_channel(guild_id: int, channel_id: int) -> bool:
		manager = await get_guild_config_manager()
		return await manager.set_channel(guild_id, "guide", channel_id)

	@staticmethod
	async def clear_guide_channel(guild_id: int) -> bool:
		manager = await get_guild_config_manager()
		return await manager.set_channel(guild_id, "guide", None)
