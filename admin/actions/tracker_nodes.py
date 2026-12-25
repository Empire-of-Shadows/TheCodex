"""Tag Tracker and Boost Tracker admin-panel nodes.

Wires the two entries of the Trackers group to the views in ``admin/views/tracker_views.py``.
Before this module existed both were label-only ``_stub()`` PanelNodes, which made the whole
Trackers group a dead end in Discord: the views and the ``TrackerActions`` read/write layer
were written, but nothing connected them, so either entry rendered a description and a Back
button with no controls.

Both are single-screen flows (no sub-navigation), so each is one layout plus its handlers.
Shared session/cooldown/audit plumbing comes from the engine's ``PanelFlow``
(``admin/flow.py``).

What each feature needs from Discord is declared once, in the permission manifest
(``storage/settings/permissions.py``: ``tag_tracker`` on ``tag_tracker.role_id``,
``boost_tracker`` on ``boost.channel_id``). An ``action`` node gets none of the engine's
automatic checks, so the flows ask the manifest themselves, on the two moments an admin is
there to be told: picking the role or channel (the engine's save check,
``feature_save_refusal``), and switching the feature on (``verdict_for``, against what is
stored). Both features fail silently at runtime without them: the Tag Tracker cannot assign
a role that outranks the bot, and the Boost Tracker cannot post to a channel it cannot see.

Round E1 (2026-12-22, owner rulings): each screen is judged BEFORE a press too
(``PanelFlow.readiness_notices``: the switch greyed out with the missing permissions and
the Grant permissions link while it is off and the bot could not honour it, and what a
switched-on tracker still waits for), the picker is locked while its tracker is off (the
manifest's ``SettingsLock``, ``PanelFlow.lock_text``), and switching a tracker on no longer
needs its role or channel first: with none, the bot does nothing (the tag sweep's
``_resolve_tag_settings`` returns None without a role, ``tag_tracker.py`` :175; the boost
log returns without a channel, ``boost_tracker.py`` :364) and the screen says so.

Round E3 (2026-12-22, "no dead ends"): each screen has a Clear button while a role or
channel is saved, usable with the tracker off too. A lock refuses setting or changing a
value, never clearing it, so a stored role or channel that keeps the tracker from being
switched on can always be taken back (the readiness note names it).

Round F2 (2026-12-23, owner ruling "a saved setting should never prevent enabling of a
feature"): switching it on is judged on its own needs only (``PanelFlow.switch_on_verdict``),
so a saved role or channel the bot cannot use never refuses it; once it is on the screen says what
that role or channel lacks, with the Grant permissions link (``readiness_notices``). While it is off
its pickers are hidden with nothing kept back (round F1).
"""

from __future__ import annotations

import discord

from storage.log import get_logger
from storage.settings.layout import describe, label as layout_label
from ..flow import PanelFlow
from ..permission_checks import LOCKED_TITLE, feature_save_refusal
from ..views.panel_engine import ActionContext, PanelNode
from ..views.tracker_views import (
    NO_TAGS_TEXT,
    NO_WEARERS_TEXT,
    build_boost_tracker_settings_view,
    build_tag_tracker_settings_view,
)
from .tracker_actions import TrackerActions

logger = get_logger("TrackerNodes")

# The boost log channel needs View Channel and Send Messages (manifest feature
# ``boost_tracker``). ``embed_links`` used to be asked for and was an over-ask: the only
# sender is ``Features/trackers/boosts/boost_tracker.py``, a plain
# ``channel.send(message)`` with a string and no embed. Asking for a permission the code
# never uses refuses channels the boost log would work perfectly well in, which is a
# wrong answer rather than a cautious one.


# ── Tag Tracker ───────────────────────────────────────────────────────────────

async def tag_tracker_summary_values(guild_id: int) -> list:
    """Non-empty when Tag Tracker has something configured. Only the role counts:
    the tag text is filled in by the bot from members wearing it (2026-11-20), so
    it is not something an admin set."""
    try:
        s = await TrackerActions.get_tag_tracker_settings(guild_id)
    except Exception:
        logger.debug("tag_tracker summary lookup failed", exc_info=True)
        return []
    return ["role"] if s.get("tag_tracker_role_id") else []


async def tag_tracker_summary_text(guild_id: int) -> str:
    """One-line summary for the Trackers menu and the overview detail.

    An ``action`` node has no generic value the engine can render, so it supplies its
    own text. Returns an engine "unset" string when nothing is set, or the category
    badge would count it as configured.
    """
    try:
        s = await TrackerActions.get_tag_tracker_settings(guild_id)
    except Exception:
        logger.debug("tag_tracker summary text failed", exc_info=True)
        return "Not configured"

    tag = s.get("tag_tracker_server_tag")
    has_role = bool(s.get("tag_tracker_role_id"))
    if not has_role and not s.get("tag_tracker_enabled"):
        return "Not configured"

    state = "Enabled" if s.get("tag_tracker_enabled") else "Disabled"
    parts = [state]
    parts.append(f"tag {tag}" if tag else "tag not seen yet")
    parts.append("role set" if has_role else "no role")
    return ", ".join(parts)


class _TagTrackerFlow(PanelFlow):
    node_key = "tag_tracker"
    # The stored settings' own section (round J5, 2026-12-25), so a write passing its
    # setting's path as ``key`` is named in the change history as the dashboard's change of
    # it. Entries stored under ("trackers", "tag_tracker") before keep their name.
    audit_section = "tag_tracker"

    async def _layout(self) -> discord.ui.LayoutView:
        settings = await TrackerActions.get_tag_tracker_settings(self.guild.id)
        tag, wearers = TrackerActions.detect_server_tag(self.guild)
        blocked, notices = await self.readiness_notices(
            "tag_tracker.enabled", is_on=bool(settings.get("tag_tracker_enabled")),
            feature_key="tag_tracker",
        )
        return build_tag_tracker_settings_view(
            settings=settings,
            guild=self.guild,
            available=TrackerActions.server_tags_available(self.guild),
            detected_tag=tag,
            wearers=wearers,
            on_toggle=self._toggle,
            on_role_select=self._select_role,
            on_refresh_tag=self._refresh_tag,
            on_cancel=self._back_to_parent,
            toggle_blocked=blocked,
            notices=notices,
            role_locked=await self.lock_text("tag_tracker.role_id"),
            on_role_clear=self._clear_role,
            # Round F1 (2026-12-23): hidden while the tracker is off (round F2: nothing
            # saved keeps it from switching on, so nothing is kept back).
            role_hidden=await self.setting_hidden("tag_tracker.role_id"),
        )

    async def start(self, interaction: discord.Interaction) -> None:
        await self._render(interaction, await self._layout())

    async def _toggle(self, interaction: discord.Interaction, enabled: bool) -> None:
        # Switching on needs a server that can have a tag at all. The tag itself is not
        # needed: members are matched by this server's id, and its text is filled in from
        # whoever wears it. Nor is the role since round E1 (2026-12-22, owner ruling "the
        # bot ignores settings that are not set"): the role picker is locked while the
        # tracker is off, and with no role the sweep does nothing (``tag_tracker.py``
        # :175); the screen says what is still to pick.
        if enabled:
            if not TrackerActions.server_tags_available(self.guild):
                await self._notice(interaction, "Server Tags Not Available", NO_TAGS_TEXT)
                return
            # Its own needs only (round F2, 2026-12-23: a saved role never prevents
            # enabling; a stored role the bot cannot hand out is shown here once on).
            verdict = await self.switch_on_verdict("tag_tracker", "tag_tracker.enabled")
            if await self.refuse(interaction, verdict, title="Cannot Enable"):
                return

        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        if not await TrackerActions.set_tag_tracker_enabled(self.guild.id, enabled):
            await self._failure_notice(
                interaction, "Failed to Save", "Could not change the Tag Tracker setting.",
            )
            return
        if not enabled:
            # Off, the sweep does not run, so its incident closes (2026-12-21).
            await self.forget_switched_off("tag_tracker.enabled", False)
        await self._after_write(interaction, "toggle", not enabled, enabled)
        await self._render(interaction, await self._layout())

    async def _select_role(self, interaction: discord.Interaction, role_id: int) -> None:
        # Locked while the tracker is off (round E1); a switch that cannot be read refuses.
        locked = await self.lock_text("tag_tracker.role_id", fail_closed=True)
        if locked is not None:
            await self._notice(interaction, LOCKED_TITLE, locked)
            return
        refusal = await feature_save_refusal(
            self.cog, self.node, "tag_tracker", self.guild, [role_id], title="Cannot Use That Role",
        )
        if refusal is not None:
            await self._send_ephemeral(interaction, refusal, "refusal")
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        old = (await TrackerActions.get_tag_tracker_settings(self.guild.id)).get("tag_tracker_role_id")
        if not await TrackerActions.set_tag_tracker_role(self.guild.id, role_id):
            await self._failure_notice(interaction, "Failed to Save", "Could not save that role.")
            return
        # A CHANGED role clears the tag_tracker incident (2026-12-21, owner ruling).
        await self.forget_changed_setting("tag_tracker.role_id", old, role_id)
        await self._after_write(interaction, "set", old, role_id, key="tag_tracker.role_id")
        await self._render(interaction, await self._layout())

    async def _clear_role(self, interaction: discord.Interaction) -> None:
        """Clear the tracked role (round E3): never locked, since clearing is the way out
        of a role the bot cannot hand out while the tracker is off."""
        old = (await TrackerActions.get_tag_tracker_settings(self.guild.id)).get("tag_tracker_role_id")
        if not old:
            await self._refresh_then_notice(
                interaction, "Nothing to Clear", "No role is set. Showing the current settings.",
                await self._layout(),
            )
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        if not await TrackerActions.set_tag_tracker_role(self.guild.id, None):
            await self._failure_notice(interaction, "Failed to Save", "Could not clear that role.")
            return
        # A CHANGED role clears the tag_tracker incident, as a pick does (2026-12-21).
        await self.forget_changed_setting("tag_tracker.role_id", old, None)
        await self._after_write(interaction, "clear", old, None, key="tag_tracker.role_id")
        await self._render(interaction, await self._layout())

    async def _refresh_tag(self, interaction: discord.Interaction) -> None:
        """Re-read the tag text from members wearing it right now and save it.

        No network call: it reads the bot's member cache, so it answers inside
        the interaction window. The screen already shows the live reading; this
        button is for storing it straight away instead of at the next hourly
        sweep, so the dashboard shows it too."""
        tag, wearers = TrackerActions.detect_server_tag(self.guild)
        if not tag:
            await self._render(interaction, await self._layout())
            await self._notice(
                interaction, "Nobody Is Wearing It Yet",
                NO_WEARERS_TEXT if TrackerActions.server_tags_available(self.guild) else NO_TAGS_TEXT,
            )
            return
        old = (await TrackerActions.get_tag_tracker_settings(self.guild.id)).get("tag_tracker_server_tag")
        if old != tag:
            if not self._allowed(interaction):
                await self._too_fast(interaction)
                return
            if not await TrackerActions.set_tag_tracker_server_tag(self.guild.id, tag):
                await self._failure_notice(interaction, "Failed to Save", "Could not save the server tag.")
                return
            await self._after_write(interaction, "set", old, tag, key="tag_tracker.server_tag")
        await self._render(interaction, await self._layout())


def build_tag_tracker_node() -> PanelNode:
    """The ``action`` node behind Trackers -> Tag Tracker."""

    async def _on_run(cog, interaction, guild, ctx: ActionContext) -> None:
        await _TagTrackerFlow(cog, guild, ctx, node).start(interaction)

    node = PanelNode(
        key="tag_tracker",
        label=layout_label("trackers/tag_tracker"),
        kind="action",
        description=describe("trackers/tag_tracker"),
        on_run=_on_run,
        get_values=tag_tracker_summary_values,
        summary_builder=tag_tracker_summary_text,
        counts_as_setting=True,
        # The role picker's save is checked by the manifest (``_select_role``).
        permission_feature="tag_tracker",
        permission_setting="tag_tracker.role_id",
    )
    return node


# ── Boost Tracker ─────────────────────────────────────────────────────────────

async def boost_tracker_summary_values(guild_id: int) -> list:
    """Non-empty when a boost log channel is configured."""
    try:
        s = await TrackerActions.get_boost_tracker_settings(guild_id)
    except Exception:
        logger.debug("boost_tracker summary lookup failed", exc_info=True)
        return []
    channel_id = s.get("boost_log_channel_id")
    return [str(channel_id)] if channel_id else []


async def boost_tracker_summary_text(guild_id: int) -> str:
    """One-line summary for the Trackers menu and the overview detail."""
    try:
        s = await TrackerActions.get_boost_tracker_settings(guild_id)
    except Exception:
        logger.debug("boost_tracker summary text failed", exc_info=True)
        return "Not configured"

    channel_id = s.get("boost_log_channel_id")
    if not channel_id:
        return "Not configured"
    state = "Enabled" if s.get("boost_enabled") else "Disabled"
    return f"{state}, <#{channel_id}>"


class _BoostTrackerFlow(PanelFlow):
    node_key = "boost_tracker"
    audit_section = "boost"  # the stored settings' own section, as the Tag Tracker's

    async def _layout(self) -> discord.ui.LayoutView:
        settings = await TrackerActions.get_boost_tracker_settings(self.guild.id)
        blocked, notices = await self.readiness_notices(
            "boost.enabled", is_on=bool(settings.get("boost_enabled")),
            feature_key="boost_tracker",
        )
        return build_boost_tracker_settings_view(
            settings=settings,
            guild=self.guild,
            on_toggle=self._toggle,
            on_channel_select=self._select_channel,
            on_cancel=self._back_to_parent,
            toggle_blocked=blocked,
            notices=notices,
            channel_locked=await self.lock_text("boost.channel_id"),
            on_channel_clear=self._clear_channel,
            # Round F1 (2026-12-23): hidden while the tracker is off (round F2: nothing
            # saved keeps it from switching on, so nothing is kept back).
            channel_hidden=await self.setting_hidden("boost.channel_id"),
        )

    async def start(self, interaction: discord.Interaction) -> None:
        await self._render(interaction, await self._layout())

    async def _toggle(self, interaction: discord.Interaction, enabled: bool) -> None:
        # No channel is needed first since round E1 (2026-12-22, owner ruling "the bot
        # ignores settings that are not set"): the channel picker is locked while the
        # tracker is off, with no channel a boost is simply not logged
        # (``boost_tracker.py`` :364), and the screen says what is still to pick.
        if enabled:
            # Its own needs only (round F2, 2026-12-23: a saved channel never prevents
            # enabling; a stored channel the bot cannot post in is shown here once on).
            verdict = await self.switch_on_verdict("boost_tracker", "boost.enabled")
            if await self.refuse(interaction, verdict, title="Cannot Enable"):
                return

        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        if not await TrackerActions.set_boost_enabled(self.guild.id, enabled):
            await self._failure_notice(
                interaction, "Failed to Save", "Could not change the Boost Tracker setting.",
            )
            return
        await self._after_write(interaction, "toggle", not enabled, enabled)
        await self._render(interaction, await self._layout())

    async def _select_channel(self, interaction: discord.Interaction, channel_id: int) -> None:
        # Locked while the tracker is off (round E1); a switch that cannot be read refuses.
        locked = await self.lock_text("boost.channel_id", fail_closed=True)
        if locked is not None:
            await self._notice(interaction, LOCKED_TITLE, locked)
            return
        refusal = await feature_save_refusal(
            self.cog, self.node, "boost_tracker", self.guild, [channel_id],
            title="Cannot Use That Channel",
        )
        if refusal is not None:
            await self._send_ephemeral(interaction, refusal, "refusal")
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return

        old = (await TrackerActions.get_boost_tracker_settings(self.guild.id)).get("boost_log_channel_id")
        if not await TrackerActions.set_boost_log_channel(self.guild.id, channel_id):
            await self._failure_notice(interaction, "Failed to Save", "Could not save that channel.")
            return
        await self._after_write(interaction, "set", old, channel_id, key="boost.channel_id")
        await self._render(interaction, await self._layout())

    async def _clear_channel(self, interaction: discord.Interaction) -> None:
        """Clear the boost log channel (round E3): never locked, as the Tag Tracker's
        Clear Role."""
        old = (await TrackerActions.get_boost_tracker_settings(self.guild.id)).get("boost_log_channel_id")
        if not old:
            await self._refresh_then_notice(
                interaction, "Nothing to Clear", "No channel is set. Showing the current settings.",
                await self._layout(),
            )
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        if not await TrackerActions.set_boost_log_channel(self.guild.id, None):
            await self._failure_notice(interaction, "Failed to Save", "Could not clear that channel.")
            return
        await self._after_write(interaction, "clear", old, None, key="boost.channel_id")
        await self._render(interaction, await self._layout())


def build_boost_tracker_node() -> PanelNode:
    """The ``action`` node behind Trackers -> Boost Tracker."""

    async def _on_run(cog, interaction, guild, ctx: ActionContext) -> None:
        await _BoostTrackerFlow(cog, guild, ctx, node).start(interaction)

    node = PanelNode(
        key="boost_tracker",
        label=layout_label("trackers/boost_tracker"),
        kind="action",
        description=describe("trackers/boost_tracker"),
        on_run=_on_run,
        get_values=boost_tracker_summary_values,
        summary_builder=boost_tracker_summary_text,
        counts_as_setting=True,
        # The channel picker's save is checked by the manifest (``_select_channel``).
        permission_feature="boost_tracker",
        permission_setting="boost.channel_id",
    )
    return node
