"""A member's unfinished embed, kept while they build it.

The embed builder (``/embed create`` and ``/embed edit``) is one private reply
that is edited in place. In a busy channel that reply scrolls away, and a
restart forgets anything held in memory, so the work in progress is stored
here instead: running the command again reopens the builder with everything
the member had entered, and every button on an older copy of the builder still
works, because a press reads the draft from here and not from the message.

One document per member, per server, per slot in ``Settings.EmbedDrafts``:

    {guild_id, user_id, slot, channel_id, data, base, ui, rev,
     touched_at, expires_at, expire_at}

``slot`` is ``"new"`` for an embed being created, or the id of the posted
message being edited. ``data`` is the embed as the member has it now, ``base``
what it was when the builder opened (empty for a new embed, the posted embed
for an edit), ``ui`` which panel of the builder is open. ``channel_id`` is the
channel of the message being edited; for a new embed the channel the member
picked to post in, None until they pick one (it then goes to the channel the
builder is open in).

``rev`` is how two presses that land together are kept apart: every write
names the revision it read, so the second one changes nothing and is shown the
draft as it stands (``update`` returns None). ``claim`` removes the draft the
same way, which is what makes two presses of Post send one embed.

A draft lives ``DRAFT_TTL_SECONDS`` after the member's last change.
``expires_at`` (integer Unix seconds) is what the code compares; ``expire_at``
(a BSON date, ``expireAfterSeconds=0`` TTL index) only lets Mongo clear the
document afterwards. TTL deletion lags, so ``load`` never relies on it.
"""

from __future__ import annotations

import copy
import secrets
import time
from datetime import datetime, timezone
from typing import Optional

from pymongo.errors import DuplicateKeyError

from storage.log import get_logger
from storage.settings.collections import db_manager

logger = get_logger("EmbedDrafts")

#: How long an untouched draft is kept.
DRAFT_TTL_SECONDS = 24 * 3600

#: The slot of an embed that has not been posted yet.
NEW_SLOT = "new"

#: ``update``'s "leave the channel as it is" (None is a value: no channel picked).
UNCHANGED = object()

_COLLECTION_KEY = "embed_drafts"


def _key(guild_id, user_id, slot) -> dict:
    return {"guild_id": str(guild_id), "user_id": str(user_id), "slot": str(slot)}


def _expiry(now: float) -> dict:
    expires_at = int(now + DRAFT_TTL_SECONDS)
    return {
        "touched_at": int(now),
        "expires_at": expires_at,
        "expire_at": datetime.fromtimestamp(expires_at, tz=timezone.utc),
    }


class EmbedDrafts:
    """The stored drafts. Every write is a single atomic operation."""

    def __init__(self, collection=None):
        # Injected in tests; resolved from the shared manager otherwise.
        self._collection = collection

    @property
    def _col(self):
        if self._collection is not None:
            return self._collection
        return db_manager.get_collection_manager(_COLLECTION_KEY)

    async def load(self, guild_id, user_id, slot, *, now: Optional[float] = None) -> Optional[dict]:
        """The member's live draft in this slot, or None (missing or expired)."""
        now = time.time() if now is None else now
        doc = await self._col.find_one(_key(guild_id, user_id, slot))
        if doc is None or int(doc.get("expires_at") or 0) <= now:
            return None
        return doc

    async def start(self, guild_id, user_id, slot, *, data: dict, base: Optional[dict] = None,
                    channel_id=None, now: Optional[float] = None) -> dict:
        """Begin a draft in this slot, replacing whatever was stored there."""
        now = time.time() if now is None else now
        key = _key(guild_id, user_id, slot)
        doc = {
            **key,
            "channel_id": str(channel_id) if channel_id is not None else None,
            "data": copy.deepcopy(data),
            "base": copy.deepcopy(base if base is not None else data),
            "ui": {},
            # Never the revision the replaced draft had, so a press still in
            # flight against the old one cannot land on the new one. The clock
            # alone is not enough: every write adds 1, so a draft written N
            # times and restarted within N milliseconds would meet its old
            # revision again. The random part makes that a non-event.
            "rev": int(now * 1000) * 1_000_000 + secrets.randbelow(1_000_000),
            **_expiry(now),
        }
        for attempt in (1, 2):
            try:
                await self._col.update_one(key, {"$set": dict(doc)}, upsert=True)
                break
            except DuplicateKeyError:
                # Two starts raced to create the document (the unique index);
                # the loser lands as an update.
                if attempt == 2:
                    raise
        return doc

    async def update(self, draft: dict, *, data: Optional[dict] = None,
                     ui: Optional[dict] = None, channel_id=UNCHANGED,
                     now: Optional[float] = None) -> Optional[dict]:
        """Write ``data``, ``ui`` and/or ``channel_id`` (None: no channel picked) over
        the draft as it was read.

        Returns the draft as stored now, or None when it changed or went away
        since ``draft`` was read; nothing is written then.
        """
        now = time.time() if now is None else now
        changes = _expiry(now)
        if data is not None:
            changes["data"] = copy.deepcopy(data)
        if ui is not None:
            changes["ui"] = copy.deepcopy(ui)
        if channel_id is not UNCHANGED:
            changes["channel_id"] = str(channel_id) if channel_id is not None else None
        key = _key(draft["guild_id"], draft["user_id"], draft["slot"])
        landed = await self._col.update_one(
            {**key, "rev": draft["rev"]},
            {"$set": changes, "$inc": {"rev": 1}},
        )
        if not landed:
            return None
        return {**draft, **changes, "rev": draft["rev"] + 1}

    async def claim(self, draft: dict) -> bool:
        """Remove the draft as it was read. True for exactly one caller."""
        key = _key(draft["guild_id"], draft["user_id"], draft["slot"])
        return bool(await self._col.delete_one({**key, "rev": draft["rev"]}))

    async def delete(self, guild_id, user_id, slot) -> None:
        await self._col.delete_one(_key(guild_id, user_id, slot))

    async def purge_expired(self, *, now: Optional[float] = None) -> int:
        """Delete drafts past their day. TTL does this too, only later."""
        now = time.time() if now is None else now
        return await self._col.delete_many({"expires_at": {"$lte": int(now)}})


drafts = EmbedDrafts()
