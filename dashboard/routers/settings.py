"""Per-guild settings GET/PUT - reads + writes Settings.GuildConfig.

Mirrors the panel groups defined in admin/settings/panel_configs.py but
exposes them through a single section-keyed JSON endpoint suitable for
the web dashboard. The dashboard is admin-only - there is no mod tier -
so a caller who reaches these routes may edit every mutable section.
"""

from __future__ import annotations

import copy
import os
import sys
from datetime import datetime, timezone
from typing import Any, Iterable

import pytz
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from pymongo.errors import DuplicateKeyError

from dashboard import db
from dashboard._engine.auth.panel_access import has_manage_guild
from dashboard._engine.discord_cache import discord_cache
from dashboard._engine.layout import layout_payload
from dashboard._engine.permission_save import (
    ROLE_NOT_HERE,
    ChannelPick,
    changed_ids,
    permission_values,
    refuse_foreign_channels,
    refuse_foreign_roles,
    require_manage_for_access_change,
    resolve_sections,
    setting_checks,
)
from dashboard._engine.permissions import (
    add_permission_warnings_route,
    add_switch_readiness_route,
    clear_incidents_after_save,
    enforce_settings,
    warnings_detail,
)
from dashboard.auth.dependencies import get_current_user
from dashboard.auth.panel_role import require_panel_access
from dashboard.routers.color_sets import color_sets_answer
from storage.log import get_logger

_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from storage.permissions import Verdict  # noqa: E402
from storage.publishing.model import paths_overlap  # noqa: E402
from storage.settings.config_manager import DEFAULT_CONFIG  # noqa: E402
from storage.settings import color_store  # noqa: E402
from storage.settings.gamertag_rules import EVERYONE_ROLE_REFUSED, ROLE_SETTINGS  # noqa: E402
from storage.settings.embed_rules import (  # noqa: E402
    CHANNEL_LISTS,
    EMBED_CHANNEL_NOT_HERE,
    EMBED_CHANNEL_TYPES,
    EMBED_CHANNEL_WRONG_TYPE,
    PING_CHANNEL_WRONG_TYPE,
    PING_MEMBERS_UNCHECKED,
    PING_MEMBER_NOT_HERE,
    PING_ROLE_NOT_HERE,
    EmbedSaveRefused,
    changed_meanwhile,
    channel_list_view,
    never_ping_view,
    ping_rules_view,
    plan_dashboard_save,
    resolve_embed,
    tiers_emptied_by,
)
from storage.settings.layout import LAYOUT  # noqa: E402
from storage.settings.permissions import MANIFEST  # noqa: E402
from storage.settings.publishing import GREETING, GREETING_KEYS  # noqa: E402
from storage.settings.text_limits import TEXT_LIMITS  # noqa: E402
from Features.announcements.thread_name import thread_name_format_error  # noqa: E402

logger = get_logger("dashboard.routers.settings")

router = APIRouter(tags=["settings"])

# Sections the dashboard may mutate. The greeting's four fields (GREETING_KEYS) are stored in
# new_members but are content, not settings: only the publishing routes write them
# (``routers/builder.py``). embed is editable since round G3a
# (owner ruling 2026-12-23, "the dashboard gets all of the panel's Embed Settings"),
# saved leaf by leaf through storage/settings/embed_rules.py (``_embed_save`` below);
# its Color Sets keys stay out of it: Color Sets have their own draft and Save since
# round G3b (``routers/color_sets.py``).
_MUTABLE_SECTIONS: frozenset[str] = frozenset({
    "roles",
    "server",
    "wyr",
    "new_members",
    "announcement",
    "tag_tracker",
    "drops",
    "suggestions",
    "gamertags",
    "boost",
    "guide",
    "embed",
})

# Subkeys that exist inside a section's stored doc but are NOT managed by
# the settings dashboard. Stripped from GET responses (so the frontend draft
# does not include them) and excluded from PUT allowed-keys (so an honest
# client can never reintroduce them).
_SECTION_EXCLUDED_KEYS: dict[str, frozenset[str]] = {
    # The greeting's published copy, draft, recalled copy and publishing record: written by
    # ``storage.publishing`` alone, and ``_refuse_greeting_writes`` is the backstop below.
    #
    # greeting_enabled / whitelist_enabled are the retired Greeting Messages and
    # Whitelist System switches (round E2, owner ruling 2026-12-22: the greeting and the
    # whitelist run while their channel or role is set). Listed for the same reason as
    # tiers below: a stored doc still carrying them until the round E2 migration
    # `$unset`s them must not be echoed into the client draft, or every New Members save
    # would be refused as an unknown field. A request that sends either is refused 400
    # "Unknown field", as any key outside the section's defaults is.
    "new_members": GREETING_KEYS | {"greeting_enabled", "whitelist_enabled"},
    # The retired Guide switch (2026-12-30, publishing replaced it): a stored leftover, until
    # migration m31 `$unset`s it, must not reach the client draft (see tiers below).
    "guide": frozenset({"enabled"}),
    # tiers is a dead pre-v2-collapse field that nothing reads or writes. Kept in the
    # exclusion list only so a stored doc that still carries it (until migration m12
    # `$unset`s it) cannot be echoed back and re-saved by the dashboard. The comment that
    # used to be here claimed the Discord panel managed it - it never did. The live
    # role-to-tier mapping is `embed.role_tier` (Embed Settings -> Role Tier Mapping).
    #
    # mod_role_ids is the retired moderator tier (removed 2026-08-06; admin surfaces
    # are admin-only fleet-wide). Listed here for the same reason as tiers: a stored
    # doc still carrying it until migration m13 `$unset`s it must not be echoed into
    # the client draft, because PUT would then reject the whole roles section as an
    # unknown field and Panel Access Roles could not be saved.
    "roles": frozenset({"tiers", "mod_role_ids"}),
    # The server default color and the free colors switch belong to Color Sets, which
    # the dashboard saves through its own route with the Color Set collections since
    # round G3b (``routers/color_sets.py``, the answer's top-level ``color_sets``); kept
    # out of ``config.embed`` and refused on a settings save, so the Embed Settings save
    # never carries them.
    "embed": frozenset({"default_color", "free_color_access"}),
}

# ── ID coercion ─────────────────────────────────────────────────────────────
#
# Discord snowflakes exceed JS Number safe range. Stringify on the way out,
# coerce back to int on the way in.

_CHANNEL_ID_FIELDS: dict[str, tuple[str, ...]] = {
    "server": ("admin_channel_id",),
    "wyr": ("channel_id", "submission_review_channel_id"),
    "new_members": ("greeting_channel_id",),
    "announcement": ("channel_id",),
    "drops": ("channel_id",),
    "suggestions": ("channel_id",),
    "boost": ("channel_id",),
    "guide": ("channel_id",),
}

_ROLE_ID_FIELDS: dict[str, tuple[str, ...]] = {
    "wyr": ("ping_role_id", "submission_moderator_role_id"),
    "new_members": ("whitelist_role_id",),
    "drops": ("manager_role_id",),
    "tag_tracker": ("role_id",),
    "gamertags": tuple(ROLE_SETTINGS),
}

_ROLE_ID_LIST_FIELDS: dict[str, tuple[str, ...]] = {
    "roles": ("admin_role_ids",),
}

# The most roles the panel's Panel Access Roles picker holds (its node's max_values,
# the engine panel_roles_pair default). The panel passes every stored id to that
# picker as a default value with no trim, so a longer list saved here would stop the
# panel screen from opening (found 2026-11-21). The page stops at the same number
# (options.ts PANEL_ACCESS_ROLE_MAX); a test pins both to the node.
PANEL_ACCESS_ROLE_MAX = 10


# ── Settings that are not set ───────────────────────────────────────────────
#
# No save is refused for a channel or role still to pick (round E1, 2026-12-22, owner
# ruling "the bot ignores settings that are not set"): a feature switches on needing only
# what is server-wide, does nothing until its setting is set, and the page says so from
# the manifest's ``Pending`` notes; its settings are locked while it is off instead (the
# manifest's ``SettingsLock``, refused by the engine). Greeting Messages and the
# Whitelist have no switch at all since round E2 (owner ruling 2026-12-22): each runs
# while its channel or role is set, so there is no "switched on but missing" state left
# for them either. The server-tag check below stays (a server Discord gives no tag).
#
# Announcements never had a rule: they have no on/off switch, and thread_auto_create
# defaults to True with no channel, which is the feature's normal "off" state
# (announcements.py:41 returns early). A rule there would turn every untouched server's
# Announcements page red (review 2026-11-20).

def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


# ── What the bot needs from Discord: the permission manifest (2026-12-21) ──
#
# The panel refuses a channel the bot cannot use and a role it cannot hand out, and
# re-checks a feature's stored settings when it is switched on; the dashboard asks the
# SAME declaration (storage/settings/permissions.py MANIFEST, through the dashboard
# engine's check_settings and the core's evaluator), so its refusals are the panel's
# words and a need is written once. test_dashboard_enable_permissions.py pins the
# table below, and the manifest's switch list, to the panel's manifest wiring.
#
# - A CHANGED channel or role setting is judged at its manifest setting
#   (SETTING_FEATURES, the core's evaluate_setting: the feature it belongs to is checked
#   as if on, another feature reading it only while that one is on). Panel Access Roles
#   judges only the ids a save ADDS; the drops tracker channels only the buckets it
#   changes. A value left as stored is never judged again.
# - A switch going ON re-checks every feature it starts against what is stored, read
#   from the manifest by the engine (``enforce_settings(switched=...)``, the panel's
#   ``Manifest.switch_check_features``, so one list serves both, 2026-12-21); already
#   on, staying off or switching off checks nothing. (TheCodex declares no ``Required``
#   since round E2, 2026-12-22: the Whitelist System switch that needed one is gone.)
# - A refusal is the engine's 422 detail, titled as the panel titles it (the engine's
#   ``refusal_message``: "Cannot Enable" for a refusal made only of switches going on).
# - A save that went through closes the runtime incidents the manifest says it closes
#   (the engine's ``clear_incidents_after_save``: a changed role setting, a switch saved
#   off).
# - The values are resolved as the panel's PERMISSION_VALUES resolves them
#   (admin/settings/bindings.py): each section's defaults filled in, switches as bools.
# - Bot-ability checks fail OPEN when Discord cannot be read; a role the bot hands out
#   or one that grants panel access fails CLOSED (the core's rule, owner ruling,
#   design note "Permission System Design" section 5).

#: A channel or role setting -> the manifest feature it belongs to (the panel picker's
#: permission_feature).
SETTING_FEATURES: dict[str, str] = {
    "wyr.channel_id": "wyr",
    "wyr.ping_role_id": "wyr",
    "wyr.submission_review_channel_id": "wyr_submissions",
    "new_members.greeting_channel_id": "new_members_greeting",
    "new_members.whitelist_role_id": "new_members_whitelist",
    "announcement.channel_id": "announcements",
    "suggestions.channel_id": "suggestions",
    # The staff copy of each new suggestion (round G2, 2026-12-23: the panel's Admin
    # Channel picker has the same need).
    "server.admin_channel_id": "suggestions",
    "drops.channel_id": "drops",
    "drops.tracker_channels": "drops",
    "boost.channel_id": "boost_tracker",
    "tag_tracker.role_id": "tag_tracker",
    "roles.admin_role_ids": "panel_access",
}


# Sections whose `timezone` the bot schedules with (the dashboard's region/zone picker).
_TIMEZONE_SECTIONS = frozenset({"wyr", "drops"})


# ── Text lengths and on/off values (round G2b, 2026-12-23) ─────────────────
#
# The panel's text forms stop a value longer than the setting's limit
# (storage/settings/text_limits.py, read by both sides); the page's fields carry the
# same maxLength, and this refuses a longer one sent past them. An on/off setting (one
# whose default is a bool) takes only true or false: anything else would reach the bot
# as a truthy or falsy stand-in. Both are checked on change only, as the time zone is,
# so a value already stored never blocks an unrelated save (and an unchanged value is
# never written anyway).

def setting_name(setting: str) -> str:
    """The name the page shows for a stored setting, from the layout: the feature, then
    the field ("WYR Settings > Thread Name Format (Polls)"); a switch is its entry's
    "Enabled". A setting the layout does not claim is named by its key."""
    entries = LAYOUT.claims().get(setting)
    if not entries:
        return setting
    entry = entries[0]
    node = LAYOUT.find(entry)
    feature = LAYOUT.find(entry.split("/")[0]).label
    if node.switch == setting:
        names = [feature] if entry.count("/") == 0 else [feature, node.label]
        return " > ".join(names + ["Enabled"])
    field = next((p.label for p in node.parts if p.path == setting and p.label), "") or node.label
    return feature if field == feature else f"{feature} > {field}"


#: Whole-number settings and the range each may hold, as the page and panel offer them.
#: An hour of 99 would stop that server's daily post.
_NUMBER_RANGES = {
    "drops.post_hour": (0, 23), "drops.post_minute": (0, 59),
    "wyr.post_hour": (0, 23), "wyr.post_minute": (0, 59),
    "new_members.account_age_requirement_days": (0, 3650),
}


def _refuse_bad_values(section: str, value: dict, existing: dict, defaults: dict) -> None:
    """400 for a changed on/off setting sent as anything but true or false, and for a
    changed text longer than its limit, naming the field as the page does."""
    for key, new in value.items():
        old = existing.get(key, defaults.get(key))
        if new == old and type(new) is type(old):
            continue
        setting = f"{section}.{key}"
        if isinstance(defaults.get(key), bool) and not isinstance(new, bool):
            raise HTTPException(
                status_code=400,
                detail=f"{setting_name(setting)} can only be switched on or off.",
            )
        low_high = _NUMBER_RANGES.get(setting)
        if low_high is not None and (
            isinstance(new, bool) or not isinstance(new, int) or not low_high[0] <= new <= low_high[1]
        ):
            raise HTTPException(
                status_code=400,
                detail=f"{setting_name(setting)} must be a whole number from "
                       f"{low_high[0]} to {low_high[1]}.",
            )
        limit = TEXT_LIMITS.get(setting)
        # A text setting takes text. None is left alone (an older Clear stored it and
        # every reader treats it as blank); a list, number or object would reach the
        # bot's formatting code as something it cannot format.
        if limit is not None and new is not None and not isinstance(new, str):
            raise HTTPException(
                status_code=400,
                detail=f"{setting_name(setting)} must be text.",
            )
        if limit is not None and isinstance(new, str) and len(new) > limit:
            raise HTTPException(
                status_code=400,
                detail=f"{setting_name(setting)} can be at most {limit} characters, the same "
                       f"as in the Discord admin panel (this one has {len(new)}). Shorten "
                       f"it, then save again.",
            )


async def _refuse_foreign_ids(gid: str, section: str, value: dict, existing: dict) -> None:
    """The dashboard's own id checks, in plain text, first and alone (400): a changed
    channel or an added role that is not in this server, or a list that cannot be read
    (FAIL CLOSED, a security boundary). The permission core skips a missing id by
    design, so these stay in front of it. The checks are the dashboard engine's
    (``permission_save``, round D2a); the field tables are codex's.

    Channels (security review 2026-11-20): the bot resolves several of these ids with
    the global ``bot.get_channel``, so an admin of one server could otherwise point a
    setting at another server's channel and have the bot post there. Every changed
    channel field, and each drops tracker bucket the save changes.

    Roles (2026-12-19), every role field: until then only the roles the bot hands out
    were looked up, and that lookup let the save through when Discord did not answer; the
    question reviewer role, the drops manager role and the Panel Access roles were stored
    as sent. A role id grants something here (reviewing, managing, the admin panel
    itself), so it is held to the same rule as a channel. A role already stored is not
    judged again, so a save that leaves a deleted role in place still goes through."""
    channels = changed_ids(
        value, existing, scalars=_CHANNEL_ID_FIELDS.get(section, ()),
        buckets=("tracker_channels",) if section == "drops" else (),
    )
    await refuse_foreign_channels(gid, [ChannelPick(cid) for cid in channels],
                                  status_code=400, each_once=True)
    roles = changed_ids(
        value, existing, scalars=_ROLE_ID_FIELDS.get(section, ()),
        lists=_ROLE_ID_LIST_FIELDS.get(section, ()),
    )
    await refuse_foreign_roles(gid, [(roles, ROLE_NOT_HERE)], status_code=400)


# ── The permission check of one save ────────────────────────────────────────


def _resolved_values(doc: dict | None, payload: dict | None = None) -> dict:
    """The manifest's settings and switch paths (dotted path -> value), as
    admin/settings/bindings.PERMISSION_VALUES gives them to the panel: each section's
    defaults, then what is stored, then (for the state after the save) what ``payload``
    sends; a switch as a bool, anything else as resolved (the dashboard engine's
    ``resolve_sections`` / ``permission_values``)."""
    sections = resolve_sections(MANIFEST, doc or {}, payload, defaults=DEFAULT_CONFIG)
    return permission_values(MANIFEST, sections)


async def _refuse_unusable(gid: str, payload: dict, doc: dict | None) -> Verdict:
    """Refuse what the panel would refuse about the channels and roles this save changes
    and the features it switches on, every problem of the save in ONE answer (each text
    once, with one Grant permissions link for what is missing server-wide), over one
    Discord read. Returns the verdict when nothing is refused, for its warnings (an
    unpingable WYR ping role).

    One engine call (``enforce_settings``): the changed picker settings
    (SETTING_FEATURES, the core's ``evaluate_setting``; the Announcement Channel says
    Auto-Delete Threads' Manage Threads in the manifest need's own words, as the panel
    does), with ``switched`` every switch going on (the manifest's switch list) and every
    locked setting changed while its feature stays off. The refusal is the engine's 422
    with its detail body
    ``{message, problems, warnings, grant_url}`` (2026-12-21: the status the panel-side
    engine and every other dashboard use; these refusals were 400 before).

    What is judged is the engine's ``setting_checks``: the new id, for Panel Access Roles
    only the ids it ADDS, for the drops tracker channels only the buckets it changes, in
    manifest order."""
    before = _resolved_values(doc)
    after = _resolved_values(doc, payload)
    settings = setting_checks(MANIFEST, SETTING_FEATURES, payload, doc or {}, after)
    return await enforce_settings(MANIFEST, gid, settings=settings, switched=(before, after))


def _clear_blanks_role_name(payload: dict, doc: dict | None) -> None:
    """A save that empties a stored Whitelist Role also blanks the stored Whitelist Role
    Name (2026-12-21, B5), as the panel's Clear does: a blank name finds no role, so the
    bot never finds the cleared role again by its old name and stores its id back, and
    (round E2, 2026-12-22) the whitelist, which runs while a role id or a name is set,
    stops. A name the same save changes is the admin's own choice and is kept."""
    value = payload.get("new_members")
    if not isinstance(value, dict) or "whitelist_role_id" not in value:
        return
    stored = (doc or {}).get("new_members")
    stored = stored if isinstance(stored, dict) else {}
    if not _blank(value.get("whitelist_role_id")) or _blank(stored.get("whitelist_role_id")):
        return
    defaults = DEFAULT_CONFIG.get("new_members", {})
    stored_name = stored.get("whitelist_role_name", defaults.get("whitelist_role_name"))
    if "whitelist_role_name" in value and value["whitelist_role_name"] != stored_name:
        return
    value["whitelist_role_name"] = ""


def _stringify_id(v: Any) -> Any:
    return str(v) if isinstance(v, int) else v


def _coerce_id(v: Any) -> Any:
    if v is None or isinstance(v, int):
        return v
    if isinstance(v, str) and v.lstrip("-").isdigit():
        try:
            return int(v)
        except ValueError:
            return v
    return v


def _serialize_section(section: str, value: dict) -> dict:
    """Stringify snowflake IDs inside one section."""
    out = dict(value)
    for k in _CHANNEL_ID_FIELDS.get(section, ()):
        if out.get(k) is not None:
            out[k] = _stringify_id(out[k])
    for k in _ROLE_ID_FIELDS.get(section, ()):
        if out.get(k) is not None:
            out[k] = _stringify_id(out[k])
    for k in _ROLE_ID_LIST_FIELDS.get(section, ()):
        if isinstance(out.get(k), list):
            out[k] = [_stringify_id(v) for v in out[k]]
    # drops.tracker_channels is a dict of name -> snowflake
    if section == "drops" and isinstance(out.get("tracker_channels"), dict):
        out["tracker_channels"] = {
            k: _stringify_id(v) if v is not None else None
            for k, v in out["tracker_channels"].items()
        }
    return out


def _coerce_section_ids(section: str, value: dict) -> None:
    for k in _CHANNEL_ID_FIELDS.get(section, ()):
        if k in value:
            value[k] = _coerce_id(value[k])
    for k in _ROLE_ID_FIELDS.get(section, ()):
        if k in value:
            value[k] = _coerce_id(value[k])
    for k in _ROLE_ID_LIST_FIELDS.get(section, ()):
        if k in value and isinstance(value[k], list):
            # The permission role list persists as STRINGS (migration m9), unlike the
            # scalar channel/role fields above which the config still stores as ints.
            value[k] = [str(v) for v in value[k] if v is not None]
    if section == "drops" and isinstance(value.get("tracker_channels"), dict):
        value["tracker_channels"] = {
            k: _coerce_id(v) for k, v in value["tracker_channels"].items()
        }


def _section_from_doc(section: str, doc: dict | None) -> dict:
    """Merge stored section over the default so the response is always complete."""
    default = dict(DEFAULT_CONFIG.get(section, {}))
    stored = (doc or {}).get(section) if doc else None
    if section == "embed":
        # As the bot reads it (GuildConfig.from_dict): Embed creation never switched
        # on or off by hand is on exactly while a tier holds a role.
        merged = resolve_embed(stored)
        # As the page edits them: what cannot be read is marked, never left out.
        for key in CHANNEL_LISTS:
            merged[key] = channel_list_view(merged[key])
        merged["ping_rules"] = ping_rules_view(merged["ping_rules"])
        merged["never_ping"] = never_ping_view(merged["never_ping"])
    elif isinstance(stored, dict):
        merged = {**default, **stored}
    else:
        merged = default
    for k in _SECTION_EXCLUDED_KEYS.get(section, ()):
        merged.pop(k, None)
    return merged


def _serialize_config(doc: dict | None) -> dict:
    """Return a JSON-safe view of every mutable section."""
    out: dict[str, Any] = {}
    for section in _MUTABLE_SECTIONS:
        out[section] = _serialize_section(section, _section_from_doc(section, doc))
    out["setup_complete"] = bool((doc or {}).get("setup_complete", False))
    return out


def _serialize_defaults() -> dict:
    out: dict[str, Any] = {}
    for section in _MUTABLE_SECTIONS:
        out[section] = _serialize_section(section, dict(DEFAULT_CONFIG.get(section, {})))
    for k in _SECTION_EXCLUDED_KEYS["embed"]:
        out["embed"].pop(k, None)
    return out


# ── Pydantic body ───────────────────────────────────────────────────────────


class SettingsPatch(BaseModel):
    roles: dict[str, Any] | None = None
    server: dict[str, Any] | None = None
    wyr: dict[str, Any] | None = None
    new_members: dict[str, Any] | None = None
    announcement: dict[str, Any] | None = None
    tag_tracker: dict[str, Any] | None = None
    drops: dict[str, Any] | None = None
    suggestions: dict[str, Any] | None = None
    gamertags: dict[str, Any] | None = None
    boost: dict[str, Any] | None = None
    guide: dict[str, Any] | None = None
    embed: dict[str, Any] | None = None


# ── Embed Settings (round G3a, 2026-12-23) ─────────────────────────────────
#
# The role-to-tier map, the description limits and the feature access are maps, so the
# section is not saved key by key like the others: ``storage/settings/embed_rules.py``
# ``plan_dashboard_save`` turns what the page sends into one write per stored leaf that
# changes (a role's tier list, a tier's limit, a feature's tiers; ``$unset`` when one is
# cleared, as the panel's Clear removes it), refusing in the panel's words what the panel
# refuses, and switches Embed creation on when the save gives a tier its first role, as
# the panel's first tier save does. A role the save adds to the map must be one of this
# server's (failing closed, as every other role field), and so must a channel the save adds
# to Embed Channels or Ping Channels, and a role or member it adds to Ping Rules or Never
# Ping (a member Discord could not be asked about is refused too, saying that). A save that takes a tier's last
# role while its limit, a feature or a color set still uses it after the save is refused
# "Tier Still In Use" (owner ruling 2026-12-24); the color sets are read for that save only
# (``_tier_color_sets``), and one that cannot read them is refused. The bot reads the result through
# the guild config's change watcher (no cache of its own: EmbedConfigLoader reads the
# config on each use).


async def _tier_color_sets(gid: str) -> dict[str, list[str]] | None:
    """The names of the color sets given to each tier (``{tier: [names]}``, the sets by
    name, as the panel lists them), read fresh for a save that takes a tier's last role (owner ruling
    2026-12-24: a tier still in use cannot lose its last role); None when they could not
    be read, which the planner refuses (failing closed). An assignment whose set no longer
    exists gives nothing and is left out (``color_store.tier_color_set_names``, which the
    panel's Clear reads too)."""
    try:
        return await color_store.tier_color_set_names(
            db.color_sets(), db.color_set_assignments(), gid)
    except Exception:
        logger.warning("Color Sets could not be read for an Embed Settings save in guild %s",
                       gid, exc_info=True)
        return None


async def _embed_save(gid: str, value: dict, stored: Any):
    """The writes, audit entries and notices of one save of ``embed``; raises the 400s."""
    # The color sets are read only for a save that takes a tier's last role.
    tier_color_sets = await _tier_color_sets(gid) if tiers_emptied_by(value, stored) else {}
    try:
        plan = plan_dashboard_save(value, stored, tier_color_sets=tier_color_sets, guild_id=gid)
    except EmbedSaveRefused as refused:
        raise HTTPException(status_code=400, detail=str(refused))
    await refuse_foreign_roles(gid, [(plan.added_roles, ROLE_NOT_HERE),
                                     (plan.added_ping_roles, PING_ROLE_NOT_HERE)], status_code=400)
    await refuse_foreign_channels(gid, [
        ChannelPick(channel_id, not_here=EMBED_CHANNEL_NOT_HERE, types=EMBED_CHANNEL_TYPES,
                    wrong_type=wrong_type)
        for added, wrong_type in ((plan.added_channels, EMBED_CHANNEL_WRONG_TYPE),
                                  (plan.added_ping_channels, PING_CHANNEL_WRONG_TYPE))
        for channel_id in added
    ], status_code=400, each_once=True)
    if plan.added_ping_members:
        _found, gone, unknown = await discord_cache.find_members(gid, plan.added_ping_members)
        if gone or unknown:
            raise HTTPException(
                status_code=400, detail=PING_MEMBER_NOT_HERE if gone else PING_MEMBERS_UNCHECKED)
    if plan.auto_enabled:
        # So the permission check below judges the switch as it will be stored.
        value["enabled"] = True
    return plan


# ── Routes ──────────────────────────────────────────────────────────────────


# ── Server tags ────────────────────────────────────────────────────────────
#
# Whether Discord lets a server have a tag is the GUILD_TAGS server feature (a
# boost perk; checked against a live pull of the community server 2026-11-20).
# The tag's TEXT is not on the server object for a bot, so the bot learns it from
# members wearing it and stores it in tag_tracker.server_tag; the dashboard only
# shows it and never writes it.
_GUILD_TAGS_FEATURE = "GUILD_TAGS"

NO_SERVER_TAGS = (
    "This server cannot have a server tag yet. Server tags are a boost perk: once "
    "Discord unlocks them for this server, set your tag in Server Settings and then "
    "switch the Tag Tracker on."
)


async def _tag_tracker_available(gid: str) -> bool | None:
    """True / False from the server's features, None when they could not be read."""
    features = await discord_cache.guild_features(gid)
    if features is None:
        return None
    return _GUILD_TAGS_FEATURE in features


def settings_layout() -> dict:
    """The settings layout as this page draws it (round G1b, 2026-12-23, owner rulings: the
    panel and the dashboard list the same settings in the same order with the panel's
    names, declared once in ``storage/settings/layout.py``): the dashboard's entries, the
    dividers, and the manifest lock each value sits under."""
    return layout_payload(LAYOUT, MANIFEST)


async def _embed_channel_choices(gid: str) -> list[dict]:
    """What Embed Channels can list: more kinds of channel than the page's other pickers
    offer (voice chats and forums too). [] when the channels could not be read, so that
    never keeps the rest of the page from loading."""
    try:
        return await discord_cache.guild_channels(gid, types=EMBED_CHANNEL_TYPES)
    except Exception:
        logger.warning("The channels for Embed Channels could not be read in guild %s", gid,
                       exc_info=True)
        return []


async def _ping_role_choices(gid: str) -> list[dict]:
    """Every role Ping Rules and Never Ping can name, the ones other apps manage included:
    they are named there, not handed out. [] when they could not be read, as above."""
    try:
        return await discord_cache.guild_roles_all(gid)
    except Exception:
        logger.warning("The roles for Ping Rules could not be read in guild %s", gid, exc_info=True)
        return []


@router.get("/guilds/{guild_id}/settings")
async def get_settings(guild_id: str, session: dict = Depends(get_current_user)):
    role = await require_panel_access(session, guild_id)
    gid = str(int(guild_id))
    doc = await db.guild_config().find_one({"guild_id": gid})
    return {
        "config": _serialize_config(doc),
        "defaults": _serialize_defaults(),
        "panel_role": role,
        "tag_tracker_available": await _tag_tracker_available(gid),
        "layout": settings_layout(),
        # Color Sets (round G3b): the default color, Free colors and the sets, beside the
        # config, saved through their own route; None when they could not be read.
        "color_sets": await color_sets_answer(gid),
        "embed_channel_choices": await _embed_channel_choices(gid),
        "ping_role_choices": await _ping_role_choices(gid),
    }


async def _stored_permission_values(gid: str) -> dict:
    """The server's manifest values as stored, for the warnings route."""
    return _resolved_values(await db.guild_config().find_one({"guild_id": gid}))


# GET /guilds/{guild_id}/permission-warnings?features= (the dashboard engine's route, round
# D2a): what the bot will do less well in the features named that are ON, such as an
# unpingable WYR ping role, as the panel's warnings show it. Read gate (cached panel
# access), like the settings read.
get_permission_warnings = add_permission_warnings_route(
    router,
    manifest_getter=lambda: MANIFEST,
    values_for=lambda gid: _stored_permission_values(gid),
    current_user=get_current_user,
    read_gate=lambda session, guild_id: require_panel_access(session, guild_id),
    parse_guild_id=lambda guild_id: str(int(guild_id)),
)

# GET /guilds/{guild_id}/switch-readiness (the dashboard engine's route, round E1,
# 2026-12-22): whether the bot could honour each switch of the manifest NOW, judged before
# anyone presses it, so the settings page greys out a switch it cannot honour with the
# missing permissions and the Grant permissions link beside it. Read gate, as above.
get_switch_readiness = add_switch_readiness_route(
    router,
    manifest_getter=lambda: MANIFEST,
    values_for=lambda gid: _stored_permission_values(gid),
    current_user=get_current_user,
    read_gate=lambda session, guild_id: require_panel_access(session, guild_id),
    parse_guild_id=lambda guild_id: str(int(guild_id)),
)


def _refuse_greeting_writes(paths: Iterable[str]) -> None:
    """400 when a save would set or unset one of the greeting's fields, or the whole
    ``new_members`` section they are stored in, as the panel's ``config_set`` refuses."""
    if any(paths_overlap(path, own) for path in paths for own in GREETING.paths):
        raise HTTPException(
            status_code=400,
            detail="The greeting is not saved with the settings. Use the Greeting Message Builder.")


@router.put("/guilds/{guild_id}/settings")
async def update_settings(
    guild_id: str,
    patch: SettingsPatch,
    session: dict = Depends(get_current_user),
):
    # A save asks Discord now, not the cached answer: access that was taken away
    # is gone for the very next save (owner ruling 2026-12-19).
    await require_panel_access(session, guild_id, fresh=True)
    # Both the config and the audit log are string-keyed (migrations m4 / m8).
    gid = str(int(guild_id))
    doc = await db.guild_config().find_one({"guild_id": gid})

    payload = patch.model_dump(exclude_none=True)
    if not payload:
        raise HTTPException(status_code=400, detail="No section in patch")
    _clear_blanks_role_name(payload, doc)

    user_data = session.get("user_data") or {}
    actor_id = user_data.get("id") or session.get("user_id")
    actor_name = (
        user_data.get("global_name")
        or user_data.get("username")
        or str(actor_id or "unknown")
    )

    update_set: dict[str, Any] = {}
    # Stored leaves a save removes (Embed Settings: a role left with no tier, a cleared
    # tier limit or feature access, as the panel's Clear removes them).
    update_unset: list[str] = []
    audit_entries: list[dict] = []
    # Lines for the page after a save that went through (the panel's followups): Embed
    # creation switched on by a first tier save. (A tier chosen with no roles is refused
    # since 2026-12-24, owner ruling, so it is no longer a notice.)
    notices: list[dict] = []
    # What must still be stored when this is written (the settings of Embed Settings that are
    # saved whole: the two channel lists, Ping Rules and Never Ping).
    expect: dict[str, Any] = {}

    for section, value in payload.items():
        if section not in _MUTABLE_SECTIONS:
            raise HTTPException(status_code=400, detail=f"Section '{section}' is not editable")
        if not isinstance(value, dict):
            raise HTTPException(status_code=400, detail=f"Section '{section}' must be an object")

        allowed_keys = set(DEFAULT_CONFIG.get(section, {}).keys())
        allowed_keys -= _SECTION_EXCLUDED_KEYS.get(section, frozenset())
        for k in value:
            if k not in allowed_keys:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown field '{section}.{k}'",
                )

        stored_section = (doc or {}).get(section)
        _refuse_bad_values(section, value,
                           stored_section if isinstance(stored_section, dict) else {},
                           DEFAULT_CONFIG.get(section, {}))

        _coerce_section_ids(section, value)

        if section == "embed":
            plan = await _embed_save(gid, value, (doc or {}).get("embed", {}))
            update_set.update(plan.sets)
            update_unset.extend(plan.unsets)
            # With no document yet, none of them may have been saved meanwhile.
            expect.update(plan.expect if doc is not None
                          else {path: {"$exists": False} for path in plan.expect})
            audit_entries.extend(
                {"section": "embed", "key": key, "old_value": old, "new_value": new,
                 "action": "set"}
                for key, old, new in plan.audit
            )
            notices.extend({"tone": tone, "text": text} for tone, text in plan.notices)
            continue

        # Changing who has panel access needs Manage Server itself, as the panel's
        # Roles with access node does (engine manage_guild_pre_check): otherwise a
        # Panel Access Role holder could hand that access to anyone (2026-12-20). The
        # set of ids is compared, so a re-save in another order or id type passes; the
        # dashboard engine's check (round D2a), asking this module's has_manage_guild.
        if section == "roles":
            await require_manage_for_access_change(
                session, gid, value, (doc or {}).get("roles"), has_manage=has_manage_guild)

        if section == "tag_tracker":
            # The tag text is the bot's to fill in; an echoed copy is ignored.
            value.pop("server_tag", None)
            was_on = bool(((doc or {}).get("tag_tracker") or {}).get("enabled", False))
            if value.get("enabled") and not was_on and await _tag_tracker_available(gid) is False:
                raise HTTPException(status_code=400, detail=NO_SERVER_TAGS)

        if section == "gamertags" and any(
                value.get(name) is not None and str(value[name]) == gid for name in ROLE_SETTINGS):
            # The @everyone role has the server's own id. In the panel's words.
            raise HTTPException(status_code=400, detail=EVERYONE_ROLE_REFUSED)

        if section == "announcement" and "thread_name_format" in value:
            format_error = thread_name_format_error(value["thread_name_format"])
            if format_error:
                raise HTTPException(status_code=400, detail=format_error)

        existing = (doc or {}).get(section)
        if not isinstance(existing, dict):
            existing = {}
        defaults = DEFAULT_CONFIG.get(section, {})

        # WYR.py:800 and prime-drops.py:207 hand this straight to pytz; an unknown
        # name stops that guild's daily post (WYR raises, drops skips). Checked
        # on change only, so a stored older name never blocks an unrelated save.
        if (
            section in _TIMEZONE_SECTIONS
            and "timezone" in value
            and value["timezone"] != existing.get("timezone", defaults.get("timezone"))
            and value["timezone"] not in pytz.all_timezones_set
        ):
            raise HTTPException(
                status_code=400,
                detail="That timezone is not one TheCodex knows. Pick a region and a zone from the lists.",
            )

        # A list may always shrink, and one already over the cap may be saved back
        # unchanged, so an unrelated save never fails and the way back stays open.
        if section == "roles" and "admin_role_ids" in value:
            wanted = value["admin_role_ids"] or []
            stored = existing.get("admin_role_ids") or []
            if len(wanted) > PANEL_ACCESS_ROLE_MAX and len(wanted) > len(stored):
                raise HTTPException(
                    status_code=400,
                    detail=f"Roles with access can hold at most {PANEL_ACCESS_ROLE_MAX} roles, the "
                           f"same as in the Discord admin panel. Remove some, then save again.",
                )

        await _refuse_foreign_ids(gid, section, value, existing)

        # Surgical dotted $set of only the leaf keys that actually change, so a
        # concurrent edit to a different key in the same section isn't clobbered
        # by a whole-section overwrite.
        for leaf_key, new_val in value.items():
            old_val = existing.get(leaf_key, defaults.get(leaf_key))
            if old_val != new_val:
                update_set[f"{section}.{leaf_key}"] = new_val
                audit_entries.append({
                    "section": section,
                    "key": f"{section}.{leaf_key}",
                    "old_value": old_val,
                    "new_value": new_val,
                    "action": "set",
                })

    # Every section passed its own checks: now what the bot cannot do with this save,
    # every problem of every section in one answer (the permission manifest).
    verdict = await _refuse_unusable(gid, payload, doc)

    if not update_set and not update_unset:
        # Nothing actually changed - return the current config unchanged.
        return {"config": _serialize_config(doc)}

    _refuse_greeting_writes([*update_set, *update_unset])

    # What this save writes, before the timestamp joins it, and the document as it was
    # stored: the incidents it closes are read from these (a changed role setting, a
    # switch saved off). A copy, so nothing that changes the stored document later can
    # make a change look like none.
    written = dict(update_set)
    stored_before = copy.deepcopy(doc)
    now = datetime.now(timezone.utc)
    update_set["updated_at"] = now
    update_ops: dict[str, Any] = {"$set": update_set}
    if update_unset:
        update_ops["$unset"] = {path: "" for path in update_unset}
    if doc is None:
        update_ops["$setOnInsert"] = {"guild_id": gid, "created_at": now}

    try:
        result = await db.guild_config().update_one(
            {"guild_id": gid, **expect},
            update_ops,
            upsert=doc is None or not expect,
        )
        landed = not expect or bool(result.matched_count or result.upserted_id is not None)
    except DuplicateKeyError:
        if not expect:
            raise
        landed = False  # the server's first settings were saved meanwhile, with one of these
    if not landed:
        # Somebody changed one of them between the read above and this write.
        raise HTTPException(status_code=409, detail=changed_meanwhile(expect))

    if audit_entries and actor_id is not None:
        try:
            audit_docs = [
                {
                    "guild_id": gid,
                    "actor_id": str(actor_id),
                    "actor_name": str(actor_name)[:128],
                    "source": "dashboard",
                    "section": e["section"],
                    "key": e["key"],
                    "old_value": e["old_value"],
                    "new_value": e["new_value"],
                    "action": e["action"],
                    "created_at": now,
                }
                for e in audit_entries
            ]
            await db.audit_log().insert_many(audit_docs)
        except Exception:
            logger.warning("Audit log write failed for guild %s", gid, exc_info=True)

    # The runtime incidents this save closes (2026-12-21, the engine's rule, as the
    # panel's after-save): a CHANGED WYR Ping Role, Whitelist Role or Tag Tracker role
    # closes its features' incidents; a manifest switch saved OFF closes every feature it
    # switches off. (A guide role button's close when the guide is published, recalled, restored
    # or cleared: ``routers/builder.py``.) Never fails the save.
    await clear_incidents_after_save(MANIFEST, gid, before=stored_before, patch=written,
                                     incidents_collection=db.permission_incidents)

    new_doc = await db.guild_config().find_one({"guild_id": gid})
    answer = {
        "config": _serialize_config(new_doc),
        "permission_warnings": await warnings_detail(gid, verdict),
    }
    if notices:
        answer["notices"] = notices
    return answer
