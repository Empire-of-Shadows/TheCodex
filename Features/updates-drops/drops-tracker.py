# python
from datetime import datetime, timezone
from typing import Dict, Optional, List

import discord
from discord.ext import commands

from storage.log import get_logger, PerformanceLogger, log_context
from storage.settings.config_manager import get_config
from storage.settings.collections import db_manager
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from utils.env import load_project_env

load_project_env()

logger = get_logger("UpdatesDrops.DropsStatsCog")


class DropsStatsCog(commands.Cog):
	"""
    Discord Cog that:
      - Initializes MongoDB database/collections on load
      - Listens for posts in configured tracked channels (per-guild)
      - Tracks weekly and monthly counts per channel and a running average-per-month
      - Maintains both guild-scoped and global stats
    """

	def __init__(self, bot: commands.Bot):
		self.bot = bot

		# No lock. Every write in _process_event_async is a single atomic Mongo
		# operation that decides from its own result (the new-month check reads
		# the upsert's pre-image; the average is written only while the totals it
		# was computed from are still current), so events from any number of
		# guilds, and the global totals they all share, stay correct without
		# queueing every post in every server behind one another.

		logger.info("DropsStatsCog created using DatabaseManager (multi-guild)")

	async def _get_channel_map(self, guild_id: int) -> Dict[int, str]:
		"""Build a channel_id -> category_name map from guild config."""
		config = await get_config(guild_id)
		channel_map = {}
		for category, channel_id in config.drops["tracker_channels"].items():
			if channel_id is not None:
				channel_map[channel_id] = category
		return channel_map

	async def cog_load(self):
		"""Run when the cog is loaded: initialize DatabaseManager."""
		logger.info("Loading DropsStatsCog...")
		with PerformanceLogger(logger, "drops_stats_cog_load"):
			await self._initialize_database()
		logger.info("DropsStatsCog loaded successfully")

	def cog_unload(self):
		"""Run when the cog is unloaded: DatabaseManager handles cleanup automatically."""
		logger.info("Unloading DropsStatsCog...")
		logger.info("DatabaseManager will handle connection cleanup")

	async def _initialize_database(self):
		"""Initialize DatabaseManager."""
		with PerformanceLogger(logger, "drops_stats_db_init"):
			try:
				# Initialize the global database manager
				await db_manager.initialize()

				# Test connectivity by checking collection health
				monthly_manager = db_manager.get_collection_manager('updates_monthly')
				weekly_manager = db_manager.get_collection_manager('updates_weekly')
				totals_manager = db_manager.get_collection_manager('updates_totals')

				# Simple connectivity test
				await monthly_manager.count_documents({})
				await weekly_manager.count_documents({})
				await totals_manager.count_documents({})

				logger.info("DatabaseManager initialized successfully for DropsStatsCog")
			except Exception as e:
				logger.error("Database initialization failed: %s", e, exc_info=True)
				raise

	# ---------------------------
	# Helpers
	# ---------------------------
	@staticmethod
	def _normalize_embed_list(embeds: List[discord.Embed]) -> List[dict]:
		"""
        Convert embed objects to plain dicts for stable comparison.
        """
		try:
			return [e.to_dict() for e in embeds or []]
		except Exception:
			# Fallback: basic fields if to_dict is unavailable for any reason
			norm = []
			for e in embeds or []:
				norm.append({
					"title": getattr(e, "title", None),
					"description": getattr(e, "description", None),
					"color": getattr(e.color, "value", None) if getattr(e, "color", None) else None,
					"footer": getattr(getattr(e, "footer", None), "text", None),
					"thumbnail": getattr(getattr(e, "thumbnail", None), "url", None),
					"image": getattr(getattr(e, "image", None), "url", None),
					"author": getattr(getattr(e, "author", None), "name", None),
					"fields": [
						{"name": f.name, "value": f.value, "inline": f.inline}
						for f in getattr(e, "fields", []) or []
					],
				})
			logger.debug("Embeds normalized via fallback path; count=%d", len(norm))
			return norm

	@classmethod
	def _embeds_changed(cls, before: List[discord.Embed], after: List[discord.Embed]) -> bool:
		"""
        Determine if embeds changed meaningfully between before and after.
        """
		b = cls._normalize_embed_list(before)
		a = cls._normalize_embed_list(after)
		changed = b != a
		logger.debug("Embeds changed=%s (before_count=%d, after_count=%d)", changed, len(b), len(a))
		return changed

	# ---------------------------
	# Event listeners
	# ---------------------------
	@commands.Cog.listener("on_message")
	async def handle_message(self, message: discord.Message):
		"""
        Listen for posts in tracked channels.
        Count all messages in tracked channels (including embeds posted by bots/webhooks).
        """
		# Ignore DMs
		if message.guild is None:
			logger.debug("on_message ignored: message %s is from DM", getattr(message, "id", "unknown"))
			return

		guild_config = await get_config(message.guild.id)
		if not guild_config.drops.get("enabled", False):
			return

		channel_map = await self._get_channel_map(message.guild.id)
		coll_name = channel_map.get(message.channel.id)
		if not coll_name:
			return

		# Detect webhook messages
		is_webhook = message.webhook_id is not None

		event_dt = message.created_at
		if event_dt is None:
			logger.debug("Message %s has no created_at; using now()", message.id)
			event_dt = datetime.now(tz=timezone.utc)
		elif event_dt.tzinfo is None:
			logger.debug("Message %s created_at naive; setting tz=UTC", message.id)
			event_dt = event_dt.replace(tzinfo=timezone.utc)

		with log_context(logger, "drops_message_process"):
			logger.debug(
				"Processing message %s in #%s (%s) mapped to '%s' at %s (author_id=%s, author_bot=%s, is_webhook=%s, webhook_id=%s, embeds=%d, content_len=%s)",
				message.id, getattr(message.channel, "name", "unknown"), message.channel.id,
				coll_name, event_dt.isoformat(), getattr(message.author, "id", None),
				getattr(message.author, "bot", None),
				is_webhook, getattr(message, "webhook_id", None),
				len(message.embeds or []),
				len(getattr(message, "content", "") or "")
			)

			# Perform DB updates (each one atomic; see __init__ for why no lock)
			try:
				await self._process_event_dual(coll_name, event_dt, message.guild.id)
				logger.debug("Message %s processed successfully for '%s'", message.id, coll_name)
			except Exception as e:
				logger.error(
					"Failed processing message %s in channel %s: %s",
					message.id, message.channel.id, e, exc_info=True
				)

	@commands.Cog.listener("on_message_edit")
	async def handle_message_edit(self, before: discord.Message, after: discord.Message):
		"""
        Listen for edits in tracked channels.
        Increment when embeds were added or changed on an existing message.
        """
		# Ignore DMs
		if after.guild is None:
			logger.debug("on_message_edit ignored: message %s is from DM", getattr(after, "id", "unknown"))
			return
		# Same switch as new messages: nothing is counted while Updates & Drops is off.
		guild_config = await get_config(after.guild.id)
		if not guild_config.drops.get("enabled", False):
			return

		channel_map = await self._get_channel_map(after.guild.id)
		coll_name = channel_map.get(after.channel.id)
		if not coll_name:
			return

		# Only count when embeds changed meaningfully (added/modified/removed->added)
		if not self._embeds_changed(before.embeds or [], after.embeds or []):
			logger.debug("on_message_edit ignored: no meaningful embed change for message %s", after.id)
			return

		# Detect webhook edits
		is_webhook = after.webhook_id is not None

		event_dt = after.edited_at or after.created_at or datetime.now(tz=timezone.utc)
		if event_dt.tzinfo is None:
			logger.debug("Edit event datetime naive; setting tz=UTC for message %s", after.id)
			event_dt = event_dt.replace(tzinfo=timezone.utc)

		with log_context(logger, "drops_message_edit_process"):
			logger.debug(
				"Processing message edit %s in #%s (%s) mapped to '%s' at %s (is_webhook=%s, webhook_id=%s, embeds_before=%d, embeds_after=%d)",
				after.id, getattr(after.channel, "name", "unknown"), after.channel.id,
				coll_name, event_dt.isoformat(),
				is_webhook, getattr(after, "webhook_id", None),
				len(before.embeds or []), len(after.embeds or [])
			)

			try:
				await self._process_event_dual(coll_name, event_dt, after.guild.id)
				logger.debug("Edit for message %s processed successfully for '%s'", after.id, coll_name)
			except Exception as e:
				logger.error(
					"Failed processing edit for message %s in channel %s: %s",
					after.id, after.channel.id, e, exc_info=True
				)

	# ---------------------------
	# Async DB logic using DatabaseManager
	# ---------------------------
	async def _process_event_dual(self, coll_name: str, event_dt: datetime, guild_id: int) -> None:
		"""
        Process an event for both guild-scoped and global stats in a single method.
        """
		# Guild-scoped stats
		await self._process_event_async(coll_name, event_dt, guild_id=guild_id)
		# Global stats (no guild_id in _id)
		await self._process_event_async(coll_name, event_dt, guild_id=None)

	async def _process_event_async(self, coll_name: str, event_dt: datetime, guild_id: Optional[int] = None) -> None:
		"""
        For each message event:
          - Upsert weekly and monthly count docs and increment their counts.
          - If this is the first message for the month (doc was created), increment months_with_data.
          - Increment total_count.
          - Recompute and store average_per_month (rounded to 2 decimals).

        When guild_id is provided, stats are scoped to that guild.
        When guild_id is None, stats are global (backwards-compatible).
        """
		scope_label = f"guild={guild_id}" if guild_id else "global"
		try:
			logger.debug(
				"Begin _process_event_async for coll='%s', event_dt='%s', scope=%s",
				coll_name, event_dt.isoformat(), scope_label
			)
			year = event_dt.year
			month = event_dt.month
			# The ISO year belongs to the week: January 1 can be in week 53 of last year.
			iso_year, week, _ = event_dt.isocalendar()
			now = datetime.now(tz=timezone.utc)

			# Get collection managers
			monthly_manager = db_manager.get_collection_manager('updates_monthly')
			weekly_manager = db_manager.get_collection_manager('updates_weekly')
			totals_manager = db_manager.get_collection_manager('updates_totals')

			# Build _id fields based on scope
			monthly_id = {"coll": coll_name, "year": year, "month": month}
			weekly_id = {"coll": coll_name, "year": iso_year, "week": week}
			totals_id = {"coll": coll_name}

			if guild_id is not None:
				# Stored as the canonical string form inside the compound _id.
				monthly_id["guild_id"] = str(guild_id)
				weekly_id["guild_id"] = str(guild_id)
				totals_id["guild_id"] = str(guild_id)

			logger.debug("Monthly doc _id=%s", monthly_id)

			with PerformanceLogger(logger, f"monthly_increment::{coll_name}::{year}-{month:02d}::{scope_label}"):
				# Count and learn whether this write CREATED the month, in one
				# atomic upsert: the pre-image is None exactly once per month,
				# for whichever event got there first. A separate find before
				# the upsert let two events both see "no month yet" unless
				# every write in the bot queued behind one lock.
				before_monthly = None
				for attempt in (1, 2):
					try:
						before_monthly = await monthly_manager.collection.find_one_and_update(
							{"_id": monthly_id},
							{
								"$inc": {"count": 1},
								"$setOnInsert": {"first_event_at": now},
								"$set": {"updated_at": now},
							},
							upsert=True,
							return_document=ReturnDocument.BEFORE,
						)
						break
					except DuplicateKeyError:
						# Two first events of the month raced to create it; the
						# loser retries once and lands as an increment.
						if attempt == 2:
							raise
				new_month_started = before_monthly is None

			logger.debug(
				"Monthly stats update completed for %s (new_month=%s)",
				monthly_id, new_month_started
			)

			# Weekly Update
			logger.debug("Weekly doc _id=%s", weekly_id)

			with PerformanceLogger(logger, f"weekly_increment::{coll_name}::{year}-{week:02d}::{scope_label}"):
				# Upsert weekly document
				await weekly_manager.update_one(
					{"_id": weekly_id},
					{
						"$inc": {"count": 1},
						"$setOnInsert": {"first_event_at": now},
						"$set": {"updated_at": now},
					},
					upsert=True
				)
			logger.debug(
				"Weekly stats update completed for %s",
				weekly_id
			)

			# Build totals update
			totals_inc = {"total_count": 1}
			if new_month_started:
				totals_inc["months_with_data"] = 1
			logger.debug("Totals increment payload: %s", totals_inc)

			with PerformanceLogger(logger, f"totals_update::{coll_name}::{scope_label}"):
				# The increment hands back the totals it produced, so the
				# average is computed from exactly those numbers.
				totals_doc = None
				for attempt in (1, 2):
					try:
						totals_doc = await totals_manager.collection.find_one_and_update(
							{"_id": totals_id},
							{
								"$inc": totals_inc,
								"$set": {"updated_at": now},
							},
							upsert=True,
							return_document=ReturnDocument.AFTER,
							projection={"total_count": 1, "months_with_data": 1},
						)
						break
					except DuplicateKeyError:
						if attempt == 2:
							raise

			logger.debug("Totals update completed for '%s' (%s): %s", coll_name, scope_label, totals_doc)

			if totals_doc:
				total = int(totals_doc.get("total_count", 0))
				months = int(totals_doc.get("months_with_data", 0))
				avg = round((total / months), 2) if months > 0 else 0.0
				logger.debug("Computed average_per_month=%.2f from total=%d and months=%d", avg, total, months)

				# Written only while the totals are still the ones it was
				# computed from. If another event counted in between, this
				# write matches nothing and that event's own write (computed
				# from the newer totals) sets the average instead, so the
				# stored average always belongs to the stored totals.
				# A totals document from before months were counted has no
				# months_with_data at all; match it as missing (None matches a
				# missing field), not as 0, or its average would never be written.
				await totals_manager.update_one(
					{
						"_id": totals_id,
						"total_count": total,
						"months_with_data": months if "months_with_data" in totals_doc else None,
					},
					{"$set": {"average_per_month": avg, "updated_at": now}}
				)

				logger.debug(
					"Totals updated for %s (%s): total=%d, months=%d, avg=%.2f",
					coll_name, scope_label, total, months, avg
				)
			else:
				logger.warning("Totals document missing for %s (%s) after update", coll_name, scope_label)

			logger.debug("End _process_event_async for coll='%s' %04d-%02d (%s)", coll_name, year, month, scope_label)

		except Exception as e:
			logger.error(
				"Error while processing event for '%s' (%04d-%02d, %s): %s",
				coll_name, event_dt.year, event_dt.month, scope_label, e, exc_info=True
			)
			raise


async def setup(bot: commands.Bot):
	"""Entrypoint for discord.ext.commands cogs."""
	logger.info("Setting up DropsStatsCog via setup()")
	await bot.add_cog(DropsStatsCog(bot))
	logger.info("DropsStatsCog added to bot")
