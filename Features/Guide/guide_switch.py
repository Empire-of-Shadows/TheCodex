"""The Guide switch (``guide.enabled``): one rule and one message for every way in.

Owner ruling 2026-12-29: off covers everything, as the Embed Settings switch does. The
mention stays silent (``guide_mention.py``), a greeting's Open Guide button answers with
the notice below, and the next click on a guide that is still open closes it, so nothing
in it (a role button included) works while the guide is off.
"""

from storage.settings.config_manager import get_config

#: An expected refusal, so no support line.
GUIDE_SWITCHED_OFF_NOTICE = "The server guide is switched off right now."


async def guide_is_off(guild_id: int) -> bool:
	"""True while the server's guide is switched off (a missing key is off).

	Raises when the settings could not be read: ``get_config`` then answers the defaults
	(off), which would tell a server with its guide on that it is off. The caller's error
	handler says something went wrong, and nothing goes past the switch.
	"""
	config = await get_config(guild_id)
	if getattr(config, "_load_failed", False):
		raise RuntimeError("the server's settings could not be read")
	return not config.guide.get("enabled", False)
