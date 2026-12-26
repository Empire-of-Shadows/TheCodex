"""
Drops Config Views using Discord Components v2.

Panel views for managing the Updates & Drops system configuration:
- Drops posting channel
- Tracked channels (Updates / Free / Prime)
- Read-only status with stats
"""

import discord
from typing import Callable, Awaitable, Dict, Any, Optional, Sequence, Tuple

from .base import AdminLayoutBuilder, cid, notice_blocks, readonly_container, editable_container
from .tracker_views import CLEAR_STILL_WORKS
from storage.settings.layout import describe, label, readout


TRACKER_CATEGORIES = ("Updates", "Free", "Prime")

# The Drops Channel screen's description while its picker is hidden (round F1,
# 2026-12-23): there is no picker "below" until Updates & Drops is switched on.
DROPS_CHANNEL_HIDDEN_TEXT = (
    "Posts the daily Prime Gaming drops in a channel. Switch Updates & Drops on to pick it."
)


def build_drops_channel_view(
    settings: Dict[str, Any],
    guild: discord.Guild,
    on_channel_select: Callable[[discord.Interaction, int], Awaitable[None]],
    on_cancel: Callable[[discord.Interaction], Awaitable[None]],
    on_toggle: Callable[[discord.Interaction], Awaitable[None]] | None = None,
    *,
    toggle_blocked: bool = False,
    notices: Sequence[Tuple[str, Optional[str]]] = (),
    channel_locked: Optional[str] = None,
    on_channel_clear: Optional[Callable[[discord.Interaction], Awaitable[None]]] = None,
    channel_hidden: bool = False,
) -> discord.ui.LayoutView:
    """Build the Drops posting channel configuration view.

    Round E1 (2026-12-22, owner rulings): the Enable button is always there (Updates &
    Drops switches on with no channel picked; nothing is posted until one is), greyed out
    by ``toggle_blocked`` while off and the bot could not honour it; ``notices`` are the
    "Missing permissions" and "Still to set up" blocks (``PanelFlow.readiness_notices``);
    ``channel_locked`` (the manifest lock's text) greys out the picker while it is off.

    Round E3 (2026-12-22, "no dead ends"): with a channel saved, ``on_channel_clear`` adds
    a Clear Channel button that is never greyed out, on or off (a lock never refuses a
    clear).

    Round F1 (2026-12-23, owner ruling "until settings are enabled, hide their
    settings"): ``channel_hidden`` (``PanelFlow.setting_hidden``) leaves out the current
    channel, the picker and Clear Channel while Updates & Drops is off; the status, the
    Enable button and the notices stay. A channel that keeps Updates & Drops from being
    switched on is never hidden (the flow passes False), so it can still be cleared."""
    builder = AdminLayoutBuilder()

    channel_id = settings.get("drops_channel_id")
    enabled = settings.get("drops_enabled", False)

    if channel_id:
        channel = guild.get_channel(channel_id)
        channel_display = channel.mention if channel else f"Not found ({channel_id})"
    else:
        channel_display = "Not configured"

    status_display = "✅ Enabled" if enabled else "❌ Disabled"

    builder.add_header(f"## {label('updates_drops/drops_channel')}")
    builder.add_item(readonly_container(discord.ui.TextDisplay(
        DROPS_CHANNEL_HIDDEN_TEXT if channel_hidden
        else describe("updates_drops/drops_channel")
    )))

    if channel_hidden:
        hidden_items: list[discord.ui.Item] = [
            discord.ui.TextDisplay(f"**{label('updates_drops')}:** {status_display}"),
        ]
        if on_toggle is not None:
            toggle_btn = discord.ui.Button(
                label="Disable" if enabled else "Enable",
                style=discord.ButtonStyle.danger if enabled else discord.ButtonStyle.success,
                custom_id=cid("editor", "toggle", "drops_channel"),
                disabled=toggle_blocked and not enabled,
            )
            toggle_btn.callback = on_toggle
            hidden_items.append(discord.ui.ActionRow(toggle_btn))
        builder.add_item(editable_container(*hidden_items))
        for block in notice_blocks(notices):
            builder.add_item(block)
        back_btn = discord.ui.Button(
            label="Back",
            style=discord.ButtonStyle.secondary,
            custom_id=cid("editor", "back", "drops_channel"),
        )
        back_btn.callback = on_cancel
        builder.add_item(discord.ui.ActionRow(back_btn))
        return builder.build()

    channel_select = discord.ui.ChannelSelect(
        placeholder="Select drops posting channel...",
        custom_id=cid("editor", "select", "drops_channel"),
        channel_types=[discord.ChannelType.text, discord.ChannelType.news],
        default_values=(
            [discord.Object(id=int(channel_id))] if channel_id else []
        ),
        disabled=bool(channel_locked),
    )

    async def channel_callback(interaction: discord.Interaction):
        selected_channel = interaction.data["values"][0]
        await on_channel_select(interaction, int(selected_channel))

    channel_select.callback = channel_callback

    select_row = discord.ui.ActionRow()
    select_row.add_item(channel_select)

    status_text = (
        f"**{label('updates_drops/drops_channel')}:** {channel_display}\n"
        f"**{label('updates_drops')}:** {status_display}"
    )
    if channel_locked:
        status_text += f"\n\n{channel_locked}"
        if channel_id and on_channel_clear is not None:
            status_text += f" {CLEAR_STILL_WORKS}"
    editor_items: list[discord.ui.Item] = [
        discord.ui.TextDisplay(status_text),
        select_row,
    ]

    # Discord rejects an empty ActionRow (400, "Must be between 1 and 5 in length"), so
    # the row is only added with a button in it.
    btn_row = discord.ui.ActionRow()
    if on_toggle is not None:
        toggle_btn = discord.ui.Button(
            label="Disable" if enabled else "Enable",
            style=discord.ButtonStyle.danger if enabled else discord.ButtonStyle.success,
            custom_id=cid("editor", "toggle", "drops_channel"),
            # Switching off always works.
            disabled=toggle_blocked and not enabled,
        )
        toggle_btn.callback = on_toggle
        btn_row.add_item(toggle_btn)
    if channel_id and on_channel_clear is not None:
        clear_btn = discord.ui.Button(
            label="Clear Channel",
            style=discord.ButtonStyle.danger,
            custom_id=cid("editor", "clear", "drops_channel"),
        )
        clear_btn.callback = on_channel_clear
        btn_row.add_item(clear_btn)
    if btn_row.children:
        editor_items.append(btn_row)

    builder.add_item(editable_container(*editor_items))
    for block in notice_blocks(notices):
        builder.add_item(block)

    done_btn = discord.ui.Button(
        label="Back",
        style=discord.ButtonStyle.secondary,
        custom_id=cid("editor", "back", "drops_channel"),
    )
    done_btn.callback = on_cancel

    done_row = discord.ui.ActionRow()
    done_row.add_item(done_btn)
    builder.add_item(done_row)

    return builder.build()


def build_drops_tracker_view(
    settings: Dict[str, Any],
    guild: discord.Guild,
    on_channel_select: Callable[[discord.Interaction, str, int], Awaitable[None]],
    on_remove: Callable[[discord.Interaction, str], Awaitable[None]],
    on_cancel: Callable[[discord.Interaction], Awaitable[None]],
    *,
    locked: Optional[str] = None,
    hidden: bool = False,
) -> discord.ui.LayoutView:
    """Build the tracked channels configuration view (Updates/Free/Prime).

    Round E1 (2026-12-22): ``locked`` (the manifest lock's text) greys out every picker
    while Updates & Drops is off, and says so. Round E3 ("no dead ends"): the Clear
    buttons stay usable while it is off, since a lock never refuses a clear.

    Round F1 (2026-12-23, owner ruling "until settings are enabled, hide their
    settings"): ``hidden`` (``PanelFlow.setting_hidden``) leaves out the listing, the
    pickers and the Clear buttons while Updates & Drops is off, and says only the lock's
    line (this screen has no Enable button). A tracked channel that keeps Updates & Drops
    from being switched on is never hidden (the flow passes False)."""
    builder = AdminLayoutBuilder()

    tracker_channels = settings.get("drops_tracker_channels", {})

    if hidden:
        builder.add_header(f"## {label('updates_drops/drops_tracker')}")
        builder.add_item(readonly_container(discord.ui.TextDisplay(
            describe("updates_drops/drops_tracker")
        )))
        if locked:
            builder.add_item(editable_container(discord.ui.TextDisplay(locked)))
        back_btn = discord.ui.Button(
            label="Back",
            style=discord.ButtonStyle.secondary,
            custom_id=cid("editor", "back", "drops_tracker"),
        )
        back_btn.callback = on_cancel
        builder.add_item(discord.ui.ActionRow(back_btn))
        return builder.build()

    lines = []
    for category in TRACKER_CATEGORIES:
        ch_id = tracker_channels.get(category)
        if ch_id:
            ch = guild.get_channel(ch_id)
            display = ch.mention if ch else f"Not found ({ch_id})"
        else:
            display = "Not configured"
        lines.append(f"- **{category}:** {display}")

    builder.add_header(f"## {label('updates_drops/drops_tracker')}")
    builder.add_item(readonly_container(discord.ui.TextDisplay(
        describe("updates_drops/drops_tracker")
    )))

    listing = "\n".join(lines)
    if locked:
        listing += f"\n\n{locked}"
        if any(tracker_channels.get(category) for category in TRACKER_CATEGORIES):
            listing += f" {CLEAR_STILL_WORKS}"
    editor_items: list[discord.ui.Item] = [discord.ui.TextDisplay(listing)]
    for category in TRACKER_CATEGORIES:
        cat_ch_id = tracker_channels.get(category)
        ch_select = discord.ui.ChannelSelect(
            placeholder=f"Set channel for {category}...",
            custom_id=cid("editor", "select", f"drops_tracker_{category.lower()}"),
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            default_values=(
                [discord.Object(id=int(cat_ch_id))] if cat_ch_id else []
            ),
            disabled=bool(locked),
        )

        def _make_ch_callback(cat: str):
            async def ch_callback(interaction: discord.Interaction):
                selected_ch = interaction.data["values"][0]
                await on_channel_select(interaction, cat, int(selected_ch))
            return ch_callback

        ch_select.callback = _make_ch_callback(category)
        ch_row = discord.ui.ActionRow()
        ch_row.add_item(ch_select)
        editor_items.append(ch_row)

    # One "Clear" button per category that currently has a channel. Without these
    # a category could be re-pointed but never emptied again, and `on_remove` had
    # no way to fire at all.
    clear_row = discord.ui.ActionRow()
    for category in TRACKER_CATEGORIES:
        if not tracker_channels.get(category):
            continue
        clear_btn = discord.ui.Button(
            label=f"Clear {category}",
            style=discord.ButtonStyle.danger,
            custom_id=cid("editor", "remove", f"drops_tracker_{category.lower()}"),
        )

        def _make_remove_callback(cat: str):
            async def remove_callback(interaction: discord.Interaction):
                await on_remove(interaction, cat)
            return remove_callback

        clear_btn.callback = _make_remove_callback(category)
        clear_row.add_item(clear_btn)

    if len(clear_row.children) > 0:
        editor_items.append(clear_row)

    builder.add_item(editable_container(*editor_items))

    done_btn = discord.ui.Button(
        label="Back",
        style=discord.ButtonStyle.secondary,
        custom_id=cid("editor", "back", "drops_tracker"),
    )
    done_btn.callback = on_cancel

    btn_row = discord.ui.ActionRow()
    btn_row.add_item(done_btn)
    builder.add_item(btn_row)

    return builder.build()


def format_drops_status(overview: Dict[str, Any], guild: discord.Guild) -> str:
    """Format a read-only status overview of drops configuration and stats as markdown.

    Consumed by the shared ``info_action`` node (see ``panel_configs.py``), which
    renders the header and Back button around this body.
    """
    # Drops channel
    drops_ch_id = overview.get("drops_channel_id")
    if drops_ch_id:
        ch = guild.get_channel(drops_ch_id)
        drops_display = ch.mention if ch else f"Not found ({drops_ch_id})"
    else:
        drops_display = "Not configured"

    enabled_display = "✅ Enabled" if overview.get("drops_enabled", False) else "❌ Disabled"

    # Tracked channels
    tracker_channels = overview.get("drops_tracker_channels", {})
    tracker_lines = []
    for category in TRACKER_CATEGORIES:
        ch_id = tracker_channels.get(category)
        if ch_id:
            ch = guild.get_channel(ch_id)
            display = ch.mention if ch else f"Not found ({ch_id})"
        else:
            display = "Not configured"
        tracker_lines.append(f"- **{category}:** {display}")

    # Stats
    stats = overview.get("stats", {})
    stats_lines = []
    for category in TRACKER_CATEGORIES:
        cat_stats = stats.get(category, {})
        total = cat_stats.get("total_count", 0)
        avg = cat_stats.get("average_per_month", 0.0)
        months = cat_stats.get("months_with_data", 0)
        stats_lines.append(f"- **{category}:** {total} total | {avg}/mo avg | {months} months tracked")

    schedule = overview.get("schedule", {}) or {}
    sched_hour = schedule.get("hour", 6)
    sched_min = schedule.get("minute", 30)
    sched_tz = schedule.get("timezone", "America/Chicago")
    schedule_display = f"{sched_hour:02d}:{sched_min:02d} {sched_tz}"

    return (
        f"**Server:** {guild.name}\n"
        f"**{label('updates_drops')}:** {enabled_display}\n"
        f"**{label('updates_drops/drops_channel')}:** {drops_display}\n"
        f"**{label('updates_drops/drops_schedule')}:** {schedule_display}\n\n"
        f"**{label('updates_drops/drops_tracker')}:**\n" + "\n".join(tracker_lines) + "\n"
        # Every message in a tracked channel is counted (Features/updates-drops/
        # drops-tracker.py), not only drops, so the counts are named for that (round J4).
        f"**{readout('updates_drops', 'tracked_posts')}:**\n" + "\n".join(stats_lines)
    )
