"""
Guide JSON Schema Validator

Validates the page-tree structure for the guide system.
Delegates component validation to the shared component_validators module.
Guide-specific button actions: "navigate", "channel", "role", "house" with "target",
and "gamertags" without one.

Error messages use human-readable paths:
  Page "Getting Started" -> Action Row #1 -> Button "Click Here" - target is required for navigate buttons.
"""

import json
import re
from typing import Any, Dict, List, Set, Tuple

from Features.Guide.guide_actions import (
	NO_TARGET_ACTIONS,
	encode_channel,
	encode_house,
	encode_nav,
	encode_role,
	encode_select_value,
)
from Features.NewMembers.joining_responses import joining_responses
from utils.component_builders import DUPLICATE_ID_ROOM
from utils.component_validators import (
	MAX_MESSAGE_COMPONENTS,
	MAX_MESSAGE_TEXT,
	is_integer,
	measure_components,
	trunc_label,
	validate_accent_color,
	validate_components_list,
)
from utils.safe_content import check_no_dangerous_content

# Discord caps a custom_id and a select option value at 100 characters. A button
# id also keeps room for the number the renderer adds to a repeat ("~2").
_MAX_BUTTON_ID = 100 - DUPLICATE_ID_ROOM
_MAX_OPTION_VALUE = 100
_BUTTON_ENCODERS = {
	"navigate": encode_nav, "channel": encode_channel, "role": encode_role, "house": encode_house,
}

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9\-]*$")
_MAX_LABEL = 100
_MAX_DESCRIPTION = 100
_MAX_DEPTH = 5  # levels of pages, the top level included; TODO: make configurable via guild config (config.guide["max_depth"])
# What one dropdown lists. The Home page lists the other top-level pages in one
# (guide_renderer._build_children_select), so a guide reaches Home plus that many.
_MAX_MENU_PAGES = 25
_MAX_TOP_PAGES = 1 + _MAX_MENU_PAGES
# The largest order either way: the last whole number a browser holds exactly, well inside
# the 64 bits the database takes.
_MAX_ORDER = 2 ** 53 - 1
_VALID_BUTTON_STYLES = {"primary", "secondary", "success", "danger", "link"}
_VALID_GUIDE_ACTIONS = {"navigate", "channel", "role", "house"} | NO_TARGET_ACTIONS

# Hard ceiling on the serialized payload. Per-field limits bound a well-formed
# guide; this stops megabytes of junk in unrecognised keys from being stored
# verbatim. Guides nest deeper than greeting layouts, so the cap is larger.
_MAX_GUIDE_BYTES = 256 * 1024
_ALLOWED_TOP_LEVEL = {"accent_color", "pages"}

# The most characters each placeholder of guide_renderer._build_placeholders can become: a
# mention of a 20-digit id, Discord's name limits, the largest counts, the longest greeting.
_LONGEST_MENTION = "<@" + "9" * 20 + ">"
_PLACEHOLDER_LENGTHS = {
	"{member}": len(_LONGEST_MENTION),
	"{member_name}": 32,
	"{member_count}": 8,
	"{guild_name}": 100,
	"{voice_active}": 3,
	"{random_greeting}": max(
		len(text.replace("{member.mention}", _LONGEST_MENTION)) for text in joining_responses),
}


def validate_guide_schema(data: Any) -> Tuple[bool, str]:
	"""Validate a complete guide JSON config.

	Judged as it will be stored, with the ids and orders normalize_pages adds, so the answer
	is the same before and after that step. ``data`` itself is not changed.

	Returns (True, "") on success or (False, human-readable error) on first failure.
	"""
	if not isinstance(data, dict):
		return False, "Top-level value must be a JSON object."
	data = normalize_pages(_with_own_pages(data))

	try:
		size = len(json.dumps(data, default=str))
	except (TypeError, ValueError):
		return False, "Payload is not JSON-serializable."
	if size > _MAX_GUIDE_BYTES:
		return False, f"Guide payload is too large ({size} bytes; max {_MAX_GUIDE_BYTES})."

	unknown = set(data) - _ALLOWED_TOP_LEVEL
	if unknown:
		return False, f"Unknown top-level field(s): {', '.join(sorted(unknown))}."

	# Optional accent_color
	if "accent_color" in data:
		ok, msg = validate_accent_color(data["accent_color"])
		if not ok:
			return False, msg

	# Required pages
	if "pages" not in data:
		return False, "Missing required field: \"pages\"."
	pages = data["pages"]
	if not isinstance(pages, list) or len(pages) == 0:
		return False, "\"pages\" must be a non-empty array."
	if len(pages) > _MAX_TOP_PAGES:
		return False, (
			f"\"pages\" has {len(pages)} top-level pages; max is {_MAX_TOP_PAGES} (the Home page and "
			f"the {_MAX_MENU_PAGES} its dropdown lists). Move some inside another page."
		)

	# Collect all page IDs for uniqueness check and navigate target validation
	all_ids: Set[str] = set()
	navigate_targets: List[str] = []

	ok, msg = _validate_pages(pages, "", all_ids, navigate_targets, depth=0)
	if not ok:
		return False, msg

	# Validate navigate targets exist
	for target in navigate_targets:
		if target not in all_ids:
			return False, f"Navigate action targets page \"{target}\" which does not exist."

	# Every page, with the navigation the bot adds, must fit in one Discord message.
	home = _home_index(pages)
	for i, page in enumerate(pages):
		ok, msg = _validate_page_size(
			page, i, "", ["Guide"], is_root=i == home, has_sections=len(pages) > 1)
		if not ok:
			return False, msg

	# Content-safety scan runs last so structural errors keep their specific messages.
	ok, msg = check_no_dangerous_content(data, check_numbers=True)
	if not ok:
		return False, msg

	return True, ""


def slugify(label: str) -> str:
	"""Convert a label to a URL-safe slug for use as a page ID."""
	slug = label.lower().strip()
	slug = re.sub(r"[^a-z0-9\s\-]", "", slug)
	slug = re.sub(r"[\s\-]+", "-", slug)
	slug = slug.strip("-")
	return slug or "page"


def normalize_pages(data: Dict[str, Any]) -> Dict[str, Any]:
	"""Auto-generate missing page IDs from labels and set default orders.

	Runs before the validator on a save, so what is no page list, label or id is left as it
	is for the validator to refuse."""
	if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
		return data

	_auto_id_pages(data["pages"], set())
	return data


def _with_own_pages(data: Dict[str, Any]) -> Dict[str, Any]:
	"""``data`` with every page object copied, the only thing normalize_pages writes to. A loop,
	so a guide nested however deep reaches the check that refuses it."""
	data = dict(data)
	todo = [(data, "pages")]
	while todo:
		holder, key = todo.pop()
		if isinstance(holder.get(key), list):
			holder[key] = [dict(page) if isinstance(page, dict) else page for page in holder[key]]
			todo.extend((page, "children") for page in holder[key] if isinstance(page, dict))
	return data


def _auto_id_pages(pages: list, seen_ids: set, counter: list = None):
	"""Recursively assign IDs to pages that don't have one."""
	if counter is None:
		counter = [0]
	for i, page in enumerate(pages):
		if not isinstance(page, dict):
			continue
		if "id" not in page:
			label = page.get("label", "page")
			base_slug = slugify(label if isinstance(label, str) else "page")
			slug = base_slug
			while slug in seen_ids:
				counter[0] += 1
				slug = f"{base_slug}-{counter[0]}"
			page["id"] = slug
		if isinstance(page["id"], str):
			seen_ids.add(page["id"])
		if "order" not in page:
			page["order"] = i + 1
		if "children" in page and isinstance(page["children"], list):
			_auto_id_pages(page["children"], seen_ids, counter)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _page_label(page: Any, idx: int) -> str:
	"""Build a human-readable label for a page."""
	if isinstance(page, dict):
		label = page.get("label")
		if isinstance(label, str) and label:
			return f'Page "{trunc_label(label)}"'
	return f"Page #{idx + 1}"


# ─────────────────────────────────────────────────────────────────────────────
# Page size - what guide_renderer.render_page sends for a page
# ─────────────────────────────────────────────────────────────────────────────

def _home_index(pages: list) -> int:
	"""Which top-level page is Home: the lowest order, a page without one numbered by its
	place as normalize_pages does (GuideManager._home_page_id picks it after that)."""
	def order(i: int) -> int:
		value = pages[i].get("order", i + 1)
		return 999 if value is None else value
	return min(range(len(pages)), key=order)


def _text_length(text: str) -> int:
	"""The most characters a page's text can have once its placeholders are filled in."""
	return len(text) + sum(
		text.count(token) * max(0, longest - len(token))
		for token, longest in _PLACEHOLDER_LENGTHS.items()
	)


def _measure_page(page: dict, trail: List[str], is_root: bool, has_sections: bool) -> Tuple[int, int]:
	"""(components, characters of text) of the message a page is sent as, the navigation
	included. ``trail`` is the breadcrumb, from "Guide" to this page."""
	content = page.get("content")
	if content and "components" in content:
		count, chars = measure_components(content["components"], _text_length)
	else:
		# The name and description stand in for a page with no content.
		desc = page.get("description")
		count, chars = 1, len(f"## {page['label']}" + (f"\n{desc}" if desc else ""))
	if page.get("children"):
		count += 2  # the dropdown of child pages and its row
	if is_root and has_sections:
		count += 2  # "Jump to a section..." and its row
	count += 1  # the breadcrumb
	chars += len("-# " + " › ".join(trail))
	count += 2 if is_root else 4  # the navigation row: Search, and Back and Home off the Home page
	return count, chars


def _validate_page_size(
	page: dict, idx: int, prefix: str, trail: List[str],
	is_root: bool = False, has_sections: bool = False,
) -> Tuple[bool, str]:
	"""Refuse a page Discord would not take as one message, and the pages inside it."""
	page_name = _page_label(page, idx)
	prefix = f"{prefix} -> {page_name}" if prefix else page_name
	trail = trail + [page["label"]]
	count, chars = _measure_page(page, trail, is_root, has_sections)
	if count > MAX_MESSAGE_COMPONENTS:
		return False, (
			f"{prefix} - makes a message of {count} components with the guide's navigation; max is "
			f"{MAX_MESSAGE_COMPONENTS}. Move some of it to another page."
		)
	if chars > MAX_MESSAGE_TEXT:
		return False, (
			f"{prefix} - makes a message of up to {chars} characters with the breadcrumb trail and "
			f"placeholders filled in; max is {MAX_MESSAGE_TEXT}. Move some of its text to another page."
		)
	for i, child in enumerate(page.get("children") or []):
		ok, msg = _validate_page_size(child, i, prefix, trail)
		if not ok:
			return False, msg
	return True, ""


# ─────────────────────────────────────────────────────────────────────────────
# Page tree validation
# ─────────────────────────────────────────────────────────────────────────────

def _validate_pages(
	pages: list,
	prefix: str,
	all_ids: Set[str],
	navigate_targets: List[str],
	depth: int,
) -> Tuple[bool, str]:
	if pages and depth >= _MAX_DEPTH:
		ctx = prefix or "Pages"
		return False, f"{ctx} - page nesting exceeds maximum depth of {_MAX_DEPTH}."

	for i, page in enumerate(pages):
		page_name = _page_label(page, i)
		page_prefix = f"{prefix} -> {page_name}" if prefix else page_name
		ok, msg = _validate_page(page, page_prefix, all_ids, navigate_targets, depth)
		if not ok:
			return False, msg

	return True, ""


def _validate_page(
	page: Any,
	prefix: str,
	all_ids: Set[str],
	navigate_targets: List[str],
	depth: int,
) -> Tuple[bool, str]:
	if not isinstance(page, dict):
		return False, f"{prefix} - must be an object."

	# label (required)
	label = page.get("label")
	if not isinstance(label, str) or not label:
		return False, f"{prefix} - label must be a non-empty string."
	if len(label) > _MAX_LABEL:
		return False, f"{prefix} - label exceeds {_MAX_LABEL} characters."

	# id (optional, auto-generated)
	page_id = page.get("id")
	if page_id is not None:
		if not isinstance(page_id, str) or not page_id:
			return False, f"{prefix} - id must be a non-empty string."
		if len(page_id) > 100:
			return False, f"{prefix} - id exceeds 100 characters."
		if page_id in all_ids:
			return False, f"{prefix} - id \"{page_id}\" is duplicated. Page IDs must be unique."
		all_ids.add(page_id)
	else:
		# Only a null gets here (normalize_pages names a page with no id). Generate and register
		generated = slugify(label)
		base = generated
		counter = 0
		while generated in all_ids:
			counter += 1
			generated = f"{base}-{counter}"
		all_ids.add(generated)

	# description (optional)
	desc = page.get("description")
	if desc is not None:
		if not isinstance(desc, str):
			return False, f"{prefix} - description must be a string."
		if len(desc) > _MAX_DESCRIPTION:
			return False, f"{prefix} - description exceeds {_MAX_DESCRIPTION} characters."

	# icon (optional)
	icon = page.get("icon")
	if icon is not None and not isinstance(icon, str):
		return False, f"{prefix} - icon must be a string."

	# order (optional)
	order = page.get("order")
	if order is not None:
		if not is_integer(order):
			return False, f"{prefix} - order must be an integer."
		if abs(order) > _MAX_ORDER:
			return False, f"{prefix} - order must be between -{_MAX_ORDER} and {_MAX_ORDER}."

	# content (optional)
	content = page.get("content")
	if content is not None:
		if not isinstance(content, dict):
			return False, f"{prefix} - content must be an object."
		# A null is refused too, as on the dashboard: the renderer cannot draw it.
		if "components" in content:
			ok, msg = validate_components_list(
				content["components"],
				action_validator=lambda comp, pfx: _validate_guide_button(comp, pfx, navigate_targets),
				select_validator=lambda comp, pfx: _validate_guide_select(comp, pfx, navigate_targets),
			)
			if not ok:
				return False, f"{prefix} -> {msg}"

	# children (optional)
	children = page.get("children")
	if children is not None:
		if not isinstance(children, list):
			return False, f"{prefix} - children must be an array."
		if len(children) > _MAX_MENU_PAGES:
			return False, f"{prefix} - children has {len(children)} items; max is {_MAX_MENU_PAGES}."
		ok, msg = _validate_pages(children, prefix, all_ids, navigate_targets, depth + 1)
		if not ok:
			return False, msg

	# Must have content or children (or both)
	if content is None and children is None:
		return False, f"{prefix} - must have \"content\", \"children\", or both."

	return True, ""


# ─────────────────────────────────────────────────────────────────────────────
# Guide-specific action validators
# ─────────────────────────────────────────────────────────────────────────────

def _validate_id_target(action: Any, target: str, prefix: str) -> Tuple[bool, str]:
	"""A ``channel``, ``role`` or ``house`` target is a Discord id, digits only, as on the
	info board. A ``navigate`` target is a page id, checked against the pages."""
	if action != "navigate" and not (target.isascii() and target.isdigit()):
		return False, f"{prefix} - target for the \"{action}\" action must be a Discord ID (digits only)."
	return True, ""


def _validate_guide_button(comp: dict, prefix: str, navigate_targets: list) -> Tuple[bool, str]:
	"""Validate a button in guide context. Supports navigate, channel, role, house, gamertags actions + link buttons."""
	if not isinstance(comp, dict):
		return False, f"{prefix} - must be an object."
	style = comp.get("style")
	if not isinstance(style, str) or style not in _VALID_BUTTON_STYLES:
		return False, (
			f"{prefix} - style \"{style}\" is invalid. "
			f"Valid styles: {', '.join(sorted(_VALID_BUTTON_STYLES))}."
		)
	label = comp.get("label")
	if not isinstance(label, str) or not label:
		return False, f"{prefix} - label must be a non-empty string."
	if len(label) > 80:
		return False, f"{prefix} - label exceeds 80 characters."

	if style == "link":
		url = comp.get("url")
		if not isinstance(url, str) or not url.startswith("https://"):
			return False, f"{prefix} - url is required for link buttons and must start with https://."
	else:
		action = comp.get("action")
		if not isinstance(action, str) or not action:
			return False, f"{prefix} - action is required for non-link buttons."
		if action not in _VALID_GUIDE_ACTIONS:
			return False, (
				f"{prefix} - action \"{action}\" is not valid. "
				f"Guide buttons support: {', '.join(sorted(_VALID_GUIDE_ACTIONS))}."
			)
		if action in NO_TARGET_ACTIONS:
			return True, ""
		target = comp.get("target")
		if not isinstance(target, str) or not target:
			return False, f"{prefix} - target is required for {action} buttons."
		ok, msg = _validate_id_target(action, target, prefix)
		if not ok:
			return False, msg
		encoded = _BUTTON_ENCODERS[action](target)
		if len(encoded) > _MAX_BUTTON_ID:
			return False, (
				f"{prefix} - target \"{trunc_label(target)}\" is too long: it makes a button id of "
				f"{len(encoded)} characters; max is {_MAX_BUTTON_ID}. Use a shorter page id."
			)
		if action == "navigate":
			navigate_targets.append(target)

	return True, ""


def _validate_guide_select(comp: Any, prefix: str, navigate_targets: list) -> Tuple[bool, str]:
	"""Validate a string select in guide context."""
	from utils.component_validators import validate_string_select
	return validate_string_select(
		comp, prefix,
		option_validator=lambda opt, pfx: _validate_guide_select_option(opt, pfx, navigate_targets),
		# Same value guide_renderer._build_guide_select gives the option.
		option_value=lambda opt: encode_select_value(opt.get("action", "navigate"), opt.get("target", "")),
	)


def _validate_guide_select_option(opt: Any, prefix: str, navigate_targets: list) -> Tuple[bool, str]:
	if not isinstance(opt, dict):
		return False, f"{prefix} - must be an object."

	label = opt.get("label")
	if not isinstance(label, str) or not label:
		return False, f"{prefix} - label must be a non-empty string."
	if len(label) > 100:
		return False, f"{prefix} - label exceeds 100 characters."

	action = opt.get("action")
	if not isinstance(action, str) or action not in _VALID_GUIDE_ACTIONS:
		return False, (
			f"{prefix} - action \"{action}\" is not valid. "
			f"Guide select options support: {', '.join(sorted(_VALID_GUIDE_ACTIONS))}."
		)

	if action not in NO_TARGET_ACTIONS:
		target = opt.get("target")
		if not isinstance(target, str) or not target:
			return False, f"{prefix} - target is required for {action} options."
		ok, msg = _validate_id_target(action, target, prefix)
		if not ok:
			return False, msg
		value = encode_select_value(action, target)
		if len(value) > _MAX_OPTION_VALUE:
			return False, (
				f"{prefix} - target \"{trunc_label(target)}\" is too long: it makes an option value of "
				f"{len(value)} characters; max is {_MAX_OPTION_VALUE}. Use a shorter page id."
			)
	if action == "navigate":
		navigate_targets.append(target)

	description = opt.get("description")
	if description is not None:
		if not isinstance(description, str):
			return False, f"{prefix} - description must be a string."
		if len(description) > 100:
			return False, f"{prefix} - description exceeds 100 characters."

	emoji = opt.get("emoji")
	if emoji is not None and not isinstance(emoji, str):
		return False, f"{prefix} - emoji must be a string."

	return True, ""
