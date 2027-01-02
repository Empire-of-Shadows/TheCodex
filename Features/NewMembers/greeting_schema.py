"""
Greeting Message Schema Validator

Validates the JSON config for the JSON-driven greeting message builder.
All validation is synchronous and returns (bool, str) - success or first error.

Delegates structural component validation to the shared component_validators module.
Button/select action validation is greeting-specific (validates against VALID_ACTIONS).
"""

import json
from typing import Any, Tuple

from Features.NewMembers.greeting_actions import VALID_ACTIONS, encode_custom_id, takes_target
from utils.component_builders import DUPLICATE_ID_ROOM
from utils.component_validators import (
    validate_accent_color,
    validate_components_list,
    validate_message_size,
)
from utils.safe_content import check_no_dangerous_content

_VALID_BUTTON_STYLES = {"primary", "secondary", "success", "danger", "link"}

# Hard ceiling on the serialized payload. The per-field length/count limits
# already bound a *well-formed* layout; this stops a caller from smuggling
# megabytes of junk in unrecognised keys (which would otherwise be stored
# verbatim) and bloating the guild config document.
_MAX_GREETING_BYTES = 64 * 1024
_ALLOWED_TOP_LEVEL = {"accent_color", "components"}

# Discord caps a custom_id and a select option value at 100 characters. A button
# id also keeps room for the number the renderer adds to a repeat ("~2").
_MAX_BUTTON_ID = 100 - DUPLICATE_ID_ROOM
_MAX_OPTION_VALUE = 100


def validate_greeting_schema(data: Any) -> Tuple[bool, str]:
    """Validate a greeting components JSON config dict.

    Returns (True, "") on success or (False, human-readable error) on first failure.
    """
    if not isinstance(data, dict):
        return False, "Top-level value must be a JSON object."

    try:
        size = len(json.dumps(data, default=str))
    except (TypeError, ValueError):
        return False, "Payload is not JSON-serializable."
    if size > _MAX_GREETING_BYTES:
        return False, f"Greeting payload is too large ({size} bytes; max {_MAX_GREETING_BYTES})."

    unknown = set(data) - _ALLOWED_TOP_LEVEL
    if unknown:
        return False, f"Unknown top-level field(s): {', '.join(sorted(unknown))}."

    # Optional accent_color
    if "accent_color" in data:
        ok, msg = validate_accent_color(data["accent_color"])
        if not ok:
            return False, msg

    # Required components
    if "components" not in data:
        return False, "Missing required field: \"components\"."

    ok, msg = validate_components_list(
        data["components"],
        action_validator=_validate_greeting_button,
        select_validator=_validate_greeting_select,
    )
    if not ok:
        return False, msg
    ok, msg = validate_message_size(data["components"], "The greeting")
    if not ok:
        return False, msg

    # Content-safety scan runs last so structural errors keep their specific messages.
    return check_no_dangerous_content(data, check_numbers=True)


# ─────────────────────────────────────────────────────────────────────────────
# Greeting-specific action validators
# ─────────────────────────────────────────────────────────────────────────────

def _encoded(comp: dict) -> str:
    """The id greeting_renderer gives this button, and the value it gives this option."""
    return encode_custom_id(comp.get("action", ""), {"target": comp.get("target")})


def _validate_target(comp: dict, prefix: str) -> Tuple[bool, str]:
    """A ``house`` button or option names the house's role id, digits only, as on the
    info board. No other greeting action has a target, so theirs is not judged."""
    action = comp["action"]
    if not takes_target(action):
        return True, ""
    target = comp.get("target")
    if not isinstance(target, str) or not target:
        return False, f"{prefix} - target is required for the \"{action}\" action."
    if not (target.isascii() and target.isdigit()):
        return False, (
            f"{prefix} - target for the \"{action}\" action must be a "
            f"Discord ID (digits only)."
        )
    return True, ""


def _validate_greeting_button(comp: dict, prefix: str) -> Tuple[bool, str]:
    """Validate a button with greeting-specific action semantics."""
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
        if "action" in comp:
            return False, f"{prefix} - link buttons must not have \"action\"."
        if "custom_id" in comp:
            return False, f"{prefix} - link buttons must not have \"custom_id\"."
    else:
        # Non-link buttons use named actions
        if "custom_id" in comp:
            return False, (
                f"{prefix} - has \"custom_id\" - use \"action\" instead. "
                f"Valid actions: {', '.join(sorted(VALID_ACTIONS))}."
            )
        action = comp.get("action")
        if not isinstance(action, str) or not action:
            return False, f"{prefix} - action is required for non-link buttons."
        if action not in VALID_ACTIONS:
            return False, (
                f"{prefix} - action \"{action}\" is not a valid action. "
                f"Valid actions: {', '.join(sorted(VALID_ACTIONS))}."
            )
        ok, msg = _validate_target(comp, prefix)
        if not ok:
            return False, msg
        if len(_encoded(comp)) > _MAX_BUTTON_ID:
            return False, f"{prefix} - encoded custom_id exceeds {_MAX_BUTTON_ID} characters."
        if "url" in comp:
            return False, f"{prefix} - non-link buttons must not have \"url\"."

    return True, ""


def _validate_greeting_select(comp: Any, prefix: str) -> Tuple[bool, str]:
    """Validate a string select with greeting-specific option actions."""
    from utils.component_validators import validate_string_select
    return validate_string_select(
        comp, prefix,
        option_validator=_validate_greeting_select_option,
        # Same value greeting_renderer._build_select gives the option.
        option_value=_encoded,
    )


def _validate_greeting_select_option(opt: Any, prefix: str) -> Tuple[bool, str]:
    if not isinstance(opt, dict):
        return False, f"{prefix} - must be an object."

    label = opt.get("label")
    if not isinstance(label, str) or not label:
        return False, f"{prefix} - label must be a non-empty string."
    if len(label) > 100:
        return False, f"{prefix} - label exceeds 100 characters."

    action = opt.get("action")
    if not isinstance(action, str) or not action:
        return False, f"{prefix} - action is required."
    if action not in VALID_ACTIONS:
        return False, (
            f"{prefix} - action \"{action}\" is not a valid action. "
            f"Valid actions: {', '.join(sorted(VALID_ACTIONS))}."
        )
    ok, msg = _validate_target(opt, prefix)
    if not ok:
        return False, msg
    if len(_encoded(opt)) > _MAX_OPTION_VALUE:
        return False, f"{prefix} - encoded option value exceeds {_MAX_OPTION_VALUE} characters."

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
