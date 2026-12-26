"""
WYR Config Views.

Status formatter for the WYR configuration panel. Every WYR editor is handled by the
generic panel engine (see the WYR nodes in panel_configs.py), so this module holds only
the read-only status body.
"""

from typing import Any, Dict

import discord

from .panel_engine import NOT_SET
from storage.settings.layout import label, option_labels, part_label
from storage.settings.wyr_rules import (
    BLOCKED_CATEGORY,
    BLOCKED_CHANNEL,
    BLOCKED_EMPTY,
    BLOCKED_TYPE,
)

# The choices of the settings picked from a list, in the settings' own words.
_ARCHIVE_LABELS = option_labels("wyr_settings/wyr_thread/wyr_thread_archive")
_CATEGORY_LABELS = option_labels("wyr_settings/wyr_category")
_CLEANUP_LABELS = option_labels("wyr_settings/wyr_cleanup")
_THREAD_FORMAT = "wyr_settings/wyr_thread/wyr_thread_format"

# Why nothing can be posted, and the setting to look at (the overview strip says the same).
_NOTHING_TO_POST = {
    BLOCKED_EMPTY: (f"the bank chosen in **{label('wyr_settings/wyr_questions/wyr_question_source')}** "
                    "has no questions yet."),
    BLOCKED_TYPE: ("the bank has no questions of a type this server posts. Look at "
                   f"**{label('wyr_settings/wyr_questions/wyr_question_formats')}**."),
    BLOCKED_CATEGORY: ("the bank has no questions of the category this server posts. Look at "
                       f"**{label('wyr_settings/wyr_category')}**."),
    BLOCKED_CHANNEL: ("only NSFW questions are left, and those need an age-restricted channel. "
                      f"Look at **{label('wyr_settings/wyr_channel')}**."),
}


def format_wyr_status(overview: Dict[str, Any], guild: discord.Guild) -> str:
    """Format a read-only status overview of WYR configuration as markdown.

    Consumed by the shared ``info_action`` node (see ``panel_configs.py``), which renders
    the header and Back button around this body. Every setting is named by its layout label
    and a picked value by its option's (round J4, 2026-12-25).
    """
    channel_id = overview.get("wyr_channel_id")
    ping_role_id = overview.get("wyr_ping_role_id")
    hour = overview.get("hour", 6)
    minute = overview.get("minute", 0)
    tz = overview.get("timezone", "America/Chicago")
    category = overview.get("default_category", "sfw")
    name_fmt = overview.get("thread_name_format", "")
    starter = overview.get("thread_starter_message", "")
    archive = overview.get("thread_auto_archive", 1440)
    cleanup = overview.get("mapping_cleanup_days", 30)
    prompt_enabled = overview.get("subscribe_prompt_enabled", True)

    archive_label = _ARCHIVE_LABELS.get(archive, f"{archive} min")

    if channel_id:
        channel = guild.get_channel(channel_id)
        channel_display = channel.mention if channel else f"Not found ({channel_id})"
    else:
        channel_display = NOT_SET

    if ping_role_id:
        role = guild.get_role(ping_role_id)
        ping_display = role.mention if role else f"Not found ({ping_role_id})"
    else:
        ping_display = NOT_SET

    starter_display = f"{starter[:100]}{'...' if len(starter) > 100 else ''}"

    # Whether the daily question is being posted at all: the first thing an
    # admin reading this screen needs to know.
    enabled = bool(overview.get("enabled", False))

    body = (
        f"**Server:** {guild.name}\n"
        f"**{label('wyr_settings')}:** {'Enabled' if enabled else 'Disabled'}\n"
        f"**{label('wyr_settings/wyr_channel')}:** {channel_display}\n"
        f"**{label('wyr_settings/wyr_ping_role')}:** {ping_display}\n"
        f"**{label('wyr_settings/wyr_subscribe_prompt')}:** "
        f"{'Enabled' if prompt_enabled else 'Disabled'}\n"
        f"**{label('wyr_settings/wyr_schedule')}:** {hour:02d}:{minute:02d} ({tz})\n"
        f"**{label('wyr_settings/wyr_category')}:** {_CATEGORY_LABELS.get(category, category)}\n"
        f"**{part_label(_THREAD_FORMAT, 'wyr.thread_name_format')}:** `{name_fmt}`\n"
        f"**{part_label(_THREAD_FORMAT, 'wyr.thread_starter_message')}:** {starter_display}\n"
        f"**{label('wyr_settings/wyr_thread/wyr_thread_archive')}:** {archive_label}\n"
        f"**{label('wyr_settings/wyr_cleanup')}:** {_CLEANUP_LABELS.get(cleanup, f'{cleanup} Days')}"
    )

    # The question-content block, when the overview carries it. Without this,
    # View Status silently omits the settings that decide whether anything gets
    # posted at all - which is worse than not having the screen.
    questions = overview.get("questions")
    if questions:
        from .wyr_question_views import format_question_bank_status
        body += "\n\n" + format_question_bank_status(questions)
        # Switched on with a channel, and still nothing goes out.
        blocked = _NOTHING_TO_POST.get(questions.get("blocked_by"))
        if enabled and channel_id and blocked:
            body += f"\n\n⚠️ Nothing can be posted: {blocked}"

    return body
