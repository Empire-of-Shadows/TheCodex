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
(the panel runs them; coordinator ruling Q6) and Embed Settings' Color Sets until round G3b
(the rest of Embed Settings is on both since round G3a). Master switches drawn as the
panel's Enable / Disable button are a feature's or a group's ``switch``, not an item.

Nothing here imports discord or the database, so the dashboard can import it: the
dashboard's settings answer carries it (``dashboard/routers/settings.py``, the dashboard
engine's ``layout_payload``) and its overview strip follows it (round G1b).
"""

from __future__ import annotations

from storage.layout import BOTH, PANEL, Divider, Feature, Item, Layout, Part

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


def _tier_label(tier: str) -> str:
    return f"Tier {tier.rsplit('_', 1)[1]}"


_PANEL_ONLY = (PANEL,)


LAYOUT = Layout(entries=(
    # ── Main configurations ──────────────────────────────────────────────────────
    Feature(
        "admin_roles", "Panel Access Roles",
        parts=(Part("roles.admin_role_ids"),),
    ),
    Feature(
        "holiday_art", "Holiday Artwork",
        parts=(Part("server.holiday_art_enabled"),),
    ),

    Divider("feature", "Feature Configurations"),

    Feature("new_members", "New Members", switch="new_members.enabled", items=(
        Item("nm_greeting_channel", "Greeting Channel",
             parts=(Part("new_members.greeting_channel_id"),)),
        Item("nm_greeting_builder", "Greeting Message Builder", kind="link",
             parts=(Part("new_members.greeting_components"),)),
        Item("nm_greeting_test", "Send a Test Greeting", kind="action", sides=_PANEL_ONLY),
        Item("nm_settings", "General Settings", kind="group", children=(
            Item("nm_account_age", "Account Age Requirement",
                 parts=(Part("new_members.account_age_requirement_days"),)),
            Item("nm_auto_kick", "Auto-Kick New Accounts", kind="switch",
                 parts=(Part("new_members.auto_kick"),)),
        )),
        Item("nm_whitelist_role", "Whitelist Role",
             parts=(Part("new_members.whitelist_role_id"),)),
        Item("nm_whitelist_role_name", "Whitelist Role Name",
             parts=(Part("new_members.whitelist_role_name"),)),
        Item("nm_whitelist_browse", "Whitelisted Members", kind="action", sides=_PANEL_ONLY),
        Item("nm_status", "View Status", kind="status", sides=_PANEL_ONLY),
    )),

    Feature("guide_settings", "Guide", switch="guide.enabled", items=(
        Item("guide_channel", "Guide Channel", parts=(Part("guide.channel_id"),)),
        Item("guide_upload", "Guide JSON Builder", kind="link"),
    )),

    Feature("board_settings", "Info Board", items=(
        Item("board_builder", "Board Builder", kind="link"),
        Item("board_publish", "Post / Update Board", kind="action", sides=_PANEL_ONLY),
        Item("board_status", "View Status", kind="status", sides=_PANEL_ONLY),
    )),

    Feature("announcements", "Announcements", items=(
        Item("ann_channel", "Announcement Channel", parts=(Part("announcement.channel_id"),)),
        Item("ann_settings", "Thread Settings", kind="group", children=(
            Item("ann_thread_auto_create", "Thread Auto-Create", kind="switch",
                 parts=(Part("announcement.thread_auto_create"),)),
            Item("ann_thread_name_format", "Thread Name Format",
                 parts=(Part("announcement.thread_name_format"),)),
            Item("ann_thread_archive", "Auto-Archive Duration",
                 parts=(Part("announcement.thread_auto_archive_duration"),)),
            Item("ann_thread_welcome", "Thread Welcome Message",
                 parts=(Part("announcement.thread_welcome_message"),)),
            Item("ann_auto_delete", "Auto-Delete Threads", kind="switch",
                 parts=(Part("announcement.auto_delete_threads"),)),
        )),
        Item("ann_status", "View Status", kind="status", sides=_PANEL_ONLY),
    )),

    Feature("updates_drops", "Updates & Drops", switch="drops.enabled", items=(
        Item("drops_channel", "Drops Channel", parts=(Part("drops.channel_id"),)),
        Item("drops_schedule", "Drops Schedule", kind="group", children=(
            Item("drops_hour", "Post Hour", parts=(Part("drops.post_hour"),)),
            Item("drops_minute", "Post Minute", parts=(Part("drops.post_minute"),)),
            Item("drops_timezone", "Timezone", parts=(Part("drops.timezone"),)),
        )),
        Item("drops_tracker", "Tracked Channels", parts=(Part("drops.tracker_channels"),)),
        Item("drops_manager_role", "Manager Role", parts=(Part("drops.manager_role_id"),)),
        Item("drops_status", "View Status", kind="status", sides=_PANEL_ONLY),
    )),

    Feature("suggestions", "Suggestions", items=(
        Item("sug_channel", "Suggestion Channel", parts=(Part("suggestions.channel_id"),)),
        Item("sug_admin_channel", "Admin Channel", parts=(Part("server.admin_channel_id"),)),
        Item("sug_update_status", "Update Status", kind="action", sides=_PANEL_ONLY),
        Item("sug_export", "Export", kind="action", sides=_PANEL_ONLY),
        Item("sug_status", "View Status", kind="status", sides=_PANEL_ONLY),
    )),

    Feature("trackers", "Trackers", items=(
        Item("tag_tracker", "Tag Tracker", kind="group", switch="tag_tracker.enabled",
             parts=(Part("tag_tracker.role_id", "Tracked Role"),
                    Part("tag_tracker.server_tag", "Server Tag"))),
        Item("boost_tracker", "Boost Tracker", kind="group", switch="boost.enabled",
             parts=(Part("boost.channel_id", "Boost Log Channel"),)),
        Item("boosters", "View Boosters", kind="status", sides=_PANEL_ONLY),
        Item("tracker_status", "View Status", kind="status", sides=_PANEL_ONLY),
    )),

    Feature("wyr_settings", "WYR Settings", switch="wyr.enabled", items=(
        Item("wyr_channel", "WYR Channel", parts=(Part("wyr.channel_id"),)),
        Item("wyr_questions", "Question Bank", kind="group", children=(
            Item("wyr_add_question", "Add a Question", kind="action", sides=_PANEL_ONLY),
            Item("wyr_import_questions", "Import Questions", kind="action", sides=_PANEL_ONLY),
            Item("wyr_browse_questions", "Browse and Delete", kind="action", sides=_PANEL_ONLY),
            Item("wyr_question_formats", "Question Types",
                 parts=(Part("wyr.question_formats"),)),
            Item("wyr_question_source", "Where Questions Come From",
                 parts=(Part("wyr.question_source"),)),
            Item("wyr_submissions", "Member Suggestions", kind="group",
                 switch="wyr.submissions_enabled", children=(
                     Item("wyr_review_queue", "Review Suggestions", kind="action",
                          sides=_PANEL_ONLY),
                     Item("wyr_review_channel", "Review Channel",
                          parts=(Part("wyr.submission_review_channel_id"),)),
                     Item("wyr_reviewer_role", "Who Can Review",
                          parts=(Part("wyr.submission_moderator_role_id"),)),
                     Item("wyr_max_pending", "Suggestions Per Member",
                          parts=(Part("wyr.submission_max_pending"),)),
                 )),
            Item("wyr_post_now", "Post a Question Now", kind="action", sides=_PANEL_ONLY),
            Item("wyr_reset_stats", "Reset Member Stats", kind="action", sides=_PANEL_ONLY),
        )),
        Item("wyr_ping_role", "WYR Ping Role", parts=(Part("wyr.ping_role_id"),)),
        Item("wyr_subscribe_prompt", "Notification Offer", kind="switch",
             parts=(Part("wyr.subscribe_prompt_enabled"),)),
        Item("wyr_schedule", "WYR Schedule", kind="group", children=(
            Item("wyr_hour", "Post Hour", parts=(Part("wyr.post_hour"),)),
            Item("wyr_minute", "Post Minute", parts=(Part("wyr.post_minute"),)),
            Item("wyr_timezone", "Timezone", parts=(Part("wyr.timezone"),)),
        )),
        Item("wyr_category", "WYR Category", parts=(Part("wyr.default_category"),)),
        Item("wyr_thread", "WYR Thread Settings", kind="group", children=(
            Item("wyr_thread_format", "Thread Name & Message",
                 parts=(Part("wyr.thread_name_format", "Thread Name Format"),
                        Part("wyr.thread_starter_message", "Starter Message"))),
            Item("wyr_thread_format_poll", "Thread Name & Message (Polls)",
                 parts=(Part("wyr.thread_name_format_poll", "Thread Name Format (Polls)"),
                        Part("wyr.thread_starter_message_poll", "Starter Message (Polls)"))),
            Item("wyr_thread_format_open", "Thread Name & Message (Open-Ended)",
                 parts=(Part("wyr.thread_name_format_open", "Thread Name Format (Open-Ended)"),
                        Part("wyr.thread_starter_message_open", "Starter Message (Open-Ended)"))),
            Item("wyr_thread_archive", "Auto-Archive Duration",
                 parts=(Part("wyr.thread_auto_archive"),)),
        )),
        Item("wyr_cleanup", "WYR Cleanup", parts=(Part("wyr.mapping_cleanup_days"),)),
        Item("wyr_status", "View Status", kind="status", sides=_PANEL_ONLY),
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
    Feature("embed_settings", "Embed Settings", switch="embed.enabled", items=(
        Item("role_tiers", "Role Tier Mapping", kind="group",
             parts=(Part("embed.role_tier"),),
             children=tuple(Item(t, _tier_label(t)) for t in _TIERS)),
        Item("description_limits", "Description Limits", kind="group",
             children=(Item("default_limit", "Default Limit",
                            parts=(Part("embed.description_limits.default_limit"),)),) + tuple(
                 Item(t, f"{_tier_label(t)} Limit",
                      parts=(Part(f"embed.description_limits.tier_limits.{t}"),))
                 for t in _TIERS)),
        Item("color_tiers", "Color Sets", kind="group",
             parts=(Part("embed.default_color", "Default color"),
                    Part("embed.free_color_access", "Free colors"))),
        Item("feature_access", "Feature Access", kind="group",
             children=tuple(Item(key, label, parts=(Part(f"embed.feature_access.{key}"),))
                            for key, label in _EMBED_FEATURES)),
    )),

    Divider("danger", "Danger Zone"),

    # On the dashboard this is a pointer to the panel (owner ruling 2026-12-23): the
    # delete also clears the bot's memory, which only the bot process can do.
    Feature("delete_server_data", "Delete Server Data", sides=BOTH),
))


def label(path: str) -> str:
    """The declared label at ``path`` ("feature/item/..."), for node constructors."""
    return LAYOUT.label(path)


def tier_label(tier: str) -> str:
    """The label of an embed tier ("Tier 1"), as Role Tier Mapping declares it."""
    return LAYOUT.label(f"embed_settings/role_tiers/{tier}")


def embed_feature_label(key: str) -> str:
    """The label of an embed builder part in Feature Access."""
    return LAYOUT.label(f"embed_settings/feature_access/{key}")
