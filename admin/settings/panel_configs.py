"""
Admin Panel Config Trees.

Defines PanelNode config trees for panels migrated to the generic engine.
Each top-level node is passed to AdminCog._navigate_to() from the relevant
_show_* handler.

Top-level shape follows ADMIN_PANEL_STANDARD.md 1.1 (menu when an entry groups
two or more settings, leaf when it is a single setting - ruled 2026-08-04):
Panel Access Roles is a lone leaf in the Main Configurations group, above the
Feature Configurations menus.

The panel is admin-only: `bindings.resolve_panel_role` never returns "mod", so
and the engine's `mod_allowed` node flag was removed fleet-wide on 2026-08-06.
"""

import dataclasses
import json
import os

import discord

from ..auth import ensure_panel_access
from ..layout import apply_layout, panel_options
from ..views.panel_engine import (
    NOT_SET, PanelNode, mentionable_names, mentionable_values, mentionables_gone,
    split_mentionables,
)
from ..views.base import SupportAwareView, build_notice_layout
from ..views.embed_views import TIER_NAMES, TIER_LABELS, FEATURE_OPTIONS
from ..views.drops_views import format_drops_status
from ..views.new_member_views import format_new_member_status
from ..views.wyr_views import format_wyr_status
from ..views.announcement_views import format_announcement_status
from ..views.tracker_views import format_boosters_display, format_tracker_status
from ..actions.structure import info_action
from ..actions.features import panel_roles_pair
from ..permission_checks import feature_verdict, permission_core, verdict_notice
from .panel_branding import PANEL_TITLE, PANEL_DESCRIPTION
from storage.settings.config_manager import get_config_manager
# Every entry's label (and the panel's order) comes from the settings layout, the one
# declaration the panel and the dashboard share (2026-12-23).
from storage.settings.layout import (
    DAILY_QUESTIONS, EMBED_CHANNELS_FIRST, LAYOUT, describe as _describe, label as _label,
)
# Every text form's limit, shared with the dashboard's save (round G2b, 2026-12-23).
from storage.settings.text_limits import TEXT_LIMITS
# Embed Settings' rules (the limits and their validator, the role cap per tier, the retired
# feature flags, the first-tier-save message), shared with the dashboard's save (round
# G3a, 2026-12-23).
from storage.settings.embed_rules import (
    AUTO_ENABLED_MESSAGE,
    CHANNEL_LISTS,
    CHANNEL_MODES,
    CHANNEL_MODE_ONLY,
    DEFAULT_DESCRIPTION_LIMIT,
    EMBED_CHANNELS_FULL,
    EMBED_CHANNELS_MAX,
    EMBED_CHANNEL_NOT_HERE,
    EMBED_CHANNEL_TYPES,
    EMBED_CHANNEL_WRONG_TYPE,
    NEVER_PING_DAMAGED,
    NEVER_PING_FULL,
    PING_GONE_NEVER,
    PING_CHANNEL_WRONG_TYPE,
    PING_PICKS_MAX,
    PING_SETTINGS_UNREAD,
    PING_ROLE_NOT_HERE,
    RETIRED_EMBED_FEATURES,
    TIER_NOT_CONFIGURED_TITLE,
    TIER_ROLE_MAX,
    tier_limit_opens,
    tier_limit_refusal,
    tiers_with_roles,
    validate_char_limit,
)
from ..actions.embed_config_actions import EmbedConfigActions
from ..actions.wyr_actions import WYRConfigActions
from ..actions.gamertag_actions import GamertagActions, refuse_everyone_role
from ..actions.new_member_actions import NewMemberActions
from ..actions.announcement_actions import AnnouncementActions
from ..bot_specific.codex.suggestions import (
    SuggestionActions,
    build_suggestion_update_status_node,
    build_suggestion_export_node,
    build_suggestion_status_node,
)
from ..actions.guide_actions import GuideActions
from ..actions.artwork_actions import ArtworkActions
from ..actions.admin_channel_actions import AdminChannelActions
from ..actions.drops_actions import DropsActions
from ..actions.tracker_actions import TrackerActions
from ..actions.color_set_nodes import build_color_tiers_node
from ..actions.embed_section_nodes import (
    SectionSpec, build_menu_section_node, fit_option_text, refused_feature_tiers, tier_clear_check,
)
from ..actions.ping_rule_nodes import build_ping_rules_node, short_names
from ..actions.tracker_nodes import build_boost_tracker_node, build_tag_tracker_node
from ..actions.wyr_question_nodes import build_wyr_questions_group
from ..actions.greeting_nodes import build_greeting_test_node
from ..actions.whitelist_nodes import build_whitelist_browse_node
from ..actions.drops_nodes import build_drops_channel_node, build_drops_tracker_node
from ..actions.server_data_nodes import build_delete_server_data_node
from ..actions.config.leaves import role_leaf
from ..actions.data import timezone_options as tz_opts
from ..actions.board_actions import build_board_status_node
from ..actions.board_content import board_content
from ..actions.published_content import greeting_content, guide_content
from ..publishing_flow import publishing_node
from .setup_gatekeeper import setup_gatekeeper
from Features.announcements.thread_name import thread_name_format_error

def _options(path: str) -> list[tuple]:
    """A choice node's options: the ones the settings layout declares at ``path``, shared
    with the dashboard (round J2, 2026-12-25)."""
    return panel_options(LAYOUT.find(path))


def _value_diverges(getter, default_str: str):
    """Build an `is_customized` predicate that returns True when the leaf's
    current value (stringified) differs from the supplied default."""
    async def _pred(guild_id: int) -> bool:
        try:
            vals = list(await getter(guild_id))
        except Exception:
            return False
        if not vals:
            return False
        return str(vals[0]) != default_str
    return _pred

# ── Template download helpers ────────────────────────────────────────────────

_GREETING_TEMPLATE = {
    "accent_color": "#5865F2",
    "components": [
        {"type": "separator"},
        {
            "type": "section",
            "content": [{"type": "text", "content": "# Welcome to {guild_name}, {member}!\n*You are member #{member_count}!*"}],
            "accessory": {"type": "thumbnail", "media": "member_avatar"},
        },
        {
            "type": "action_row",
            "buttons": [
                {"type": "button", "style": "success", "label": "Guide", "action": "open_guide"},
                {"type": "button", "style": "link", "label": "Rules", "url": "https://discord.com/channels/GUILD/CHANNEL"},
                {"type": "button", "style": "link", "label": "Come Chat!", "url": "https://discord.com/channels/GUILD/CHANNEL"},
            ],
        },
        {"type": "separator"},
        {
            "type": "section",
            "content": [{"type": "text", "content": "**Explore and have fun!**\n- Play games, compete in leaderboards\n- Join voice ({voice_active} active now!)"}],
            "accessory": {"type": "button", "style": "link", "label": "Server Info", "url": "https://discord.com/channels/GUILD/CHANNEL"},
        },
        {"type": "separator"},
        {
            "type": "section",
            "content": [{"type": "text", "content": "Some other channels you might like"}],
            "accessory": {"type": "button", "style": "secondary", "label": "All Channels", "action": "channel_list"},
        },
        {
            "type": "action_row",
            "buttons": [
                {"type": "button", "style": "link", "label": "Media", "url": "https://discord.com/channels/GUILD/CHANNEL"},
                {"type": "button", "style": "link", "label": "Game Clips", "url": "https://discord.com/channels/GUILD/CHANNEL"},
                {"type": "button", "style": "link", "label": "Gamer Chat", "url": "https://discord.com/channels/GUILD/CHANNEL"},
            ],
        },
        {"type": "separator"},
        {"type": "text", "content": "-# {random_greeting}"},
    ],
}

# A starter info board: a boxed message with buttons and a dropdown, each pointing
# at a private response the admin can then rewrite. Shows the whole shape of the
# feature - board layout plus the response pool - in one downloadable file.
_BOARD_TEMPLATE = {
    "accent_color": "#4D0EB3",
    "components": [
        {
            "type": "container",
            "components": [
                {"type": "text", "content": "# Welcome to {guild_name}\nEverything you need to get started is right here."},
                {"type": "separator"},
                {"type": "text", "content": "Tap a button below and I'll send you the details privately, so this channel stays tidy."},
                {
                    "type": "action_row",
                    "buttons": [
                        {"type": "button", "style": "primary", "label": "Server Rules", "action": "reply", "target": "rules"},
                        {"type": "button", "style": "secondary", "label": "Getting Started", "action": "reply", "target": "getting-started"},
                        {"type": "button", "style": "link", "label": "Website", "url": "https://eosofficial.club"},
                    ],
                },
                {
                    "type": "action_row",
                    "select": {
                        "placeholder": "Looking for something else?",
                        "options": [
                            {"label": "How roles work", "description": "Earning and picking roles", "action": "reply", "target": "roles"},
                            {"label": "Frequently asked questions", "action": "reply", "target": "faq"},
                        ],
                    },
                },
            ],
        },
    ],
    "responses": [
        {
            "id": "rules",
            "label": "Server Rules",
            "components": [
                {"type": "text", "content": "## Server Rules\n1. Treat everyone with respect.\n2. Keep content appropriate for all members.\n3. No spam or self-promotion.\n4. Listen to the staff team."},
                {
                    "type": "action_row",
                    "buttons": [
                        {"type": "button", "style": "secondary", "label": "Getting Started", "action": "reply", "target": "getting-started"},
                    ],
                },
            ],
        },
        {
            "id": "getting-started",
            "label": "Getting Started",
            "components": [
                {"type": "text", "content": "## Getting Started\n- Introduce yourself in chat.\n- Pick up a few roles.\n- Jump into a game or a voice channel.\nMention me any time and I'll help you find your way around."},
            ],
        },
        {
            "id": "roles",
            "label": "How roles work",
            "components": [
                {"type": "text", "content": "## Roles\nSome roles are handed out automatically as you take part. Others you can pick yourself.\n\nReplace this text with how roles work in your server."},
            ],
        },
        {
            "id": "faq",
            "label": "FAQ",
            "components": [
                {"type": "text", "content": "## Frequently Asked Questions\n**How do I get help?**\nMention me with what you're looking for.\n\n**Where do I report a problem?**\nMessage a member of staff.\n\nReplace these with the questions your members actually ask."},
            ],
        },
    ],
}

_GUIDE_TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "defaults", "guide_template.json",
)


def _board_template_data() -> tuple[bytes, str]:
    return json.dumps(_BOARD_TEMPLATE, indent=2, ensure_ascii=False).encode("utf-8"), "board_template.json"


def _greeting_template_data() -> tuple[bytes, str]:
    return json.dumps(_GREETING_TEMPLATE, indent=2, ensure_ascii=False).encode("utf-8"), "greeting_template.json"


def _guide_template_data() -> tuple[bytes, str]:
    with open(_GUIDE_TEMPLATE_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"), "guide_template.json"


class _SkipInitialPostView(SupportAwareView):
    """One-shot view attached to the message a first WYR channel gets.

    Lets the admin skip today's daily question: the catch-up post that would fire
    at once when the scheduled time has already passed today, or today's scheduled
    post when it has not. Posts begin the next day (``WYR._evaluate_guild_due``).

    Sent as a message of its own, outside the panel session, so it carries the panel's
    two checks itself: only the admin whose save sent it can press it, and only while
    they still have panel access.
    """

    def __init__(self, guild_id: int, owner_id: int):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.owner_id = owner_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                view=build_notice_layout(
                    "Access Denied",
                    "Only the admin who opened this panel can interact with it.",
                ),
                ephemeral=True,
            )
            return False
        return await ensure_panel_access(interaction, where="skip first WYR post")

    @discord.ui.button(label="Skip First Post", style=discord.ButtonStyle.secondary)
    async def skip_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await WYRConfigActions.set_skip_initial_post(self.guild_id, True):
            # The button stays as it is, so the admin can press it again.
            await interaction.response.send_message(
                view=build_notice_layout("Failed to save", f"Could not save **{button.label}**."),
                ephemeral=True,
            )
            return
        button.disabled = True
        button.label = "First Post Skipped"
        await interaction.response.edit_message(view=self)
        await interaction.followup.send(
            "The first daily question has been skipped. Posts begin tomorrow at the scheduled time.",
            ephemeral=True,
        )
        self.stop()


_FEATURE_AUTO_ENABLE = {
    "embed": {
        "get_enabled": EmbedConfigActions.get_enabled,
        "has_config":  EmbedConfigActions.has_any_tier_configured,
        "set_enabled": EmbedConfigActions.set_enabled,
        "invalidate":  setup_gatekeeper.invalidate_embed,
        # The dashboard's first tier save says the same (storage/settings/embed_rules.py).
        "message": AUTO_ENABLED_MESSAGE,
    },
    # WYR is deliberately NOT here since round E1 (2026-12-22, owner ruling "to edit a
    # feature's settings, that feature needs to be on first"): its channel can only be
    # picked while WYR is on, so a channel save never switches it on. The first channel
    # picked offers the skip-first-post button instead (``_wyr_channel_saved``).
    # New Members is deliberately NOT here: screening has its own Enable button, and
    # switching it on because a greeting channel was saved would also start whatever else is
    # set, Auto-Kick (off by default since 2026-12-21) included: kicking accounts nobody
    # chose to screen. (An unused entry for it was removed 2026-11-22.)
}


async def _auto_enable_feature_if_ready(
    interaction, guild_id: int, selected_values: list, *, feature_key: str
) -> None:
    """Generic post-save hook that auto-enables a feature when its minimum config is met.

    Called by each feature's own post-save hook (``_embed_tier_saved``), which passes
    feature_key and decides when it applies.
    """
    cfg = _FEATURE_AUTO_ENABLE[feature_key]

    if await cfg["get_enabled"](guild_id):
        return  # Already enabled - nothing to do

    if not await cfg["has_config"](guild_id):
        return  # Config still empty (values were cleared, not added)

    ok = await cfg["set_enabled"](guild_id, True)
    if not ok:
        return

    cfg["invalidate"](guild_id)

    # discord.py refuses an explicit view=None on a followup (TypeError), so pass a view
    # only when this feature has one. Embed has none and crashed here before 2026-11-23.
    send_kwargs = {"ephemeral": True}
    view_factory = cfg.get("view_factory")
    if view_factory:
        # The admin whose save switched the feature on is the only one who may press it.
        send_kwargs["view"] = view_factory(guild_id, interaction.user.id)
    await interaction.followup.send(cfg["message"], **send_kwargs)


def _feature_tiers_validator(feature: str):
    """The Feature Access picker's ``value_validator`` (owner ruling 2026-12-23, confirmed
    2026-12-24: a save that would be a problem is refused, saying why). A tier the save
    ADDS to ``feature`` that holds no role is refused "Tier Not Configured" (the engine
    titles the refusal with the validator's ``title``) and nothing is saved; a tier
    already stored for the feature never blocks, removing tiers and Clear always go
    through. Judged on fresh state; a read that failed judges nothing."""

    def _stored(embed: dict) -> list:
        access = embed.get("feature_access")
        return access.get(feature, []) if isinstance(access, dict) else []

    async def _validate(guild, values):
        # Also refused: a changed pick left with no tier that holds a role, which would
        # read as open to everyone (owner ruling 2026-12-24); Clear opens it on purpose.
        refusal = await refused_feature_tiers(guild.id, list(values), _stored)
        return refusal[1] if refusal is not None else None

    _validate.title = TIER_NOT_CONFIGURED_TITLE
    return _validate


# ── Description Limits helpers ────────────────────────────────────────────────
# The limit forms' validator is ``embed_rules.validate_char_limit`` (a whole number from 1
# to 4000), the one the dashboard's save applies too.


def _validate_thread_name_format(raw: str):
    """Validator for the announcement Thread Name Format modal."""
    value = (raw or "").strip()
    error = thread_name_format_error(value)
    if error:
        return False, None, error
    return True, value, ""


async def _get_default_limit(guild_id: int) -> list:
    data = await EmbedConfigActions.get_description_limits(guild_id)
    return [str(data.get("default_limit", DEFAULT_DESCRIPTION_LIMIT))]


async def _set_default_limit(guild_id: int, values: list) -> bool:
    try:
        return await EmbedConfigActions.set_default_limit(guild_id, int(values[0]))
    except (ValueError, IndexError):
        return False


async def _get_tier_limit(guild_id: int, tier_name: str) -> list:
    data = await EmbedConfigActions.get_description_limits(guild_id)
    limit = data.get("tier_limits", {}).get(tier_name, 0)
    return [str(limit)] if limit else []


async def _set_tier_limit(guild_id: int, values: list, tier_name: str) -> bool:
    try:
        return await EmbedConfigActions.set_tier_description_limit(guild_id, tier_name, int(values[0]))
    except (ValueError, IndexError):
        return False


async def _clear_tier_limit(guild_id: int, tier_name: str) -> bool:
    return await EmbedConfigActions.remove_tier_description_limit(guild_id, tier_name)


# A tier's limit and its "Tier Not Configured" gate (round H1, 2026-12-23, owner ruling):
# the rule is ``embed_rules.tier_limit_opens`` / ``tier_limit_refusal``, which the
# dashboard's save asks too. A stored limit can always be opened and cleared, roles or
# not; a typed value is refused while the tier holds no role.

async def _tier_limit_stored(guild_id: int, tier_name: str) -> bool:
    data = await EmbedConfigActions.get_description_limits(guild_id)
    tier_limits = data.get("tier_limits")
    return isinstance(tier_limits, dict) and tier_name in tier_limits


async def _tier_limit_gate(guild_id: int, tier_name: str):
    """The tier limit's ``pre_check`` (on pick): open while the tier holds a role (the
    setup gate's cached answer, as before) or a limit is stored for it; otherwise the
    "Tier Not Configured" notice."""
    has_roles = await setup_gatekeeper.is_tier_ready(guild_id, tier_name)
    stored = False if has_roles else await _tier_limit_stored(guild_id, tier_name)
    if tier_limit_opens(has_roles, stored):
        return None
    return setup_gatekeeper.build_tier_not_configured_layout(tier_name)


async def _tier_limit_submit_check(interaction, guild_id: int, value, tier_name: str):
    """The tier limit's ``submit_check`` (the engine runs it on a typed value, never on a
    clear): refused with the "Tier Not Configured" notice while the tier holds no role.
    Judged on FRESH state, the stored document read past every cache (not the setup
    gate's 120 s answer nor the config's 30 s copy), because it exists for the form left
    open while the tier lost its last role. A read that failed judges nothing (the setup
    gates fail open too); the write after it reports its own failure."""
    gcm = await get_config_manager()
    config = await gcm.get_config(guild_id, use_cache=False)
    if getattr(config, "_load_failed", False):
        return None
    has_roles = tier_name in tiers_with_roles(config.embed.get("role_tier"))
    refusal = tier_limit_refusal(tier_name, tier_has_roles=has_roles, clearing=False)
    if refusal is None:
        return None
    # The cached gate may still say the tier is ready; the next pick asks again.
    setup_gatekeeper.invalidate_tier(guild_id, tier_name)
    return build_notice_layout(*refusal)


# ── Role-to-Tier ─────────────────────────────────────────────────────────────

# The one note each tier's picker shows (in the Role Tier Mapping section of the
# Embed Settings page) is the layout's description of that tier (round J1). The menu
# description, sent from the section's "How tiers work" button, carries the suggested
# role-per-tier layout; the note is the rule behind it: a member's tiers are just the
# union of the tiers their roles map to (``embed_config_loader._resolve_user_tiers``),
# so a higher tier never implies a lower one.

# Guilds whose last tier save took Role Tier Mapping from no tier holding a role to
# at least one. The tier post-save hook reads and forgets it, so a tier save switches
# embed creation on only when it does that: on first-time setup, and also when every
# tier was cleared and one is mapped again. An admin who switched embeds off and
# then edits a tier while another tier still holds a role keeps them off. Rewritten
# by every tier save, so an entry can never outlive the save that made it.
_embed_first_tier_saves: set[int] = set()


async def _set_tier_roles(guild_id: int, ids: list, tier_name: str) -> bool:
    was_unset = not await EmbedConfigActions.has_any_tier_configured(guild_id)
    _embed_first_tier_saves.discard(guild_id)
    ok = await EmbedConfigActions.set_roles_for_tier(guild_id, tier_name, ids)
    if ok and was_unset:
        _embed_first_tier_saves.add(guild_id)
    return ok


async def _embed_tier_saved(interaction, guild_id: int, selected_values: list) -> None:
    """Tier post-save hook: switch embed creation on only when this save took the
    guild from no tier holding a role to at least one. Any other tier edit leaves
    the switch as the admin left it."""
    if guild_id not in _embed_first_tier_saves:
        return
    _embed_first_tier_saves.discard(guild_id)
    await _auto_enable_feature_if_ready(interaction, guild_id, selected_values, feature_key="embed")

# The five tier leaves below deliberately carry NO ``requires_role_manage``, and
# that is a decision rather than an unfinished seam. The bot never hands a tier
# role out - it only compares a member's roles against the stored lists to decide
# what the embed builder unlocks. The flag would run the hierarchy rule and
# refuse any role above the bot's own top role, and staff roles normally sit
# there, so it would reject exactly the roles an admin wants in the upper tiers.
ROLE_TIER_CONFIG = PanelNode(
    key="role_tiers",
    label=_label("embed_settings/role_tiers"),
    kind="menu",
    inline_pickers=True,
    description=(
        "Tiers control which embed features and colors a member can access based on their roles.\n\n"
        "**How it works:** Members hold one progression role at a time - when they level up, they "
        "lose their current role and gain the next. Assign roles to tiers so that access updates "
        "automatically as members progress.\n\n"
        "**Typical setup** (5 roles: R1 = entry → R5 = top):\n"
        "- **Tier 1** → R1, R2, R3, R4, R5 - everyone gets basic access\n"
        "- **Tier 2** → R2, R3, R4, R5\n"
        "- **Tier 3** → R3, R4, R5\n"
        "- **Tier 4** → R4, R5\n"
        "- **Tier 5** → R5 only - most exclusive\n"
        "**Before you begin:** Create 5 Discord roles in your server, one per progression level."
    ),
    children={
        t: PanelNode(
            key=t,
            label=TIER_LABELS[t],
            kind="role_select",
            description=_describe(f"embed_settings/role_tiers/{t}"),
            get_values=lambda guild_id, _t=t: EmbedConfigActions.get_roles_for_tier(guild_id, _t),
            set_values=lambda guild_id, ids, _t=t: _set_tier_roles(guild_id, ids, _t),
            clear_values=lambda guild_id, _t=t: EmbedConfigActions.clear_tier(guild_id, _t),
            # A tier still in use keeps its last role (owner ruling 2026-12-24): the
            # engine asks this before the Clear writes.
            clear_check=lambda inter, guild_id, _t=t: tier_clear_check(guild_id, _t),
            post_save_hook=_embed_tier_saved,
            min_values=1,
            max_values=TIER_ROLE_MAX,
        )
        for t in TIER_NAMES
    },
)


# ── Feature Access ────────────────────────────────────────────────────────────

# Flags the embed builder does not honour (``embed_rules.RETIRED_EMBED_FEATURES``) are
# never offered: one would let an admin configure something that changes nothing.
# ``author_field`` was never implemented and was retired 2026-08-12.

FEATURE_ACCESS_CONFIG = PanelNode(
    key="feature_access",
    label=_label("embed_settings/feature_access"),
    kind="menu",
    inline_pickers=True,
    children={
        key: PanelNode(
            key=key,
            label=label,
            kind="option_select",
            # A tier can be chosen only while it holds a role (``_feature_tiers_validator``);
            # with no tier chosen the feature is open to everyone who can use /embed.
            description="Only members in the chosen tiers can use this. Clear it to open it to everyone who can use `/embed`.",
            get_values=lambda guild_id, _k=key: EmbedConfigActions.get_tiers_for_feature(guild_id, _k),
            set_values=lambda guild_id, tiers, _k=key: EmbedConfigActions.set_feature_tiers(guild_id, _k, tiers),
            clear_values=lambda guild_id, _k=key: EmbedConfigActions.remove_feature(guild_id, _k),
            value_validator=_feature_tiers_validator(key),
            options=[(t, TIER_LABELS[t]) for t in TIER_NAMES],
            min_values=1,
            max_values=len(TIER_NAMES),
        )
        for key, label, _ in FEATURE_OPTIONS
        if key not in RETIRED_EMBED_FEATURES
    },
)


# ── Description Limits ────────────────────────────────────────────────────────

DESCRIPTION_LIMITS_CONFIG = PanelNode(
    key="description_limits",
    label=_label("embed_settings/description_limits"),
    kind="menu",
    inline_pickers=True,
    description=_describe("embed_settings/description_limits"),
    default_summary="Using defaults",
    children={
        # A form like the tier limits (2026-12-18; it was a dropdown in steps of 500).
        # It always holds a value, so it has no clear_values and the box is required:
        # an empty submit is refused by the validator rather than clearing it.
        "default_limit": PanelNode(
            key="default_limit",
            label=_label("embed_settings/description_limits/default_limit"),
            kind="modal_input",
            # embed_config_loader.get_description_limit_for_user: the default is a
            # fallback, so any tier limit wins even when it is lower.
            description=_describe("embed_settings/description_limits/default_limit"),
            get_values=_get_default_limit,
            set_values=_set_default_limit,
            is_customized=_value_diverges(_get_default_limit, str(DEFAULT_DESCRIPTION_LIMIT)),
            # The form's title is the engine's "Set <label>" (round J5, 2026-12-25).
            modal_label=_label("embed_settings/description_limits/default_limit"),
            modal_placeholder="e.g., 500  (1-4000)",
            modal_min_length=1,
            modal_max_length=4,
            modal_required=True,
            modal_validator=validate_char_limit,
        ),
        **{
            t: PanelNode(
                key=f"{t}_limit",
                label=_label(f"embed_settings/description_limits/{t}"),
                kind="modal_input",
                description=_describe(f"embed_settings/description_limits/{t}"),
                get_values=lambda guild_id, _t=t: _get_tier_limit(guild_id, _t),
                set_values=lambda guild_id, vals, _t=t: _set_tier_limit(guild_id, vals, _t),
                clear_values=lambda guild_id, _t=t: _clear_tier_limit(guild_id, _t),
                pre_check=lambda inter, gid, _t=t: _tier_limit_gate(gid, _t),
                submit_check=lambda inter, gid, value, _t=t: _tier_limit_submit_check(inter, gid, value, _t),
                modal_label=_label(f"embed_settings/description_limits/{t}"),
                modal_placeholder="e.g., 1000  (1-4000)",
                modal_min_length=0,
                modal_max_length=4,
                modal_required=False,
                modal_validator=validate_char_limit,
            )
            for t in TIER_NAMES
        },
    },
)


# ── Embed Channels ────────────────────────────────────────────────────────────
#
# Where members may run /embed create and post with it (owner ruling 2026-12-29). The
# rules, the cap and the refusals are embed_rules', shared with the dashboard's save.


def _channels_validator(key: str, wrong_type: str):
    """A channel the save ADDS must be one of this server's, of a kind the list takes; one
    already listed never blocks a save (it may have been deleted since)."""

    async def _check(guild, values):
        stored = await EmbedConfigActions.get_embed_channel_ids(guild.id, key)
        if len(values) > EMBED_CHANNELS_MAX:  # merged with another admin's picks
            return EMBED_CHANNELS_FULL
        for value in values:
            if int(value) in stored:
                continue
            channel = guild.get_channel(int(value))
            if channel is None:
                return EMBED_CHANNEL_NOT_HERE
            if channel.type.value not in EMBED_CHANNEL_TYPES:
                return wrong_type
        return None

    return _check


_embed_channels_validator = _channels_validator("channels", EMBED_CHANNEL_WRONG_TYPE)


def _channel_list_menu(entry: str, stored: str, mode_key: str, list_key: str, validator) -> PanelNode:
    """The menu of one channel list (Embed Channels, Ping Channels): how it works, and the
    channels. ``entry``: its key in the layout; ``stored``: its key in ``embed``."""

    async def _get_mode(guild_id: int) -> list:
        return [await EmbedConfigActions.get_embed_channel_mode(guild_id, stored)]

    async def _set_mode(guild_id: int, values: list) -> bool:
        if len(values) != 1 or str(values[0]) not in CHANNEL_MODES:
            return False
        return await EmbedConfigActions.set_embed_channel_mode(guild_id, str(values[0]), stored)

    async def _get_ids(guild_id: int) -> list:
        return await EmbedConfigActions.get_embed_channel_ids(guild_id, stored)

    async def _set_ids(guild_id: int, values: list, was: list) -> bool:
        return await EmbedConfigActions.set_embed_channel_ids(guild_id, values, stored, was)

    async def _clear(guild_id: int) -> bool:
        return await EmbedConfigActions.set_embed_channel_ids(guild_id, [], stored)

    path = f"embed_settings/{entry}"
    return PanelNode(
        key=entry,
        label=_label(path),
        kind="menu",
        inline_pickers=True,
        description=_describe(path),
        children={
            mode_key: PanelNode(
                key=mode_key,
                label=_label(f"{path}/{mode_key}"),
                kind="option_select",
                description=_describe(f"{path}/{mode_key}"),
                options=_options(f"{path}/{mode_key}"),
                get_values=_get_mode,
                set_values=_set_mode,
                is_customized=_value_diverges(_get_mode, CHANNEL_MODE_ONLY),
                min_values=1,
                max_values=1,
            ),
            list_key: PanelNode(
                key=list_key,
                label=_label(f"{path}/{list_key}"),
                kind="channel_select",
                description=_describe(f"{path}/{list_key}"),
                channel_types=[discord.ChannelType(value) for value in EMBED_CHANNEL_TYPES],
                get_values=_get_ids,
                set_values=_set_ids,
                clear_values=_clear,
                value_validator=validator,
                # The list names channels that exist; a new one is made in Discord.
                allow_create=False,
                merge_picks=True,
                min_values=1,
                max_values=EMBED_CHANNELS_MAX,
            ),
        },
    )


EMBED_CHANNELS_CONFIG = _channel_list_menu(
    "embed_channels", "channels", "embed_channel_mode", "embed_channel_list",
    _embed_channels_validator)

# ── Ping Channels and Never Ping (Ping Rules: admin/actions/ping_rule_nodes.py) ─

PING_CHANNELS_CONFIG = _channel_list_menu(
    "ping_channels", "ping_channels", "ping_channel_mode", "ping_channel_list",
    _channels_validator("ping_channels", PING_CHANNEL_WRONG_TYPE))


async def _get_never_ping(guild_id: int) -> list:
    listed = await EmbedConfigActions.get_never_ping(guild_id)
    return mentionable_values(listed["roles"], listed["members"])


async def _set_never_ping(guild_id: int, values: list, was: list) -> bool:
    return await EmbedConfigActions.set_never_ping(
        guild_id, *split_mentionables(values), was=split_mentionables(was))


async def _clear_never_ping(guild_id: int) -> bool:
    return await EmbedConfigActions.set_never_ping(guild_id, [], [])


async def _never_ping_validator(guild, values):
    """A role the save ADDS must be one of this server's; one already listed never blocks."""
    listed = await _get_never_ping(guild.id)
    if len(values) > max(PING_PICKS_MAX, len(listed)):
        return NEVER_PING_FULL
    stored = split_mentionables(listed)[0]
    added = [r for r in split_mentionables(values)[0] if r not in stored]
    return PING_ROLE_NOT_HERE if any(guild.get_role(int(r)) is None for r in added) else None


NEVER_PING_CONFIG = PanelNode(
    key="never_ping",
    label=_label("embed_settings/never_ping"),
    kind="menu",
    inline_pickers=True,
    description=_describe("embed_settings/never_ping"),
    children={
        "never_ping_list": PanelNode(
            key="never_ping_list",
            label=_label("embed_settings/never_ping/never_ping_list"),
            kind="mentionable_select",
            description=_describe("embed_settings/never_ping/never_ping_list"),
            get_values=_get_never_ping,
            set_values=_set_never_ping,
            clear_values=_clear_never_ping,
            value_validator=_never_ping_validator,
            merge_picks=True,
            min_values=0,
            max_values=PING_PICKS_MAX,
        ),
    },
)


# ── Embed Settings sections ───────────────────────────────────────────────────
#
# Since 2026-12-18 the three menus above are not pages of their own: each is an
# ``inline_action`` entry of the Embed Settings page that draws a section on that
# page with a second dropdown of the menu's settings
# (``admin/actions/embed_section_nodes.py``). The menus stay the one definition of
# their leaves; these nodes add what the section shows around them and the entry's
# summary line. Each summary's empty state is the engine's unset word (``NOT_SET``), so
# the "N of M configured" badge stays honest: a new server does not count Description
# Limits as configured just because the 500 character default applies.


def _role_option(guild, child, values: list) -> str:
    """A tier in the Role Tier Mapping dropdown: its roles by name."""
    if not values:
        return NOT_SET
    names = []
    for rid in values:
        role = guild.get_role(int(rid)) if guild is not None else None
        names.append(f"@{role.name}" if role is not None else f"Unknown ({rid})")
    return fit_option_text(names)


def _limit_option(guild, child, values: list) -> str:
    """The default or a tier in the Description Limits dropdown: its limit."""
    if not values or not values[0]:
        return f"{NOT_SET}, the default applies"
    return f"{values[0]} characters"


def _feature_option(guild, child, values: list) -> str:
    """A feature in the Feature Access dropdown: the tiers chosen for it."""
    if not values:
        return "Everyone"
    return ", ".join(TIER_LABELS.get(t, t) for t in values)


def _channel_list_option(guild, child, values: list) -> str:
    """An entry of the Embed Channels or Ping Channels dropdown: the mode, or the listed
    channels by name."""
    if child.kind == "option_select":
        return LAYOUT.option_labels(CHANNEL_LISTS["channels"][1]).get(values[0], NOT_SET)
    if not values:
        return "None listed, every channel is allowed"
    names = []
    for channel_id in values:
        channel = guild.get_channel(int(channel_id)) if guild is not None else None
        names.append(f"#{channel.name}" if channel is not None else f"Unknown ({channel_id})")
    return fit_option_text(names)


def _listed_channels(key: str):
    async def _values(guild_id: int) -> list:
        return await EmbedConfigActions.get_embed_channel_ids(guild_id, key)
    return _values


def _channel_list_summary(key: str):
    async def _summary(guild_id: int) -> str:
        if not await EmbedConfigActions.embed_channels_readable(guild_id, key):
            return "Damaged, closed to members until saved again"
        listed = len(await EmbedConfigActions.get_embed_channel_ids(guild_id, key))
        if not listed:
            return NOT_SET
        mode = LAYOUT.option_labels(CHANNEL_LISTS[key][1])[
            await EmbedConfigActions.get_embed_channel_mode(guild_id, key)]
        return f"{mode} ({listed})"
    return _summary


async def _never_ping_summary(guild_id: int) -> str:
    listed = await EmbedConfigActions.get_never_ping(guild_id)
    if listed.get("damaged"):
        return "Damaged, saving the list again repairs it"
    parts = [f"{n} {word}{'' if n == 1 else 's'}" for n, word in (
        (len(listed["roles"]), "role"), (len(listed["members"]), "member")) if n]
    return ", ".join(parts) or NOT_SET


async def _never_ping_text(guild) -> str:
    """Who is listed, the ones that are gone included, and what a damaged list does."""
    if await EmbedConfigActions.settings_unreadable(guild.id):
        return PING_SETTINGS_UNREAD
    listed = await EmbedConfigActions.get_never_ping(guild.id)
    values = mentionable_values(listed["roles"], listed["members"])
    text = f"**Listed now:** {short_names(values, guild, limit=600) or 'nobody'}"
    if mentionables_gone(values, guild):
        text += "\n" + PING_GONE_NEVER
    if listed.get("damaged"):
        text = NEVER_PING_DAMAGED + "\n" + text
    return text


async def _mapped_tiers(guild_id: int) -> list:
    mapping = await EmbedConfigActions.get_role_tier_mapping(guild_id)
    held = {t for tiers in mapping.values() for t in tiers}
    return [t for t in TIER_NAMES if t in held]


async def _role_tiers_summary(guild_id: int) -> str:
    mapped = await _mapped_tiers(guild_id)
    if not mapped:
        return NOT_SET
    return f"{len(mapped)} of {len(TIER_NAMES)} tiers have roles"


async def _customized_limits(guild_id: int) -> list:
    data = await EmbedConfigActions.get_description_limits(guild_id)
    default = DEFAULT_DESCRIPTION_LIMIT
    out = ["default_limit"] if str(data.get("default_limit", default)) != str(default) else []
    tier_limits = data.get("tier_limits") or {}
    return out + [t for t in TIER_NAMES if tier_limits.get(t)]


async def _description_limits_summary(guild_id: int) -> str:
    customized = await _customized_limits(guild_id)
    if not customized:
        return NOT_SET
    data = await EmbedConfigActions.get_description_limits(guild_id)
    tiers = len([k for k in customized if k != "default_limit"])
    text = f"Default {data.get('default_limit', DEFAULT_DESCRIPTION_LIMIT)} characters"
    if tiers:
        text += f", {tiers} tier limit{'' if tiers == 1 else 's'}"
    return text


async def _limited_features(guild_id: int) -> list:
    access = await EmbedConfigActions.get_feature_access(guild_id)
    return [k for k in FEATURE_ACCESS_CONFIG.children if access.get(k)]


async def _feature_access_summary(guild_id: int) -> str:
    limited = await _limited_features(guild_id)
    if not limited:
        return NOT_SET
    return f"{len(limited)} of {len(FEATURE_ACCESS_CONFIG.children)} features limited to tiers"


EMBED_CHANNELS_SECTION = build_menu_section_node(
    spec=SectionSpec(
        key="embed_channels",
        label=EMBED_CHANNELS_CONFIG.label,
        menu=EMBED_CHANNELS_CONFIG,
        intro=("List the channels, and pick whether members can use embeds only there or "
               "everywhere else. With none listed, every channel is allowed."),
        placeholder="Pick what to change...",
        option_description=_channel_list_option,
    ),
    description=EMBED_CHANNELS_CONFIG.description,
    get_values=_listed_channels("channels"),
    summary_builder=_channel_list_summary("channels"),
)

NEVER_PING_SECTION = build_menu_section_node(
    spec=SectionSpec(
        key="never_ping",
        label=NEVER_PING_CONFIG.label,
        menu=NEVER_PING_CONFIG,
        intro=NEVER_PING_CONFIG.description,
        placeholder="Pick what to change...",
        option_description=lambda guild, child, values: fit_option_text(
            mentionable_names(values, guild, markdown=False)),
        current_text=_never_ping_text,
    ),
    description=NEVER_PING_CONFIG.description,
    get_values=_get_never_ping,
    summary_builder=_never_ping_summary,
)

PING_CHANNELS_SECTION = build_menu_section_node(
    spec=SectionSpec(
        key="ping_channels",
        label=PING_CHANNELS_CONFIG.label,
        menu=PING_CHANNELS_CONFIG,
        intro=PING_CHANNELS_CONFIG.description,
        placeholder="Pick what to change...",
        option_description=_channel_list_option,
    ),
    description=PING_CHANNELS_CONFIG.description,
    get_values=_listed_channels("ping_channels"),
    summary_builder=_channel_list_summary("ping_channels"),
)

ROLE_TIERS_SECTION = build_menu_section_node(
    spec=SectionSpec(
        key="role_tiers",
        label=ROLE_TIER_CONFIG.label,
        menu=ROLE_TIER_CONFIG,
        intro="Pick a tier to choose the roles that unlock it.",
        placeholder="Pick a tier...",
        option_description=_role_option,
        # The long explanation that was this menu's page text, word for word,
        # now sent privately from a button in the section.
        help_label="How tiers work",
        help_text=ROLE_TIER_CONFIG.description,
    ),
    description=_describe("embed_settings/role_tiers"),
    get_values=_mapped_tiers,
    summary_builder=_role_tiers_summary,
)

DESCRIPTION_LIMITS_SECTION = build_menu_section_node(
    spec=SectionSpec(
        key="description_limits",
        label=DESCRIPTION_LIMITS_CONFIG.label,
        menu=DESCRIPTION_LIMITS_CONFIG,
        intro="Pick the default or a tier to type its character limit (1-4000).",
        placeholder="Pick a limit...",
        option_description=_limit_option,
    ),
    description=DESCRIPTION_LIMITS_CONFIG.description,
    get_values=_customized_limits,
    summary_builder=_description_limits_summary,
)

FEATURE_ACCESS_SECTION = build_menu_section_node(
    spec=SectionSpec(
        key="feature_access",
        label=FEATURE_ACCESS_CONFIG.label,
        menu=FEATURE_ACCESS_CONFIG,
        intro="Pick a feature to choose which tiers can use it.",
        placeholder="Pick a feature...",
        option_description=_feature_option,
    ),
    description=_describe("embed_settings/feature_access"),
    get_values=_limited_features,
    summary_builder=_feature_access_summary,
)


# ── WYR option constants ──────────────────────────────────────────────────────

def _tz_line(tz: str, index: int) -> str:
    """Display line for a timezone on the (paginated) city step."""
    return f"- {tz_opts.pretty_zone(tz)}  ({tz_opts.offset_label(tz)})"


def _tz_option_label(tz: str, index: int) -> str:
    """<=100-char Select label for a timezone."""
    return f"{tz_opts.pretty_zone(tz)} - {tz_opts.offset_label(tz)}"[:100]


def _timezone_node(key: str, label: str, description: str, getter, setter) -> PanelNode:
    """Two-step timezone picker: pick a region, then a city within it."""
    return PanelNode(
        key=key,
        label=label,
        kind="grouped_paginated_select",
        description=description,
        get_values=getter,
        set_values=setter,
        group_get_groups=tz_opts.get_regions,
        group_get_items=tz_opts.get_zones,
        list_format_line=_tz_line,
        list_item_option_label=_tz_option_label,
        list_item_value=lambda tz: tz,
        list_action_label="Select",
        list_page_size=25,
        is_customized=_value_diverges(getter, "America/Chicago"),
    )


# ── WYR PanelNode configs ─────────────────────────────────────────────────────

# Guilds whose last WYR Channel save gave WYR its first channel (none was set
# before). The node's post-save hook reads and forgets it, so the skip-first-post
# offer is made only during first-time setup. Rewritten by every save, so an entry
# can never outlive the save that made it.
_wyr_first_channel_saves: set[int] = set()


async def _set_wyr_channel(guild_id: int, ids: list) -> bool:
    was_unset = not await WYRConfigActions.has_channel_configured(guild_id)
    _wyr_first_channel_saves.discard(guild_id)
    ok = await WYRConfigActions.set_wyr_channel(guild_id, int(ids[0]))
    if ok:
        setup_gatekeeper.invalidate_wyr(guild_id)
        if was_unset:
            _wyr_first_channel_saves.add(guild_id)
    return ok


async def _clear_wyr_channel(guild_id: int) -> bool:
    """Clearing the channel leaves WYR on, waiting for one (owner ruling 2026-12-29)."""
    _wyr_first_channel_saves.discard(guild_id)
    ok = await WYRConfigActions.clear_wyr_channel(guild_id)
    if ok:
        setup_gatekeeper.invalidate_wyr(guild_id)
    return ok


#: Shown when WYR's first channel is picked (WYR is on: the channel is locked while it is
#: off, round E1), with the skip-first-post button.
_WYR_FIRST_CHANNEL_MESSAGE = (
    f"✅ **{DAILY_QUESTIONS} will now post in this channel.** Questions will post daily at the configured "
    "time. If the scheduled time has already passed today, a post will be sent shortly. "
    "Use the button below to skip that first post if you'd prefer to wait.\n\n"
    f"Use **{_label('wyr_settings/wyr_schedule')}** to set the posting time and "
    f"**{_label('wyr_settings/wyr_thread')}** to "
    "customize how discussions are created."
)


async def _wyr_channel_saved(interaction, guild_id: int, selected_values: list) -> None:
    """WYR Channel post-save hook: when this save set WYR's first channel and WYR is on,
    offer to skip the first post (the scheduled time may already have passed today). A
    changed channel says nothing. Since round E1 (2026-12-22) a channel save never
    switches WYR on: the channel can only be picked while WYR is on."""
    if guild_id not in _wyr_first_channel_saves:
        return
    _wyr_first_channel_saves.discard(guild_id)
    if not selected_values or not await WYRConfigActions.get_enabled(guild_id):
        return
    await interaction.followup.send(
        _WYR_FIRST_CHANNEL_MESSAGE,
        view=_SkipInitialPostView(guild_id, interaction.user.id),
        ephemeral=True,
    )


async def _set_wyr_enabled(guild_id: int, enabled: bool) -> bool:
    """The WYR Settings Enable/Disable switch. Switching off only stops the daily
    posts: the channel, the question bank and the stats all stay."""
    ok = await WYRConfigActions.set_enabled(guild_id, enabled)
    if ok:
        setup_gatekeeper.invalidate_wyr(guild_id)
    return ok


# What the daily WYR post exercises in its channel is declared once, in the permission
# manifest (storage/settings/permissions.py, feature "wyr", setting "wyr.channel_id").
# The post is fired by a schedule, not by anyone standing in the channel, so a
# failure there is invisible to the members and to the admin who configured it.
# That is what makes a pre-save check worth having on this leaf: it is the only
# moment a human is present to be told.
WYR_CHANNEL_CONFIG = PanelNode(
    key="wyr_channel",
    label=_label("wyr_settings/wyr_channel"),
    kind="channel_select",
    description=_describe("wyr_settings/wyr_channel"),
    get_values=WYRConfigActions._get_channel_list,
    set_values=_set_wyr_channel,
    clear_values=_clear_wyr_channel,
    post_save_hook=_wyr_channel_saved,
    min_values=1,
    max_values=1,
    permission_feature="wyr",
    permission_setting="wyr.channel_id",
    # The picker used to offer forums, voice, stages and categories, none of
    # which this send path can post an embed and a thread into. Only the bot
    # posts here (members answer in the thread), so an announcement channel
    # is offered too; the thread is made from the message, which works there.
    channel_types=[discord.ChannelType.text, discord.ChannelType.news],
)

# The bot genuinely hands this role out and takes it back
# (``Features/daily/wyr_notify.py`` :303 ``add_roles`` / :310 ``remove_roles``), so the
# manifest declares it as an ``assign`` role of feature "wyr": a save needs Manage Roles
# and the role below the bot's own top role.
#
# The role is saved either way; what can fail silently is the PING. Discord only
# pings a role for the bot when the role is mentionable by everyone, or when the
# bot holds Mention Everyone where it posts, and the invite does not ask for that
# permission (2026-12-19). The manifest declares the same role as a ``ping`` role, so the
# core warns about it with both fixes; a save never refuses for it (warnings never
# refuse), so the post-save hook below shows that warning. The daily post goes out on a
# schedule with nobody watching, so the save is the one moment an admin can be told. The
# dashboard says the same on its save: the core's same ping warning, returned as
# ``permission_warnings`` by dashboard/routers/settings.py.

#: The title of the notice shown after saving a ping role whose ping would be dropped.
WYR_PING_WARNING_TITLE = "Saved With a Warning"


async def wyr_ping_role_notice(interaction, guild: discord.Guild) -> discord.ui.LayoutView | None:
    """The notice for the STORED WYR ping role when the daily post would not ping it, or
    None (it would, nothing is stored, or the check could not run).

    The core's ``ping`` warning for ``wyr.ping_role_id`` (feature "wyr" read as if
    switched on, against the stored WYR channel, or the bot's server-wide permissions
    when there is none): it names both fixes, and carries a Grant permissions link when
    Mention Everyone is missing server-wide."""
    verdict = await feature_verdict("wyr", guild, overrides={"wyr.enabled": True})
    if verdict is None:
        return None
    warnings = tuple(w for w in verdict.warnings if w.setting == "wyr.ping_role_id")
    if not warnings:
        return None
    client_id = getattr(getattr(interaction, "client", None), "application_id", None)
    return verdict_notice(
        WYR_PING_WARNING_TITLE, permission_core().Verdict(warnings=warnings), guild, client_id,
    )


async def _warn_unpingable_wyr_role(interaction, guild_id: int, selected_values: list) -> None:
    """WYR Ping Role post-save hook: say so when the saved role will not be pinged."""
    guild = interaction.guild
    if guild is None or not selected_values:
        return
    notice = await wyr_ping_role_notice(interaction, guild)
    if notice is not None:
        await interaction.followup.send(view=notice, ephemeral=True)


# A CHANGED (or unset) ping role closes the ``wyr`` incident (2026-12-21, owner ruling):
# the engine does it after the picker's save or Clear went through, from the manifest
# (the ``RoleNeed``s reading ``wyr.ping_role_id``).
WYR_PING_ROLE_CONFIG = PanelNode(
    key="wyr_ping_role",
    label=_label("wyr_settings/wyr_ping_role"),
    kind="role_select",
    description=_describe("wyr_settings/wyr_ping_role"),
    get_values=WYRConfigActions.get_ping_role,
    set_values=WYRConfigActions.set_ping_role,
    clear_values=WYRConfigActions.clear_ping_role,
    post_save_hook=_warn_unpingable_wyr_role,
    min_values=1,
    max_values=1,
    permission_feature="wyr",
    permission_setting="wyr.ping_role_id",
)

_WYR_TOGGLE_OPTIONS = [("true", "Enabled"), ("false", "Disabled")]

WYR_SUBSCRIBE_PROMPT_CONFIG = PanelNode(
    key="wyr_subscribe_prompt",
    label=_label("wyr_settings/wyr_subscribe_prompt"),
    kind="option_select",
    description=_describe("wyr_settings/wyr_subscribe_prompt"),
    options=_WYR_TOGGLE_OPTIONS,
    get_values=WYRConfigActions.get_subscribe_prompt_as_list,
    set_values=WYRConfigActions.set_subscribe_prompt_from_list,
    is_customized=_value_diverges(WYRConfigActions.get_subscribe_prompt_as_list, "true"),
    min_values=1,
    max_values=1,
)

WYR_SCHEDULE_CONFIG = PanelNode(
    key="wyr_schedule",
    label=_label("wyr_settings/wyr_schedule"),
    kind="menu",
    inline_pickers=True,
    description=_describe("wyr_settings/wyr_schedule"),
    default_summary="Using defaults",
    permission_lock="wyr.enabled",
    children={
        "wyr_hour": PanelNode(
            key="wyr_hour",
            label=_label("wyr_settings/wyr_schedule/wyr_hour"),
            kind="option_select",
            description=_describe("wyr_settings/wyr_schedule/wyr_hour"),
            options=_options("wyr_settings/wyr_schedule/wyr_hour"),
            get_values=WYRConfigActions.get_schedule_hour,
            set_values=WYRConfigActions.set_schedule_hour,
            is_customized=_value_diverges(WYRConfigActions.get_schedule_hour, "6"),
            min_values=1,
            max_values=1,
        ),
        "wyr_minute": PanelNode(
            key="wyr_minute",
            label=_label("wyr_settings/wyr_schedule/wyr_minute"),
            kind="option_select",
            description="",
            options=_options("wyr_settings/wyr_schedule/wyr_minute"),
            get_values=WYRConfigActions.get_schedule_minute,
            set_values=WYRConfigActions.set_schedule_minute,
            is_customized=_value_diverges(WYRConfigActions.get_schedule_minute, "0"),
            min_values=1,
            max_values=1,
        ),
        "wyr_timezone": _timezone_node(
            "wyr_timezone",
            _label("wyr_settings/wyr_schedule/wyr_timezone"),
            _describe("wyr_settings/wyr_schedule/wyr_timezone"),
            WYRConfigActions.get_schedule_timezone,
            WYRConfigActions.set_schedule_timezone,
        ),
    },
)

WYR_CATEGORY_CONFIG = PanelNode(
    key="wyr_category",
    label=_label("wyr_settings/wyr_category"),
    kind="option_select",
    description=_describe("wyr_settings/wyr_category"),
    options=_options("wyr_settings/wyr_category"),
    get_values=WYRConfigActions.get_category_as_list,
    set_values=lambda gid, vals: WYRConfigActions.set_category(gid, vals[0]),
    is_customized=_value_diverges(WYRConfigActions.get_category_as_list, "sfw"),
    min_values=1,
    max_values=1,
)

def _wyr_thread_text_node(key: str, *, name_example: str,
                          message_example: str, get_values, set_values) -> PanelNode:
    """The two-box form of one question type's thread name and starter message (WYR
    Thread Settings). The entry's label and both boxes' labels are the layout's (round G2,
    2026-12-23: the poll and open-ended pairs joined the Would You Rather one on the
    panel, owner ruling "every setting on both sides"), and so is its description, the
    name's cap and the placeholders it takes (round J1). Both boxes' limits are the stored
    settings' own in ``TEXT_LIMITS`` (round G2b: 100 for a thread name, Discord's own cap,
    and 500 for the starter message), which the dashboard's save enforces too."""
    path = f"wyr_settings/wyr_thread/{key}"
    name_part, message_part = LAYOUT.find(path).parts
    name_max = TEXT_LIMITS[name_part.path]
    message_max = TEXT_LIMITS[message_part.path]
    return PanelNode(
        key=key,
        label=_label(path),
        kind="dual_modal_input",
        description=_describe(path),
        modal_title=_label(path),
        modal_label=name_part.label,
        modal_placeholder=name_example,
        modal_min_length=1,
        modal_max_length=name_max,
        modal_label_2=message_part.label,
        modal_placeholder_2=message_example,
        modal_min_length_2=0,
        modal_max_length_2=message_max,
        get_values=get_values,
        set_values=set_values,
    )


WYR_THREAD_CONFIG = PanelNode(
    key="wyr_thread",
    label=_label("wyr_settings/wyr_thread"),
    kind="menu",
    inline_pickers=True,
    description=_describe("wyr_settings/wyr_thread"),
    default_summary="Using defaults",
    permission_lock="wyr.enabled",
    children={
        "wyr_thread_format": _wyr_thread_text_node(
            "wyr_thread_format",
            name_example="e.g., 🎲 WYR · Q{question_num} · {date}",
            message_example="e.g., 🎲 **{question}**\n\n1️⃣ {option_1}\n2️⃣ {option_2}",
            get_values=WYRConfigActions.get_thread_format_and_message,
            set_values=WYRConfigActions.set_thread_format_and_message,
        ),
        # Each question type has its own pair: a Would You Rather template lists its
        # options and would leave empty numbering on a poll or an open-ended question
        # (Features/daily/WYR.py _thread_templates).
        "wyr_thread_format_poll": _wyr_thread_text_node(
            "wyr_thread_format_poll",
            name_example="e.g., 📊 QOTD · Q{question_num} · {date}",
            message_example="e.g., 📊 **{question}**\n\nWhy that one? Tell us below!",
            get_values=WYRConfigActions.get_poll_thread_format_and_message,
            set_values=WYRConfigActions.set_poll_thread_format_and_message,
        ),
        "wyr_thread_format_open": _wyr_thread_text_node(
            "wyr_thread_format_open",
            name_example="e.g., 💬 QOTD · Q{question_num} · {date}",
            message_example="e.g., 💬 **{question}**\n\nShare your answer below!",
            get_values=WYRConfigActions.get_open_thread_format_and_message,
            set_values=WYRConfigActions.set_open_thread_format_and_message,
        ),
        "wyr_thread_archive": PanelNode(
            key="wyr_thread_archive",
            label=_label("wyr_settings/wyr_thread/wyr_thread_archive"),
            kind="option_select",
            description=_describe("wyr_settings/wyr_thread/wyr_thread_archive"),
            options=_options("wyr_settings/wyr_thread/wyr_thread_archive"),
            get_values=WYRConfigActions.get_thread_auto_archive,
            set_values=WYRConfigActions.set_thread_auto_archive,
            is_customized=_value_diverges(WYRConfigActions.get_thread_auto_archive, "1440"),
            min_values=1,
            max_values=1,
        ),
    },
)

WYR_CLEANUP_CONFIG = PanelNode(
    key="wyr_cleanup",
    label=_label("wyr_settings/wyr_cleanup"),
    kind="option_select",
    description=_describe("wyr_settings/wyr_cleanup"),
    options=_options("wyr_settings/wyr_cleanup"),
    get_values=WYRConfigActions.get_cleanup_days_as_list,
    set_values=lambda gid, vals: WYRConfigActions.set_cleanup_days(gid, int(vals[0])),
    is_customized=_value_diverges(WYRConfigActions.get_cleanup_days_as_list, "30"),
    min_values=1,
    max_values=1,
)


# ── Drops PanelNode configs ──────────────────────────────────────────────────

DROPS_SCHEDULE_CONFIG = PanelNode(
    key="drops_schedule",
    label=_label("updates_drops/drops_schedule"),
    kind="menu",
    inline_pickers=True,
    description=_describe("updates_drops/drops_schedule"),
    default_summary="Using defaults",
    permission_lock="drops.enabled",
    children={
        "drops_hour": PanelNode(
            key="drops_hour",
            label=_label("updates_drops/drops_schedule/drops_hour"),
            kind="option_select",
            description=_describe("updates_drops/drops_schedule/drops_hour"),
            options=_options("updates_drops/drops_schedule/drops_hour"),
            get_values=DropsActions.get_schedule_hour,
            set_values=DropsActions.set_schedule_hour,
            is_customized=_value_diverges(DropsActions.get_schedule_hour, "6"),
            min_values=1,
            max_values=1,
        ),
        "drops_minute": PanelNode(
            key="drops_minute",
            label=_label("updates_drops/drops_schedule/drops_minute"),
            kind="option_select",
            description="",
            options=_options("updates_drops/drops_schedule/drops_minute"),
            get_values=DropsActions.get_schedule_minute,
            set_values=DropsActions.set_schedule_minute,
            is_customized=_value_diverges(DropsActions.get_schedule_minute, "30"),
            min_values=1,
            max_values=1,
        ),
        "drops_timezone": _timezone_node(
            "drops_timezone",
            _label("updates_drops/drops_schedule/drops_timezone"),
            _describe("updates_drops/drops_schedule/drops_timezone"),
            DropsActions.get_schedule_timezone,
            DropsActions.set_schedule_timezone,
        ),
    },
)


# ── New Members ───────────────────────────────────────────────────────────────

_NM_TOGGLE_OPTIONS = [("true", "Enabled"), ("false", "Disabled")]

# What the greeting needs in its channel is declared once, in the permission manifest
# (feature "new_members_greeting", setting "new_members.greeting_channel_id"), and the
# Send a Test Greeting node checks the SAME need (``admin/actions/greeting_nodes.py``).
# The two screens sit one click apart, so the panel must never accept a channel here
# and then refuse to send a test greeting into it on the next screen.
#
# ``embed_links`` is deliberately not demanded. What a Components v2 greeting
# needs in order to render is not settled evidence - EcomRebuild chose otherwise
# for its own senders - and demanding it would refuse channels Discord would in
# fact deliver to. An over-ask is a wrong answer, not a safe one.
#
# The greeting fires on a join with nobody watching for it, so a silent Forbidden
# in that channel is seen by no one; the pre-save check is the only moment a
# human is there to be told.
NM_GREETING_CHANNEL_CONFIG = PanelNode(
    key="nm_greeting_channel",
    label=_label("new_members/nm_greeting_channel"),
    kind="channel_select",
    # Features/NewMembers/joining.py greets while New Members Processing is on and this
    # channel is set (``greeting_is_on``; owner ruling 2026-12-22, there is no Greeting
    # Messages switch): setting it turns the greeting on, Clear stops it.
    description=_describe("new_members/nm_greeting_channel"),
    get_values=NewMemberActions.get_greeting_channel_as_list,
    set_values=NewMemberActions.set_greeting_channel_from_list,
    clear_values=NewMemberActions.clear_greeting_channel,
    min_values=1,
    max_values=1,
    permission_feature="new_members_greeting",
    permission_setting="new_members.greeting_channel_id",
    # Only the bot posts a greeting, so a text or an announcement channel
    # works; the picker used to offer forums, voice, stages and categories
    # the sender cannot use.
    channel_types=[discord.ChannelType.text, discord.ChannelType.news],
)

# Drafted, published, recalled and restored on one screen (2026-12-30), drawn on the New
# Members page. A greeting may be prepared while New Members Processing is off, and Recall and
# Clear always work: naming the master switch keeps the entry on the page and unlocked then.
NM_GREETING_TEXT_CONFIG = publishing_node(
    greeting_content(_greeting_template_data),
    key="nm_greeting_builder",
    label=_label("new_members/nm_greeting_builder"),
    description=_describe("new_members/nm_greeting_builder"),
    inline_action=True,
    permission_switch="new_members.enabled",
)

# ── Switching a feature on from an on/off option (2026-12-17, manifest 2026-12-21) ──
# The join handler and the announcement threads run with nobody watching, so a
# missing permission is seen by no one. An on/off option below is refused when it goes
# from off to on while the bot lacks what that switch needs ITSELF (Auto-Kick New
# Accounts without Kick Members). What an already saved channel, role or other switch
# lacks never refuses it (round F2, owner ruling 2026-12-23, ``saved_never_blocks=True``
# in storage/settings/permissions.py): the option is saved on, and its page then shows
# those problems as "Missing permissions" with the Grant permissions link. New Members
# Processing, the master switch, follows the same rule from the New Members menu's
# Enable button.
#
# The engine does all of it from the manifest (2026-12-21, owner ruling: New Members is one
# feature with extensions, and drift is not acceptable): each option names the switch it
# saves in ``permission_switch``, the engine checks every feature that switch starts
# (``Manifest.switch_check_features``, Thread Auto-Create's through the Announcements
# feature's ``rechecked_by``) and refuses under "Cannot Enable" with the Grant permissions
# link, and a save that leaves the switch off closes the incidents of every feature it
# switched off.


NM_SETTINGS_CONFIG = PanelNode(
    key="nm_settings",
    label=_label("new_members/nm_settings"),
    kind="menu",
    inline_pickers=True,
    description=_describe("new_members/nm_settings"),
    default_summary="Using defaults",
    # Round E1 (2026-12-22): every option here is locked while New Members Processing is
    # off, and an option the bot cannot honour shows a "Missing permissions" note before
    # it is picked (``PERMISSION_READINESS``). Round E3 (2026-12-22, owner ruling: a
    # feature's master switch is a real Enable / Disable button): Processing is the New
    # Members menu's own Enable / Disable button, no longer an option here; a locked
    # Auto-Kick New Accounts that is on can still be switched off ("no dead ends").
    permission_lock="new_members.enabled",
    # The notes below follow Features/NewMembers/joining.py's join handler: nothing
    # runs while "enabled" is off, the age check only acts through Auto-Kick, and
    # the whitelist bypass and role only apply while a Whitelist Role is set.
    children={
        "nm_account_age": PanelNode(
            key="nm_account_age",
            label=_label("new_members/nm_settings/nm_account_age"),
            kind="option_select",
            description=_describe("new_members/nm_settings/nm_account_age"),
            options=_options("new_members/nm_settings/nm_account_age"),
            get_values=NewMemberActions.get_account_age_as_list,
            set_values=NewMemberActions.set_account_age_from_list,
            is_customized=_value_diverges(NewMemberActions.get_account_age_as_list, "90"),
            min_values=1,
            max_values=1,
        ),
        "nm_auto_kick": PanelNode(
            key="nm_auto_kick",
            label=_label("new_members/nm_settings/nm_auto_kick"),
            kind="option_select",
            description=_describe("new_members/nm_settings/nm_auto_kick"),
            options=_NM_TOGGLE_OPTIONS,
            get_values=NewMemberActions.get_auto_kick_as_list,
            set_values=NewMemberActions.set_auto_kick_from_list,
            # Off by default (owner ruling 2026-12-21).
            is_customized=_value_diverges(NewMemberActions.get_auto_kick_as_list, "false"),
            permission_switch="new_members.auto_kick",
            min_values=1,
            max_values=1,
        ),
    },
)

# The bot hands this role out in four separate places (``Features/NewMembers/joining.py``
# :608, ``whitelist.py``, ``tasks/whitelist_role_cleanup.py`` :123 and the panel's own
# ``admin/actions/whitelist_nodes.py`` :294), so the manifest declares it an ``assign``
# role of feature "new_members_whitelist": it needs Manage Roles and needs this role to
# sit below its own top role. A CHANGED (or unset) role closes the incidents of
# "new_members_whitelist": the engine does it after the picker's save or Clear went
# through (2026-12-21, owner ruling). The bot never creates this role (owner ruling
# 2026-12-21, "Admin picks or creates"): an admin picks one here or makes one with
# Create. Setting it is what turns the whitelist on, Clear stops it (owner ruling
# 2026-12-22, there is no Whitelist System switch; ``whitelist_is_on``).


NM_WHITELIST_ROLE_CONFIG = PanelNode(
    key="nm_whitelist_role",
    label=_label("new_members/nm_whitelist_role"),
    kind="role_select",
    # Setting it lets whitelisted accounts past Auto-Kick and gives them this role;
    # Features/NewMembers/tasks/whitelist_role_cleanup.py takes it away again once the
    # account is as old as the Account Age Requirement.
    description=_describe("new_members/nm_whitelist_role"),
    get_values=NewMemberActions.get_whitelist_role_as_list,
    set_values=NewMemberActions.set_whitelist_role_from_list,
    clear_values=NewMemberActions.clear_whitelist_role,
    min_values=1,
    max_values=1,
    permission_feature="new_members_whitelist",
    permission_setting="new_members.whitelist_role_id",
)

# The find-by-name fallback (round G2, 2026-12-23, owner ruling "every setting on both
# sides": it was dashboard only). With no Whitelist Role picked, the bot gives an existing
# role of exactly this name (``Features/NewMembers/whitelist_role.find_whitelist_role_by_name``)
# and never creates one; a name that is set is the whitelist switched on
# (``whitelist_is_on``, round E2). An empty form or Clear stores "" (a blank name finds no
# role), and Clear on the Whitelist Role picker above still blanks it too. 100 characters,
# Discord's limit for a role name and the dashboard's. Locked and hidden with the rest of
# the page while New Members Processing is off.
async def _whitelist_role_name_as_list(guild_id: int) -> list:
    """The stored Whitelist Role Name as the panel's one-value list ([] when blank)."""
    name = ((await NewMemberActions.get_settings(guild_id)).get("whitelist_role_name") or "").strip()
    return [name] if name else []


NM_WHITELIST_ROLE_NAME_CONFIG = PanelNode(
    key="nm_whitelist_role_name",
    label=_label("new_members/nm_whitelist_role_name"),
    kind="modal_input",
    description=_describe("new_members/nm_whitelist_role_name"),
    modal_title=_label("new_members/nm_whitelist_role_name"),
    modal_label=_label("new_members/nm_whitelist_role_name"),
    modal_placeholder="e.g., Whitelisted New Member",
    modal_min_length=0,
    modal_max_length=TEXT_LIMITS["new_members.whitelist_role_name"],
    modal_required=False,
    get_values=_whitelist_role_name_as_list,
    set_values=lambda guild_id, values: NewMemberActions.set_whitelist_role_name(
        guild_id, values[0] if values else ""),
    clear_values=lambda guild_id: NewMemberActions.set_whitelist_role_name(guild_id, ""),
)


# ── Announcements ────────────────────────────────────────────────────────────

_ANN_TOGGLE_OPTIONS = [("true", "Enabled"), ("false", "Disabled")]

# What the announcement thread flow exercises is declared once, in the permission
# manifest: feature "announcements" on "announcement.channel_id" (re-fetch the message,
# open a public thread on a MEMBER's message, send the welcome embed inside it).
#
# ``manage_threads`` is deliberately NOT on that feature. The only path that needs it
# is the optional Auto-Delete Threads setting, off by default (owner ruling 2026-12-19:
# the invite does not ask for Manage Threads), and demanding a permission that an
# optional setting uses is the over-ask defect class - it refuses channels the feature
# would work perfectly well in (TheHost's ``manage_threads``, cleared 2026-08-20). It is
# its own feature, "announcement_auto_delete", switched by Auto-Delete Threads, so it is
# asked for only while that setting is on: when the setting is switched on, and when the
# channel is picked.
#
# The thread opens on somebody else's announcement, minutes after they posted
# and stopped looking, so a Forbidden here is seen by nobody. The pre-save check
# is the one moment a human is present to be told.
#
# The picker's save is the engine's manifest save (2026-12-21, owner ruling: the engine
# words each need its own way): the channel's own needs ("announcements"), then, while
# Auto-Delete Threads is on, Manage Threads in the "announcement_auto_delete" need's own
# words (its ``Refusal``, titled "Invalid Selection"), which name the way out because the
# setting is optional, with the Grant permissions link.
ANN_CHANNEL_CONFIG = PanelNode(
    key="ann_channel",
    label=_label("announcements/ann_channel"),
    kind="channel_select",
    description=_describe("announcements/ann_channel"),
    get_values=AnnouncementActions.get_announcement_channel_as_list,
    set_values=lambda guild_id, ids: AnnouncementActions.set_announcement_channel(guild_id, int(ids[0])),
    clear_values=AnnouncementActions.clear_announcement_channel,
    min_values=1,
    max_values=1,
    permission_feature="announcements",
    permission_setting="announcement.channel_id",
    # News (announcement) channels are a normal choice here and threads work in
    # them; forums, voice, stages and categories do not fit this flow.
    channel_types=[discord.ChannelType.text, discord.ChannelType.news],
)

ANN_SETTINGS_CONFIG = PanelNode(
    key="ann_settings",
    label=_label("announcements/ann_settings"),
    kind="menu",
    inline_pickers=True,
    description=_describe("announcements/ann_settings"),
    default_summary="Using defaults",
    children={
        "ann_thread_auto_create": PanelNode(
            key="ann_thread_auto_create",
            label=_label("announcements/ann_settings/ann_thread_auto_create"),
            kind="option_select",
            description="",
            options=_ANN_TOGGLE_OPTIONS,
            get_values=AnnouncementActions.get_thread_auto_create_as_list,
            set_values=AnnouncementActions.set_thread_auto_create_from_list,
            is_customized=_value_diverges(AnnouncementActions.get_thread_auto_create_as_list, "true"),
            # Switching thread creation back on re-checks the stored channel (the
            # Announcements feature's ``rechecked_by``).
            permission_switch="announcement.thread_auto_create",
            min_values=1,
            max_values=1,
        ),
        "ann_thread_name_format": PanelNode(
            key="ann_thread_name_format",
            label=_label("announcements/ann_settings/ann_thread_name_format"),
            kind="modal_input",
            description=_describe("announcements/ann_settings/ann_thread_name_format"),
            modal_title=_label("announcements/ann_settings/ann_thread_name_format"),
            modal_label=_label("announcements/ann_settings/ann_thread_name_format"),
            modal_placeholder="e.g., 💬 {message_content}",
            modal_min_length=1,
            modal_max_length=TEXT_LIMITS["announcement.thread_name_format"],
            modal_validator=_validate_thread_name_format,
            get_values=AnnouncementActions.get_thread_name_format_as_list,
            set_values=AnnouncementActions.set_thread_name_format,
            is_customized=_value_diverges(
                AnnouncementActions.get_thread_name_format_as_list,
                "💬 {message_content}",
            ),
        ),
        "ann_thread_archive": PanelNode(
            key="ann_thread_archive",
            label=_label("announcements/ann_settings/ann_thread_archive"),
            kind="option_select",
            description=_describe("announcements/ann_settings/ann_thread_archive"),
            options=_options("announcements/ann_settings/ann_thread_archive"),
            get_values=AnnouncementActions.get_thread_auto_archive_as_list,
            set_values=AnnouncementActions.set_thread_auto_archive_from_list,
            is_customized=_value_diverges(AnnouncementActions.get_thread_auto_archive_as_list, "1440"),
            min_values=1,
            max_values=1,
        ),
        "ann_thread_welcome": PanelNode(
            key="ann_thread_welcome",
            label=_label("announcements/ann_settings/ann_thread_welcome"),
            kind="modal_input",
            description=_describe("announcements/ann_settings/ann_thread_welcome"),
            modal_title=_label("announcements/ann_settings/ann_thread_welcome"),
            modal_label=_label("announcements/ann_settings/ann_thread_welcome"),
            modal_placeholder="e.g., 💬 **Discussion Thread**\n\nDiscuss this announcement here!",
            modal_min_length=1,
            modal_max_length=TEXT_LIMITS["announcement.thread_welcome_message"],
            modal_paragraph=True,
            get_values=AnnouncementActions.get_thread_welcome_message_as_list,
            set_values=AnnouncementActions.set_thread_welcome_message,
            is_customized=_value_diverges(
                AnnouncementActions.get_thread_welcome_message_as_list,
                "💬 **Discussion Thread**\n\nDiscuss this announcement here!",
            ),
        ),
        "ann_auto_delete": PanelNode(
            key="ann_auto_delete",
            label=_label("announcements/ann_settings/ann_auto_delete"),
            kind="option_select",
            # Features/announcements/announcements.py on_raw_message_delete; deleting
            # a thread needs the bot's Manage Threads (not demanded on the channel).
            description=_describe("announcements/ann_settings/ann_auto_delete"),
            options=_ANN_TOGGLE_OPTIONS,
            get_values=AnnouncementActions.get_auto_delete_threads_as_list,
            set_values=AnnouncementActions.set_auto_delete_threads_from_list,
            is_customized=_value_diverges(AnnouncementActions.get_auto_delete_threads_as_list, "false"),
            permission_switch="announcement.auto_delete_threads",
            min_values=1,
            max_values=1,
        ),
    },
)


# ── Suggestions ──────────────────────────────────────────────────────────────

# What posting a suggestion exercises (content + embed + view, a public thread on that
# message and the discussion opener inside it) is declared once, in the permission
# manifest: feature "suggestions" on "suggestions.channel_id".
#
# The member who wrote the suggestion is looking at their own ephemeral reply in
# whatever channel they ran the command from, so a Forbidden in the destination
# is invisible to them and to everyone else. The pre-save check is where an admin
# can still be told.
SUG_CHANNEL_CONFIG = PanelNode(
    key="sug_channel",
    label=_label("suggestions/sug_channel"),
    kind="channel_select",
    description=_describe("suggestions/sug_channel"),
    get_values=SuggestionActions.get_suggestion_channel_as_list,
    set_values=lambda guild_id, ids: SuggestionActions.set_suggestion_channel(guild_id, int(ids[0])),
    clear_values=SuggestionActions.clear_suggestion_channel,
    min_values=1,
    max_values=1,
    permission_feature="suggestions",
    permission_setting="suggestions.channel_id",
    # Forums, voice, stages and categories cannot take this embed-plus-thread
    # post, so the picker no longer offers them. Members suggest with /suggest
    # and talk in the thread; only the bot posts in the channel, so an
    # announcement channel is offered too.
    channel_types=[discord.ChannelType.text, discord.ChannelType.news],
)

# Where the bot sends the staff copy of each new suggestion (Features/suggestion/suggest.py,
# one embed); unset, no copy is sent. Dashboard only until round G2 (2026-12-23, owner
# ruling "every setting on both sides"). What the copy needs is declared once, in the
# permission manifest: feature "suggestions" on "server.admin_channel_id" (View Channel,
# Send Messages, Embed Links), so this picker and the dashboard refuse the same channels in
# the same words. Only the bot posts there, so an announcement channel is offered too.
SUG_ADMIN_CHANNEL_CONFIG = PanelNode(
    key="sug_admin_channel",
    label=_label("suggestions/sug_admin_channel"),
    kind="channel_select",
    description=_describe("suggestions/sug_admin_channel"),
    get_values=AdminChannelActions.get_admin_channel_as_list,
    set_values=AdminChannelActions.set_admin_channel_from_list,
    clear_values=AdminChannelActions.clear_admin_channel,
    min_values=1,
    max_values=1,
    permission_feature="suggestions",
    permission_setting="server.admin_channel_id",
    channel_types=[discord.ChannelType.text, discord.ChannelType.news],
)


# ── Guide ────────────────────────────────────────────────────────────────────


# Deliberately carries NO ``required_channel_perms``, unlike the four channel
# leaves above. The guide only ever replies where the bot was just mentioned: the
# member is standing in that channel waiting for the answer, so a reply that does
# not arrive is immediately visible to them and to whoever they ask about it.
# There is nothing a pre-save check could tell an admin that the first mention
# would not, and the cost of guessing the list wrong is refusing a channel that
# works.
GUIDE_CHANNEL_CONFIG = PanelNode(
    key="guide_channel",
    label=_label("guide_settings/guide_channel"),
    kind="channel_select",
    description=_describe("guide_settings/guide_channel"),
    get_values=GuideActions.get_guide_channel_as_list,
    set_values=lambda guild_id, ids: GuideActions.set_guide_channel(guild_id, int(ids[0])),
    clear_values=GuideActions.clear_guide_channel,
    min_values=1,
    max_values=1,
    # The guide answers mentions in a normal text channel, so the picker no
    # longer offers forums, voice, stages and categories. Members type here, so
    # it stays text only (announcement channels are for bot-only posting).
    channel_types=[discord.ChannelType.text],
)

# Drafted, published, recalled and restored on one screen (2026-12-30), drawn on the Guide
# page. The roles its buttons give are judged before it goes live (``published_content.py``).
GUIDE_UPLOAD_CONFIG = publishing_node(
    guide_content(_guide_template_data),
    key="guide_upload",
    label=_label("guide_settings/guide_upload"),
    description=_describe("guide_settings/guide_upload"),
    inline_action=True,
)

# ── Panel Access role list ───────────────────────────────────────────────────

# Built from the shared engine factory (panel_roles_pair) rather than hand-rolled
# get/set/clear helpers. The panel is admin-only, so there is no mod picker.
# The default pre_check gates changes to who has panel access behind
# Manage Server, and the config-seam work lets this leaf reach the structured
# roles.* fields.
#
# `str_ids` stays at its False default deliberately. Codex's storage boundary owns
# the string form: `GuildConfig.to_dict` serializes the role list to strings (matching
# migration m9) and `from_dict` coerces it back to ints, so the in-memory config this
# leaf reads and writes holds INTS. Writing strings here would put strings into the
# cached in-memory config, silently breaking the int comparisons in
# `is_admin_role` / `has_admin_role` until the cache expired.
#
# Who may be picked (never @everyone, never a role an integration manages) is manifest
# feature "panel_access" (a ``grant_access`` role need), checked by the engine's save
# path, so the factory's own delegation validator is retired here, as in TheHost. The
# refusal keeps its "Invalid Selection" title (the engine's ACCESS_ROLE_SAVE_TITLE).
_PANEL_ROLE_NODES = panel_roles_pair(str_ids=False, admin_description=_describe("admin_roles"))
ADMIN_ROLES_CONFIG = dataclasses.replace(
    _PANEL_ROLE_NODES["admin_roles"],
    label=_label("admin_roles"),
    permission_feature="panel_access",
    permission_setting="roles.admin_role_ids",
    value_validator=None,
)


# ── Holiday artwork switch ───────────────────────────────────────────────────
#
# A single setting, so a top-level leaf beside Panel Access Roles (§1.1). The bot's
# pictures have Halloween, Christmas and New Year versions that show on their dates
# (utils/holiday_art.py holds the calendar); Disabled keeps this server on the standard
# pictures all year. Stored at server.holiday_art_enabled, on when never set.
HOLIDAY_ART_CONFIG = PanelNode(
    key="holiday_art",
    label=_label("holiday_art"),
    kind="option_select",
    blurb="Show Halloween, Christmas and New Year pictures on their dates.",
    description=_describe("holiday_art"),
    # The words of every on/off choice (owner ruling 2026-12-25).
    options=[("true", "Enabled"), ("false", "Disabled")],
    get_values=ArtworkActions.get_holiday_art_as_list,
    set_values=ArtworkActions.set_holiday_art_from_list,
    is_customized=_value_diverges(ArtworkActions.get_holiday_art_as_list, "true"),
    min_values=1,
    max_values=1,
)


# ── Drops manager role ───────────────────────────────────────────────────────
#
# A plain single-role setting, so it needs no bespoke flow - the engine's role_leaf
# factory wires it straight onto the config path and gives Clear for free.
#
# No `requires_role_manage`: the bot only checks whether a member holds this role
# (DropsActions.has_drops_management), it never assigns it, so it neither needs
# Manage Roles nor has to outrank it.
#
# NOTE: there are no label-only `_stub()` nodes left. A `kind="menu"` PanelNode with no
# children is a DEAD END in Discord - the engine's _show_menu renders its description and
# a Back button and nothing else - so do not reintroduce one to "reserve" a panel slot.

DROPS_MANAGER_ROLE_CONFIG = role_leaf(
    "drops_manager_role",
    "drops.manager_role_id",
    label=_label("updates_drops/drops_manager_role"),
    description=_describe("updates_drops/drops_manager_role"),
)


# ── "View Status" entries (read-only) ─────────────────────────────────────────
#
# These surface live state the top-level overview does not - full config echo plus
# stats - so each is a real `action` node built from the shared `info_action` factory.
# Every group that has a status view gets one; the formatter lives beside its feature's
# other views and returns a markdown body, and `info_action` wraps it with the header
# and Back button.

async def _render_new_member_status(cog, guild, ctx) -> str:
    overview = await NewMemberActions.get_overview(guild.id)
    return format_new_member_status(overview, guild)


async def _render_drops_status(cog, guild, ctx) -> str:
    overview = await DropsActions.get_overview(guild.id)
    return format_drops_status(overview, guild)


async def _render_wyr_status(cog, guild, ctx) -> str:
    overview = await WYRConfigActions.get_overview(guild.id, guild)
    return format_wyr_status(overview, guild)


async def _render_announcement_status(cog, guild, ctx) -> str:
    overview = await AnnouncementActions.get_overview(guild.id)
    return format_announcement_status(overview, guild)


async def _render_tracker_status(cog, guild, ctx) -> str:
    overview = await TrackerActions.get_overview(guild.id)
    return format_tracker_status(overview, guild)


async def _render_boosters(cog, guild, ctx) -> str:
    settings = await TrackerActions.get_boost_tracker_settings(guild.id)
    stored = await TrackerActions.get_stored_boosters(guild.id)
    events = await TrackerActions.get_recent_boost_events(guild.id, limit=10)
    return format_boosters_display(guild, settings, stored, events)


NM_STATUS_NODE = info_action(
    key="nm_status",
    label=_label("new_members/nm_status"),
    description=_describe("new_members/nm_status"),
    render=_render_new_member_status,
)
DROPS_STATUS_NODE = info_action(
    key="drops_status",
    label=_label("updates_drops/drops_status"),
    description=_describe("updates_drops/drops_status"),
    render=_render_drops_status,
)
WYR_STATUS_NODE = info_action(
    key="wyr_status",
    label=_label("wyr_settings/wyr_status"),
    description=_describe("wyr_settings/wyr_status"),
    render=_render_wyr_status,
)
ANN_STATUS_NODE = info_action(
    key="ann_status",
    label=_label("announcements/ann_status"),
    description=_describe("announcements/ann_status"),
    render=_render_announcement_status,
)
TRACKER_STATUS_NODE = info_action(
    key="tracker_status",
    label=_label("trackers/tracker_status"),
    description=_describe("trackers/tracker_status"),
    render=_render_tracker_status,
)
# Replaces the retired /boosters and /boosthistory commands - boost information is
# admin-panel only now, rather than something any member could pull up in chat.
BOOSTERS_NODE = info_action(
    key="boosters",
    label=_label("trackers/boosters"),
    description=_describe("trackers/boosters"),
    render=_render_boosters,
)


# ── MAIN_PANEL tree (Message 1 dashboard) ────────────────────────────────────
#
# Top-level shape per ADMIN_PANEL_STANDARD.md §1.1: an entry is a MENU when it
# groups two or more settings and a LEAF when it is a single setting. Panel
# Access Roles is a lone `role_select` leaf and therefore sits directly on the
# front screen - the old single-child "Role Configuration" wrapper menu was
# non-compliant and was flattened when the mod picker was removed. Every other
# entry groups several settings, so each stays a menu whose children are the
# subcategory entries (handler dispatch via admin_cog), per §7.
#
# The order of every menu, the front screen's dividers ("── Feature Configurations ──",
# "── Danger Zone ──") and each top-level entry's `category_group` come from the settings
# layout (`storage/settings/layout.py`), applied once at the end of this module.

_EMBED_SETTINGS_GROUP = PanelNode(
    key="embed_settings",
    label=_label("embed_settings"),
    kind="menu",
    # The front screen's line for this entry: the same reminder its page opens with.
    blurb=EMBED_CHANNELS_FIRST,
    description=_describe("embed_settings"),
    # Enable/Disable: read at runtime through ``Features/ce_utilities/embed_switch.py``
    # (owner ruling 2026-12-26: off covers everything). While it is off every ``/embed``
    # command, the Clone Embed right-click command and every later step of a builder or
    # clone picker already open refuse everyone, admins included, and no setting, draft
    # or posted embed is deleted. No guard: with
    # no tier mapped yet, switching it on still lets Manage Server and Panel Access
    # holders use ``/embed create``, so there is nothing it must wait for.
    toggle_get=EmbedConfigActions.get_enabled,
    toggle_set=EmbedConfigActions.set_enabled,
    # Deliberately names no ``permission_feature``: manifest feature "embed" needs
    # nothing from Discord, so naming it would refuse nothing and draw nothing, and
    # would only add the engine's failure notice to Enable when the settings cannot be
    # read (it is let through today). Listed with this reason in
    # test_codex_permission_manifest.py.
    # Everything on one message (2026-12-18): Role Tier Mapping, Description Limits
    # and Feature Access each draw a section on this page (see "Embed Settings
    # sections" above), with the page's buttons kept under its own dropdown.
    # Color Sets (node key ``color_tiers``, kept for audit history) draws a section
    # of its own too (``admin/actions/color_set_nodes.py``).
    inline_pickers=True,
    section_layout=True,
    children={
        "embed_channels": EMBED_CHANNELS_SECTION,
        "role_tiers": ROLE_TIERS_SECTION,
        "description_limits": DESCRIPTION_LIMITS_SECTION,
        "color_tiers": build_color_tiers_node(),
        "feature_access": FEATURE_ACCESS_SECTION,
        "ping_rules": build_ping_rules_node(),
        "never_ping": NEVER_PING_SECTION,
        "ping_channels": PING_CHANNELS_SECTION,
    },
)

_WYR_SETTINGS_GROUP = PanelNode(
    key="wyr_settings",
    label=_label("wyr_settings"),
    kind="menu",
    inline_pickers=True,
    description=_describe("wyr_settings"),
    # Enable/Disable: off stops the daily posts and deletes nothing. Since round E1
    # (2026-12-22, owner rulings) switching it on needs nothing picked (with no channel
    # nothing is posted, Features/daily/WYR.py :1145, and the page says so through the
    # manifest's ``Pending`` note), and its settings are locked while it is off
    # (``permission_lock``, the manifest's ``SettingsLock`` on ``wyr.enabled``).
    toggle_get=WYRConfigActions.get_enabled,
    toggle_set=_set_wyr_enabled,
    # What the bot is missing in the stored WYR Channel, or to hand out the stored ping
    # role, never refuses Enable (the manifest's ``saved_never_blocks``, 2026-12-23): the
    # page says it while WYR is on. Both come from manifest feature "wyr", whose
    # ping-role warning (a role the daily post could not ping) is shown on the page
    # too. Member Suggestions' runtime failures show here as well.
    permission_feature="wyr",
    permission_incident_features=("wyr_submissions",),
    permission_lock="wyr.enabled",
    children={
        "wyr_channel": WYR_CHANNEL_CONFIG,
        "wyr_questions": build_wyr_questions_group(),
        "wyr_ping_role": WYR_PING_ROLE_CONFIG,
        "wyr_subscribe_prompt": WYR_SUBSCRIBE_PROMPT_CONFIG,
        "wyr_schedule": WYR_SCHEDULE_CONFIG,
        "wyr_category": WYR_CATEGORY_CONFIG,
        "wyr_thread": WYR_THREAD_CONFIG,
        "wyr_cleanup": WYR_CLEANUP_CONFIG,
        "wyr_status": WYR_STATUS_NODE,
    },
)

_NEW_MEMBERS_GROUP = PanelNode(
    key="new_members",
    label=_label("new_members"),
    kind="menu",
    inline_pickers=True,
    description=_describe("new_members"),
    # New Members Processing is this menu's Enable / Disable button (round E3, 2026-12-22,
    # owner ruling: a feature's master switch is a real button, as on the WYR
    # menu; it was the General Settings option ``nm_enabled``). It starts several
    # features and is none of them, so it names its manifest switch in
    # ``permission_switch`` (no ``permission_feature``). What a feature it starts lacks
    # because of a saved setting (Auto-Kick if on, the greeting and whitelist while their
    # channel or role is set) never refuses Enable (the manifest's ``saved_never_blocks``,
    # 2026-12-23): this page says it, with the Grant link, once Processing is on. Disable
    # closes the incidents of every feature it switches off.
    toggle_get=NewMemberActions.get_enabled,
    toggle_set=NewMemberActions.set_enabled,
    permission_switch="new_members.enabled",
    # No feature of its own (naming one would add Enable refusals and page notes the
    # parity fixture forbids), but the runtime failures of Auto-Kick and the Whitelist
    # Role show here, each re-checked and closed like a feature page's (2026-12-21). The
    # greeting is a plain send and records nothing.
    permission_incident_features=(
        "new_members_auto_kick", "new_members_whitelist",
    ),
    # Round E1 (2026-12-22, owner rulings): every setting here is locked while New
    # Members Processing is off (the manifest's ``SettingsLock``; General Settings locks
    # the same way). Round E3: a setting that is set can still be cleared, and a
    # sub-switch that is on switched off, while locked ("no dead ends"). No "Still to set
    # up" note (round E2, owner ruling 2026-12-22): an unset Greeting Channel or Whitelist
    # Role is simply off.
    permission_lock="new_members.enabled",
    children={
        "nm_greeting_channel": NM_GREETING_CHANNEL_CONFIG,
        "nm_greeting_builder": NM_GREETING_TEXT_CONFIG,
        "nm_greeting_test": build_greeting_test_node(),
        "nm_settings": NM_SETTINGS_CONFIG,
        "nm_whitelist_role": NM_WHITELIST_ROLE_CONFIG,
        "nm_whitelist_role_name": NM_WHITELIST_ROLE_NAME_CONFIG,
        "nm_whitelist_browse": build_whitelist_browse_node(),
        "nm_status": NM_STATUS_NODE,
    },
)

_TRACKERS_GROUP = PanelNode(
    key="trackers",
    label=_label("trackers"),
    kind="menu",
    description=_describe("trackers"),
    # The Tag Tracker's runtime failures show here (2026-12-21); the Boost Tracker is a
    # plain send and records nothing.
    permission_incident_features=("tag_tracker",),
    children={
        "tag_tracker": build_tag_tracker_node(),
        "boost_tracker": build_boost_tracker_node(),
        "boosters": BOOSTERS_NODE,
        "tracker_status": TRACKER_STATUS_NODE,
    },
)

_UPDATES_DROPS_GROUP = PanelNode(
    key="updates_drops",
    label=_label("updates_drops"),
    kind="menu",
    inline_pickers=True,
    description=_describe("updates_drops"),
    # Round E1 (2026-12-22): every setting here is locked while Updates & Drops is off;
    # the Drops Channel screen holds the switch (its node names ``drops.enabled`` in
    # ``permission_switch``), so it stays reachable and locks its own picker.
    permission_lock="drops.enabled",
    permission_pending=("drops",),
    children={
        "drops_channel": build_drops_channel_node(),
        "drops_schedule": DROPS_SCHEDULE_CONFIG,
        "drops_tracker": build_drops_tracker_node(),
        "drops_manager_role": DROPS_MANAGER_ROLE_CONFIG,
        "drops_status": DROPS_STATUS_NODE,
    },
)

_ANNOUNCEMENTS_GROUP = PanelNode(
    key="announcements",
    label=_label("announcements"),
    kind="menu",
    inline_pickers=True,
    description=_describe("announcements"),
    # No switch of its own: a picked channel is the feature being on, so the page
    # shows a note whenever the bot is missing a permission there (2026-12-17), from
    # manifest feature "announcements". Auto-Delete Threads' runtime failures show
    # here as well.
    permission_feature="announcements",
    permission_incident_features=("announcement_auto_delete",),
    children={
        "ann_channel": ANN_CHANNEL_CONFIG,
        "ann_settings": ANN_SETTINGS_CONFIG,
        "ann_status": ANN_STATUS_NODE,
    },
)

_SUGGESTIONS_GROUP = PanelNode(
    key="suggestions",
    label=_label("suggestions"),
    kind="menu",
    inline_pickers=True,
    description=_describe("suggestions"),
    # As for Announcements: a picked channel is the feature being on.
    permission_feature="suggestions",
    children={
        "sug_channel": SUG_CHANNEL_CONFIG,
        "sug_admin_channel": SUG_ADMIN_CHANNEL_CONFIG,
        "sug_update_status": build_suggestion_update_status_node(),
        "sug_export": build_suggestion_export_node(),
        "sug_status": build_suggestion_status_node(),
    },
)

_GUIDE_SETTINGS_GROUP = PanelNode(
    key="guide_settings",
    label=_label("guide_settings"),
    kind="menu",
    inline_pickers=True,
    description=_describe("guide_settings"),
    # No Enable / Disable and no lock (owner-approved design 2026-12-30): the guide is on
    # while one is published, so Publish and Recall are the switch. Its role buttons' runtime
    # failures show here, as the Info Board's do on its page.
    permission_incident_features=("guide",),
    children={
        "guide_channel": GUIDE_CHANNEL_CONFIG,
        "guide_upload": GUIDE_UPLOAD_CONFIG,
    },
)


# The layout, its publishing and the message in its channel, all on one screen: a published
# board that is posted nowhere is no board, so the two are never set apart.
BOARD_UPLOAD_CONFIG = publishing_node(
    board_content(_board_template_data),
    key="board_builder",
    label=_label("board_settings/board_builder"),
    description=_describe("board_settings/board_builder"),
)

def _platform_role(name: str) -> PanelNode:
    """One Gamertags platform role: read to fill in a member's form, never given."""
    return role_leaf(
        f"gt_{name}_role",
        f"gamertags.{name}_role_id",
        label=_label(f"gamertags/gt_{name}_role"),
        description=_describe(f"gamertags/gt_{name}_role"),
        value_validator=refuse_everyone_role,
    )


_GAMERTAGS_GROUP = PanelNode(
    key="gamertags",
    label=_label("gamertags"),
    kind="menu",
    inline_pickers=True,
    blurb="Members save their gamertags and choose who sees them.",
    description=_describe("gamertags"),
    # Off: all three commands refuse, an open screen refuses on its next press, and every
    # saved gamertag is kept. Needs nothing from Discord, so it names no
    # ``permission_feature``, as Embed Settings does not.
    toggle_get=GamertagActions.get_enabled,
    toggle_set=GamertagActions.set_enabled,
    permission_lock="gamertags.enabled",
    children={node.key: node for node in map(
        _platform_role, ("pc", "xbox", "playstation", "switch"))},
)


_BOARD_GROUP = PanelNode(
    key="board_settings",
    label=_label("board_settings"),
    kind="menu",
    description=_describe("board_settings"),
    # The board's role buttons' runtime failures show here (2026-12-21).
    permission_incident_features=("board",),
    children={
        "board_builder": BOARD_UPLOAD_CONFIG,
        "board_status": build_board_status_node(),
    },
)


MAIN_PANEL = PanelNode(
    key="main",
    label=PANEL_TITLE,
    kind="menu",
    description=PANEL_DESCRIPTION,
    # Written in the layout's order (owner ruling 2026-12-23); `apply_layout` below is
    # what makes it so, at every level.
    children={
        # Main Configurations (per §7 hierarchy) - a single-setting top-level
        # leaf, opened straight from the front-screen select (§1.1).
        "admin_roles": ADMIN_ROLES_CONFIG,
        "holiday_art": HOLIDAY_ART_CONFIG,
        # Feature Configurations
        "new_members": _NEW_MEMBERS_GROUP,
        "guide_settings": _GUIDE_SETTINGS_GROUP,
        "board_settings": _BOARD_GROUP,
        "announcements": _ANNOUNCEMENTS_GROUP,
        "updates_drops": _UPDATES_DROPS_GROUP,
        "suggestions": _SUGGESTIONS_GROUP,
        "gamertags": _GAMERTAGS_GROUP,
        "trackers": _TRACKERS_GROUP,
        "wyr_settings": _WYR_SETTINGS_GROUP,
        "embed_settings": _EMBED_SETTINGS_GROUP,
        # Danger Zone: deletes this server's stored data and puts every setting back
        # to its default (Manage Server only; admin/actions/server_data_nodes.py).
        "delete_server_data": build_delete_server_data_node(),
    },
)

# Order every menu (the Embed Settings sections' leaves included), set the front
# screen's dividers and each entry's group from the settings layout. A mismatch is
# logged and listed here, never raised, so the panel always loads;
# test_settings_layout.py fails while the list is not empty.
LAYOUT_PROBLEMS = apply_layout(MAIN_PANEL, LAYOUT)
