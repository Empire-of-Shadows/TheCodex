"""Color Sets admin-panel node (the ``color_tiers`` entry of Embed Settings).

History: ``color_tiers`` was a label-only ``_stub()`` PanelNode until the Color Set
views (``admin/views/color_views.py``) and DB layer (``color_set_actions.py``) were
wired together here, then a flow of screens of its own over message 2. Since
2026-12-18 it is a SECTION of the Embed Settings page, like Role Tier Mapping,
Description Limits and Feature Access (``embed_section_nodes.py``): picking **Color
Sets** in the page's dropdown draws it on the same message through
``ctx.inline_host``. Without a host (opened from a menu that does not draw inline) the
same items are drawn on a screen of their own with a Back button.

The node key stays ``color_tiers``: audit history, cooldowns and the overview's
summaries are keyed on it. Admins see "Color Sets".

What the section holds:

    (no default color yet)  the setup text and Set Default Color, nothing else
    dropdown: Default color | Free colors | one option per set (paged) | Create a set
      Default color  -> the default color form
      Free colors    -> On / Off under the dropdown (On asks first)
      Create a set   -> the create form
      <a set>        -> its colors (paged), a tier multi-select that saves on pick,
                        Add colors (form), Remove colors (pick, then confirm),
                        Roles (role select that saves on pick), Delete (confirm),
                        Remove missing (confirm) while it has assignments to
                        deleted roles or unknown tier ids

A create or add form that was not saved (no readable color, a name already in use,
more than ``MAX_COLORS_PER_SET`` colors, too fast, a failed write) leaves a Try Again
in the section that reopens the form with what was typed. Modal submits answer with
a plain ``defer()`` (a deferred update of the page the form was opened from), redraw,
then explain in followups. Session binding, cooldowns, notices and audit bookkeeping
come from ``PanelFlow``.
"""

from __future__ import annotations

from typing import List, Optional

import discord

from storage.log import get_logger
from storage.settings.layout import label
from ..views.panel_engine import PanelNode, ActionContext
from ..views.base import (
    AdminLayoutBuilder,
    build_failure_notice_layout,
    build_notice_layout,
    cid,
    editable_container,
)
from ..views.color_views import (
    COLORS_PER_PAGE,
    MAX_COLORS_PER_SET,
    OPT_CREATE,
    OPT_DEFAULT,
    OPT_FREE,
    SELECT_OPTION_LIMIT,
    SETS_PER_PAGE,
    TIER_LABELS,
    TIER_NAMES,
    ColorAddModal,
    ColorSetCreateModal,
    DefaultColorModal,
    build_confirm_items,
    build_free_color_items,
    build_main_select_row,
    build_remove_colors_items,
    build_retry_items,
    build_roles_items,
    build_set_items,
    build_sets_pager_row,
    build_setup_items,
    color_label,
    page_count,
)
from .color_set_actions import ColorSetActions
from .embed_config_actions import EmbedConfigActions
from .embed_section_nodes import fit_option_text, warn_tiers_without_roles
from ..flow import PanelFlow

from Features.ce_utilities.color_normalizer import (
    color_int_to_hex,
    normalize_color,
    parse_named_colors_string,
)

logger = get_logger("ColorTiersNode")

NODE_KEY = "color_tiers"
NODE_LABEL = label(f"embed_settings/{NODE_KEY}")
NODE_DESCRIPTION = "Manage per-guild color palettes."

# Every color set must keep at least one color; an empty set would appear in the
# member-facing picker with nothing to pick.
_MIN_COLORS_PER_SET = 1

_INTRO = f"**{NODE_LABEL}**\nPick a setting or a set to manage it, or create a new set."

_UNREADABLE = (
    "None of those lines were readable. Use one color per line as "
    "`Name: #RRGGBB` or `Name: rgb(r, g, b)`."
)

_RETRY_TEXT = {
    "create": "Your new set was not created. Press **Try Again** to reopen the form with what you typed.",
    "add": "Those colors were not added. Press **Try Again** to reopen the form with what you typed.",
}

_FREE_CONFIRM_TEXT = (
    "**Give every member free color access?**\n"
    "Turning this on lets **anyone** who can build an embed use **any** "
    "color, including colors you have not put in a palette. Your color "
    "sets and tier assignments stay exactly as they are, but they stop "
    "limiting anyone.\n\n"
    "You can turn this back off at any time."
)


async def color_tiers_summary_values(guild_id: int) -> list:
    """Return a non-empty marker list when Color Sets is configured.

    Considered configured if a server default color is set, any color sets exist,
    OR free color access has been switched on. Drives the "configured" side of the
    parent menu's progress badge via ``PanelNode.get_values``; the human-readable
    text comes from ``color_tiers_summary_text`` below.
    """
    out: list = []
    try:
        if await ColorSetActions.get_default_color(guild_id) is not None:
            out.append("default_color")
    except Exception:
        logger.debug("color_tiers summary: default color lookup failed", exc_info=True)
    try:
        sets = await ColorSetActions.list_color_sets(guild_id)
        if sets:
            out.append(f"sets:{len(sets)}")
    except Exception:
        logger.debug("color_tiers summary: set listing failed", exc_info=True)
    try:
        if await EmbedConfigActions.get_free_color_access(guild_id):
            out.append("free_color_access")
    except Exception:
        logger.debug("color_tiers summary: free color lookup failed", exc_info=True)
    return out


async def color_tiers_summary_text(guild_id: int) -> str:
    """One-line summary for the Embed Settings menu and the overview detail.

    An ``action`` node has no generic value the engine can render, so it supplies its
    own text via ``PanelNode.summary_builder``. Must return one of the engine's
    "unset" strings when nothing is configured, or the category badge counts it as done.
    """
    try:
        default_color = await ColorSetActions.get_default_color(guild_id)
        sets = await ColorSetActions.list_color_sets(guild_id)
        free_access = await EmbedConfigActions.get_free_color_access(guild_id)
    except Exception:
        logger.debug("color_tiers summary text failed", exc_info=True)
        return "Not configured"

    if default_color is None and not sets and not free_access:
        return "Not configured"
    parts = []
    if default_color is not None:
        parts.append(f"default {color_int_to_hex(default_color)}")
    parts.append(f"{len(sets)} set(s)" if sets else "no sets yet")
    if free_access:
        parts.append("free colors on")
    return ", ".join(parts)


def _role_name(guild: discord.Guild, role_id: str) -> str:
    role = guild.get_role(int(role_id)) if str(role_id).isdigit() else None
    return f"@{role.name}" if role is not None else f"Unknown ({role_id})"


def _set_description(color_set: dict, assignments: list[dict]) -> str:
    """A set's option in the dropdown: ``8 colors - Tier 2, Tier 3, 2 roles``."""
    count = len(color_set.get("colors", []))
    prefix = f"{count} color{'' if count == 1 else 's'} - "
    tiers = [a["target_id"] for a in assignments if a.get("target_type") == "tier"]
    roles = [a for a in assignments if a.get("target_type") == "role"]
    targets = [TIER_LABELS.get(t, t) for t in TIER_NAMES if t in tiers]
    targets += [TIER_LABELS.get(t, t) for t in tiers if t not in TIER_NAMES]
    if roles:
        targets.append(f"{len(roles)} role{'' if len(roles) == 1 else 's'}")
    if not targets:
        return prefix + "not on any tier or role"
    return prefix + fit_option_text(targets, limit=100 - len(prefix))


class _ColorSetsSection(PanelFlow):
    """One admin's Color Sets section: what is open, which page, what waits.

    Instantiated per ``on_run``. ``open`` is None, ``OPT_FREE`` or a set id. ``sub`` is
    what is drawn under an open entry beyond its basics: ``"confirm_free"`` (Free
    colors), or for a set ``"remove"`` / ``"confirm_remove"`` / ``"roles"`` /
    ``"confirm_missing"`` / ``"delete"``. ``retry`` is ``("create", name, raw)`` or ``("add", set_id, raw)``
    for a form that was not saved. ``items`` is this section's owner on the parent
    page: the SAME object on every call (stored once), because the page recognises
    the open section by identity. Calling it rebuilds the section from STORED values.

    Every component's callback carries the set id it was drawn for, so a press that
    arrives after the admin moved on still acts on the set it showed.
    """

    node_key = NODE_KEY
    audit_section = "embed_settings"

    def __init__(self, cog, guild: discord.Guild, ctx: ActionContext, node: PanelNode):
        super().__init__(cog, guild, ctx, node)
        self.sets_page = 0
        self.open: Optional[str] = None
        self.sub: Optional[str] = None
        self.colors_page = 0
        self.pending_remove: list[tuple[int, int, str]] = []
        self.retry: Optional[tuple] = None
        self._owner = self.items

    # -- state -----------------------------------------------------------------

    @property
    def set_id(self) -> Optional[str]:
        return self.open if self.open not in (None, OPT_FREE) else None

    @property
    def _inline(self) -> bool:
        return getattr(self.ctx, "inline_host", None) is not None

    def _close(self) -> None:
        self.open = None
        self.sub = None
        self.colors_page = 0
        self.pending_remove = []

    def _open_set(self, set_id: str) -> None:
        self.open = set_id
        self.sub = None
        self.colors_page = 0
        self.pending_remove = []

    def _role_missing(self, role_id) -> bool:
        """A role assignment whose role is gone from the server (or was never a role id)."""
        rid = str(role_id)
        return not rid.isdigit() or self.guild.get_role(int(rid)) is None

    def _missing_targets(self, assignments: list[dict]) -> list[tuple[str, object, str]]:
        """The set's assignments that no longer do anything, as ``(type, stored id,
        label)``: roles deleted from the server, and tier ids that are not one of the
        five tiers (left by an older version). Neither picker can show them, so they
        are listed with the set and removed only through Remove missing."""
        out: list[tuple[str, object, str]] = []
        for a in assignments:
            target = a.get("target_id")
            if a.get("target_type") == "role" and self._role_missing(target):
                out.append(("role", target, f"deleted role ({target})"))
            elif a.get("target_type") == "tier" and target not in TIER_NAMES:
                out.append(("tier", target, f"unknown tier `{target}`"))
        return out

    # -- building ----------------------------------------------------------------

    async def items(self) -> List[discord.ui.Item]:
        """The section from STORED values (the owner the parent page redraws with)."""
        gid = self.guild.id
        default_color = await ColorSetActions.get_default_color(gid)
        if default_color is None:
            # First run: nothing but the default color until it is set.
            self._close()
            self.retry = None
            return build_setup_items(on_set_default=self._open_default_modal)

        sets = await ColorSetActions.list_color_sets(gid)
        assignments = await ColorSetActions.list_assignments(gid)
        free_on = await EmbedConfigActions.get_free_color_access(gid)
        by_set: dict[str, list[dict]] = {}
        for a in assignments:
            by_set.setdefault(a.get("color_set_id", ""), []).append(a)

        pages = page_count(len(sets), SETS_PER_PAGE)
        self.sets_page = max(0, min(self.sets_page, pages - 1))
        start = self.sets_page * SETS_PER_PAGE
        page_sets = sets[start:start + SETS_PER_PAGE]

        open_set = None
        if self.set_id is not None:
            open_set = next((s for s in sets if s["set_id"] == self.set_id), None)
            if open_set is None:
                self._close()
        if self.retry and self.retry[0] == "add" and (open_set is None or self.retry[1] != self.set_id):
            self.retry = None

        items: List[discord.ui.Item] = [
            discord.ui.TextDisplay(_INTRO),
            build_main_select_row(
                section_custom_id=cid("embed", "section", NODE_KEY),
                page_sets=page_sets,
                set_descriptions={s["set_id"]: _set_description(s, by_set.get(s["set_id"], [])) for s in page_sets},
                default_hex=color_int_to_hex(default_color),
                free_on=free_on,
                open_value=self.open,
                page=self.sets_page,
                pages=pages,
                on_pick=self._on_pick,
            ),
        ]
        if pages > 1:
            items.append(build_sets_pager_row(
                self.sets_page, pages, self._prev_sets, self._next_sets,
            ))

        if self.open == OPT_FREE:
            if self.sub == "confirm_free":
                items.extend(build_confirm_items(
                    _FREE_CONFIRM_TEXT, confirm_label="Yes, allow any color", action="free",
                    on_confirm=self._confirm_free_on, on_cancel=self._cancel_free_on,
                ))
            else:
                items.extend(build_free_color_items(free_on, self._free_on, self._free_off))
        elif open_set is not None:
            items.extend(self._set_items(open_set, by_set.get(open_set["set_id"], [])))

        if self.retry:
            items.extend(build_retry_items(_RETRY_TEXT[self.retry[0]], self._on_retry))
        return items

    def _set_items(self, color_set: dict, assignments: list[dict]) -> List[discord.ui.Item]:
        sid = color_set["set_id"]
        name = color_set.get("name") or "Unnamed set"
        colors = color_set.get("colors", [])
        tiers = [a["target_id"] for a in assignments if a.get("target_type") == "tier"]
        # The tier select can only show the five tiers: what it is drawn with is
        # exactly what a save from it may remove.
        shown_tiers = [t for t in tiers if t in TIER_NAMES]
        role_ids = [str(a["target_id"]) for a in assignments if a.get("target_type") == "role"]
        live_roles = [rid for rid in role_ids if not self._role_missing(rid)]
        missing = self._missing_targets(assignments)
        self.colors_page = max(0, min(self.colors_page, page_count(len(colors), COLORS_PER_PAGE) - 1))

        async def _tiers(i, picked, _shown=tuple(shown_tiers)):
            await self._save_tiers(i, sid, picked, list(_shown))

        async def _prev(i):
            await self._turn_colors(i, sid, -1)

        async def _next(i):
            await self._turn_colors(i, sid, 1)

        async def _add(i):
            await self._open_add_colors_modal(i, sid)

        async def _remove(i):
            await self._show_sub(i, sid, "remove")

        async def _roles(i):
            await self._show_sub(i, sid, "roles")

        async def _delete(i):
            await self._show_sub(i, sid, "delete")

        async def _missing(i):
            await self._show_sub(i, sid, "confirm_missing")

        missing_text = fit_option_text([label for _, _, label in missing], limit=300)
        items = build_set_items(
            color_set=color_set,
            colors_page=self.colors_page,
            tiers=shown_tiers,
            roles_text=(
                fit_option_text([_role_name(self.guild, rid) for rid in live_roles], limit=200)
                if live_roles else "none"
            ),
            on_tiers=_tiers,
            on_prev_colors=_prev,
            on_next_colors=_next,
            on_add=_add,
            on_remove=_remove,
            on_roles=_roles,
            on_delete=_delete,
            missing_text=missing_text if missing else "",
            on_remove_missing=_missing if missing else None,
        )

        async def _cancel(i):
            await self._show_sub(i, sid, None)

        if self.sub == "remove" and colors:
            async def _picked(i, values):
                await self._pick_remove(i, sid, values)

            items.extend(build_remove_colors_items(
                set_name=name, colors=colors, colors_page=self.colors_page, on_pick=_picked,
            ))
        elif self.sub == "confirm_remove" and self.pending_remove:
            async def _confirm(i):
                await self._confirm_remove(i, sid)

            count = len(self.pending_remove)
            listed = fit_option_text([label for _, _, label in self.pending_remove], limit=600)
            items.extend(build_confirm_items(
                f"Remove {count} color{'' if count == 1 else 's'} from **{name}**?\n{listed}\n"
                "This cannot be undone.",
                confirm_label="Remove colors", action="remove_colors",
                on_confirm=_confirm, on_cancel=_cancel,
            ))
        elif self.sub == "roles":
            # Only roles that still exist are pre-filled (Discord cannot show a deleted
            # one), and a save removes only what was pre-filled. Deleted roles are
            # listed with the set and cleared through Remove missing.
            shown = live_roles[:SELECT_OPTION_LIMIT]
            hidden = live_roles[SELECT_OPTION_LIMIT:]

            async def _save(i, picked, _shown=tuple(shown)):
                await self._save_roles(i, sid, picked, list(_shown))

            items.extend(build_roles_items(
                set_name=name,
                shown_role_ids=shown,
                hidden_count=len(hidden),
                hidden_roles_text=fit_option_text(
                    [_role_name(self.guild, rid) for rid in hidden], limit=400,
                ),
                on_save=_save,
            ))
        elif self.sub == "confirm_missing" and missing:
            async def _confirm_missing(i):
                await self._remove_missing(i, sid)

            items.extend(build_confirm_items(
                f"Remove these from **{name}**? They no longer give anyone its colors:\n"
                f"{missing_text}",
                confirm_label="Remove", action="missing",
                on_confirm=_confirm_missing, on_cancel=_cancel,
            ))
        elif self.sub == "delete":
            async def _confirm_delete(i):
                await self._delete_set(i, sid)

            items.extend(build_confirm_items(
                f"This will permanently delete **{name}** and all its assignments.\n\n"
                "This action cannot be undone.",
                confirm_label="Delete", action="delete_set",
                on_confirm=_confirm_delete, on_cancel=_cancel,
            ))
        return items

    # -- drawing ---------------------------------------------------------------

    async def _page(self, items: List[discord.ui.Item], opening: bool) -> discord.ui.LayoutView:
        """The parent page with ``items`` as this section, or a screen of its own."""
        if self._inline:
            return await self.ctx.inline_host(items, self._owner, opening)
        builder = AdminLayoutBuilder()
        builder.add_header(f"## {NODE_LABEL}")
        builder.add_item(editable_container(*items))
        back = discord.ui.Button(
            label=self.ctx.back_label or "Back",
            style=discord.ButtonStyle.secondary,
            custom_id=cid("embed", "back", NODE_KEY),
        )
        back.callback = self._back_to_parent
        builder.add_action_row(back)
        return builder.build()

    async def draw(self, interaction: discord.Interaction, *, opening: bool = False) -> None:
        """Draw the section in place. The press is answered first; the first draw of
        a standalone screen follows ``ctx.edit`` instead, since it may be a new message."""
        edit = True if (self._inline or not opening) else bool(self.ctx.edit)
        if edit:
            await self.cog._ack(interaction, NODE_KEY)
        view = self.cog._rebind_session_view(self.ctx.session, await self._page(await self.items(), opening))
        await self.cog._send_or_edit(interaction, view, edit)

    async def start(self, interaction: discord.Interaction) -> None:
        """Open Color Sets. A server whose default color is set gets the starter
        palettes on its first open (``ensure_seeded`` is a no-op after that)."""
        edit = self._inline or bool(self.ctx.edit)
        if edit:
            await self.cog._ack(interaction, NODE_KEY)
        if await ColorSetActions.get_default_color(self.guild.id) is not None:
            await ColorSetActions.ensure_seeded(self.guild.id)
        view = self.cog._rebind_session_view(self.ctx.session, await self._page(await self.items(), True))
        await self.cog._send_or_edit(interaction, view, edit)

    async def _gone(self, interaction: discord.Interaction, set_id: str) -> None:
        """The set vanished (deleted elsewhere): redraw without it, then say so."""
        if self.open == set_id:
            self._close()
        await self.draw(interaction)
        await self._notice(
            interaction, "Set Not Found",
            "That color set no longer exists. Showing the current list.",
        )

    async def _after_writes(self, interaction: discord.Interaction, entries: list[tuple]) -> None:
        """``_after_write`` for several changes at once: caches once, one audit entry
        per change (``(action, old, new)``, the shape single writes always had), and
        the overview refreshed once."""
        if not entries:
            return
        self.cog._invalidate_guild_caches(self.guild.id)
        for action, old_value, new_value in entries:
            await self.cog._audit(
                interaction, self.guild.id, self.node,
                old_value=old_value, new_value=new_value,
                action=action, section=self.audit_section or None,
            )
        if self.ctx.refresh_parent:
            await self.ctx.refresh_parent()

    async def _refuse_with_retry(
        self, interaction: discord.Interaction, retry: tuple, title: str, body: str,
        *, failure: bool = False,
    ) -> None:
        """A form that was not saved: keep what was typed behind Try Again in the
        section, redraw, then explain privately. Whatever was drawn under the open
        entry (a confirm, the role picker) is closed: the admin moved on to the form,
        and the section stays inside Discord's 40 components."""
        self.retry = retry
        self.sub = None
        self.pending_remove = []
        await self.draw(interaction)
        view = build_failure_notice_layout(title, body) if failure else build_notice_layout(title, body)
        await interaction.followup.send(view=view, ephemeral=True)

    # -- the dropdown ------------------------------------------------------------

    async def _on_pick(self, interaction: discord.Interaction, value: str) -> None:
        self.retry = None
        if value == OPT_DEFAULT:
            await self._open_default_modal(interaction)
            return
        if value == OPT_CREATE:
            await interaction.response.send_modal(ColorSetCreateModal(callback=self._submit_create))
            return
        if value == OPT_FREE:
            self._close()
            self.open = OPT_FREE
            await self.draw(interaction)
            return
        await self.cog._ack(interaction, NODE_KEY)
        if await ColorSetActions.get_color_set(self.guild.id, value) is None:
            await self._gone(interaction, value)
            return
        self._open_set(value)
        await self.draw(interaction)

    async def _prev_sets(self, interaction: discord.Interaction) -> None:
        self.sets_page = max(0, self.sets_page - 1)
        await self.draw(interaction)

    async def _next_sets(self, interaction: discord.Interaction) -> None:
        self.sets_page += 1
        await self.draw(interaction)

    async def _on_retry(self, interaction: discord.Interaction) -> None:
        retry = self.retry
        if retry is None:
            await self.draw(interaction)
            return
        if retry[0] == "create":
            await interaction.response.send_modal(ColorSetCreateModal(
                callback=self._submit_create, name=retry[1], colors=retry[2],
            ))
            return
        set_id = retry[1]

        async def _submit(mi, raw):
            await self._submit_add_colors(mi, raw, set_id)

        await interaction.response.send_modal(ColorAddModal(callback=_submit, colors=retry[2]))

    # -- default color -----------------------------------------------------------

    async def _open_default_modal(self, interaction: discord.Interaction) -> None:
        current = await ColorSetActions.get_default_color(self.guild.id)
        first_run = current is None
        await interaction.response.send_modal(DefaultColorModal(
            callback=self._submit_default_color(first_run),
            title="Set Default Color" if first_run else "Change Default Color",
            current_hex="" if first_run else color_int_to_hex(current),
        ))

    def _submit_default_color(self, first_run: bool):
        async def _submit(interaction: discord.Interaction, raw: str) -> None:
            color = normalize_color(raw)
            if color is None:
                await self._notice(
                    interaction, "Invalid Color",
                    f"Could not read `{raw}` as a color. Use a hex code like `#FF0000` "
                    "or an rgb value like `rgb(255, 0, 0)`.",
                )
                return
            if not self._allowed(interaction):
                await self._too_fast(interaction)
                return

            # The form opened from this page: a plain defer is a deferred update of it.
            await self.cog._ack(interaction, NODE_KEY)
            old = await ColorSetActions.get_default_color(self.guild.id)
            if not await ColorSetActions.set_default_color(self.guild.id, color):
                await self._failure_notice(
                    interaction, "Failed to Save", "Could not save the default color.",
                )
                return
            await self._after_write(
                interaction, "set",
                color_int_to_hex(old) if old is not None else None,
                color_int_to_hex(color),
            )

            # First run: the forced-setup gate is now satisfied, so stock the guild
            # with the starter palettes before showing the section.
            if first_run or old is None:
                created = await ColorSetActions.ensure_seeded(self.guild.id)
                if created:
                    logger.info(
                        f"Seeded {created} default color sets for guild {self.guild.id} "
                        f"on first Color Sets open"
                    )
            await self.draw(interaction)

        return _submit

    # -- free color access ---------------------------------------------------------
    # One stored bool (embed.free_color_access) surfaced as On / Off in the section.
    # Turning it ON hands every member free rein over embed colors, so that
    # direction asks first; turning it back OFF is immediate - tightening a
    # permission never needs a confirmation step.

    async def _free_on(self, interaction: discord.Interaction) -> None:
        self.retry = None
        self.open = OPT_FREE
        self.sub = None if await EmbedConfigActions.get_free_color_access(self.guild.id) else "confirm_free"
        await self.draw(interaction)

    async def _free_off(self, interaction: discord.Interaction) -> None:
        await self._set_free_color(interaction, False)

    async def _confirm_free_on(self, interaction: discord.Interaction) -> None:
        await self._set_free_color(interaction, True)

    async def _cancel_free_on(self, interaction: discord.Interaction) -> None:
        self.open = OPT_FREE
        self.sub = None
        await self.draw(interaction)

    async def _set_free_color(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        await self.cog._ack(interaction, NODE_KEY)
        previous = await EmbedConfigActions.get_free_color_access(self.guild.id)
        if not await EmbedConfigActions.set_free_color_access(self.guild.id, enabled):
            await self._failure_notice(
                interaction, "Failed to Save",
                "Could not change free color access. Please try again.",
            )
            return

        await self._after_write(
            interaction, "free_colors_on" if enabled else "free_colors_off",
            previous, enabled,
        )
        logger.info(
            f"Free color access set to {enabled} in guild {self.guild.id} "
            f"by {interaction.user} ({interaction.user.id})"
        )
        self.retry = None
        self.open = OPT_FREE
        self.sub = None
        await self.draw(interaction)

    # -- create a set --------------------------------------------------------------

    async def _submit_create(self, interaction: discord.Interaction, name: str, raw_colors: str) -> None:
        name = name.strip()
        retry = ("create", name, raw_colors)
        colors, failed = parse_named_colors_string(raw_colors)
        if not colors:
            await self._refuse_with_retry(interaction, retry, "No Valid Colors", _UNREADABLE)
            return
        if len(colors) > MAX_COLORS_PER_SET:
            await self._refuse_with_retry(
                interaction, retry, "Too Many Colors",
                f"A set can hold at most {MAX_COLORS_PER_SET} colors, because that is how many "
                f"members can pick from. You entered {len(colors)}, so remove "
                f"{len(colors) - MAX_COLORS_PER_SET}.",
            )
            return
        existing = await self._set_named(name)
        if existing is not None:
            await self._refuse_with_retry(
                interaction, retry, "Name Already Used",
                f"A set named **{existing}** already exists. Pick another name.",
            )
            return
        if not self._allowed(interaction):
            await self._refuse_with_retry(
                interaction, retry, "Slow Down", "Please wait a moment before trying again.",
            )
            return

        await self.cog._ack(interaction, NODE_KEY)
        set_id = await ColorSetActions.create_color_set(self.guild.id, name, "", colors)
        if not set_id:
            # Another admin may have taken the name in the meantime (the database
            # refuses a second set of the same name).
            existing = await self._set_named(name)
            if existing is not None:
                await self._refuse_with_retry(
                    interaction, retry, "Name Already Used",
                    f"A set named **{existing}** already exists. Pick another name.",
                )
            else:
                await self._refuse_with_retry(
                    interaction, retry, "Failed to Save", f"Could not create **{name}**.",
                    failure=True,
                )
            return
        await self._after_write(interaction, "create", None, f"{name} ({len(colors)} colors)")

        self.retry = None
        self._open_set(set_id)
        await self.draw(interaction)
        if failed:
            await interaction.followup.send(
                view=build_notice_layout(
                    "Some Lines Skipped",
                    f"Created **{name}** with {len(colors)} color(s). "
                    f"These lines could not be read:\n"
                    + "\n".join(f"- `{line}`" for line in failed[:10]),
                ),
                ephemeral=True,
            )

    async def _set_named(self, name: str) -> Optional[str]:
        """The stored name of this server's set called ``name`` (the database's
        rule: the same name once spaces are trimmed), or None."""
        for color_set in await ColorSetActions.list_color_sets(self.guild.id):
            stored = (color_set.get("name") or "").strip()
            if stored == name:
                return stored
        return None

    # -- an open set -------------------------------------------------------------

    async def _show_sub(self, interaction: discord.Interaction, set_id: str, sub: Optional[str]) -> None:
        """A set's button: draw ``sub`` under the set (None closes it)."""
        self.retry = None
        await self.cog._ack(interaction, NODE_KEY)
        if await ColorSetActions.get_color_set(self.guild.id, set_id) is None:
            await self._gone(interaction, set_id)
            return
        if self.open != set_id:
            self._open_set(set_id)
        self.sub = sub
        self.pending_remove = []
        await self.draw(interaction)

    async def _turn_colors(self, interaction: discord.Interaction, set_id: str, delta: int) -> None:
        if self.open == set_id:
            self.colors_page = max(0, self.colors_page + delta)
            self.pending_remove = []
            if self.sub == "confirm_remove":
                self.sub = "remove"
        await self.draw(interaction)

    async def _open_add_colors_modal(self, interaction: discord.Interaction, set_id: str) -> None:
        async def _submit(mi, raw):
            await self._submit_add_colors(mi, raw, set_id)

        await interaction.response.send_modal(ColorAddModal(callback=_submit))

    async def _submit_add_colors(self, interaction: discord.Interaction, raw_colors: str, set_id: str) -> None:
        retry = ("add", set_id, raw_colors)
        new_colors, failed = parse_named_colors_string(raw_colors)
        if not new_colors:
            await self._refuse_with_retry(interaction, retry, "No Valid Colors", _UNREADABLE)
            return

        color_set = await ColorSetActions.get_color_set(self.guild.id, set_id)
        if color_set is None:
            await self.cog._ack(interaction, NODE_KEY)
            await self._gone(interaction, set_id)
            return

        existing = color_set.get("colors", [])
        seen = {c["value"] for c in existing}
        added = [c for c in new_colors if c["value"] not in seen]
        if not added:
            await self._notice(
                interaction, "Already Present",
                f"**{color_set['name']}** already has every one of those colors.",
            )
            return
        if len(existing) + len(added) > MAX_COLORS_PER_SET:
            room = max(0, MAX_COLORS_PER_SET - len(existing))
            await self._refuse_with_retry(
                interaction, retry, "Too Many Colors",
                f"A set can hold at most {MAX_COLORS_PER_SET} colors, because that is how many "
                f"members can pick from. **{color_set['name']}** has {len(existing)}, so "
                f"{room} more fit{'s' if room == 1 else ''}, and you entered {len(added)} new.",
            )
            return
        if not self._allowed(interaction):
            await self._refuse_with_retry(
                interaction, retry, "Slow Down", "Please wait a moment before trying again.",
            )
            return

        await self.cog._ack(interaction, NODE_KEY)
        if not await ColorSetActions.update_color_set_colors(
            self.guild.id, set_id, existing + added,
        ):
            await self._refuse_with_retry(
                interaction, retry, "Failed to Save", "Could not add those colors.", failure=True,
            )
            return
        await self._after_write(interaction, "update", len(existing), len(existing) + len(added))

        self.retry = None
        if self.open != set_id:
            self._open_set(set_id)
        else:
            self.sub = None
            self.pending_remove = []
        await self.draw(interaction)
        skipped = len(new_colors) - len(added)
        if failed or skipped:
            parts = []
            if skipped:
                parts.append(f"{skipped} color(s) were already in the set.")
            if failed:
                parts.append(
                    "These lines could not be read:\n"
                    + "\n".join(f"- `{line}`" for line in failed[:10])
                )
            await interaction.followup.send(
                view=build_notice_layout(
                    "Added with Notes",
                    f"Added {len(added)} color(s). " + " ".join(parts),
                ),
                ephemeral=True,
            )

    # -- remove colors -----------------------------------------------------------

    async def _pick_remove(self, interaction: discord.Interaction, set_id: str, values: list) -> None:
        """Colors picked for removal: nothing is removed yet, the confirm is drawn."""
        await self.cog._ack(interaction, NODE_KEY)
        color_set = await ColorSetActions.get_color_set(self.guild.id, set_id)
        if color_set is None:
            await self._gone(interaction, set_id)
            return
        colors = color_set.get("colors", [])
        picked = sorted({int(v) for v in values if str(v).isdigit() and int(v) < len(colors)})
        if self.open != set_id or not picked or len(picked) < len(values):
            self.sub = "remove" if self.open == set_id else self.sub
            await self._refresh_then_notice(
                interaction, "Color Not Found",
                "That color is no longer in this set. Showing the current list.",
                await self._current_page(),
            )
            return
        if len(colors) - len(picked) < _MIN_COLORS_PER_SET:
            await self._refresh_then_notice(
                interaction, "Cannot Remove",
                f"**{color_set['name']}** must keep at least one color. Delete the "
                "whole set instead if you no longer need it.",
                await self._current_page(),
            )
            return
        self.pending_remove = [(i, colors[i]["value"], color_label(colors[i])) for i in picked]
        self.sub = "confirm_remove"
        await self.draw(interaction)

    async def _confirm_remove(self, interaction: discord.Interaction, set_id: str) -> None:
        color_set = await ColorSetActions.get_color_set(self.guild.id, set_id)
        if color_set is None:
            await self._gone(interaction, set_id)
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        await self.cog._ack(interaction, NODE_KEY)
        colors = color_set.get("colors", [])
        pending = list(self.pending_remove)
        if not pending or any(i >= len(colors) or colors[i]["value"] != value for i, value, _ in pending):
            self.pending_remove = []
            self.sub = "remove"
            await self._refresh_then_notice(
                interaction, "Colors Changed",
                "This set changed since you picked. Pick the colors to remove again.",
                await self._current_page(),
            )
            return
        if len(colors) - len(pending) < _MIN_COLORS_PER_SET:
            self.pending_remove = []
            self.sub = "remove"
            await self._refresh_then_notice(
                interaction, "Cannot Remove",
                f"**{color_set['name']}** must keep at least one color. Delete the "
                "whole set instead if you no longer need it.",
                await self._current_page(),
            )
            return

        indexes = {i for i, _, _ in pending}
        removed = [colors[i] for i in sorted(indexes)]
        remaining = [c for i, c in enumerate(colors) if i not in indexes]
        if not await ColorSetActions.update_color_set_colors(self.guild.id, set_id, remaining):
            await self._failure_notice(interaction, "Failed to Save", "Could not remove those colors.")
            return
        await self._after_writes(interaction, [
            ("remove", c.get("name") or color_int_to_hex(c["value"]), None) for c in removed
        ])
        self.pending_remove = []
        self.sub = None
        await self.draw(interaction)

    async def _current_page(self) -> discord.ui.LayoutView:
        return await self._page(await self.items(), False)

    # -- tiers and roles ---------------------------------------------------------

    async def _save_tiers(
        self, interaction: discord.Interaction, set_id: str, picked: list, shown: list,
    ) -> None:
        """The tier multi-select: add the tiers picked and remove the tiers the select
        was drawn with (``shown``) that are no longer picked. A tier assignment the
        select did not show (added by another admin after it was drawn, or a tier id
        that is not one of the five) is never removed from here. Assignments that stay
        are not touched, so anything stored on them (``override_mode`` and the rest)
        is kept."""
        await self.cog._ack(interaction, NODE_KEY)
        if not self._allowed(interaction):
            await self.draw(interaction)
            await self._too_fast(interaction)
            return
        if await ColorSetActions.get_color_set(self.guild.id, set_id) is None:
            await self._gone(interaction, set_id)
            return

        wanted = [t for t in TIER_NAMES if t in set(picked)]
        stored = await ColorSetActions.list_assignments(self.guild.id, set_id=set_id)
        current = [a["target_id"] for a in stored if a.get("target_type") == "tier"]
        to_remove = [t for t in current if t in shown and t not in wanted]
        to_add = [t for t in wanted if t not in current]

        entries, failed = await self._apply_assignments(set_id, "tier", to_add, to_remove)
        await self._after_writes(interaction, entries)
        await self.draw(interaction)
        if failed:
            await self._failure_notice(
                interaction, "Failed to Save",
                "Could not change " + ", ".join(f"**{TIER_LABELS.get(t, t)}**" for t in failed) + ".",
            )
        if entries and wanted:
            await warn_tiers_without_roles(interaction, self.guild.id, wanted, subject="this color set")

    async def _save_roles(
        self, interaction: discord.Interaction, set_id: str, picked: list, shown: list,
    ) -> None:
        """The role select: add the roles picked and remove the roles that were shown
        in it and are no longer picked. A role assignment the select could not show
        (past Discord's 25) is never removed from here."""
        await self.cog._ack(interaction, NODE_KEY)
        if not self._allowed(interaction):
            await self.draw(interaction)
            await self._too_fast(interaction)
            return
        if await ColorSetActions.get_color_set(self.guild.id, set_id) is None:
            await self._gone(interaction, set_id)
            return

        wanted = [str(r) for r in picked]
        stored = await ColorSetActions.list_assignments(self.guild.id, set_id=set_id)
        current = [str(a["target_id"]) for a in stored if a.get("target_type") == "role"]
        to_remove = [r for r in current if r in shown and r not in wanted]
        to_add = [r for r in wanted if r not in current]

        entries, failed = await self._apply_assignments(set_id, "role", to_add, to_remove)
        await self._after_writes(interaction, entries)
        await self.draw(interaction)
        if failed:
            await self._failure_notice(
                interaction, "Failed to Save",
                "Could not change " + ", ".join(_role_name(self.guild, r) for r in failed) + ".",
            )

    async def _apply_assignments(
        self, set_id: str, target_type: str, to_add: list, to_remove: list,
    ) -> tuple[list[tuple], list]:
        """Write the assignment changes; returns the audit entries and what failed."""
        entries: list[tuple] = []
        failed: list = []
        for target in to_remove:
            if await ColorSetActions.delete_assignment(self.guild.id, set_id, target_type, target):
                entries.append(("remove", f"{target_type}:{target}", None))
            else:
                failed.append(target)
        for target in to_add:
            if await ColorSetActions.upsert_assignment(self.guild.id, set_id, target_type, target):
                entries.append(("assign", None, f"{target_type}:{target}"))
            else:
                failed.append(target)
        return entries, failed

    async def _remove_missing(self, interaction: discord.Interaction, set_id: str) -> None:
        """Remove missing, confirmed: drop the set's assignments to deleted roles and
        to tier ids that are not one of the five, as stored NOW (one audit entry each)."""
        if await ColorSetActions.get_color_set(self.guild.id, set_id) is None:
            await self._gone(interaction, set_id)
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        await self.cog._ack(interaction, NODE_KEY)
        stored = await ColorSetActions.list_assignments(self.guild.id, set_id=set_id)
        missing = self._missing_targets(stored)
        role_entries, role_failed = await self._apply_assignments(
            set_id, "role", [], [target for kind, target, _ in missing if kind == "role"],
        )
        tier_entries, tier_failed = await self._apply_assignments(
            set_id, "tier", [], [target for kind, target, _ in missing if kind == "tier"],
        )
        await self._after_writes(interaction, role_entries + tier_entries)
        self.sub = None
        await self.draw(interaction)
        if role_failed or tier_failed:
            await self._failure_notice(
                interaction, "Failed to Save",
                "Could not remove "
                + ", ".join([f"deleted role ({r})" for r in role_failed]
                            + [f"unknown tier `{t}`" for t in tier_failed])
                + ".",
            )

    # -- deletion ------------------------------------------------------------------

    async def _delete_set(self, interaction: discord.Interaction, set_id: str) -> None:
        color_set = await ColorSetActions.get_color_set(self.guild.id, set_id)
        if color_set is None:
            await self._gone(interaction, set_id)
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        await self.cog._ack(interaction, NODE_KEY)
        name = color_set["name"]
        if not await ColorSetActions.delete_color_set(self.guild.id, set_id):
            await self._failure_notice(interaction, "Failed to Delete", f"Could not delete **{name}**.")
            return
        await self._after_write(interaction, "delete", name, None)
        if self.open == set_id:
            self._close()
        await self.draw(interaction)


def build_color_tiers_node() -> PanelNode:
    """The ``inline_action`` node behind Embed Settings -> Color Sets."""

    async def _on_run(cog, interaction, guild, ctx: ActionContext) -> None:
        await _ColorSetsSection(cog, guild, ctx, node).start(interaction)

    node = PanelNode(
        key=NODE_KEY,
        label=NODE_LABEL,
        kind="action",
        description=NODE_DESCRIPTION,
        on_run=_on_run,
        # Drawn as a section of the Embed Settings page; anywhere else a screen of
        # its own (``_ColorSetsSection._page``).
        inline_action=True,
        get_values=color_tiers_summary_values,
        summary_builder=color_tiers_summary_text,
        # A bespoke settings editor, not a one-shot action - count it in the badge.
        counts_as_setting=True,
    )
    return node
