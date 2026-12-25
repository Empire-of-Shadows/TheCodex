"""Color Sets storage, one copy for the bot and the dashboard (bot-owned seam, round G3b
step 2, 2026-12-23).

Every read and write of the two Color Sets collections, ``Settings.ColorSets`` (registry
key ``color_color_sets``) and ``Settings.ColorSetAssignments``
(``color_color_set_assignments``), as functions that take the RAW async pymongo
collections. The bot hands in ``db_manager.get_collection_manager(key).collection``
(``admin/actions/color_set_actions.py`` ``ColorSetActions``, a thin delegate that keeps its
error handling); the dashboard, which never imports ``db_manager``, hands in
``dashboard/db.py`` ``color_sets()`` / ``color_set_assignments()``. Nothing here catches an
error: a failed call raises, and the caller decides what a failure means.

What the bot's collection manager (``storage/core/collection_manager.py``) did for these
calls is done here the same way, call for call, so the stored documents and the database
traffic are unchanged (pinned by ``test_round_g3b2_codex.py``, a call log recorded from
the code before this file):

- ``with_retry`` around each call: 3 tries for a write, 2 for a read, transient errors only.
- An insert stamps ``created_at`` then ``updated_at`` (two ``datetime.now(utc)`` calls, BSON
  dates) on the document itself; an update adds ``updated_at`` to its ``$set`` without
  touching the caller's dict.
- An update succeeds when it modified a document or upserted one; a delete when it deleted
  one; ``delete_many`` answers how many.
- A failed call logs one error line naming the collection, then raises.

One thing the manager did is not repeated: dropping the collection's entries from the bot's
read cache after a write. No code reads either collection through the cache (no read of
them passes a ``cache_key``, pinned by the same test), so there is never an entry to drop.

Also here: ``claim_seed_and_seed``, the starter palettes handed out at most once per server
for a writer that cannot use the bot's guild config manager (the dashboard). See its
docstring for how it relates to the panel's ``ensure_seeded``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from storage.core.collection_manager import with_retry
from storage.log import get_logger
from storage.settings.color_rules import TARGET_TIER, UNNAMED_SET, normalize_colors, seed_presets

logger = get_logger("ColorStore")


# -- The calls, as the collection manager made them ------------------------------------------


def _name(collection: Any) -> str:
    return getattr(collection, "name", "?")


@with_retry(max_retries=3)
async def _insert_one(collection: Any, document: dict) -> Any:
    """``CollectionManager.create_one``: stamp, insert, answer the inserted id."""
    try:
        document["created_at"] = datetime.now(tz=timezone.utc)
        document["updated_at"] = datetime.now(tz=timezone.utc)
        result = await collection.insert_one(document)
        return result.inserted_id
    except Exception as e:
        logger.error(f"Error creating document in {_name(collection)}: {e}")
        raise


@with_retry(max_retries=2)
async def _find_one(collection: Any, filter_dict: dict) -> Optional[dict]:
    """``CollectionManager.find_one`` without a cache key."""
    try:
        return await collection.find_one(filter_dict, None)
    except Exception as e:
        logger.error(f"Error finding document in {_name(collection)}: {e}")
        raise


@with_retry(max_retries=2)
async def _find_many(collection: Any, filter_dict: dict, sort: Optional[list] = None) -> list[dict]:
    """``CollectionManager.find_many`` without a cache key, a skip or a limit."""
    try:
        cursor = collection.find(filter_dict, None)
        if sort:
            cursor = cursor.sort(sort)
        return await cursor.to_list(length=None)
    except Exception as e:
        logger.error(f"Error finding documents in {_name(collection)}: {e}")
        raise


@with_retry(max_retries=3)
async def _update_one(collection: Any, filter_dict: dict, update: dict, upsert: bool = False) -> bool:
    """``CollectionManager.update_one``: ``updated_at`` joins the ``$set``; True when a
    document was modified or upserted."""
    try:
        stamped = dict(update)
        stamped["$set"] = {**stamped.get("$set", {}), "updated_at": datetime.now(tz=timezone.utc)}
        result = await collection.update_one(filter_dict, stamped, upsert=upsert)
        return result.modified_count > 0 or (upsert and result.upserted_id is not None)
    except Exception as e:
        logger.error(f"Error updating document in {_name(collection)}: {e}")
        raise


@with_retry(max_retries=3)
async def _delete_one(collection: Any, filter_dict: dict) -> bool:
    """``CollectionManager.delete_one``: True when a document was deleted."""
    try:
        result = await collection.delete_one(filter_dict)
        return result.deleted_count > 0
    except Exception as e:
        logger.error(f"Error deleting document from {_name(collection)}: {e}")
        raise


@with_retry(max_retries=3)
async def _delete_many(collection: Any, filter_dict: dict) -> int:
    """``CollectionManager.delete_many``: how many were deleted."""
    try:
        result = await collection.delete_many(filter_dict)
        return result.deleted_count
    except Exception as e:
        logger.error(f"Error deleting documents from {_name(collection)}: {e}")
        raise


# -- Color sets ------------------------------------------------------------------------------


def _set_out(doc: dict) -> dict:
    """A stored set as every reader sees it (colors normalized, the id as a string)."""
    return {
        "set_id": str(doc["_id"]),
        "name": doc.get("name", ""),
        "description": doc.get("description", ""),
        "colors": normalize_colors(doc.get("colors", [])),
        "created_at": doc.get("created_at"),
    }


async def list_color_sets(sets: Any, guild_id: Any) -> list[dict]:
    """The server's sets, sorted by name."""
    docs = await _find_many(sets, {"guild_id": str(guild_id)}, sort=[("name", 1)])
    return [_set_out(doc) for doc in docs]


async def get_color_set(sets: Any, guild_id: Any, set_id: str) -> Optional[dict]:
    """One set by its string id, or None when the server has no such set. An id that is
    not an ObjectId raises ``bson.errors.InvalidId``."""
    from bson import ObjectId

    doc = await _find_one(sets, {"_id": ObjectId(set_id), "guild_id": str(guild_id)})
    if not doc:
        return None
    return _set_out(doc)


async def create_color_set(sets: Any, guild_id: Any, name: str, description: str,
                           colors: list[dict]) -> str:
    """A new set (name and description trimmed); answers its id as a string. A name the
    server already uses raises ``DuplicateKeyError`` (the unique ``(guild_id, name)``
    index)."""
    inserted_id = await _insert_one(sets, {
        "guild_id": str(guild_id),
        "name": name.strip(),
        "description": description.strip(),
        "colors": colors,
    })
    return str(inserted_id)


async def update_color_set_colors(sets: Any, guild_id: Any, set_id: str,
                                  colors: list[dict]) -> bool:
    """Replace a set's colors; True when the set was changed."""
    from bson import ObjectId

    return await _update_one(
        sets,
        {"_id": ObjectId(set_id), "guild_id": str(guild_id)},
        {"$set": {"colors": colors}},
    )


async def update_color_set_colors_if(sets: Any, guild_id: Any, set_id: str,
                                     colors_before: list[dict],
                                     colors: list[dict]) -> Optional[bool]:
    """Replace a set's colors only while they are still ``colors_before`` (as
    ``normalize_colors`` reads them): the compare-and-set of the dashboard's save (round
    G3b step 4), so a change another admin made since the page's draft was judged is never
    written over.

    The set is read, its colors compared, and the write's filter carries the stored colors
    exactly as read (or "no colors field" when it had none), so a change that lands between
    the read and the write makes the write match nothing. Answers True when the set now
    holds ``colors`` (written here, or already so, which also covers a retried write that
    had landed), False when its colors changed underneath, None when the server has no such
    set. A failed call raises, as every call here does."""
    from bson import ObjectId

    query = {"_id": ObjectId(set_id), "guild_id": str(guild_id)}
    doc = await _find_one(sets, query)
    if not doc:
        return None
    current = normalize_colors(doc.get("colors", []))
    if current != colors_before:
        return current == colors
    guard = dict(query)
    guard["colors"] = doc["colors"] if "colors" in doc else {"$exists": False}
    if await _update_one(sets, guard, {"$set": {"colors": colors}}):
        return True
    doc = await _find_one(sets, query)
    if not doc:
        return None
    return normalize_colors(doc.get("colors", [])) == colors


async def delete_color_set(sets: Any, assignments: Any, guild_id: Any, set_id: str) -> bool:
    """Delete a set's assignments, then the set; True when the set was deleted."""
    from bson import ObjectId

    await _delete_many(assignments, {"guild_id": str(guild_id), "color_set_id": set_id})
    return await _delete_one(sets, {"_id": ObjectId(set_id), "guild_id": str(guild_id)})


# -- Assignments -----------------------------------------------------------------------------


async def list_assignments(assignments: Any, guild_id: Any,
                           set_id: Optional[str] = None) -> list[dict]:
    """The server's assignments, or one set's."""
    query: dict = {"guild_id": str(guild_id)}
    if set_id is not None:
        query["color_set_id"] = set_id
    docs = await _find_many(assignments, query)
    return [
        {
            "assignment_id": str(doc["_id"]),
            "color_set_id": doc.get("color_set_id", ""),
            "target_type": doc.get("target_type", ""),
            "target_id": doc.get("target_id", ""),
            "override_mode": doc.get("override_mode", "additive"),
        }
        for doc in docs
    ]


async def tier_color_set_names(sets: Any, assignments: Any, guild_id: Any) -> dict[str, list[str]]:
    """The names of the color sets given to each tier, ``{tier: [names]}``, the sets in
    name order as the panel lists them (an unnamed one as ``UNNAMED_SET``); the sets are
    read only when some assignment names a tier. An assignment whose set no longer exists
    gives nothing. Raises on a failed read, so a caller judging a tier's last role can
    fail closed (owner ruling 2026-12-24: a tier still in use keeps its last role); the
    panel's Clear and the dashboard's save both read through this."""
    tiered = [a for a in await list_assignments(assignments, guild_id)
              if a.get("target_type") == TARGET_TIER]
    if not tiered:
        return {}
    out: dict[str, list[str]] = {}
    for color_set in await list_color_sets(sets, guild_id):
        name = color_set.get("name") or UNNAMED_SET
        for a in tiered:
            if a.get("color_set_id") == color_set["set_id"]:
                out.setdefault(str(a.get("target_id")), []).append(name)
    return out


async def upsert_assignment(assignments: Any, guild_id: Any, set_id: str,
                            target_type: str, target_id: str) -> bool:
    """Give a set to a tier or a role (one assignment per server, set and target). Always
    stores ``override_mode: "additive"`` (the resolver ignores it). True when the
    assignment was created or changed; an existing one is changed by its new
    ``updated_at``."""
    return await _update_one(
        assignments,
        {
            "guild_id": str(guild_id),
            "color_set_id": set_id,
            "target_type": target_type,
            "target_id": target_id,
        },
        {
            "$set": {"override_mode": "additive"},
            "$setOnInsert": {
                "guild_id": str(guild_id),
                "color_set_id": set_id,
                "target_type": target_type,
                "target_id": target_id,
            },
        },
        upsert=True,
    )


async def delete_assignment(assignments: Any, guild_id: Any, set_id: str,
                            target_type: str, target_id: str) -> bool:
    """Take a set away from a tier or a role; True when there was such an assignment."""
    return await _delete_one(assignments, {
        "guild_id": str(guild_id),
        "color_set_id": set_id,
        "target_type": target_type,
        "target_id": target_id,
    })


# -- The starter palettes, claimed first -----------------------------------------------------


async def claim_seed(guild_config: Any, guild_id: Any) -> bool:
    """Mark the server's starter palettes as handed out, in one write that only lands
    while they were not: True for exactly one caller, however many race. The server's
    config document must exist (nothing is created here)."""
    return await _update_one(
        guild_config,
        {"guild_id": str(guild_id), "color_tiers_seeded": {"$ne": True}},
        {"$set": {"color_tiers_seeded": True}},
    )


async def claim_seed_and_seed(guild_config: Any, sets: Any, assignments: Any, guild_id: Any,
                              default_color: Optional[int]) -> int:
    """Hand the server its starter palettes at most once; answers how many sets were made.

    The claim comes first (``claim_seed``): only the caller whose claim changed the config
    document goes on, so two saves at once cannot both seed. A server that already holds
    any set is only marked, the panel's rule since the flag was introduced. Each preset is
    then created, and the tier presets given to their tier; a preset whose create fails
    (another writer took its name meanwhile) is skipped, as the panel's seeding skips it.
    The claim is not taken back when a create fails: the panel marks the server seeded
    after a failed seeding too, so neither surface ever seeds twice.

    Used by the dashboard, which writes the config document directly. The panel keeps its
    own ``ColorSetActions.ensure_seeded`` (read the flag through the bot's config cache,
    seed, then mark through ``GuildConfigManager``); the unique ``(guild_id, name)`` index
    keeps either from making a second copy of a preset when both seed at once.
    """
    if not await claim_seed(guild_config, guild_id):
        return 0
    if await _find_one(sets, {"guild_id": str(guild_id)}):
        return 0
    created = 0
    for preset in seed_presets(default_color):
        try:
            set_id = await create_color_set(
                sets, guild_id, preset["name"], preset["description"], preset["colors"],
            )
        except Exception as e:
            logger.error(f"Seeding {preset['name']!r} failed for guild {guild_id}: {e}")
            continue
        if preset.get("tier"):
            try:
                await upsert_assignment(assignments, guild_id, set_id, TARGET_TIER, preset["tier"])
            except Exception as e:
                logger.error(
                    f"Seeding the {preset['tier']} assignment of {preset['name']!r} failed "
                    f"for guild {guild_id}: {e}"
                )
        created += 1
    logger.info(f"Seeded {created} default color sets for guild {guild_id}")
    return created


__all__ = [
    "claim_seed",
    "claim_seed_and_seed",
    "create_color_set",
    "delete_assignment",
    "delete_color_set",
    "get_color_set",
    "list_assignments",
    "list_color_sets",
    "tier_color_set_names",
    "update_color_set_colors",
    "update_color_set_colors_if",
    "upsert_assignment",
]
