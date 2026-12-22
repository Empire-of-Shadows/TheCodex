"""TheCodex's permission manifest (bot-owned seam; template
``EmpireSystems/Settings/storage/permissions_reference.py``).

The one declaration of what TheCodex installs with and what each feature needs from
Discord. The admin panel (``PanelNode.permission_feature`` / ``permission_setting`` and the
bespoke flows) reads it, so a need is written here once.

Rules (owner, 2026-12-21):

- ``INSTALL`` is the invite (309237763072): View Channel, Send Messages, Embed Links,
  Attach Files, Read Message History, Create Public Threads and Send Messages in Threads.
  Every elevated permission (Manage Roles, Kick Members, Manage Threads) is asked for by
  the feature that needs it, with a Grant permissions button. Mention Everyone is never
  asked for: a WYR ping role nobody may mention is a warning naming both fixes.
- Settings are named by their dotted path in the guild config document, the path the
  dashboard writes. The values handed to the evaluator are the RESOLVED settings
  (``admin/settings/bindings.PERMISSION_VALUES``): defaults filled in.
- A need is asked for only while the settings that use it are on: the three New Members
  sub-features each need New Members Processing AND their own switch, and Manage Threads
  is asked for only while Auto-Delete Threads is on.
- Nothing here imports discord, so the dashboard can import it.

Roles the bot only COMPARES against a member's roles (the WYR reviewer role, the drops
manager role, the embed role tiers) need nothing from Discord and are not declared.
"""

from __future__ import annotations

from ..permissions import ChannelNeed, Feature, Manifest, Refusal, Required, RoleNeed, Switch

# -- Install (309237763072; set in the Developer Portal) ---------------------------------
INSTALL = frozenset({
    "view_channel",
    "send_messages",
    "embed_links",
    "attach_files",
    "read_message_history",
    "create_public_threads",
    "send_messages_in_threads",
})

INSTALL_PERMISSIONS_VALUE = 309237763072


# -- WYR Settings ------------------------------------------------------------------------
# The daily post (Features/daily/WYR.py :1323 sends content, embed and view; :1350 opens a
# public thread on it; :1355 posts the starter line inside it). The ping role is handed
# out and taken back by the bot (Features/daily/wyr_notify.py apply_subscription, under
# the runtime guard as feature "wyr": the guard checks only the role it is handed, never
# the WYR Channel, so a channel problem never blocks it), and mentioned by the daily
# post: without Mention Everyone the role must be mentionable, or the ping is dropped (a
# warning, never a refusal).
WYR = Feature(
    key="wyr",
    label="WYR Settings",
    when=(Switch("wyr.enabled"),),
    channels=(
        ChannelNeed(
            setting="wyr.channel_id",
            perms=(
                "view_channel",
                "send_messages",
                "embed_links",
                "create_public_threads",
                "send_messages_in_threads",
            ),
            label="WYR Channel",
        ),
    ),
    roles=(
        RoleNeed(setting="wyr.ping_role_id", use="assign", label="WYR Ping Role"),
        RoleNeed(setting="wyr.ping_role_id", use="ping", label="WYR Ping Role"),
    ),
)

# Member question suggestions: each one is posted for review with an embed and the
# Approve/Decline buttons (Features/daily/WYR.py, the review post). The reviewer role is
# only compared against a reviewer's roles, so it needs nothing.
WYR_SUBMISSIONS = Feature(
    key="wyr_submissions",
    label="Member Suggestions",
    when=(Switch("wyr.submissions_enabled"),),
    channels=(
        ChannelNeed(
            setting="wyr.submission_review_channel_id",
            perms=("view_channel", "send_messages", "embed_links"),
            label="Review Channel",
        ),
    ),
)


# -- New Members -------------------------------------------------------------------------
# Nothing runs while New Members Processing is off, so each sub-feature needs it and its
# own switch (Features/NewMembers/joining.py's join handler).

# Auto-Kick kicks with member.kick() (joining.py :674), a server-wide permission.
NEW_MEMBERS_AUTO_KICK = Feature(
    key="new_members_auto_kick",
    label="Auto-Kick",
    when=(Switch("new_members.enabled"), Switch("new_members.auto_kick")),
    server=("kick_members",),
)

# The greeting is a plain send in the greeting channel (joining.py :635 / :699,
# send_greeting_message). Embed Links is deliberately not demanded: what a Components v2
# greeting needs to render is not settled, and an over-ask refuses channels Discord would
# deliver to.
NEW_MEMBERS_GREETING = Feature(
    key="new_members_greeting",
    label="Greeting Messages",
    when=(Switch("new_members.enabled"), Switch("new_members.greeting_enabled")),
    channels=(
        ChannelNeed(
            setting="new_members.greeting_channel_id",
            perms=("view_channel", "send_messages"),
            label="Greeting Channel",
        ),
    ),
)

# The whitelist role is handed out and taken back by the bot in four places (joining.py
# _process_member_join, Features/NewMembers/admin/whitelist.py _assign_role_if_new,
# tasks/whitelist_role_cleanup.py and the panel's admin/actions/whitelist_nodes.py
# _strip_whitelist_role), each under the runtime guard.
#
# The bot never creates the role (owner ruling 2026-12-21, "Admin picks or creates", as for
# EcomRebuild): an admin picks one or creates it with the picker's Create button. So the
# Whitelist System switch going on is refused while no Whitelist Role is set (``required``,
# the engine's refusal), and with none set the join path and /whitelist give no role. A
# server that switched the system on before this still finds a role of the stored
# whitelist role name, as the bot always did.
NEW_MEMBERS_WHITELIST = Feature(
    key="new_members_whitelist",
    label="Whitelist System",
    when=(Switch("new_members.enabled"), Switch("new_members.whitelist_enabled")),
    roles=(RoleNeed(setting="new_members.whitelist_role_id", use="assign", label="Whitelist Role"),),
    required=(
        Required(
            setting="new_members.whitelist_role_id",
            label="Whitelist Role",
            switches=("new_members.whitelist_enabled",),
            text=(
                "**{feature}** cannot be switched on until a **{label}** is set.\n\n"
                "Pick or create one under **New Members -> {label}**, then try again."
            ),
            # Clearing the role while the system is on switches the system off in the
            # same save and tells the admin (owner ruling 2026-12-21, "clear it and turn
            # the system off"), on the panel's Clear and on a dashboard save.
            clear_turns_off=True,
        ),
    ),
)


# -- Announcements -----------------------------------------------------------------------
# The thread flow (Features/announcements/announcements.py :82 re-fetches the message,
# :91 opens a public thread on a member's message, :155 sends the welcome embed in it).
# No switch of its own here: the page warns about the stored channel whatever Thread
# Auto-Create says, and switching Thread Auto-Create on re-checks it (``rechecked_by``).
ANNOUNCEMENTS = Feature(
    key="announcements",
    label="Announcements",
    rechecked_by=("announcement.thread_auto_create",),
    channels=(
        ChannelNeed(
            setting="announcement.channel_id",
            perms=(
                "view_channel",
                "read_message_history",
                "create_public_threads",
                "send_messages_in_threads",
                "embed_links",
            ),
            label="Announcement Channel",
        ),
    ),
)

# Auto-Delete Threads deletes a thread when its announcement is deleted
# (announcements.py :184). Off by default; Manage Threads is asked for only while it is on.
# Picking the Announcement Channel while it is on and the bot lacks Manage Threads there is
# refused in this need's own words, which name the way out (the setting is optional), and
# only once the channel's own needs pass (``Refusal``). Switching it on keeps the standard
# text.
ANNOUNCEMENT_AUTO_DELETE = Feature(
    key="announcement_auto_delete",
    label="Auto-Delete Threads",
    when=(Switch("announcement.auto_delete_threads"),),
    channels=(
        ChannelNeed(
            setting="announcement.channel_id",
            perms=("manage_threads",),
            label="Announcement Channel",
            refusal=Refusal(
                text=(
                    "**{feature}** is on, and the bot is missing {permissions} in {channel}.\n\n"
                    "Grant it to the bot in that channel's settings, or turn "
                    "{feature} off under Thread Settings, then try again."
                ),
                title="Invalid Selection",
            ),
        ),
    ),
)


# -- Suggestions -------------------------------------------------------------------------
# Posting a suggestion (Features/suggestion/suggest.py :1584 sends content, embed and
# view; :1816 opens a public thread on it; :1823 posts the opener inside it).
SUGGESTIONS = Feature(
    key="suggestions",
    label="Suggestions",
    channels=(
        ChannelNeed(
            setting="suggestions.channel_id",
            perms=(
                "view_channel",
                "send_messages",
                "embed_links",
                "create_public_threads",
                "send_messages_in_threads",
            ),
            label="Suggestion Channel",
        ),
    ),
)


# -- Trackers ----------------------------------------------------------------------------
# The tag role is given and taken back by the bot (Features/trackers/tag/tag_tracker.py
# :111 add_roles, :113 remove_roles).
TAG_TRACKER = Feature(
    key="tag_tracker",
    label="Tag Tracker",
    when=(Switch("tag_tracker.enabled"),),
    roles=(RoleNeed(setting="tag_tracker.role_id", use="assign", label="Tracked Role"),),
)

# The boost log is a plain send (Features/trackers/boosts/boost_tracker.py :376).
BOOST_TRACKER = Feature(
    key="boost_tracker",
    label="Boost Tracker",
    when=(Switch("boost.enabled"),),
    channels=(
        ChannelNeed(
            setting="boost.channel_id",
            perms=("view_channel", "send_messages"),
            label="Boost Log Channel",
        ),
    ),
)


# -- Updates & Drops ---------------------------------------------------------------------
# The daily post is an embed (Features/updates-drops/prime-drops.py :163). The tracked
# channels are only counted off the gateway (Features/updates-drops/drops-tracker.py
# :123, :180, both only while drops is on), so the bot only needs to see them.
DROPS = Feature(
    key="drops",
    label="Updates & Drops",
    when=(Switch("drops.enabled"),),
    channels=(
        ChannelNeed(
            setting="drops.channel_id",
            perms=("view_channel", "send_messages", "embed_links"),
            label="Drops Channel",
        ),
        ChannelNeed(
            setting="drops.tracker_channels",
            perms=("view_channel",),
            ids="values",
            label="Tracked Channels",
        ),
    ),
)


# -- Embed Settings ----------------------------------------------------------------------
# Nothing Discord-side: the role tiers, Color Sets and Feature Access are only compared
# against a member's roles, and the builder posts as a followup of the member's own
# interaction. Its Post lifts the bot's quiet mention default on purpose (owner ruling
# 2026-12-18); no permission is asked for that.
EMBED = Feature(
    key="embed",
    label="Embed Settings",
    when=(Switch("embed.enabled"),),
)


# -- Role buttons in the Guide and the Info Board ----------------------------------------
# Both give and take back roles named in their uploaded content (Features/Guide/guide.py
# :504 remove_roles, :511 add_roles; Features/Board/board_actions.py :239 remove_roles,
# :248 add_roles). Those role ids live in the content documents, not in the guild config,
# so no setting can name them here: each role is checked when it is given or taken
# (``evaluate_action(..., role_id=, role_use=)``), which needs Manage Roles, the role below
# the bot's top role, and (for a role given) a role with no moderator powers.
# ``per_target`` (owner ruling 2026-12-21, "Notice per role"): each role keeps its own
# incident, so one role working never closes another role's failure. A role's incident
# closes when that role works again, when the role is deleted, or when it is no longer on
# any button of the uploaded content (``admin/settings/bindings.PERMISSION_TARGETS``).
GUIDE = Feature(
    key="guide",
    label="Guide",
    when=(Switch("guide.enabled"),),
    per_target=True,
)

BOARD = Feature(
    key="board",
    label="Info Board",
    per_target=True,
)


# -- Panel Access Roles ------------------------------------------------------------------
# Holding one of these roles opens the admin panel: never @everyone, never a role an
# integration manages. Only compared, never handed out, so no hierarchy rule.
PANEL_ACCESS = Feature(
    key="panel_access",
    label="Panel Access Roles",
    roles=(RoleNeed(setting="roles.admin_role_ids", use="grant_access", label="Panel Access Roles"),),
)


MANIFEST = Manifest(
    install=INSTALL,
    features=(
        WYR,
        WYR_SUBMISSIONS,
        NEW_MEMBERS_AUTO_KICK,
        NEW_MEMBERS_GREETING,
        NEW_MEMBERS_WHITELIST,
        ANNOUNCEMENTS,
        ANNOUNCEMENT_AUTO_DELETE,
        SUGGESTIONS,
        TAG_TRACKER,
        BOOST_TRACKER,
        DROPS,
        EMBED,
        GUIDE,
        BOARD,
        PANEL_ACCESS,
    ),
)
