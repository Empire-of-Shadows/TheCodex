"""
Admin panel branding text for TheCodex.

NOTE: the admin-panel engine does NOT import this file. It reads branding only through the
seam -- ``bindings.py`` re-exports the strings the engine consumes (SETUP_GUIDE_TEXT,
OVERVIEW_FOOTER), which the engine imports from ``.settings.bindings``. Keeping these strings
in a separate module is a codex-side organizational choice; a bot may equally inline them in
``bindings.py`` (relay does). Empty string for unused fields.

Fields (re-exported through bindings.py):
    SETUP_GUIDE_TEXT:   Quick-setup guidance shown above the overview.
    PANEL_TITLE:        Title rendered at the top of the master panel.
    PANEL_DESCRIPTION:  Short description shown beneath PANEL_TITLE.
    OVERVIEW_FOOTER:    Optional tagline/footer text. Empty string disables it.
"""

from storage.settings.layout import label

SETUP_GUIDE_TEXT = (
    "**Quick Setup Guide**\n"
    "Configure these areas in order - later features depend on the earlier ones.\n"
    "\n"
    "**1\\. Panel Access Roles**\n"
    "Give users permission to open the admin panel.\n"
    # No blank line after a bullet list - Discord's list block carries its own
    # bottom margin, and an explicit blank line stacks into a double gap.
    "- Set **Panel Access Roles** so trusted members can open this panel without "
    "Manage Server. Holders get the same full access as Manage Server.\n"
    "**2\\. Embed Settings**\n"
    "Control who can create embeds and what they look like.\n"
    "- Set **Embed Channels** first: with none listed, members with a tier can post "
    "embeds in every channel they can write in, except announcement channels.\n"
    "- Map roles to tiers under **Role Tier Mapping** next; limits, colors and "
    "feature access only apply to tiers that have roles.\n"
    "- Optionally adjust **Description Limits**, **Color Sets**, and "
    "**Feature Access**.\n"
    "**3\\. Enable a Feature**\n"
    "Open a feature and press **Enable**: its channel and other settings show once it "
    "is on. Then pick where it posts.\n"
    f"- **{label('wyr_settings/wyr_channel')}** - questions only post once it is set.\n"
    "- **Greeting Channel** - greetings only send once it is set.\n"
    "- **Drops Channel**, **Announcement Channel**, **Suggestion Channel**, "
    "**Guide Channel** - set per feature you want enabled.\n"
    f"- **{label('guide_settings/guide_upload')}** and **{label('new_members/nm_greeting_builder')}** "
    "- members see what you upload once you press **Publish**.\n"
    "**4\\. Feature Tuning**\n"
    "Fine-tune each feature's behavior once its channel is set.\n"
    "- Open each feature group below to tune schedules, ping roles, thread "
    "behavior, whitelist roles, and JSON layouts.\n"
    "Toggle **Show Config Details** below to see the current value of every "
    "setting at a glance."
)

PANEL_TITLE = "Server Configuration"

PANEL_DESCRIPTION = "Configure TheCodex bot settings for this server."

OVERVIEW_FOOTER = ""
