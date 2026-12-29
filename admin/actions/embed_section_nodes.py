"""
Embed Settings sections: a child menu drawn as a section of its parent's page.

Embed Settings used to open Role Tier Mapping, Description Limits and Feature Access
as pages of their own, each with a dropdown of its settings and a Back button. Now
(2026-12-18) each is an ``inline_action`` entry of the Embed Settings page: picking it
from the page's dropdown adds a section to the same message, holding a SECOND dropdown
of that menu's settings (the tiers, the limits, the features). Picking one of those
draws its value picker under it (a role or option picker) or opens its form (a text
box), and the page stays where it is.

``MenuSection`` is generic: it is driven by an existing child menu ``PanelNode`` (in
``panel_configs.py``: ``ROLE_TIER_CONFIG``, ``DESCRIPTION_LIMITS_CONFIG``,
``FEATURE_ACCESS_CONFIG``), so those menus stay the single definition of their leaves.
It does not re-implement a picker or a form: a picker child is drawn by the engine's
``cog._show_select`` with an adapter host (``_picker_host``), and a text box child goes
through the engine's ``cog._handle_inline_modal``. The engine's save, Clear, Create Role,
cooldown, permission checks, audit, cache invalidation, ``post_save_hook`` and refusal
redraws therefore run exactly as they did on the old pages. Audit entries keep the
menu's key as their section (``role_tiers``, ``description_limits``, ``feature_access``)
because the menu is passed as the picker's parent, as the old page did.

Where there is no host (``ctx.inline_host`` is None: the entry opened from a menu that
does not draw inline), the same items are drawn on a screen of their own with a Back
button, so the node works wherever it is mounted.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Awaitable, Callable, List, Optional

import discord

from storage.log import get_logger
from storage.settings.config_manager import get_config_manager
from storage.settings.embed_rules import (
    added_tiers_without_roles,
    feature_tiers_refusal,
    tier_clear_refusal,
    tier_uses_unchecked,
    tiers_with_roles,
)

from ..views.panel_engine import NOT_SET, PICKER_KINDS, ActionContext, PanelNode, validate_panel
from ..views.base import (
    AdminLayoutBuilder,
    build_failure_notice_layout,
    build_notice_layout,
    cid,
    editable_container,
    readonly_container,
)
from ..settings.setup_gatekeeper import setup_gatekeeper
from . import color_set_actions

logger = get_logger("EmbedSectionNodes")

# Discord's cap on a select option's description.
OPTION_TEXT_LIMIT = 100

# The child kinds a section can draw: an engine value picker, or a text box (form).
_SECTION_KINDS = frozenset(PICKER_KINDS) | {"modal_input"}

# The engine's on_select answers first for every child kind except these, whose
# handler answers the press itself (a form opens with send_modal). Mirrors
# ``admin_cog._ANSWERS_ITSELF_KINDS`` for the kinds a section can hold.
_ANSWERS_ITSELF_KINDS = frozenset({"modal_input"})

_LOCKED_DEFAULT = "Required settings must be configured before accessing this option."


def fit_option_text(parts: List[str], *, limit: int = OPTION_TEXT_LIMIT) -> str:
    """``parts`` joined with commas, cut to fit a select option's description.

    Whole parts only: when they do not all fit, as many as fit are kept and the rest
    are counted (``@A, @B, +3 more``). A single part longer than the limit is cut
    with ``...``. Never longer than ``limit``."""
    joined = ", ".join(parts)
    if len(joined) <= limit:
        return joined
    for keep in range(len(parts) - 1, 0, -1):
        text = f"{', '.join(parts[:keep])}, +{len(parts) - keep} more"
        if len(text) <= limit:
            return text
    first = parts[0] if parts else ""
    return first[: limit - 3] + "..." if len(first) > limit else first


async def fresh_embed_section(guild_id: int) -> Optional[dict]:
    """The server's ``embed`` section read past every cache (``use_cache=False``: not the
    setup gate's 120 s answers nor the config's 30 s copy), for a save judged on the
    tiers that hold a role NOW; None when the read failed (a failed read judges nothing,
    as the setup gates fail open; the write after it reports its own failure)."""
    gcm = await get_config_manager()
    config = await gcm.get_config(guild_id, use_cache=False)
    if getattr(config, "_load_failed", False):
        return None
    return config.embed if isinstance(config.embed, dict) else {}


async def refused_tiers(
    guild_id: int, wanted: list, stored_of: Callable[[dict], list],
) -> list:
    """The tiers a panel save ADDS (in ``wanted``, not in what ``stored_of(embed)`` gives
    for the fresh ``embed`` section) that hold no role now, judged on fresh state (owner
    ruling 2026-12-23, confirmed 2026-12-24: such a save is refused with its reason).
    Empty when the save may go through or the state could not be read. The setup gate's
    cached answer for each refused tier is dropped, so the tier limit's gate on pick asks
    again."""
    embed = await fresh_embed_section(guild_id)
    if embed is None:
        return []
    stored = stored_of(embed)
    stored = stored if isinstance(stored, list) else []
    empty = added_tiers_without_roles(stored, wanted, tiers_with_roles(embed.get("role_tier")))
    for tier in empty:
        setup_gatekeeper.invalidate_tier(guild_id, tier)
    return empty


async def refused_feature_tiers(
    guild_id: int, wanted: list, stored_of: Callable[[dict], list],
) -> Optional[tuple]:
    """The Feature Access picker's refusal of ``wanted``, ``(title, body)``, or None when
    the save may go through or the state could not be read: ``embed_rules.
    feature_tiers_refusal`` on ONE fresh read of the ``embed`` section (a tier the save
    adds that holds no role; else a changed list left with no tier that holds one, which
    would read as open to everyone; owner rulings 2026-12-23 and 2026-12-24). The setup
    gate's cached answer for each tier of a refused pick that holds no role is dropped."""
    embed = await fresh_embed_section(guild_id)
    if embed is None:
        return None
    stored = stored_of(embed)
    stored = stored if isinstance(stored, list) else []
    held = tiers_with_roles(embed.get("role_tier"))
    refusal = feature_tiers_refusal(stored, wanted, held)
    if refusal is not None:
        for tier in wanted:
            if tier not in held:
                setup_gatekeeper.invalidate_tier(guild_id, tier)
    return refusal


async def tier_clear_check(guild_id: int, tier: str) -> Optional[discord.ui.LayoutView]:
    """A Role Tier Mapping picker's ``clear_check`` (the admin engine asks it before the
    Clear writes; owner ruling 2026-12-24, "last-role removal in"): the Clear of ``tier``'s
    roles is refused "Tier Still In Use" while the tier holds a role NOW and something still
    uses it (its description limit, a Feature Access entry, a color set given to it), in
    the dashboard's words (``embed_rules.tier_clear_refusal``). Judged on fresh state: the
    ``embed`` section with ``use_cache=False`` and the color sets through
    ``color_set_actions.tier_color_set_names``, read only when the tier holds a role. A read that fails REFUSES
    the Clear with the "Could Not Check" failure notice (failing closed, unlike the
    pickers' save checks: a Clear let through blind could leave a feature limited to a tier
    nobody holds, which reads as open to everyone)."""
    embed = await fresh_embed_section(guild_id)
    if embed is None:
        return build_failure_notice_layout(*tier_uses_unchecked(tier))
    if tier not in tiers_with_roles(embed.get("role_tier")):
        return None
    names = await color_set_actions.tier_color_set_names(guild_id)
    if names is None:
        return build_failure_notice_layout(*tier_uses_unchecked(tier))
    refusal = tier_clear_refusal(tier, embed, names.get(tier, []))
    return build_notice_layout(*refusal) if refusal is not None else None


@dataclass
class SectionSpec:
    """What one section shows around its menu's leaves.

    key / label:        the entry on the parent page (the action node's own).
    menu:               the child menu whose leaves are listed in the second dropdown.
    intro:              one line under the section's name.
    placeholder:        the second dropdown's placeholder.
    option_description: sync ``(guild, child, stored_values) -> str``: the option's
                        description in the second dropdown (cut to 100 characters).
    help_label / help_text: optional button in the section that answers with
                        ``help_text`` privately (an ephemeral reply).
    """

    key: str
    label: str
    menu: PanelNode
    intro: str
    placeholder: str
    option_description: Callable[[discord.Guild, PanelNode, list], str]
    help_label: Optional[str] = None
    help_text: Optional[str] = None
    #: Optional async ``(guild) -> str``: a line under the intro, from stored values.
    current_text: Optional[Callable[[discord.Guild], Awaitable[str]]] = None


class MenuSection:
    """One open section: the second dropdown, and the picker open under it (if any).

    ``open_key`` / ``_picker_owner`` are the leaf whose picker is drawn open and the
    ``_show_select`` draw that opened it (its async ``() -> picker items`` built from
    stored values). ``items`` is this section's owner on the parent page: the SAME
    object on every call (stored once), because the page recognises the open section
    by identity. Calling it rebuilds the section from STORED values: the second
    dropdown, and the open picker's own stored block. A menu with one setting, a picker,
    has no second dropdown: the section opens with that picker drawn.
    """

    def __init__(self, cog, guild: discord.Guild, ctx: ActionContext, spec: SectionSpec):
        self.cog = cog
        self.guild = guild
        self.ctx = ctx
        self.spec = spec
        self.menu = spec.menu
        self.open_key: Optional[str] = None
        self._picker_owner: Optional[Callable[[], Awaitable[list]]] = None
        # ONE object for the life of the section (a bound method is a new object on
        # every attribute access).
        self._owner = self.items
        #: The page has not drawn this section yet (``open``).
        self._first_draw = False

    # -- building ----------------------------------------------------------------------

    @property
    def _inline(self) -> bool:
        return getattr(self.ctx, "inline_host", None) is not None

    def _close_picker(self) -> None:
        self.open_key = None
        self._picker_owner = None

    async def _option_text(self, child: PanelNode) -> str:
        try:
            values = list(await child.get_values(self.guild.id)) if child.get_values else []
            text = self.spec.option_description(self.guild, child, values)
        except Exception:
            logger.exception("Could not read %s for the %s dropdown", child.key, self.spec.key)
            text = "Could not read the current value"
        text = text or NOT_SET
        return text if len(text) <= OPTION_TEXT_LIMIT else text[: OPTION_TEXT_LIMIT - 3] + "..."

    async def _dropdown_row(self) -> discord.ui.ActionRow:
        options = []
        for key, child in self.menu.children.items():
            options.append(discord.SelectOption(
                label=child.label,
                value=key,
                description=await self._option_text(child),
                # Only an open picker is marked: a form child stays unmarked so it can
                # be picked again (a marked option does not fire when re-picked).
                default=(key == self.open_key and child.kind in PICKER_KINDS),
            ))
        select = discord.ui.Select(
            placeholder=self.spec.placeholder,
            # A fresh id on every draw, so a refused pick never stays highlighted
            # (the engine's own dropdowns follow the same rule).
            custom_id=f'{cid("embed", "section", self.spec.key)}:{uuid.uuid4().hex[:8]}',
            options=options,
        )

        async def _picked(interaction: discord.Interaction):
            await self._on_pick(interaction, interaction.data["values"][0])

        select.callback = _picked
        row = discord.ui.ActionRow()
        row.add_item(select)
        return row

    def _help_row(self) -> Optional[discord.ui.ActionRow]:
        if not (self.spec.help_label and self.spec.help_text):
            return None
        button = discord.ui.Button(
            label=self.spec.help_label,
            style=discord.ButtonStyle.secondary,
            custom_id=cid("embed", "help", self.spec.key),
        )
        button.callback = self._on_help
        row = discord.ui.ActionRow()
        row.add_item(button)
        return row

    def _only_picker(self) -> Optional[PanelNode]:
        """The menu's one setting when it is a picker, else None."""
        children = list(self.menu.children.values())
        return children[0] if len(children) == 1 and children[0].kind in PICKER_KINDS else None

    async def _items_with(self, picker_items: Optional[list]) -> List[discord.ui.Item]:
        text = f"**{self.spec.label}**\n{self.spec.intro}"
        if self.spec.current_text is not None:
            current = await self.spec.current_text(self.guild)
            text += f"\n\n{current}" if current else ""
        items: List[discord.ui.Item] = [discord.ui.TextDisplay(text)]
        # With its one picker closed (it could not be drawn) the dropdown is the way back.
        if self._only_picker() is None or not picker_items:
            items.append(await self._dropdown_row())
        if picker_items:
            items.extend(picker_items)
        help_row = self._help_row()
        if help_row is not None:
            items.append(help_row)
        return items

    async def items(self) -> List[discord.ui.Item]:
        """The section from STORED values (the owner the parent page redraws with)."""
        picker_items = None
        if self.open_key is not None and self._picker_owner is not None:
            try:
                picker_items = await self._picker_owner()
            except Exception:
                logger.exception("Could not redraw the open %s picker in %s", self.open_key, self.spec.key)
                self._close_picker()
        return await self._items_with(picker_items)

    async def _page(self, items: List[discord.ui.Item], opening: bool) -> discord.ui.LayoutView:
        """The parent page with ``items`` as this section, or a screen of its own."""
        opening, self._first_draw = opening or self._first_draw, False
        if self._inline:
            return await self.ctx.inline_host(items, self._owner, opening)
        builder = AdminLayoutBuilder()
        builder.add_header(f"## {self.spec.label}")
        builder.add_item(editable_container(*items))
        builder.add_item(self._back_row())
        return builder.build()

    def _back_row(self) -> discord.ui.ActionRow:
        async def _back(ci: discord.Interaction):
            parent = self.ctx.parent_node
            if parent is not None:
                await self.cog._ack_navigation(ci, parent)
                await self.cog._navigate_to(
                    ci, parent, self.guild, parent_node=self.ctx.grandparent_node,
                    edit=True, refresh_parent=self.ctx.refresh_parent, session=self.ctx.session,
                )
            else:
                await ci.response.edit_message(view=AdminLayoutBuilder().add_text("Closed.").build())

        back = discord.ui.Button(
            label=self.ctx.back_label or "Back",
            style=discord.ButtonStyle.secondary,
            custom_id=cid("embed", "back", self.spec.key),
        )
        back.callback = _back
        row = discord.ui.ActionRow()
        row.add_item(back)
        return row

    # -- drawing -----------------------------------------------------------------------

    async def draw(self, interaction: discord.Interaction, *, opening: bool = False) -> None:
        """Draw the section in place. The press is answered first; the first draw of
        a standalone screen follows ``ctx.edit`` instead, since it may be a new message."""
        edit = True if (self._inline or not opening) else bool(self.ctx.edit)
        if edit:
            await self.cog._ack(interaction, self.spec.key)
        view = self.cog._rebind_session_view(self.ctx.session, await self._page(await self.items(), opening))
        await self.cog._send_or_edit(interaction, view, edit)

    async def open(self, interaction: discord.Interaction) -> None:
        """The first draw."""
        only = self._only_picker()
        if only is None or not self._inline:
            await self.draw(interaction, opening=True)
            return
        await self.cog._ack(interaction, self.spec.key)
        self._first_draw = True
        await self._open_picker(interaction, only)

    async def _picker_host(self, node_key: str, picker_items: list, owner, opening: bool) -> discord.ui.LayoutView:
        """``inline_host`` handed to ``cog._show_select`` for a leaf of this section.

        Same rule as the engine's own page host: the first draw (``opening``) makes
        it the open picker; a later draw from a picker that is no longer the open one
        (a save that finished after the admin picked another tier) draws the section
        with the picker open NOW, never the old one again."""
        if opening:
            self.open_key = node_key
            self._picker_owner = owner
            items = await self._items_with(picker_items)
        elif self._picker_owner is not None and self._picker_owner is owner:
            items = await self._items_with(picker_items)
        else:
            items = await self.items()
        return await self._page(items, opening=False)

    async def _rebuild(self) -> discord.ui.LayoutView:
        """The page with this section open, from stored values (a form's redraw)."""
        return await self._page(await self.items(), opening=False)

    async def _redraw(self, interaction: discord.Interaction) -> None:
        await self.cog._ack(interaction, f"{self.spec.key} section")
        view = self.cog._rebind_session_view(self.ctx.session, await self._rebuild())
        await self.cog._send_or_edit(interaction, view, True)

    # -- presses -----------------------------------------------------------------------

    async def _on_pick(self, interaction: discord.Interaction, child_key: str) -> None:
        """A leaf picked in the second dropdown: the engine's on_select order (answer
        first unless a form opens, lock check, pre_check, then open)."""
        child = self.menu.children.get(child_key)
        if child is None:
            return
        if child.kind not in _ANSWERS_ITSELF_KINDS:
            await self.cog._ack(interaction, child_key)

        if child_key in await self.cog._compute_locked_keys(self.menu, self.guild.id):
            await self.cog._ack(interaction, f"{child_key} (locked)")
            await self._redraw(interaction)
            await interaction.followup.send(
                view=build_notice_layout("Setting Locked", self.menu.lock_reason or _LOCKED_DEFAULT),
                ephemeral=True,
            )
            return

        if child.pre_check:
            denied = await child.pre_check(interaction, self.guild.id)
            if denied is not None:
                await self._redraw(interaction)
                await interaction.followup.send(view=denied, ephemeral=True)
                return

        if child.kind in PICKER_KINDS:
            await self._open_picker(interaction, child)
            return

        # A form: it opens over the page, so no picker stays open behind it, and its
        # save redraws the page with this section (and nothing picked) through
        # _rebuild.
        self._close_picker()
        await self.cog._handle_inline_modal(
            interaction, child, self.menu, self.guild,
            rebuild=self._rebuild,
            refresh_parent=self.ctx.refresh_parent,
            session=self.ctx.session,
        )

    async def _open_picker(self, interaction: discord.Interaction, child: PanelNode) -> None:
        """Draw ``child``'s engine picker under the second dropdown. If it cannot be
        drawn, the section is redrawn closed and a failure notice still answers."""
        try:
            await self.cog._show_select(
                interaction, child, self.guild, self.menu, self.ctx.parent_node, True, "Back",
                self.ctx.refresh_parent, self.ctx.session, inline_host=self._picker_host,
            )
            return
        except Exception:
            logger.exception("Could not open the %s picker in %s", child.key, self.spec.key)
        self._close_picker()
        try:
            await self._redraw(interaction)
        except Exception:
            logger.exception("Could not redraw %s after %s did not open", self.spec.key, child.key)
        await interaction.followup.send(
            view=build_failure_notice_layout("Something went wrong", f"Could not open **{child.label}**."),
            ephemeral=True,
        )

    async def _on_help(self, interaction: discord.Interaction) -> None:
        layout = AdminLayoutBuilder().add_item(readonly_container(
            discord.ui.TextDisplay(f"## {self.spec.help_label}\n{self.spec.help_text}"),
        )).build()
        await interaction.response.send_message(view=layout, ephemeral=True)


def build_menu_section_node(
    *,
    spec: SectionSpec,
    description: str,
    get_values: Callable[[int], Awaitable[list]],
    summary_builder: Callable[[int], Awaitable[str]],
) -> PanelNode:
    """An ``inline_action`` node drawing ``spec.menu`` as a section of its parent page.

    A settings editor that owns stored config, so it carries ``get_values``, a
    ``summary_builder`` (whose empty state must be one of the engine's unset
    summaries) and ``counts_as_setting=True``.
    """
    unsupported = [
        f"{key} ({child.kind})" for key, child in spec.menu.children.items()
        if child.kind not in _SECTION_KINDS
    ]
    if unsupported or not spec.menu.children:
        raise ValueError(
            f"{spec.menu.key} cannot be drawn as a section: "
            f"{', '.join(unsupported) or 'it has no settings'}"
        )

    # The menu is no longer in the panel tree, so the startup check AdminCog runs over
    # MAIN_PANEL never reaches its leaves: check their text here, at import, instead.
    validate_panel(spec.menu)

    async def _on_run(cog, interaction, guild, ctx: ActionContext):
        await MenuSection(cog, guild, ctx, spec).open(interaction)

    node = PanelNode(
        key=spec.key,
        label=spec.label,
        kind="action",
        description=description,
        on_run=_on_run,
        inline_action=True,
        get_values=get_values,
        summary_builder=summary_builder,
        counts_as_setting=True,
    )
    # The menu whose leaves the section draws, for code that walks the panel tree
    # and must still reach those leaves (see ``section_menu``).
    node.section_menu = spec.menu
    return node


def section_menu(node: PanelNode) -> Optional[PanelNode]:
    """The menu a section node draws (its leaves are not in ``node.children``), or None."""
    return getattr(node, "section_menu", None)
