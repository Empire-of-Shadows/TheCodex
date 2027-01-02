"""Gamertags of members who left: deleted 30 days later, with their id in others' share lists.

Owner ruling 2027-01-01, the second exception to "data is never deleted from a server the bot
is in". Until then the tags are kept for a return and nobody sees them: ``/gamertag view``
shows only people Discord says are in the server.

``left_at`` on the member's own record is the clock. It is set when the departure arrives, or
by the daily pass for one the bot missed (so those count from the day they are noticed), and
cleared by a rejoin, by the daily pass that sees the member, and by any save.

Somebody who saved no tags has no record to put a clock on, and none is made for them. Their id
is taken out of share lists once Discord says they are gone and nothing already stored shows
them here in the last 30 days: no member snapshot row refreshed since, and no leave event (those
are kept exactly 30 days). Whoever paused data collection has neither, so their id goes at the
next daily pass: early, never late.

"Gone" is only ever Discord's own "unknown member". The member list not holding somebody is the
reason to ask, never the answer. Deletes stored data, so it runs only in the production
application. Logs counts only.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import discord
from discord.ext import commands, tasks

from Features.Gamertags.store import COLLECTION_KEY, forget_in_share_lists
from storage.log import get_logger
from storage.settings.collections import db_manager
from storage.settings.gamertag_rules import DEPARTED_TAGS_KEPT_DAYS, ENTRIES
from storage.settings.production_app import owns_stored_data

logger = get_logger("GamertagsDeparted")

KEPT_SECONDS = DEPARTED_TAGS_KEPT_DAYS * 86400

#: Discord's "Unknown Member" and "Unknown User". Its "Unknown Guild" is also a NotFound, and
#: says nothing about the member.
_GONE_CODES = frozenset({10007, 10013})


def _member_list_known(guild: Any) -> bool:
    return not getattr(guild, "unavailable", False) and bool(guild.chunked)


async def _is_gone(guild: Any, user_id: str) -> Optional[bool]:
    """Ask Discord. None when it did not say."""
    if not user_id.isdigit():
        return None
    try:
        await guild.fetch_member(int(user_id))
    except discord.NotFound as e:
        return True if e.code in _GONE_CODES else None
    except Exception as e:
        logger.warning(f"Discord did not say whether a member of guild {guild.id} is still "
                       f"there ({type(e).__name__}); asked again tomorrow")
        return None
    return False


async def mark_left(gamertags: Any, guild_id: Any, user_id: Any, *, just_now: bool = False) -> None:
    """Start the 30 days. Running ones go on, unless the member left ``just_now``: then an older
    mark is from an earlier departure whose rejoin was missed."""
    unmarked = {} if just_now else {"left_at": {"$exists": False}}
    await gamertags.collection.update_one(
        {"guild_id": str(guild_id), "user_id": str(user_id), **unmarked},
        {"$set": {"left_at": int(time.time())}})


async def mark_back(gamertags: Any, guild_id: Any, user_id: Any) -> None:
    await gamertags.collection.update_one(
        {"guild_id": str(guild_id), "user_id": str(user_id), "left_at": {"$exists": True}},
        {"$unset": {"left_at": ""}})


async def _seen_lately(guild_id: str, user_id: str, members: Any, events: Any) -> bool:
    """Whether anything already stored shows the member here within the 30 days."""
    since = datetime.now(timezone.utc) - timedelta(days=DEPARTED_TAGS_KEPT_DAYS)
    if await members.find_one(
            {"guild_id": guild_id, "id": user_id, "updated_at": {"$gte": since}}):
        return True
    return bool(await events.find_one(
        {"guild_id": guild_id, "data.user_id": user_id, "created_at": {"$gte": since}}))


def _listed(docs: list[dict]) -> set[str]:
    """Everybody named in a share list of these records."""
    named: set[str] = set()
    for doc in docs:
        tags = doc.get("tags") or {}
        for entry in ENTRIES:
            people = (tags.get(entry.key) or {}).get("people")
            named.update(str(p) for p in people or ())
    return named


async def clean_server(guild: Any, gamertags: Any, members: Any, events: Any) -> tuple[int, int]:
    """One server: ``(records deleted, members taken out of share lists)``."""
    if not _member_list_known(guild):
        return 0, 0
    gid = str(guild.id)
    docs = await gamertags.find_many({"guild_id": gid})
    deleted = unlisted = 0
    owners = set()
    for doc in docs:
        uid = str(doc.get("user_id"))
        owners.add(uid)
        left_at = doc.get("left_at")
        if uid.isdigit() and guild.get_member(int(uid)) is not None:
            if left_at is not None:
                await mark_back(gamertags, gid, uid)
            continue
        if left_at is not None and left_at > int(time.time()) - KEPT_SECONDS:
            continue
        gone = await _is_gone(guild, uid)
        if gone is None:
            continue
        if not gone:
            await mark_back(gamertags, gid, uid)
        elif left_at is None:
            await mark_left(gamertags, gid, uid)
        else:
            # The share lists first: this record is what brings the pass back if one fails.
            unlisted += bool(await forget_in_share_lists(gamertags.collection, uid, gid))
            # The very mark that ran out is part of the delete: a rejoin since keeps the record.
            deleted += int(await gamertags.delete_many(
                {"guild_id": gid, "user_id": uid, "left_at": left_at}) or 0)
    for uid in _listed(docs) - owners:
        if uid.isdigit() and guild.get_member(int(uid)) is not None:
            continue
        if await _seen_lately(gid, uid, members, events):
            continue
        if await _is_gone(guild, uid):
            unlisted += bool(await forget_in_share_lists(gamertags.collection, uid, gid))
    return deleted, unlisted


async def sweep_departed_gamertags(bot: Any, gamertags: Any, members: Any, events: Any) -> int:
    """One pass over every server the bot is in. Returns how many records went."""
    if not owns_stored_data(bot):
        return 0
    deleted = unlisted = failed = skipped = 0
    for guild in list(bot.guilds):
        if not _member_list_known(guild):
            skipped += 1
            continue
        try:
            gone, off_lists = await clean_server(guild, gamertags, members, events)
            deleted += gone
            unlisted += off_lists
        except Exception as e:
            failed += 1
            logger.error(f"Gamertag cleanup failed for guild {guild.id} ({type(e).__name__}); "
                         f"tried again tomorrow")
    logger.info(f"Gamertag cleanup: {deleted} records of departed members deleted, {unlisted} "
                f"departed members taken out of share lists, {failed} servers failed, "
                f"{skipped} skipped (member list not loaded)")
    return deleted


class DepartedGamertagsTask(commands.Cog):
    """Marks departures as they happen and runs the sweep at startup and once a day."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.clean_departed_gamertags.start()

    async def cog_unload(self):
        self.clean_departed_gamertags.cancel()

    # The raw event: the other one is silent for a member who was not in the cache.
    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload: discord.RawMemberRemoveEvent):
        if payload.user.bot or not owns_stored_data(self.bot):
            return
        try:
            await mark_left(db_manager.get_collection_manager(COLLECTION_KEY),
                            payload.guild_id, payload.user.id, just_now=True)
        except Exception as e:
            logger.error(f"A departure in guild {payload.guild_id} was not noted for its "
                         f"gamertags ({type(e).__name__}); the daily cleanup notes it")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        try:
            await mark_back(db_manager.get_collection_manager(COLLECTION_KEY),
                            member.guild.id, member.id)
        except Exception as e:
            logger.error(f"A rejoin in guild {member.guild.id} was not noted for its gamertags "
                         f"({type(e).__name__}); the daily cleanup notes it")

    @tasks.loop(hours=24)
    async def clean_departed_gamertags(self):
        try:
            await sweep_departed_gamertags(
                self.bot, *(db_manager.get_collection_manager(name) for name in
                            (COLLECTION_KEY, "serverdata_members", "serverdata_events")))
        except Exception as e:
            # An error that escaped would end the loop until the next restart.
            logger.error(f"Gamertag cleanup failed ({type(e).__name__})")

    @clean_departed_gamertags.before_loop
    async def before_cleanup(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(DepartedGamertagsTask(bot))
