"""Saved gamertags (``ServerData.Gamertags``): every read and write the bot makes of them.

Two screens of one member can be open at once, so nothing here decides from an earlier read
and writes the whole record back. Every write names only the tags it touches, and what has to
be true of them is in the write's own filter:

- ``add`` never replaces a tag that is there: it may be shared, and a screen that offered an
  EMPTY place must not put a new name into a public one.
- ``change`` and ``share`` never bring back a tag that was removed meanwhile.
- a shared tag keeps its sharing when its name changes, and a removed one takes its share list
  with it.

A failed read or write raises, so no caller can answer it as "nothing saved". Every write
answers with the tags as it left them, so nothing has to be read after it: a failed read there
would tell a member that a saved tag was not saved. No tag and no share list is ever logged.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from storage.log import get_logger
from storage.settings.gamertag_rules import (
    SHARE_EVERYONE,
    SHARE_NONE,
    SHARE_PEOPLE,
    named_in_lists,
    pull_from_lists,
    saved_tags,
    tag_people,
    tag_share,
)

logger = get_logger("Gamertags")

COLLECTION_KEY = "gamertags"

#: How often a write whose tags changed under it is worked out again. Each retry needs another
#: press of the same member in the same instant.
_TRIES = 5


class GamertagsBusy(RuntimeError):
    """The member's record kept changing under the write. Nothing was written."""


@dataclass
class Added:
    tags: dict[str, dict] = field(default_factory=dict)
    saved: list[str] = field(default_factory=list)
    #: Saved from another screen in the meantime under another name, and left as they are.
    kept: list[str] = field(default_factory=list)


@dataclass
class Shared:
    tags: dict[str, dict] = field(default_factory=dict)
    shared: list[str] = field(default_factory=list)
    #: Who sees these is not what the page was drawn from any more, or they are gone. Nothing
    #: at all was written then.
    changed: list[str] = field(default_factory=list)
    #: Not made less private, because the member's data collection is paused.
    refused: list[str] = field(default_factory=list)


def _now() -> int:
    return int(time.time())


def _only_makes_private(tag: Mapping, share: str, people: list[str]) -> bool:
    """Whether the choice shows the tag to nobody who cannot see it now. From "Everyone" that is
    any choice, from "People I choose" some of the same people, from "Only me" nothing else."""
    if share == SHARE_NONE or tag_share(tag) == SHARE_EVERYONE:
        return True
    return (share == SHARE_PEOPLE and tag_share(tag) == SHARE_PEOPLE
            and set(people) <= set(tag_people(tag)))


_STATE = ("share", "people")


def _still(key: str, tag: Mapping) -> dict:
    """The filter for "this tag is there and is shared exactly as in ``tag``", a missing or
    damaged value included. Null also matches a missing field and a plain value also matches a
    list holding it, so both are ruled out."""
    query: dict = {f"tags.{key}": {"$exists": True}}
    for name in _STATE:
        if name not in tag:
            query[f"tags.{key}.{name}"] = {"$exists": False}
        elif isinstance(tag[name], list):
            query[f"tags.{key}.{name}"] = {"$eq": tag[name]}
        else:
            query[f"tags.{key}.{name}"] = {"$eq": tag[name], "$exists": True,
                                           "$not": {"$type": "array"}}
    return query


def _same_sharing(now: Optional[Mapping], tag: Mapping) -> bool:
    return now is not None and all(
        (name in now, now.get(name)) == (name in tag, tag.get(name)) for name in _STATE)


class GamertagStore:
    """Over the collection manager, whose raw collection carries every write: the manager's own
    ``update_one`` stamps ``updated_at`` with a date, and the times here are whole seconds."""

    def __init__(self, manager: Any):
        self._manager = manager

    @property
    def _raw(self) -> Any:
        return self._manager.collection

    @staticmethod
    def _key(guild_id: Any, user_id: Any) -> dict:
        return {"guild_id": str(guild_id), "user_id": str(user_id)}

    async def tags(self, guild_id: Any, user_id: Any) -> dict[str, dict]:
        """The member's saved tags by key; empty when there are none. Raises on a failed read."""
        return saved_tags(await self._raw.find_one(self._key(guild_id, user_id)))

    async def add(self, guild_id: Any, user_id: Any, values: Mapping[str, str]) -> Added:
        """Save new tags, each seen by nobody else. All of them in one write."""
        done = Added()
        pending = dict(values)
        for _ in range(_TRIES):
            if not pending:
                return done
            now = _now()
            free = {f"tags.{key}": {"$exists": False} for key in pending}
            new = {f"tags.{key}": {"value": value, "share": SHARE_NONE, "people": [],
                                   "updated_at": now} for key, value in pending.items()}
            try:
                doc = await self._raw.find_one_and_update(
                    {**self._key(guild_id, user_id), **free},
                    {"$set": {**new, "updated_at": now}, "$unset": {"left_at": ""},
                     "$setOnInsert": {"created_at": now}},
                    upsert=True, return_document=ReturnDocument.AFTER,
                )
            except DuplicateKeyError:
                # The record is there and one of these places is taken.
                stored = done.tags = await self.tags(guild_id, user_id)
                for key in [k for k in pending if k in stored]:
                    same = stored[key]["value"] == pending.pop(key)
                    (done.saved if same else done.kept).append(key)
                continue
            done.saved.extend(pending)
            done.tags = saved_tags(doc)
            return done
        raise GamertagsBusy("a new gamertag kept meeting another write")

    async def change(self, guild_id: Any, user_id: Any, key: str,
                     value: str) -> Optional[dict[str, dict]]:
        """Give a saved tag another name and nothing else. None: it is not saved any more."""
        now = _now()
        doc = await self._raw.find_one_and_update(
            {**self._key(guild_id, user_id), f"tags.{key}": {"$exists": True}},
            {"$set": {f"tags.{key}.value": value, f"tags.{key}.updated_at": now,
                      "updated_at": now}, "$unset": {"left_at": ""}},
            return_document=ReturnDocument.AFTER,
        )
        return None if doc is None else saved_tags(doc)

    async def remove(self, guild_id: Any, user_id: Any, key: str) -> Optional[dict[str, dict]]:
        """Delete a tag with its share list, and the record with its last tag. None: it was
        not saved any more."""
        mine = self._key(guild_id, user_id)
        doc = await self._raw.find_one_and_update(
            {**mine, f"tags.{key}": {"$exists": True}},
            {"$unset": {f"tags.{key}": ""}, "$set": {"updated_at": _now()}},
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            return None
        if not doc.get("tags"):
            try:
                await self._raw.delete_one({**mine, "tags": {}})
            except Exception as e:
                # The tag is gone. What is left names a member and no tag.
                logger.error(f"An empty gamertag record could not be deleted ({type(e).__name__})")
        return saved_tags(doc)

    async def share(self, guild_id: Any, user_id: Any, drawn: Mapping[str, Mapping], share: str,
                    people: Iterable[Any] = (), *, paused: bool = False) -> Shared:
        """Set who sees the tags in ``drawn``, in one write or not at all.

        ``drawn`` is each tag as the member saw it when choosing. Shared in any other way by
        now, even one of them, and nothing is written (``changed``): the choice was made over
        something else, and writing it could open a tag that was made private since or put
        back somebody who was taken out. Never work a mismatch out again from the new state.
        ``paused`` lets through only what shows a tag to nobody new.
        """
        chosen = sorted({str(p) for p in people}) if share == SHARE_PEOPLE else []
        if share == SHARE_PEOPLE and not chosen:
            raise ValueError("sharing with chosen people needs at least one")
        refused = [key for key, tag in drawn.items()
                   if paused and not _only_makes_private(tag, share, chosen)]
        pending = [key for key in drawn if key not in refused]
        query = self._key(guild_id, user_id)
        for key, tag in drawn.items():
            query.update(_still(key, tag))
        for _ in range(_TRIES):
            if pending:
                now = _now()
                update: dict = {"updated_at": now}
                for key in pending:
                    update.update({f"tags.{key}.share": share, f"tags.{key}.people": chosen,
                                   f"tags.{key}.updated_at": now})
                doc = await self._raw.find_one_and_update(
                    query, {"$set": update, "$unset": {"left_at": ""}},
                    return_document=ReturnDocument.AFTER)
                if doc is not None:
                    return Shared(tags=saved_tags(doc), shared=pending, refused=refused)
            stored = await self.tags(guild_id, user_id)
            changed = [key for key, tag in drawn.items()
                       if not _same_sharing(stored.get(key), tag)]
            if changed or not pending:
                return Shared(tags=stored, changed=changed, refused=[] if changed else refused)
            # Exactly as drawn again: it was changed and changed back in between.
        raise GamertagsBusy("a sharing change kept meeting another write")


async def forget_in_share_lists(collection: Any, user_id: Any, guild_id: Any = None) -> int:
    """Take a member out of other members' share lists, in one server or in all. Returns how
    many records named them. ``collection`` is the raw one: the times stay whole seconds."""
    result = await collection.update_many(
        named_in_lists(user_id, guild_id), pull_from_lists(user_id))
    return result.modified_count


def gamertag_store(manager: Optional[Any] = None) -> GamertagStore:
    """The store over the bot's own database."""
    if manager is None:
        from storage.settings.collections import db_manager
        manager = db_manager.get_collection_manager(COLLECTION_KEY)
    return GamertagStore(manager)
