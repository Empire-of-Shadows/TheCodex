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
- A need is asked for only while the settings that use it are on: Auto-Kick needs New
  Members Processing AND its own switch, Greeting Messages and the Whitelist need
  Processing AND their channel or role set (round E2, owner ruling 2026-12-22: settings
  within a feature have no switch; ``on_while_set``), and Manage Threads is asked for only
  while Auto-Delete Threads is on.
- Nothing here imports discord, so the dashboard can import it.

Roles the bot only COMPARES against a member's roles (the WYR reviewer role, the drops
manager role, the embed role tiers) need nothing from Discord and are not declared.
"""

from __future__ import annotations

from ..permissions import (
    ChannelNeed,
    Feature,
    Manifest,
    Pending,
    Refusal,
    RoleNeed,
    SettingsLock,
    Switch,
)
from .layout import label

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
    label=label("wyr_settings"),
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
            label=label("wyr_settings/wyr_channel"),
        ),
    ),
    roles=(
        RoleNeed(setting="wyr.ping_role_id", use="assign",
                 label=label("wyr_settings/wyr_ping_role")),
        RoleNeed(setting="wyr.ping_role_id", use="ping",
                 label=label("wyr_settings/wyr_ping_role")),
    ),
    # WYR switches on needing nothing picked (round E1, 2026-12-22): with no channel the
    # daily post is skipped (Features/daily/WYR.py _evaluate_guild_due, :1145).
    pending=(
        Pending(
            settings=("wyr.channel_id",),
            text=(f"Pick a **{label('wyr_settings/wyr_channel')}**: no question is posted until "
                  "one is set."),
        ),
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
    # Suggestions switch on needing nothing picked (round E1, 2026-12-22): with neither a
    # review channel nor a reviewer role, /question submit tells the member nobody reviews yet
    # and stores nothing (Features/daily/WYR.py :410).
    pending=(
        Pending(
            settings=("wyr.submission_review_channel_id", "wyr.submission_moderator_role_id"),
            text=(
                "Set a **Review Channel** or a **Who Can Review** role: until one is set, "
                "members' suggestions are refused."
            ),
        ),
    ),
)


# -- New Members -------------------------------------------------------------------------
# Nothing runs while New Members Processing is off, so each sub-feature needs it
# (Features/NewMembers/joining.py's join handler). Auto-Kick has its own switch; Greeting
# Messages and the Whitelist have none (round E2, owner ruling 2026-12-22, "the bot
# ignores settings that are not set"): each is on while its channel or role is set
# (``on_while_set``, the same rule as ``config_manager.greeting_is_on`` /
# ``whitelist_is_on``, pinned to them by test_round_e2_codex.py).

# Auto-Kick kicks with member.kick() (joining.py :674), a server-wide permission.
NEW_MEMBERS_AUTO_KICK = Feature(
    key="new_members_auto_kick",
    label="Auto-Kick New Accounts",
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
    when=(Switch("new_members.enabled"),),
    # On while a Greeting Channel is set (joining.py, ``channel and greeting_is_on``);
    # an unset channel is simply off, nothing still to set up.
    on_while_set=("new_members.greeting_channel_id",),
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
# EcomRebuild): an admin picks one or creates it with the picker's Create button. The
# whitelist is on while a role is set: a picked id, or a stored role name that is not blank
# (a server whose role the bot created before 2026-12-21 finds it by that name, and the
# bot then stores its id). Clearing the role blanks the name too, which stops it.
NEW_MEMBERS_WHITELIST = Feature(
    key="new_members_whitelist",
    label="Whitelist",
    when=(Switch("new_members.enabled"),),
    on_while_set=("new_members.whitelist_role_id", "new_members.whitelist_role_name"),
    roles=(RoleNeed(setting="new_members.whitelist_role_id", use="assign", label="Whitelist Role"),),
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
# view; :1816 opens a public thread on it; :1823 posts the opener inside it). The staff
# copy of each new suggestion goes to the Admin Channel (``server.admin_channel_id``,
# suggest.py ``_send_staff_copy``, ``admin_channel.send(embed=...)``: one embed, no file,
# no view), so that channel needs View Channel, Send Messages and Embed Links (round G2,
# 2026-12-23: the Admin Channel is on the panel and the dashboard, and both refuse a
# channel the bot cannot post the copy in). Unset, nothing is asked of it. The copy runs
# under the runtime guard (round G2b): a refusal is a Suggestions incident, shown on the
# Suggestions page (its ``permission_feature``), and a copy that lands clears it.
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
        ChannelNeed(
            setting="server.admin_channel_id",
            perms=("view_channel", "send_messages", "embed_links"),
            label="Admin Channel",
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
    # On with no role, the sweep and the member updates hand out nothing
    # (Features/trackers/tag/tag_tracker.py _resolve_tag_settings, :175).
    pending=(
        Pending(
            settings=("tag_tracker.role_id",),
            text="Pick a **Tracked Role**: no role is handed out until one is set.",
        ),
    ),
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
    # On with no channel, a boost is not logged (boost_tracker.py :364, a debug line).
    pending=(
        Pending(
            settings=("boost.channel_id",),
            text="Pick a **Boost Log Channel**: boosts are not logged until one is set.",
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
    # On with no drops channel, the daily post is skipped (Features/updates-drops/
    # prime-drops.py :181 and :229).
    pending=(
        Pending(
            settings=("drops.channel_id",),
            text="Pick a **Drops Channel**: no drops are posted until one is set.",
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


# -- Gamertags ---------------------------------------------------------------------------
# Nothing Discord-side: every answer is an interaction's own, and the four platform roles are
# only compared with a member's roles to fill in a form. The bot never gives them, so neither
# Manage Roles nor the role order is asked for.
GAMERTAGS = Feature(
    key="gamertags",
    label="Gamertags",
    when=(Switch("gamertags.enabled"),),
)


# -- Role buttons in the Guide and the Info Board ----------------------------------------
# Both give and take back roles named in their uploaded content (Features/Guide/guide.py
# :504 remove_roles, :511 add_roles; Features/Board/board_actions.py ``_handle_role``). Those role ids live in the content documents, not in the guild config,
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


# -- Settings locked while their feature is off (round E1, 2026-12-22) --------------------
# Owner ruling: "To edit a feature's settings, that feature needs to be on first." While a
# master switch is off, the settings below cannot be changed (panel and dashboard, refused
# server-side by the engine's ``evaluate_locks``); the master switch itself always can.
# Embed Settings is not locked: its switch gates the embed commands, not the settings, and
# its first tier save switching it on is how it is set up. Announcements, Suggestions, the Info Board,
# the Guide (it runs while one is published) and Panel Access have no master switch.
# The greeting's content is not locked either (owner ruling 2026-12-30): it can be prepared,
# published and recalled while New Members Processing is off, and is only sent while that is on.
# A lock line names its feature by the layout's label (round J4, 2026-12-25).
LOCKS = (
    SettingsLock(
        switch="wyr.enabled",
        label=label("wyr_settings"),
        settings=(
            "wyr.channel_id",
            "wyr.ping_role_id",
            "wyr.post_hour",
            "wyr.post_minute",
            "wyr.timezone",
            "wyr.default_category",
            "wyr.thread_name_format",
            "wyr.thread_starter_message",
            "wyr.thread_auto_archive",
            "wyr.mapping_cleanup_days",
            "wyr.subscribe_prompt_enabled",
            "wyr.question_source",
            "wyr.question_formats",
            "wyr.thread_name_format_poll",
            "wyr.thread_starter_message_poll",
            "wyr.thread_name_format_open",
            "wyr.thread_starter_message_open",
        ),
    ),
    # Member Suggestions run whatever WYR's own switch says (/question submit reads only its
    # own switch), so they are their own feature: their switch is never locked by WYR's.
    SettingsLock(
        switch="wyr.submissions_enabled",
        label=label("wyr_settings/wyr_questions/wyr_submissions"),
        settings=(
            "wyr.submission_review_channel_id",
            "wyr.submission_moderator_role_id",
            "wyr.submission_max_pending",
        ),
    ),
    SettingsLock(
        switch="new_members.enabled",
        label=label("new_members"),
        settings=(
            "new_members.account_age_requirement_days",
            "new_members.auto_kick",
            "new_members.greeting_channel_id",
            "new_members.whitelist_role_id",
            "new_members.whitelist_role_name",
        ),
    ),
    SettingsLock(switch="tag_tracker.enabled", label=label("trackers/tag_tracker"),
                 settings=("tag_tracker.role_id",)),
    SettingsLock(switch="boost.enabled", label=label("trackers/boost_tracker"),
                 settings=("boost.channel_id",)),
    SettingsLock(
        switch="drops.enabled",
        label=label("updates_drops"),
        settings=(
            "drops.channel_id",
            "drops.tracker_channels",
            "drops.manager_role_id",
            "drops.post_hour",
            "drops.post_minute",
            "drops.timezone",
        ),
    ),
    SettingsLock(
        switch="gamertags.enabled",
        label=label("gamertags"),
        settings=(
            "gamertags.pc_role_id",
            "gamertags.xbox_role_id",
            "gamertags.playstation_role_id",
            "gamertags.switch_role_id",
        ),
    ),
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
        GAMERTAGS,
        EMBED,
        GUIDE,
        BOARD,
        PANEL_ACCESS,
    ),
    locks=LOCKS,
    # Round F2 (2026-12-23, owner ruling "a saved setting should never prevent enabling of
    # a feature"): switching a feature on is judged on its own needs only; what a saved
    # channel, role or sub-switch lacks is shown on the feature's page once it is on.
    saved_never_blocks=True,
)
