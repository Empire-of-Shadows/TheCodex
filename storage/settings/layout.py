"""TheCodex's settings layout (bot-owned seam; template
``EmpireSystems/Settings/storage/layout_reference.py``).

The ONE declaration of the order and the names TheCodex's admin panel and web dashboard
share (owner rulings 2026-12-23): the top-level entries in the owner's order with the
"Feature Configurations" and "Danger Zone" dividers, each feature's groups and settings in
the panel's order, every label (the panel's), and the stored config paths each setting
covers. The panel is ordered from it at import (``admin_engine.layout.apply_layout`` at
the end of ``admin/settings/panel_configs.py``) and its node constructors read their labels
from it, so a name is written here once.

Keys are the panel's children-dict keys. ``sides`` says truthfully which surface draws an
entry today: since round G2 (owner ruling 2026-12-23, "every setting on both sides") every
setting is on both, Holiday Artwork, the two extra WYR thread texts, the Whitelist Role Name
and the Suggestions Admin Channel included. Panel only are the actions and status screens
(the panel runs them; coordinator ruling Q6). Embed Settings is on both since round G3a, its
Color Sets since round G3b. Master switches drawn as the
panel's Enable / Disable button are a feature's or a group's ``switch``, not an item.

Nothing here imports discord or the database, so the dashboard can import it: the
dashboard's settings answer carries it (``dashboard/routers/settings.py``, the dashboard
engine's ``layout_payload``) and its overview strip follows it (round G1b).

Descriptions (round J1, 2026-12-24, owner ruling 2026-12-23: the panel and the dashboard
use the same descriptions, declared once). Each entry's ``description`` is the one text
both sides show, the panel's own wording (the dashboard's where only the dashboard had
one); ``panel_extra`` holds only how to operate it on the panel (the upload instructions,
"Each field autosaves independently.") and ``dashboard_extra`` only how to operate it on
the dashboard. The panel's node constructors read ``describe("feature/item")`` (the
description, then the panel extra), which ``apply_layout`` checks; the dashboard's
renderers draw the payload's ``description`` and ``extra``.

Change history (round J3, 2026-12-25): the dashboard's Change History page names each entry
from this layout too (``Layout.history_match``), whichever side made the change. An entry
carries ``history`` only where its stored (section, key) pair cannot be derived from its
place or its stored paths; ``test_round_j3_codex.py`` walks the panel and every writer and
fails on a pair that is missing here.

Options (round J2, 2026-12-25, owner rulings: the choices of a setting read the same on both
sides, in neutral words). Every list both sides offer is declared here once, with the stored
values in their stored type; the panel's nodes take it through ``admin_engine.layout``
``panel_options``, the dashboard's renderers from the payload, and any other text naming a
stored value from ``option_labels(path)``. ``default`` is set only where the panel has always
marked the default (Question Types, Where Questions Come From, Suggestions Per Member): the
mark changes what the panel shows and counts, so do not add one in passing.

Readouts (round J6b, 2026-12-25, owner ruling: the panel's wording is the starting text). The
name beside a number or fact shown on more than one surface is a ``Readout`` of its FEATURE,
with a key of its own within that feature: the panel's views ask ``readout(feature, key)``, the
settings page ``readoutLabel`` over the payload, and the server overview, which gets no layout,
the labels its answer carries (``dashboard/services/overview.py`` ``overview_labels``). Only the
same number shares a name.
"""

from __future__ import annotations

from storage.layout import BOTH, PANEL, Divider, Feature, Item, Layout, Option, Part, Readout
from storage.settings.text_limits import TEXT_LIMITS

#: The embed tiers, in order: the one declaration of their keys, read through
#: ``storage/settings/embed_rules.py`` ``TIERS`` by the panel, the bot and the dashboard.
_TIERS = ("tier_1", "tier_2", "tier_3", "tier_4", "tier_5")

#: The embed builder parts an admin can limit to tiers, in the panel's order: the one
#: declaration of their keys and labels (``embed_rules.EMBED_FEATURES`` reads the keys,
#: ``admin/views/embed_views.py`` ``FEATURE_OPTIONS`` the labels).
_EMBED_FEATURES = (
    ("basic_embed", "Basic Embed"),
    ("title_link", "Title Link"),
    ("author_line", "Author Line"),
    ("image_field", "Images"),
    ("footer_field", "Footer"),
    ("embed_fields", "Fields"),
    ("timestamp", "Timestamp"),
    ("component_message", "Components Message"),
    ("component_containers", "Containers"),
    ("component_dividers", "Dividers"),
    ("component_images", "Component Images"),
)


#: Embed Channels (2026-12-29): the menu entry's one-line reminder on the panel's front
#: screen and beside the dashboard's settings list. At most 100 characters (Discord's
#: limit for a select option); the longer one is Embed Settings' own description.
_EMBED_CHANNELS = "Embed Channels"
EMBED_CHANNELS_FIRST = f"Set {_EMBED_CHANNELS} before you give members an embed tier."

#: The two sides of a ping rule, on the panel and the dashboard
#: (``components/settings/PingRulesField.tsx``, pinned equal).
PING_RULE_FROM = "Who may ping"
PING_RULE_TO = "Who may be pinged"

_CHANNEL_LIST_NOTE = ("Up to 25. Empty allows every channel. A deleted channel counts until you "
                      "change the list.")
_CHANNEL_MODE_NOTE = "Counts only while at least one channel is listed."


def _tier_label(tier: str) -> str:
    return f"Tier {tier.rsplit('_', 1)[1]}"


_PANEL_ONLY = (PANEL,)

#: The public name of the daily question feature (owner ruling 2026-12-26): the one Python
#: home of it, read by every text that names the feature. "Would You Rather" (WYR for short)
#: is one of its question types, never the feature; one post is "the daily question". The
#: ``wyr`` keys, paths and ids are identifiers nobody reads and stay. The dashboard's own
#: copy is ``components/dailyQuestions.ts``.
DAILY_QUESTIONS = "Daily Questions"

#: Written once because Question Category's description names the setting too.
_QUESTION_CHANNEL = "Question Channel"


# -- Descriptions too long for one line (round J1) ------------------------------------------

#: Each tier picker's note in Role Tier Mapping: a member's tiers are just the union of the
#: tiers their roles map to, so a higher tier never implies a lower one.
_TIER_ROLES_NOTE = "Tiers do not include each other, so add a role to every tier it should unlock."

#: The Timezone of both schedules.
_TIMEZONE_TEXT = "Timezone used when interpreting the post hour/minute - choose a region, then a city."

#: The Post Hour of both schedules.
_POST_HOUR_TEXT = "In the time zone set under Timezone on this page."

#: How the panel's schedule fields save (the dashboard saves with its own Save button).
_AUTOSAVE_TEXT = "Each field autosaves independently."

#: Counted the same way for announcement and WYR threads.
_ARCHIVE_TEXT = "Counted from the last message in the thread."

#: The panel's JSON uploads are how the panel operates them (the dashboard builds the same
#: content in its Builder, and has no question import), so each whole text is the panel's
#: extra. The entry's name is written here because its text names the button the panel's
#: engine draws, "Upload <the entry's name>" (round J5, 2026-12-25).
_GREETING_BUILDER = "Greeting Message Builder"
_GUIDE_BUILDER = "Guide JSON Builder"
_BOARD_BUILDER = "Board Builder"
_WYR_IMPORT = "Import Questions"


#: How the panel's publishing screens work, below what the content is (2026-12-30). The
#: buttons are ``admin/publishing_flow.py``'s, named as they are drawn.
_PUBLISHING_STEPS = (
    "**Upload draft** saves your `.json` file as a draft: members do not see it. "
    "**Publish** makes the draft live. **Recall** takes it back from members and keeps it, so "
    "**Restore last published** can bring it back. **Clear** removes every saved version, "
    "for good. What is published has to be recalled first.\n\n"
    "**To get the template:** Click **Download Template** for a ready-to-edit example."
)


def _upload_line(name: str) -> str:
    """How to upload on the panel, naming the button as it is drawn."""
    return f"**To upload:** Click **Upload {name}** below and attach a `.json` file.\n"


_GREETING_UPLOAD_TEXT = (
    "The message new members are greeted with, from a JSON file.\n\n"
    + _PUBLISHING_STEPS + "\n\n"
    "**Placeholders:** `{member}` \u00b7 `{member_name}` \u00b7 `{member_count}` \u00b7 `{guild_name}` \u00b7 `{voice_active}` \u00b7 `{random_greeting}` (random themed greeting)\n\n"
    "A published greeting is sent while New Members is enabled and a Greeting Channel is set. "
    "With none published, no greeting is sent."
)
_GUIDE_UPLOAD_TEXT = (
    "Your server's guide, with pages, navigation and rich content, from a JSON file.\n\n"
    + _PUBLISHING_STEPS + "\n\n"
    "Members can use the guide while one is published. With none published, the bot does not "
    "answer mentions."
)
#: What Greeting Messages reads while a Greeting Channel is set but no greeting is published
#: (``joining.py`` posts nothing then): the panel's View Status and, through
#: ``overview_labels``, the dashboard's column.
NO_GREETING_MESSAGE = "No greeting is published, so nothing is posted"
_BOARD_UPLOAD_TEXT = (
    "The info board - a static message that sits in a channel and holds information - from a "
    "JSON file.\n\n"
    + _PUBLISHING_STEPS + "\n\n"
    "**The channel:** pick it on this screen before the first **Publish**. Publishing again edits "
    "the same message, and **Recall** deletes it. While the board is published, **Update message** "
    "repairs its message, and **Post message** posts it again if it was deleted. To move the "
    "board, pick another channel and press **Move message**.\n\n"
    "Buttons and dropdown options point at named **responses** you write in the same "
    "file. Clicking one sends that response privately, so the channel stays tidy. "
    "Options can also jump to a channel, hand out a self-assignable role, put the "
    "member in one of TheHost's houses, or open the member's own gamertags.\n\n"
    "**Placeholders:** `{guild_name}` everywhere; `{member}` and `{member_name}` "
    "inside a private response."
)
_WYR_IMPORT_TEXT = (
    "Upload a JSON file to add many questions at once - the fastest way to "
    "fill a new bank.\n\n"
    + _upload_line(_WYR_IMPORT) +
    "**To get the template:** Click **Download Template** for a ready-to-edit "
    "example of all three question types.\n\n"
    "Questions already in your bank are skipped rather than duplicated. "
    "The type of each question is worked out from its shape, so you only need "
    "to set `format` when you want to override that."
)


def _thread_text(name_path: str, placeholders: str) -> str:
    """A question type's thread name and starter message: the name's cap (``TEXT_LIMITS``,
    the stored setting's own) and the placeholders it takes."""
    return (
        f"Thread name is capped at {TEXT_LIMITS[name_path]} characters after substitution.\n"
        f"**Placeholders:** {placeholders}"
    )


# -- Choices (round J2) ------------------------------------------------------------------------

#: The clock hour and minute of both schedules.
_HOURS = tuple(Option(h, f"{h:02d}:00") for h in range(24))
_MINUTES = tuple(Option(m, f":{m:02d}") for m in (0, 15, 30, 45))

#: Discord's own auto-archive durations, in minutes, of both threads.
_ARCHIVE = (Option(60, "1 Hour"), Option(1440, "1 Day"), Option(4320, "3 Days"),
            Option(10080, "1 Week"))


def _days(*counts: int) -> tuple[Option, ...]:
    return tuple(Option(n, f"{n} Days") for n in counts)


LAYOUT = Layout(entries=(
    # ── Main configurations ──────────────────────────────────────────────────────
    Feature(
        "admin_roles", "Panel Access Roles",
        parts=(Part("roles.admin_role_ids"),),
        description=("Grants full admin panel access (same as Manage Server) to members "
                     "holding any of these roles."),
    ),
    Feature(
        "holiday_art", "Holiday Artwork",
        parts=(Part("server.holiday_art_enabled"),),
        # The profile is one for every server, so this switch does not cover it (profile_art.py).
        description=("The pictures in the bot's messages change for the holidays: Halloween all "
                     "of October, Christmas from December 1 to 25, and New Year from December 26 "
                     "to January 3. The bot's avatar and banner change in every server and are "
                     "not part of this setting."),
        # How each side switches it off: the panel's Enabled / Disabled options, the
        # dashboard's switch.
        panel_extra="Choose **Disabled** to keep the standard pictures all year in this server.",
        dashboard_extra="Switch it off to keep the standard pictures all year.",
    ),

    Divider("feature", "Feature Configurations"),

    Feature("new_members", "New Members", switch="new_members.enabled",
            description="Configure greeting messages, account age, and whitelist.", items=(
        Item("nm_greeting_channel", "Greeting Channel",
             parts=(Part("new_members.greeting_channel_id"),),
             description="Setting a channel turns greetings on; Clear stops them."),
        Item("nm_greeting_builder", _GREETING_BUILDER, kind="link",
             parts=(Part("new_members.greeting_components"),),
             panel_extra=_GREETING_UPLOAD_TEXT),
        Item("nm_greeting_test", "Send a Test Greeting", kind="action", sides=_PANEL_ONLY,
             description=("Post this server's greeting into the greeting channel to see how it "
                          "looks, without waiting for somebody to join.")),
        Item("nm_settings", "General Settings", kind="group",
             description="Account age requirement and auto-kick.", children=(
            Item("nm_account_age", "Account Age Requirement",
                 parts=(Part("new_members.account_age_requirement_days"),),
                 options=_days(30, 60, 90, 120, 180),
                 description="Kicks need Auto-Kick on. Also when the Whitelist Role is taken away again."),
            Item("nm_auto_kick", "Auto-Kick New Accounts", kind="switch",
                 parts=(Part("new_members.auto_kick"),),
                 description="Kicks accounts younger than the Account Age Requirement."),
        )),
        Item("nm_whitelist_role", "Whitelist Role",
             parts=(Part("new_members.whitelist_role_id"),),
             description=("Setting a role turns the whitelist on; Clear stops it. Removed once "
                          "the account is old enough.")),
        Item("nm_whitelist_role_name", "Whitelist Role Name",
             parts=(Part("new_members.whitelist_role_name"),),
             description=("Only used when no Whitelist Role is picked: the bot gives an existing "
                          "role with exactly this name, and never creates one. A name turns the "
                          "whitelist on; Clear stops it.")),
        Item("nm_whitelist_browse", "Whitelisted Members", kind="action", sides=_PANEL_ONLY,
             description=(
                 "Everyone allowed past the account-age check on this server, newest "
                 "first.\n\n"
                 "Removing someone takes them off the list and takes the whitelist role "
                 "back off them; from then on they are screened like anybody else. Use "
                 "`/whitelist` to look one person up and put them on the list or take "
                 "them off.")),
        Item("nm_status", "View Status", kind="status", sides=_PANEL_ONLY,
             description="View new members system status."),
    )),

    # No switch: the guide is on while one is published (2026-12-30).
    Feature("guide_settings", "Guide",
            description="Configure the server guide system.", items=(
        Item("guide_channel", "Guide Channel", parts=(Part("guide.channel_id"),),
             description="Leave empty to let the guide answer in any channel."),
        Item("guide_upload", _GUIDE_BUILDER, kind="link", panel_extra=_GUIDE_UPLOAD_TEXT),
    )),

    Feature("board_settings", "Info Board",
            description="A static info message with buttons that reply privately.",
            readouts=(Readout("posted_in", "Posted in"),
                      Readout("last_saved", "Layout last saved")), items=(
        # Posting had an entry of its own (Post / Update Board) until 2026-12-31.
        Item("board_builder", _BOARD_BUILDER, kind="link", panel_extra=_BOARD_UPLOAD_TEXT,
             history=(("board_settings", "board_publish"),)),
        Item("board_status", "View Status", kind="status", sides=_PANEL_ONLY,
             description="Board layout and where it is posted."),
    )),

    Feature("announcements", "Announcements",
            description="Configure announcement thread auto-creation.", items=(
        Item("ann_channel", "Announcement Channel", parts=(Part("announcement.channel_id"),),
             description="New messages here get a discussion thread while Thread Auto-Create is on."),
        Item("ann_settings", "Thread Settings", kind="group",
             description="Configure how discussion threads are created on announcements.", children=(
            Item("ann_thread_auto_create", "Thread Auto-Create", kind="switch",
                 parts=(Part("announcement.thread_auto_create"),)),
            Item("ann_thread_name_format", "Thread Name Format",
                 parts=(Part("announcement.thread_name_format"),),
                 description=(
                     "Format string for auto-created thread names.\n"
                     "**Placeholders:** `{message_content}` \u00b7 `{author_name}` \u00b7 `{channel_name}`")),
            Item("ann_thread_archive", "Auto-Archive Duration",
                 parts=(Part("announcement.thread_auto_archive_duration"),),
                 options=_ARCHIVE,
                 description=_ARCHIVE_TEXT),
            Item("ann_thread_welcome", "Thread Welcome Message",
                 parts=(Part("announcement.thread_welcome_message"),),
                 description="Message posted as the first message in each auto-created thread."),
            Item("ann_auto_delete", "Auto-Delete Threads", kind="switch",
                 parts=(Part("announcement.auto_delete_threads"),),
                 description=("Deletes a thread when its announcement is deleted. The bot needs "
                              "Manage Threads.")),
        )),
        Item("ann_status", "View Status", kind="status", sides=_PANEL_ONLY,
             description="View announcement thread configuration."),
    )),

    Feature("updates_drops", "Updates & Drops", switch="drops.enabled",
            description="Configure drops channel and tracked channels.",
            # Every message in a tracked channel is counted, not only drops.
            readouts=(Readout("tracked_posts", "Posts in Tracked Channels"),), items=(
        Item("drops_channel", "Drops Channel", parts=(Part("drops.channel_id"),),
             description="Channel for daily Prime Gaming drops posts."),
        Item("drops_schedule", "Drops Schedule", kind="group",
             description="Configure when daily Prime Gaming drops post.",
             panel_extra=_AUTOSAVE_TEXT, children=(
            Item("drops_hour", "Post Hour", parts=(Part("drops.post_hour"),), options=_HOURS,
                 description=_POST_HOUR_TEXT),
            Item("drops_minute", "Post Minute", parts=(Part("drops.post_minute"),),
                 options=_MINUTES),
            Item("drops_timezone", "Timezone", parts=(Part("drops.timezone"),),
                 description=_TIMEZONE_TEXT),
        )),
        # Features/updates-drops/drops-tracker.py counts the posts in each tracked channel
        # (weekly and monthly counts, a running average): statistics, nothing posted.
        Item("drops_tracker", "Tracked Channels", parts=(Part("drops.tracker_channels"),),
             description="Channels watched for drops statistics.",
             dashboard_extra="Leave one blank to skip it."),
        Item("drops_manager_role", "Manager Role", parts=(Part("drops.manager_role_id"),),
             description=("Can manage drops in `/drop`. Panel Access roles and Manage Server "
                          "always can.")),
        Item("drops_status", "View Status", kind="status", sides=_PANEL_ONLY,
             description="View drops configuration and stats."),
    )),

    Feature("suggestions", "Suggestions",
            description="Configure suggestion channel and view stats.",
            # The panel's View Status is the codex-only engine master's, which writes both
            # names itself; test_settings_layout.py pins them to these.
            readouts=(Readout("total", "Total Suggestions"),
                      Readout("pending", "Pending")), items=(
        Item("sug_channel", "Suggestion Channel", parts=(Part("suggestions.channel_id"),),
             description="Suggestions come in through `/suggest`, and each one gets its own thread."),
        Item("sug_admin_channel", "Admin Channel", parts=(Part("server.admin_channel_id"),),
             description=("Staff get a copy of each new suggestion here. Leave it empty to send "
                          "no copy.")),
        # Built by the codex-only engine master (admin/bot_specific/codex/suggestions), which
        # keeps its own literals; test_settings_layout.py pins them to these.
        Item("sug_update_status", "Update Status", kind="action", sides=_PANEL_ONLY,
             description="Pick a suggestion and change its review status."),
        Item("sug_export", "Export", kind="action", sides=_PANEL_ONLY,
             description="Export suggestions as CSV or JSON."),
        Item("sug_status", "View Status", kind="status", sides=_PANEL_ONLY,
             description="View suggestion system stats."),
    )),

    # Owner-approved 2027-01-01. The four roles are only read (storage/settings/gamertag_rules.py).
    Feature("gamertags", "Gamertags", switch="gamertags.enabled",
            description=("Members save their gamertags with `/gamertag manage` and choose who sees "
                         "each one. Nobody else sees a gamertag until its owner shares it.\n\n"
                         "The roles below are optional. Codex never gives or takes them. They only "
                         "fill in the form for members who have them."), items=(
        Item("gt_pc_role", "PC Role", parts=(Part("gamertags.pc_role_id"),),
             description="Members with this role are reminded to pick their PC launchers."),
        Item("gt_xbox_role", "Xbox Role", parts=(Part("gamertags.xbox_role_id"),),
             description="Members with this role start with Xbox ticked."),
        Item("gt_playstation_role", "PlayStation Role",
             parts=(Part("gamertags.playstation_role_id"),),
             description="Members with this role start with PlayStation ticked."),
        Item("gt_switch_role", "Switch Role", parts=(Part("gamertags.switch_role_id"),),
             description="Members with this role start with Nintendo Switch ticked."),
    )),

    Feature("trackers", "Trackers", description="Configure boost tracker and tag tracker.",
            # Members boosting, one each however many boosts they gave, and Discord's level.
            readouts=(Readout("boosters", "Active Boosters"),
                      Readout("boost_level", "Boost Level")), items=(
        Item("tag_tracker", "Tag Tracker", kind="group", switch="tag_tracker.enabled",
             parts=(Part("tag_tracker.role_id", "Tracked Role"),
                    Part("tag_tracker.server_tag", "Server Tag")),
             description=("Gives a role to members wearing this server's tag, and takes it back "
                          "when they stop. Tags from other servers never count, even with the "
                          "same letters.")),
        Item("boost_tracker", "Boost Tracker", kind="group", switch="boost.enabled",
             parts=(Part("boost.channel_id", "Boost Log Channel"),),
             history=(("boost", "boost_tracker"),),  # the flow's audit_section
             description="Log server boosts to a channel."),
        Item("boosters", "View Boosters", kind="status", sides=_PANEL_ONLY,
             description="See who is boosting and the recent boost activity."),
        Item("tracker_status", "View Status", kind="status", sides=_PANEL_ONLY,
             description="View tracker configuration and boost stats."),
    )),

    Feature("wyr_settings", DAILY_QUESTIONS, switch="wyr.enabled",
            description=f"Configure {DAILY_QUESTIONS} scheduling and behavior.",
            readouts=(Readout("own_questions", "This server's own questions"),
                      Readout("member_questions_waiting", "Member questions waiting")), items=(
        Item("wyr_channel", _QUESTION_CHANNEL, parts=(Part("wyr.channel_id"),),
             description="Where the daily question is posted."),
        # On the panel the bank holds Add, Import and Browse, which the dashboard does not
        # have, so the panel's sentence about it is the panel's own.
        Item("wyr_questions", "Question Bank", kind="group",
             panel_extra=("Add your own questions, import them in bulk, and choose which kinds "
                          "this server posts."), children=(
            Item("wyr_add_question", "Add a Question", kind="action", sides=_PANEL_ONLY,
                 history=(("wyr", "wyr_add_question"),),  # the flow's audit_section
                 description="Write a question and add it to this server's own bank."),
            Item("wyr_import_questions", _WYR_IMPORT, kind="action", sides=_PANEL_ONLY,
                 panel_extra=_WYR_IMPORT_TEXT),
            Item("wyr_browse_questions", "Browse and Delete", kind="action", sides=_PANEL_ONLY,
                 description=("Every question this server has added. Deleting one removes it "
                              "from your rotation; it does not touch the shared bank.")),
            Item("wyr_question_formats", "Question Types",
                 parts=(Part("wyr.question_formats"),), multiple=True,
                 options=(
                     Option("wyr", "Would You Rather", "Two or three choices to pick between",
                            default=True),
                     Option("poll", "Question with answers", "Any question with up to five answers"),
                     Option("open", "Open-ended question",
                            "A prompt with no answers - discussion only"),
                 ),
                 description="Questions of a type that is off stay in your bank unused."),
            Item("wyr_question_source", "Where Questions Come From",
                 parts=(Part("wyr.question_source"),),
                 options=(
                     Option("both", "Shared bank and this server's own",
                            "Post from the shared question bank and this server's own questions",
                            default=True),
                     Option("guild_only", "This server's own only",
                            "Post only questions added in this server"),
                     Option("global_only", "Shared bank only",
                            "Post only questions from the shared bank"),
                 ),
                 description=("**This server's own only** posts nothing until this server has "
                              "added questions.")),
            Item("wyr_submissions", "Member Suggestions", kind="group",
                 switch="wyr.submissions_enabled",
                 description=(
                     "Let members suggest questions with `/question submit`. Each one waits for a "
                     "moderator to approve it before it can be posted, and the member gets a "
                     "DM either way.\n\n"
                     "Turn this on, then set a review channel or a reviewer role - "
                     "without at least one of them, suggestions are refused rather than "
                     "collected where nobody will see them."), children=(
                     Item("wyr_review_queue", "Review Suggestions", kind="action",
                          sides=_PANEL_ONLY,
                          history=(("wyr", "wyr_review_queue"),),  # the flow's audit_section
                          description=("Work through the question suggestions waiting for a "
                                       "decision. Approving one puts it straight into this "
                                       "server's rotation.")),
                     Item("wyr_review_channel", "Review Channel",
                          parts=(Part("wyr.submission_review_channel_id"),),
                          description=("Use a staff-only channel: anyone who can see it can read "
                                       "suggestions.")),
                     Item("wyr_reviewer_role", "Who Can Review",
                          parts=(Part("wyr.submission_moderator_role_id"),),
                          description=("Manage Server and Panel Access roles can always review "
                                       "without it.")),
                     Item("wyr_max_pending", "Suggestions Per Member",
                          parts=(Part("wyr.submission_max_pending"),),
                          options=tuple(Option(n, str(n), default=n == 3)
                                        for n in (1, 2, 3, 5, 10)),
                          description="Counts only suggestions still waiting for review."),
                 )),
            Item("wyr_post_now", "Post a Question Now", kind="action", sides=_PANEL_ONLY,
                 description="Post the next question to a channel right away, off-schedule."),
            Item("wyr_reset_stats", "Reset Member Stats", kind="action", sides=_PANEL_ONLY,
                 description=(f"Clear one member's {DAILY_QUESTIONS} voting record in this server. "
                              "Their record in other servers is untouched, and the questions "
                              "themselves are unaffected.")),
        )),
        Item("wyr_ping_role", "Question Ping Role", parts=(Part("wyr.ping_role_id"),),
             description=("Members get it from a question post or `/question notify`. Leave empty for "
                          "no ping.")),
        Item("wyr_subscribe_prompt", "Notification Offer", kind="switch",
             parts=(Part("wyr.subscribe_prompt_enabled"),),
             description="Offers the ping role to members who vote or check results without it."),
        Item("wyr_schedule", "Question Schedule", kind="group",
             description="Configure when the daily question is posted.",
             panel_extra=_AUTOSAVE_TEXT, children=(
            Item("wyr_hour", "Post Hour", parts=(Part("wyr.post_hour"),), options=_HOURS,
                 description=_POST_HOUR_TEXT),
            Item("wyr_minute", "Post Minute", parts=(Part("wyr.post_minute"),),
                 options=_MINUTES),
            Item("wyr_timezone", "Timezone", parts=(Part("wyr.timezone"),),
                 description=_TIMEZONE_TEXT),
        )),
        Item("wyr_category", "Question Category", parts=(Part("wyr.default_category"),),
             options=(
                 Option("sfw", "SFW", "Safe-for-work questions only"),
                 # Features/daily/WYR.py: the daily post draws safe-for-work questions for a
                 # channel that is not age-restricted.
                 Option("nsfw", "NSFW", "Not-safe-for-work only. The daily post is safe-for-work "
                                        "unless the channel is age-restricted."),
                 Option("mixed", "Mixed", "Both SFW and NSFW. The daily post is safe-for-work unless "
                                          "the channel is age-restricted."),
             ),
             description=(f"NSFW questions need an age-restricted {_QUESTION_CHANNEL}. Elsewhere SFW ones "
                          "are posted instead.")),
        Item("wyr_thread", "Thread Settings", kind="group",
             description="Configure the discussion thread created with each daily question.", children=(
            Item("wyr_thread_format", "Thread Name & Message",
                 parts=(Part("wyr.thread_name_format", "Thread Name Format"),
                        Part("wyr.thread_starter_message", "Starter Message")),
                 description=_thread_text(
                     "wyr.thread_name_format",
                     "`{date}` (MM/DD) \u00b7 `{question_num}` \u00b7 `{category}` \u00b7 "
                     "`{option_1}` \u00b7 `{option_2}` \u00b7 `{option_3}` \u00b7 `{question}`")),
            Item("wyr_thread_format_poll", "Thread Name & Message (Polls)",
                 parts=(Part("wyr.thread_name_format_poll", "Thread Name Format (Polls)"),
                        Part("wyr.thread_starter_message_poll", "Starter Message (Polls)")),
                 description=_thread_text(
                     "wyr.thread_name_format_poll",
                     "`{date}` (MM/DD) \u00b7 `{question_num}` \u00b7 `{category}` \u00b7 "
                     "`{option_1}` to `{option_5}` \u00b7 `{question}`")),
            Item("wyr_thread_format_open", "Thread Name & Message (Open-Ended)",
                 parts=(Part("wyr.thread_name_format_open", "Thread Name Format (Open-Ended)"),
                        Part("wyr.thread_starter_message_open", "Starter Message (Open-Ended)")),
                 description=_thread_text(
                     "wyr.thread_name_format_open",
                     "`{date}` (MM/DD) \u00b7 `{question_num}` \u00b7 `{category}` \u00b7 `{question}` "
                     "(an open-ended question has no options)")),
            Item("wyr_thread_archive", "Auto-Archive Duration",
                 parts=(Part("wyr.thread_auto_archive"),), options=_ARCHIVE,
                 description=_ARCHIVE_TEXT),
        )),
        Item("wyr_cleanup", "Cleanup", parts=(Part("wyr.mapping_cleanup_days"),),
             options=_days(7, 14, 30, 60, 90),
             description="How long the bot remembers which post held which question."),
        Item("wyr_status", "View Status", kind="status", sides=_PANEL_ONLY,
             description=f"View {DAILY_QUESTIONS} configuration."),
    )),

    # On both sides since round G3a (owner ruling 2026-12-23, "the dashboard gets all of the
    # panel's Embed Settings"); Color Sets joined the dashboard in round G3b, with a draft
    # and a Save of its own there (owner ruling 2026-12-23). Each entry
    # claims what it really writes: the role-to-tier map is ONE stored map keyed by role id
    # (a tier picker rewrites the lists of every role it touches), so Role Tier Mapping
    # claims it and its tiers claim nothing of their own; a limit and a feature are one
    # stored leaf each. Color Sets' two values carry the names the panel's Color Sets
    # dropdown gives them (`admin/views/color_views.py`); the sets themselves live in their
    # own collections, not in the config, so no layout path claims them.
    Feature("embed_settings", "Embed Settings", switch="embed.enabled",
            description=("Configure embed channels, colors, tiers, limits, and features. The switch "
                         "covers every embed command.\n\n"
                         f"**Before you give members a tier, set {_EMBED_CHANNELS}.** With no "
                         "channel listed, they can post embeds in every channel they can write "
                         "in, except announcement channels."), items=(
        # Where members may run /embed create and post with it (owner ruling 2026-12-29);
        # one stored object, first because it is set first.
        Item("embed_channels", _EMBED_CHANNELS, kind="group",
             description=("Choose where members can use `/embed create` and post with it. Threads "
                          "follow their channel. Admins are never limited, and only they "
                          "can post in announcement channels. With no channel listed, every "
                          "other channel is allowed."),
             # A dashboard save records both values as one change (plan_dashboard_save).
             history=(("embed", "embed.channels"),),
             children=(
                 Item("embed_channel_mode", "How The List Works",
                      parts=(Part("embed.channels.mode"),),
                      options=(
                          Option("only", "Only These Channels",
                                 "Members can use embeds in the listed channels and nowhere else"),
                          Option("except", "Everywhere Except These",
                                 "Members can use embeds everywhere but in the listed channels"),
                      ),
                      description=_CHANNEL_MODE_NOTE),
                 Item("embed_channel_list", "Channels",
                      parts=(Part("embed.channels.ids"),),
                      description=_CHANNEL_LIST_NOTE),
             )),
        Item("role_tiers", "Role Tier Mapping", kind="group",
             parts=(Part("embed.role_tier"),),
             description="Choose which roles unlock each tier.",
             children=tuple(Item(t, _tier_label(t), description=_TIER_ROLES_NOTE)
                            for t in _TIERS)),
        Item("description_limits", "Description Limits", kind="group",
             description="Configure character limits for embed descriptions.",
             # A dashboard save records the whole map as one change (plan_dashboard_save).
             history=(("embed", "embed.description_limits"),),
             children=(Item("default_limit", "Default Limit",
                            parts=(Part("embed.description_limits.default_limit"),),
                            description="Used only when no tier limit applies to the member."),) + tuple(
                 Item(t, f"{_tier_label(t)} Limit",
                      parts=(Part(f"embed.description_limits.tier_limits.{t}"),),
                      description=(f"Set the character limit for {_tier_label(t)} embed "
                                   f"descriptions (1-4000)."),
                      # The panel's node is named "tier_1_limit", not by its place (tier_1).
                      history=(("description_limits", f"{t}_limit"),))
                 for t in _TIERS)),
        Item("color_tiers", "Color Sets", kind="group",
             parts=(Part("embed.default_color", "Default color"),
                    Part("embed.free_color_access", "Free colors")),
             description="Manage per-guild color palettes."),
        Item("feature_access", "Feature Access", kind="group",
             description="Choose which tiers can use each embed feature.",
             # A dashboard save records the whole map as one change (plan_dashboard_save).
             history=(("embed", "embed.feature_access"),),
             # No description here (round J1): the shared sentence and each side's own
             # would be joined by a blank line, which puts the panel's text one character
             # over Discord's 100 for a select option, so each side keeps its own text for
             # now (listed in test_settings_layout.py).
             children=tuple(Item(key, label, parts=(Part(f"embed.feature_access.{key}"),))
                            for key, label in _EMBED_FEATURES)),
        # Who may ping whom in a Components message (owner rulings 2026-12-29). Ping Rules
        # and Never Ping are one stored value each. Their labels name the setting they belong
        # to: the change history shows a label on its own.
        Item("ping_rules", "Ping Rules", parts=(Part("embed.ping_rules"),),
             description=("Choose who may ping whom in a Components message. Without a rule, "
                          "members ping only themselves. A role that may be pinged means the "
                          "role, not each of its members. Admins need no rule.")),
        Item("never_ping", "Never Ping", kind="group",
             description=("Choose roles and members nobody can ping in a Components message, "
                          "admins included. A role here does not cover its members. Pick "
                          "@everyone to block @everyone and @here."),
             history=(("embed", "embed.never_ping"),),
             children=(
                 Item("never_ping_list", "Never Ping List", parts=(Part("embed.never_ping"),),
                      description="Up to 25 roles and members together."),
             )),
        Item("ping_channels", "Ping Channels", kind="group",
             description=("Choose where members can ping others. Anywhere else they ping only "
                          "themselves. Threads follow their channel. Admins are never limited. "
                          "With no channel listed, every channel is allowed."),
             history=(("embed", "embed.ping_channels"),),
             children=(
                 Item("ping_channel_mode", "How The Ping Channels List Works",
                      parts=(Part("embed.ping_channels.mode"),),
                      options=(
                          Option("only", "Only These Channels",
                                 "Members can ping others in the listed channels and nowhere else"),
                          Option("except", "Everywhere Except These",
                                 "Members can ping others everywhere but in the listed channels"),
                      ),
                      description=_CHANNEL_MODE_NOTE),
                 Item("ping_channel_list", "Ping Channels List",
                      parts=(Part("embed.ping_channels.ids"),),
                      description=_CHANNEL_LIST_NOTE),
             )),
    )),

    Divider("danger", "Danger Zone"),

    # On the dashboard this is a pointer to the panel (owner ruling 2026-12-23): the
    # delete also clears the bot's memory, which only the bot process can do.
    Feature("delete_server_data", "Delete Server Data", sides=BOTH,
            description=("Delete this server's stored data and put every setting back to its "
                         "default.")),
))


def label(path: str) -> str:
    """The declared label at ``path`` ("feature/item/..."), for node constructors."""
    return LAYOUT.label(path)


def describe(path: str) -> str:
    """What the panel draws as the description at ``path``: the shared description, then
    the panel extra (a node constructor's ``description=``, round J1)."""
    return LAYOUT.described(path, PANEL)


def option_labels(path: str) -> dict:
    """Stored value -> label of the choices declared at ``path`` (round J2), for any text that
    names a stored value."""
    return LAYOUT.option_labels(path)


def part_label(path: str, setting: str) -> str:
    """The declared label of the stored ``setting`` (a dotted config path) the entry at
    ``path`` edits, for text naming one value of a screen that holds several (round J4)."""
    return LAYOUT.part_label(path, setting)


def readout(feature: str, key: str) -> str:
    """The declared name of the number or fact ``key`` that ``feature`` shows (round J6b)."""
    return LAYOUT.readout_label(feature, key)


def tier_label(tier: str) -> str:
    """The label of an embed tier ("Tier 1"), as Role Tier Mapping declares it."""
    return LAYOUT.label(f"embed_settings/role_tiers/{tier}")


def embed_feature_label(key: str) -> str:
    """The label of an embed builder part in Feature Access."""
    return LAYOUT.label(f"embed_settings/feature_access/{key}")
