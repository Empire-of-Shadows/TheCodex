"""Color Sets rules and words, declared once (bot-owned seam, round G3b step 1, 2026-12-23).

Color Sets was the last part of Embed Settings to reach the web dashboard (owner ruling
2026-12-23: the dashboard gets all of the panel's Embed Settings, with the panel's names,
limits, rules and refusal wording). The panel (``admin/actions/color_set_nodes.py``,
``admin/views/color_views.py``, ``admin/actions/color_set_actions.py``) reads everything
here, and so does the dashboard's save (``dashboard/routers/color_sets.py``), so a limit
or a refusal is written once:

- The numbers: a set holds 1 to ``MAX_COLORS_PER_SET`` colors (the member-facing color
  picker shows 25, pinned equal to the builder's ``MAX_SELECT_OPTIONS`` by a test), a set's
  name holds at most ``SET_NAME_MAX`` characters, a colors box ``COLORS_TEXT_MAX`` and the
  default color box ``DEFAULT_COLOR_TEXT_MAX`` (the panel's form limits).
- ``DEFAULT_TIER_PRESETS``: the starter palettes a server gets once (``seed_presets``) and
  ``normalize_colors``: a stored colors list as every reader sees it.
- Every refusal, notice and confirmation the panel shows for Color Sets, as ``(title,
  body)`` pairs, texts or small format functions.
- Pure planners that raise ``ColorRefused`` (carrying ``title`` / ``body`` and a short
  ``code``) for what the panel refuses: creating a set, adding colors, picking and
  removing colors, changing a set's tiers or roles, the assignments that no longer do
  anything. Each step stands alone so one panel action calls the steps it needs in the
  order it always did, and a batched save can call the composites.
- ``plan_color_save`` (round G3b step 3): the dashboard's draft of the whole section
  judged at once, before anything is written, with those planners, into a
  ``ColorSavePlan``; the first refusal raises ``ColorSaveRefused`` naming the set.

No discord and no database here, so the dashboard process imports it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

from Features.ce_utilities.color_normalizer import (
    color_int_to_hex,
    normalize_color,
    parse_named_colors_string,
)
from storage.settings.embed_rules import (
    TIER_SUBJECT_COLOR_SET,
    TIERS,
    added_tiers_without_roles,
    plain,
    tier_label,
    tier_not_configured,
    tiers_with_roles,
)
from storage.settings.layout import LAYOUT

# -- The numbers ---------------------------------------------------------------------------

#: The most colors one set holds: the member-facing color picker shows this many.
MAX_COLORS_PER_SET = 25
#: Every set keeps at least one color; an empty set would appear in the member-facing
#: picker with nothing to pick.
MIN_COLORS_PER_SET = 1
#: The longest set name the panel's create form takes.
SET_NAME_MAX = 50
#: The shortest set name a new set may have, once spaces are trimmed (owner ruling
#: 2026-12-23: a name is required). Sets saved before the rule keep their names.
SET_NAME_MIN = 2
#: The longest colors text the panel's create and add forms take.
COLORS_TEXT_MAX = 500
#: The longest default color text the panel's default color form takes.
DEFAULT_COLOR_TEXT_MAX = 50

#: The target types an assignment carries.
TARGET_TIER = "tier"
TARGET_ROLE = "role"


# -- The starter palettes ------------------------------------------------------------------

DEFAULT_TIER_PRESETS = [
    {
        "tier": "tier_1",
        "name": "Common",
        "description": "Default Tier 1 color palette",
        "colors": [
            {"name": "Ash",     "value": 0x95A5A6},
            {"name": "Slate",   "value": 0x7F8C8D},
            {"name": "Seafoam", "value": 0x1ABC9C},
        ],
    },
    {
        "tier": "tier_2",
        "name": "Uncommon",
        "description": "Default Tier 2 color palette",
        "colors": [
            {"name": "Emerald",   "value": 0x2ECC71},
            {"name": "Sky",       "value": 0x3498DB},
            {"name": "Sunflower", "value": 0xF1C40F},
        ],
    },
    {
        "tier": "tier_3",
        "name": "Rare",
        "description": "Default Tier 3 color palette",
        "colors": [
            {"name": "Amethyst",  "value": 0x9B59B6},
            {"name": "Cobalt",    "value": 0x2980B9},
            {"name": "Nephrite",  "value": 0x27AE60},
        ],
    },
    {
        "tier": "tier_4",
        "name": "Epic",
        "description": "Default Tier 4 color palette",
        "colors": [
            {"name": "Crimson",  "value": 0xE74C3C},
            {"name": "Wisteria", "value": 0x8E44AD},
            {"name": "Ember",    "value": 0xE67E22},
        ],
    },
    {
        "tier": "tier_5",
        "name": "Legendary",
        "description": "Default Tier 5 color palette",
        "colors": [
            {"name": "Midnight", "value": 0x2C3E50},
            {"name": "Gold",     "value": 0xF39C12},
            {"name": "Imperial", "value": 0xC0392B},
        ],
    },
    {
        "tier": None,
        "name": "Celestial",
        "description": "Unassigned - space-themed palette",
        "colors": [
            {"name": "Nebula",  "value": 0xE91E8C},
            {"name": "Nova",    "value": 0xFF6B35},
            {"name": "Void",    "value": 0x1A1A2E},
        ],
    },
    {
        "tier": None,
        "name": "Nature",
        "description": "Unassigned - earth-toned palette",
        "colors": [
            {"name": "Moss",  "value": 0x4A7C59},
            {"name": "Dusk",  "value": 0xB5838D},
            {"name": "Bark",  "value": 0x8B6355},
        ],
    },
    {
        "tier": None,
        "name": "Prism",
        "description": "Unassigned - vivid accent palette",
        "colors": [
            {"name": "Coral", "value": 0xFF6B6B},
            {"name": "Aqua",  "value": 0x4ECDC4},
            {"name": "Lemon", "value": 0xFFE66D},
        ],
    },
]


def normalize_colors(raw_colors: list) -> list[dict]:
    """Normalize a colors list from DB to always be list[{"name": str, "value": int}].

    Handles legacy int-only format from before named colors were introduced.
    """
    result = []
    for c in raw_colors:
        if isinstance(c, dict):
            result.append({"name": c.get("name", ""), "value": int(c.get("value", 0))})
        elif isinstance(c, int):
            result.append({"name": "", "value": c})
    return result


def seed_presets(default_color: Optional[int]) -> list[dict]:
    """The starter sets a server is given once, in order: each preset's ``tier`` (None
    for the unassigned ones), ``name``, ``description`` and ``colors``, without any color
    whose value equals the server default color. A preset left with no color is not
    created at all."""
    out: list[dict] = []
    for preset in DEFAULT_TIER_PRESETS:
        colors = [
            c for c in preset["colors"]
            if default_color is None or c["value"] != default_color
        ]
        if not colors:
            continue
        out.append({
            "tier": preset.get("tier"),
            "name": preset["name"],
            "description": preset["description"],
            "colors": colors,
        })
    return out


# -- The words -----------------------------------------------------------------------------

def _plural(count: int) -> str:
    return "" if count == 1 else "s"


#: The default color by its layout label (round J6a).
_DEFAULT_LABEL = LAYOUT.part_label("embed_settings/color_tiers", "embed.default_color")

#: The setup text a server sees before its default color is set.
SETUP_TEXT = (
    "**Color Sets - Setup Required**\n"
    f"Before managing Color Sets, you must set the **{_DEFAULT_LABEL}**.\n\n"
    "This is a base color that **every member** always has access to, "
    "regardless of their tier or role assignments. Think of it as your server's theme color.\n\n"
    "You can change it at any time from the Color Sets section."
)

#: A set shown by name where it has none.
UNNAMED_SET = "Unnamed set"

#: The Free colors switch by its layout label, enabled and disabled (round J4).
_FREE_LABEL = LAYOUT.part_label("embed_settings/color_tiers", "embed.free_color_access")
FREE_ON_STATUS = (
    f"**{_FREE_LABEL}:** Enabled - every member can use any color, "
    "so your color sets are not limiting anyone right now."
)
FREE_OFF_STATUS = (
    f"**{_FREE_LABEL}:** Disabled - members only get the default color and the "
    "sets their tiers and roles grant."
)


def free_status_text(free_on: bool) -> str:
    """The Free colors line for the stored switch."""
    return FREE_ON_STATUS if free_on else FREE_OFF_STATUS


#: Asked before free colors go on (turning them off never asks).
FREE_CONFIRM_TEXT = (
    "**Give every member free color access?**\n"
    "Turning this on lets **anyone** who can build an embed use **any** "
    "color, including colors you have not put in a palette. Your color "
    "sets and tier assignments stay exactly as they are, but they stop "
    "limiting anyone.\n\n"
    "You can turn this back off at any time."
)

#: No readable color in what was typed.
UNREADABLE_TEXT = (
    "None of those lines were readable. Use one color per line as "
    "`Name: #RRGGBB` or `Name: rgb(r, g, b)`."
)
NO_VALID_COLORS = ("No Valid Colors", UNREADABLE_TEXT)

#: The panel's Try Again line for a form that was not saved.
RETRY_TEXT = {
    "create": "Your new set was not created. Press **Try Again** to reopen the form with what you typed.",
    "add": "Those colors were not added. Press **Try Again** to reopen the form with what you typed.",
}

SET_NOT_FOUND = ("Set Not Found", "That color set no longer exists. Showing the current list.")
SLOW_DOWN = ("Slow Down", "Please wait a moment before trying again.")
COLOR_NOT_FOUND = ("Color Not Found", "That color is no longer in this set. Showing the current list.")
COLORS_CHANGED = ("Colors Changed", "This set changed since you picked. Pick the colors to remove again.")

DEFAULT_SAVE_FAILED = ("Failed to Save", "Could not save the default color.")
FREE_SAVE_FAILED = ("Failed to Save", "Could not change free color access. Please try again.")
ADD_FAILED = ("Failed to Save", "Could not add those colors.")
REMOVE_FAILED = ("Failed to Save", "Could not remove those colors.")


def invalid_color(raw: str) -> tuple[str, str]:
    """The default color text could not be read."""
    return (
        "Invalid Color",
        f"Could not read `{raw}` as a color. Use a hex code like `#FF0000` "
        "or an rgb value like `rgb(255, 0, 0)`.",
    )


def too_many_new(count: int) -> tuple[str, str]:
    """A new set listed more than ``MAX_COLORS_PER_SET`` colors."""
    return (
        "Too Many Colors",
        f"A set can hold at most {MAX_COLORS_PER_SET} colors, because that is how many "
        f"members can pick from. You entered {count}, so remove "
        f"{count - MAX_COLORS_PER_SET}.",
    )


def too_many_added(set_name: str, existing: int, added: int) -> tuple[str, str]:
    """Adding ``added`` new colors to a set holding ``existing`` would pass the limit."""
    room = max(0, MAX_COLORS_PER_SET - existing)
    return (
        "Too Many Colors",
        f"A set can hold at most {MAX_COLORS_PER_SET} colors, because that is how many "
        f"members can pick from. **{set_name}** has {existing}, so "
        f"{room} more fit{'s' if room == 1 else ''}, and you entered {added} new.",
    )


#: A new set's name is shorter than ``SET_NAME_MIN`` once spaces are trimmed.
NAME_TOO_SHORT = ("Name Too Short", f"A set name needs at least {SET_NAME_MIN} characters.")


def name_already_used(stored_name: str) -> tuple[str, str]:
    return ("Name Already Used", f"A set named **{stored_name}** already exists. Pick another name.")


def already_present(set_name: str) -> tuple[str, str]:
    return ("Already Present", f"**{set_name}** already has every one of those colors.")


def cannot_remove(set_name: str) -> tuple[str, str]:
    """Removing would leave the set with fewer than ``MIN_COLORS_PER_SET`` colors."""
    return (
        "Cannot Remove",
        f"**{set_name}** must keep at least one color. Delete the "
        "whole set instead if you no longer need it.",
    )


def create_failed(name: str) -> tuple[str, str]:
    return ("Failed to Save", f"Could not create **{name}**.")


def delete_failed(name: str) -> tuple[str, str]:
    return ("Failed to Delete", f"Could not delete **{name}**.")


def _failed_lines(failed: list[str]) -> str:
    return "\n".join(f"- `{line}`" for line in failed[:10])


def lines_skipped_notice(name: str, count: int, failed: list[str]) -> tuple[str, str]:
    """A set was created and some typed lines could not be read."""
    return (
        "Some Lines Skipped",
        f"Created **{name}** with {count} color(s). "
        f"These lines could not be read:\n"
        + _failed_lines(failed),
    )


def added_with_notes_notice(added: int, skipped: int, failed: list[str]) -> Optional[tuple[str, str]]:
    """Colors were added and some were already in the set or could not be read; None
    when there is nothing to add to the plain success."""
    if not (failed or skipped):
        return None
    parts = []
    if skipped:
        parts.append(f"{skipped} color(s) were already in the set.")
    if failed:
        parts.append(
            "These lines could not be read:\n"
            + _failed_lines(failed)
        )
    return ("Added with Notes", f"Added {added} color(s). " + " ".join(parts))


def remove_confirm_text(set_name: str, count: int, listed: str) -> str:
    """Asked before colors are removed (``listed``: the picked colors, already fitted)."""
    return (
        f"Remove {count} color{_plural(count)} from **{set_name}**?\n{listed}\n"
        "This cannot be undone."
    )


def missing_confirm_text(set_name: str, missing_text: str) -> str:
    """Asked before the assignments that no longer do anything are removed."""
    return (
        f"Remove these from **{set_name}**? They no longer give anyone its colors:\n"
        f"{missing_text}"
    )


def delete_confirm_text(set_name: str) -> str:
    """Asked before a set is deleted."""
    return (
        f"This will permanently delete **{set_name}** and all its assignments.\n\n"
        "This action cannot be undone."
    )


def deleted_role_label(target: Any) -> str:
    return f"deleted role ({target})"


def unknown_tier_label(target: Any) -> str:
    return f"unknown tier `{target}`"


def target_tier_label(tier: Any) -> str:
    """A tier's label, or the stored id for one that is not one of the five."""
    return tier_label(tier) if tier in TIERS else tier


def failed_tiers_body(failed: list) -> tuple[str, str]:
    """Some tier assignments could not be written."""
    return (
        "Failed to Save",
        "Could not change " + ", ".join(f"**{target_tier_label(t)}**" for t in failed) + ".",
    )


def failed_roles_body(role_names: list[str]) -> tuple[str, str]:
    """Some role assignments could not be written (``role_names``: as shown, ``@name``)."""
    return ("Failed to Save", "Could not change " + ", ".join(role_names) + ".")


def failed_missing_body(role_failed: list, tier_failed: list) -> tuple[str, str]:
    """Some of the assignments that no longer do anything could not be removed."""
    return (
        "Failed to Save",
        "Could not remove "
        + ", ".join([deleted_role_label(r) for r in role_failed]
                    + [unknown_tier_label(t) for t in tier_failed])
        + ".",
    )


# -- Refusals and planners -----------------------------------------------------------------


class ColorRefused(ValueError):
    """What the panel refuses for Color Sets: ``title`` and ``body`` are its words,
    ``code`` says which rule (``name_too_short``, ``no_valid_colors``, ``too_many``, ``name_used``,
    ``already_present``, ``color_not_found``, ``colors_changed``, ``cannot_remove``,
    ``invalid_color``), so a caller can tell a refusal that keeps the typed text from one
    that does not. ``str()`` is ``"title: body"``."""

    def __init__(self, title: str, body: str, *, code: str):
        super().__init__(f"{title}: {body}")
        self.title = title
        self.body = body
        self.code = code

    @property
    def words(self) -> tuple[str, str]:
        return self.title, self.body


def _refuse(words: tuple[str, str], code: str) -> ColorRefused:
    return ColorRefused(words[0], words[1], code=code)


def read_default_color(raw: str) -> int:
    """The default color typed as text, as a color int; refuses unreadable text."""
    color = normalize_color(raw)
    if color is None:
        raise _refuse(invalid_color(raw), "invalid_color")
    return color


def read_colors(raw: str) -> tuple[list[dict], list[str]]:
    """The named colors typed one per line: ``(colors, failed lines)``, the colors
    without repeats. Refuses text with no readable color at all."""
    colors, failed = parse_named_colors_string(raw)
    if not colors:
        raise _refuse(NO_VALID_COLORS, "no_valid_colors")
    return colors, failed


def check_name_length(name: str) -> None:
    """A new set's name, trimmed, holds at least ``SET_NAME_MIN`` characters (owner ruling
    2026-12-23). Judged on create only: a set cannot be renamed, and sets saved before the
    rule keep their names."""
    if len(name.strip()) < SET_NAME_MIN:
        raise _refuse(NAME_TOO_SHORT, "name_too_short")


def check_new_set_size(colors: list[dict]) -> None:
    """A new set may list at most ``MAX_COLORS_PER_SET`` colors."""
    if len(colors) > MAX_COLORS_PER_SET:
        raise _refuse(too_many_new(len(colors)), "too_many")


def taken_name(name: str, stored_names: Iterable[str]) -> Optional[str]:
    """The stored name of the set called ``name`` (the database's rule: the same name
    once spaces are trimmed), or None."""
    for stored in stored_names:
        stored = (stored or "").strip()
        if stored == name:
            return stored
    return None


def check_name_free(name: str, stored_names: Iterable[str]) -> None:
    """Refuses a name another set of the server already holds."""
    existing = taken_name(name, stored_names)
    if existing is not None:
        raise _refuse(name_already_used(existing), "name_used")


@dataclass
class NewSet:
    """A set to create: its trimmed ``name``, its ``colors`` and the typed lines that
    could not be read (``failed``)."""

    name: str
    colors: list[dict]
    failed: list[str] = field(default_factory=list)


def plan_create(name: str, raw_colors: str, stored_names: Iterable[str]) -> NewSet:
    """A new set from its name and typed colors, checked in the panel's order: a name of
    at least ``SET_NAME_MIN`` characters FIRST (a missing name is the cheapest thing to
    fix, so it is judged before the colors are read), then a readable color, at most
    ``MAX_COLORS_PER_SET``, a name no set holds."""
    name = name.strip()
    check_name_length(name)
    colors, failed = read_colors(raw_colors)
    check_new_set_size(colors)
    check_name_free(name, stored_names)
    return NewSet(name=name, colors=colors, failed=failed)


@dataclass
class AddPlan:
    """Colors added to a set: ``added`` (new values only), ``skipped`` (how many typed
    colors the set already had), ``colors`` (the set's list after the add) and the typed
    lines that could not be read (``failed``)."""

    added: list[dict]
    skipped: int
    colors: list[dict]
    failed: list[str] = field(default_factory=list)


def plan_add(set_name: str, existing: list[dict], new_colors: list[dict]) -> AddPlan:
    """``new_colors`` (already read) added to a set holding ``existing``: a value the set
    has is skipped; refuses when every one is there already, or when the new ones would
    pass ``MAX_COLORS_PER_SET``."""
    seen = {c["value"] for c in existing}
    added = [c for c in new_colors if c["value"] not in seen]
    if not added:
        raise _refuse(already_present(set_name), "already_present")
    if len(existing) + len(added) > MAX_COLORS_PER_SET:
        raise _refuse(too_many_added(set_name, len(existing), len(added)), "too_many")
    return AddPlan(added=added, skipped=len(new_colors) - len(added),
                   colors=list(existing) + added)


def plan_add_colors(set_name: str, existing: list[dict], raw_colors: str) -> AddPlan:
    """Typed colors added to a set, checked in the panel's order."""
    new_colors, failed = read_colors(raw_colors)
    plan = plan_add(set_name, existing, new_colors)
    plan.failed = failed
    return plan


def check_keeps_one(set_name: str, color_count: int, removing: int) -> None:
    """A set keeps at least ``MIN_COLORS_PER_SET`` colors."""
    if color_count - removing < MIN_COLORS_PER_SET:
        raise _refuse(cannot_remove(set_name), "cannot_remove")


def pick_removal(set_name: str, colors: list[dict], values: list) -> list[int]:
    """The colors picked for removal (``values``: their places in the set, as the picker
    sends them), sorted. Refuses a place the set no longer has, and a pick that would
    leave the set empty. Nothing is removed yet: the pick is confirmed first."""
    picked = sorted({int(v) for v in values if str(v).isdigit() and int(v) < len(colors)})
    if not picked or len(picked) < len(values):
        raise _refuse(COLOR_NOT_FOUND, "color_not_found")
    check_keeps_one(set_name, len(colors), len(picked))
    return picked


@dataclass
class RemovePlan:
    """Colors removed from a set: ``removed`` (in the set's order) and ``remaining``."""

    removed: list[dict]
    remaining: list[dict]


def plan_remove(set_name: str, colors: list[dict], pending: list[tuple[int, int]]) -> RemovePlan:
    """A confirmed removal of ``pending`` (each the color's place and value when it was
    picked) from a set holding ``colors`` now. Refuses when the set changed since the pick
    (a place gone or holding another value) or when the set would be left empty."""
    if not pending or any(i >= len(colors) or colors[i]["value"] != value for i, value in pending):
        raise _refuse(COLORS_CHANGED, "colors_changed")
    check_keeps_one(set_name, len(colors), len(pending))
    indexes = {i for i, _ in pending}
    return RemovePlan(
        removed=[colors[i] for i in sorted(indexes)],
        remaining=[c for i, c in enumerate(colors) if i not in indexes],
    )


@dataclass
class AssignmentChange:
    """A set's assignments of one target type after a pick: ``wanted`` (what the pick
    holds), and what to write, ``to_add`` and ``to_remove``."""

    wanted: list
    to_add: list
    to_remove: list


def _change(current: list, wanted: list, shown: list) -> AssignmentChange:
    return AssignmentChange(
        wanted=wanted,
        to_add=[t for t in wanted if t not in current],
        to_remove=[t for t in current if t in shown and t not in wanted],
    )


def plan_tier_change(current: list, picked: list, shown: list) -> AssignmentChange:
    """A set's tiers after a pick: the five tiers picked (in tier order) are added, and
    the tiers the picker was drawn with (``shown``) and no longer picked are removed. A
    tier assignment the picker did not show (added elsewhere after it was drawn, or a
    tier id that is not one of the five) is never removed here."""
    wanted = [t for t in TIERS if t in set(picked)]
    return _change(current, wanted, shown)


def plan_role_change(current: list, picked: list, shown: list) -> AssignmentChange:
    """A set's roles after a pick (ids as strings): the picked ones are added, and the
    ones the picker was drawn with (``shown``) and no longer picked are removed. A role
    the picker could not show is never removed here."""
    wanted = [str(r) for r in picked]
    return _change([str(r) for r in current], wanted, shown)


def missing_targets(
    assignments: list[dict], role_missing: Callable[[Any], bool],
) -> list[tuple[str, Any, str]]:
    """The set's assignments that no longer do anything, as ``(type, stored id, label)``:
    roles gone from the server (``role_missing`` answers that) and tier ids that are not
    one of the five (left by an older version). Neither picker can show them."""
    out: list[tuple[str, Any, str]] = []
    for a in assignments:
        target = a.get("target_id")
        if a.get("target_type") == TARGET_ROLE and role_missing(target):
            out.append((TARGET_ROLE, target, deleted_role_label(target)))
        elif a.get("target_type") == TARGET_TIER and target not in TIERS:
            out.append((TARGET_TIER, target, unknown_tier_label(target)))
    return out


# -- A dashboard save of the section (round G3b step 3) ------------------------------------
#
# The dashboard edits Color Sets as a draft with one Save button (owner ruling 2026-12-23)
# where the panel saves each action as it is taken. ``plan_color_save`` judges the whole
# draft against the stored state BEFORE anything is written, with the planners above, so
# every refusal is the panel's, and answers what to write. The route writes it.

#: The most roles one pick gives a set: the panel's role picker takes this many
#: (``max_values``, pinned equal to the picker's limit by a test).
SET_ROLE_PICK_MAX = 25

#: The keys a draft holds, and the keys of each set in it.
SAVE_KEYS = ("default_color_text", "free_color_access", "sets")
SET_KEYS = (
    "key", "id", "name", "colors_text", "removed", "add_text", "tiers", "shown_tiers",
    "roles", "shown_roles", "remove_missing", "deleted",
)

#: The title of a refusal of a draft the page should never send (a wrong shape).
CANNOT_SAVE = "Cannot Save"

_SET_ID = re.compile(r"[0-9a-f]{24}")


def _setup_required() -> tuple[str, str]:
    """``SETUP_TEXT`` as a refusal: its bold first line is the title."""
    first, _, rest = SETUP_TEXT.partition("\n")
    return first.replace("**", ""), rest


def _field(*labels: str) -> str:
    """A field's name in a refusal: ``Embed Settings > Color Sets > Warm > Tiers``."""
    return " > ".join(("Embed Settings", LAYOUT.label("embed_settings/color_tiers")) + labels)


class ColorSaveRefused(ValueError):
    """A draft the dashboard's save refuses: ``set_key`` is the draft key of the set it is
    about (None for the default color, the Free colors switch or the draft as a whole),
    ``title`` / ``body`` the words, ``code`` the rule (the planners' codes, plus
    ``set_not_found``, ``setup_required``, ``too_many_roles``, ``tier_not_configured``
    (a tier the save gives a set holds no role), ``unknown_field`` and ``invalid`` for a
    draft of the wrong shape). ``str()`` is ``"title: body"``."""

    def __init__(self, set_key: Optional[str], title: str, body: str, code: str):
        super().__init__(f"{title}: {body}")
        self.set_key = set_key
        self.title = title
        self.body = body
        self.code = code

    @property
    def words(self) -> tuple[str, str]:
        return self.title, self.body


@dataclass
class ColorSavePlan:
    """What one dashboard save of Color Sets writes, judged before any write.

    ``config_sets``: dotted ``$set`` paths of the guild config (``embed.default_color``,
    ``embed.free_color_access``). ``set_deletes``: set ids (delete each set's assignments,
    then the set; written BEFORE the inserts, so a name freed by a delete can be reused).
    ``set_inserts``: ``{key, name, colors, tiers, roles}`` per new set. ``color_updates``:
    ``{set_id, colors_before, colors}``, the colors as read and the colors to store.
    ``assignment_deletes`` / ``assignment_upserts``: ``(set_id, target_type, target_id)``
    for saved sets. ``added_roles``: role ids this save gives a set (each must be one of
    the server's, the route's check). ``audit``: ``(action, old, new)`` per change, the
    entries the panel records for the same changes. ``notices``: ``(tone, text)`` lines
    for the page. ``seed``: the default color went from never set to a value, so the
    starter palettes are due (the panel seeds at that moment). ``confirmations``: the
    destructive changes in the panel's words, for the page's one confirm dialog."""

    config_sets: dict[str, Any] = field(default_factory=dict)
    set_deletes: list[str] = field(default_factory=list)
    set_inserts: list[dict] = field(default_factory=list)
    color_updates: list[dict] = field(default_factory=list)
    assignment_deletes: list[tuple[str, str, Any]] = field(default_factory=list)
    assignment_upserts: list[tuple[str, str, Any]] = field(default_factory=list)
    added_roles: list[str] = field(default_factory=list)
    audit: list[tuple[str, Any, Any]] = field(default_factory=list)
    notices: list[tuple[str, str]] = field(default_factory=list)
    seed: bool = False
    confirmations: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        """Nothing to write."""
        return not (self.config_sets or self.set_deletes or self.set_inserts
                    or self.color_updates or self.assignment_deletes or self.assignment_upserts)


@dataclass
class _Entry:
    """One set of the draft, its shape checked."""

    key: str
    id: Optional[str]
    title: str
    name: Optional[str]
    colors_text: Optional[str]
    removed: list[tuple[int, int]]
    add_text: Optional[str]
    tiers: Optional[list]
    shown_tiers: list
    roles: Optional[list]
    shown_roles: list
    remove_missing: bool
    deleted: bool


def _invalid(set_key: Optional[str], body: str) -> ColorSaveRefused:
    return ColorSaveRefused(set_key, CANNOT_SAVE, body, "invalid")


def _unknown(set_key: Optional[str], path: str) -> ColorSaveRefused:
    return ColorSaveRefused(set_key, CANNOT_SAVE, f"Unknown field '{path}'.", "unknown_field")


def _refused(set_key: Optional[str], refused: ColorRefused) -> ColorSaveRefused:
    return ColorSaveRefused(set_key, refused.title, refused.body, refused.code)


def _too_long(name: str, limit: int, length: int) -> str:
    return (f"{name} can be at most {limit} characters, the same as in the Discord admin "
            f"panel (this one has {length}). Shorten it, then save again.")


def _text(value: Any, name: str, limit: int, set_key: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _invalid(set_key, f"{name} must be text.")
    if len(value) > limit:
        raise _invalid(set_key, _too_long(name, limit, len(value)))
    return value


def _switch(value: Any, name: str, set_key: Optional[str]) -> Optional[bool]:
    if value is None or isinstance(value, bool):
        return value
    raise _invalid(set_key, f"{name} can only be switched on or off.")


def _tier_list(value: Any, name: str, set_key: str) -> Optional[list]:
    if value is None:
        return None
    if not isinstance(value, list) or any(not isinstance(t, str) or t not in TIERS for t in value) \
            or len(set(value)) != len(value):
        labels = ", ".join(tier_label(t) for t in TIERS)
        raise _invalid(set_key, f"{name} can only hold the tiers {labels}, each once.")
    return list(value)


def _role_list(value: Any, name: str, set_key: str) -> Optional[list]:
    if value is None:
        return None
    if not isinstance(value, list) or any(
            not isinstance(r, str) or not r.isascii() or not r.isdigit() for r in value) \
            or len(set(value)) != len(value):
        raise _invalid(set_key, f"{name} can only hold role ids, each once.")
    return list(value)


def _removed_list(value: Any, name: str, set_key: str) -> list[tuple[int, int]]:
    if value is None:
        return []

    def _whole(n: Any) -> bool:
        return isinstance(n, int) and not isinstance(n, bool) and n >= 0

    bad = _invalid(set_key, f"{name} must list each color to remove once, by its place and value.")
    if not isinstance(value, list):
        raise bad
    out: list[tuple[int, int]] = []
    for pair in value:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2 \
                or not _whole(pair[0]) or not _whole(pair[1]) or pair[1] > 0xFFFFFF:
            raise bad
        out.append((pair[0], pair[1]))
    if len({i for i, _ in out}) != len(out):
        raise bad
    return out


def _read_entry(index: int, raw: Any, by_id: dict[str, dict]) -> _Entry:
    """One set of the draft, its keys and types checked (no rule judged yet)."""
    if not isinstance(raw, dict):
        raise _invalid(None, f"{_field()} must list each set as an object.")
    key = raw.get("key")
    if not isinstance(key, str) or not key:
        raise _invalid(None, f"{_field()} lists a set without a key.")
    for name in raw:
        if name not in SET_KEYS:
            raise _unknown(key, f"sets[{index}].{name}")
    set_id = raw.get("id")
    if set_id is not None and (not isinstance(set_id, str) or not _SET_ID.fullmatch(set_id)):
        raise _invalid(key, f"{_field()} lists a set whose id is not a color set id.")
    stored = by_id.get(set_id) if set_id is not None else None
    draft_name = raw.get("name")
    if stored is not None:
        title = stored.get("name") or UNNAMED_SET
    elif isinstance(draft_name, str) and draft_name.strip():
        title = draft_name.strip()
    else:
        title = UNNAMED_SET
    name = _text(draft_name, _field(title, "Set Name"), SET_NAME_MAX, key)
    entry = _Entry(
        key=key,
        id=set_id,
        title=title,
        name=name,
        colors_text=_text(raw.get("colors_text"), _field(title, "Colors"), COLORS_TEXT_MAX, key),
        removed=_removed_list(raw.get("removed"), _field(title, "Remove colors"), key),
        add_text=_text(raw.get("add_text"), _field(title, "Add colors"), COLORS_TEXT_MAX, key),
        tiers=_tier_list(raw.get("tiers"), _field(title, "Tiers"), key),
        shown_tiers=_tier_list(raw.get("shown_tiers"), _field(title, "Tiers"), key) or [],
        roles=_role_list(raw.get("roles"), _field(title, "Roles"), key),
        shown_roles=_role_list(raw.get("shown_roles"), _field(title, "Roles"), key) or [],
        remove_missing=bool(_switch(raw.get("remove_missing"), _field(title, "Remove missing"), key)),
        deleted=bool(_switch(raw.get("deleted"), _field(title, "Delete"), key)),
    )
    if entry.deleted:
        return entry
    if set_id is None:
        # A set the draft creates: its name and colors, its tiers and roles, and nothing
        # that only a saved set has. A missing name is judged as an empty one (Name Too
        # Short), the panel's words.
        saved_only = [
            ("Remove colors", bool(entry.removed)),
            ("Add colors", bool((entry.add_text or "").strip())),
            ("Tiers", bool(entry.shown_tiers)),
            ("Roles", bool(entry.shown_roles)),
            ("Remove missing", entry.remove_missing),
        ]
        for label, given in saved_only:
            if given:
                raise _invalid(key, f"{_field(title, label)} can only be given for a set "
                                    "that is already saved.")
    elif stored is not None:
        # A saved set keeps its name (the panel has no rename) and takes colors through
        # Add colors.
        if name is not None and name != (stored.get("name") or ""):
            raise _invalid(key, f"{_field(title, 'Set Name')} can only be given when the "
                                "set is created.")
        if (entry.colors_text or "").strip():
            raise _invalid(key, f"{_field(title, 'Colors')} can only be given when the set "
                                "is created.")
    return entry


def _color_text(color: dict) -> str:
    """A color as the confirm dialog lists it: ``Name (#HEX)``, or the hex alone."""
    hex_str = color_int_to_hex(color["value"])
    return f"{color['name']} ({hex_str})" if color.get("name") else hex_str


def _refuse_empty_tiers(set_key: str, stored: list, to_add: list, held: set) -> None:
    """A set is refused a tier this save ADDS while the tier holds no role (owner ruling
    2026-12-23, confirmed 2026-12-24: such a save is refused with its reason, on the
    dashboard and in the panel alike). A tier the set already had never blocks."""
    empty = added_tiers_without_roles(stored, to_add, held)
    if empty:
        title, body = tier_not_configured(empty, TIER_SUBJECT_COLOR_SET)
        raise ColorSaveRefused(set_key, title, body, "tier_not_configured")


def _notice(title: str, words: tuple[str, str]) -> tuple[str, str]:
    return ("warning", f"{title}: {words[0]}: {plain(words[1])}")


def plan_color_save(stored: Any, sent: Any, *, live_role_ids: Iterable[Any]) -> ColorSavePlan:
    """What a dashboard save of Color Sets writes, every rule judged before any write.

    ``stored``: the state read fresh for this save: ``default_color`` (int or None),
    ``free_color_access``, ``sets`` (``list_color_sets``: ``set_id``, ``name``,
    ``colors``), ``assignments`` (``list_assignments``) and ``role_tier`` (the stored role
    to tier map: a tier a set is given by this save must hold a role in it, or the save is
    refused "Tier Not Configured").
    ``sent``: the page's draft: ``default_color_text`` (None, or text that reads as the
    stored color, changes nothing), ``free_color_access`` (None changes nothing) and
    ``sets``, each ``{key, id (None for a new set), name, colors_text (new sets), removed
    ([[place, value], ...] as loaded), add_text, tiers, shown_tiers, roles, shown_roles,
    remove_missing, deleted}``. ``live_role_ids``: the server's roles now (a role
    assignment to anything else is missing).

    The order of judgement: the draft's shape (every key, type and id), then the setup
    gate (while no default color is stored a save may only set it, as the panel shows
    nothing else until then), the default color, the Free colors switch, then each set in
    the draft's order: a deleted set (it must still exist; nothing else of it is judged),
    a new set (``plan_create``: a name of at least ``SET_NAME_MIN`` characters, a readable
    color, at most ``MAX_COLORS_PER_SET``, a name no other set holds once this draft's
    deletes are gone and its earlier new sets are in; then its roles, then its tiers, each
    holding a role), a saved set (it must still exist, then the removal on the colors as
    stored now, the panel's Colors Changed, then the added colors on what is left, then
    tiers (a tier it gains must hold a role) and roles with what the page showed, then
    Remove missing). The first refusal raises ``ColorSaveRefused``."""
    stored = stored if isinstance(stored, dict) else {}
    default_stored = stored.get("default_color")
    free_stored = bool(stored.get("free_color_access", False))
    stored_sets = [s for s in (stored.get("sets") or []) if isinstance(s, dict)]
    by_id = {str(s.get("set_id")): s for s in stored_sets}
    assignments = [a for a in (stored.get("assignments") or []) if isinstance(a, dict)]
    held = tiers_with_roles(stored.get("role_tier"))
    live = {str(r) for r in live_role_ids}

    # -- The shape of the draft ------------------------------------------------------------
    if not isinstance(sent, dict):
        raise _invalid(None, f"{_field()} could not be read.")
    for name in sent:
        if name not in SAVE_KEYS:
            raise _unknown(None, name)
    default_text = _text(sent.get("default_color_text"), _field("Default color"),
                         DEFAULT_COLOR_TEXT_MAX, None)
    free = _switch(sent.get("free_color_access"), _field("Free colors"), None)
    raw_sets = sent.get("sets")
    if raw_sets is None:
        raw_sets = []
    if not isinstance(raw_sets, list):
        raise _invalid(None, f"{_field()} must list the sets.")
    entries = [_read_entry(i, raw, by_id) for i, raw in enumerate(raw_sets)]
    seen_keys: set = set()
    seen_ids: set = set()
    for entry in entries:
        if entry.key in seen_keys:
            raise _invalid(entry.key, f"{_field()} lists the key '{entry.key}' twice.")
        seen_keys.add(entry.key)
        if entry.id is not None:
            if entry.id in seen_ids:
                raise _invalid(entry.key, f"{_field(entry.title)} is listed twice.")
            seen_ids.add(entry.id)

    # -- The setup gate --------------------------------------------------------------------
    if default_stored is None and (entries or (free is not None and free != free_stored)):
        raise ColorSaveRefused(None, *_setup_required(), "setup_required")

    plan = ColorSavePlan()

    # -- The default color -----------------------------------------------------------------
    if default_text is not None:
        try:
            color = read_default_color(default_text.strip())
        except ColorRefused as refused:
            raise _refused(None, refused) from None
        if color != default_stored:
            plan.config_sets["embed.default_color"] = color
            plan.audit.append((
                "set",
                color_int_to_hex(default_stored) if default_stored is not None else None,
                color_int_to_hex(color),
            ))
            plan.seed = default_stored is None

    # -- Free colors -----------------------------------------------------------------------
    if free is not None and free != free_stored:
        plan.config_sets["embed.free_color_access"] = free
        plan.audit.append(("free_colors_on" if free else "free_colors_off", free_stored, free))
        if free:
            plan.confirmations.append(plain(FREE_CONFIRM_TEXT))

    # -- The sets --------------------------------------------------------------------------
    deleted_ids = {e.id for e in entries if e.deleted and e.id in by_id}
    taken = [s.get("name") or "" for s in stored_sets if str(s.get("set_id")) not in deleted_ids]
    deletes_seen: set = set()

    def _delete_assignment(set_id: str, target_type: str, target: Any) -> None:
        if (set_id, target_type, target) in deletes_seen:
            return
        deletes_seen.add((set_id, target_type, target))
        plan.assignment_deletes.append((set_id, target_type, target))
        plan.audit.append(("remove", f"{target_type}:{target}", None))

    def _add_roles(roles: list) -> None:
        for rid in roles:
            if rid not in plan.added_roles:
                plan.added_roles.append(rid)

    def _too_many_roles(entry: _Entry) -> ColorSaveRefused:
        return ColorSaveRefused(
            entry.key, "Too Many Roles",
            f"{entry.title} can hold at most {SET_ROLE_PICK_MAX} roles, the same as in the "
            "Discord admin panel. Remove some, then save again.",
            "too_many_roles")

    for entry in entries:
        if entry.deleted:
            if entry.id is None:
                continue  # made and dropped in the same draft
            color_set = by_id.get(entry.id)
            if color_set is None:
                raise ColorSaveRefused(entry.key, *SET_NOT_FOUND, "set_not_found")
            plan.set_deletes.append(entry.id)
            plan.audit.append(("delete", color_set.get("name", ""), None))
            plan.confirmations.append(plain(delete_confirm_text(entry.title)))
            continue

        if entry.id is None:
            try:
                new = plan_create(entry.name or "", (entry.colors_text or "").strip(), taken)
            except ColorRefused as refused:
                raise _refused(entry.key, refused) from None
            taken.append(new.name)
            tiers = plan_tier_change([], entry.tiers or [], []).wanted
            roles = plan_role_change([], entry.roles or [], []).wanted
            if len(roles) > SET_ROLE_PICK_MAX:
                raise _too_many_roles(entry)
            plan.set_inserts.append({"key": entry.key, "name": new.name, "colors": new.colors,
                                     "tiers": tiers, "roles": roles})
            plan.audit.append(("create", None, f"{new.name} ({len(new.colors)} colors)"))
            plan.audit += [("assign", None, f"{TARGET_TIER}:{t}") for t in tiers]
            plan.audit += [("assign", None, f"{TARGET_ROLE}:{r}") for r in roles]
            _add_roles(roles)
            if new.failed:
                plan.notices.append(_notice(new.name, lines_skipped_notice(
                    new.name, len(new.colors), new.failed)))
            # A new set holds no tier yet, so every tier it is given is added.
            _refuse_empty_tiers(entry.key, [], tiers, held)
            continue

        color_set = by_id.get(entry.id)
        if color_set is None:
            raise ColorSaveRefused(entry.key, *SET_NOT_FOUND, "set_not_found")
        stored_name = color_set.get("name", "")
        colors = list(color_set.get("colors") or [])

        # Colors: the removal judged on the colors as stored now, then the add on the rest.
        remaining = colors
        if entry.removed:
            try:
                removal = plan_remove(stored_name, colors, entry.removed)
            except ColorRefused as refused:
                raise _refused(entry.key, refused) from None
            remaining = removal.remaining
            plan.audit += [("remove", c.get("name") or color_int_to_hex(c["value"]), None)
                           for c in removal.removed]
            plan.confirmations.append(plain(remove_confirm_text(
                entry.title, len(entry.removed),
                ", ".join(_color_text(c) for c in removal.removed))))
        final = remaining
        add_text = (entry.add_text or "").strip()
        if add_text:
            try:
                added = plan_add_colors(stored_name, remaining, add_text)
            except ColorRefused as refused:
                raise _refused(entry.key, refused) from None
            final = added.colors
            plan.audit.append(("update", len(remaining), len(remaining) + len(added.added)))
            notes = added_with_notes_notice(len(added.added), added.skipped, added.failed)
            if notes is not None:
                plan.notices.append(_notice(entry.title, notes))
        if final != colors:
            plan.color_updates.append({"set_id": entry.id, "colors_before": colors, "colors": final})

        mine = [a for a in assignments if a.get("color_set_id") == entry.id]

        # Tiers and roles: only what the page showed is removed.
        if entry.tiers is not None:
            current = [a.get("target_id") for a in mine if a.get("target_type") == TARGET_TIER]
            change = plan_tier_change(current, entry.tiers, entry.shown_tiers)
            _refuse_empty_tiers(entry.key, current, change.to_add, held)
            for tier in change.to_remove:
                _delete_assignment(entry.id, TARGET_TIER, tier)
            for tier in change.to_add:
                plan.assignment_upserts.append((entry.id, TARGET_TIER, tier))
                plan.audit.append(("assign", None, f"{TARGET_TIER}:{tier}"))
        if entry.roles is not None:
            current = [str(a.get("target_id")) for a in mine if a.get("target_type") == TARGET_ROLE]
            change = plan_role_change(current, entry.roles, entry.shown_roles)
            if len(change.wanted) > SET_ROLE_PICK_MAX and len(change.wanted) > len(entry.shown_roles):
                raise _too_many_roles(entry)
            for rid in change.to_remove:
                _delete_assignment(entry.id, TARGET_ROLE, rid)
            for rid in change.to_add:
                plan.assignment_upserts.append((entry.id, TARGET_ROLE, rid))
                plan.audit.append(("assign", None, f"{TARGET_ROLE}:{rid}"))
            _add_roles(change.to_add)

        # Remove missing: the assignments that no longer do anything, as stored now.
        if entry.remove_missing:
            missing = missing_targets(mine, lambda rid: not str(rid).isdigit() or str(rid) not in live)
            if missing:
                plan.confirmations.append(plain(missing_confirm_text(
                    entry.title, ", ".join(label for _, _, label in missing))))
                for kind in (TARGET_ROLE, TARGET_TIER):
                    for target_type, target, _ in missing:
                        if target_type == kind:
                            _delete_assignment(entry.id, target_type, target)

    return plan


__all__ = [
    "ADD_FAILED",
    "AddPlan",
    "AssignmentChange",
    "CANNOT_SAVE",
    "COLORS_CHANGED",
    "COLORS_TEXT_MAX",
    "COLOR_NOT_FOUND",
    "ColorRefused",
    "ColorSavePlan",
    "ColorSaveRefused",
    "DEFAULT_COLOR_TEXT_MAX",
    "DEFAULT_SAVE_FAILED",
    "DEFAULT_TIER_PRESETS",
    "FREE_CONFIRM_TEXT",
    "FREE_OFF_STATUS",
    "FREE_ON_STATUS",
    "FREE_SAVE_FAILED",
    "MAX_COLORS_PER_SET",
    "MIN_COLORS_PER_SET",
    "NAME_TOO_SHORT",
    "NO_VALID_COLORS",
    "NewSet",
    "REMOVE_FAILED",
    "RETRY_TEXT",
    "RemovePlan",
    "SAVE_KEYS",
    "SETUP_TEXT",
    "SET_KEYS",
    "SET_NAME_MAX",
    "SET_NAME_MIN",
    "SET_NOT_FOUND",
    "SET_ROLE_PICK_MAX",
    "SLOW_DOWN",
    "TARGET_ROLE",
    "TARGET_TIER",
    "UNNAMED_SET",
    "UNREADABLE_TEXT",
    "added_with_notes_notice",
    "already_present",
    "cannot_remove",
    "check_keeps_one",
    "check_name_free",
    "check_name_length",
    "check_new_set_size",
    "create_failed",
    "delete_confirm_text",
    "delete_failed",
    "deleted_role_label",
    "failed_missing_body",
    "failed_roles_body",
    "failed_tiers_body",
    "free_status_text",
    "invalid_color",
    "lines_skipped_notice",
    "missing_confirm_text",
    "missing_targets",
    "name_already_used",
    "normalize_colors",
    "pick_removal",
    "plan_add",
    "plan_add_colors",
    "plan_color_save",
    "plan_create",
    "plan_remove",
    "plan_role_change",
    "plan_tier_change",
    "read_colors",
    "read_default_color",
    "remove_confirm_text",
    "seed_presets",
    "taken_name",
    "target_tier_label",
    "too_many_added",
    "too_many_new",
    "unknown_tier_label",
]
