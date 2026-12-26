import asyncio
import discord
from discord.ext import commands
import datetime

from storage.settings.collections import db_manager
from storage.settings.config_manager import get_config
from storage.settings.layout import readout
from storage.log import get_logger
from Features.channel_scope import in_guild
from utils.assets import ART_BOOST, channel_can_attach, send_with_art

logger = get_logger("BoostTracker")


def format_duration(delta: datetime.timedelta) -> str:
    """Human-readable duration, dropping sub-second precision."""
    return str(delta).split('.')[0]


def boost_level_label(boost_count: int) -> str:
    """The server's boost level for a given boost count."""
    if boost_count >= 14:
        return "Level 3 🚀"
    elif boost_count >= 7:
        return "Level 2 ⭐"
    elif boost_count >= 2:
        return "Level 1 ✨"
    else:
        return "No Level"


def as_utc(value) -> datetime.datetime | None:
    """Coerce a stored timestamp to a tz-aware UTC datetime.

    Mongo strips tzinfo on read and some older documents hold an ISO string, so
    anything read back from a boost collection has to come through here before it
    can be subtracted from ``datetime.now(timezone.utc)``.
    """
    if isinstance(value, str):
        try:
            value = datetime.datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime.datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


class BoostTracker(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db_manager = db_manager
        self._reconcile_task = None
        logger.info("BoostTracker initialized with database storage")

    async def cog_load(self):
        """Schedule a one-shot reconcile to catch boost changes that happened offline."""
        self._reconcile_task = asyncio.create_task(self._reconcile_on_ready())

    def cog_unload(self):
        if self._reconcile_task and not self._reconcile_task.done():
            self._reconcile_task.cancel()

    async def _opted_out(self, user_id, guild_id=None) -> bool:
        """Whether this member has turned off data collection for boosts.

        Fails OPEN: if the preference cache never attached (its startup wiring
        failed), boost tracking behaves exactly as it did before the opt-out
        existed. ``is_opted_out`` already folds in the "all" master switch.

        The id is coerced to ``str`` here, in the bot's own seam. The preference
        document stores it as a string like every other snowflake in codex, and
        the engine cache queries with the id exactly as handed over, so an int
        would match nothing and read as "not opted out". Coercing in the one
        place also unifies the callers: the reconcile pass already holds string
        ids while the live listener holds ints.
        """
        prefs = getattr(self.bot, "privacy_prefs", None)
        if prefs is None:
            return False
        try:
            return await prefs.is_opted_out(str(user_id), "boosts", guild_id=guild_id)
        except Exception as e:
            logger.error(
                f"Could not read privacy preferences for {user_id}: {e}", exc_info=True
            )
            return False

    async def _reconcile_on_ready(self):
        """Sync the active-boosters collection with live Discord state after a restart.

        Boosts start/stop events only fire via on_member_update while the bot is online.
        On startup we diff guild.premium_subscribers against the DB and backfill the
        event log in both directions. No channel messages - silent catch-up only.
        """
        await self.bot.wait_until_ready()
        now = datetime.datetime.now(datetime.timezone.utc)

        for guild in self.bot.guilds:
            try:
                config = await get_config(guild.id)
                if not config.boost.get("enabled", False):
                    continue

                # premium_subscribers is derived from the member cache. If this
                # guild isn't fully chunked yet, the live set is incomplete and
                # the diff below would falsely "boost_end" every stored booster.
                # Force a chunk first; skip the guild if it can't be populated.
                if not guild.chunked:
                    try:
                        await guild.chunk()
                    except Exception as chunk_err:
                        logger.warning(
                            f"Skipping boost reconcile for guild {guild.id}: "
                            f"members not chunked ({chunk_err})"
                        )
                        continue

                boosts_collection = self.db_manager.get_collection_manager('serverdata_boosts')
                events_collection = self.db_manager.get_collection_manager('serverdata_boost_events')

                # Snowflake IDs are stored as strings; compare in string space.
                gid = str(guild.id)
                stored = await boosts_collection.find_many({'guild_id': gid})
                stored_by_id = {str(doc['user_id']): doc for doc in stored}
                live_ids = {str(m.id) for m in guild.premium_subscribers}

                # Started boosting while offline → in Discord, missing from DB.
                for member in guild.premium_subscribers:
                    if str(member.id) in stored_by_id:
                        continue
                    # Turning data collection off applies to the catch-up pass
                    # too, or a restart would quietly record what the live
                    # listener is no longer allowed to.
                    if await self._opted_out(member.id, guild.id):
                        continue
                    boost_start = member.premium_since or now
                    await boosts_collection.update_one(
                        {'guild_id': gid, 'user_id': str(member.id)},
                        {'$set': {
                            'guild_id': gid,
                            'user_id': str(member.id),
                            'username': str(member),
                            'boost_start': boost_start,
                            'guild_name': str(guild.name),
                            'current_boosts': guild.premium_subscription_count,
                        }},
                        upsert=True,
                    )
                    await events_collection.create_one({
                        'guild_id': gid,
                        'user_id': str(member.id),
                        'username': str(member),
                        'event_type': 'boost_start',
                        'timestamp': member.premium_since or now,
                        'total_boosts': guild.premium_subscription_count,
                        'backfilled': True,
                    })
                    logger.info(f"Backfilled boost_start for {member} in {guild.name}")

                # Stopped boosting while offline → in DB, gone from Discord.
                for user_id, doc in stored_by_id.items():
                    if user_id in live_ids:
                        continue
                    # The opt-out is forward-only: it stops new writes and never
                    # removes what was stored before it was set. That governs the
                    # boost_end EVENT below, which is skipped. It does not govern
                    # this row: every reader treats the active-boosters collection
                    # as "who is boosting right now", so keeping it would have Codex
                    # tell admins and the member's own dashboard that they are still
                    # boosting. Clear it and record nothing (ruled 2026-08-19; the
                    # matching case in on_member_update is handled the same way).
                    if await self._opted_out(user_id, gid):
                        await self._clear_active_booster(gid, user_id)
                        continue
                    start = as_utc(doc.get('boost_start'))
                    duration = format_duration(now - start) if start else "Unknown"
                    await boosts_collection.delete_one({'guild_id': gid, 'user_id': user_id})
                    await events_collection.create_one({
                        'guild_id': gid,
                        'user_id': user_id,
                        'username': doc.get('username', str(user_id)),
                        'event_type': 'boost_end',
                        'timestamp': now,
                        'duration': duration,
                        'total_boosts': guild.premium_subscription_count,
                        'backfilled': True,
                    })
                    logger.info(f"Backfilled boost_end for user {user_id} in {guild.name}")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error(f"Boost reconcile failed for guild {guild.id}: {e}", exc_info=True)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        """Track when members start or stop boosting."""
        # Cheap check first: this event fires on every nick/role/presence change.
        # Only touch config/DB when the boost state actually changed.
        if before.premium_since == after.premium_since:
            return

        config = await get_config(after.guild.id)
        if not config.boost.get("enabled", False):
            return

        # Nothing is stored and nothing is announced for a member who has turned
        # data collection off. The announcement goes too, deliberately: it prints
        # the very details that are not being kept, so posting it while not
        # collecting would be incoherent.
        #
        # One exception, ruled 2026-08-19: a boost STOP still clears their row from
        # the active-boosters collection. That collection is read as a live fact -
        # dashboard/routers/activity.py, dashboard/services/overview.py and
        # admin/actions/tracker_actions.py all state that presence in it means
        # boosting NOW - so leaving the row behind makes Codex keep telling admins,
        # and the member's own dashboard, that they are boosting when they stopped.
        # Forward-only is about not writing NEW records about them; removing a
        # record that has become false is the opposite of a new record, and letting
        # a privacy switch publish a false claim indefinitely is not what it is for.
        # No boost_end event and no announcement, because those would be new writes.
        if await self._opted_out(after.id, after.guild.id):
            if before.premium_since and not after.premium_since:
                await self._clear_active_booster(after.guild.id, after.id)
            logger.info(
                f"Boost change for {after.id} in guild {after.guild.id} not tracked: "
                f"data collection is turned off for this member"
            )
            return

        if not before.premium_since and after.premium_since:
            await self.log_boost_start(after)
        elif before.premium_since and not after.premium_since:
            await self.log_boost_end(before)

    async def _clear_active_booster(self, guild_id, user_id) -> None:
        """Drop a member's row from the active-boosters collection, recording nothing.

        Used for members who have turned data collection off: the row has to go
        because every reader treats the collection as "who is boosting right now",
        but no event may be logged and nothing may be announced.
        """
        try:
            boosts_collection = self.db_manager.get_collection_manager('serverdata_boosts')
            await boosts_collection.delete_one(
                {'guild_id': str(guild_id), 'user_id': str(user_id)}
            )
        except Exception as e:
            logger.error(f"Error clearing active booster row: {e}", exc_info=True)

    async def log_boost_start(self, member: discord.Member):
        """Log when a member starts boosting."""
        now = datetime.datetime.now(datetime.timezone.utc)
        guild_id = str(member.guild.id)
        user_id = str(member.id)
        # Discord's authoritative boost-start timestamp (survives bot restarts).
        boost_start = member.premium_since or now

        boost_doc = {
            'guild_id': guild_id,
            'user_id': user_id,
            'username': str(member),
            'boost_start': boost_start,
            'guild_name': str(member.guild.name),
            'current_boosts': member.guild.premium_subscription_count,
        }

        # Upsert in boosts collection (keyed by guild_id + user_id)
        try:
            boosts_collection = self.db_manager.get_collection_manager('serverdata_boosts')
            await boosts_collection.update_one(
                {'guild_id': guild_id, 'user_id': user_id},
                {'$set': boost_doc},
                upsert=True
            )
        except Exception as e:
            logger.error(f"Error saving boost start to DB: {e}", exc_info=True)

        # Log the event
        try:
            events_collection = self.db_manager.get_collection_manager('serverdata_boost_events')
            await events_collection.create_one({
                'guild_id': guild_id,
                'user_id': user_id,
                'username': str(member),
                'event_type': 'boost_start',
                'timestamp': now,
                'total_boosts': member.guild.premium_subscription_count
            })
        except Exception as e:
            logger.error(f"Error saving boost event to DB: {e}", exc_info=True)

        # Send to log channel
        await self.send_boost_log(
            member.guild,
            f"🚀 **Server Boosted**\n"
            f"**User:** {member.mention} (`{member}`)\n"
            f"**Action:** Started boosting the server!\n"
            f"**Total Boosts:** {member.guild.premium_subscription_count}\n"
            f"**{readout('trackers', 'boost_level')}:** {boost_level_label(member.guild.premium_subscription_count)}\n"
            f"**Time:** {now.strftime('%Y-%m-%d %H:%M:%S')} UTC",
            art=ART_BOOST,
        )

    async def log_boost_end(self, member: discord.Member):
        """Log when a member stops boosting."""
        now = datetime.datetime.now(datetime.timezone.utc)
        guild_id = str(member.guild.id)
        user_id = str(member.id)

        # Duration from Discord's own boost-start timestamp (no DB read needed).
        if member.premium_since:
            duration = format_duration(now - member.premium_since)
        else:
            duration = "Unknown"

        # Remove from active boosters
        try:
            boosts_collection = self.db_manager.get_collection_manager('serverdata_boosts')
            await boosts_collection.delete_one({'guild_id': guild_id, 'user_id': user_id})
        except Exception as e:
            logger.error(f"Error removing active booster from DB: {e}", exc_info=True)

        # Log the event
        try:
            events_collection = self.db_manager.get_collection_manager('serverdata_boost_events')
            await events_collection.create_one({
                'guild_id': guild_id,
                'user_id': user_id,
                'username': str(member),
                'event_type': 'boost_end',
                'timestamp': now,
                'duration': duration,
                'total_boosts': member.guild.premium_subscription_count
            })
        except Exception as e:
            logger.error(f"Error saving boost end event to DB: {e}", exc_info=True)

        # Send to log channel
        await self.send_boost_log(
            member.guild,
            f"😔 **Boost Removed**\n"
            f"**User:** {member.mention} (`{member}`)\n"
            f"**Action:** Stopped boosting the server\n"
            f"**Boost Duration:** {duration}\n"
            f"**Total Boosts:** {member.guild.premium_subscription_count}\n"
            f"**{readout('trackers', 'boost_level')}:** {boost_level_label(member.guild.premium_subscription_count)}\n"
            f"**Time:** {now.strftime('%Y-%m-%d %H:%M:%S')} UTC"
        )

    async def send_boost_log(self, guild: discord.Guild, message: str, *, art: str | None = None):
        """Send boost log to designated channel from guild config.

        ``art`` (an ``ART_*`` name from utils/assets.py) puts that crest beside the text:
        the same text, as a Components v2 message with the crest as its accessory. It is
        only used where the bot may attach files; otherwise, or if Discord refuses the
        picture, the plain text goes out exactly as before. The post is never edited, so
        it uploads once.
        """
        config = await get_config(guild.id)

        channel_id = config.boost.get("channel_id")
        if not channel_id:
            logger.debug(f"No boost log channel configured for guild {guild.name}, skipping log")
            return

        log_channel = in_guild(self.bot.get_channel(channel_id), guild.id, where="boost log")
        if not log_channel:
            logger.debug(f"Boost log channel {channel_id} not found in guild {guild.name}")
            return

        try:
            if art is None:
                await log_channel.send(message)
            else:
                def pictured() -> dict:
                    # One TextDisplay: send_with_art turns it into the text with the
                    # crest beside it. A mention in it pings exactly as in plain text.
                    layout = discord.ui.LayoutView(timeout=None)
                    layout.add_item(discord.ui.TextDisplay(message))
                    return {"view": layout}

                await send_with_art(
                    log_channel.send, art, pictured,
                    plain=lambda: {"content": message},
                    can_attach=channel_can_attach(log_channel),
                    guild_id=getattr(getattr(log_channel, "guild", None), "id", None),
                )
        except discord.Forbidden:
            logger.warning(f"No permission to send messages in {log_channel.name}")


async def setup(bot):
    """Required setup function for cog loading."""
    await bot.add_cog(BoostTracker(bot))
