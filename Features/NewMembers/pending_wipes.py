"""Departed servers waiting out the grace window before their data is wiped.

When the bot is removed from a server, that server's stored data is wiped 24
hours later unless the bot is added back first. The schedule used to be an
in-memory task only, so a restart in those 24 hours forgot it and the data was
kept forever. It is now one document per guild in
``Settings.PendingGuildWipes``:

    {guild_id, guild_name, removed_at, due_at, started_at?}

A server the bot was removed from while it was offline, or one left over from
an earlier removal, gets the same record with a 48 hour due time from the moment
it is found (``GuildEventHandler.reconcile_departed_guilds``); ``removed_at`` is
then when it was found.

The document is the promise to wipe. It is written when the bot leaves, read
back at startup (an overdue wipe then runs promptly), deleted when the bot
rejoins BEFORE the wipe starts, and deleted by the wipe itself as its last
step. ``started_at`` marks a wipe whose delete phase has begun. The rule it
serves: data is never deleted from a server the bot is in, except by the one
delete pass that was already running when the bot was added back. So a rejoin
lets that pass finish and then drops the record, a restart drops it when the
bot is back in the server, and only a server the bot is still gone from has
its wipe finished. There is deliberately no TTL on
it: an expiring promise would quietly turn back into "kept forever".

Whether the bot is really gone is NOT decided from this document. The caller
checks Discord again immediately before wiping (see
``GuildEventHandler._run_due_wipe``); this store only remembers what is due.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from storage.log import get_logger
from storage.settings.collections import db_manager

logger = get_logger("PendingGuildWipes")

_COLLECTION_KEY = "settings_pending_guild_wipes"


def aware(value: Optional[datetime]) -> Optional[datetime]:
    """Stored dates come back naive (UTC) from this client; compare them as UTC."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class PendingWipeStore:
    """The stored wipe schedule. Every write is a single atomic operation."""

    def __init__(self, collection=None):
        # Injected in tests; resolved from the shared manager otherwise.
        self._collection = collection

    @property
    def _col(self):
        if self._collection is not None:
            return self._collection
        return db_manager.get_collection_manager(_COLLECTION_KEY)

    async def schedule(self, guild_id, guild_name: str, due_at: datetime, *,
                       joined_at: Optional[datetime] = None,
                       now: Optional[datetime] = None) -> datetime:
        """Record that this guild's data is due to be wiped at ``due_at``.

        Returns the due time actually on file. Every removal gets the full grace
        window, so a record left over from an EARLIER absence is replaced with
        this one: a record whose due time has already passed (its rejoin failed
        to delete it), or one written before ``joined_at``, the bot's last join
        to this guild. A repeated removal event for the SAME absence keeps the
        record it already has (``$setOnInsert`` never moves a deadline that is
        still running). A record whose wipe has started (``started_at``) is never
        replaced: that wipe is finishing.
        """
        gid = str(guild_id)
        now = now or datetime.now(timezone.utc)
        fresh = {
            "guild_id": gid,
            "guild_name": guild_name,
            "removed_at": now,
            "due_at": due_at,
        }
        stale = [{"due_at": {"$lte": now}}]
        if joined_at is not None:
            stale.append({"removed_at": {"$lt": joined_at}})
        replaced = await self._col.collection.find_one_and_update(
            {"guild_id": gid, "started_at": None, "$or": stale},
            {"$set": fresh},
            return_document=ReturnDocument.AFTER,
        )
        if replaced is not None:
            return aware(replaced.get("due_at")) or due_at
        for attempt in (1, 2):
            try:
                doc = await self._col.collection.find_one_and_update(
                    {"guild_id": gid},
                    {"$setOnInsert": fresh},
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                )
                return aware(doc.get("due_at")) or due_at
            except DuplicateKeyError:
                if attempt == 2:
                    raise
        return due_at

    async def mark_started(self, guild_id, *, now: Optional[datetime] = None) -> bool:
        """Stamp ``started_at`` on the stored record, before anything is deleted.

        Update only, never an upsert: a record a rejoin has just removed must
        not come back, so the stamp is also the last word on whether the wipe
        may run. Only a record that is actually due (or already started, when a
        wipe is resumed) is stamped, so a fresh removal's record, with its full
        24 hours still to run, is never claimed by an older timer, for example
        one left running in the previous process during a deploy. Returns False
        when nothing was stamped: the caller must then delete nothing.
        """
        now = now or datetime.now(timezone.utc)
        stamped = await self._col.collection.find_one_and_update(
            {"guild_id": str(guild_id),
             "$or": [{"due_at": {"$lte": now}}, {"started_at": {"$ne": None}}]},
            {"$set": {"started_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return stamped is not None

    async def get(self, guild_id) -> Optional[dict]:
        return await self._col.find_one({"guild_id": str(guild_id)})

    async def all(self) -> List[dict]:
        return await self._col.find_many({}, sort=[("due_at", 1)])

    async def remove(self, guild_id) -> bool:
        """Forget a pending wipe (the bot rejoined, or the wipe finished)."""
        return await self._col.delete_one({"guild_id": str(guild_id)})

    async def remove_unstarted(self, guild_id) -> bool:
        """Cancel a pending wipe that has NOT started deleting (a rejoin).

        One conditional delete, so a wipe that started in the meantime keeps
        its record and is finished rather than abandoned half way.
        """
        return await self._col.delete_one({"guild_id": str(guild_id), "started_at": None})
