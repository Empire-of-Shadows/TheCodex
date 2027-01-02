"""
Guide Action Registry & Dispatcher

Named action system for guide component interactions.
All custom_ids use the "g:" prefix to avoid collisions with the greeting system ("gr:")
and the info board ("b:"). The prefix is always matched with its colon, so "g:" and
"gr:" never collide.
"""

import discord
from storage.log import get_logger
from utils.component_builders import strip_duplicate_suffix

logger = get_logger("GuideActions")

_PREFIX = "g"

# The button and dropdown actions with no target. A target stored beside one is ignored: it is
# not judged on a save and never reaches an id or an option value.
NO_TARGET_ACTIONS = frozenset({"gamertags"})


# ─────────────────────────────────────────────────────────────────────────────
# Custom ID Encoding / Decoding
# ─────────────────────────────────────────────────────────────────────────────

def encode_nav(page_id: str) -> str:
	"""Encode a page navigation into a custom_id: ``g:nav:<page_id>``."""
	return f"{_PREFIX}:nav:{page_id}"


def encode_channel(channel_id: str) -> str:
	"""Encode a channel link action: ``g:channel:<channel_id>``."""
	return f"{_PREFIX}:channel:{channel_id}"


def encode_role(role_id: str) -> str:
	"""Encode a role grant action: ``g:role:<role_id>``."""
	return f"{_PREFIX}:role:{role_id}"


def encode_house(role_id: str) -> str:
	"""Encode a join-this-house action: ``g:house:<role_id>``.

	TheHost decides and gives the role; see ``Features/house_join.py``."""
	return f"{_PREFIX}:house:{role_id}"


def encode_action(action: str) -> str:
	"""Encode a simple action: ``g:<action>``."""
	return f"{_PREFIX}:{action}"


def decode_custom_id(raw: str) -> tuple[str | None, str | None]:
	"""Decode a custom_id string into (action, target).

	Returns:
		("nav", page_id)       for g:nav:<page_id>
		("channel", channel_id) for g:channel:<channel_id>
		("role", role_id)       for g:role:<role_id>
		("house", role_id)      for g:house:<role_id>
		("gamertags", None)    for g:gamertags
		("back", None)         for g:back
		("home", None)         for g:home
		("search", None)       for g:search
		("_select", None)      for g:_select  (value carries the page_id)
		("_uselect", None)     for g:_uselect (user-defined select)
		(None, None)           if not a guide custom_id

	A repeat number added by the renderer (``g:nav:rules~2``) is ignored.
	"""
	if not raw.startswith(f"{_PREFIX}:"):
		return None, None
	rest = strip_duplicate_suffix(raw)[len(_PREFIX) + 1:]

	if rest.startswith("nav:"):
		return "nav", rest[4:]
	if rest.startswith("channel:"):
		return "channel", rest[8:]
	if rest.startswith("role:"):
		return "role", rest[5:]
	if rest.startswith("house:"):
		return "house", rest[6:]
	if rest in NO_TARGET_ACTIONS or rest in ("back", "home", "search", "_select", "_uselect"):
		return rest, None

	return None, None


def decode_select_value(value: str) -> tuple[str, str]:
	"""Decode a user-defined select option value.

	Values are encoded as ``action:target``, e.g. ``nav:page-id``, ``channel:123``, ``role:456``,
	``house:789``.

	Returns:
		(action, target) - e.g. ("nav", "page-id"), ("channel", "123456"), ("role", "789"),
		("house", "789")
	"""
	if ":" in value:
		action, target = value.split(":", 1)
	else:
		action, target = "nav", value
	# The builder emits "navigate" for page links; the dispatcher speaks "nav".
	if action == "navigate":
		action = "nav"
	return action, target


def encode_select_value(action: str, target: str) -> str:
	"""Encode an action+target into a select option value string.

	An action with no target keeps the colon (``gamertags:``): a bare word is read as a page
	id, and a guide may have a page of that name."""
	if action in NO_TARGET_ACTIONS:
		target = ""
	return f"{action}:{target}"


# Constants for well-known custom_ids
CUSTOM_ID_BACK = encode_action("back")
CUSTOM_ID_HOME = encode_action("home")
CUSTOM_ID_SEARCH = encode_action("search")
CUSTOM_ID_SELECT = encode_action("_select")
CUSTOM_ID_USELECT = encode_action("_uselect")
CUSTOM_ID_SECTIONS = encode_action("_sections")
