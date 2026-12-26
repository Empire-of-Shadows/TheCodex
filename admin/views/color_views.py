"""
Color Set Panel Views - Discord Components v2 items for the Color Sets section.

Color Sets is a section of the Embed Settings page (2026-12-18; it used to open
screens of its own): picking it in the page's dropdown draws these items on the same
message. ``admin/actions/color_set_nodes.py`` holds the state (which set is open,
which page, what waits for a confirm) and decides what to draw; the builders here
turn that state into components and wire each one to the callback they are given:

  - build_setup_items          first run: the server default color comes first
  - build_main_select_row      the section's dropdown: Default color, Free colors,
                               one option per set (a page of them), Create a set
  - build_sets_pager_row       Previous / Next when the sets do not fit one dropdown
  - build_free_color_items     the On / Off buttons
  - build_set_items            an open set: its colors (paged), a tier multi-select
                               and Add colors / Remove colors / Roles / Delete
  - build_remove_colors_items  a multi-select of the colors on the current page
  - build_roles_items          a role select pre-filled with the set's roles
  - build_confirm_items        a confirm prompt drawn inside the section
  - build_retry_items          Try Again for a form that was not saved
  - DefaultColorModal / ColorSetCreateModal / ColorAddModal   the forms
"""

from __future__ import annotations

import uuid
from typing import Awaitable, Callable, List, Optional

import discord

from ..auth import ensure_panel_access
from .base import SupportAwareModal, cid
from .panel_engine import NOT_SET
from Features.ce_utilities.color_normalizer import color_int_to_hex
from storage.settings.color_rules import (
    COLORS_TEXT_MAX,
    DEFAULT_COLOR_TEXT_MAX,
    MAX_COLORS_PER_SET,
    SET_NAME_MAX,
    SET_NAME_MIN,
    SETUP_TEXT,
    UNNAMED_SET,
    free_status_text,
)
from storage.settings.embed_rules import TIERS, tier_label
from storage.settings.layout import part_label


# -- Constants -----------------------------------------------------------------

# Tier targets, declared once (storage/settings/embed_rules.py, the layout's labels)
TIER_NAMES = list(TIERS)
TIER_LABELS = {t: tier_label(t) for t in TIER_NAMES}

# The two values of the section that are settings, by their layout labels (round J4).
DEFAULT_COLOR_LABEL = part_label("embed_settings/color_tiers", "embed.default_color")
#: The default color form's title, the first time (its button too) and once one is set.
SET_DEFAULT_COLOR = f"Set {DEFAULT_COLOR_LABEL}"
CHANGE_DEFAULT_COLOR = f"Change {DEFAULT_COLOR_LABEL}"
FREE_COLORS_LABEL = part_label("embed_settings/color_tiers", "embed.free_color_access")

# Discord's ceiling on a dropdown's options and on a select's picks.
SELECT_OPTION_LIMIT = 25
# The section's dropdown always holds Default color, Free colors and Create a set,
# so a page of it holds this many sets.
SETS_PER_PAGE = SELECT_OPTION_LIMIT - 3
# Colors listed (and offered for removal) per page of an open set.
COLORS_PER_PAGE = SELECT_OPTION_LIMIT
# The member-facing color picker (``embed_confirm.py``) shows MAX_COLORS_PER_SET colors
# of a set, so a set may not be given more from the panel (declared in
# storage/settings/color_rules.py, pinned equal to the builder's MAX_SELECT_OPTIONS).

# The fixed entries of the section's dropdown. A set's value is its id (a hex
# ObjectId), which can never start with a colon.
OPT_DEFAULT = ":default"
OPT_FREE = ":free"
OPT_CREATE = ":create"

_OPTION_TEXT_LIMIT = 100
# A color's name as shown in the section. Kept short so 25 colors, the page above
# and a confirm still fit Discord's 4000 characters of text per message.
_COLOR_NAME_LIMIT = 32

Callback = Callable[[discord.Interaction], Awaitable[None]]


def _nonce() -> str:
    """A fresh custom-id suffix for a select on every draw, so a refused pick never
    stays highlighted (the engine's own dropdowns follow the same rule)."""
    return uuid.uuid4().hex[:8]


def _button(label: str, action: str, callback: Callback, *,
            style: discord.ButtonStyle = discord.ButtonStyle.secondary,
            disabled: bool = False) -> discord.ui.Button:
    button = discord.ui.Button(
        label=label, style=style, custom_id=cid("color_sets", action), disabled=disabled,
    )
    button.callback = callback
    return button


def _row(*items: discord.ui.Item) -> discord.ui.ActionRow:
    row = discord.ui.ActionRow()
    for item in items:
        row.add_item(item)
    return row


def color_label(color: dict) -> str:
    """``Name (#HEX)``, or the hex alone for a color stored without a name."""
    hex_str = color_int_to_hex(color["value"])
    name = (color.get("name") or "")[:_COLOR_NAME_LIMIT]
    return f"{name} ({hex_str})" if name else hex_str


def _color_line(color: dict) -> str:
    hex_str = color_int_to_hex(color["value"])
    name = (color.get("name") or "")[:_COLOR_NAME_LIMIT]
    return f"- **{name}** `{hex_str}`" if name else f"- `{hex_str}`"


def page_count(total: int, per_page: int) -> int:
    return max(1, -(-total // per_page))


# -- Modals --------------------------------------------------------------------

class DefaultColorModal(SupportAwareModal):
    """Modal to set or change the server default color (one color, always available to all members)."""

    color_input = discord.ui.TextInput(
        label=DEFAULT_COLOR_LABEL,
        # Only what color_normalizer reads: a hex code (6 or 3 digits, # optional)
        # or rgb(). Color names are not accepted.
        placeholder="A hex code like #FF0000 or #F00, or rgb(255, 0, 0)",
        required=True,
        max_length=DEFAULT_COLOR_TEXT_MAX,
    )

    def __init__(
        self,
        callback: Callable[[discord.Interaction, str], Awaitable[None]],
        *,
        title: str = SET_DEFAULT_COLOR,
        current_hex: str = "",
    ):
        super().__init__(title=title)
        self._callback = callback
        if current_hex:
            self.color_input.default = current_hex

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # A form submit does not pass through the panel's press check: access is
        # checked here, on the submit's own member, before anything is saved.
        if not await ensure_panel_access(interaction, where="default color form"):
            return
        await self._callback(interaction, self.color_input.value.strip())


class ColorSetCreateModal(SupportAwareModal, title="Create a set"):
    """Modal to create a new color set (name + initial named colors).

    ``name`` / ``colors`` pre-fill the boxes (Try Again after a refused submit)."""

    name_input = discord.ui.TextInput(
        label="Set Name",
        placeholder="e.g. Premium Colors, Staff Palette",
        required=True,
        # Discord counts spaces; the real rule is judged on the trimmed name
        # (color_rules.check_name_length).
        min_length=SET_NAME_MIN,
        max_length=SET_NAME_MAX,
    )
    colors_input = discord.ui.TextInput(
        label="Colors (one per line: Name: #HEX or rgb())",
        placeholder="Crimson Red: #DC143C\nOcean Blue: rgb(0, 100, 200)\nGold: #FFD700",
        required=True,
        max_length=COLORS_TEXT_MAX,
        style=discord.TextStyle.paragraph,
    )

    def __init__(
        self,
        callback: Callable[[discord.Interaction, str, str], Awaitable[None]],
        *,
        name: str = "",
        colors: str = "",
    ):
        super().__init__()
        self._callback = callback
        if name:
            self.name_input.default = name[:SET_NAME_MAX]
        if colors:
            self.colors_input.default = colors[:COLORS_TEXT_MAX]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # Checked on the submit's own member (see DefaultColorModal.on_submit).
        if not await ensure_panel_access(interaction, where="create color set form"):
            return
        await self._callback(
            interaction,
            self.name_input.value.strip(),
            self.colors_input.value.strip(),
        )


class ColorAddModal(SupportAwareModal, title="Add Colors"):
    """Modal to add more named colors to an existing color set.

    ``colors`` pre-fills the box (Try Again after a refused submit)."""

    colors_input = discord.ui.TextInput(
        label="Colors (one per line: Name: #HEX or rgb())",
        placeholder="Crimson Red: #DC143C\nOcean Blue: rgb(0, 100, 200)",
        required=True,
        max_length=COLORS_TEXT_MAX,
        style=discord.TextStyle.paragraph,
    )

    def __init__(
        self,
        callback: Callable[[discord.Interaction, str], Awaitable[None]],
        *,
        colors: str = "",
    ):
        super().__init__()
        self._callback = callback
        if colors:
            self.colors_input.default = colors[:COLORS_TEXT_MAX]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # Checked on the submit's own member (see DefaultColorModal.on_submit).
        if not await ensure_panel_access(interaction, where="add colors form"):
            return
        await self._callback(interaction, self.colors_input.value.strip())


# -- Section items ---------------------------------------------------------------
# The section's words (SETUP_TEXT, the Free colors lines) are declared once in
# storage/settings/color_rules.py.


def build_setup_items(on_set_default: Callback) -> List[discord.ui.Item]:
    """First run: the setup text and the set default color button, and nothing else."""
    return [
        discord.ui.TextDisplay(SETUP_TEXT),
        _row(_button(SET_DEFAULT_COLOR, "set_default", on_set_default,
                     style=discord.ButtonStyle.green)),
    ]


def build_main_select_row(
    *,
    section_custom_id: str,
    page_sets: list[dict],
    set_descriptions: dict[str, str],
    default_hex: Optional[str],
    free_on: bool,
    open_value: Optional[str],
    page: int,
    pages: int,
    on_pick: Callable[[discord.Interaction, str], Awaitable[None]],
) -> discord.ui.ActionRow:
    """The section's dropdown. Only an entry drawn open under it (Free colors or a
    set) is marked; the two forms stay unmarked so they can be picked again."""
    options = [
        discord.SelectOption(
            label=DEFAULT_COLOR_LABEL, value=OPT_DEFAULT, description=default_hex or NOT_SET,
        ),
        discord.SelectOption(
            label=FREE_COLORS_LABEL, value=OPT_FREE,
            description="Enabled" if free_on else "Disabled",
            default=open_value == OPT_FREE,
        ),
    ]
    for color_set in page_sets:
        set_id = color_set["set_id"]
        options.append(discord.SelectOption(
            label=(color_set.get("name") or UNNAMED_SET)[:_OPTION_TEXT_LIMIT],
            value=set_id,
            description=set_descriptions.get(set_id, "")[:_OPTION_TEXT_LIMIT] or None,
            default=open_value == set_id,
        ))
    options.append(discord.SelectOption(
        label="Create a set", value=OPT_CREATE,
        description=f"Name it and list up to {MAX_COLORS_PER_SET} colors",
    ))
    placeholder = "Pick a setting or a set..."
    if pages > 1:
        placeholder = f"Pick a setting or a set (sets page {page + 1} of {pages})..."
    select = discord.ui.Select(
        placeholder=placeholder,
        custom_id=f"{section_custom_id}:{_nonce()}",
        options=options,
    )

    async def _picked(interaction: discord.Interaction) -> None:
        await on_pick(interaction, interaction.data["values"][0])

    select.callback = _picked
    return _row(select)


def build_sets_pager_row(page: int, pages: int, on_prev: Callback, on_next: Callback) -> discord.ui.ActionRow:
    return _row(
        _button("Previous sets", "sets_prev", on_prev, disabled=page <= 0),
        _button("Next sets", "sets_next", on_next, disabled=page >= pages - 1),
    )


def build_free_color_items(free_on: bool, on_on: Callback, on_off: Callback) -> List[discord.ui.Item]:
    return [
        discord.ui.TextDisplay(free_status_text(free_on)),
        _row(
            _button("Enable", "free_on", on_on,
                    style=discord.ButtonStyle.success if free_on else discord.ButtonStyle.secondary,
                    disabled=free_on),
            _button("Disable", "free_off", on_off, disabled=not free_on),
        ),
    ]


def build_set_items(
    *,
    color_set: dict,
    colors_page: int,
    tiers: list[str],
    roles_text: str,
    on_tiers: Callable[[discord.Interaction, list], Awaitable[None]],
    on_prev_colors: Callback,
    on_next_colors: Callback,
    on_add: Callback,
    on_remove: Callback,
    on_roles: Callback,
    on_delete: Callback,
    missing_text: str = "",
    on_remove_missing: Optional[Callback] = None,
) -> List[discord.ui.Item]:
    """An open set: its colors (a page of them), the tier multi-select, and its buttons.

    ``missing_text`` / ``on_remove_missing``: the set's assignments that no longer do
    anything (deleted roles, unknown tier ids), listed under its roles, and the
    Remove missing button that clears them (after a confirm). Both or neither."""
    colors = color_set.get("colors", [])
    count = len(colors)
    name = color_set.get("name") or UNNAMED_SET
    pages = page_count(count, COLORS_PER_PAGE)
    start = colors_page * COLORS_PER_PAGE
    shown = colors[start:start + COLORS_PER_PAGE]

    lines = [f"**{name}** - {count} color{'' if count == 1 else 's'}", f"Roles: {roles_text}"]
    if missing_text:
        lines.append(f"No longer in effect: {missing_text}")
    if shown:
        lines.extend(_color_line(c) for c in shown)
    else:
        lines.append("No colors in this set yet.")
    if pages > 1:
        lines.append(f"-# Showing colors {start + 1}-{start + len(shown)} of {count}.")
    if count > MAX_COLORS_PER_SET:
        lines.append(
            f"-# Members can only pick from the first {MAX_COLORS_PER_SET} colors of this set. "
            "Remove some so every color can be picked."
        )
    items: List[discord.ui.Item] = [discord.ui.TextDisplay("\n".join(lines))]

    if pages > 1:
        items.append(_row(
            _button("Previous colors", "colors_prev", on_prev_colors, disabled=colors_page <= 0),
            _button("Next colors", "colors_next", on_next_colors, disabled=colors_page >= pages - 1),
        ))

    tier_select = discord.ui.Select(
        placeholder="Pick the tiers that can use this set...",
        custom_id=f'{cid("color_sets", "tiers")}:{_nonce()}',
        min_values=0,
        max_values=len(TIER_NAMES),
        options=[
            discord.SelectOption(label=TIER_LABELS[t], value=t, default=t in tiers)
            for t in TIER_NAMES
        ],
    )

    async def _tiers_picked(interaction: discord.Interaction) -> None:
        await on_tiers(interaction, list(interaction.data.get("values", [])))

    tier_select.callback = _tiers_picked
    items.append(_row(tier_select))
    set_buttons = [
        _button("Add colors", "add", on_add),
        _button("Remove colors", "remove", on_remove, disabled=not colors),
        _button("Roles", "roles", on_roles, style=discord.ButtonStyle.primary),
        _button("Delete", "delete", on_delete, style=discord.ButtonStyle.danger),
    ]
    if on_remove_missing is not None:
        set_buttons.append(_button("Remove missing", "remove_missing", on_remove_missing))
    items.append(_row(*set_buttons))
    return items


def build_remove_colors_items(
    *,
    set_name: str,
    colors: list[dict],
    colors_page: int,
    on_pick: Callable[[discord.Interaction, list], Awaitable[None]],
) -> List[discord.ui.Item]:
    """A multi-select of the colors on the current page; the values are the colors'
    places in the whole set, so a pick is unambiguous even with repeated values."""
    start = colors_page * COLORS_PER_PAGE
    shown = colors[start:start + COLORS_PER_PAGE]
    select = discord.ui.Select(
        placeholder="Pick the colors to remove...",
        custom_id=f'{cid("color_sets", "remove_pick")}:{_nonce()}',
        min_values=1,
        max_values=len(shown),
        options=[
            discord.SelectOption(label=color_label(c)[:_OPTION_TEXT_LIMIT], value=str(start + i))
            for i, c in enumerate(shown)
        ],
    )

    async def _picked(interaction: discord.Interaction) -> None:
        await on_pick(interaction, list(interaction.data.get("values", [])))

    select.callback = _picked
    text = f"Pick the colors to remove from **{set_name}**. Nothing is removed until you confirm."
    if len(colors) > COLORS_PER_PAGE:
        text += " Use Previous colors / Next colors for the rest."
    return [discord.ui.TextDisplay(text), _row(select)]


def build_roles_items(
    *,
    set_name: str,
    shown_role_ids: list[str],
    hidden_count: int,
    hidden_roles_text: str,
    on_save: Callable[[discord.Interaction, list], Awaitable[None]],
) -> List[discord.ui.Item]:
    """A role select pre-filled with the set's roles (Discord shows at most 25).

    ``hidden_count`` / ``hidden_roles_text``: the role assignments the select cannot
    show, which a save from it never removes."""
    lines = [
        f"**Roles for {set_name}**\n"
        "Members with any of these roles can use this set's colors, whatever their tier. "
        "Add or remove roles here; it saves as you pick."
    ]
    if hidden_count:
        lines.append(
            f"This set is on {len(shown_role_ids) + hidden_count} roles, more than the "
            f"{SELECT_OPTION_LIMIT} the picker can show. The picker holds the first "
            f"{len(shown_role_ids)}; these stay on the set whatever you pick here: "
            + hidden_roles_text
        )
    select = discord.ui.RoleSelect(
        placeholder="Pick the roles that can use this set...",
        custom_id=f'{cid("color_sets", "roles_pick")}:{_nonce()}',
        min_values=0,
        max_values=SELECT_OPTION_LIMIT,
        default_values=[discord.Object(id=int(rid)) for rid in shown_role_ids],
    )

    async def _picked(interaction: discord.Interaction) -> None:
        data = interaction.data or {}
        picked = list(data.get("values") or data.get("resolved", {}).get("roles", {}).keys())
        await on_save(interaction, picked)

    select.callback = _picked
    return [discord.ui.TextDisplay("\n\n".join(lines)), _row(select)]


def build_confirm_items(
    text: str,
    *,
    confirm_label: str,
    action: str,
    on_confirm: Callback,
    on_cancel: Callback,
    confirm_style: discord.ButtonStyle = discord.ButtonStyle.danger,
) -> List[discord.ui.Item]:
    return [
        discord.ui.TextDisplay(text),
        _row(
            _button(confirm_label, f"{action}_confirm", on_confirm, style=confirm_style),
            _button("Cancel", f"{action}_cancel", on_cancel),
        ),
    ]


def build_retry_items(text: str, on_retry: Callback) -> List[discord.ui.Item]:
    return [
        discord.ui.TextDisplay(text),
        _row(_button("Try Again", "retry", on_retry, style=discord.ButtonStyle.primary)),
    ]
