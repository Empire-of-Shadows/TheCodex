import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import discord
import pytz
from discord.ext import commands, tasks

from storage.settings.collections import db_manager
from storage.settings.config_manager import get_guild_config_manager
from storage.log import get_logger
from Features.channel_scope import in_guild

logger = get_logger("PrimeDrops")


def _sent_key(guild_id: int) -> str:
    """Mongo dotted-path field used to track when a drop was posted to a guild."""
    return f"sent_by_guild.{guild_id}"


#: How long a guild waits after a post where every send failed.
POST_RETRY = timedelta(minutes=30)


class DropsNotPosted(Exception):
    """There were drops to post and none could be sent."""


class PrimeDrops(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.collection_manager = None
        self._posted_today: set[tuple[int, str]] = set()
        self._retry_at: Dict[int, datetime] = {}

    async def cog_load(self):
        logger.info("Loading PrimeDrops cog...")
        await self.initialize_drops_database()
        self.drops_tick.start()
        logger.info("PrimeDrops cog loaded successfully")

    async def cog_unload(self):
        logger.info("Unloading PrimeDrops cog...")
        self.drops_tick.cancel()
        logger.info("PrimeDrops cog unloaded")

    def forget_guild(self, guild_id) -> None:
        """Drop this process's "already posted today" marks for one server.

        For the admin panel's Delete Server Data (2026-12-22), which deletes the server's
        stored drop markers; without this the memory would still call today posted for a
        server whose records are gone. Keys are compared as strings."""
        gid = str(guild_id)
        self._posted_today = {k for k in self._posted_today if str(k[0]) != gid}

    async def initialize_drops_database(self):
        try:
            await db_manager.initialize()
            self.collection_manager = db_manager.get_collection_manager('prime_drops')
            logger.info("Prime drops database initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize prime drops database: {e}", exc_info=True)
            raise

    def _create_drop_embed(self, drop: Dict[str, Any]) -> discord.Embed:
        embed = discord.Embed(
            title=drop.get('label', 'Unknown Game'),
            description=drop.get('description', 'No description available'),
            color=discord.Color.blue(),
            timestamp=datetime.now(timezone.utc)
        )

        image_url = drop.get('image_url')
        if image_url:
            embed.set_thumbnail(url=image_url)

        expires = drop.get('expires')
        if expires:
            if isinstance(expires, str):
                embed.add_field(name="Expires", value=expires, inline=True)
            elif isinstance(expires, datetime):
                embed.add_field(name="Expires", value=expires.strftime("%Y-%m-%d %H:%M UTC"), inline=True)

        genres = drop.get('genres')
        if genres:
            embed.add_field(name="Genres", value=genres, inline=True)

        publisher = drop.get('publisher')
        if publisher:
            embed.add_field(name="Publisher", value=publisher, inline=True)

        short_href = drop.get('short_href')
        if short_href:
            embed.add_field(name="Claim Here", value=f"[Get Free Game]({short_href})", inline=True)

        embed.set_footer(text="Amazon Prime Gaming Drops")
        return embed

    def _create_drop_embeds(
        self, drops: list[Dict[str, Any]], title: Optional[str] = None
    ) -> list[discord.Embed]:
        """Build a summary embed listing multiple drops. Used by the greeting browse flow."""
        if not drops:
            return []

        lines: list[str] = []
        for drop in drops:
            label = drop.get('label', 'Unknown Game')
            short_href = drop.get('short_href')
            expires = drop.get('expires')
            expires_str = ""
            if isinstance(expires, str) and expires:
                expires_str = f" · expires {expires}"
            elif isinstance(expires, datetime):
                expires_str = f" · expires {expires.strftime('%Y-%m-%d')}"
            if short_href:
                lines.append(f"- [{label}]({short_href}){expires_str}")
            else:
                lines.append(f"- **{label}**{expires_str}")

        description = "\n".join(lines[:25])  # cap to keep embed under 4096 chars

        embed = discord.Embed(
            title=title or "Free Gaming Drops",
            description=description or "No drops available right now.",
            color=discord.Color.blue(),
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text="Amazon Prime Gaming Drops")
        return [embed]

    async def _fetch_unsent_for_guild(self, guild_id: int) -> list[Dict[str, Any]]:
        if not self.collection_manager:
            return []
        # ScrapePrime deletes expired drops when it next runs; until then an expired one
        # is still stored, so skip it here rather than post a drop nobody can claim.
        now = datetime.now(timezone.utc)
        return await self.collection_manager.find_many(
            {
                _sent_key(guild_id): {"$exists": False},
                "$or": [{"expires_at": {"$exists": False}}, {"expires_at": {"$gt": now}}],
            },
            sort=[("expires", 1)],
        )

    async def _posted_since(self, guild_id: int, since: datetime) -> bool:
        """Whether a drop was already posted to this guild at or after ``since``.

        Read from the per-drop sent markers, which are stored and so survive a
        restart: this is how a catch-up run knows today's post already went out.
        """
        if not self.collection_manager:
            return False
        found = await self.collection_manager.find_one({_sent_key(guild_id): {"$gte": since}})
        return found is not None

    async def _mark_sent_for_guild(
        self, guild_id: int, drops: list[Dict[str, Any]]
    ) -> None:
        now = datetime.now(timezone.utc)
        field = _sent_key(guild_id)
        for drop in drops:
            await self.collection_manager.update_one(
                {"_id": drop["_id"]},
                {"$set": {field: now}},
            )

    async def _post_drops_to_guild(
        self, guild_id: int, channel_id: int, drops: list[Dict[str, Any]]
    ) -> list[Dict[str, Any]]:
        channel = in_guild(self.bot.get_channel(channel_id), guild_id, where="drops post")
        if not channel:
            logger.warning(f"Drops channel {channel_id} not found for guild {guild_id}")
            return []

        posted: list[Dict[str, Any]] = []
        for drop in drops:
            try:
                embed = self._create_drop_embed(drop)
                await channel.send(embed=embed)
                posted.append(drop)
                logger.info(f"Sent drop '{drop.get('label', 'Unknown')}' to guild {guild_id}")
                if len(posted) < len(drops):
                    await asyncio.sleep(1)
            except Exception as e:
                logger.error(
                    f"Failed to send drop '{drop.get('label', 'Unknown')}' to guild {guild_id}: {e}"
                )
        return posted

    async def send_drops_for_guild(self, guild_id: int, guild_config) -> int:
        """Post drops this guild has not yet received, and mark them sent to this guild.

        Returns how many were posted, 0 when there is nothing to post. Raises
        ``DropsNotPosted`` when there were drops and every send failed."""
        if not self.collection_manager:
            logger.warning("Collection manager not initialized, skipping drops send")
            return 0

        channel_id = guild_config.drops.get("channel_id")
        if not channel_id:
            return 0

        drops = await self._fetch_unsent_for_guild(guild_id)
        if not drops:
            logger.info(f"No unsent drops for guild {guild_id}")
            return 0

        logger.info(f"Posting {len(drops)} drops to guild {guild_id}")
        posted = await self._post_drops_to_guild(guild_id, channel_id, drops)

        if not posted:
            raise DropsNotPosted(f"none of {len(drops)} drops could be posted")
        await self._mark_sent_for_guild(guild_id, posted)
        logger.info(f"Marked {len(posted)} drops as sent for guild {guild_id}")

        return len(posted)

    @tasks.loop(minutes=1)
    async def drops_tick(self):
        """Every minute, post for any guild whose drops time has come today.

        Not only ON the minute: a guild whose time passed while the bot was down
        or busy is caught up later the same day, once. The stored per-drop sent
        markers make that safe - only drops this guild never received are
        posted, and a guild that already got a post since today's time is
        skipped, even right after a restart.
        """
        try:
            config_mgr = await get_guild_config_manager()
            guilds = await config_mgr.get_all_configured_guilds()

            # Each key holds the GUILD's local date, which can trail the UTC
            # date by up to a day, so keep anything from UTC yesterday on.
            # Cutting at UTC today dropped a western server's key at UTC
            # midnight while its own day was still running.
            now_utc = datetime.now(timezone.utc)
            keep_from = (now_utc - timedelta(days=1)).strftime("%Y-%m-%d")
            self._posted_today = {
                k for k in self._posted_today if k[1] >= keep_from
            }

            for guild_id in guilds:
                try:
                    guild_config = await config_mgr.get_config(guild_id)
                    drops_cfg = guild_config.drops

                    if not drops_cfg.get("enabled", False):
                        continue
                    if not drops_cfg.get("channel_id"):
                        continue

                    hour = drops_cfg.get("post_hour", 6)
                    minute = drops_cfg.get("post_minute", 30)
                    tz_name = drops_cfg.get("timezone", "America/Chicago")

                    try:
                        tz = pytz.timezone(tz_name)
                    except pytz.UnknownTimeZoneError:
                        logger.warning(f"Unknown timezone '{tz_name}' for guild {guild_id}; skipping")
                        continue

                    now_local = datetime.now(tz)
                    today_key = (guild_id, now_local.strftime("%Y-%m-%d"))

                    if today_key in self._posted_today:
                        continue
                    if self._retry_at.get(guild_id, now_utc) > now_utc:
                        continue

                    if (now_local.hour, now_local.minute) < (hour, minute):
                        continue  # today's time has not come yet

                    if (now_local.hour, now_local.minute) != (hour, minute):
                        # Past the time: a catch-up, unless today's post is
                        # already on file (the bot restarted after posting).
                        # Today's time is built from the local wall clock, so
                        # it is right on a daylight-saving change day too.
                        scheduled = tz.localize(
                            now_local.replace(tzinfo=None, hour=hour, minute=minute,
                                              second=0, microsecond=0)
                        ).astimezone(timezone.utc)
                        if await self._posted_since(guild_id, scheduled):
                            self._posted_today.add(today_key)
                            logger.info(
                                f"Drops for guild {guild_id} already posted today; not catching up"
                            )
                            continue
                        logger.info(
                            f"Catch-up drops post for guild {guild_id} (scheduled "
                            f"{hour:02d}:{minute:02d} {tz_name}, now {now_local.strftime('%H:%M')})"
                        )
                    else:
                        logger.info(
                            f"Scheduled drops post for guild {guild_id} "
                            f"({hour:02d}:{minute:02d} {tz_name})"
                        )
                    # Mark as posted only AFTER a successful send, so a send that raises
                    # isn't recorded as done (which would skip the guild for the day).
                    # A failed one is tried again later the same day.
                    try:
                        await self.send_drops_for_guild(guild_id, guild_config)
                    except DropsNotPosted as e:
                        self._retry_at[guild_id] = now_utc + POST_RETRY
                        logger.warning(f"Drops for guild {guild_id}: {e}; trying again in "
                                       f"{POST_RETRY.seconds // 60} minutes")
                        continue
                    self._retry_at.pop(guild_id, None)
                    self._posted_today.add(today_key)

                except Exception as e:
                    logger.error(
                        f"Error processing drops for guild {guild_id}: {e}", exc_info=True
                    )
        except Exception as e:
            logger.error(f"Error in drops_tick: {e}", exc_info=True)

    @drops_tick.before_loop
    async def before_drops_tick(self):
        await self.bot.wait_until_ready()
        logger.info("Drops tick loop started (checks per-guild schedule every minute)")


async def setup(bot: commands.Bot):
    await bot.add_cog(PrimeDrops(bot))
