# ---------------------------------------------------------------------------
# VENDORED from admin_engine/ - DO NOT EDIT HERE.
# Edit the master at <repo-root>/admin_engine/ and run:
#     python tools/sync_admin_engine.py
# Drift is enforced by:  python tools/sync_admin_engine.py --check
# ---------------------------------------------------------------------------
"""
Suggestion admin-panel nodes.

These PanelNode factories wire the Suggestions admin group (Update Status / Export /
View Status) to a bot's suggestion backend. This is a **per-bot feature**: it depends on
the bot's ``suggestions_*`` collections and the ``/suggest`` feature, so it is only active
in bots that reference these nodes from their ``panel_configs.py``. The code lives in the
shared admin engine under ``admin_engine/bot_specific/codex/suggestions/``, vendored into
TheCodex alone.

All three are ``inline_action`` nodes (owner ruling 2026-12-17): picked from the
Suggestions page's category dropdown, each draws its section on that same page, below
the dropdown, instead of opening a screen of its own. The engine hands the handler
``ctx.inline_host`` for that (see ``ActionContext``); a ``_Section`` below builds the
section's items and asks the host for the page around them. Where there is no host (the
node opened from a menu that does not draw inline) the same items are drawn on a screen
of their own with a Back button, so a node works wherever it is mounted.
"""

from __future__ import annotations

import uuid
from typing import List, Optional

import discord

from storage.log import get_logger

from ....views.panel_engine import PanelNode, ActionContext
from ....views.base import (
    AdminLayoutBuilder,
    build_notice_layout,
    cid,
    editable_container,
    with_support_line,
)
from .suggestion_views import (
    PAGE_SIZE,
    SuggestionStatusReasonModal,
    build_export_items,
    build_status_items,
    build_update_status_items,
    format_suggestion_status,
)
from .suggestion_actions import SuggestionActions

logger = get_logger("SuggestionNodes")


def _make_back_button(cog, guild, ctx: ActionContext, node_key: str) -> discord.ui.ActionRow:
    """A Back button that returns to the parent menu (mirrors the vendored factories)."""

    async def _back(ci: discord.Interaction):
        if ctx.parent_node is not None:
            await cog._navigate_to(
                ci, ctx.parent_node, guild, parent_node=ctx.grandparent_node,
                edit=True, refresh_parent=ctx.refresh_parent, session=ctx.session,
            )
        else:
            await ci.response.edit_message(view=AdminLayoutBuilder().add_text("Closed.").build())

    back_btn = discord.ui.Button(
        label=ctx.back_label or "Back",
        style=discord.ButtonStyle.secondary,
        custom_id=cid("suggestion", "back", node_key),
    )
    back_btn.callback = _back
    row = discord.ui.ActionRow()
    row.add_item(back_btn)
    return row


class _Section:
    """One section of the Suggestions page: its items, and how they reach the screen.

    A subclass sets ``key`` and ``label`` and implements ``items()`` from its own state
    (which suggestion is picked, which page, which format). ``draw`` then puts the
    section on the host menu page, below the category dropdown, or on a screen of its
    own when the node was not opened from such a page.
    """

    key: str = "suggestion_section"
    label: str = "Suggestions"

    def __init__(self, cog, guild: discord.Guild, ctx: ActionContext):
        self.cog = cog
        self.guild = guild
        self.ctx = ctx
        # ONE object for the life of the section: the host recognises the open section
        # by identity, and a bound method is a new object on every attribute access.
        self._owner = self.items

    async def items(self) -> List[discord.ui.Item]:
        raise NotImplementedError

    @property
    def _inline(self) -> bool:
        return getattr(self.ctx, "inline_host", None) is not None

    async def _page(self, opening: bool) -> discord.ui.LayoutView:
        items = await self.items()
        if self._inline:
            view = await self.ctx.inline_host(items, self._owner, opening)
        else:
            builder = AdminLayoutBuilder()
            builder.add_header(f"## {self.label}")
            builder.add_item(editable_container(*items))
            builder.add_item(_make_back_button(self.cog, self.guild, self.ctx, self.key))
            view = builder.build()
        return self.cog._rebind_session_view(self.ctx.session, view)

    async def draw(self, interaction: discord.Interaction, *, opening: bool = False) -> None:
        """Draw the section in place. The press is acknowledged first (the reads
        behind a section can be slow); the first draw of a standalone screen follows
        ``ctx.edit`` instead, since it may be a new message."""
        edit = True if (self._inline or not opening) else bool(self.ctx.edit)
        if edit:
            await self.cog._ack(interaction, self.key)
        await self.cog._send_or_edit(interaction, await self._page(opening), edit)


# -- Update Status ---------------------------------------------------------------


class _UpdateStatusSection(_Section):
    """Pick a suggestion from a dropdown, read it, press its new status, give a reason."""

    key = "sug_update_status"
    label = "Update Status"

    def __init__(self, cog, guild, ctx, node: PanelNode):
        super().__init__(cog, guild, ctx)
        self.node = node
        self.page = 0
        self.selected_id: Optional[str] = None

    async def items(self) -> List[discord.ui.Item]:
        docs, total = await SuggestionActions.list_suggestions(self.guild.id, self.page, PAGE_SIZE)
        if not docs and total and self.page > 0:
            # The page emptied behind the admin (suggestions were removed): last page.
            self.page = (total - 1) // PAGE_SIZE
            docs, total = await SuggestionActions.list_suggestions(self.guild.id, self.page, PAGE_SIZE)

        selected = None
        votes: dict = {}
        post_url = None
        if self.selected_id:
            selected = next(
                (doc for doc in docs if doc.get("suggestion_id") == self.selected_id), None,
            ) or await SuggestionActions.get_suggestion(self.guild.id, self.selected_id)
            if selected is None:
                self.selected_id = None
            else:
                votes = await SuggestionActions.get_vote_counts(self.selected_id)
                post_url = await self._post_url(selected)

        return build_update_status_items(
            suggestions=docs, total=total, page=self.page,
            selected=selected, votes=votes, post_url=post_url,
            on_pick=self._on_pick, on_page=self._on_page, on_status=self._on_status,
            nonce=uuid.uuid4().hex[:8],
        )

    async def _post_url(self, doc: dict) -> Optional[str]:
        message_id = doc.get("message_id")
        if not message_id:
            return None
        try:
            channel_id = await SuggestionActions.get_post_channel_id(self.guild.id, doc, self.cog.bot)
        except Exception as e:
            logger.warning("Could not find the channel of a suggestion for its post link: %s", e)
            return None
        if not channel_id:
            return None
        return f"https://discord.com/channels/{self.guild.id}/{channel_id}/{message_id}"

    async def _on_pick(self, interaction: discord.Interaction, suggestion_id: str) -> None:
        self.selected_id = suggestion_id
        await self.draw(interaction)

    async def _on_page(self, interaction: discord.Interaction, delta: int) -> None:
        self.page = max(0, self.page + delta)
        self.selected_id = None
        await self.draw(interaction)

    async def _on_status(self, interaction: discord.Interaction, suggestion_id: str, status: str) -> None:
        async def _submit(mi: discord.Interaction, reason: str):
            await self._apply(mi, suggestion_id, status, reason)

        await interaction.response.send_modal(SuggestionStatusReasonModal(_submit, status=status))

    async def _apply(self, mi: discord.Interaction, suggestion_id: str, status: str, reason: str) -> None:
        if not reason:
            await mi.response.send_message(
                view=build_notice_layout("Reason Needed", "Enter a reason for the status change."),
                ephemeral=True,
            )
            return
        if not self.cog._check_cooldown(mi.user.id, self.key, self.guild.id):
            await mi.response.send_message(
                view=build_notice_layout("Slow Down", "Please wait a moment before trying again."),
                ephemeral=True,
            )
            return
        # The modal opened from a button on this page, so a plain defer is a deferred
        # update of the page: the redraw below edits it, and the result is a followup.
        await mi.response.defer()
        result = await SuggestionActions.update_suggestion_status(
            self.guild.id, suggestion_id, status,
            admin_id=mi.user.id, reason=reason, bot=self.cog.bot,
        )
        if result.get("success"):
            # The change history has no field of its own for the suggestion, so each side
            # of the change carries its id. The author is never added: an anonymous
            # suggestion's must not be found from here.
            await self.cog._audit(
                mi, self.guild.id, self.node,
                old_value={"status": result.get("old_status"), "suggestion": suggestion_id},
                new_value={"status": status, "suggestion": suggestion_id},
                action="set", parent_node=self.ctx.parent_node,
            )
        try:
            await self.draw(mi)
        except Exception:
            # The change is saved either way; the admin still gets the result below.
            logger.exception("Could not redraw the Update Status section")
        title = "Status Updated" if result.get("success") else "Update Failed"
        await mi.followup.send(
            view=build_notice_layout(title, result.get("message", "Done.")),
            ephemeral=True,
        )
        if result.get("success") and self.ctx.refresh_parent:
            await self.ctx.refresh_parent()


def build_suggestion_update_status_node() -> PanelNode:
    """An ``action`` node: the Update Status section on the Suggestions page."""

    async def _on_run(cog, interaction, guild, ctx: ActionContext):
        await _UpdateStatusSection(cog, guild, ctx, node).draw(interaction, opening=True)

    node = PanelNode(
        key="sug_update_status",
        label="Update Status",
        kind="action",
        description="Pick a suggestion and change its review status.",
        on_run=_on_run,
        inline_action=True,
    )
    return node


# -- Export ------------------------------------------------------------------------


class _ExportSection(_Section):
    """A format dropdown and the Export button; the file goes to the admin privately."""

    key = "sug_export"
    label = "Export"

    def __init__(self, cog, guild, ctx):
        super().__init__(cog, guild, ctx)
        self.format = "CSV"

    async def items(self) -> List[discord.ui.Item]:
        return build_export_items(
            selected_format=self.format, on_format=self._on_format, on_export=self._on_export,
        )

    async def _on_format(self, interaction: discord.Interaction, format_type: str) -> None:
        self.format = format_type
        await interaction.response.defer()

    async def _on_export(self, interaction: discord.Interaction) -> None:
        format_type = self.format
        # Answer first: reading and writing up to a thousand suggestions can outlast
        # Discord's three seconds. A failure below is raised to the page's on_error,
        # which answers it as a followup.
        await interaction.response.defer(ephemeral=True, thinking=True)
        result = await SuggestionActions.export_suggestions(self.guild.id, format_type)
        if result is None:
            await interaction.followup.send(
                view=build_notice_layout("Nothing to Export", "There are no suggestions to export yet."),
                ephemeral=True,
            )
            return
        file, exported, total = result
        if exported < total:
            content = (
                f"Exported {exported} of {total} suggestion(s) as {format_type}. "
                "Only the newest fit in one export."
            )
        else:
            content = f"Exported {exported} suggestion(s) as {format_type}."
        await interaction.followup.send(
            content=content,
            file=file,
            ephemeral=True,
        )


def build_suggestion_export_node() -> PanelNode:
    """An ``action`` node: the Export section on the Suggestions page."""

    async def _on_run(cog, interaction, guild, ctx: ActionContext):
        await _ExportSection(cog, guild, ctx).draw(interaction, opening=True)

    return PanelNode(
        key="sug_export",
        label="Export",
        kind="action",
        description="Export suggestions as CSV or JSON.",
        on_run=_on_run,
        inline_action=True,
    )


# -- View Status -------------------------------------------------------------------


class _StatusSection(_Section):
    """Read-only suggestion stats."""

    key = "sug_status"
    label = "View Status"

    async def items(self) -> List[discord.ui.Item]:
        try:
            stats = await SuggestionActions.get_overview(self.guild.id, self.cog.bot)
            body = format_suggestion_status(stats, self.guild)
        except Exception:
            logger.exception("Could not load the suggestion stats")
            body = with_support_line("Could not load this information.")
        return build_status_items(body)


def build_suggestion_status_node() -> PanelNode:
    """An ``action`` node: the View Status section on the Suggestions page."""

    async def _on_run(cog, interaction, guild, ctx: ActionContext):
        await _StatusSection(cog, guild, ctx).draw(interaction, opening=True)

    return PanelNode(
        key="sug_status",
        label="View Status",
        kind="action",
        description="View suggestion system stats.",
        on_run=_on_run,
        inline_action=True,
    )
