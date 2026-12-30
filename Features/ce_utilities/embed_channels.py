"""Where ``/embed create`` may be used and where it may post (owner rulings 2026-12-29).

Three things decide it, asked again on every press:

- the server's Embed Channels setting (``storage/settings/embed_rules.py``
  ``EmbedChannels``). It limits members, never an embed admin (``is_admin_check``);
- announcement channels: the server's Announcement Channel and every channel of Discord's
  announcement type. Only an embed admin may post there or is shown them;
- Discord's permissions: the member's OWN View Channel and Send Messages in the channel
  (Send Messages in Threads in a thread), and the bot's in any channel but the one the
  builder is open in (there a post the bot cannot make goes out as the interaction's own
  reply, which needs none).

A thread counts as the channel it is in for the first two. Everything fails closed: what
cannot be read is not allowed, and settings that could not be loaded raise, so the caller's
error handler answers (as ``embed_switch`` does), never as "no limits".

This module has no ``setup()``, so the cog loader leaves it alone.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Optional

import discord

from Features.channel_scope import in_guild
from storage.log import get_logger
from storage.settings.config_manager import get_config
from storage.settings.embed_rules import EmbedChannels, read_embed_channels

logger = get_logger("EmbedChannels")

_Type = discord.ChannelType
#: Channels a message can be sent to. Forum and media channels hold posts (threads) only.
POSTING_TYPES = frozenset({_Type.text, _Type.news, _Type.voice, _Type.stage_voice})
#: Their chat opens only for somebody who may join them.
VOICE_TYPES = frozenset({_Type.voice, _Type.stage_voice})
THREAD_TYPES = frozenset({_Type.public_thread, _Type.private_thread, _Type.news_thread})
_NEWS_TYPES = frozenset({_Type.news, _Type.news_thread})
_POST_TYPES = frozenset({_Type.forum, _Type.media})

#: How long Discord may take to answer about one channel. These questions come before the
#: press is answered (Discord waits three seconds), and discord.py retries for far longer.
DISCORD_WAIT_SECONDS = 0.8

#: How many channels a refusal names.
NAMED_CHANNELS_MAX = 10

PICK_ANOTHER = "Pick another one with the **Channel** button."
TARGET_GONE = (
    "The channel this was going to is gone, or you can no longer see it. " + PICK_ANOTHER
)
TARGET_ANNOUNCEMENT = "Only admins can post embeds in an announcement channel. " + PICK_ANOTHER
TARGET_NOT_ALLOWED = "This server does not allow embeds in {channel}. " + PICK_ANOTHER
TARGET_NO_SEND = "You cannot send messages in {channel}. " + PICK_ANOTHER
TARGET_NO_COMMANDS = "You cannot use commands in {channel}. " + PICK_ANOTHER
TARGET_BOT_CANNOT = (
    "I cannot post in {channel}: I need {needs} there. Ask an admin, or pick another one "
    "with the **Channel** button."
)


def is_thread(channel) -> bool:
    return getattr(channel, "type", None) in THREAD_TYPES


def rule_id(channel) -> Optional[int]:
    """The id the channel list and the announcement rule judge: a thread's parent."""
    if is_thread(channel):
        return getattr(channel, "parent_id", None)
    return getattr(channel, "id", None)


def bot_missing(bot: discord.Permissions, channel, *, embed_links: bool = False) -> list[str]:
    """The names of what the bot lacks, out of ``bot`` (what it holds in ``channel``), to
    send a message there itself. ``embed_links``: the message is an embed."""
    thread = is_thread(channel)
    voice = getattr(channel, "type", None) in VOICE_TYPES
    return [
        label for held, label in (
            (bot.view_channel, "View Channel"),
            (bot.send_messages_in_threads if thread else bot.send_messages,
             "Send Messages in Threads" if thread else "Send Messages"),
            (bot.connect or not voice, "Connect"),
            (bot.embed_links or not embed_links, "Embed Links"),
        ) if not held
    ]


@dataclass(frozen=True)
class EmbedScope:
    """What one press by one member may do, and where."""

    interaction: discord.Interaction
    admin: bool
    channels: EmbedChannels
    announcement_id: Optional[str]

    # -- permissions ---------------------------------------------------------------

    def _here(self, channel) -> bool:
        return getattr(channel, "id", None) == self.interaction.channel_id

    def member_permissions(self, channel) -> discord.Permissions:
        """What the member holds in ``channel``. For the channel of the press this is
        Discord's own answer; nothing when it cannot be worked out."""
        try:
            if self._here(channel):
                return self.interaction.permissions
            return channel.permissions_for(self.interaction.user)
        except Exception as e:
            logger.warning(f"Could not read a member's permissions in a channel: {type(e).__name__}")
            return discord.Permissions.none()

    def bot_permissions(self, channel) -> discord.Permissions:
        """What the bot holds in ``channel``, read the same way."""
        try:
            if self._here(channel):
                return self.interaction.app_permissions
            return channel.permissions_for(self.interaction.guild.me)
        except Exception as e:
            logger.warning(f"Could not read the bot's permissions in a channel: {type(e).__name__}")
            return discord.Permissions.none()

    # -- the server's rules --------------------------------------------------------

    def listed(self, channel) -> bool:
        """Whether Embed Channels lets this person use embeds in ``channel``."""
        return self.admin or self.channels.allows(rule_id(channel))

    def _parent(self, channel):
        """The channel a thread is in, or None when the server's list does not hold it."""
        parent_id = getattr(channel, "parent_id", None)
        return None if parent_id is None else self.interaction.guild.get_channel(parent_id)

    def is_announcement(self, channel) -> bool:
        """A thread is judged by its channel's type too: an ordinary thread stays ordinary
        when its text channel is turned into an announcement channel."""
        kinds = [getattr(channel, "type", None)]
        if is_thread(channel):
            kinds.append(getattr(self._parent(channel), "type", None))
        return (
            any(kind in _NEWS_TYPES for kind in kinds)
            or (self.announcement_id is not None and str(rule_id(channel)) == self.announcement_id)
        )

    def problem(self, channel, *, embed_links: bool = False) -> Optional[str]:
        """Why this person cannot post in ``channel`` right now, or None.

        ``embed_links``: the message is an embed, which the bot may only send to another
        channel with Embed Links there."""
        thread = is_thread(channel)
        if channel is None or not (thread or channel.type in POSTING_TYPES):
            return TARGET_GONE
        own = self.member_permissions(channel)
        if not own.view_channel:
            return TARGET_GONE
        if not self.admin and self.is_announcement(channel):
            return TARGET_ANNOUNCEMENT
        if thread and not self.admin and self._parent(channel) is None:
            return TARGET_GONE  # what it is a thread of cannot be judged
        name = f"<#{channel.id}>"
        if not self.listed(channel):
            return TARGET_NOT_ALLOWED.format(channel=name)
        may_send = own.send_messages_in_threads if thread else own.send_messages
        if thread and getattr(channel, "locked", False) and not own.manage_threads:
            may_send = False
        voice = channel.type in VOICE_TYPES
        if voice and not own.connect and not self._here(channel):
            may_send = False
        if not may_send:
            return TARGET_NO_SEND.format(channel=name)
        if self._here(channel):
            return None
        # A server that keeps commands out of a channel keeps them out from elsewhere too.
        # Members only: an admin may post to an announcement or rules channel this way.
        if not self.admin and not own.use_application_commands:
            return TARGET_NO_COMMANDS.format(channel=name)
        needs = bot_missing(self.bot_permissions(channel), channel, embed_links=embed_links)
        if needs:
            return TARGET_BOT_CANNOT.format(channel=name, needs=" and ".join(needs))
        return None

    # -- finding channels ----------------------------------------------------------

    async def find(self, channel_id):
        """The channel with this id in this server, or None when it is gone. A thread
        Discord archived is not in the cache, so it is asked for. Raises when Discord
        did not answer in ``DISCORD_WAIT_SECONDS``."""
        interaction = self.interaction
        if channel_id is None or str(channel_id) == str(interaction.channel_id):
            return getattr(interaction, "channel", None)
        channel = interaction.guild.get_channel_or_thread(int(channel_id))
        if channel is None:
            try:
                channel = await asyncio.wait_for(
                    interaction.client.fetch_channel(int(channel_id)), DISCORD_WAIT_SECONDS)
            except (discord.NotFound, discord.Forbidden, discord.InvalidData):
                return None
        return in_guild(channel, interaction.guild.id, where="an embed for another channel")

    async def post_problem(self, channel, *, embed_links: bool = False) -> Optional[str]:
        """``problem``, plus what only Discord can answer: a private thread is open to its
        members and to Manage Threads. Raises when Discord did not answer."""
        problem = self.problem(channel, embed_links=embed_links)
        if problem is not None or channel.type is not _Type.private_thread or self._here(channel):
            return problem
        if self.member_permissions(channel).manage_threads:
            return None
        try:
            await asyncio.wait_for(
                channel.fetch_member(self.interaction.user.id), DISCORD_WAIT_SECONDS)
        except (discord.NotFound, discord.Forbidden):
            return TARGET_GONE
        return None

    def choices(self, *, embed_links: bool = False, also=None) -> list:
        """Every channel this person may post to right now, in the server's own order.

        Threads are not listed one by one; the one the command was run in is, and so is
        ``also`` (the channel picked so far, which the caller has judged by ``post_problem``)."""
        found = [c for c in self.interaction.guild.channels
                 if self.problem(c, embed_links=embed_links) is None]
        found.sort(key=_order)
        for extra in (also, getattr(self.interaction, "channel", None)):
            if (is_thread(extra) and all(c.id != extra.id for c in found)
                    and self.problem(extra, embed_links=embed_links) is None):
                found.insert(0, extra)
        return found

    def usable_channels(self) -> list:
        """The channels to name to somebody refused: the ones Embed Channels allows and
        they can use themselves. A forum is named when they may write in its posts."""
        found = []
        for channel in self.interaction.guild.channels:
            if channel.type in _POST_TYPES:
                own = self.member_permissions(channel)
                usable = (own.view_channel and own.send_messages_in_threads
                          and self.listed(channel) and not self.is_announcement(channel))
            else:
                usable = self.problem(channel) is None
            if usable and self.member_permissions(channel).use_application_commands:
                found.append(channel)
        return sorted(found, key=_order)


def _order(channel) -> tuple:
    """Discord's order: by category (none first), text before voice, then position."""
    category = getattr(channel, "category", None)
    return (
        -1 if category is None else category.position,
        channel.type in VOICE_TYPES,
        channel.position,
        channel.id,
    )


async def ping_settings(guild_id: int) -> dict:
    """The server's ``embed`` section, for who may ping whom. Raises when the settings could
    not be read: Never Ping binds admins too, so nobody may go on without it. Read past the
    cache, so a Post follows a Never Ping saved a moment before."""
    config = await get_config(guild_id, use_cache=False)
    if getattr(config, "_load_failed", False):
        raise RuntimeError("the server's settings could not be read")
    return config.embed if isinstance(config.embed, dict) else {}


async def embed_scope(interaction: discord.Interaction) -> EmbedScope:
    """The rules for this press. Raises when the settings could not be read, except for
    somebody who is an admin without them (Manage Server): the settings never limit them.
    Somebody whose admin check fails is held to the members' rules."""
    from Features.ce_utilities.create_embed import is_admin_check
    try:
        admin = await is_admin_check(interaction) is True
    except Exception as e:
        logger.warning(f"Could not check for an embed admin, so the member rules apply: {e!r}")
        admin = False
    if admin:
        return EmbedScope(interaction, True, EmbedChannels(), None)
    config = await get_config(interaction.guild.id)
    if getattr(config, "_load_failed", False):
        raise RuntimeError("the server's settings could not be read")
    announcement = (config.announcement or {}).get("channel_id")
    return EmbedScope(
        interaction, False, read_embed_channels(config.embed),
        str(announcement) if announcement else None,
    )


async def channel_refusal(interaction: discord.Interaction) -> Optional[str]:
    """What ``/embed create`` answers in a channel it may not be used in, or None."""
    scope = await embed_scope(interaction)
    if scope.admin or not scope.channels.limited:
        return None
    if scope.listed(getattr(interaction, "channel", None)):
        return None
    usable = scope.usable_channels()
    if not usable:
        return (
            "You cannot use `/embed create` in this channel, and this server has no other "
            "channel where you can use it right now. An admin can change that."
        )
    named = ", ".join(f"<#{c.id}>" for c in usable[:NAMED_CHANNELS_MAX])
    left = len(usable) - NAMED_CHANNELS_MAX
    more = f" and {left} more" if left > 0 else ""
    return f"You cannot use `/embed create` in this channel. You can use it in {named}{more}."


__all__ = [
    "EmbedScope", "NAMED_CHANNELS_MAX", "POSTING_TYPES", "TARGET_ANNOUNCEMENT",
    "TARGET_BOT_CANNOT", "TARGET_GONE", "TARGET_NOT_ALLOWED", "TARGET_NO_COMMANDS", "TARGET_NO_SEND",
    "THREAD_TYPES", "bot_missing", "channel_refusal", "embed_scope", "is_thread", "rule_id",
]
