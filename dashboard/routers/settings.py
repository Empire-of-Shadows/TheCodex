"""Per-guild settings GET/PUT - reads + writes Settings.GuildConfig.

Mirrors the panel groups defined in admin/settings/panel_configs.py but
exposes them through a single section-keyed JSON endpoint suitable for
the web dashboard. The dashboard is admin-only - there is no mod tier -
so a caller who reaches these routes may edit every mutable section.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from typing import Any

import pytz
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from dashboard import db
from dashboard._engine.auth.panel_access import has_manage_guild
from dashboard._engine.discord_cache import discord_cache, permission_label
from dashboard._engine.permissions import (
    PROBLEM_MESSAGE,
    check_feature,
    check_settings,
    dashboard_facts,
    detail_for,
)
from dashboard.auth.dependencies import get_current_user
from dashboard.auth.panel_role import require_panel_access
from storage.log import get_logger

_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from storage.permissions import Problem, Verdict, evaluate, has, read_ids  # noqa: E402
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
#   new_members starter role    joining.py:455 needs a role or a name to create one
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
            errors.append(
                "Pick a whitelist role or type a name for one, or switch the whitelist system off."
            )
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
# words and a need is written once. test_dashboard_enable_permissions.py pins both
# tables below to the panel's manifest wiring.
#
# - A CHANGED channel or role setting is judged at its manifest setting
#   (SETTING_FEATURES, the core's evaluate_setting: the feature it belongs to is checked
#   as if on, another feature reading it only while that one is on). Panel Access Roles
#   judges only the ids a save ADDS; the drops tracker channels only the buckets it
#   changes. A value left as stored is never judged again.
# - A switch going ON re-checks its feature against what is stored (SWITCH_FEATURES,
#   evaluate_switch_on); already on, staying off or switching off checks nothing.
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

#: A switch -> the manifest features switching it on re-checks (the panel's Enable
#: buttons and _switch_on_check options). New Members Processing re-checks each of its
#: three sub-features that is on. Thread Auto-Create re-checks Announcements, which has
#: no switch of its own in the manifest, so it is evaluated whole (as the panel's
#: _switch_on_check does) when that switch goes on.
SWITCH_FEATURES: dict[str, tuple[str, ...]] = {
    "wyr.enabled": ("wyr",),
    "wyr.submissions_enabled": ("wyr_submissions",),
    "new_members.enabled": (
        "new_members_auto_kick", "new_members_greeting", "new_members_whitelist",
    ),
    "new_members.auto_kick": ("new_members_auto_kick",),
    "new_members.greeting_enabled": ("new_members_greeting",),
    "new_members.whitelist_enabled": ("new_members_whitelist",),
    "announcement.thread_auto_create": ("announcements",),
    "announcement.auto_delete_threads": ("announcement_auto_delete",),
    "tag_tracker.enabled": ("tag_tracker",),
    "boost.enabled": ("boost_tracker",),
    "drops.enabled": ("drops",),
}

#: Every manifest switch path (read as a bool, as PERMISSION_VALUES reads it).
_SWITCH_PATHS: frozenset[str] = frozenset(
    switch.path for feature in MANIFEST.features.values() for switch in feature.when
)

#: The sections the manifest reads.
_PERMISSION_SECTIONS: tuple[str, ...] = tuple(
    dict.fromkeys(path.partition(".")[0] for path in MANIFEST.settings())
)

#: The refusal message when every problem is about Panel Access Roles: the title the
#: panel's Panel Access picker gives that refusal.
_ACCESS_ROLE_MESSAGE = "Invalid Selection"


# Sections whose `timezone` the bot schedules with (the dashboard's region/zone picker).
_TIMEZONE_SECTIONS = frozenset({"wyr", "drops"})


def _id_changed(new: Any, old: Any) -> bool:
    return new not in (None, "") and str(new) != str(old or "")


def _changed_channel_ids(section: str, value: dict, existing: dict) -> list[str]:
    """Every channel id this save sets to something new, across all channel fields."""
    out: list[str] = []
    for key in _CHANNEL_ID_FIELDS.get(section, ()):
        if key in value and _id_changed(value[key], existing.get(key)):
            out.append(str(value[key]))
    if section == "drops" and isinstance(value.get("tracker_channels"), dict):
        old = existing.get("tracker_channels") or {}
        for bucket, cid in value["tracker_channels"].items():
            if _id_changed(cid, old.get(bucket)):
                out.append(str(cid))
    return out


async def _foreign_channel_problem(gid: str, section: str, value: dict, existing: dict) -> str | None:
    """Refuse a channel that is not in THIS server (security review 2026-11-20).

    The bot resolves several of these ids with the global ``bot.get_channel``, so
    an admin of one server could otherwise point a setting at another server's
    channel and have the bot post there. Fail CLOSED: unlike the permission
    checks, an unreadable channel list refuses, because this is a security
    boundary, not a convenience check."""
    changed = _changed_channel_ids(section, value, existing)
    if not changed:
        return None
    channels = await discord_cache.guild_channels_raw(gid)
    if not channels:
        return "Could not check that channel against this server's channel list. Try again in a moment."
    ids = {str(c["id"]) for c in channels}
    if any(cid not in ids for cid in changed):
        return "That channel is not in this server. Pick one of this server's channels."
    return None


def _changed_role_ids(section: str, value: dict, existing: dict) -> list[str]:
    """Every role id this save newly sets, across all role fields of the section
    (the single-role fields and the Panel Access role list)."""
    out: list[str] = []
    for key in _ROLE_ID_FIELDS.get(section, ()):
        if key in value and _id_changed(value[key], existing.get(key)):
            out.append(str(value[key]))
    for key in _ROLE_ID_LIST_FIELDS.get(section, ()):
        if isinstance(value.get(key), list):
            stored = {str(r) for r in (existing.get(key) or [])}
            out.extend(str(r) for r in value[key] if r not in (None, "") and str(r) not in stored)
    return out


async def _foreign_role_problem(gid: str, section: str, value: dict, existing: dict) -> str | None:
    """Refuse a role that is not in THIS server (2026-12-19), for every role field.

    Until now only the roles the bot hands out were looked up, and that lookup let
    the save through when Discord did not answer; the question reviewer role, the
    drops manager role and the Panel Access roles were stored as sent. A role id
    grants something here (reviewing, managing, the admin panel itself), so it is
    held to the same rule as a channel: fail CLOSED on an unreadable role list.
    A role already stored is not judged again, so a save that leaves a deleted
    role in place still goes through."""
    changed = _changed_role_ids(section, value, existing)
    if not changed:
        return None
    roles = await discord_cache.guild_roles_raw(gid)
    if not roles:
        return "Could not check that role against this server's role list. Try again in a moment."
    ids = {str(r["id"]) for r in roles}
    if any(rid not in ids for rid in changed):
        return "That role is not in this server. Pick one of this server's roles."
    return None


async def _refuse_foreign_ids(gid: str, section: str, value: dict, existing: dict) -> None:
    """The dashboard's own id checks, in plain text, first and alone (400): a changed
    channel or an added role that is not in this server, or a list that cannot be read
    (FAIL CLOSED, a security boundary). The permission core skips a missing id by
    design, so these stay in front of it."""
    foreign = await _foreign_channel_problem(gid, section, value, existing)
    if foreign:
        raise HTTPException(status_code=400, detail=foreign)
    foreign = await _foreign_role_problem(gid, section, value, existing)
    if foreign:
        raise HTTPException(status_code=400, detail=foreign)


# ── The permission check of one save ────────────────────────────────────────


def _section_values(section: str, stored: Any, value: dict | None = None) -> dict:
    """One section as the bot resolves it: its defaults, then what is stored, then (for
    the state after the save) what this save sends."""
    merged = dict(DEFAULT_CONFIG.get(section, {}))
    if isinstance(stored, dict):
        merged.update(stored)
    if value:
        merged.update(value)
    return merged


def _permission_values(sections: dict[str, dict]) -> dict:
    """The manifest's settings (dotted path -> value) from resolved sections, as
    admin/settings/bindings.PERMISSION_VALUES gives them to the panel: a switch as a
    bool (its default when unset), anything else as resolved."""
    values: dict[str, Any] = {}
    for path in MANIFEST.settings():
        section, _, key = path.partition(".")
        resolved = sections.get(section) or {}
        values[path] = bool(resolved.get(key)) if path in _SWITCH_PATHS else resolved.get(key)
    return values


def _changed_settings(payload: dict, doc: dict | None) -> list[tuple[str, Any]]:
    """Every SETTING_FEATURES setting this save changes, with the value to judge: the
    new id; for Panel Access Roles only the ids it ADDS; for the drops tracker channels
    only the buckets it changes. In manifest order."""
    judged: dict[str, Any] = {}
    for path in SETTING_FEATURES:
        section, _, key = path.partition(".")
        value = payload.get(section)
        if not isinstance(value, dict) or key not in value:
            continue
        existing = (doc or {}).get(section)
        existing = existing if isinstance(existing, dict) else {}
        if path == "roles.admin_role_ids":
            stored = {str(r) for r in (existing.get(key) or []) if r is not None}
            added = [str(r) for r in (value[key] or [])
                     if r not in (None, "") and str(r) not in stored]
            if added:
                judged[path] = added
        elif path == "drops.tracker_channels":
            if isinstance(value[key], dict):
                old = existing.get(key) or {}
                changed = {bucket: cid for bucket, cid in value[key].items()
                           if _id_changed(cid, old.get(bucket))}
                if changed:
                    judged[path] = changed
        elif _id_changed(value[key], existing.get(key)):
            judged[path] = value[key]
    order = MANIFEST.settings()
    return sorted(judged.items(), key=lambda item: order.index(item[0]))


def _nothing_to_check(feature_key: str, values: dict) -> bool:
    """True when switching ``feature_key`` on has nothing to ask Discord: no feature in
    its chain needs a server-wide permission, and none of the channels or roles they
    read holds an id. Its verdict would be empty, so it is left out of the read."""
    for item in MANIFEST.chain(feature_key):
        if item.server or item.optional_server:
            return False
        for need in (*item.channels, *item.roles):
            if read_ids(values.get(need.setting), need.ids):
                return False
    return True


def _switched_on(stored: dict[str, dict], sent: dict[str, dict], before: dict, after: dict,
                 changed: dict[str, Any]) -> tuple[list, list[str]]:
    """The checks for the switches this save turns on: (switch checks for
    check_settings, features to evaluate whole). Each feature once, in manifest order.
    ``stored`` / ``sent`` are the resolved sections before and after the save (a switch
    such as Thread Auto-Create is not a manifest path, so it is read from them);
    ``before`` / ``after`` the manifest values.

    A feature with a ``when`` switch is checked when it goes from off to on
    (evaluate_switch_on's rule). Announcements has none: it is evaluated whole when
    Thread Auto-Create goes on, as the panel's _switch_on_check does. Auto-Delete
    Threads switched on in the same save as a new Announcement Channel is left to that
    channel's own Auto-Delete check (_ann_delete_problem), as before."""
    wanted: list[str] = []
    whole: list[str] = []
    for path, feature_keys in SWITCH_FEATURES.items():
        section, _, key = path.partition(".")
        if bool((stored.get(section) or {}).get(key)) or not bool((sent.get(section) or {}).get(key)):
            continue  # this switch is already on, or off once the save lands
        for feature_key in feature_keys:
            feature = MANIFEST.feature(feature_key)
            if feature.when:
                if feature.is_on(before) or not feature.is_on(after):
                    continue
                if feature_key == "announcement_auto_delete" and "announcement.channel_id" in changed:
                    continue
                target = wanted
            else:
                target = whole
            if feature_key not in target and not _nothing_to_check(feature_key, after):
                target.append(feature_key)
    order = list(MANIFEST.features)
    wanted.sort(key=order.index)
    whole.sort(key=order.index)
    return [(key, after, before) for key in wanted], whole


def _ann_delete_problem(facts, after: dict, changed: dict[str, Any]) -> list[Problem]:
    """A changed Announcement Channel also needs Manage Threads while Auto-Delete
    Threads is on, or is being switched on (the panel's bot-owned
    _validate_ann_channel, pending an owner ruling on its wording). The way out is
    named, because the setting is optional. Fails open when the channel's permissions
    cannot be read. Kept in the dashboard's own words until that ruling; it carries the
    permission it names, so the Grant link covers it when the bot lacks it server-wide."""
    if "announcement.channel_id" not in changed or not after.get("announcement.auto_delete_threads"):
        return []
    cid = str(changed["announcement.channel_id"])
    if facts.channel_known(cid) is False:
        return []
    perms = facts.channel_perms(cid)
    if perms is None or has(perms, "manage_threads"):
        return []
    server = facts.server_perms()
    grant = ("manage_threads",) if server is not None and not has(server, "manage_threads") else ()
    text = (
        f"Auto-Delete Threads is on, and TheCodex is missing "
        f"{permission_label('manage_threads', 'channel')} in that announcement channel. Grant it in "
        f"the channel's settings, or switch Auto-Delete Threads off, then save again."
    )
    return [Problem(text, ("manage_threads",), "server" if grant else "channel", bool(grant),
                    "announcement_auto_delete", "announcement.channel_id", grant)]


def _refusal_message(verdict: Verdict) -> str:
    """The refusal message: the panel's "Invalid Selection" when every problem is about
    Panel Access Roles (the title the panel gives that refusal), else the engine's."""
    if verdict.problems and all(p.setting == "roles.admin_role_ids" for p in verdict.problems):
        return _ACCESS_ROLE_MESSAGE
    return PROBLEM_MESSAGE


async def _refuse_unusable(gid: str, payload: dict, doc: dict | None) -> Verdict:
    """Refuse what the panel would refuse about the channels and roles this save changes
    and the features it switches on, every problem of the save in ONE answer (each text
    once, with one Grant permissions link for what is missing server-wide), over one
    Discord read. Returns the verdict when nothing is refused, for its warnings (an
    unpingable WYR ping role).

    The refusal keeps the status every dashboard refusal of this save has always had
    (400; the panel-side engine raises 422, see the report of 2026-12-21) with the
    engine's detail body ``{message, problems, warnings, grant_url}``, which the page's
    PermissionProblem reads whatever the status."""
    stored = {name: _section_values(name, (doc or {}).get(name)) for name in _PERMISSION_SECTIONS}
    sent = {name: _section_values(name, (doc or {}).get(name), payload.get(name))
            for name in _PERMISSION_SECTIONS}
    before = _permission_values(stored)
    after = _permission_values(sent)

    changed = dict(_changed_settings(payload, doc))
    settings: list = []
    for setting, judged in changed.items():
        values = dict(after)
        values[setting] = judged
        if setting == "announcement.channel_id":
            # Its Manage Threads need is the Auto-Delete check below, in its own words.
            values["announcement.auto_delete_threads"] = False
        settings.append((setting, values, SETTING_FEATURES[setting]))
    switches, whole = _switched_on(stored, sent, before, after, changed)
    if not settings and not switches and not whole:
        return Verdict()

    facts = await dashboard_facts(gid)
    checked = await check_settings(MANIFEST, gid, settings=settings, switches=switches, facts=facts)
    verdict = Verdict.merge(
        checked,
        Verdict(problems=tuple(_ann_delete_problem(facts, after, changed))),
        *(evaluate(MANIFEST, key, after, facts) for key in whole),
    )
    if not verdict.ok:
        raise HTTPException(
            status_code=400,
            detail=await detail_for(verdict, gid, facts=facts, message=_refusal_message(verdict)),
        )
    return verdict


async def _warnings_detail(gid: str, verdict: Verdict) -> dict | None:
    """The warnings of a save that went through, as the engine's detail (each text once,
    with a Grant permissions link for what a grant fixes), or None when there are none.
    The panel shows the same warnings after a save ("Saved With a Warning")."""
    if not verdict.warnings:
        return None
    return await detail_for(Verdict(warnings=verdict.warnings), gid)


#: A role the bot hands out, by its setting, and the manifest features whose runtime
#: incidents are about that role (the runtime guard's features at that role's sites).
#: Whitelist Role Creation is retired (2026-12-21, "Admin picks or creates": the bot
#: never creates the role), so the Whitelist Role closes its own feature only.
_ROLE_INCIDENT_FEATURES: dict[str, tuple[str, ...]] = {
    "wyr.ping_role_id": ("wyr",),
    "new_members.whitelist_role_id": ("new_members_whitelist",),
    "tag_tracker.role_id": ("tag_tracker",),
}


def _role_ids(value: Any) -> set[str]:
    """A stored role setting (one id or a list) as a set of id strings; unset is empty."""
    items = value if isinstance(value, (list, tuple, set)) else [value]
    return {str(v) for v in items if v not in (None, "", 0, "0")}


async def _clear_changed_role_incidents(gid: str, audit_entries: list[dict]) -> None:
    """After a save that went through: a CHANGED WYR Ping Role, Whitelist Role or Tag
    Tracker role clears that feature's open runtime incident, as TheHost's dashboard
    does. The role that failed is no longer configured, and the bot's next call judges
    the new one. One ``delete_one`` per feature (``db.clear_permission_incident``),
    logged by type only on failure and never failing the save."""
    for entry in audit_entries:
        features = _ROLE_INCIDENT_FEATURES.get(entry.get("key"))
        if features is None or _role_ids(entry.get("old_value")) == _role_ids(entry.get("new_value")):
            continue
        for feature in features:
            try:
                await db.clear_permission_incident(gid, feature)
            except Exception as exc:
                logger.warning("Permission incident not cleared after a role change (%s) guild=%s feature=%s",
                               type(exc).__name__, gid, feature)


def _features_switched_off(path: str, value: Any) -> list[str]:
    """The manifest features with a ``when`` switch at ``path`` that ``value`` leaves
    off, in manifest order (the engine's ``Manifest.incidents_cleared_by_switch``, which
    the panel uses, pinned equal by ``test_switch_off_clears_incident.py``)."""
    keys: list[str] = []
    for key, feature in MANIFEST.features.items():
        if any(switch.path == path and not switch.is_on(value) for switch in feature.when):
            keys.append(key)
    return keys


async def _clear_switched_off_incidents(gid: str, audit_entries: list[dict]) -> None:
    """After a save that went through: a manifest switch saved OFF closes the open
    runtime incident of every feature it switches off (2026-12-21), as the panel does,
    because an off feature does not run and nothing else would close it. One
    ``delete_one`` per feature (``db.clear_permission_incident``), logged by type only on
    failure and never failing the save."""
    for entry in audit_entries:
        for feature in _features_switched_off(str(entry.get("key")), entry.get("new_value")):
            try:
                await db.clear_permission_incident(gid, feature)
            except Exception as exc:
                logger.warning("Permission incident not cleared after a switch-off (%s) guild=%s feature=%s",
                               type(exc).__name__, gid, feature)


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


@router.get("/guilds/{guild_id}/permission-warnings")
async def get_permission_warnings(
    guild_id: str,
    features: str = "",
    session: dict = Depends(get_current_user),
):
    """What the bot will do less well in the features named (comma-separated manifest
    keys) that are ON: an unpingable WYR ping role, as the panel's warnings show it.
    ``{"warnings": detail | None}``: the engine's detail with warnings only, each text
    once, and a Grant permissions link for what a grant fixes. A key the manifest does
    not hold is ignored. Read gate (cached panel access), like the settings read."""
    await require_panel_access(session, guild_id)
    gid = str(int(guild_id))
    keys = [k for k in dict.fromkeys(f.strip() for f in features.split(",")) if k in MANIFEST.features]
    if not keys:
        return {"warnings": None}
    doc = await db.guild_config().find_one({"guild_id": gid})
    values = _permission_values(
        {name: _section_values(name, (doc or {}).get(name)) for name in _PERMISSION_SECTIONS}
    )
    on = [k for k in keys if MANIFEST.feature(k).is_on(values)]
    if not on:
        return {"warnings": None}
    facts = await dashboard_facts(gid)
    verdicts = [await check_feature(MANIFEST, key, values, gid, facts=facts) for key in on]
    warnings = Verdict.merge(*verdicts).warnings
    if not warnings:
        return {"warnings": None}
    return {"warnings": await detail_for(Verdict(warnings=warnings), gid, facts=facts)}


PANEL_ACCESS_NEEDS_MANAGE_SERVER = (
    "Only members with the Manage Server permission can change who can manage this bot."
)


async def _refuse_panel_access_change(session: dict, guild_id: str, value: dict, existing) -> None:
    """403 when this save changes the panel access roles and the member lacks Manage Server.

    Compared as a set of string ids, so a re-save in another order or id type is no
    change. Manage Server is asked of Discord now (fresh), like every other write gate."""
    if "admin_role_ids" not in value:
        return
    existing = existing if isinstance(existing, dict) else {}
    wanted = {str(r) for r in (value.get("admin_role_ids") or []) if r is not None}
    stored = {str(r) for r in (existing.get("admin_role_ids") or []) if r is not None}
    if wanted == stored:
        return
    if not await has_manage_guild(session, guild_id, fresh=True):
        raise HTTPException(status_code=403, detail=PANEL_ACCESS_NEEDS_MANAGE_SERVER)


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
        # Panel Access Role holder could hand that access to anyone (2026-12-20).
        if section == "roles":
            await _refuse_panel_access_change(session, gid, value, (doc or {}).get("roles"))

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

    await _clear_changed_role_incidents(gid, audit_entries)
    await _clear_switched_off_incidents(gid, audit_entries)

    new_doc = await db.guild_config().find_one({"guild_id": gid})
    return {
        "config": _serialize_config(new_doc),
        "permission_warnings": await _warnings_detail(gid, verdict),
    }
