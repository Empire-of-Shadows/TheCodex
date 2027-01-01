"""Putting the published Info Board on Discord, moving it and taking it down (2026-12-31).

WHAT to do is decided here: which channel, edit or send, what to record, what to say. HOW to
talk to Discord is a ``Transport``: the bot's is ``board_transport.py``, and the dashboard can
bring its own. No discord and no ``db_manager`` here; the collection is the RAW one.

**One board per server, with two processes and no lock.** The state (``storage.publishing``) is
always written before anything here runs, and three rules keep the message in step with it:

- A message is recorded by one conditional write: the publishing version and the message id must
  still be as they were read. Whoever loses deletes the message it has just sent. A recall is a
  new version in the same document, so a message is either recorded before it (and the recall,
  which reads the place after its own write, finds it) or never.
- An edit is confirmed by the same write. A miss means that something newer may be live, and the
  message is read and edited again, so the last edit always shows what is published. The same
  goes for an edit whose answer was lost: it may have landed on top of a newer one.
- Every message to be deleted is written to ``OLD_MESSAGES`` first and taken off only once it is
  gone: a failed delete, or a crash before it, leaves it on file. ``show`` never edits a message
  that is on that list, because somebody may be deleting it at that moment.

``message_id`` stays until its message is really gone. No write here upserts, so nothing brings
back the document of a server whose data was deleted. ``send`` has no answer to look for after a
crash or a lost reply: such a message is the one thing that cannot be on file. A crash or a
database outage between an edit and its confirming write can likewise leave an older text up
until the next update.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional, Protocol

from Features.Board.board_record import OLD_MESSAGES, Message, Stored, stored_from_doc
from Features.Board.board_schema import validate_board_schema
from storage.core.collection_manager import with_retry
from storage.log import get_logger
from storage.publishing import still_as_read
from storage.publishing.model import same_content
from storage.settings.publishing import board_key

logger = get_logger("BoardPosting")

#: How often a step starts over because the board changed under it.
_TRIES = 4

# What each step reads as, in its notice and in the change history.
POSTED = "Message posted"
UPDATED = "Message updated"
POSTED_AGAIN = "Message posted again"
MOVED = "Message moved"
REMOVED = "Message removed"
NOT_POSTED = "Message not updated"
NOT_REMOVED = "Message not removed"

#: The buttons that repeat a step, as every screen names them.
REMOVE_BUTTON = "Remove message"
REMOVE_OLD_BUTTON = "Remove old copy"

PICK_A_CHANNEL = "The board is not posted anywhere. Pick a channel on this screen, then try again."
CHANNEL_GONE = "That channel was not found. Pick a channel I can still see."
OLD_CHANNEL_GONE = ("The channel the board was posted in was not found. Pick a channel on this "
                    "screen, then try again.")
WRONG_KIND = "The board can only be posted in a text channel or thread."
CHANGED = "The board was changed or recalled at the same moment."
MEANWHILE = f"{CHANGED} Look at what this screen says now before you press anything again."
PUBLISHED_AGAIN = (f"{CHANGED} It is published again, so its message stays: look at what this "
                   "screen says now.")
NOT_SAVED = "The board's new message could not be saved."


# -- the transport -----------------------------------------------------------------------


@dataclass(frozen=True)
class Channel:
    """What is known about a channel of the server without asking for a message."""

    postable: bool        # a text or announcement channel, or a thread
    may_post: bool        # the bot may see it and write there


class Found(Enum):
    HERE = "here"
    GONE = "gone"         # the message, or its whole channel, no longer exists
    UNREADABLE = "unreadable"


class CallFailed(Exception):
    """Discord did not do what was asked. ``status`` is its HTTP status, None without an answer;
    ``reading``: it was only asked something, so nothing was sent."""

    def __init__(self, status: Optional[int] = None, *, forbidden: bool = False, reading: bool = False):
        super().__init__(status)
        self.status = status
        self.forbidden = forbidden
        self.reading = reading

    @property
    def unsure(self) -> bool:
        """Whether Discord may have done it all the same."""
        return not self.reading and (self.status is None or self.status >= 500)


class Transport(Protocol):
    """One server's Discord. Every call but ``link`` raises ``CallFailed`` and nothing else for
    a failure of Discord's. ``send`` must not post twice when it is retried (a nonce), and may
    ping nobody that the board's own text does not ping today."""

    async def channel(self, channel_id: str) -> Optional[Channel]: ...      # None: not there
    async def find(self, message: Message) -> Found: ...
    async def send(self, channel_id: str, board: Mapping[str, Any]) -> str: ...   # its id
    async def edit(self, message: Message, board: Mapping[str, Any]) -> bool: ...  # False: gone
    async def delete(self, message: Message) -> None: ...                   # gone already is fine
    def link(self, message: Message) -> str: ...


# -- the two calls of the database -----------------------------------------------------------


@with_retry(max_retries=3)
async def _find(collection: Any, key: dict) -> Any:
    return await collection.find_one(key)


@with_retry(max_retries=3)
async def _update(collection: Any, query: dict, update: dict) -> bool:
    return bool((await collection.update_one(query, update)).matched_count)


@dataclass(frozen=True)
class Place:
    """Where the board stands, as Discord answers now."""

    stored: Stored
    here: Optional[Message]                       # the board's own message, while it is up
    up: tuple[Message, ...]                       # every message on file that is not gone


@dataclass(frozen=True)
class Result:
    """What came of a step, for the admin. ``title`` is what the change history calls one that
    worked; ``unexpected`` is a failure nobody can put right from here."""

    ok: bool
    title: str
    text: str
    unexpected: bool = False

    @property
    def overtaken(self) -> bool:
        """Whether somebody else's step came first, so what is published may have changed."""
        return self.text.startswith(CHANGED)


# -- the steps ---------------------------------------------------------------------------


class BoardPoster:
    """One server's board on Discord. ``documents`` answers the raw ``board_content``
    collection."""

    def __init__(self, guild_id: int, documents: Callable[[], Any], transport: Transport):
        self.guild_id = guild_id
        self._documents = documents
        self._transport = transport

    # -- reading and recording

    @property
    def _key(self) -> dict[str, Any]:
        return board_key(self.guild_id)

    async def read(self) -> Stored:
        """The board and its place as stored now. A failed read raises."""
        return stored_from_doc(await _find(self._documents(), self._key))

    async def look(self) -> Place:
        """The place, with each message on file looked up. One that cannot be read counts as
        up: nobody can say that it is gone."""
        stored = await self.read()
        found = await asyncio.gather(*map(self._transport.find, stored.standing))
        up = [m for m, answer in zip(stored.standing, found) if answer is not Found.GONE]
        return Place(stored, stored.usable if stored.usable in up else None, tuple(up))

    def link(self, message: Message) -> str:
        return self._transport.link(message)

    async def _write(self, where: Mapping[str, Any], update: dict) -> bool:
        return await _update(self._documents(), {**self._key, **where}, update)

    async def _record(self, stored: Stored, message: Message) -> bool:
        """Whether ``message`` is now the board's, decided inside the write. The message it
        takes the place of goes on the list of those to delete in the same write."""
        update: dict[str, Any] = {"$set": {**message.stored, "posted_at": datetime.now(timezone.utc)}}
        if stored.message is not None and stored.message != message:
            update["$addToSet"] = {OLD_MESSAGES: stored.message.stored}
        return await self._write({**still_as_read(stored.item), **stored.same_place()}, update)

    # -- what can be known beforehand

    async def refusal(self, pick: Optional[str] = None) -> Optional[str]:
        """Why the board could not be posted now, or None. Writes nothing."""
        stored = await self.read()
        if stored.message is not None:
            found = await self._transport.find(stored.message)
            if found is Found.UNREADABLE:
                return self._unreadable(stored.message)
            if found is Found.HERE and stored.usable and pick in (None, stored.message.channel_id):
                return None
        return await self._no_room(pick, stored.channel_id)

    @staticmethod
    def _unreadable(message: Message) -> str:
        return (f"The board already posted in <#{message.channel_id}> could not be read, so "
                "nothing was posted: there would be two. Let the bot see that channel and read its "
                "message history, then try again.")

    async def _no_room(self, pick: Optional[str], last: Optional[str]) -> Optional[str]:
        """Why nothing can be sent to the channel ``pick``, or without one to ``last``, where
        the board was; None when it can."""
        channel_id = pick or last
        if channel_id is None:
            return PICK_A_CHANNEL
        channel = await self._transport.channel(channel_id)
        if channel is None:
            return CHANNEL_GONE if pick else OLD_CHANNEL_GONE
        if not channel.postable:
            return WRONG_KIND
        return None if channel.may_post else f"I don't have permission to post in <#{channel_id}>."

    # -- putting it up

    async def show(self, pick: Optional[str] = None) -> Result:
        """Make Discord show the published board: edit its message, post it where there is none,
        or move it to the channel ``pick``. Safe to repeat."""
        try:
            return await self._show(pick)
        except CallFailed as exc:
            return self._not_done(exc)

    async def _show(self, pick: Optional[str]) -> Result:
        gone: Optional[Message] = None
        for _ in range(_TRIES):
            stored = await self.read()
            board = stored.item.live
            if board is None:
                return Result(False, NOT_POSTED, MEANWHILE)
            ok, why = validate_board_schema(board)
            if not ok:
                return Result(False, NOT_POSTED, f"The saved board layout is invalid: {why}")

            here = stored.usable if stored.usable != gone else None
            if here is not None and pick in (None, here.channel_id):
                try:
                    there = await self._transport.edit(here, board)
                except CallFailed as exc:
                    if exc.unsure and (await self.read()).item.version != stored.item.version:
                        continue
                    return self._not_done(exc, here.channel_id)
                if not there:
                    gone = here
                    continue
                if await self._record(stored, here):
                    left = await self._delete(stored.old)
                    return self._done(UPDATED, f"The board in <#{here.channel_id}> now shows the "
                                               "published version.", here, left)
                pick = None      # the message is where it was asked to be; only its text may be old
                continue

            refusal = await self._no_room(pick, stored.channel_id)
            if refusal is None and stored.message not in (None, gone):
                # It has to be deleted afterwards, so it must be in reach.
                found = await self._transport.find(stored.message)
                if found is Found.UNREADABLE:
                    refusal = self._unreadable(stored.message)
                elif found is Found.GONE:
                    gone = stored.message
            if refusal is not None:
                return Result(False, NOT_POSTED, refusal)
            return await self._post(stored, pick or stored.channel_id, board, gone)
        return Result(False, NOT_POSTED, MEANWHILE)

    async def _post(self, stored: Stored, channel_id: str, board: Any,
                    gone: Optional[Message]) -> Result:
        try:
            sent = Message(channel_id, str(await self._transport.send(channel_id, board)))
        except CallFailed as exc:
            return self._not_done(exc, channel_id)
        try:
            kept, before = await self._keep(stored, sent, board)
        except Exception as exc:
            # Nobody can tell whether it is on file, and one that is not would stay for good.
            # If it was, the next update finds it gone and posts it again.
            logger.error(f"Could not record the board message of guild {self.guild_id} "
                         f"({type(exc).__name__})")
            return await self._take_back(sent, NOT_SAVED, f"{NOT_SAVED} It was removed again.",
                                         unexpected=True)
        if not kept:
            return await self._take_back(sent, CHANGED, MEANWHILE)
        logger.info(f"Board posted in guild {self.guild_id} channel {channel_id} "
                    f"(message {sent.message_id})")
        replaced = before.message
        left = await self._delete([m for m in before.standing if m != sent])
        where = f"<#{channel_id}>"
        if replaced is None:
            return self._done(POSTED, f"The info board is live in {where}.", sent, left)
        if replaced == gone:
            return self._done(POSTED_AGAIN, "The old board message was gone, so a fresh one was "
                                            f"posted in {where}.", sent, left)
        title = MOVED if replaced.channel_id != channel_id else POSTED_AGAIN
        return self._done(title, f"The info board is live in {where}.", sent, left)

    async def _keep(self, stored: Stored, sent: Message, board: Any) -> tuple[bool, Stored]:
        """Record ``sent``. A miss is tried again only while what was sent is still what is live
        and the place is free: a draft saved meanwhile, or an old message removed, is no reason
        to lose it."""
        for _ in range(_TRIES):
            if await self._record(stored, sent):
                return True, stored
            now = await self.read()
            if now.message == sent:
                return True, stored      # it landed, and only its answer was lost
            if now.item.live is None or not same_content(now.item.live, board):
                return False, now
            if now.usable is not None and now.message != stored.message:
                return False, now
            stored = now
        return False, stored

    async def _take_back(self, sent: Message, why: str, removed: str, *,
                         unexpected: bool = False) -> Result:
        """Delete the message this step has sent and could not keep. It is never left standing
        without a word: on file where that is possible, else with a link for the admin."""
        try:
            await self._transport.delete(sent)
            return Result(False, NOT_POSTED, removed, unexpected)
        except CallFailed as exc:
            self._log_failure("take back", sent, exc)
        try:
            tracked = await self._write({}, {"$addToSet": {OLD_MESSAGES: sent.stored}})
        except Exception as exc:
            logger.error(f"Could not note a board message for removal ({type(exc).__name__})")
            tracked = False
        if not tracked:
            logger.error(f"Board message {sent.message_id} in guild {self.guild_id} channel "
                         f"{sent.channel_id} is still up and not on file")
        what_now = ("This screen now has a button that removes it." if tracked
                    else "Delete it by hand.")
        return Result(False, NOT_POSTED, f"{why} The message this press had posted could not be "
                                         f"removed. {what_now}\n{self._jump(sent)}", True)

    # -- taking it down

    async def take_down(self, *, recalling: bool = False) -> Result:
        """Delete every message of a board that is not published, and any old copy of one that
        is. Safe to repeat. ``recalling``: this follows a Recall, so a board that is published
        was published again since."""
        for _ in range(_TRIES):
            stored = await self.read()
            if stored.item.live is not None:
                if recalling:
                    return Result(False, NOT_REMOVED, PUBLISHED_AGAIN)
                # What is on the list goes, ``message_id`` too: nobody edits a listed message,
                # so the published board is not in it.
                messages = list(stored.old)
                break
            if stored.usable is None:
                messages = list(stored.standing)
                break
            # From here on nobody edits it, so a Restore posts a new one.
            if await self._write({**still_as_read(stored.item), **stored.same_place()},
                                 {"$addToSet": {OLD_MESSAGES: stored.message.stored}}):
                messages = list(stored.standing)
                break
        else:
            return Result(False, NOT_REMOVED, MEANWHILE)
        if not messages:
            return Result(True, REMOVED, "No message of the board is left to remove.")
        published = stored.item.live is not None
        left = await self._delete(messages)
        if left:
            return Result(False, NOT_REMOVED, self._left_text(left, published))
        what = "The old copy" if published else "The board's message"
        return Result(True, REMOVED, f"{what} in {self._where(messages)} was removed.")

    async def _delete(self, messages: Any) -> list[Message]:
        """Delete ``messages``, all of them on file; the ones that are still up."""
        left = []
        for message in messages:
            try:
                await self._transport.delete(message)
            except CallFailed as exc:
                self._log_failure("delete", message, exc)
                left.append(message)
                continue
            try:
                await self._forget(message)
            except Exception as exc:
                # Harmless: it is gone, and the next step finds that out.
                logger.warning(f"Could not take board message {message.message_id} of guild "
                               f"{self.guild_id} off file ({type(exc).__name__})")
        return left

    async def _forget(self, message: Message) -> None:
        """Take a deleted message off file. The channel stays: a Restore posts there."""
        off = {"$pull": {OLD_MESSAGES: message.stored}}
        ids = {"$in": [message.message_id, int(message.message_id)]}
        if not await self._write({"message_id": ids},
                                 {"$set": {"message_id": None, "posted_at": None}, **off}):
            await self._write({}, off)

    # -- words

    def _log_failure(self, what: str, message: Message, exc: CallFailed) -> None:
        logger.warning(f"Could not {what} board message {message.message_id} in guild "
                       f"{self.guild_id} channel {message.channel_id} (status {exc.status})")

    def _jump(self, message: Message) -> str:
        return f"[Jump to it]({self._transport.link(message)})"

    @staticmethod
    def _where(messages: list[Message]) -> str:
        return ", ".join(dict.fromkeys(f"<#{m.channel_id}>" for m in messages))

    def _left_text(self, left: list[Message], published: bool) -> str:
        what, button = (("An old copy of the board", REMOVE_OLD_BUTTON) if published
                        else ("The board's message", REMOVE_BUTTON))
        return (f"{what} in {self._where(left)} could not be removed. Let the bot see that "
                f"channel, then press **{button}** to try again.")

    def _done(self, title: str, text: str, message: Message, left: list[Message]) -> Result:
        text += f"\n{self._jump(message)}"
        if left:
            text += "\n\n" + self._left_text(left, True)
        return Result(True, title, text)

    def _not_done(self, exc: CallFailed, channel_id: Optional[str] = None) -> Result:
        logger.error(f"Could not put up the board of guild {self.guild_id} (status {exc.status})")
        if exc.forbidden:
            where = f"<#{channel_id}>" if channel_id else "that channel"
            return Result(False, NOT_POSTED, f"I don't have permission to post in {where}.")
        if exc.reading:
            status = f" ({exc.status})" if exc.status is not None else ""
            return Result(False, NOT_POSTED, f"Discord could not be asked about the channel{status}, so "
                                             "the board's message was not updated. Please try again in a "
                                             "moment.", True)
        text = (f"Discord rejected the board message ({exc.status})." if exc.status is not None
                else "Discord did not answer.")
        if exc.unsure:
            text += (" It may have gone through all the same: look in the channel before you try "
                     "again.")
        return Result(False, NOT_POSTED, text, True)
