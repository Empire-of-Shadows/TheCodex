"""
New Member Config Views.

Status formatter for the New Members configuration panel. Every New Members editor is
handled by the generic panel engine (see the new-member nodes in panel_configs.py), so
this module holds only the read-only status body.
"""

from typing import Any, Dict

import discord

from .panel_engine import NOT_SET
from storage.settings.layout import NO_GREETING_MESSAGE, label, option_labels

_SETTINGS = "new_members/nm_settings"
# The account ages the setting offers, in its own words.
_AGE_LABELS = option_labels(f"{_SETTINGS}/nm_account_age")


def format_new_member_status(overview: Dict[str, Any], guild: discord.Guild) -> str:
    """Format a read-only status overview of New Members configuration as markdown.

    Consumed by the shared ``info_action`` node (see ``panel_configs.py``), which
    renders the header and Back button around this body.
    """
    age = overview.get("account_age_requirement_days", 90)
    auto_kick = overview.get("auto_kick_new_accounts", False)
    # Owner ruling 2026-12-22: no switches; each runs while Processing is on and its
    # channel or role is set (``greeting_is_on`` / ``whitelist_is_on``).
    greeting = "Enabled" if overview.get("greeting_on", False) else "Disabled"
    if greeting == "Enabled":
        published = overview.get("greeting_published", False)
        if published is None:
            greeting = "Enabled, but the greeting could not be read"
        elif not published:
            greeting = NO_GREETING_MESSAGE
    whitelist_on = overview.get("whitelist_on", False)
    whitelist_role_id = overview.get("whitelist_role_id")
    whitelist_role_name = (overview.get("whitelist_role_name") or "").strip()
    greeting_channel_id = overview.get("greeting_channel_id")
    stats = overview.get("whitelist_stats", {})

    # Greeting channel display
    if greeting_channel_id:
        greeting_ch = guild.get_channel(greeting_channel_id)
        greeting_display = greeting_ch.mention if greeting_ch else f"Not found ({greeting_channel_id})"
    else:
        greeting_display = NOT_SET

    # Whitelist role display (a stored name with no id is the role the bot looks for)
    if whitelist_role_id:
        role = guild.get_role(whitelist_role_id)
        role_display = role.mention if role else f"Not found ({whitelist_role_id})"
    elif whitelist_role_name:
        role_display = f"Any role named {discord.utils.escape_markdown(whitelist_role_name)}"
    else:
        role_display = NOT_SET

    return (
        f"**Server:** {guild.name}\n"
        f"**{label(f'{_SETTINGS}/nm_account_age')}:** {_AGE_LABELS.get(age, f'{age} Days')}\n"
        f"**{label(f'{_SETTINGS}/nm_auto_kick')}:** "
        f"{'Enabled' if auto_kick else 'Disabled'}\n"
        f"**Greeting Messages:** {greeting}\n"
        f"**{label('new_members/nm_greeting_channel')}:** {greeting_display}\n"
        f"**Whitelist:** {'Enabled' if whitelist_on else 'Disabled'}\n"
        f"**{label('new_members/nm_whitelist_role')}:** {role_display}\n\n"
        f"**Whitelist Stats:**\n"
        f"- Active entries: {stats.get('active', 0)}\n"
        f"- Inactive entries: {stats.get('inactive', 0)}\n"
        f"- Total entries: {stats.get('total', 0)}\n"
        f"- Roles currently assigned: {stats.get('role_assigned', 0)}"
    )
