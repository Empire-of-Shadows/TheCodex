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
from dashboard._engine.discord_cache import (
    PERMISSION_BITS,
    dangerous_role_permissions,
    discord_cache,
    missing_permissions,
    permission_label,
)
from dashboard.auth.dependencies import get_current_user
from dashboard.auth.panel_role import require_panel_access
from storage.log import get_logger

_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from storage.settings.config_manager import DEFAULT_CONFIG  # noqa: E402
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


# ── What the bot needs in a picked channel or role ─────────────────────────
#
# The panel refuses a channel the bot cannot use and a role it cannot hand out;
# the dashboard used to save both, and the feature then failed silently (found
# 2026-11-20). The lists are the panel's own, copied here because the dashboard
# process does not import the admin package; a test compares them with the panel
# constants (panel_configs, wyr_question_nodes, drops_nodes, tracker_nodes) so
# they cannot drift. Only a CHANGED value is checked, and a Discord lookup that
# fails lets the save through, like every other dashboard's check.

_CHANNEL_PERMS: dict[tuple[str, str], list[str]] = {
    ("wyr", "channel_id"): [
        "view_channel", "send_messages", "embed_links",
        "create_public_threads", "send_messages_in_threads",
    ],
    ("wyr", "submission_review_channel_id"): ["view_channel", "send_messages", "embed_links"],
    ("new_members", "greeting_channel_id"): ["view_channel", "send_messages"],
    ("announcement", "channel_id"): [
        "view_channel", "read_message_history", "create_public_threads",
        "send_messages_in_threads", "embed_links",
    ],
    ("suggestions", "channel_id"): [
        "view_channel", "send_messages", "embed_links",
        "create_public_threads", "send_messages_in_threads",
    ],
    ("drops", "channel_id"): ["view_channel", "send_messages", "embed_links"],
    ("boost", "channel_id"): ["view_channel", "send_messages"],
}
_TRACKER_CHANNEL_PERMS = ["view_channel"]

_CHANNEL_LABELS: dict[tuple[str, str], str] = {
    ("wyr", "channel_id"): "WYR channel",
    ("wyr", "submission_review_channel_id"): "suggestion review channel",
    ("new_members", "greeting_channel_id"): "greeting channel",
    ("announcement", "channel_id"): "announcement channel",
    ("suggestions", "channel_id"): "suggestion channel",
    ("drops", "channel_id"): "drops channel",
    ("boost", "channel_id"): "boost log channel",
}

# Roles the bot hands out itself, so it must be able to assign them (the panel's
# requires_role_manage nodes: WYR ping role, whitelist role, tag role).
_ASSIGNED_ROLES: dict[tuple[str, str], str] = {
    ("wyr", "ping_role_id"): "ping role",
    ("new_members", "whitelist_role_id"): "whitelist role",
    ("tag_tracker", "role_id"): "tag role",
}


# Sections whose `timezone` the bot schedules with (the dashboard's region/zone picker).
_TIMEZONE_SECTIONS = frozenset({"wyr", "drops"})


def _id_changed(new: Any, old: Any) -> bool:
    return new not in (None, "") and str(new) != str(old or "")


async def _channel_problem(gid: str, channel_id: Any, perms_needed: list[str], label: str) -> str | None:
    perms = await discord_cache.bot_channel_permissions(gid, str(channel_id))
    missing = missing_permissions(perms, perms_needed)
    if not missing:
        return None
    return (
        f"TheCodex is missing permissions in that {label}: "
        f"{', '.join(permission_label(m, "channel") for m in missing)}. Grant them in the "
        f"channel's settings, or pick another channel."
    )


def _dangerous_role_text(name: str, found: list[str]) -> str:
    """The refusal for a role the bot would hand out that carries moderator powers
    (owner ruling 2026-11-20; same words as the panel's dangerous_role_message)."""
    return (
        f"@{name} has {', '.join(found)}, so TheCodex will not hand it out: members "
        f"would get those powers without an admin choosing them. Pick a role without "
        f"them, or remove them from the role in Server Settings > Roles."
    )


async def _role_problem(gid: str, role_id: Any, label: str) -> str | None:
    roles = await discord_cache.guild_roles_raw(gid)
    bot_roles = await discord_cache.bot_member_role_ids(gid)
    perms = await discord_cache.bot_guild_permissions(gid)
    if not roles or bot_roles is None or perms is None:
        return None  # could not check - let it through
    role = next((r for r in roles if str(r["id"]) == str(role_id)), None)
    if role is None:
        return f"That {label} is not in this server any more. Pick another role."
    if str(role["id"]) == gid:
        return f"@everyone cannot be the {label}. Pick a normal role."
    if role.get("managed"):
        return (
            f"@{role['name']} is managed by an integration, so Discord does not let "
            f"anyone hand it out. Pick a normal role for the {label}."
        )
    dangerous = dangerous_role_permissions(role.get("permissions"))
    if dangerous:
        return _dangerous_role_text(role["name"], dangerous)
    if not perms & PERMISSION_BITS["manage_roles"]:
        return (
            f"TheCodex needs the Manage Roles permission to hand out the {label}. "
            f"Grant it in Server Settings > Roles."
        )
    top = max(
        (int(r.get("position", 0)) for r in roles if str(r["id"]) in {str(b) for b in bot_roles}),
        default=0,
    )
    if int(role.get("position", 0)) >= top:
        return (
            f"TheCodex's highest role must be above @{role['name']} to hand it out. "
            f"Move the bot's role up in Server Settings > Roles, or pick a lower role."
        )
    return None


async def _wyr_ping_warning(gid: str, value: dict, existing: dict) -> str | None:
    """The warning for a newly picked WYR ping role the daily post would not ping.

    Never a refusal: the role is saved and members can still get it. Discord only
    pings a role for the bot when the role is mentionable by everyone or the bot
    holds Mention Everyone where it posts, and the invite does not ask for that
    permission (2026-12-19). Same rule as the panel's ``wyr_ping_role_warning``.
    Anything unreadable gives no warning."""
    if "ping_role_id" not in value or not _id_changed(value["ping_role_id"], existing.get("ping_role_id")):
        return None
    roles = await discord_cache.guild_roles_raw(gid)
    role = next((r for r in roles if str(r["id"]) == str(value["ping_role_id"])), None)
    if role is None or role.get("mentionable"):
        return None
    channel_id = value["channel_id"] if "channel_id" in value else existing.get("channel_id")
    if _blank(channel_id):
        perms = await discord_cache.bot_guild_permissions(gid)
    else:
        perms = await discord_cache.bot_channel_permissions(gid, str(channel_id))
    if perms is None or perms & PERMISSION_BITS["mention_everyone"]:
        return None
    return (
        f"The daily question will not ping @{role['name']} yet. Either allow anyone to "
        f"mention the role (Server Settings > Roles, switch on \"Allow anyone to "
        f"@mention this role\"), or allow TheCodex to mention all roles (give it "
        f"\"Mention @everyone, @here, and All Roles\" in the question channel). "
        f"Members can still get the role either way."
    )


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


# ── Switching a feature on (2026-12-17) ─────────────────────────────────────
#
# The panel refuses switching a feature ON while the bot is missing a permission
# that the feature's STORED settings need (the switch_on_validator nodes in
# panel_configs and the WYR menu's enforce_permissions), so this save does too.
# Without it a channel or role picked earlier, whose permission was taken away
# since, was only found out when Discord refused the bot with nobody watching.
# test_dashboard_enable_permissions.py pins every entry here to the panel.
#
# "Switched on" is the stored value (or the default when unset) going from off to
# on; already on, switched off, or not sent checks nothing. A stored channel or
# role that is no longer in the server is "not configured", not a refusal. A
# channel or role this same save changes is left out here, because the checks
# above already judge it once, on its new value. Every lookup fails open, as it
# does for a changed channel or role.

# Auto-Delete Threads deletes a thread when its announcement is deleted, which needs
# Manage Threads in the announcement channel (the panel's _ANN_DELETE_PERMS). It is
# not on the channel's own list above: it is asked for only while that setting is on.
_ANN_DELETE_PERMS = ["manage_threads"]

# The join handler kicks with member.kick(), a server-wide permission (the panel's
# _NM_KICK_REQUIREMENT).
_NM_KICK_PERMS = ["kick_members"]

# (section, switch) -> (gate, needs). Each need is one of
#   ("channel", key, permissions)  the bot's permissions in the stored channel `key`
#   ("role", key, None)            the stored role `key` is one the bot can hand out
#   ("server", name, permissions)  server-wide permissions; `name` is the feature's
#                                  name in the refusal
# ``gate`` is another switch of the same section the need also depends on. New
# Members does nothing while "enabled" is off, so each of its switches is checked
# when the save leaves both it and "enabled" on and switches either of them on:
# switching "enabled" on checks every sub-switch that is on.
SWITCH_NEEDS: dict[tuple[str, str], tuple[str | None, tuple[tuple[str, str, list[str] | None], ...]]] = {
    ("wyr", "enabled"): (None, (
        ("channel", "channel_id", _CHANNEL_PERMS[("wyr", "channel_id")]),
        ("role", "ping_role_id", None),
    )),
    ("announcement", "thread_auto_create"): (None, (
        ("channel", "channel_id", _CHANNEL_PERMS[("announcement", "channel_id")]),
    )),
    ("announcement", "auto_delete_threads"): (None, (
        ("channel", "channel_id", _ANN_DELETE_PERMS),
    )),
    ("new_members", "auto_kick"): ("enabled", (
        ("server", "Auto-Kick", _NM_KICK_PERMS),
    )),
    ("new_members", "greeting_enabled"): ("enabled", (
        ("channel", "greeting_channel_id", _CHANNEL_PERMS[("new_members", "greeting_channel_id")]),
    )),
    ("new_members", "whitelist_enabled"): ("enabled", (
        ("role", "whitelist_role_id", None),
    )),
}


def _switch_states(section: str, key: str, value: dict, existing: dict) -> tuple[bool, bool]:
    """(on before this save, on after it) for one switch; unset reads as its default."""
    was = bool(existing.get(key, DEFAULT_CONFIG.get(section, {}).get(key)))
    now = bool(value[key]) if key in value else was
    return was, now


def _switched_on_needs(section: str, value: dict, existing: dict) -> list[tuple[str, str, Any, list[str] | None]]:
    """What the switches this save turns on need from their STORED settings:
    (kind, key or name, stored id or None, permissions)."""
    out: list[tuple[str, str, Any, list[str] | None]] = []
    for (sec, switch), (gate, needs) in SWITCH_NEEDS.items():
        if sec != section:
            continue
        states = [_switch_states(section, k, value, existing) for k in (switch, gate) if k]
        if not all(now for _was, now in states):
            continue  # off once this save lands
        if all(was for was, _now in states):
            continue  # already on: nothing is switched on
        for kind, key, perms in needs:
            if kind == "server":
                out.append((kind, key, None, perms))
                continue
            if key in value and _id_changed(value[key], existing.get(key)):
                continue  # changed in this save: judged on its new value above
            current = value[key] if key in value else existing.get(key)
            if _blank(current):
                continue  # not configured
            out.append((kind, key, current, perms))
    return out


def _server_permission_text(name: str, missing: list[str]) -> str:
    return (
        f"TheCodex is missing server permissions for {name}: "
        f"{', '.join(permission_label(m) for m in missing)}. Grant them to the bot's "
        f"role in Server Settings > Roles, or switch {name} off."
    )


async def _switched_on_problems(gid: str, section: str, value: dict, existing: dict) -> list[str]:
    """The missing bot permissions for the stored settings of a feature this save
    switches on. Only a missing permission (or, for a role, one the bot cannot hand
    out) refuses: a stored channel or role that is gone does not."""
    needs = _switched_on_needs(section, value, existing)
    if not needs:
        return []
    problems: list[str] = []
    present_channels: set[str] | None = None
    roles: list[dict] | None = None
    for kind, key, current, perms in needs:
        if kind == "server":
            missing = missing_permissions(await discord_cache.bot_guild_permissions(gid), perms or [])
            if missing:
                problems.append(_server_permission_text(key, missing))
        elif kind == "channel":
            if present_channels is None:
                present_channels = {str(c["id"]) for c in await discord_cache.guild_channels_raw(gid)}
            if present_channels and str(current) not in present_channels:
                continue  # deleted since it was picked
            p = await _channel_problem(gid, current, perms or [], _CHANNEL_LABELS[(section, key)])
            if p:
                problems.append(p)
        elif kind == "role":
            if roles is None:
                roles = await discord_cache.guild_roles_raw(gid)
            if not roles:
                continue  # could not check - let it through, as _role_problem does
            if not any(str(r["id"]) == str(current) for r in roles):
                continue  # deleted since it was picked
            p = await _role_problem(gid, current, _ASSIGNED_ROLES[(section, key)])
            if p:
                problems.append(p)
    return list(dict.fromkeys(problems))


async def _ann_delete_channel_problem(gid: str, value: dict, existing: dict) -> str | None:
    """A changed announcement channel also needs Manage Threads while Auto-Delete
    Threads is on, or is being switched on (the panel's _validate_ann_channel). The
    way out is named, because the setting is optional."""
    if "channel_id" not in value or not _id_changed(value["channel_id"], existing.get("channel_id")):
        return None
    _was, now = _switch_states("announcement", "auto_delete_threads", value, existing)
    if not now:
        return None
    perms = await discord_cache.bot_channel_permissions(gid, str(value["channel_id"]))
    if not missing_permissions(perms, _ANN_DELETE_PERMS):
        return None
    return (
        f"Auto-Delete Threads is on, and TheCodex is missing "
        f"{permission_label('manage_threads', "channel")} in that announcement channel. Grant it in "
        f"the channel's settings, or switch Auto-Delete Threads off, then save again."
    )


async def _discord_problems(gid: str, section: str, value: dict, existing: dict) -> list[str]:
    """What the bot cannot do with the channels and roles this save changes, and
    with the stored settings of a feature it switches on (SWITCH_NEEDS)."""
    foreign = await _foreign_channel_problem(gid, section, value, existing)
    if foreign:
        return [foreign]  # nothing else is worth checking for a channel elsewhere
    foreign = await _foreign_role_problem(gid, section, value, existing)
    if foreign:
        return [foreign]
    problems: list[str] = []
    for (sec, key), needed in _CHANNEL_PERMS.items():
        if sec == section and key in value and _id_changed(value[key], existing.get(key)):
            p = await _channel_problem(gid, value[key], needed, _CHANNEL_LABELS[(sec, key)])
            if p:
                problems.append(p)
    if section == "drops" and isinstance(value.get("tracker_channels"), dict):
        old = existing.get("tracker_channels") or {}
        for bucket, cid in value["tracker_channels"].items():
            if _id_changed(cid, old.get(bucket)):
                p = await _channel_problem(gid, cid, _TRACKER_CHANNEL_PERMS, f"{bucket} tracker channel")
                if p:
                    problems.append(p)
    for (sec, key), label in _ASSIGNED_ROLES.items():
        if sec == section and key in value and _id_changed(value[key], existing.get(key)):
            p = await _role_problem(gid, value[key], label)
            if p:
                problems.append(p)
    if section == "announcement":
        p = await _ann_delete_channel_problem(gid, value, existing)
        if p:
            problems.append(p)
    problems.extend(await _switched_on_problems(gid, section, value, existing))
    return problems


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
    # Things the admin should know about a save that went through (never refusals).
    warnings: list[str] = []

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

        problems = await _discord_problems(gid, section, value, existing)
        if problems:
            raise HTTPException(status_code=400, detail=" ".join(problems))

        if section == "wyr":
            ping_warning = await _wyr_ping_warning(gid, value, existing)
            if ping_warning:
                warnings.append(ping_warning)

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

    new_doc = await db.guild_config().find_one({"guild_id": gid})
    return {"config": _serialize_config(new_doc), "warnings": warnings}
