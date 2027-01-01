"""TheCodex - admin engine bindings (the per-bot seam).

The vendored engine (``admin_cog.py``) is byte-identical across every bot; it reaches all of
TheCodex's backends through the names defined here. See ``admin_engine/bindings_reference.py``
for the full contract.

Persistence flows through TheCodex's own managers (which write via the shared db_manager's
collection managers): structured per-guild config + flat settings through ``GuildConfigManager``
and audit entries through the engine ``AuditLog`` service. The panel binds its leaves to bot-specific
action classes (``EmbedConfigActions``, ``GuideActions``, …) that use the config manager
directly, so the generic ``config_*`` doers here back the flat settings store. Of the ``db_*``
doers only the reads (``db_find``, ``db_count``) are wired, for Suggestions > Export; the
writes are inert, because no panel screen calls them.

TheCodex has no guild-entitlement premium system, so ``is_premium`` is always ``False``.
"""

from __future__ import annotations

from typing import Any

import discord

from commands.help.help_content import SUPPORT_INVITE_URL as _SUPPORT_INVITE_URL
from storage.settings.config_manager import (
    _STRUCTURED_KEYS,
    GuildConfig,
    get_config,
    get_config_manager,
)
from storage.publishing.model import paths_overlap
from storage.services import AuditLog
from storage.settings.publishing import GREETING
from .setup_gatekeeper import setup_gatekeeper

import logging

# Re-export the static branding text the engine reads by name.
from .panel_branding import OVERVIEW_FOOTER, SETUP_GUIDE_TEXT
# Reuse the engine's shared tier resolver instead of a hand-rolled per-bot copy.
from ..auth import resolve_panel_role_from_config

logger = logging.getLogger("AdminBindings")


# ── Static configuration ────────────────────────────────────────────────────────

BOT_NAME = "The Codex"

# Breadcrumb the vendored setup_notice module renders for "who can grant panel
# access". Codex's node sits at the panel's top level (the old single-child
# "Role Configuration" wrapper menu was flattened per ADMIN_PANEL_STANDARD.md
# 1.1), so the engine default path would point at a menu that no longer exists.
ROLE_ACCESS_PATH = "Panel Access Roles"

# This bot's support-server invite (one definition, in commands/help/help_content.py).
# With it set, the engine ends every panel crash notice with "If this keeps
# happening, report it in the [support server](<url>)." and gives panel views and
# modals a support-aware on_error. Expected refusals never carry it.
SUPPORT_INVITE_URL: str = _SUPPORT_INVITE_URL

# Opt-in (2026-12-20, for top.gg): Manage Roles, Manage Threads, Kick Members and Manage
# Channels are not in the invite, so a refusal for a permission the bot lacks server-wide
# offers a "Grant permissions" link to Discord's authorize page for the server
# (admin/permission_checks.grant_permissions_url). The manifest-backed checks carry it
# from their verdict (the Send a Test Greeting screen too, through
# PanelFlow.grant_link_for since 2026-12-21); this flag still turns it on for the
# engine's older, non-manifest notices.
PERMISSION_GRANT_LINKS: bool = True

# Opt-in (round E1, 2026-12-22, owner ruling "an active system that holds the admin's
# hand"): before a switch is pressed, the panel has already judged whether the bot can
# honour it (the manifest's ``evaluate_switch_ready``): a menu's Enable button is greyed out
# with the "Missing permissions" note and its Grant permissions link, an on/off option shows
# the same note before it is picked, and a switched-on feature's ``Pending`` notes say what
# it still waits for. The press itself is still refused as before (the backstop).
PERMISSION_READINESS: bool = True

# Opt-in (round F1, 2026-12-23, owner rulings "until settings are enabled, hide their
# settings"): while a feature is off its menu shows only its description, notes, Enable
# and Done; its settings, View Status, tests, lists and sub-menus come back when it is
# switched on. A saved setting that keeps the feature from switching on stays visible so
# it can be cleared or switched off. The flows ask ``PanelFlow.setting_hidden``.
PERMISSION_LOCK_HIDES: bool = True


# ── Permission manifest (2026-12-21) ───────────────────────────────────────────
# The panel's permission checks come from storage/settings/permissions.py (MANIFEST)
# through the engine's evaluator ("Manifest-backed features" in admin/permission_checks).

# The on/off settings the manifest reads, as their default when the guild config section
# lacks the key entirely (the defaults in storage/settings/config_manager.py).
# ``GuildConfig.from_dict`` already fills every modelled key, so this only matters for a
# config built some other way.
def _switch_default(path: str):
    from storage.settings.config_manager import DEFAULT_CONFIG

    section, _, key = path.partition(".")
    return (DEFAULT_CONFIG.get(section) or {}).get(key, False)


async def PERMISSION_VALUES(guild_id: int, paths: list[str]) -> dict:
    """The RESOLVED settings at ``paths`` (dotted, into the guild config), read through
    the typed config manager so the check sees what the bot acts on:

    - a manifest switch: True/False as the bot reads it, the default filled in when the
      server never set it (Auto-Kick is off by default, owner ruling 2026-12-21; Greeting
      Messages and the Whitelist have no switch since round E2, they are on while their
      channel or role is set, and the guide has none since 2026-12-30, it runs while one is
      published);
    - anything else: the value as the config manager resolved it (a channel or role id,
      a list of ids, the tracked channels' dict, Thread Auto-Create's default True), None
      when unset.

    A read that fails raises, which the engine turns into its failure notice."""
    from storage.permissions import read_path
    from storage.settings.permissions import MANIFEST

    cm = await get_config_manager()
    cfg = await cm.get_config(guild_id)
    switches = {switch.path for feature in MANIFEST.features.values() for switch in feature.when}
    values: dict = {}
    for path in paths:
        section_name, _, key = path.partition(".")
        section = getattr(cfg, section_name, None)
        if not isinstance(section, dict) or not key:
            values[path] = None
        elif path in switches:
            values[path] = bool(section[key] if key in section else _switch_default(path))
        else:
            values[path] = read_path(section, key)
    return values


def PERMISSION_INCIDENTS():
    """The process-wide ``PermissionIncidents`` (storage/settings/incidents.py)."""
    from storage.settings.incidents import get_incidents

    return get_incidents()


async def PERMISSION_TARGETS(guild_id: int, feature_key: str):
    """The roles the Info Board (``board``) and the Guide (``guide``) role buttons hand
    out in this server, read from their uploaded content (owner ruling 2026-12-21,
    "Notice per role"): a role's incident closes on the panel once it is on no button.
    None for any other feature, and when the content cannot be read (nothing is
    closed then). A server with no board or guide offers no role."""
    from storage.settings.role_buttons import role_targets

    if feature_key == "board":
        from Features.Board.board_store import board_store

        return role_targets(await board_store.get_board(guild_id) or {})
    if feature_key == "guide":
        from Features.Guide.guide_store import guide_store

        return role_targets(await guide_store.get_guide(guild_id) or {})
    return None

# The Codex panel is admin-only: there is no Mod tier. resolve_panel_role below
# collapses anything that is not "admin" to "none". The engine's mod machinery
# (`PanelNode.mod_allowed`, the `MOD_ALLOWED_CATEGORIES` fallback) was REMOVED
# fleet-wide on 2026-08-06 - those names no longer exist anywhere, so do not go
# looking for them.

# OVERVIEW_FOOTER / SETUP_GUIDE_TEXT are re-exported from panel_branding above.


# ── Suggestion status crest ──────────────────────────────────────────────────────

async def suggestion_status_crest(status: str, guild_id: int | None = None):
    """The picture for a suggestion's status, or None when it has none or its file is
    missing. The vendored ``suggestion_actions`` reads this (optional) name to swap the
    post's status crest on a status change; it uploads, clears and falls back itself.
    The status-to-picture table lives with the suggestion feature (imported here lazily,
    at call time, so loading the bindings never loads the feature).

    ``guild_id`` is the server the post is in: during a holiday the holiday version of
    the crest is returned (same file name), unless that server switched holiday artwork
    off (``utils/holiday_art.py``). Async because that switch is read from the config."""
    from Features.suggestion.suggest import SUGGESTION_STATUS_ART
    from utils.assets import art_path
    from utils.holiday_art import holiday_for_guild

    art = SUGGESTION_STATUS_ART.get(status)
    if not art:
        return None
    return art_path(art, await holiday_for_guild(guild_id))


# ── Tier resolution ──────────────────────────────────────────────────────────────

async def resolve_panel_role(user: discord.Member, guild_id: int) -> str:
    """Return "admin" | "none" - the Codex panel has no Mod tier.

    Delegates to the shared engine resolver (``auth.resolve_panel_role_from_config``) for the
    Manage Server + ``roles.admin_role_ids`` checks - that is a structured ``GuildConfig``
    field, and ``config_get`` below routes it to the typed store, so the engine reads the very
    list the role-picker writes - then collapses any non-admin outcome to "none". A stale
    ``roles.mod_role_ids`` value in an old document therefore grants nothing."""
    role = await resolve_panel_role_from_config(user, int(guild_id))
    return role if role == "admin" else "none"


# ── Dashboard flags (setup-guide toggle, etc.) ───────────────────────────────────

async def get_setting(key: str, guild_id: int, default: Any = None):
    cm = await get_config_manager()
    return await cm.get_setting(key, int(guild_id), default=default)


async def set_setting(key: str, value: Any, guild_id: int) -> None:
    cm = await get_config_manager()
    await cm.set_setting(key, value, int(guild_id))


# ── Premium ──────────────────────────────────────────────────────────────────────

async def is_premium(guild_id: int) -> bool:
    return False  # TheCodex has no guild-entitlement premium tier.


# ── Cache invalidation ───────────────────────────────────────────────────────────

def invalidate_caches(guild_id: int) -> None:
    """Invalidate the setup gatekeeper's per-guild cache after a settings mutation."""
    try:
        setup_gatekeeper.invalidate(int(guild_id))
    except Exception as e:  # best-effort: never block a save
        logger.debug(f"invalidate_caches skipped for {guild_id}: {e}")


# ── Audit log ────────────────────────────────────────────────────────────────────

_audit_log: "AuditLog | None" = None


def _get_audit_log() -> AuditLog:
    """The engine ``AuditLog`` over the ``settings_audit_log`` collection, replacing the
    hand-rolled ``AuditLogger``. Entries persist string ``guild_id`` / ``actor_id`` (the
    canonical form; existing data normalized by migration m8)."""
    global _audit_log
    if _audit_log is None:
        from storage.settings.collections import db_manager
        _audit_log = AuditLog(db_manager.get_collection_manager("settings_audit_log"))
    return _audit_log


async def audit_log_entry(
    *,
    guild_id: int,
    actor_id: int,
    actor_name: str,
    section: str,
    key: str,
    old_value: object,
    new_value: object,
    action: str,
) -> None:
    await _get_audit_log().log(
        guild_id=str(guild_id),
        actor_id=str(actor_id),
        actor_name=str(actor_name)[:128],
        source="discord",
        section=section,
        key=key,
        old_value=old_value,
        new_value=new_value,
        action=action,
    )


# ── Config access (dotted-path, backend-agnostic) ────────────────────────────────
# TheCodex keeps one document per guild split in two: structured top-level keys (the typed
# ``GuildConfig`` - ``roles``, ``wyr``, …) reached via ``get_config`` / ``save_config``, and
# flat "legacy/misc" keys reached via ``get_setting`` / ``set_setting``. The engine's config
# contract is a single dotted-path getter/setter, so these doers route a path to the right
# half by its head key: ``roles.admin_role_ids`` -> the typed store, ``hide_setup_guide`` ->
# the flat store. This seam adapter is what lets the shared resolver read ``roles.*`` (see
# ``resolve_panel_role`` above). Codex's structured writes normally flow through bot-specific
# action classes; the structured branch of ``config_set`` / ``config_unset`` exists so the
# generic engine doers honor the same contract.


def _dig(section, dotted: str, default):
    """Read a nested value from a structured section by a dotted sub-path."""
    cur = section
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return default
    return cur


def _bury(section: dict, dotted: str, value) -> None:
    """Write ``value`` into a structured section at a dotted sub-path, creating dicts."""
    parts = dotted.split(".")
    cur = section
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


async def config_get(guild_id: int, path: str, default=None):
    head, _, rest = path.partition(".")
    if head in _STRUCTURED_KEYS:
        cfg = await get_config(int(guild_id))
        section = getattr(cfg, head, None)
        if not rest:
            return section if section is not None else default
        return _dig(section, rest, default)
    cm = await get_config_manager()
    return await cm.get_setting(path, int(guild_id), default=default)


def _holds_greeting(path: str) -> bool:
    """Whether a write to ``path`` would reach the greeting's content: one of its fields, a
    path inside one, or the whole ``new_members`` section it is stored in. Only the publishing
    screen may write it (``storage/settings/publishing.py``)."""
    return any(paths_overlap(path, own) for own in GREETING.paths)


async def config_set(guild_id: int, path: str, value) -> bool:
    if _holds_greeting(path):
        logger.error("Refused to set %s: it holds the greeting's content", path)
        return False
    head, _, rest = path.partition(".")
    if head in _STRUCTURED_KEYS:
        cm = await get_config_manager()
        cfg = await cm.get_config(int(guild_id))
        if not rest:
            setattr(cfg, head, value)
        else:
            section = getattr(cfg, head, None)
            if not isinstance(section, dict):
                return False
            _bury(section, rest, value)
        return await cm.save_config(cfg)
    cm = await get_config_manager()
    return await cm.set_setting(path, value, int(guild_id))


async def config_unset(guild_id: int, path: str) -> bool:
    if _holds_greeting(path):
        logger.error("Refused to unset %s: it holds the greeting's content", path)
        return False
    head, _, rest = path.partition(".")
    if head in _STRUCTURED_KEYS:
        cm = await get_config_manager()
        cfg = await cm.get_config(int(guild_id))
        if not rest:
            # Unset a whole structured section -> reset it to its declared default,
            # rather than silently doing nothing and returning success.
            default_cfg = GuildConfig(guild_id=int(guild_id))
            setattr(cfg, head, getattr(default_cfg, head))
        else:
            section = getattr(cfg, head, None)
            if isinstance(section, dict):
                parts = rest.split(".")
                cur = section
                for part in parts[:-1]:
                    cur = cur.get(part) if isinstance(cur, dict) else None
                    if not isinstance(cur, dict):
                        return True  # nothing to unset - treat as done
                cur.pop(parts[-1], None)
        return await cm.save_config(cfg)
    cm = await get_config_manager()
    # $unset (not a null write) so the key reads back as its default.
    return await cm.unset_setting(path, int(guild_id))


# ── Collection access ───────────────────────────────────────────────────────────
# ``collection`` is a registry key (storage/settings/collections.py). The two reads serve
# Suggestions > Export; a failed read raises, so it is never shown as "nothing to export".
# The writes below stay inert: no screen of TheCodex's panel calls them.

def _cm(collection: str):
    from storage.settings.collections import db_manager
    return db_manager.get_collection_manager(collection)


async def db_find(collection: str, query: dict, *, sort=None, limit: int | None = None) -> list[dict]:
    return await _cm(collection).find_many(query, sort=sort, limit=limit)


async def db_count(collection: str, query: dict) -> int:
    return await _cm(collection).count_documents(query)


async def db_delete_one(collection: str, query: dict) -> bool:
    return False


async def db_delete_many(collection: str, query: dict) -> int:
    return 0


async def db_update_one(collection: str, query: dict, update: dict, *, upsert: bool = False) -> bool:
    return False


async def db_insert_one(collection: str, doc: dict):
    return None
