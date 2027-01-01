"""Where the Info Board's message is, as it is stored beside the board (moved out of
``board_posting.py`` 2026-12-31, so the dashboard's overview can read it without discord).

``BoardPoster`` (``board_posting.py``) is the only writer of these fields; here they are only read.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from storage.publishing import Item, item_from_doc
from storage.settings.publishing import BOARD

#: The messages still to be deleted: ``[{"channel_id", "message_id"}]``.
OLD_MESSAGES = "old_messages"


@dataclass(frozen=True)
class Message:
    """Where one message is. Ids as text."""

    channel_id: str
    message_id: str

    @property
    def stored(self) -> dict[str, str]:
        return {"channel_id": self.channel_id, "message_id": self.message_id}


def _id(value: Any) -> Optional[str]:
    text = str(value).strip() if isinstance(value, (int, str)) and not isinstance(value, bool) else ""
    return text if text.isascii() and text.isdigit() and int(text) else None


def _message(entry: Any) -> Optional[Message]:
    if not isinstance(entry, Mapping):
        return None
    channel_id, message_id = _id(entry.get("channel_id")), _id(entry.get("message_id"))
    return Message(channel_id, message_id) if channel_id and message_id else None


def _seconds(value: Any) -> int:
    """A stored UTC date as Unix seconds, 0 for anything else."""
    if not isinstance(value, datetime):
        return 0
    return int((value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp())


@dataclass(frozen=True)
class Stored:
    """The board and its place, out of one reading."""

    item: Item
    channel_id: Optional[str]                     # where it is, or was last
    message: Optional[Message]                    # what ``message_id`` names
    old: tuple[Message, ...]                      # still to be deleted
    posted_at: Any = None
    _message_id: Any = None                       # as stored, for the filter
    saved_at: Any = None                          # the document's own edit stamp

    @property
    def usable(self) -> Optional[Message]:
        """The message to edit: none while it is waiting to be deleted."""
        return None if self.message in self.old else self.message

    @property
    def standing(self) -> tuple[Message, ...]:
        """Every message on file, the old ones first."""
        extra = (self.message,) if self.message and self.message not in self.old else ()
        return (*self.old, *extra)

    @property
    def out_of_date(self) -> bool:
        """Whether the message was last written before the board was last published or restored.
        A board no step was recorded for comes from before publishing existed: saving it made it
        live at once and left the message as it was, so its last save counts (a draft does not
        move that date, see ``board_also``)."""
        posted = _seconds(self.posted_at)
        if self.message is None or not posted:
            return False
        stamps = [stamp.at for name in ("publish", "restore")
                  if (stamp := self.item.stamp(name)) is not None and stamp.at]
        if not stamps:
            stamps = [_seconds(self.saved_at)]
        return bool(stamps) and posted < max(stamps)

    def same_place(self) -> dict[str, Any]:
        return {"message_id": self._message_id}   # a plain None matches a missing field too


def last_saved(doc: Optional[Mapping[str, Any]], item: Item) -> tuple[int, Any]:
    """When the board's layout was last saved (Unix seconds, 0 when not known) and by whom. The
    document's own stamp moves with every later step, so it only counts while none is recorded."""
    drafted = item.stamp("draft")
    if drafted is not None and drafted.at:
        return drafted.at, drafted.by
    if item.rev == 0:
        return _seconds((doc or {}).get("updated_at")), (doc or {}).get("updated_by")
    return 0, None


def stored_from_doc(doc: Optional[Mapping[str, Any]]) -> Stored:
    here = doc or {}
    old = here.get(OLD_MESSAGES)
    messages = [m for m in map(_message, old if isinstance(old, list) else ()) if m is not None]
    return Stored(item_from_doc(doc, BOARD), _id(here.get("channel_id")), _message(here),
                  tuple(dict.fromkeys(messages)), here.get("posted_at"), here.get("message_id"),
                  here.get("updated_at"))
