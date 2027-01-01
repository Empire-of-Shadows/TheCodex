# ---------------------------------------------------------------------------
# VENDORED from storage_engine/ - DO NOT EDIT HERE.
# Edit the master at <repo-root>/EmpireSystems/storage_engine/ and run:
#     python tools/sync_storage_engine.py
# Drift is enforced by:  python tools/sync_storage_engine.py --check
# ---------------------------------------------------------------------------
"""Reading an item and moving it between draft, published and recalled.

Every transition is ONE ``update_one`` on a RAW async collection, so the bot (a collection
manager's ``.collection``) and its dashboard use the same code. Its filter names the document
and the write the caller read (``rev`` and ``write_id``), so whoever writes second on the same
reading, or on one from before the document was deleted and made again, changes nothing and
gets ``PublishConflict``. Content older than this package names no write, so its first write is
guarded by the copies themselves, as they were read.

**Retries.** A write is sent again after a network error (``with_retry``), which is safe: the
second try finds the ``rev`` already raised. Before a conflict is raised the document is read
once more, and a ``write_id`` that is ours means the write landed and only its answer was
lost. (If somebody else wrote on top of it in that moment, it is reported as a conflict.)
A database error is raised, never read as "empty" or "saved".

**What a bot must provide**
- A unique index on the key fields. ``save_draft`` creates a missing document with an upsert,
  and only that index stops two first saves from making two documents.
- No other writer of the four paths: a write beside this module leaves ``rev`` and
  ``write_id`` as they were, so it can be overwritten unseen.
- No null (or text) where a path of the spec needs a parent: with ``new_members: null``, Mongo
  refuses to write ``new_members.draft``, and that error is raised.
"""

from __future__ import annotations

import copy
import time
import uuid
from collections.abc import Mapping
from typing import Any, NamedTuple, Optional, Union

from pymongo.errors import DuplicateKeyError

from ..core.collection_manager import with_retry
from .model import (
    UNREADABLE_REV,
    Item,
    PublishConflict,
    PublishRefused,
    PublishSpec,
    check_path,
    item_from_doc,
    paths_overlap,
    same_content,
)
from .words import Action, State

__all__ = [
    "SavedDraft",
    "clear",
    "publish",
    "read",
    "recall",
    "restore",
    "save_draft",
    "still_as_read",
]

Actor = Union[int, str]


class SavedDraft(NamedTuple):
    """``changed`` is False when the content was already what is stored: nothing was written
    and ``item`` is the one passed in."""

    item: Item
    changed: bool


# -- the database calls ------------------------------------------------------------------


@with_retry(max_retries=3)
async def _find_published_item(collection: Any, key: dict) -> Optional[Mapping[str, Any]]:
    return await collection.find_one(key)


@with_retry(max_retries=3)
async def _write_published_item(collection: Any, query: dict, update: dict, upsert: bool) -> Any:
    return await collection.update_one(query, update, upsert=upsert)


# -- checking what the caller passes -----------------------------------------------------


def _checked_key(key: Mapping[str, Any], spec: PublishSpec) -> dict:
    """The document's key as plain equalities. An empty key, a null or an operator could match
    another server's document."""
    if not isinstance(key, Mapping) or not key:
        raise ValueError("the document key is empty")
    for path, value in key.items():
        check_path(path, "a document key field")
        if value is None or isinstance(value, Mapping):
            raise ValueError(f"the document key field {path!r} is not a plain value")
        if any(paths_overlap(path, own) for own in spec.paths):
            raise ValueError(f"the document key field {path!r} is part of the item")
    return dict(key)


def _checked_also(also: Optional[Mapping[str, Any]], key: dict, spec: PublishSpec) -> dict:
    extra = dict(also or {})
    for path, value in extra.items():
        check_path(path, "an extra field")
        if any(paths_overlap(path, own) for own in spec.paths):
            raise ValueError(f"the extra field {path!r} overlaps the item")
        # Only the same field with the same value may repeat the key: a parent of a key field
        # would replace it, which moves the document to another server.
        if any(paths_overlap(path, own) and not (path == own and same_content(value, key[own]))
               for own in key):
            raise ValueError(f"the extra field {path!r} would change the document's key")
    return copy.deepcopy(extra)


def _checked_actor(actor: Actor) -> str:
    if isinstance(actor, bool) or not isinstance(actor, (int, str)) or not str(actor).strip():
        raise ValueError("actor must be a user id")
    return str(actor)


# -- the one write -----------------------------------------------------------------------


def still_as_read(item: Item) -> dict[str, Any]:
    """A filter that matches while the document still holds ``item`` as it was read. Every
    transition is guarded by it, and a bot adds it to its own write of a field BESIDE the item
    that is true of this version only (where it was posted, say). It names no document: add
    the key, and never upsert with it."""
    spec = item.spec
    if item.rev == UNREADABLE_REV:
        guard: dict[str, Any] = {spec.meta: {"$eq": copy.deepcopy(item._meta)}}
    else:
        # Null in a list also matches a missing field, and a list, unlike a plain null, is
        # not copied into the document an upsert makes.
        written = item._write_id
        guard = {
            f"{spec.meta}.rev": item.rev if item.rev else {"$in": [None, 0]},
            f"{spec.meta}.write_id": ({"$in": [None, ""]} if written is None
                                      else {"$eq": copy.deepcopy(written)}),
        }
    if not item._names_a_write:
        for path, value in ((spec.live, item._live), (spec.draft, item._draft),
                            (spec.last, item._last)):
            guard[path] = {"$in": [None]} if value is None else {"$eq": copy.deepcopy(value)}
    return guard


async def _write(collection: Any, key: Mapping[str, Any], item: Item, *,
                 put: Mapping[str, Any], drop: tuple[str, ...], stamp: Optional[str],
                 actor: Optional[Actor], at: Optional[int], also: Optional[Mapping[str, Any]],
                 upsert: bool = False) -> Item:
    """Set the copies in ``put``, remove those in ``drop`` (both by spec field name), raise
    ``rev``, and answer the item as it is now."""
    spec = item.spec
    key = _checked_key(key, spec)
    extra = _checked_also(also, key, spec)
    at = int(time.time()) if at is None else int(at)
    write_id = uuid.uuid4().hex

    damaged = item.rev == UNREADABLE_REV
    changes: dict[str, Any] = {
        # A repaired count starts at the clock, far above any rev an editor still holds.
        "rev": max(at, 1) if damaged else item.rev + 1,
        "write_id": write_id,
    }
    if stamp is not None:
        changes[f"{stamp}_by"] = _checked_actor(actor)
        changes[f"{stamp}_at"] = at

    guard = still_as_read(item)
    old_meta = dict(item._meta) if isinstance(item._meta, Mapping) else {}
    meta = {**copy.deepcopy(old_meta), **changes}
    if isinstance(item._meta, Mapping) and not damaged:
        meta_set = {f"{spec.meta}.{name}": value for name, value in changes.items()}
    else:
        # Mongo cannot set a field inside a null or a text, so the whole of it is written.
        meta_set = {spec.meta: meta}
        if not damaged:
            # A text or a list has no field ``rev`` either, so the filter must also say that
            # there is still no ``meta``, or this would write over one damaged since.
            guard[spec.meta] = None

    put = {name: copy.deepcopy(value) for name, value in put.items()}
    if upsert:
        # Mongo reads an ``$in`` of one value as an equality and copies its null into the
        # document it makes; a copy that is absent must be missing there.
        drop = tuple(name for name in ("live", "draft", "last") if name not in put)
    update: dict[str, Any] = {
        "$set": {**extra, **{getattr(spec, name): value for name, value in put.items()},
                 **meta_set},
    }
    if drop:
        update["$unset"] = {getattr(spec, name): "" for name in drop}

    duplicate: Optional[DuplicateKeyError] = None
    try:
        result = await _write_published_item(collection, {**key, **guard}, update, upsert)
        landed = bool(result.matched_count) or result.upserted_id is not None
        # Read as missing, yet there now: something else made the document in between, so
        # only the document itself says what it holds.
        appeared = upsert and bool(result.matched_count)
    except DuplicateKeyError as exc:
        if not upsert:
            raise
        duplicate = exc
        landed = appeared = False

    if landed and not appeared:
        copies = {"live": item._live, "draft": item._draft, "last": item._last,
                  **dict.fromkeys(drop), **put}
        return Item(spec, True, *(copy.deepcopy(copies[n]) for n in ("live", "draft", "last")),
                    meta)

    now = item_from_doc(await _find_published_item(collection, key), spec)
    if now._write_id == write_id:
        return now
    if duplicate is not None and not now.exists:
        # Another unique index refused it: nobody made this document, so it is no conflict.
        raise duplicate
    raise PublishConflict()


def _require(item: Item, action: Action) -> None:
    refusal = item.refusal(action)
    if refusal is not None:
        raise PublishRefused(refusal)


# -- the public calls --------------------------------------------------------------------


async def read(collection: Any, key: Mapping[str, Any], spec: PublishSpec) -> Item:
    """The item in the document ``key`` names. A failed read raises."""
    return item_from_doc(await _find_published_item(collection, _checked_key(key, spec)), spec)


async def save_draft(collection: Any, key: Mapping[str, Any], item: Item, content: Any, *,
                     actor: Actor, at: Optional[int] = None,
                     also: Optional[Mapping[str, Any]] = None) -> SavedDraft:
    """Store ``content`` as the draft; members see nothing of it.

    Content equal to the live copy (while recalled: to the recalled one) removes the draft
    instead, so identical content never reads as an unpublished change. The only transition
    that creates the document, and only when ``item`` was read as having none.
    """
    if content is None:
        raise ValueError("a draft cannot be None")
    base = item._last if item.state is State.RECALLED else item._live
    if base is not None and same_content(content, base):
        if item._draft is None:
            return SavedDraft(item, False)
        put, drop = {}, ("draft",)
    elif item._draft is not None and same_content(content, item._draft):
        return SavedDraft(item, False)
    else:
        put, drop = {"draft": content}, ()
    saved = await _write(collection, key, item, put=put, drop=drop, stamp="draft", actor=actor,
                         at=at, also=also, upsert=not item.exists)
    return SavedDraft(saved, True)


async def publish(collection: Any, key: Mapping[str, Any], item: Item, *, actor: Actor,
                  at: Optional[int] = None, also: Optional[Mapping[str, Any]] = None) -> Item:
    """Show members the draft. What goes live is the draft ``item`` holds, the one the caller
    judged, never one read again."""
    _require(item, Action.PUBLISH)
    return await _write(collection, key, item, put={"live": item._draft},
                        drop=("draft", "last"), stamp="publish", actor=actor, at=at, also=also)


async def recall(collection: Any, key: Mapping[str, Any], item: Item, *, actor: Actor,
                 at: Optional[int] = None, also: Optional[Mapping[str, Any]] = None) -> Item:
    """Take the live copy from members and keep it for ``restore``. A draft stays."""
    _require(item, Action.RECALL)
    return await _write(collection, key, item, put={"last": item._live}, drop=("live",),
                        stamp="recall", actor=actor, at=at, also=also)


async def restore(collection: Any, key: Mapping[str, Any], item: Item, *, actor: Actor,
                  at: Optional[int] = None, also: Optional[Mapping[str, Any]] = None) -> Item:
    """Show members the recalled copy again. A draft stays."""
    _require(item, Action.RESTORE)
    return await _write(collection, key, item, put={"live": item._last}, drop=("last",),
                        stamp="restore", actor=actor, at=at, also=also)


async def clear(collection: Any, key: Mapping[str, Any], item: Item, *,
                at: Optional[int] = None, also: Optional[Mapping[str, Any]] = None) -> Item:
    """Remove every copy, for good. Refused while published. ``meta`` stays, with a
    new version, so an editor still open elsewhere conflicts; so does the rest of the document."""
    _require(item, Action.CLEAR)
    return await _write(collection, key, item, put={}, drop=("live", "draft", "last"),
                        stamp=None, actor=None, at=at, also=also)
