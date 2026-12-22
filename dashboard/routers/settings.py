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
from typing import Any

import pytz
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from dashboard import db
from dashboard._engine.auth.panel_access import has_manage_guild
from dashboard._engine.discord_cache import discord_cache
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
    clear_incidents_after_save,
    enforce_settings,
    required_clear_patch,
    warnings_detail,
)
from dashboard.auth.dependencies import get_current_user
from dashboard.auth.panel_role import require_panel_access
from storage.log import get_logger

_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from storage.permissions import Verdict  # noqa: E402
from storage.settings.config_manager import DEFAULT_CONFIG  # noqa: E402
from storage.settings.permissions import MANIFEST  # noqa: E402
from Features.announcements.thread_name import thread_name_format_error  # noqa: E402

logger = get_logger("dashboard.routers.settings")

router = APIRouter(tags=["settings"])

# Sections the dashboard may mutate. greeting_components is intentionally
# excluded - the builder route owns that field. embed is also excluded
# from the simple settings form (managed via Discord panel for now).
_MUTABLE_SECTIONS: frozenset[str] = frozenset({
    "roles",
    "server",
    "wyr",
    "new_members",
    "announcement",
    "tag_tracker",
    "drops",
    "suggestions",
    "boost",
    "guide",
})

# Subkeys that exist inside a section's stored doc but are NOT managed by
# the settings dashboard. Stripped from GET responses (so the frontend draft
# does not include them) and excluded from PUT allowed-keys (so an honest
# client can never reintroduce them).
_SECTION_EXCLUDED_KEYS: dict[str, frozenset[str]] = {
    # greeting_components is owned by the builder route.
    "new_members": frozenset({"greeting_components"}),
    # tiers is a dead pre-v2-collapse field that nothing reads or writes. Kept in the
    # exclusion list only so a stored doc that still carries it (until migration m12
    # `$unset`s it) cannot be echoed back and re-saved by the dashboard. The comment that
    # used to be here claimed the Discord panel managed it - it never did. The live
    # role-to-tier mapping is `embed.role_tier` (Embed Settings -> Role Tier Mapping),
    # and `embed` is excluded from this form wholesale.
    #
    # mod_role_ids is the retired moderator tier (removed 2026-08-06; admin surfaces
    # are admin-only fleet-wide). Listed here for the same reason as tiers: a stored
    # doc still carrying it until migration m13 `$unset`s it must not be echoed into
    # the client draft, because PUT would then reject the whole roles section as an
    # unknown field and Panel Access Roles could not be saved.
    "roles": frozenset({"tiers", "mod_role_ids"}),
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


# ── Required fields ─────────────────────────────────────────────────────────
#
# A feature that is switched on but missing the channel (or role, or tag) it
# cannot run without saves fine and then silently does nothing. Each rule below
# was checked against the code that runs the feature (2026-11-20):
#
#   wyr.channel_id              Features/daily/WYR.py posts nowhere without it
#   wyr review channel OR role  WYR.py:254 refuses suggestions when BOTH are unset;
#                               either one is enough
#   new_members greeting        joining.py:574 skips the greeting without a channel
#   new_members whitelist role  a picked role, or a stored name that finds an existing
#                               role (the bot never creates one, 2026-12-21); a blank
#                               name finds nothing (B5)
#   drops.channel_id            prime-drops.py:162 posts nothing without it
#
# Announcements deliberately have NO rule: they have no on/off switch, and
# thread_auto_create defaults to True with no channel, which is the feature's
# normal "off" state (announcements.py:41 returns early). A rule there would
# turn every untouched server's Announcements page red (review 2026-11-20).
#   boost.channel_id            boost_tracker.py:355 logs nothing without it
#   tag_tracker role            tag_tracker.py _resolve_tag_settings is inactive
#                               without it (the tag text is no longer needed:
#                               matching is by server id since 2026-11-20)
#
# The settings page shows the same messages in red and keeps Save switched off
# (components/settings/requirements.ts, which must say the same thing). This
# copy is the one that holds when a request does not come from that page.

def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _requirement_errors(section: str, s: dict) -> list[str]:
    """What a switched-on feature in ``s`` (the section as it would be saved) is missing."""
    errors: list[str] = []
    if section == "wyr":
        if s.get("enabled") and _blank(s.get("channel_id")):
            errors.append("Pick a WYR channel, or switch Would You Rather off.")
        if (
            s.get("submissions_enabled")
            and _blank(s.get("submission_review_channel_id"))
            and _blank(s.get("submission_moderator_role_id"))
        ):
            errors.append(
                "Pick a suggestion review channel or a reviewer role, or switch member suggestions off."
            )
    elif section == "new_members":
        if s.get("enabled") and s.get("greeting_enabled") and _blank(s.get("greeting_channel_id")):
            errors.append("Pick a greeting channel, or switch greeting messages off.")
        if (
            s.get("enabled")
            and s.get("whitelist_enabled")
            and _blank(s.get("whitelist_role_id"))
            and _blank(s.get("whitelist_role_name"))
        ):
            # The bot never creates the role (2026-12-21, "Admin picks or creates"): the
            # name only finds a role that already has it, so with neither there is
            # nothing to give. Switching the system on with no role picked is the
            # manifest's own refusal (``Required``), in the panel's words.
            errors.append("Pick a whitelist role, or switch the whitelist system off.")
    elif section == "drops":
        if s.get("enabled") and _blank(s.get("channel_id")):
            errors.append("Pick a drops channel, or switch drops off.")
    elif section == "boost":
        if s.get("enabled") and _blank(s.get("channel_id")):
            errors.append("Pick a boost log channel, or switch the Boost Tracker off.")
    elif section == "tag_tracker":
        # No tag-text rule (2026-11-20): members are matched by this server's id
        # and the bot fills the text in from whoever wears it.
        if s.get("enabled") and _blank(s.get("role_id")):
            errors.append("Pick a tag role, or switch the Tag Tracker off.")
    return errors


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
#   on, staying off or switching off checks nothing. A switch going on while a setting
#   it needs is unset is refused too (the manifest's ``Required``: the Whitelist System
#   needs a Whitelist Role). Clearing that setting while its switch is on switches it off
#   in the same save, with a ``notices`` line (``Required(clear_turns_off=True)``,
#   ``_clear_turns_off``), as the panel's Clear does.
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
    "drops.channel_id": "drops",
    "drops.tracker_channels": "drops",
    "boost.channel_id": "boost_tracker",
    "tag_tracker.role_id": "tag_tracker",
    "roles.admin_role_ids": "panel_access",
}


# Sections whose `timezone` the bot schedules with (the dashboard's region/zone picker).
_TIMEZONE_SECTIONS = frozenset({"wyr", "drops"})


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
    does), and with ``switched`` every switch going on (the manifest's switch list) and
    a switch going on while a setting it needs is unset (the Whitelist System with no
    Whitelist Role). The refusal is the engine's 422 with its detail body
    ``{message, problems, warnings, grant_url}`` (2026-12-21: the status the panel-side
    engine and every other dashboard use; these refusals were 400 before).

    What is judged is the engine's ``setting_checks``: the new id, for Panel Access Roles
    only the ids it ADDS, for the drops tracker channels only the buckets it changes, in
    manifest order."""
    before = _resolved_values(doc)
    after = _resolved_values(doc, payload)
    settings = setting_checks(MANIFEST, SETTING_FEATURES, payload, doc or {}, after)
    return await enforce_settings(MANIFEST, gid, settings=settings, switched=(before, after))


def _clear_turns_off(payload: dict, doc: dict | None) -> list[str]:
    """Switch off, in this same save, every switch whose required setting it clears
    (the manifest's ``Required(clear_turns_off=True)``, read by the dashboard engine's
    ``required_clear_patch``; owner ruling 2026-12-21, "clear it and turn the system
    off"): clearing the Whitelist Role while the Whitelist System is on also saves the
    system off, as the panel's Clear does. The switch is added to ``payload`` (so the
    section checks, the write, the audit entry and the switch-off incident clear all
    see it) and the plain-words notices for the save's answer are returned. Values are
    resolved as ``_refuse_unusable`` resolves them; a section that is not an object is
    left to the section checks to refuse."""
    patch, notices = required_clear_patch(
        MANIFEST, _resolved_values(doc), _resolved_values(doc, payload))
    for path, off in patch.items():
        section, _, key = path.partition(".")
        target = payload.setdefault(section, {})
        if isinstance(target, dict):
            target[key] = off
    return notices


def _clear_blanks_role_name(payload: dict, doc: dict | None) -> None:
    """A save that empties a stored Whitelist Role also blanks the stored Whitelist Role
    Name (2026-12-21, B5), as the panel's Clear does: a blank name finds no role, so the
    bot never finds the cleared role again by its old name and stores its id back. A
    name the same save changes is the admin's own choice and is kept."""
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
    if isinstance(stored, dict):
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
    boost: dict[str, Any] | None = None
    guide: dict[str, Any] | None = None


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
    # A cleared Whitelist Role also switches the Whitelist System off in this save
    # (2026-12-21); the answer's ``notices`` says so.
    notices = _clear_turns_off(payload, doc)
    _clear_blanks_role_name(payload, doc)

    user_data = session.get("user_data") or {}
    actor_id = user_data.get("id") or session.get("user_id")
    actor_name = (
        user_data.get("global_name")
        or user_data.get("username")
        or str(actor_id or "unknown")
    )

    update_set: dict[str, Any] = {}
    audit_entries: list[dict] = []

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

        _coerce_section_ids(section, value)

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

        if section == "announcement" and "thread_name_format" in value:
            format_error = thread_name_format_error(value["thread_name_format"])
            if format_error:
                raise HTTPException(status_code=400, detail=format_error)

        existing = (doc or {}).get(section)
        if not isinstance(existing, dict):
            existing = {}
        defaults = DEFAULT_CONFIG.get(section, {})

        # Judge the section as it would stand after this save, so a patch that
        # carries only some keys is checked against what is already stored.
        missing = _requirement_errors(section, {**defaults, **existing, **value})
        if missing:
            raise HTTPException(status_code=400, detail=" ".join(missing))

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

    if not update_set:
        # Nothing actually changed - return the current config unchanged.
        return {"config": _serialize_config(doc)}

    # What this save writes, before the timestamp joins it, and the document as it was
    # stored: the incidents it closes are read from these (a changed role setting, a
    # switch saved off). A copy, so nothing that changes the stored document later can
    # make a change look like none.
    written = dict(update_set)
    stored_before = copy.deepcopy(doc)
    now = datetime.now(timezone.utc)
    update_set["updated_at"] = now
    update_ops: dict[str, Any] = {"$set": update_set}
    if doc is None:
        update_ops["$setOnInsert"] = {"guild_id": gid, "created_at": now}

    await db.guild_config().update_one(
        {"guild_id": gid},
        update_ops,
        upsert=True,
    )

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
    # switches off (Guide Enabled: every role's record). Never fails the save.
    await clear_incidents_after_save(MANIFEST, gid, before=stored_before, patch=written,
                                     incidents_collection=db.permission_incidents)

    new_doc = await db.guild_config().find_one({"guild_id": gid})
    return {
        "config": _serialize_config(new_doc),
        "permission_warnings": await warnings_detail(gid, verdict),
        # Plain-words notes about anything the save changed on its own (a cleared
        # Whitelist Role switching the Whitelist System off), shown with the confirmation.
        "notices": notices,
    }
