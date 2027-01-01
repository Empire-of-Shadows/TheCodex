"""The bot's own way to Discord for the board's message (``board_posting.Transport``), through
discord.py and one server's guild object."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any, Optional

import aiohttp
import discord

from Features.Board.board_posting import BoardPoster, CallFailed, Channel, Found, Message
from Features.Board.board_renderer import BoardRenderer
from Features.Board.board_store import board_documents

#: What a board can be posted in.
_POSTABLE = (discord.TextChannel, discord.Thread)


@contextmanager
def _failures(*, reading: bool = False) -> Iterator[None]:
    """Discord's failures as ``CallFailed``; anything else is a mistake of ours and rises."""
    try:
        yield
    except discord.HTTPException as exc:
        raise CallFailed(exc.status, forbidden=isinstance(exc, discord.Forbidden),
                         reading=reading) from exc
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
        raise CallFailed(reading=reading) from exc


class GuildTransport:
    def __init__(self, guild: discord.Guild):
        self.guild = guild

    async def _channel(self, channel_id: str) -> Any:
        """The channel or thread, None when this server has none of that id. The cache holds
        every channel but only the active threads, so a miss is asked of Discord."""
        channel = self.guild.get_channel_or_thread(int(channel_id))
        if channel is not None:
            return channel
        with _failures(reading=True):
            try:
                return await self.guild.fetch_channel(int(channel_id))
            except (discord.NotFound, discord.InvalidData):
                return None

    async def channel(self, channel_id: str) -> Optional[Channel]:
        try:
            channel = await self._channel(channel_id)
        except CallFailed as exc:
            if exc.forbidden:      # a private thread the bot is not in
                return Channel(postable=True, may_post=False)
            raise
        if channel is None:
            return None
        if not isinstance(channel, _POSTABLE):
            return Channel(postable=False, may_post=False)
        mine = channel.permissions_for(self.guild.me)
        write = (mine.send_messages_in_threads if isinstance(channel, discord.Thread)
                 else mine.send_messages)
        return Channel(postable=True, may_post=bool(mine.view_channel and write))

    async def find(self, message: Message) -> Found:
        try:
            channel = await self._channel(message.channel_id)
            if not isinstance(channel, _POSTABLE):
                return Found.GONE
            with _failures():
                await channel.fetch_message(int(message.message_id))
        except CallFailed as exc:
            return Found.GONE if exc.status == 404 else Found.UNREADABLE
        return Found.HERE

    async def send(self, channel_id: str, board: Mapping[str, Any]) -> str:
        channel = await self._channel(channel_id)
        if channel is None:
            raise CallFailed(404)
        layout = BoardRenderer.render_board(board, guild=self.guild)
        with _failures():
            # discord.py sends again after a 5xx; the nonce makes Discord answer the message
            # the first try posted instead of posting another.
            sent = await channel.send(view=layout, nonce=secrets.token_hex(12))
        return str(sent.id)

    async def edit(self, message: Message, board: Mapping[str, Any]) -> bool:
        channel = await self._channel(message.channel_id)
        if channel is None:
            return False
        layout = BoardRenderer.render_board(board, guild=self.guild)
        with _failures():
            try:
                await channel.get_partial_message(int(message.message_id)).edit(view=layout)
            except discord.NotFound:
                return False
        return True

    async def delete(self, message: Message) -> None:
        channel = await self._channel(message.channel_id)
        if channel is None:
            return
        with _failures():
            try:
                await channel.get_partial_message(int(message.message_id)).delete()
            except discord.NotFound:
                pass

    def link(self, message: Message) -> str:
        return (f"https://discord.com/channels/{self.guild.id}/{message.channel_id}/"
                f"{message.message_id}")


def guild_poster(guild: discord.Guild) -> BoardPoster:
    """The board of ``guild`` as the running bot posts it."""
    return BoardPoster(guild.id, board_documents, GuildTransport(guild))
