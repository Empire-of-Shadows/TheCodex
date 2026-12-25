"""Drops Channel and Tracked Channels admin-panel nodes.

Wires two of the three dead entries in the Updates & Drops group to the views in
``admin/views/drops_views.py``. Both were label-only ``_stub()`` PanelNodes, so picking
either one rendered a description and a Back button with no controls even though the views
and the ``DropsActions`` read/write layer were both already written.

The third dead entry, ``drops_manager_role``, needs no module of its own: it is a plain
single-role setting, so ``panel_configs.py`` builds it with the engine's ``role_leaf``
factory straight onto the ``drops.manager_role_id`` config path.

Shared session/cooldown/audit plumbing comes from the engine's ``PanelFlow``
(``admin/flow.py``).

Note ``drops_manager_role`` deliberately declares no permission need: the bot only ever
*checks* whether a member holds that role (``DropsActions.has_drops_management``), it never
assigns it, so it does not need Manage Roles or to outrank it. The drops posting channel and
the tracked channels are declared in the permission manifest (feature ``drops``:
``drops.channel_id`` and ``drops.tracker_channels``), and both flows ask it on a pick
(``feature_save_refusal``) and on switching Updates & Drops on (``verdict_for``) - the daily
post fails silently otherwise.

Round E1 (2026-12-22, owner rulings): the Drops Channel screen is judged BEFORE a press
(``PanelFlow.readiness_notices``), every pick is locked while Updates & Drops is off (the
manifest's ``SettingsLock`` on ``drops.enabled``, ``PanelFlow.lock_text``), and switching
it on no longer needs a channel first: with none the daily post does nothing
(``Features/updates-drops/prime-drops.py`` :180 returns 0, :229 skips the server) and the
screen says what is still to pick.

Round E3 (2026-12-22, "no dead ends"): clearing is never locked. The Drops Channel screen
has a Clear Channel button while a channel is saved and the Tracked Channels Clear buttons
work with Updates & Drops off, so a stored channel that keeps it from being switched on can
always be taken back.

Round F2 (2026-12-23, owner ruling "a saved setting should never prevent enabling of a
feature"): switching it on is judged on its own needs only (``PanelFlow.switch_on_verdict``),
so a saved channel the bot cannot use never refuses it; once it is on the screen says what
that channel lacks, with the Grant permissions link (``readiness_notices``). While it is off
its pickers are hidden with nothing kept back (round F1).
"""

from __future__ import annotations

import discord

from storage.log import get_logger
from storage.settings.layout import describe, label as layout_label
from ..flow import PanelFlow
from ..permission_checks import LOCKED_TITLE, feature_save_refusal
from ..views.drops_views import (
    TRACKER_CATEGORIES,
    build_drops_channel_view,
    build_drops_tracker_view,
)
from ..views.panel_engine import ActionContext, PanelNode
from .drops_actions import DropsActions

logger = get_logger("DropsNodes")

# The drops posting channel needs View Channel, Send Messages and Embed Links for the
# daily post (manifest feature ``drops``, ``drops.channel_id``).
#
# Tracked channels are only read for statistics, so the bot just needs to see them
# (``drops.tracker_channels``). ``read_message_history`` used to be asked for and was an
# over-ask: the tracker counts events straight off the gateway in ``on_message`` /
# ``on_message_edit`` (``Features/updates-drops/drops-tracker.py`` :123, :180) and
# never fetches a channel's history. Demanding it refuses channels the tracker
# would count perfectly well, which is a wrong answer rather than a cautious one.


# ── Drops Channel ─────────────────────────────────────────────────────────────

async def drops_channel_summary_values(guild_id: int) -> list:
    """Non-empty when a drops posting channel is configured."""
    try:
        s = await DropsActions.get_drops_settings(guild_id)
    except Exception:
        logger.debug("drops_channel summary lookup failed", exc_info=True)
        return []
    channel_id = s.get("drops_channel_id")
    return [str(channel_id)] if channel_id else []


async def drops_channel_summary_text(guild_id: int) -> str:
    """One-line summary for the Updates & Drops menu and the overview detail.

    An ``action`` node has no generic value the engine can render, so it supplies its
    own text. Returns an engine "unset" string when nothing is set, or the category
    badge would count it as configured.
    """
    try:
        s = await DropsActions.get_drops_settings(guild_id)
    except Exception:
        logger.debug("drops_channel summary text failed", exc_info=True)
        return "Not configured"

    channel_id = s.get("drops_channel_id")
    if not channel_id:
        return "Not configured"
    state = "Enabled" if s.get("drops_enabled") else "Disabled"
    return f"{state}, <#{channel_id}>"


class _DropsChannelFlow(PanelFlow):
    node_key = "drops_channel"
    audit_section = "updates_drops"

    async def _layout(self) -> discord.ui.LayoutView:
        settings = await DropsActions.get_drops_settings(self.guild.id)
        blocked, notices = await self.readiness_notices(
            "drops.enabled", is_on=bool(settings.get("drops_enabled")), feature_key="drops",
        )
        return build_drops_channel_view(
            settings=settings,
            guild=self.guild,
            on_channel_select=self._select_channel,
            on_cancel=self._back_to_parent,
            on_toggle=self._toggle,
            toggle_blocked=blocked,
            notices=notices,
            channel_locked=await self.lock_text("drops.channel_id"),
            on_channel_clear=self._clear_channel,
            # Round F1 (2026-12-23): hidden while Updates & Drops is off (round F2: nothing
            # saved keeps it from switching on, so nothing is kept back).
            channel_hidden=await self.setting_hidden("drops.channel_id"),
        )

    async def start(self, interaction: discord.Interaction) -> None:
        await self._render(interaction, await self._layout())

    async def _select_channel(self, interaction: discord.Interaction, channel_id: int) -> None:
        # Locked while Updates & Drops is off (round E1); an unreadable switch refuses.
        locked = await self.lock_text("drops.channel_id", fail_closed=True)
        if locked is not None:
            await self._notice(interaction, LOCKED_TITLE, locked)
            return
        refusal = await feature_save_refusal(
            self.cog, self.node, "drops", self.guild, [channel_id], title="Cannot Use That Channel",
        )
        if refusal is not None:
            await self._send_ephemeral(interaction, refusal, "refusal")
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        old = (await DropsActions.get_drops_settings(self.guild.id)).get("drops_channel_id")
        if not await DropsActions.set_drops_channel(self.guild.id, channel_id):
            await self._failure_notice(interaction, "Failed to Save", "Could not save that channel.")
            return
        await self._after_write(interaction, "set", old, channel_id)
        await self._render(interaction, await self._layout())

    async def _clear_channel(self, interaction: discord.Interaction) -> None:
        """Clear the drops posting channel (round E3): never locked, since clearing is the
        way out of a channel the bot cannot post in while Updates & Drops is off."""
        old = (await DropsActions.get_drops_settings(self.guild.id)).get("drops_channel_id")
        if not old:
            await self._refresh_then_notice(
                interaction, "Nothing to Clear", "No channel is set. Showing the current settings.",
                await self._layout(),
            )
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        if not await DropsActions.set_drops_channel(self.guild.id, None):
            await self._failure_notice(interaction, "Failed to Save", "Could not clear that channel.")
            return
        await self._after_write(interaction, "clear", old, None)
        await self._render(interaction, await self._layout())

    async def _toggle(self, interaction: discord.Interaction) -> None:
        """Flip the drops feature on/off.

        No channel is needed first since round E1 (2026-12-22, owner ruling "the bot
        ignores settings that are not set"): the channel can only be picked while it is
        on, and with none the daily post does nothing; the screen says so.
        """
        settings = await DropsActions.get_drops_settings(self.guild.id)
        enabled = bool(settings.get("drops_enabled", False))
        if not enabled:
            # Judged on its own needs only (round F2, 2026-12-23, owner ruling "a saved
            # setting should never prevent enabling"): a stored channel the bot cannot use
            # is shown on this screen once it is on (``readiness_notices``).
            verdict = await self.switch_on_verdict("drops", "drops.enabled")
            if await self.refuse(interaction, verdict, title="Cannot Enable"):
                return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        if not await DropsActions.set_enabled(self.guild.id, not enabled):
            await self._failure_notice(
                interaction, "Failed to Save", "Could not change the Updates & Drops setting.",
            )
            return
        # The switch belongs to the feature, not to the Drops Channel this screen is for, so
        # the change history names it as the dashboard's change of it (round J4).
        await self._after_write(interaction, "toggle", enabled, not enabled, key="updates_drops")
        await self._render(interaction, await self._layout())


def build_drops_channel_node() -> PanelNode:
    """The ``action`` node behind Updates & Drops -> Drops Channel."""

    async def _on_run(cog, interaction, guild, ctx: ActionContext) -> None:
        await _DropsChannelFlow(cog, guild, ctx, node).start(interaction)

    node = PanelNode(
        key="drops_channel",
        label=layout_label("updates_drops/drops_channel"),
        kind="action",
        description=describe("updates_drops/drops_channel"),
        on_run=_on_run,
        get_values=drops_channel_summary_values,
        summary_builder=drops_channel_summary_text,
        counts_as_setting=True,
        # The channel picker's save is checked by the manifest (``_select_channel``).
        permission_feature="drops",
        permission_setting="drops.channel_id",
        # This screen holds Updates & Drops' Enable button (``_toggle``), so the group's
        # settings lock (round E1) leaves it reachable; its picker locks itself.
        permission_switch="drops.enabled",
    )
    return node


# ── Tracked Channels ──────────────────────────────────────────────────────────

async def drops_tracker_summary_values(guild_id: int) -> list:
    """One entry per tracked category that has a channel set."""
    try:
        s = await DropsActions.get_drops_settings(guild_id)
    except Exception:
        logger.debug("drops_tracker summary lookup failed", exc_info=True)
        return []
    tracked = s.get("drops_tracker_channels") or {}
    return [cat for cat in TRACKER_CATEGORIES if tracked.get(cat)]


async def drops_tracker_summary_text(guild_id: int) -> str:
    """One-line summary showing how many of the three categories are tracked."""
    try:
        s = await DropsActions.get_drops_settings(guild_id)
    except Exception:
        logger.debug("drops_tracker summary text failed", exc_info=True)
        return "Not configured"

    tracked = s.get("drops_tracker_channels") or {}
    names = [cat for cat in TRACKER_CATEGORIES if tracked.get(cat)]
    if not names:
        return "Not configured"
    if len(names) == len(TRACKER_CATEGORIES):
        return f"All {len(names)} tracked"
    return f"{len(names)} of {len(TRACKER_CATEGORIES)} tracked ({', '.join(names)})"


class _DropsTrackerFlow(PanelFlow):
    node_key = "drops_tracker"
    audit_section = "updates_drops"

    async def _layout(self) -> discord.ui.LayoutView:
        settings = await DropsActions.get_drops_settings(self.guild.id)
        return build_drops_tracker_view(
            settings=settings,
            guild=self.guild,
            on_channel_select=self._set_category,
            on_remove=self._clear_category,
            on_cancel=self._back_to_parent,
            locked=await self.lock_text("drops.tracker_channels"),
            # Round F1 (2026-12-23): hidden while Updates & Drops is off (round F2: nothing
            # saved keeps it from switching on, so nothing is kept back).
            hidden=await self.setting_hidden("drops.tracker_channels"),
        )

    async def start(self, interaction: discord.Interaction) -> None:
        await self._render(interaction, await self._layout())

    async def _set_category(
        self, interaction: discord.Interaction, category: str, channel_id: int,
    ) -> None:
        if category not in TRACKER_CATEGORIES:
            await self._notice(
                interaction, "Unknown Category", f"`{category}` is not a tracked category.",
            )
            return

        # Locked while Updates & Drops is off (round E1); an unreadable switch refuses.
        locked = await self.lock_text("drops.tracker_channels", fail_closed=True)
        if locked is not None:
            await self._notice(interaction, LOCKED_TITLE, locked)
            return
        # Tracked channels are read for stats, so the bot needs to see them.
        refusal = await feature_save_refusal(
            self.cog, self.node, "drops", self.guild, [channel_id],
            title="Cannot Track That Channel",
        )
        if refusal is not None:
            await self._send_ephemeral(interaction, refusal, "refusal")
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        settings = await DropsActions.get_drops_settings(self.guild.id)
        old = (settings.get("drops_tracker_channels") or {}).get(category)
        if not await DropsActions.set_tracker_channel(self.guild.id, category, channel_id):
            await self._failure_notice(interaction, "Failed to Save", f"Could not set the {category} channel.")
            return
        await self._after_write(interaction, "set", f"{category}:{old}", f"{category}:{channel_id}")
        await self._render(interaction, await self._layout())

    async def _clear_category(self, interaction: discord.Interaction, category: str) -> None:
        if category not in TRACKER_CATEGORIES:
            await self._notice(
                interaction, "Unknown Category", f"`{category}` is not a tracked category.",
            )
            return

        # Never locked (round E3, "no dead ends"): a clear is the way out of a tracked
        # channel the bot cannot see while Updates & Drops is off.
        settings = await DropsActions.get_drops_settings(self.guild.id)
        old = (settings.get("drops_tracker_channels") or {}).get(category)
        if not old:
            await self._refresh_then_notice(
                interaction, "Nothing to Clear",
                f"**{category}** does not have a channel set. Showing the current list.",
                await self._layout(),
            )
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        if not await DropsActions.remove_tracker_channel(self.guild.id, category):
            await self._failure_notice(
                interaction, "Failed to Save", f"Could not clear the {category} channel.",
            )
            return
        await self._after_write(interaction, "clear", f"{category}:{old}", None)
        await self._render(interaction, await self._layout())


def build_drops_tracker_node() -> PanelNode:
    """The ``action`` node behind Updates & Drops -> Tracked Channels."""

    async def _on_run(cog, interaction, guild, ctx: ActionContext) -> None:
        await _DropsTrackerFlow(cog, guild, ctx, node).start(interaction)

    node = PanelNode(
        key="drops_tracker",
        label=layout_label("updates_drops/drops_tracker"),
        kind="action",
        description=describe("updates_drops/drops_tracker"),
        on_run=_on_run,
        get_values=drops_tracker_summary_values,
        summary_builder=drops_tracker_summary_text,
        counts_as_setting=True,
        # Each tracked-channel pick is checked by the manifest (``_set_category``).
        permission_feature="drops",
        permission_setting="drops.tracker_channels",
    )
    return node
