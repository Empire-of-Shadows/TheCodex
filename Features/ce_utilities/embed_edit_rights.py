"""Who may edit an embed they made, for one hour after making it.

A member who builds an embed with ``/embed create`` may change it with
``/embed edit`` for ``EDIT_WINDOW_SECONDS`` afterwards; admins may edit any of
the bot's embeds at any time. The right used to live in a process dict, so a
restart inside that hour told the member their session had expired. It is now
one document per posted embed in ``Settings.EmbedEditRights``:

    {message_id, guild_id, user_id, expires_at, expire_at}

``expires_at`` (integer Unix seconds) is what ``/embed edit`` compares;
``expire_at`` (a BSON date, ``expireAfterSeconds=0`` TTL index) only lets Mongo
clear the record afterwards. TTL deletion lags, so the check never relies on
the document being gone.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Optional

from pymongo.errors import DuplicateKeyError

from storage.log import get_logger
from storage.settings.collections import db_manager

logger = get_logger("EmbedEditRights")

#: How long the member who made an embed may edit it.
EDIT_WINDOW_SECONDS = 3600

#: A builder opened inside the hour may still be saved this long after it, so
#: the Save press is not refused on a builder opened in the hour's last minutes.
#: ``/embed edit`` itself compares ``expires_at`` and stays exact; this only
#: delays when the record is REMOVED (the TTL date and ``purge_expired``), so
#: the Save check still finds it.
SAVE_GRACE_SECONDS = 15 * 60

_COLLECTION_KEY = "embed_edit_rights"


class EmbedEditRights:
    """The stored edit rights. Every write is a single atomic operation."""

    def __init__(self, collection=None):
        # Injected in tests; resolved from the shared manager otherwise.
        self._collection = collection

    @property
    def _col(self):
        if self._collection is not None:
            return self._collection
        return db_manager.get_collection_manager(_COLLECTION_KEY)

    async def grant(self, message_id, user_id, guild_id=None, *,
                    now: Optional[float] = None) -> None:
        """Let ``user_id`` edit the embed at ``message_id`` for the next hour."""
        now = time.time() if now is None else now
        expires_at = int(now + EDIT_WINDOW_SECONDS)
        update = {"$set": {
            "message_id": str(message_id),
            "guild_id": str(guild_id) if guild_id is not None else None,
            "user_id": str(user_id),
            "expires_at": expires_at,
            "expire_at": datetime.fromtimestamp(expires_at + SAVE_GRACE_SECONDS, tz=timezone.utc),
        }}
        for attempt in (1, 2):
            try:
                await self._col.update_one({"message_id": str(message_id)}, update, upsert=True)
                return
            except DuplicateKeyError:
                # Two grants for one embed raced to create the document (the
                # unique message_id index); the loser lands as an update.
                if attempt == 2:
                    raise

    async def get(self, message_id) -> Optional[dict]:
        """The stored right for this embed, expired or not (the caller decides)."""
        return await self._col.find_one({"message_id": str(message_id)})

    async def revoke(self, message_id) -> None:
        await self._col.delete_one({"message_id": str(message_id)})

    async def purge_expired(self, *, now: Optional[float] = None) -> int:
        """Delete rights whose hour and Save grace are over. TTL does this too, only later."""
        now = time.time() if now is None else now
        return await self._col.delete_many({"expires_at": {"$lte": int(now) - SAVE_GRACE_SECONDS}})


edit_rights = EmbedEditRights()
