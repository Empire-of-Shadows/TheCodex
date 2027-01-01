# ---------------------------------------------------------------------------
# VENDORED from storage_engine/ - DO NOT EDIT HERE.
# Edit the master at <repo-root>/EmpireSystems/storage_engine/ and run:
#     python tools/sync_storage_engine.py
# Drift is enforced by:  python tools/sync_storage_engine.py --check
# ---------------------------------------------------------------------------
"""What a published item is: where its copies live and what may be done with it. Pure: no
database, no clock.

**The copies.** An item lives inside one document, at four dotted paths a ``PublishSpec``
names: ``live`` (exactly what members may see, absent otherwise), ``draft``, ``last`` (the
last published copy, held only while recalled) and ``meta``. A copy that is missing or null
is absent; an empty dict is a value. The state follows from which copies are present.

**A damaged ``meta``.** ``rev`` guards every write, so a ``meta`` it cannot be read from (not
a dict, or a ``rev`` that is not a whole number from 0 up: text, a fraction, True) is never
read as revision 0, which would let a write through that nothing guards. Such an item still
reads, its ``rev`` is ``UNREADABLE_REV``, and its next write is guarded by the whole damaged
``meta`` as it was read instead, then stores a sound one (see ``store``).

**Which write was read.** ``rev`` is a count, and it starts again when the document is deleted
and made anew. ``write_id`` is random for every write, so the two together name one write: they
guard every write, and ``Item.version`` is both as one text for a browser to hold. A sound
``rev`` whose ``write_id`` is missing or no text is still guarded by what was read there, so
the next write, which always stores a text, makes an older reading conflict.

**Content older than this package** has no ``write_id``, and a document deleted and made again
has none either, so without one the copies as they were read stand in for it, in the guard and
in ``version``.
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Optional

from ..permissions.manifest import read_path
from .words import CONFLICT, Action, Refusal, State, action_label, sentence, state_label

__all__ = [
    "Item",
    "PublishConflict",
    "PublishRefused",
    "PublishSpec",
    "PublishingError",
    "STAMPS",
    "Stamp",
    "UNREADABLE_REV",
    "item_from_doc",
    "paths_overlap",
    "same_content",
]

UNREADABLE_REV = -1

# What ``meta`` remembers who did last, and when: ``<stamp>_by`` and ``<stamp>_at``.
STAMPS = ("draft", "publish", "recall", "restore")


class PublishingError(Exception):
    """Nothing was written, for a reason to tell the admin. ``code`` is stable."""

    def __init__(self, code: str):
        self.code = str(code)
        super().__init__(sentence(code))

    def text(self, name: str = "this item") -> str:
        """The sentence for the admin, naming the item as it reads mid-sentence."""
        return sentence(self.code, name)


class PublishRefused(PublishingError):
    """The item's state does not allow the action (``code`` is a ``Refusal``)."""

    def __init__(self, code: Refusal):
        super().__init__(Refusal(code))


class PublishConflict(PublishingError):
    """Somebody else changed the item since it was read."""

    def __init__(self) -> None:
        super().__init__(CONFLICT)


def paths_overlap(one: str, other: str) -> bool:
    """The same dotted path, or one inside the other: Mongo refuses both in one update."""
    return one == other or one.startswith(other + ".") or other.startswith(one + ".")


def check_path(path: Any, what: str) -> None:
    if not isinstance(path, str) or not all(path.split(".")):
        raise ValueError(f"{what} is not a dotted path: {path!r}")
    if any(part.startswith("$") for part in path.split(".")):
        raise ValueError(f"{what} has a segment starting with $: {path!r}")


@dataclass(frozen=True)
class PublishSpec:
    """Where one kind of item keeps its copies inside its document."""

    live: str
    draft: str
    last: str
    meta: str

    def __post_init__(self) -> None:
        for name in ("live", "draft", "last", "meta"):
            check_path(getattr(self, name), f"PublishSpec.{name}")
        paths = self.paths
        for index, one in enumerate(paths):
            for other in paths[index + 1:]:
                if paths_overlap(one, other):
                    raise ValueError(f"PublishSpec paths overlap: {one!r} and {other!r}")

    @property
    def paths(self) -> tuple[str, str, str, str]:
        return (self.live, self.draft, self.last, self.meta)


@dataclass(frozen=True)
class Stamp:
    """Who did something last (a user id as text) and when (Unix seconds)."""

    by: Optional[str]
    at: Optional[int]


@dataclass(frozen=True)
class Item:
    """One item as it was read. Hand it back to a transition in ``store``: what is written is
    judged by, and guarded by, this reading.

    ``live``, ``draft``, ``last`` and ``editable`` answer a fresh copy each time, so changing
    one never changes the item (an edit made in place would otherwise equal the stored draft
    and be taken for no change).
    """

    spec: PublishSpec
    exists: bool                                   # the document was there
    _live: Any = field(default=None, repr=False)
    _draft: Any = field(default=None, repr=False)
    _last: Any = field(default=None, repr=False)
    _meta: Any = field(default=None, repr=False)   # as stored, damaged or not

    # -- the copies

    @property
    def live(self) -> Any:
        return copy.deepcopy(self._live)

    @property
    def draft(self) -> Any:
        return copy.deepcopy(self._draft)

    @property
    def last(self) -> Any:
        return copy.deepcopy(self._last)

    @property
    def editable(self) -> Any:
        """What an editor opens: the draft, else the live copy, else the recalled one."""
        for value in (self._draft, self._live, self._last):
            if value is not None:
                return copy.deepcopy(value)
        return None

    # -- the state

    @property
    def state(self) -> State:
        if self._live is not None:
            return State.PUBLISHED if self._draft is None else State.PUBLISHED_CHANGES
        if self._last is not None:
            return State.RECALLED
        return State.EMPTY if self._draft is None else State.DRAFT

    @property
    def label(self) -> str:
        return state_label(self.state)

    @property
    def has_draft(self) -> bool:
        return self._draft is not None

    @property
    def rev(self) -> int:
        """How often the item was written; 0 for one never written through this package,
        ``UNREADABLE_REV`` for a damaged ``meta``."""
        if self._meta is None:
            return 0
        if not isinstance(self._meta, Mapping):
            return UNREADABLE_REV
        rev = self._meta.get("rev")
        if rev is None:
            return 0
        if isinstance(rev, bool) or not isinstance(rev, int) or rev < 0:
            return UNREADABLE_REV
        return int(rev)

    @property
    def _write_id(self) -> Any:
        """The last write's id as stored, whatever it is; None when there is none."""
        return self._meta.get("write_id") if isinstance(self._meta, Mapping) else None

    @property
    def _names_a_write(self) -> bool:
        """Whether ``rev`` and ``write_id`` name the write that was read. False for content
        older than this package and for a damaged ``meta``."""
        write_id = self._write_id
        return self.rev != UNREADABLE_REV and isinstance(write_id, str) and bool(write_id)

    @property
    def version(self) -> str:
        """Which write this reading is of, as an opaque text for an editor to hand back to
        ``require_version``. "0" while nothing was ever stored; otherwise different after every
        write, also when the document was deleted and made again."""
        if self._names_a_write:
            return f"{self.rev}.{self._write_id}"
        if self.state is State.EMPTY and self.rev == 0 and self._write_id is None:
            return "0"
        # No usable id: everything that is stored stands in for it.
        stored = repr((self._live, self._draft, self._last, self._meta))
        return "x." + hashlib.sha256(stored.encode("utf-8", "surrogatepass")).hexdigest()

    def require_version(self, token: Any) -> None:
        """Raise ``PublishConflict`` unless ``token`` is this item's ``version``: call it on a
        fresh reading with what the editor was opened on. Anything that is no text is a
        conflict."""
        if not isinstance(token, str) or token != self.version:
            raise PublishConflict()

    def stamp(self, name: str) -> Optional[Stamp]:
        """Who last did ``name`` (one of ``STAMPS``) and when; None when that is not known."""
        if name not in STAMPS:
            raise ValueError(f"unknown stamp: {name!r}")
        meta = self._meta if isinstance(self._meta, Mapping) else {}
        by, at = meta.get(f"{name}_by"), meta.get(f"{name}_at")
        by = by if isinstance(by, str) else None
        at = int(at) if isinstance(at, int) and not isinstance(at, bool) else None
        return None if by is None and at is None else Stamp(by, at)

    # -- what may be done

    def refusal(self, action: Action) -> Optional[Refusal]:
        """Why ``action`` is not possible now, None when it is. The one rule: ``actions``
        lists by it and the transitions refuse by it."""
        action = Action(action)
        if action is Action.PUBLISH:
            return None if self._draft is not None else Refusal.NO_DRAFT
        if action is Action.RECALL:
            return None if self._live is not None else Refusal.NOT_PUBLISHED
        if action is Action.RESTORE:
            return None if self.state is State.RECALLED else Refusal.NOT_RECALLED
        if self._live is not None:
            return Refusal.STILL_PUBLISHED
        return Refusal.NOTHING_SAVED if self.state is State.EMPTY else None

    @property
    def actions(self) -> tuple[Action, ...]:
        """The actions possible now, in the order to show them."""
        return tuple(action for action in Action if self.refusal(action) is None)

    def summary(self) -> dict[str, Any]:
        """Everything but the content, JSON-safe, for a dashboard route."""
        state = self.state
        times: dict[str, Any] = {}
        for name in STAMPS:
            stamp = self.stamp(name)
            times[name] = None if stamp is None else {"by": stamp.by, "at": stamp.at}
        return {
            "state": state.value,
            "label": self.label,
            "version": self.version,
            "has_draft": self.has_draft,
            "actions": [{"action": action.value, "label": action_label(action, state)}
                        for action in self.actions],
            "history": times,
        }


def item_from_doc(doc: Optional[Mapping[str, Any]], spec: PublishSpec) -> Item:
    """The item inside ``doc``; ``None`` is a document that does not exist. Shares nothing
    with ``doc``. Never pass None for a read that FAILED."""
    if doc is None:
        return Item(spec, exists=False)
    live, draft, last, meta = (copy.deepcopy(read_path(doc, path)) for path in spec.paths)
    return Item(spec, True, live, draft, last, meta)


def same_content(one: Any, other: Any) -> bool:
    """Equal as stored content. Unlike ``==``, true is not 1; key order does not count and a
    tuple is the list it is stored as."""
    if isinstance(one, Mapping) and isinstance(other, Mapping):
        return one.keys() == other.keys() and all(same_content(one[k], other[k]) for k in one)
    if isinstance(one, (list, tuple)) and isinstance(other, (list, tuple)):
        return len(one) == len(other) and all(map(same_content, one, other))
    return isinstance(one, bool) == isinstance(other, bool) and one == other
