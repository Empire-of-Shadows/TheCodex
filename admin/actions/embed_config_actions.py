"""
Embed Config Actions - Business logic for embed configuration via admin panel.

All read/write goes through storage.config_manager (GuildConfigManager).
All embed settings live inside config.embed on the GuildConfig dataclass:
  embed.role_tier          - role-to-tier mapping
  embed.description_limits - default_limit, tier_limits
  embed.feature_access     - feature -> [tier_names]
  embed.free_color_access  - bool, guild-wide opt-out from color restrictions
  embed.channels           - where members may use and post embeds (mode + channel ids)
  embed.ping_rules         - who may ping whom in a Components message
  embed.never_ping         - roles and members nobody may ping in one
  embed.ping_channels      - where members' pings may notify others (as embed.channels)

``feature_access`` values are TIER NAMES, never role IDs. The old
``set_feature_roles`` writer stored role-id strings into the same slot, which no
reader ever understood; it had no callers and was removed 2026-08-12.

Member-selectable colors are NOT here: they live in the Color Set collections
(``admin/actions/color_set_actions.py``). The old ``embed.color_tiers`` dict this module
used to manage was superseded by that system and is removed by migration m12.

``free_color_access`` has no panel node of its own: its admin surface is the
Free colors Enable / Disable in the Color Sets section (``color_set_nodes.py``), which calls
the getter/setter below.
"""

from typing import Any, Callable, Dict, List, Optional, Tuple

from storage.settings.embed_rules import (
    CHANNEL_MODES,
    DEFAULT_DESCRIPTION_LIMIT,
    EMBED_CHANNELS_MAX,
    PING_PICKS_MAX,
    TIERS,
    PingRule,
    never_ping_view,
    read_channel_list,
    read_never_ping,
    read_ping_rules,
)


async def _get_gcm():
    """Get the global GuildConfigManager instance."""
    from storage.settings.config_manager import get_guild_config_manager
    return await get_guild_config_manager()


class EmbedConfigActions:
    """Static async methods for managing embed configuration."""

    # ── Role Tier Mapping ────────────────────────────────────────────
    # Stored at embed.role_tier inside GuildConfig.

    # Predefined tier names (up to 5), declared once in storage/settings/embed_rules.py
    TIER_NAMES = list(TIERS)

    @staticmethod
    async def get_role_tier_mapping(guild_id: int) -> Dict[str, list]:
        """Get the full role-to-tier mapping for a guild."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        return config.embed.get("role_tier", {})

    @staticmethod
    async def has_any_tier_configured(guild_id: int) -> bool:
        """Return True if at least one role has been assigned to any tier."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        return bool(config.embed.get("role_tier", {}))

    @staticmethod
    async def get_tier_to_role_mapping(guild_id: int) -> Dict[str, Optional[int]]:
        """Get an inverted mapping of tier_name -> role_id (or None if unassigned)."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        mapping = config.embed.get("role_tier", {})
        tier_to_role: Dict[str, Optional[int]] = {t: None for t in EmbedConfigActions.TIER_NAMES}
        for role_id_str, tiers in mapping.items():
            for tier in tiers:
                if tier in tier_to_role:
                    tier_to_role[tier] = int(role_id_str)
        return tier_to_role

    @staticmethod
    async def assign_tier_to_role(guild_id: int, tier_name: str, role_id: int) -> bool:
        """Assign a tier to a role, ensuring 1:1 mapping (removes tier from any other role first)."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        mapping = config.embed.get("role_tier", {})
        # Remove this tier from any existing role
        for rid_str in list(mapping.keys()):
            if tier_name in mapping[rid_str]:
                mapping[rid_str].remove(tier_name)
                if not mapping[rid_str]:
                    del mapping[rid_str]
        # Assign the tier to the new role
        role_id_str = str(role_id)
        mapping.setdefault(role_id_str, [])
        if tier_name not in mapping[role_id_str]:
            mapping[role_id_str].append(tier_name)
        config.embed["role_tier"] = mapping
        return await gcm.save_config(config)

    @staticmethod
    async def clear_tier(guild_id: int, tier_name: str) -> bool:
        """Remove a tier assignment (unassign from whatever role it's on)."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        mapping = config.embed.get("role_tier", {})
        for rid_str in list(mapping.keys()):
            if tier_name in mapping[rid_str]:
                mapping[rid_str].remove(tier_name)
                if not mapping[rid_str]:
                    del mapping[rid_str]
        config.embed["role_tier"] = mapping
        return await gcm.save_config(config)

    @staticmethod
    async def set_role_tiers(guild_id: int, role_id: int, tiers: List[str]) -> bool:
        """Set tiers for a specific role."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        mapping = config.embed.get("role_tier", {})
        mapping[str(role_id)] = tiers
        config.embed["role_tier"] = mapping
        return await gcm.save_config(config)

    @staticmethod
    async def set_roles_for_tier(guild_id: int, tier_name: str, role_ids: List[int]) -> bool:
        """Replace all role assignments for a specific tier (many-to-many).

        Removes tier_name from every role that currently has it, then adds it
        to each role in role_ids.  Other tiers on those roles are untouched.
        """
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        mapping = config.embed.get("role_tier", {})
        # Strip tier from all current holders
        for rid_str in list(mapping.keys()):
            if tier_name in mapping[rid_str]:
                mapping[rid_str].remove(tier_name)
                if not mapping[rid_str]:
                    del mapping[rid_str]
        # Assign tier to each selected role
        for role_id in role_ids:
            role_id_str = str(role_id)
            mapping.setdefault(role_id_str, [])
            if tier_name not in mapping[role_id_str]:
                mapping[role_id_str].append(tier_name)
        config.embed["role_tier"] = mapping
        return await gcm.save_config(config)

    @staticmethod
    async def remove_role_tier(guild_id: int, role_id: int) -> bool:
        """Remove a role from the tier mapping."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        mapping = config.embed.get("role_tier", {})
        mapping.pop(str(role_id), None)
        config.embed["role_tier"] = mapping
        return await gcm.save_config(config)

    # ── Description Limits ───────────────────────────────────────────

    # The per-role limits (``limits``, with their writer ``set_description_limit`` and
    # ``remove_limit``, which nothing called) are gone since round H1 (2026-12-23, owner
    # ruling "remove it"); migration m23 unsets the stored key.
    _DL_DEFAULT = {"default_limit": DEFAULT_DESCRIPTION_LIMIT}

    @staticmethod
    async def get_description_limits(guild_id: int) -> Dict[str, Any]:
        """Get all description limits for a guild."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        data = dict(config.embed.get("description_limits", EmbedConfigActions._DL_DEFAULT))
        data.setdefault("tier_limits", {})
        return data

    @staticmethod
    async def set_default_limit(guild_id: int, limit: int) -> bool:
        """Set the default description limit."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        limits_data = dict(config.embed.get("description_limits", EmbedConfigActions._DL_DEFAULT))
        limits_data["default_limit"] = limit
        config.embed["description_limits"] = limits_data
        return await gcm.save_config(config)

    @staticmethod
    async def set_tier_description_limit(guild_id: int, tier_name: str, limit: int) -> bool:
        """Set a description limit for a specific tier."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        limits_data = dict(config.embed.get("description_limits", EmbedConfigActions._DL_DEFAULT))
        limits_data.setdefault("tier_limits", {})[tier_name] = limit
        config.embed["description_limits"] = limits_data
        return await gcm.save_config(config)

    @staticmethod
    async def remove_tier_description_limit(guild_id: int, tier_name: str) -> bool:
        """Remove a tier-specific description limit."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        limits_data = dict(config.embed.get("description_limits", EmbedConfigActions._DL_DEFAULT))
        limits_data.get("tier_limits", {}).pop(tier_name, None)
        config.embed["description_limits"] = limits_data
        return await gcm.save_config(config)

    # ── Feature Access ───────────────────────────────────────────────

    @staticmethod
    async def get_feature_access(guild_id: int) -> Dict[str, list]:
        """Get feature access config for a guild."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        return config.embed.get("feature_access", {})

    @staticmethod
    async def set_feature_tiers(guild_id: int, feature: str, tier_names: List[str]) -> bool:
        """Set which tiers can access a feature (stores tier name strings)."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        features = dict(config.embed.get("feature_access", {}))
        features[feature] = list(tier_names)
        config.embed["feature_access"] = features
        return await gcm.save_config(config)

    @staticmethod
    async def get_roles_for_tier(guild_id: int, tier_name: str) -> list:
        """Get role IDs currently assigned to a specific tier."""
        mapping = await EmbedConfigActions.get_role_tier_mapping(guild_id)
        return [int(rid_str) for rid_str, tiers in mapping.items() if tier_name in tiers]

    @staticmethod
    async def get_tiers_for_feature(guild_id: int, feature: str) -> list:
        """Get tier names currently granted access to a specific feature."""
        features = await EmbedConfigActions.get_feature_access(guild_id)
        return list(features.get(feature, []))

    @staticmethod
    async def remove_feature(guild_id: int, feature: str) -> bool:
        """Remove a feature from the access list."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        features = dict(config.embed.get("feature_access", {}))
        features.pop(feature, None)
        config.embed["feature_access"] = features
        return await gcm.save_config(config)

    # ── Embed Channels ───────────────────────────────────────────────
    # Stored at embed.channels as {"mode": "only" | "except", "ids": [ids as text]}
    # (owner ruling 2026-12-29). No id listed is every channel, so a server that never
    # set it needs no migration. Read through embed_rules.read_embed_channels.

    # Ping Channels (embed.ping_channels) is the same setting for pings: ``key``.

    @staticmethod
    async def get_embed_channel_mode(guild_id: int, key: str = "channels") -> str:
        """How the list works: ``only`` or ``except``."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        return read_channel_list(config.embed, key).mode

    @staticmethod
    async def get_embed_channel_ids(guild_id: int, key: str = "channels") -> List[int]:
        """The listed channels, the deleted ones included. Read past the cache: a pick is
        merged over it (``PanelNode.merge_picks``)."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id, use_cache=False)
        return [int(i) for i in read_channel_list(config.embed, key).ids if i.isdigit()]

    @staticmethod
    async def embed_channels_readable(guild_id: int, key: str = "channels") -> bool:
        """False when what is stored is damaged, which closes every channel to members."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        return read_channel_list(config.embed, key).readable

    @staticmethod
    async def set_embed_channel_mode(guild_id: int, mode: str, key: str = "channels") -> bool:
        """Change how the list works; the list stays, a damaged one as it is stored, so it
        stays closed instead of turning into an empty (open) one."""
        if mode not in CHANNEL_MODES:
            return False

        def change(stored):
            found = read_channel_list({key: stored}, key)
            if found.readable:
                return {"mode": mode, "ids": list(found.ids)}
            ids = stored.get("ids") if isinstance(stored, dict) else None
            return {"mode": mode, "ids": ids or None}   # an empty list would be every channel

        return await EmbedConfigActions._change(guild_id, key, change)

    @staticmethod
    async def set_embed_channel_ids(guild_id: int, channel_ids: List[int],
                                    key: str = "channels",
                                    was: Optional[List[int]] = None) -> bool:
        """Replace the list; how it works stays. ``was``: the listed channels the new list was
        made from; False, and nothing is written, once others are stored."""
        ids = list(dict.fromkeys(str(int(i)) for i in channel_ids))
        if len(ids) > EMBED_CHANNELS_MAX:
            return False

        def change(stored):
            found = read_channel_list({key: stored}, key)
            if was is not None and [int(i) for i in was] != [int(i) for i in found.ids]:
                return None
            return {"mode": found.mode, "ids": ids}

        return await EmbedConfigActions._change(guild_id, key, change)

    # ── Never Ping ───────────────────────────────────────────────────
    # Stored at embed.never_ping as {"roles": [ids as text], "members": [ids as text]}
    # (owner ruling 2026-12-29).

    @staticmethod
    async def get_never_ping(guild_id: int) -> Dict[str, Any]:
        """``embed_rules.never_ping_view`` of what is stored: the readable ids, and
        ``damaged`` while something in it cannot be read. Read past the cache, as
        ``get_embed_channel_ids`` is."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id, use_cache=False)
        if read_never_ping(config.embed).readable:
            return never_ping_view(config.embed.get("never_ping") or {})
        return never_ping_view(config.embed.get("never_ping"))

    @staticmethod
    async def set_never_ping(guild_id: int, roles: List[str], members: List[str],
                             was: Optional[Tuple[List[str], List[str]]] = None) -> bool:
        """Replace the list. It holds 25 together, or as many as it already does. ``was``: the
        roles and members the new list was made from; False, and nothing is written, once
        others are stored."""
        new = {"roles": list(dict.fromkeys(map(str, roles))),
               "members": list(dict.fromkeys(map(str, members)))}

        def change(stored):
            had = never_ping_view(stored or {})
            if was is not None and [[int(i) for i in side] for side in was] != [
                    [int(i) for i in had[side]] for side in ("roles", "members")]:
                return None
            if (len(new["roles"]) + len(new["members"])
                    > max(PING_PICKS_MAX, len(had["roles"]) + len(had["members"]))):
                return None
            return new

        return await EmbedConfigActions._change(guild_id, "never_ping", change)

    # ── Ping Rules ───────────────────────────────────────────────────
    # Stored at embed.ping_rules as a list (embed_rules.read_ping_rules).

    @staticmethod
    async def get_ping_rules(guild_id: int, *, fresh: bool = False) -> List[PingRule]:
        """The rules in their order, the damaged ones included."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id, use_cache=not fresh)
        return read_ping_rules(config.embed)

    @staticmethod
    async def change_ping_rules(guild_id: int, change: Callable[[Any], list]) -> bool:
        """Write ``change(<what is stored>)`` (``_change``). ``change`` raises
        ``EmbedSaveRefused`` to refuse."""
        return await EmbedConfigActions._change(guild_id, "ping_rules", change)

    @staticmethod
    async def _change(guild_id: int, key: str, change: Callable[[Any], Any]) -> bool:
        """Write ``change(<what is stored>)`` at ``embed.<key>``. The write lands only while the
        stored value is still the one ``change`` was given, and is tried again on the new one
        otherwise, so two admins never undo each other. ``change`` answers None to write
        nothing. False: that, or the settings could not be read or written."""
        gcm = await _get_gcm()
        path = f"embed.{key}"
        for _ in range(3):
            config = await gcm.get_config(guild_id, use_cache=False)
            if getattr(config, "_load_failed", False):
                return False
            stored = config.embed.get(key)
            new = change(stored)
            if new is None:
                return False
            if getattr(config, "_loaded_snapshot", None) is None:
                # No settings saved for this server yet: start them from the defaults, so the
                # write below compares here too. Changes nothing somebody saved meanwhile.
                await gcm.save_config(config)
            if await gcm.set_if(guild_id, {path: new}, {path: stored}):
                return True
        return False

    @staticmethod
    async def settings_unreadable(guild_id: int) -> bool:
        """True while the database does not answer: what the getters say then is only the
        defaults, and a screen must not show it as what is stored."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id, use_cache=False)
        return bool(getattr(config, "_load_failed", False))

    # ── Free Color Access ────────────────────────────────────────────
    # Stored at embed.free_color_access. Missing reads as False, so no migration
    # is needed to introduce it: colors follow the color-set assignments unless
    # an admin deliberately opens them up to everyone.

    @staticmethod
    async def get_free_color_access(guild_id: int) -> bool:
        """Whether every member may use any hex color in this guild."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        return bool(config.embed.get("free_color_access", False))

    @staticmethod
    async def set_free_color_access(guild_id: int, enabled: bool) -> bool:
        """Open embed colors up to everyone, or put them back behind the palettes."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        config.embed["free_color_access"] = bool(enabled)
        return await gcm.save_config(config)

    # ── Status / Overview ────────────────────────────────────────────

    @staticmethod
    async def get_overview(guild_id: int) -> Dict[str, Any]:
        """Get a detailed summary of all embed config for a guild."""
        from .color_set_actions import ColorSetActions
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)

        # Role tier mapping - invert to {tier_name: [role_id, ...]}
        raw_mapping = config.embed.get("role_tier", {})
        tier_roles: Dict[str, List[int]] = {t: [] for t in EmbedConfigActions.TIER_NAMES}
        for role_id_str, tiers in raw_mapping.items():
            for t in tiers:
                if t in tier_roles:
                    tier_roles[t].append(int(role_id_str))

        # Description limits
        limits = config.embed.get(
            "description_limits", {"default_limit": DEFAULT_DESCRIPTION_LIMIT})

        # Feature access
        features: Dict[str, list] = config.embed.get("feature_access", {})

        # Color sets with per-set assignment details
        color_sets = await ColorSetActions.list_color_sets(guild_id)
        all_assignments = await ColorSetActions.list_assignments(guild_id)
        assignments_by_set: Dict[str, list] = {}
        for a in all_assignments:
            assignments_by_set.setdefault(a["color_set_id"], []).append(a)

        color_set_summaries = [
            {
                "name": cs["name"],
                "color_count": len(cs.get("colors", [])),
                "assignments": assignments_by_set.get(cs["set_id"], []),
            }
            for cs in color_sets
        ]

        return {
            "setup_complete": config.setup_complete,
            "tier_roles": tier_roles,
            "default_limit": limits.get("default_limit", DEFAULT_DESCRIPTION_LIMIT),
            "tier_limits": limits.get("tier_limits", {}),
            "color_sets": color_set_summaries,
            "feature_access": features,
            "free_color_access": bool(config.embed.get("free_color_access", False)),
        }

    # -- Enabled toggle --------------------------------------------------

    @staticmethod
    async def get_enabled(guild_id: int) -> bool:
        """Get whether Embed creation is enabled for a guild."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        return config.embed.get("enabled", False)

    @staticmethod
    async def set_enabled(guild_id: int, enabled: bool) -> bool:
        """Enable or disable Embed creation for a guild."""
        gcm = await _get_gcm()
        config = await gcm.get_config(guild_id)
        config.embed["enabled"] = enabled
        return await gcm.save_config(config)
