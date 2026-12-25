"""
Color Set Actions - the bot's door to the Color Set system's database I/O.

The reads and writes of the two Color Set collections themselves live in
``storage/settings/color_store.py`` (round G3b step 2, 2026-12-23), shared with the
dashboard process. Each method here hands the store the raw collections behind the bot's
collection managers:
  - color_color_sets
  - color_color_set_assignments
and keeps its own error handling: a failure is logged here and answered as None / False /
[] (``is_seeded`` answers True), exactly as before the store existed.

Colors are stored and returned as list[dict] with keys:
  {"name": str, "value": int}  - name is the admin-given display label

The server default color, the seeding flag and the seeding itself stay here: they read and
write the guild config through ``GuildConfigManager``.
"""

from __future__ import annotations

from typing import Optional

from storage.log import get_logger
from storage.settings import color_store
# The starter palettes and the stored colors' shape are declared once with the rest of
# the Color Sets rules (round G3b step 1).
from storage.settings.color_rules import seed_presets

logger = get_logger("ColorSetActions")


def _collection(key: str):
    """The raw collection behind one of the bot's collection managers."""
    from storage.settings.collections import db_manager
    return db_manager.get_collection_manager(key).collection


async def tier_color_set_names(guild_id: int) -> Optional[dict[str, list[str]]]:
    """The names of the color sets given to each tier (``{tier: [names]}``), or None when
    they could not be read. Unlike ``ColorSetActions``' reads a failure is NOT answered as
    empty: the tier picker's Clear must tell "no set uses the tier" from "could not check"
    (owner ruling 2026-12-24, a tier still in use keeps its last role). A module function,
    not a ``ColorSetActions`` method, because that class's methods are pinned to the call
    log recorded before the store (``test_round_g3b2_codex.py``)."""
    try:
        return await color_store.tier_color_set_names(
            _collection("color_color_sets"), _collection("color_color_set_assignments"),
            guild_id,
        )
    except Exception as e:
        logger.error(f"tier_color_set_names failed for guild {guild_id}: {e}", exc_info=True)
        return None

class ColorSetActions:
    """Static async methods for managing Color Sets and their Assignments."""

    # ── Color Sets ─────────────────────────────────────────────────────────────

    @staticmethod
    async def list_color_sets(guild_id: int) -> list[dict]:
        """Return all color sets for a guild, sorted by name."""
        try:
            return await color_store.list_color_sets(_collection("color_color_sets"), guild_id)
        except Exception as e:
            logger.error(f"list_color_sets failed for guild {guild_id}: {e}", exc_info=True)
            return []

    @staticmethod
    async def get_color_set(guild_id: int, set_id: str) -> Optional[dict]:
        """Return a single color set by its string ID, or None if not found."""
        try:
            return await color_store.get_color_set(_collection("color_color_sets"), guild_id, set_id)
        except Exception as e:
            logger.error(f"get_color_set failed for {set_id}: {e}", exc_info=True)
            return None

    @staticmethod
    async def create_color_set(
        guild_id: int,
        name: str,
        description: str,
        colors: list[dict],
    ) -> Optional[str]:
        """Create a new color set. Returns the new set_id string, or None on failure.

        colors: list of {"name": str, "value": int} dicts.
        """
        try:
            # The store stamps created_at and updated_at, as create_one did.
            return await color_store.create_color_set(
                _collection("color_color_sets"), guild_id, name, description, colors,
            )
        except Exception as e:
            logger.error(f"create_color_set failed for guild {guild_id}: {e}", exc_info=True)
            return None

    @staticmethod
    async def update_color_set_colors(
        guild_id: int,
        set_id: str,
        colors: list[dict],
    ) -> bool:
        """Replace the colors list on an existing color set.

        colors: list of {"name": str, "value": int} dicts.
        """
        try:
            # The store adds updated_at to the $set, as update_one did.
            return await color_store.update_color_set_colors(
                _collection("color_color_sets"), guild_id, set_id, colors,
            )
        except Exception as e:
            logger.error(f"update_color_set_colors failed for {set_id}: {e}", exc_info=True)
            return False

    @staticmethod
    async def delete_color_set(guild_id: int, set_id: str) -> bool:
        """Delete a color set and all its assignments."""
        try:
            # The store removes all assignments for this set first, then the set.
            return await color_store.delete_color_set(
                _collection("color_color_sets"), _collection("color_color_set_assignments"),
                guild_id, set_id,
            )
        except Exception as e:
            logger.error(f"delete_color_set failed for {set_id}: {e}", exc_info=True)
            return False

    # ── Assignments ────────────────────────────────────────────────────────────

    @staticmethod
    async def list_assignments(
        guild_id: int,
        set_id: Optional[str] = None,
    ) -> list[dict]:
        """Return all assignments for a guild, optionally filtered by set_id."""
        try:
            return await color_store.list_assignments(
                _collection("color_color_set_assignments"), guild_id, set_id,
            )
        except Exception as e:
            logger.error(f"list_assignments failed for guild {guild_id}: {e}", exc_info=True)
            return []

    @staticmethod
    async def upsert_assignment(
        guild_id: int,
        set_id: str,
        target_type: str,
        target_id: str,
    ) -> bool:
        """Create or update an assignment (unique per guild+set+target).

        Always stores override_mode="additive" - the system is always-additive.
        The field is preserved in the schema for backwards compatibility with
        existing documents, but the resolver ignores it.
        """
        try:
            # An upsert; the store adds updated_at to the $set, as update_one did.
            return await color_store.upsert_assignment(
                _collection("color_color_set_assignments"), guild_id, set_id, target_type, target_id,
            )
        except Exception as e:
            logger.error(f"upsert_assignment failed: {e}", exc_info=True)
            return False

    @staticmethod
    async def delete_assignment(
        guild_id: int,
        set_id: str,
        target_type: str,
        target_id: str,
    ) -> bool:
        """Delete a specific assignment."""
        try:
            return await color_store.delete_assignment(
                _collection("color_color_set_assignments"), guild_id, set_id, target_type, target_id,
            )
        except Exception as e:
            logger.error(f"delete_assignment failed: {e}", exc_info=True)
            return False

    # ── Server Default Color ───────────────────────────────────────────────────

    @staticmethod
    async def get_default_color(guild_id: int) -> Optional[int]:
        """Return the server default color int for this guild, or None if not set."""
        try:
            from storage.settings.config_manager import get_config
            config = await get_config(guild_id)
            return config.embed["default_color"]
        except Exception as e:
            logger.error(f"get_default_color failed for guild {guild_id}: {e}", exc_info=True)
            return None

    @staticmethod
    async def set_default_color(guild_id: int, color: int) -> bool:
        """Set (or update) the server default color for this guild. Cannot be cleared."""
        try:
            from storage.settings.config_manager import get_guild_config_manager
            manager = await get_guild_config_manager()
            config = await manager.get_config(guild_id)
            config.embed["default_color"] = color
            return await manager.save_config(config)
        except Exception as e:
            logger.error(f"set_default_color failed for guild {guild_id}: {e}", exc_info=True)
            return False

    # ── Seeding ─────────────────────────────────────────────────────────────────

    @staticmethod
    async def seed_default_sets(
        guild_id: int,
        server_default_color: Optional[int] = None,
    ) -> int:
        """Seed default color sets for a guild on first open.

        Creates 5 tier-assigned sets and 3 unassigned sets (Celestial, Nature, Prism).
        Tier-assigned sets are linked to their corresponding tier automatically.
        Unassigned sets are created but left for the admin to assign manually.
        Skips any color whose value equals the server default color (the sets and
        their order are ``seed_presets``, from ``DEFAULT_TIER_PRESETS``).
        Returns the number of sets successfully created.
        """
        created = 0
        for preset in seed_presets(server_default_color):
            set_id = await ColorSetActions.create_color_set(
                guild_id,
                preset["name"],
                preset["description"],
                preset["colors"],
            )
            if set_id:
                if preset.get("tier"):
                    await ColorSetActions.upsert_assignment(
                        guild_id, set_id, "tier", preset["tier"]
                    )
                created += 1
        logger.info(f"Seeded {created} default color sets for guild {guild_id}")
        return created

    @staticmethod
    async def is_seeded(guild_id: int) -> bool:
        """Whether this guild's default color sets have already been seeded."""
        try:
            from storage.settings.config_manager import get_config
            config = await get_config(guild_id)
            return bool(config.color_tiers_seeded)
        except Exception as e:
            logger.error(f"is_seeded failed for guild {guild_id}: {e}", exc_info=True)
            # Report "already seeded" on error so a read failure can never cause
            # duplicate sets to be created.
            return True

    @staticmethod
    async def _mark_seeded(guild_id: int) -> bool:
        """Record that this guild's default color sets have been seeded."""
        try:
            from storage.settings.config_manager import get_guild_config_manager
            manager = await get_guild_config_manager()
            config = await manager.get_config(guild_id)
            config.color_tiers_seeded = True
            return await manager.save_config(config)
        except Exception as e:
            logger.error(f"_mark_seeded failed for guild {guild_id}: {e}", exc_info=True)
            return False

    @staticmethod
    async def ensure_seeded(guild_id: int) -> int:
        """Seed the default color sets once per guild. Returns the number created.

        Idempotent in two ways: the ``color_tiers_seeded`` config flag short-circuits
        repeat calls, and a guild that already has sets is marked seeded WITHOUT
        creating any - so a guild whose sets predate this flag is never duplicated.
        """
        if await ColorSetActions.is_seeded(guild_id):
            return 0

        if await ColorSetActions.list_color_sets(guild_id):
            await ColorSetActions._mark_seeded(guild_id)
            return 0

        default_color = await ColorSetActions.get_default_color(guild_id)
        created = await ColorSetActions.seed_default_sets(guild_id, default_color)
        await ColorSetActions._mark_seeded(guild_id)
        return created

    # ── Convenience ────────────────────────────────────────────────────────────

    @staticmethod
    async def get_resolution_data(guild_id: int) -> tuple[list[dict], list[dict]]:
        """Fetch all data needed for conflict detection and resolution.

        Returns:
            (color_sets, assignments) - both as flat dicts.
        """
        sets = await ColorSetActions.list_color_sets(guild_id)
        assignments = await ColorSetActions.list_assignments(guild_id)
        return sets, assignments
