"""The dashboard's own way to Discord for the board's message (``board_posting.Transport``):
REST calls with the bot's token, one server at a time.

The twin of ``Features/Board/board_transport.py``, which has the running bot's objects at hand;
the two judge alike. What to post, move or delete is decided in ``board_posting.py`` only.
Nothing here logs: an address names a channel, and a body holds the board.
"""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Mapping
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional

import discord
import httpx
from discord.http import handle_message_parameters

from dashboard import config, db
from dashboard._engine.discord_cache import (
    PERMISSION_BITS,
    compute_channel_permissions,
    discord_cache,
)
from Features.Board.board_posting import BoardPoster, CallFailed, Channel, Found, Message
from Features.Board.board_renderer import BoardRenderer

_THREADS = (10, 11, 12)
#: What a board can be posted in: text and announcement channels, and threads.
_POSTABLE = (0, 5, *_THREADS)

#: Whom a board may ping: as ``startup/bot.py`` sets it for everything the bot sends.
_MENTIONS = discord.AllowedMentions(everyone=False, roles=False, users=True)

_READ_TIMEOUT = httpx.Timeout(5.0)
_WRITE_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
#: The longest rate limit that is waited out while an admin watches the page.
_MAX_WAIT = 3.0


def _wait(answer: httpx.Response) -> Optional[float]:
    """How long a 429 asks to wait, None when that is too long or not readable."""
    try:
        seconds = float(answer.headers.get("Retry-After", ""))
    except ValueError:
        return None
    return seconds if 0 <= seconds <= _MAX_WAIT else None


async def _call(method: str, path: str, **body: Any) -> httpx.Response:
    """One call; anything but a 2xx raises ``CallFailed``. Only a 429 is sent again, once:
    Discord did nothing then. After any other failure a send may have landed."""
    reading = method == "GET"
    if not config.BOT_TOKEN:
        raise CallFailed(reading=True)
    timeout = _READ_TIMEOUT if reading else _WRITE_TIMEOUT
    headers = {"Authorization": f"Bot {config.BOT_TOKEN}"}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            answer = await client.request(method, f"{config.DISCORD_API_BASE}{path}", headers=headers, **body)
            if answer.status_code == 429 and (wait := _wait(answer)) is not None:
                await asyncio.sleep(wait)
                answer = await client.request(method, f"{config.DISCORD_API_BASE}{path}", headers=headers, **body)
    except (httpx.HTTPError, OSError):
        raise CallFailed(reading=reading) from None
    if not answer.is_success:
        raise CallFailed(answer.status_code, forbidden=answer.status_code == 403, reading=reading)
    return answer


async def _read(path: str, kind: type) -> Any:
    """The body of a GET. One that is not of ``kind`` (a page of some proxy) is no answer."""
    answer = await _call("GET", path)
    try:
        body = answer.json()
    except ValueError:
        raise CallFailed(reading=True) from None
    if not isinstance(body, kind):
        raise CallFailed(reading=True)
    return body


def _timed_out(member: Mapping[str, Any]) -> bool:
    until = member.get("communication_disabled_until")
    try:
        return bool(until) and datetime.fromisoformat(until) > datetime.now(timezone.utc)
    except (TypeError, ValueError):
        return False


class DashboardTransport:
    """One server's Discord, for one request."""

    def __init__(self, guild_id: str):
        self.guild_id = str(int(guild_id))
        self._channels: dict[str, Optional[dict]] = {}

    async def _channel(self, channel_id: str) -> Optional[dict]:
        """The channel or thread, None when this server has none of that id. Another server's
        is not there either, however well the bot can see it."""
        if channel_id not in self._channels:
            try:
                row = await _read(f"/channels/{int(channel_id)}", dict)
            except CallFailed as exc:
                if exc.status != 404:
                    raise
                row = None
            if row is not None and str(row.get("guild_id")) != self.guild_id:
                row = None
            self._channels[channel_id] = row
        return self._channels[channel_id]

    async def channel(self, channel_id: str) -> Optional[Channel]:
        try:
            row = await self._channel(channel_id)
        except CallFailed as exc:
            if exc.forbidden:      # one the bot cannot see
                return Channel(postable=True, may_post=False)
            raise
        if row is None:
            return None
        if row.get("type") not in _POSTABLE:
            return Channel(postable=False, may_post=False)
        return Channel(postable=True, may_post=await self._may_post(row))

    async def _may_post(self, row: Mapping[str, Any]) -> bool:
        """Asked of Discord now, not of the page's cache: an admin may have put it right a
        moment ago. A thread has its parent's permissions."""
        write = "send_messages"
        if row["type"] in _THREADS:
            write = "send_messages_in_threads"
            parent = await self._channel(str(row.get("parent_id")))
            if parent is None:
                raise CallFailed(reading=True)
            row = parent
        bot_id = await discord_cache.bot_id()
        if not bot_id:
            raise CallFailed(reading=True)
        roles = await _read(f"/guilds/{self.guild_id}/roles", list)
        me = await _read(f"/guilds/{self.guild_id}/members/{bot_id}", dict)
        bits = compute_channel_permissions(
            self.guild_id, roles, bot_id, me.get("roles") or [], row.get("permission_overwrites") or [])
        if bits & PERMISSION_BITS["administrator"]:
            return True
        return not _timed_out(me) and all(
            bits & PERMISSION_BITS[name] for name in ("view_channel", write))

    async def find(self, message: Message) -> Found:
        try:
            row = await self._channel(message.channel_id)
            if row is None or row.get("type") not in _POSTABLE:
                return Found.GONE
            await _call("GET", self._address(message))
        except CallFailed as exc:
            return Found.GONE if exc.status == 404 else Found.UNREADABLE
        return Found.HERE

    async def send(self, channel_id: str, board: Mapping[str, Any]) -> str:
        if await self._channel(channel_id) is None:
            raise CallFailed(404)
        body = await self._message(board, nonce=secrets.token_hex(12))
        answer = await _call("POST", f"/channels/{int(channel_id)}/messages", json=body)
        try:
            return str(int(answer.json()["id"]))
        except (ValueError, KeyError, TypeError):
            raise CallFailed() from None      # posted, and nobody can say as what

    async def edit(self, message: Message, board: Mapping[str, Any]) -> bool:
        if await self._channel(message.channel_id) is None:
            return False
        body = await self._message(board)
        try:
            await _call("PATCH", self._address(message), json=body)
        except CallFailed as exc:
            if exc.status == 404:
                return False
            raise
        return True

    async def delete(self, message: Message) -> None:
        if await self._channel(message.channel_id) is None:
            return
        try:
            await _call("DELETE", self._address(message))
        except CallFailed as exc:
            if exc.status != 404:
                raise

    def link(self, message: Message) -> str:
        return (f"https://discord.com/channels/{self.guild_id}/{message.channel_id}/"
                f"{message.message_id}")

    @staticmethod
    def _address(message: Message) -> str:
        return f"/channels/{int(message.channel_id)}/messages/{int(message.message_id)}"

    async def _message(self, board: Mapping[str, Any], **more: Any) -> dict:
        """The request body discord.py makes for the layout the bot would send. ``nonce`` comes
        with ``enforce_nonce``, so a message that reached Discord twice is posted once."""
        server = await _read(f"/guilds/{self.guild_id}", dict)
        icon = server.get("icon")
        # What the renderer reads of a guild: its name and its icon's address.
        guild = SimpleNamespace(
            name=str(server.get("name") or ""),
            icon=discord.Asset._from_guild_icon(None, int(self.guild_id), icon) if icon else None)
        layout = BoardRenderer.render_board(board, guild=guild)
        with handle_message_parameters(view=layout, allowed_mentions=_MENTIONS, **more) as made:
            return dict(made.payload)


def dashboard_poster(guild_id: str) -> BoardPoster:
    """The board of one server as the dashboard posts it."""
    return BoardPoster(int(guild_id), lambda: db.board_content(), DashboardTransport(guild_id))
