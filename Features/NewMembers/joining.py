import asyncio
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional
from collections import defaultdict
import aiohttp
import discord
from startup.bot import bot, TOKEN, s
from storage.discord import GuildSnapshotService
from storage.error_text import describe_error
from storage.settings.config_manager import get_config, GuildConfig, greeting_is_on, whitelist_is_on
from Features.NewMembers.greeting_store import read_greeting
from storage.settings.collections import db_manager
from storage.settings.config_manager import get_guild_config_manager
from storage.log import get_logger
from storage.permissions.guard import GuardRefused, guarded, note_refusal
from Features.role_safety import is_blocked
from Features.NewMembers.dm_rate_limits import DmRateLimitStore
from Features.NewMembers.pending_wipes import PendingWipeStore, aware as pending_wipe_aware
from Features.NewMembers.whitelist_role import (
    find_whitelist_role_by_name,
    remember_found_whitelist_role,
)
from storage.settings.production_app import owns_stored_data


# How long to wait after the bot is removed from a guild before wiping that
# guild's stored data. A rejoin within this window cancels the wipe, so a
# transient removal (brief outage / accidental kick) doesn't irreversibly
# delete the guild's config and history.
GUILD_CLEANUP_GRACE_SECONDS = 24 * 60 * 60  # 24 hours

# A due wipe that could not be decided (Discord did not answer) or did not
# finish is tried again after this long. The data is kept in the meantime.
PENDING_WIPE_RETRY_SECONDS = 60 * 60  # 1 hour

# Outcomes of one attempt at a due wipe.
WIPE_DONE = "wiped"
WIPE_KEPT = "kept"
WIPE_RETRY = "retry"
# The record is on file and not started, but this machine's clock says it is
# not due yet (the clock is behind the stored due time): wait and try again.
WIPE_NOT_DUE = "not_due"
# Internal to the delete phase: a pass that stopped part way, and a first pass
# that found the bot added back after the stamp landed (nothing deleted).
PASS_FAILED = "pass_failed"
WIPE_REJOINED = "rejoined"
# This process is not the production application (storage/settings/production_app.py):
# nothing is read, written or deleted, and the record stays for the production bot.
WIPE_REFUSED = "refused"
# The shortest wait before asking again whether a not-yet-due wipe is due.
NOT_DUE_MIN_WAIT_SECONDS = 1.0

# A delete pass that failed part way is tried again soon, a few times, then
# hourly. Before every retry the bot checks again that it is still not in the
# server: data is never deleted from a server the bot is in, except by the one
# pass already running when it was added back.
STARTED_WIPE_RETRY_SECONDS = 60
STARTED_WIPE_FAST_RETRIES = 3

# A server the bot is not in but still holds stored data for: removed while the
# bot was offline (no on_guild_remove ever arrived), or left over from a removal
# whose wipe never ran or missed something. reconcile_departed_guilds finds it by
# comparing what is stored against the servers the bot is in, and gives it a wipe
# record due this long after it was found. Never an immediate delete, whatever the
# live rule is, so one bad startup cannot delete anything: the wipe asks Discord
# again when it falls due.
RECONCILED_WIPE_GRACE_SECONDS = 48 * 60 * 60  # 48 hours
# How often stored data is compared against the servers the bot is in.
RECONCILE_INTERVAL_SECONDS = 6 * 60 * 60
# At most this many new wipe records per comparison; the rest wait for the next one.
RECONCILE_MAX_NEW_PER_RUN = 100
# The collections whose guild ids say a server owns stored data. Each read is a
# distinct over an index on guild_id, so a comparison never scans member data.
RECONCILE_SOURCES = ("settings_guild_config", "guild_directory", "usage_daily")
# How often the comparison loop checks whether the startup phases have finished.
RECONCILE_STARTUP_POLL_SECONDS = 5

# Where the bot stands with a guild, asked right before deleting anything.
MEMBER_IN = "in"
MEMBER_GONE = "gone"
MEMBER_UNKNOWN = "unknown"

# How long a new-account join may wait on the stored DM limit before the bot
# gives up on the DM and kicks. The kick must never wait on the database.
DM_LIMIT_TIMEOUT_SECONDS = 1.5


def stored_guild_id(raw) -> Optional[int]:
    """The server a stored guild id names, or None when it names no real server.

    Ids are stored as strings of ASCII digits (ints are accepted too). None, an
    empty, padded, non-numeric or zero-led string, a bool, zero or a negative
    number, and anything past a 64-bit snowflake are refused, so a bad row can
    never reach a delete filter.
    """
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        if not (raw.isascii() and raw.isdigit()):
            return None
        value = int(raw)
        if str(value) != raw:
            return None
    else:
        return None
    if value <= 0 or value >= 2 ** 64:
        return None
    return value


class GuildEventHandler:
    """Handles all guild-related events with enhanced caching and rate limiting"""

    #: Minimum gap between analytics-rollup refreshes for one guild.
    #:
    #: The rollup is a DAILY document, so refreshing it more often than this buys
    #: nothing - and `extract_analytics` walks every member and every one of their
    #: roles, which is precisely the O(members) rescan `update_guild_metrics` is
    #: careful never to do per event. One rescan per burst, not one per join.
    ANALYTICS_MIN_INTERVAL_SECONDS = 900

    def __init__(self, bot):
        self.bot = bot
        self.logger = get_logger("GuildEventHandler")
        #: guild id -> monotonic timestamp of the last analytics rollup refresh.
        self._analytics_refreshed_at: Dict[int, float] = {}


        # Caps concurrent gatekeep flows so a raid (many simultaneous joins)
        # can't fan out into an unbounded burst of DMs/kicks that trips
        # Discord's global rate limits.
        self._join_sem = asyncio.Semaphore(5)

        # Enhanced guild cache with more comprehensive data
        self.guild_cache: Dict[int, Dict[str, Any]] = defaultdict(lambda: {
            '_initialized': False,  # set True after the one-time baseline scan
            'member_count': 0,
            'bot_count': 0,
            'human_count': 0,  # NEW: Track human members separately
            'new_member_joins_today': 0,
            'kicks_today': 0,
            'last_activity': None,
            'voice_channels_active': 0,
            'recent_messages': 0,
            'moderation_actions': [],
            'member_retention_rate': 0.0,
            'popular_channels': {},
            'role_distribution': {},
            'timezone_distribution': {},
            'join_patterns': {
                'hourly': defaultdict(int),
                'daily': defaultdict(int),
                'weekly': defaultdict(int)
            },
            'security_metrics': {
                'suspicious_joins': 0,
                'account_age_violations': 0,
                'rapid_joins': 0
            }
        })

        # Rate limit configuration - can be guild-specific
        self.rate_limits = {
            'new_account_days': 30,
            'max_dms_per_hour': 2,
            'max_dms_per_day': 5,
            'block_duration_hours': 24,
        }

        # The new-account DM limit, per user PER SERVER, stored in Mongo so a
        # restart does not hand a rejoin-loop account a fresh allowance (see
        # Features/NewMembers/dm_rate_limits.py). It used to be an in-memory
        # dict keyed by user across every server, emptied on every restart.
        self.dm_limits = DmRateLimitStore(
            max_per_hour=self.rate_limits['max_dms_per_hour'],
            block_hours=self.rate_limits['block_duration_hours'],
        )

        # guild_id -> pending deferred data-cleanup task (see schedule_guild_cleanup).
        self._pending_cleanups: Dict[int, asyncio.Task] = {}
        # The stored side of the same schedule, so a restart keeps it.
        self.pending_wipes = PendingWipeStore()
        # The startup task that re-arms stored schedules (held so it is not
        # garbage collected mid-flight; see setup()).
        self._restore_task: Optional[asyncio.Task] = None
        # The loop that compares stored data against the servers the bot is in
        # (see reconcile_forever), held for the same reason.
        self._reconcile_task: Optional[asyncio.Task] = None
        # guild_id -> the delete phase of a wipe that has STARTED. It runs as its
        # own task so cancelling the timer cannot stop it half way.
        self._wipes_running: Dict[int, asyncio.Task] = {}
        # guild_id -> the ONE delete pass in flight right now. A rejoin waits
        # for this pass only, never for the retries after it (see
        # wait_for_running_wipe).
        self._wipe_passes: Dict[int, asyncio.Task] = {}
        # guild_id -> the step a failed delete pass stopped at, for the log.
        self._wipe_failed_step: Dict[int, str] = {}
        # guild_id -> when the bot last joined it, so a removal can tell a
        # leftover record of an earlier absence from its own (see schedule()).
        self._last_joined: Dict[int, datetime] = {}
        # Background tasks that must not be garbage collected (DM-limit claims
        # and slot give-backs, resumed wipes).
        self._background: set = set()

    @property
    def cache_manager(self) -> 'GuildSnapshotService':
        """Lazily resolve the guild snapshot service from bot (set by sync.py after init)."""
        return self.bot.guild_snapshots

    async def _count_human_members(self, guild: discord.Guild) -> int:
        """Count only human (non-bot) members in the guild"""
        return sum(1 for member in guild.members if not member.bot)

    async def initialize_guild_cache(self, guild: discord.Guild):
        """Initialize comprehensive guild cache data with human member tracking"""
        try:
            self.logger.info(f"Initializing comprehensive guild cache for {guild.name} ({guild.id})")

            cache_data = self.guild_cache[guild.id]

            # Basic guild metrics with human member tracking
            cache_data['member_count'] = guild.member_count
            cache_data['bot_count'] = sum(1 for member in guild.members if member.bot)
            cache_data['human_count'] = await self._count_human_members(guild)  # NEW: Track humans separately

            # Voice channel activity
            cache_data['voice_channels_active'] = sum(1 for vc in guild.voice_channels if vc.members)

            # Role distribution - only for human members
            role_dist = defaultdict(int)
            for member in guild.members:
                if not member.bot:  # NEW: Only count human members for role distribution
                    for role in member.roles:
                        if not role.is_default():
                            role_dist[role.name] += 1
            cache_data['role_distribution'] = dict(role_dist)

            # Channel activity - scanned in background to avoid blocking init
            cache_data['popular_channels'] = {}
            asyncio.create_task(self._scan_channel_activity(guild, cache_data))

            # Initialize today's counters
            cache_data['new_member_joins_today'] = 0
            cache_data['kicks_today'] = 0
            cache_data['last_activity'] = datetime.now(timezone.utc).isoformat()

            # Security metrics initialization
            cache_data['security_metrics']['suspicious_joins'] = 0
            cache_data['security_metrics']['account_age_violations'] = 0
            cache_data['security_metrics']['rapid_joins'] = 0

            cache_data['_initialized'] = True

            self.logger.info(f"Guild cache initialized: {guild.member_count} members, "
                             f"{cache_data['bot_count']} bots, {cache_data['human_count']} humans")

        except Exception as e:
            self.logger.error(f"Error initializing guild cache for {guild.name}: {e}")

    async def _scan_channel_activity(self, guild: discord.Guild, cache_data: dict):
        """Scan channel message history in the background with throttling. Populates popular_channels."""
        try:
            channel_activity = {}
            # Cap at 15 channels sorted by position (most visible first)
            channels_to_scan = sorted(guild.text_channels, key=lambda c: c.position)[:15]

            for channel in channels_to_scan:
                try:
                    recent_count = 0
                    async for _msg in channel.history(
                        after=datetime.now(timezone.utc) - timedelta(hours=24), limit=100
                    ):
                        recent_count += 1
                    channel_activity[channel.name] = recent_count
                except discord.Forbidden:
                    channel_activity[channel.name] = 0
                except discord.HTTPException as e:
                    if e.status == 429:
                        retry_after = getattr(e, 'retry_after', 5.0)
                        self.logger.warning(f"Rate limited scanning {channel.name}, retrying in {retry_after}s")
                        await asyncio.sleep(retry_after)
                        try:
                            recent_count = 0
                            async for _msg in channel.history(
                                after=datetime.now(timezone.utc) - timedelta(hours=24), limit=100
                            ):
                                recent_count += 1
                            channel_activity[channel.name] = recent_count
                        except Exception:
                            channel_activity[channel.name] = 0
                    else:
                        channel_activity[channel.name] = 0

                await asyncio.sleep(1.5)

            cache_data['popular_channels'] = dict(
                sorted(channel_activity.items(), key=lambda x: x[1], reverse=True)[:5]
            )
            self.logger.info(f"Channel activity scan complete for {guild.name}: {len(channel_activity)} channels scanned")

        except Exception as e:
            self.logger.error(f"Error scanning channel activity for {guild.name}: {e}")

    async def _refresh_analytics_rollup(self, guild: discord.Guild) -> bool:
        """Refresh the daily analytics rollup for `guild`, at most every 15 minutes.

        `ServerData.Analytics` holds one document per guild per day: bot vs human
        counts, role distribution, live voice occupancy and the account-age spread.
        Nothing wrote it before 2026-08-17 - this bot snapshots with the granular
        cache_members / cache_roles / cache_channels / cache_guild_info calls, and the
        rollup is only covered by `cache_all`, which nothing calls. That left
        `get_guild_statistics` reading a permanently empty collection.

        Throttled on purpose. The extractor walks every member and every role they
        hold, and this runs on a per-event path that is explicitly careful not to do
        an O(members) rescan during a join burst. Since the document is keyed by day,
        one refresh per quarter hour loses nothing.

        Best-effort: returns False and logs rather than raising. A missing analytics
        row must never cost a member their join flow.
        """
        try:
            now = asyncio.get_running_loop().time()
            last = self._analytics_refreshed_at.get(guild.id)
            if last is not None and (now - last) < self.ANALYTICS_MIN_INTERVAL_SECONDS:
                return False
            # Stamp BEFORE awaiting: a burst of concurrent events must not all get
            # past the check and queue redundant rescans behind each other.
            self._analytics_refreshed_at[guild.id] = now
            await self.cache_manager.cache_guild_analytics(guild)
            return True
        except Exception as e:
            self.logger.error(f"Analytics rollup not refreshed for {guild.id}: {e}")
            return False

    async def update_guild_metrics(self, guild: discord.Guild, event_type: str, **kwargs):
        """Update guild metrics based on events with human member tracking"""
        try:
            cache_data = self.guild_cache[guild.id]
            now = datetime.now(timezone.utc)

            if event_type == "member_join":
                member = kwargs.get('member')
                # member_count is a cheap cached int. human/bot counts are kept
                # incrementally (seeded once by initialize_guild_cache) so a join
                # burst never triggers an O(members) rescan on the event loop.
                cache_data['member_count'] = guild.member_count
                # The seeding scan already holds the member who triggered it.
                one = 0 if kwargs.get('counted') else 1
                if member and member.bot:
                    cache_data['bot_count'] = cache_data.get('bot_count', 0) + one
                elif member:
                    cache_data['human_count'] = cache_data.get('human_count', 0) + one
                    cache_data['new_member_joins_today'] += 1

                    # Track join patterns only for humans
                    hour = now.hour
                    day = now.strftime('%Y-%m-%d')
                    week = now.strftime('%Y-W%U')

                    cache_data['join_patterns']['hourly'][hour] += 1
                    cache_data['join_patterns']['daily'][day] += 1
                    cache_data['join_patterns']['weekly'][week] += 1

                    # Check for rapid joins (security metric)
                    recent_joins = cache_data['join_patterns']['hourly'][hour]
                    if recent_joins > 10:  # More than 10 joins in an hour
                        cache_data['security_metrics']['rapid_joins'] += 1

                    account_age = now - member.created_at
                    if account_age.days < self.rate_limits['new_account_days']:
                        cache_data['security_metrics']['account_age_violations'] += 1

            elif event_type == "member_remove":
                member = kwargs.get('member')
                cache_data['member_count'] = guild.member_count
                if member and member.bot:
                    cache_data['bot_count'] = max(0, cache_data.get('bot_count', 0) - 1)
                elif member:
                    cache_data['human_count'] = max(0, cache_data.get('human_count', 0) - 1)

            elif event_type == "member_kick":
                member = kwargs.get('member')
                if member and not member.bot:  # NEW: Only count human kicks
                    cache_data['kicks_today'] += 1

            cache_data['last_activity'] = now.isoformat()

            # Update database cache periodically
            await self.cache_manager.cache_guild_info(guild)
            await self._refresh_analytics_rollup(guild)

        except Exception as e:
            self.logger.error(f"Error updating guild metrics for {guild.name}: {e}")

    async def get_guild_analytics(self, guild_id: int) -> Dict[str, Any]:
        """Get comprehensive guild analytics with accurate human counts"""
        cache_data = self.guild_cache.get(guild_id, {})

        analytics = {
            'basic_stats': {
                'total_members': cache_data.get('member_count', 0),
                'bot_count': cache_data.get('bot_count', 0),
                'human_members': cache_data.get('human_count', 0)
            },
            'activity_stats': {
                'joins_today': cache_data.get('new_member_joins_today', 0),
                'kicks_today': cache_data.get('kicks_today', 0),
                'active_voice_channels': cache_data.get('voice_channels_active', 0),
                'popular_channels': cache_data.get('popular_channels', {})
            },
            'security_metrics': cache_data.get('security_metrics', {}),
            'join_patterns': cache_data.get('join_patterns', {}),
            'role_distribution': cache_data.get('role_distribution', {}),
            'last_updated': cache_data.get('last_activity')
        }

        return analytics

    async def can_send_dm(self, member: discord.Member, requirement_days: int = 0) -> tuple[bool, str]:
        """Whether this new account may be DMed about the age gate, per server.

        ``requirement_days`` is the server's own age requirement: every account it
        kicks is under the limit, not only one younger than 30 days.

        For a new account this is check-and-count in one: a True answer has
        already taken the slot (see ``DmRateLimitStore.claim``), so two joins
        deciding at once cannot both take the last one. A DM that then fails to
        send gives its slot back through ``release_dm_slot``. The limits are
        unchanged: 2 an hour, then no DMs for 24 hours.
        """
        # NEW: Skip rate limiting for bots entirely
        if member.bot:
            return False, "Bots cannot receive DMs"

        now = datetime.now(timezone.utc)
        account_age = now - member.created_at

        # Only apply rate limits to new accounts
        if account_age.days >= max(self.rate_limits['new_account_days'], requirement_days):
            return True, "Account old enough"

        # The DM is best-effort and the kick must never wait on it, so the stored
        # limit gets DM_LIMIT_TIMEOUT_SECONDS and an unreadable or slow limit
        # means no DM rather than a delayed or failed screening. The claim is
        # shielded rather than cancelled: if it completes after the bot gave up,
        # the slot it took is handed straight back, since no DM was sent for it.
        claim = asyncio.ensure_future(self.dm_limits.claim(member.guild.id, member.id, now=now))
        # Held until it finishes, so a claim the bot stopped waiting for is not
        # garbage collected part way.
        self._background.add(claim)
        claim.add_done_callback(self._background.discard)
        try:
            return await asyncio.wait_for(asyncio.shield(claim), timeout=DM_LIMIT_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            self.logger.warning(
                f"DM limit too slow for {member} ({member.id}); kicking without the DM"
            )
            claim.add_done_callback(lambda done, m=member: self._give_back_late_slot(done, m))
            return False, "DM limit unavailable"
        except Exception as e:
            self.logger.error(f"DM limit unavailable for {member} ({member.id}): {e}", exc_info=True)
            return False, "DM limit unavailable"

    def _give_back_late_slot(self, claim: asyncio.Future, member: discord.Member) -> None:
        """A claim that finished after the timeout took a slot no DM used; return it."""
        if claim.cancelled() or claim.exception() is not None:
            return
        allowed, _reason = claim.result()
        if allowed:
            self._in_background(self.release_dm_slot(member))

    def _in_background(self, coro) -> None:
        """Run a best-effort follow-up without anyone waiting on it."""
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def release_dm_slot(self, member: discord.Member) -> None:
        """Give back the slot ``can_send_dm`` took when the DM was not delivered."""
        try:
            await self.dm_limits.release(member.guild.id, member.id)
        except Exception as e:
            self.logger.error(f"Could not give back a DM slot for {member} ({member.id}): {e}")

    async def record_dm_sent(self, member: discord.Member):
        """Record that a DM was sent with enhanced tracking.

        The DM itself was already counted against the limit when
        ``can_send_dm`` said yes; this records the guild metric.
        """
        # NEW: Don't record DMs for bots
        if member.bot:
            return

        # Update guild security metrics
        await self.update_guild_metrics(
            member.guild,
            "dm_sent",
            member=member,
            reason="account_age_restriction"
        )

        self.logger.info(f"Age-gate DM sent to {member} ({member.id}) in guild {member.guild.id}")

    async def _seed_guild_default_config(self, guild: discord.Guild) -> None:
        """Persist a default GuildConfig for a newly joined guild with all features
        disabled. The guild owner enables individual features via the settings flow."""
        try:
            manager = await get_guild_config_manager()

            # Skip if a config was already saved for this guild
            if await manager.has_config(guild.id):
                self.logger.info(f"\n{s}Guild {guild.name} already has a config, skipping seed\n")
                return

            config = GuildConfig(guild_id=guild.id)

            # Disable all toggleable features - owner turns them on in settings. Greeting
            # Messages and the Whitelist have no switch (owner ruling 2026-12-22): they run
            # once a Greeting Channel / Whitelist Role is set, and a new config sets neither.
            # Thread Auto-Create keeps its default, on (owner ruling 2026-12-29): picking the
            # Announcement Channel is what starts the threads, and a new config sets none.
            config.new_members['enabled'] = False
            config.new_members['auto_kick'] = False
            config.announcement['auto_delete_threads'] = False
            config.tag_tracker['enabled'] = False

            saved = await manager.save_config(config)
            if saved:
                self.logger.info(f"\n{s}Default config seeded for {guild.name} ({guild.id})\n")
            else:
                self.logger.error(f"\n{s}Failed to seed default config for {guild.name} ({guild.id})\n")
        except Exception as e:
            self.logger.error(f"\n{s}Error seeding default config for {guild.name}: {e}\n", exc_info=True)

    async def handle_member_join(self, member: discord.Member):
        """Entry point for joins. Bounds concurrency so a raid of simultaneous
        joins can't fan out into an unbounded DM/kick burst."""
        async with self._join_sem:
            await self._process_member_join(member)

    async def _find_whitelist_entry(self, guild_id, user_id, whitelist_collection):
        """The member's active whitelist entry, or None. A failed read is tried again
        twice before it counts: the answer decides whether an approved member is kicked."""
        for attempt in range(3):
            try:
                return await whitelist_collection.find_one({
                    'guild_id': str(guild_id),
                    'user_id': str(user_id),
                    'is_active': True
                })
            except Exception as e:
                if attempt == 2:
                    raise
                self.logger.warning(f"Whitelist read failed ({type(e).__name__}), trying again")
                await asyncio.sleep(0.5)

    async def _give_whitelist_role(self, member: discord.Member, guild_config, whitelist_collection) -> None:
        """Give a whitelisted new account the Whitelist Role. Never raises."""
        guild = member.guild
        account_age = datetime.now(timezone.utc) - member.created_at
        # Assign the whitelist role on every join. The stored
        # role_assigned flag is NOT consulted: it describes an
        # earlier stay, Discord takes every role off a member who
        # leaves, and nothing clears the flag for a member who left
        # and came back within the hour or who was taken off the
        # whitelist while away. Trusting it let a whitelisted member
        # back in without the role.
        try:
            whitelist_role_name = guild_config.new_members["whitelist_role_name"]
            role = None
            if guild_config.new_members["whitelist_role_id"]:
                role = guild.get_role(guild_config.new_members["whitelist_role_id"])
            if not role:
                # A blank name (an admin cleared the role) finds nothing
                # (2026-12-21, B5).
                role = find_whitelist_role_by_name(guild, whitelist_role_name)
                if role and not guild_config.new_members["whitelist_role_id"]:
                    # Found by name with no id stored (a role the bot
                    # created before 2026-12-21): store its id once, so it
                    # is an ordinary picked role from now on. Never fails
                    # the join (owner ruling 2026-12-21).
                    await remember_found_whitelist_role(guild.id, role)
            if not role:
                # The set role is not in the server (deleted, or no role
                # has the stored name): the bot never creates one (owner
                # ruling 2026-12-21, "Admin picks or creates"). The member
                # still bypasses the kick and is greeted; no role is given
                # and nothing is recorded as assigned.
                raise RuntimeError(
                    "the set whitelist role is not in this server "
                    "(pick one under New Members -> Whitelist Role)"
                )
            if is_blocked(role, where="whitelist on join"):
                # The admin gets the same refusal as a permission
                # incident (the manifest's verdict, 2026-12-21).
                await note_refusal(guild, "new_members_whitelist", role=role,
                                   where="whitelist role on join")
                raise RuntimeError(
                    f"whitelist role {role.name} carries moderator permissions"
                )
            # Under the permission guard: a skip or Discord's refusal is
            # recorded for the admin and logged below, as Forbidden was.
            given = await guarded(
                guild, "new_members_whitelist",
                lambda: member.add_roles(role, reason="Whitelisted new member"),
                role=role, role_use="assign", where="whitelist role on join",
            )
            if given.refused:
                raise GuardRefused(given)

            # Update database
            await whitelist_collection.update_one(
                {'guild_id': str(guild.id), 'user_id': str(member.id)},
                {'$set': {
                    'role_assigned': True,
                    # The role itself, so it is this one that is taken back
                    # after the admin picks another Whitelist Role.
                    'assigned_role_id': str(role.id),
                    'role_assigned_at': datetime.now(timezone.utc),
                    'account_age_at_join': account_age.days
                }}
            )
            self.logger.info(f"\n{s}Assigned whitelist role to {member}\n")
        except Exception as role_error:
            self.logger.error(f"\n{s}Failed to assign whitelist role to {member} ({member.id}): {role_error}\n")

    async def _process_member_join(self, member: discord.Member):
        """Handle member join with bot filtering and comprehensive tracking"""
        self.logger.info(f"\n{s}New member joined: {member} ({member.id}) in {member.guild.name}\n")

        # NEW: Skip processing for bot accounts entirely
        if member.bot:
            self.logger.info(f"\n{s}Skipping bot account: {member} ({member.id})\n")
            return

        now = datetime.now(timezone.utc)
        account_age = now - member.created_at
        guild = member.guild

        # Seed the comprehensive cache once (one-time O(members) scan) BEFORE
        # metrics, so the incremental counters start from a correct baseline.
        # (Previously this ran after update_guild_metrics, which vivified the
        # defaultdict key first, so this branch never fired.)
        cache_data = self.guild_cache[guild.id]
        seeded_now = not cache_data.get('_initialized')
        if seeded_now:
            await self.initialize_guild_cache(guild)

        # Update guild metrics (will only count humans due to our update_guild_metrics changes)
        await self.update_guild_metrics(guild, "member_join", member=member, counted=seeded_now)

        # Default avatar fallback
        avatar_url = member.display_avatar.url if member.display_avatar else "https://cdn.discordapp.com/embed/avatars/0.png"

        # Load guild config for new member settings
        guild_config = await get_config(guild.id)
        if not guild_config.new_members.get("enabled", False):
            return

        if guild_config.new_members["auto_kick"] and account_age.days < guild_config.new_members["account_age_requirement_days"]:
            # Set when the whitelist could not be read at all: the account is still kicked
            # (owner ruling 2026-12-27), but it and the admin are told the real reason.
            whitelist_unreadable = False
            # Check if user is whitelisted before kicking: the whitelist runs while a
            # Whitelist Role is set (an id, or a name that is not blank; owner ruling
            # 2026-12-22, there is no Whitelist System switch)
            if whitelist_is_on(guild_config.new_members):
                from storage.settings.collections import db_manager
                whitelist_read = False
                try:
                    whitelist_collection = db_manager.get_collection_manager('serverdata_whitelist')
                    whitelist_entry = await self._find_whitelist_entry(
                        guild.id, member.id, whitelist_collection)
                    whitelist_read = True

                    if whitelist_entry:
                        # User is whitelisted - allow them to join and assign role
                        self.logger.info(f"\n{s}Member {member} is whitelisted, bypassing age restriction (account age: {account_age.days} days)\n")

                        await self._give_whitelist_role(member, guild_config, whitelist_collection)

                        # Continue with normal greeting flow (skip the kick)
                        channel = member.guild.get_channel(guild_config.new_members["greeting_channel_id"]) if guild_config.new_members["greeting_channel_id"] else None
                        if channel and greeting_is_on(guild_config.new_members):
                            try:
                                # Update members cache for this guild
                                await self.cache_manager.cache_members(member.guild)
                                self.logger.info(f"\n{s}Member cache updated for {member.guild.name}\n")
                            except Exception as e:
                                self.logger.error(f"\n{s}Error updating member cache for {member.guild.name}: {e}\n")

                            try:
                                await asyncio.sleep(1.2)
                                await self.send_greeting_message(member)
                                self.logger.info(f"Interactive greeting message sent for whitelisted member {member}\n")
                            except Exception as e:
                                self.logger.error(f"Error sending greeting message: {e}\n")
                        return  # Exit early, don't kick
                except Exception as whitelist_error:
                    # Continue with normal flow if whitelist check fails
                    whitelist_unreadable = not whitelist_read
                    if whitelist_unreadable:
                        self.logger.error(
                            f"Whitelist of guild {guild.id} could not be read "
                            f"({type(whitelist_error).__name__}); a new account is kicked "
                            f"without knowing whether it is on it"
                        )
                    else:
                        self.logger.error(f"\n{s}Error checking whitelist: {whitelist_error}\n", exc_info=True)

            # Account is too new. The kick is the priority: every millisecond
            # before it is a window where the new account can read channels, so
            # the DM is strictly best-effort and the old artificial sleeps are
            # gone. (DMs require a mutual guild, so we still send before kicking,
            # but never block the kick on it.) For hard gatekeeping, gate channel
            # access behind a verification role - an age-kick is a backstop, not
            # a true gate, since it runs after the member is already in.
            can_dm, reason = await self.can_send_dm(
                member, guild_config.new_members["account_age_requirement_days"])
            if can_dm:
                if whitelist_unreadable:
                    # The account may well be on the list, so "too new" would be wrong.
                    notice = (
                        f"You could not join {guild.name} just now. There was a temporary problem "
                        f"checking the server's approved list. Please try joining again in a little while."
                    )
                else:
                    notice = (
                        f"Hey {member.name}! 👋\n\n"
                        f"Unfortunately, your Discord account is too new to join our server (created {account_age.days} days ago).\n"
                        f"We require accounts to be at least {guild_config.new_members['account_age_requirement_days']} days old to help prevent spam and protect our community.\n\n"
                        f"You're welcome to try again once your account is older. Thanks for understanding! 🙏"
                    )
                try:
                    await member.send(notice)
                    await self.record_dm_sent(member)
                    self.logger.info(f"\n{s}Sent DM to {member} about new account restriction.\n")
                except discord.Forbidden:
                    self.logger.warning(f"\n{s}Could not DM {member} ({member.id}) before kick (Forbidden).\n")
                    # Only a delivered DM counts against the limit. Given back
                    # in the background: the kick does not wait on the database.
                    self._in_background(self.release_dm_slot(member))
                except Exception as e:
                    self.logger.error(f"\n{s}Failed to DM {member} ({member.id}): {e}")
                    self._in_background(self.release_dm_slot(member))
            else:
                self.logger.info(f"\n{s}Skipped DM to {member} due to rate limiting: {reason}\n")

            # Under the permission guard (feature "new_members_auto_kick"): Kick Members
            # is checked from the cache only, so the kick costs no extra request, and
            # the incident record or clear is written in the background
            # (defer_incidents) so the kick never waits on the database. A skip or
            # Discord's refusal is logged as Forbidden always was.
            kick_reason = (f"Account too new ({account_age.days} days old, requires "
                           f"{guild_config.new_members['account_age_requirement_days']})")
            if whitelist_unreadable:
                # Read by the admins in the server's own audit log, beside the kick.
                kick_reason += (". The whitelist could not be checked because of a temporary "
                                "problem, so this member may be on it")
            try:
                kicked = await guarded(
                    guild, "new_members_auto_kick",
                    lambda: member.kick(reason=kick_reason),
                    where="auto-kick on join", defer_incidents=True,
                )
                if kicked.refused:
                    self.logger.error(
                        f"\n{s}Cannot kick {member}: missing Kick Members permission or role hierarchy too low.\n"
                    )
                else:
                    await self.update_guild_metrics(guild, "member_kick", member=member)
                    self.logger.info(f"\n{s}Kicked {member} due to account age ({account_age.days} days).\n")
            except Exception as e:
                self.logger.error(f"\n{s}Failed to kick {member} ({member.id}): {e}\n")
            return

        # Auto-kick is off: a whitelisted new account still gets its role, as the
        # /whitelist card says.
        if (
            account_age.days < guild_config.new_members["account_age_requirement_days"]
            and whitelist_is_on(guild_config.new_members)
        ):
            from storage.settings.collections import db_manager
            try:
                whitelist_collection = db_manager.get_collection_manager('serverdata_whitelist')
                if await self._find_whitelist_entry(guild.id, member.id, whitelist_collection):
                    await self._give_whitelist_role(member, guild_config, whitelist_collection)
            except Exception as whitelist_error:
                self.logger.error(f"Error checking whitelist: {whitelist_error}", exc_info=True)

        # Account is old enough (or auto-kick disabled) - proceed with the greeting, which
        # runs while a Greeting Channel is set (owner ruling 2026-12-22, no switch)
        channel = member.guild.get_channel(guild_config.new_members["greeting_channel_id"]) if guild_config.new_members["greeting_channel_id"] else None
        if channel and greeting_is_on(guild_config.new_members):
            try:
                # Update members cache for this guild
                await self.cache_manager.cache_members(member.guild)
                self.logger.info(f"\n{s}Member cache updated for {member.guild.name}\n")
            except Exception as e:
                self.logger.error(f"\n{s}Error updating member cache for {member.guild.name}: {e}\n")

            try:
                await asyncio.sleep(1.2)
                await self.send_greeting_message(member)
                self.logger.info(f"Interactive greeting message sent for {member}\n")
            except Exception as e:
                self.logger.error(f"Error sending greeting message: {e}\n")

    async def send_greeting_message(self, member: discord.Member, avatar_url: str = None,
                                    components: dict = None) -> bool:
        """Send enhanced greeting message using Discord components v2 through discord.py

        Posts the published greeting, read from the database for each send, so a greeting
        published or recalled a moment ago counts at once. ``components`` is what to post
        instead: the panel's Test Greeting hands in what the admin is working on.

        Returns True only when the greeting was actually posted, False on every
        path that logs and skips (no channel, channel gone, no greeting published,
        Discord refusing the send). The member-join callers ignore the result; the
        panel's Test Greeting reads it, so it no longer reports a send that never
        happened.
        """
        # Get guild config for channel IDs
        guild_config = await get_config(member.guild.id)

        if not guild_config.new_members["greeting_channel_id"]:
            self.logger.warning(f"Greeting channel not configured for guild {member.guild.name} ({member.guild.id})")
            return False

        channel = member.guild.get_channel(guild_config.new_members["greeting_channel_id"])
        if not channel:
            self.logger.error(f"Greeting channel {guild_config.new_members['greeting_channel_id']} not found in guild {member.guild.name}")
            return False

        # Store guild_id for URL building
        guild_id = member.guild.id

        if avatar_url is None:
            avatar_url = member.display_avatar.url if member.display_avatar else "https://cdn.discordapp.com/embed/avatars/0.png"

        try:
            # Get guild analytics for a personalized greeting
            if not self.guild_cache[member.guild.id].get('_initialized'):
                await self.initialize_guild_cache(member.guild)     # a test before any join
            analytics = await self.get_guild_analytics(member.guild.id)
            # Counted now: the cached number is from the first join after a start.
            analytics['activity_stats']['active_voice_channels'] = sum(
                1 for vc in member.guild.voice_channels if vc.members)
            member_number = analytics['basic_stats']['human_members']  # This now uses accurate human count

            # Render greeting message from JSON builder config
            greeting_components = components
            if greeting_components is None:
                try:
                    greeting_components = (await read_greeting(member.guild.id)).live
                except Exception as e:
                    self.logger.error(
                        f"[GREETING] The greeting of guild {member.guild.id} could not be read "
                        f"({describe_error(e)}) - skipping greeting message for {member}")
                    return False
            if not greeting_components:
                self.logger.warning(
                    f"[GREETING] No greeting published for guild {member.guild.id} - skipping greeting message for {member}"
                )
                return False

            from Features.NewMembers.greeting_renderer import GreetingRenderer
            layout_view = GreetingRenderer.render(
                greeting_components, member, member_number, analytics=analytics
            )
            await channel.send(view=layout_view)
            from Features.usage_tracking import record_feature
            record_feature(self.bot, member.guild.id, "greeting", "sent")

            self.logger.info(f"\n{s}[GREETING] Successfully sent greeting message for {member}\n")
            return True

        except Exception as e:
            self.logger.error(f"Error sending Components v2 greeting message: {e}", exc_info=True)
            return False

    async def handle_interaction(self, interaction: discord.Interaction):
        """Handle component interactions - routes to greeting or guide dispatchers."""
        if interaction.type != discord.InteractionType.component:
            return

        custom_id = interaction.data.get("custom_id", "")

        # Route guide interactions (g: prefix) to the guide dispatcher. Checked
        # with the colon, so the greeting's "gr:" prefix does not match here.
        if custom_id.startswith("g:"):
            from Features.Guide.guide import dispatch_guide_interaction
            await dispatch_guide_interaction(interaction)
            return

        # Route greeting interactions (gr: prefix)
        from Features.NewMembers.greeting_actions import dispatch_greeting_action
        handled = await dispatch_greeting_action(interaction)
        if not handled:
            self.logger.debug(f"Unhandled component interaction: {custom_id}")

    async def handle_member_remove(self, member: discord.Member):
        """Handle member removal with enhanced tracking and cache cleanup"""
        self.logger.info(f"\n{s}Member left: {member.name} ({member.id}) in guild: {member.guild.name}\n")

        # Update guild metrics (handles human/bot distinction internally)
        await self.update_guild_metrics(member.guild, "member_remove", member=member)

        # NOTE: deliberately do NOT clear the DM limit (self.dm_limits) here. The
        # age-gate auto-kick itself fires on_member_remove, so wiping the counters
        # would hand every rejoin a fresh DM allowance and reset the 24h block --
        # defeating the throttle for exactly the rejoin-loop accounts it exists to
        # slow down. The limiter's own time windows (and its TTL) expire entries.

        try:
            # Update members cache for this guild
            await self.cache_manager.cache_members(member.guild)
            self.logger.info(f"\n{s}Member cache updated for {member.guild.name}\n")
        except Exception as e:
            self.logger.error(f"\n{s}Error updating member cache for {member.guild.name}: {e}\n")

    async def handle_guild_role_update(self, before: discord.Role, after: discord.Role):
        """Handle role updates with caching"""
        self.logger.info(f"\n{s}Role updated: {after.name} ({after.id}) in guild: {after.guild.name}\n")

        # Update guild role distribution cache - only for human members
        guild_data = self.guild_cache[after.guild.id]
        role_dist = defaultdict(int)
        for member in after.guild.members:
            if not member.bot:  # NEW: Only count human members for role distribution
                for role in member.roles:
                    if not role.is_default():
                        role_dist[role.name] += 1
        guild_data['role_distribution'] = dict(role_dist)

        try:
            # Update roles cache for this guild
            await self.cache_manager.cache_roles(after.guild)
            self.logger.info(f"\n{s}Roles cache updated for {after.guild.name}\n")
        except Exception as e:
            self.logger.error(f"Error updating roles cache for {after.guild.name}: {e}\n")

    async def handle_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel):
        """Handle channel updates with caching"""
        self.logger.info(f"\n{s}Channel updated: {after.name} ({after.id}) in guild: {after.guild.name}\n")
        try:
            # Update channels cache for this guild
            await self.cache_manager.cache_channels(after.guild)
            self.logger.info(f"\n{s}Channels cache updated for {after.guild.name}\n")
        except Exception as e:
            self.logger.error(f"\n{s}Error updating channels cache for {after.guild.name}: {e}\n")

    def schedule_guild_cleanup(self, guild_id: int, guild_name: str) -> None:
        """Schedule a deferred data wipe for a removed guild.

        The wipe runs after GUILD_CLEANUP_GRACE_SECONDS unless the bot rejoins
        first (see cancel_pending_cleanup), so a transient removal doesn't
        irreversibly delete the guild's config and history. The due time is
        stored (Settings.PendingGuildWipes) so a restart neither forgets the
        wipe nor runs it early; restore_pending_cleanups picks it up at startup.

        Only the production application schedules one. Another application (a
        development bot) can be invited to a production server and removed from
        it while the production bot stays: its removal says nothing about
        production's data, so it writes no record and arms no timer.
        """
        if not owns_stored_data(self.bot):
            self.logger.info(
                f"Guild {guild_id}: not the production application, so no data cleanup is scheduled"
            )
            return
        existing = self._pending_cleanups.get(guild_id)
        if existing and not existing.done():
            return  # already scheduled
        due_at = datetime.now(timezone.utc) + timedelta(seconds=GUILD_CLEANUP_GRACE_SECONDS)
        self._pending_cleanups[guild_id] = asyncio.create_task(
            self._delayed_cleanup(guild_id, guild_name, due_at=due_at, persist=True)
        )
        self.logger.info(
            f"Scheduled data cleanup for guild {guild_name} ({guild_id}) in "
            f"{GUILD_CLEANUP_GRACE_SECONDS}s (cancelled if the bot rejoins)"
        )

    async def cancel_pending_cleanup(self, guild_id: int) -> None:
        """Cancel a pending deferred cleanup (called when the bot rejoins a guild).

        The rule: data is never deleted from a server the bot is in, except by
        the one delete pass that was already running when it was added back.

        BEFORE the wipe starts deleting: stops the in-process timer AND deletes
        the stored schedule, so the wipe does not come back at the next restart
        and every piece of data is kept. A wipe about to start finds its record
        gone when it tries to stamp it (mark_started) and deletes nothing. If
        deleting the record fails, the wipe still cannot run: _run_due_wipe asks
        Discord whether the bot is in the guild immediately before wiping.

        ONCE the delete phase has started, the pass in flight is left to finish
        (stopping it between two deletes helps nobody) and the join path waits
        for that pass only (wait_for_running_wipe) before setting the server up.
        No further pass runs: the wipe checks membership before every retry and
        stops when the bot is back. A started wipe on file that is not running
        here (cut off by a restart) is dropped, not resumed.

        Only the production application cancels anything: a development bot
        invited to a server production has LEFT would otherwise cancel
        production's wipe of it.
        """
        if not owns_stored_data(self.bot):
            return
        self._last_joined[guild_id] = datetime.now(timezone.utc)
        task = self._pending_cleanups.pop(guild_id, None)
        if task and not task.done():
            # Cancelling the timer never reaches a delete pass already running:
            # that runs as its own shielded task.
            task.cancel()
            self.logger.info(f"Cancelled pending data cleanup for guild {guild_id} (rejoined)")
        try:
            # Only a wipe that has not started is cancelled this way; a started
            # one keeps its record until it is dealt with below.
            if await self.pending_wipes.remove_unstarted(guild_id):
                self.logger.info(f"Removed the stored data cleanup for guild {guild_id} (rejoined)")
                return
            if self._wipe_in_progress(guild_id):
                self.logger.info(
                    f"Guild {guild_id} rejoined while its data cleanup was deleting; the pass "
                    f"in flight finishes, then the server is set up again and nothing more is deleted"
                )
                return
            record = await self.pending_wipes.get(guild_id)
            if record and record.get("started_at"):
                self.logger.error(
                    f"Guild {guild_id} rejoined with a data cleanup that a restart cut off part way; "
                    f"dropping it, so the old data not yet removed is kept and the server is set up again"
                )
                await self.pending_wipes.remove(guild_id)
        except Exception as e:
            self.logger.error(f"Could not remove the stored data cleanup for guild {guild_id}: {e}")

    def _wipe_in_progress(self, guild_id: int) -> bool:
        task = self._wipes_running.get(guild_id)
        return task is not None and not task.done()

    async def wait_for_running_wipe(self, guild_id: int) -> None:
        """Wait for the ONE delete pass in flight for this guild, if any.

        The join path calls this before setting a rejoined server up, so the
        pass already deleting cannot delete the fresh setup after it. The first
        pass is registered before the record is stamped, so a join landing
        while the stamp is in flight waits too, and that pass stops with nothing
        deleted when it sees the bot back (see _first_wipe_pass). It never
        waits for a retry: no retry runs once the bot is back (the wipe checks
        membership first), so the wait is bounded by one pass. Shielded: the
        join being cancelled must not stop the pass.
        """
        task = self._wipe_passes.get(guild_id)
        if task is None or task.done():
            return
        self.logger.info(f"Waiting for the data cleanup pass of guild {guild_id} to finish")
        try:
            await asyncio.shield(task)
        except Exception as e:
            self.logger.error(f"Data cleanup pass of guild {guild_id} ended with an error: {e}")

    def _start_wipe(self, guild_id: int, guild_name: str) -> asyncio.Task:
        """Start (or return the already running) delete phase for this guild."""
        task = self._wipes_running.get(guild_id)
        if task is None or task.done():
            task = asyncio.create_task(self._finish_wipe(guild_id, guild_name))
            self._wipes_running[guild_id] = task

            def _forget(done_task, gid=guild_id):
                if self._wipes_running.get(gid) is done_task:
                    self._wipes_running.pop(gid, None)

            task.add_done_callback(_forget)
        return task

    async def _guild_membership(self, guild_id: int) -> str:
        """Whether the bot is in this guild: the cache first, then Discord itself.

        Only Discord's "unknown guild" or "no access" counts as gone. Any other
        answer (an outage, a timeout) is MEMBER_UNKNOWN, which never deletes.
        """
        if self.bot.get_guild(guild_id) is not None:
            return MEMBER_IN
        try:
            await self.bot.fetch_guild(guild_id)
        except (discord.NotFound, discord.Forbidden):
            return MEMBER_GONE
        except Exception as e:
            self.logger.warning(f"Could not confirm whether the bot is in guild {guild_id} ({e})")
            return MEMBER_UNKNOWN
        return MEMBER_IN

    async def _wipe_pass(self, guild_id: int, guild_name: str, *, first: bool = False) -> str:
        """Run one delete pass as its own task, registered so a rejoin can wait for it.

        The first pass also stamps the record, and is registered BEFORE the
        stamp is sent: a rejoin landing while the stamp is in flight waits for
        it rather than setting the server up under it. Returns WIPE_DONE or
        PASS_FAILED; the first pass may also return WIPE_KEPT, WIPE_REJOINED,
        WIPE_NOT_DUE or WIPE_RETRY (see _first_wipe_pass).
        """
        work = (self._first_wipe_pass(guild_id, guild_name) if first
                else self._later_wipe_pass(guild_id, guild_name))
        task = asyncio.create_task(work)
        self._wipe_passes[guild_id] = task
        try:
            return await asyncio.shield(task)
        finally:
            if self._wipe_passes.get(guild_id) is task:
                self._wipe_passes.pop(guild_id, None)

    async def _later_wipe_pass(self, guild_id: int, guild_name: str) -> str:
        return WIPE_DONE if await self._cleanup_guild_data(guild_id, guild_name) else PASS_FAILED

    async def _first_wipe_pass(self, guild_id: int, guild_name: str) -> str:
        """Stamp the record, look once more, then delete.

        The stamp is update only: a record a rejoin removed is never brought
        back, and nothing is deleted. After the stamp lands the guild cache is
        read with no await before the deletes start, so a rejoin that arrived
        while the stamp was in flight (the guild is in the cache before
        on_guild_join runs) stops the wipe with nothing deleted. A rejoin after
        that point waits for this pass.
        """
        try:
            stamped = await self.pending_wipes.mark_started(guild_id)
        except Exception as e:
            self.logger.error(f"Could not mark the data cleanup of guild {guild_id} as started: {e}")
            return WIPE_RETRY
        if not stamped:
            return await self._why_not_stamped(guild_id)
        if self.bot.get_guild(guild_id) is not None:
            self.logger.info(
                f"Guild {guild_name} ({guild_id}) was added back while its data cleanup was starting; "
                f"nothing deleted"
            )
            await self.cancel_pending_cleanup_record(guild_id)
            return WIPE_REJOINED
        return await self._later_wipe_pass(guild_id, guild_name)

    async def _why_not_stamped(self, guild_id: int) -> str:
        """The stamp matched nothing: read the record to tell why.

        Gone: a rejoin removed it, so everything is kept. Still on file and not
        started: this machine's clock is behind its due time, so the wipe waits
        and tries again (WIPE_NOT_DUE); ending here would leave a departed
        server's data on file with nothing armed to delete it.
        """
        try:
            record = await self.pending_wipes.get(guild_id)
        except Exception as e:
            self.logger.error(f"Could not read the stored data cleanup for guild {guild_id}: {e}")
            return WIPE_RETRY
        if record is None:
            self.logger.info(
                f"Data cleanup of guild {guild_id} is no longer on file (the bot was added back); "
                f"nothing deleted"
            )
            return WIPE_KEPT
        if record.get("started_at"):
            # Stamped elsewhere between the stamp and this read; the next try matches.
            return WIPE_RETRY
        due_at = pending_wipe_aware(record.get("due_at"))
        self.logger.warning(
            f"Data cleanup of guild {guild_id} is not due yet by this machine's clock "
            f"(due {due_at.isoformat() if due_at else 'unknown'}); waiting for it"
        )
        return WIPE_NOT_DUE

    async def _seconds_until_due(self, guild_id: int) -> float:
        """How long to wait before a not-yet-due wipe is tried again."""
        try:
            record = await self.pending_wipes.get(guild_id)
        except Exception as e:
            self.logger.error(f"Could not read the stored data cleanup for guild {guild_id}: {e}")
            return PENDING_WIPE_RETRY_SECONDS
        if record is None:
            return 0.0  # gone: the next attempt finds that and keeps everything
        due_at = pending_wipe_aware(record.get("due_at"))
        if due_at is None:
            return PENDING_WIPE_RETRY_SECONDS
        wait = (due_at - datetime.now(timezone.utc)).total_seconds()
        return min(max(wait, NOT_DUE_MIN_WAIT_SECONDS), PENDING_WIPE_RETRY_SECONDS)

    async def _drop_wipe_and_set_up(self, guild_id: int) -> None:
        """The bot is back: drop the stored wipe and set the server up.

        Setting up is needed here as well as in on_guild_join: a server that
        adds the bot back inside a reconnect's READY fires no on_guild_join.
        Both are safe to run twice (the default config is seeded only where
        there is none).
        """
        await self.cancel_pending_cleanup_record(guild_id)
        guild = self.bot.get_guild(guild_id)
        if guild is not None:
            await self.setup_joined_guild(guild)

    async def _stop_started_wipe_and_set_up(self, guild_id: int) -> None:
        """The departed-server check found the bot in a server whose wipe has started.

        The join path's answer, for a rejoin no on_guild_join reported (one inside a
        gateway disconnect): stop the timer, let the delete pass in flight finish
        (stopping it between two deletes helps nobody), delete nothing more, drop the
        record and set the server up once. The wipe's own retry loop, sleeping between
        passes, is stopped here rather than left to find the bot back at its next
        wake-up (up to an hour away), so the server is not left part-wiped and not set
        up in the meantime.

        The pass is taken BEFORE the loop is cancelled: the loop's own bookkeeping
        forgets the pass when the loop stops, and setting the server up while that
        pass still deletes would delete the fresh setup.
        """
        await self.cancel_pending_cleanup(guild_id)
        running = self._wipes_running.get(guild_id)
        if running is not None and not running.done():
            in_flight = self._wipe_passes.get(guild_id)
            running.cancel()
            await asyncio.wait({running})
            if in_flight is not None and not in_flight.done():
                self.logger.info(f"Waiting for the data cleanup pass of guild {guild_id} to finish")
                try:
                    await asyncio.shield(in_flight)
                except Exception as e:
                    self.logger.error(f"Data cleanup pass of guild {guild_id} ended with an error: {e}")
            self._wipe_failed_step.pop(guild_id, None)
        await self.wait_for_running_wipe(guild_id)
        await self._drop_wipe_and_set_up(guild_id)

    async def _finish_wipe(self, guild_id: int, guild_name: str) -> str:
        """The delete phase, under the rule that outranks finishing it.

        The rule: data is never deleted from a server the bot is in, except by
        the one delete pass already running when it was added back. So:

        * ``started_at`` is stamped first, update only, by the first pass. If
          the record is gone (a rejoin removed it) nothing is deleted:
          WIPE_KEPT. If it is on file but not due by this clock: WIPE_NOT_DUE,
          and the caller waits for its due time.
        * The first pass looks at the guild cache once more after the stamp and
          stops with nothing deleted if the bot is back; the caller checked
          Discord just before (_run_due_wipe, or the restart path).
        * Before every later pass the bot asks again. Back in the server: the
          record is dropped, one ERROR names the guild and the step that failed,
          the server is set up, and it keeps what was not yet deleted. No
          answer from Discord: nothing is deleted, ask again.
        * A few retries come quickly, then hourly, so a step that always fails
          does not spin.
        Returns WIPE_DONE, WIPE_KEPT, WIPE_NOT_DUE or WIPE_RETRY (could not
        stamp or read the record), or WIPE_REFUSED with nothing touched when this
        process is not the production application.
        """
        if not owns_stored_data(self.bot):
            return WIPE_REFUSED
        outcome = await self._wipe_pass(guild_id, guild_name, first=True)
        if outcome == WIPE_REJOINED:
            guild = self.bot.get_guild(guild_id)
            if guild is not None:
                await self.setup_joined_guild(guild)
            return WIPE_KEPT
        if outcome != PASS_FAILED:
            return outcome
        failures = 0
        while True:
            failures += 1
            # Each failed pass writes its step just before it returns; taking it
            # here leaves nothing behind once this wipe ends.
            step = self._wipe_failed_step.pop(guild_id, "an unknown step")
            while True:
                delay = (STARTED_WIPE_RETRY_SECONDS if failures <= STARTED_WIPE_FAST_RETRIES
                         else PENDING_WIPE_RETRY_SECONDS)
                self.logger.warning(
                    f"Data cleanup of guild {guild_name} ({guild_id}) did not finish (failed at {step}); "
                    f"checking again in {delay}s"
                )
                await asyncio.sleep(delay)
                where = await self._guild_membership(guild_id)
                if where == MEMBER_GONE:
                    break
                if where == MEMBER_IN:
                    self.logger.error(
                        f"Data cleanup of guild {guild_name} ({guild_id}) stopped part way: it failed at "
                        f"{step} and the bot is back in the server, so nothing more is deleted. The data "
                        f"not yet removed is kept and the server is set up fresh."
                    )
                    await self._drop_wipe_and_set_up(guild_id)
                    return WIPE_KEPT
                failures += 1  # no answer from Discord: delete nothing, ask again later
            if await self._wipe_pass(guild_id, guild_name) == WIPE_DONE:
                return WIPE_DONE

    async def _resume_started_wipe(self, guild_id: int, guild_name: str) -> None:
        """A wipe a restart cut off part way: finish it only if the bot is still gone.

        Back in the server (added back while the bot was offline, which fires no
        on_guild_join): the record is dropped and the server set up, keeping
        whatever was not yet deleted. Gone per Discord: the wipe is finished.
        No answer: nothing is deleted and the question is asked again hourly.
        A wipe that could not be stamped or read (WIPE_RETRY) is tried again
        hourly too, membership first, so a database hiccup at startup never
        leaves it waiting for the next restart. Only the production application
        resumes one; any other process leaves the record as it is.
        """
        if not owns_stored_data(self.bot):
            return
        while True:
            where = await self._guild_membership(guild_id)
            if where == MEMBER_GONE:
                outcome = await asyncio.shield(self._start_wipe(guild_id, guild_name))
                if outcome == WIPE_NOT_DUE:
                    await asyncio.sleep(await self._seconds_until_due(guild_id))
                    continue
                if outcome != WIPE_RETRY:
                    return
                await asyncio.sleep(PENDING_WIPE_RETRY_SECONDS)
                continue
            if where == MEMBER_IN:
                self.logger.error(
                    f"Data cleanup of guild {guild_name} ({guild_id}) was cut off by a restart and the bot "
                    f"is back in the server; dropping it, so the data not yet removed is kept"
                )
                await self._drop_wipe_and_set_up(guild_id)
                return
            await asyncio.sleep(PENDING_WIPE_RETRY_SECONDS)

    async def setup_joined_guild(self, guild) -> None:
        """Seed a joined server's default config and its cache (the on_guild_join setup)."""
        try:
            await self._seed_guild_default_config(guild)
        except Exception as e:
            self.logger.error(f"Error seeding default config on guild join: {e}")
        try:
            await self.initialize_guild_cache(guild)
        except Exception as e:
            self.logger.error(f"Error initializing cache on guild join: {e}")

    async def reset_guild_data(self, guild) -> bool:
        """Delete everything stored for a server the bot is STILL in, then set it up again
        (the admin panel's Delete Server Data, 2026-12-22).

        The delete is the departed-server wipe's own list, ``_cleanup_guild_data``, so the
        two cannot drift: stored state added to the wipe is deleted here too, and what the
        wipe keeps (the admin audit log, members' privacy choices) is kept. The pending-wipe
        machinery is not touched: while the bot is in the server there is no wipe record,
        and none is created, armed or cancelled here.

        Afterwards the server is set up the way a rejoin sets it up: this handler's
        in-memory state for it is dropped as a removal drops it (the guild cache, the
        snapshot service's memory, plus the analytics throttle so the next event writes a
        fresh rollup), and ``setup_joined_guild`` seeds the default config and the cache.
        That runs even when the delete stopped part way, as the wipe's rejoin path sets a
        part-wiped server up, so the server is never left without a config. Returns the
        cleanup's answer: False when the delete did not finish (logged by the cleanup), so
        the caller reports a failure and the admin can run it again.
        """
        done = await self._cleanup_guild_data(guild.id, guild.name)
        self.guild_cache.pop(guild.id, None)
        self._analytics_refreshed_at.pop(guild.id, None)
        snapshots = getattr(self.bot, "guild_snapshots", None)
        if snapshots is not None:
            snapshots.forget(guild.id)
        await self.setup_joined_guild(guild)
        return done

    async def restore_pending_cleanups(self) -> int:
        """Re-arm every stored wipe after a restart. Returns how many were armed.

        Waits for the gateway first: the membership check before a wipe reads
        the guild cache, which is empty until the bot is ready. A wipe already
        overdue is armed with no delay and runs promptly. A guild the bot is in
        right now (added back while the bot was offline, which fires no
        on_guild_join) is not armed at all; its record is removed. A wipe whose
        delete phase a restart cut off is finished only if the bot is still not
        in the server (the cache, then Discord); if the bot is back, the record
        is dropped and the server set up, since data is never deleted from a
        server the bot is in (see _resume_started_wipe).

        Only the production application re-arms anything: a development bot on the
        same database is in none of these servers, and would wipe every one of them.
        """
        await self.bot.wait_until_ready()
        if not owns_stored_data(self.bot):
            return 0
        try:
            records = await self.pending_wipes.all()
        except Exception as e:
            self.logger.error(f"Could not read the stored data cleanups: {e}", exc_info=True)
            return 0
        armed = 0
        for record in records:
            guild_id = stored_guild_id(record.get("guild_id"))
            if guild_id is None:
                self.logger.error(f"Skipping a malformed stored data cleanup: {record!r}")
                continue
            if record.get("started_at"):
                self.logger.warning(f"Found a data cleanup of guild {guild_id} that a restart cut off part way")
                if self.bot.get_guild(guild_id) is not None:
                    # Back in the server: never resumed. Decided here, so it
                    # does not count as armed.
                    await self._resume_started_wipe(guild_id, record.get("guild_name", ""))
                    continue
                self._in_background(self._resume_started_wipe(guild_id, record.get("guild_name", "")))
                armed += 1
                continue
            if self.bot.get_guild(guild_id) is not None:
                self.logger.info(f"Guild {guild_id} is back; dropping its stored data cleanup")
                await self.cancel_pending_cleanup(guild_id)
                continue
            existing = self._pending_cleanups.get(guild_id)
            if existing and not existing.done():
                continue
            due_at = pending_wipe_aware(record.get("due_at")) or datetime.now(timezone.utc)
            self._pending_cleanups[guild_id] = asyncio.create_task(
                self._delayed_cleanup(guild_id, record.get("guild_name", ""), due_at=due_at)
            )
            armed += 1
            self.logger.info(f"Re-armed data cleanup for guild {guild_id}, due {due_at.isoformat()}")
        return armed

    def _fully_started(self) -> bool:
        """The gateway is ready AND on_ready's startup phases have all run."""
        bot = self.bot
        try:
            ready = bool(bot.is_ready())
        except Exception:
            return False
        return ready and bool(getattr(bot, "_init_done", False))

    async def _stored_guild_name(self, guild_id: int) -> str:
        """The name the server directory holds for a departed server, for the logs."""
        try:
            doc = await db_manager.get_collection_manager("guild_directory").find_one(
                {"guild_id": str(guild_id)})
        except Exception:
            return ""
        name = (doc or {}).get("name")
        return name if isinstance(name, str) else ""

    async def reconcile_departed_guilds(self, *, now: Optional[datetime] = None) -> int:
        """Give every server the bot is not in, but still holds data for, a wipe record.

        Covers what on_guild_remove never sees: a server that removed the bot while
        it was offline, and leftovers of a removal whose wipe never ran or missed
        something. Every server id that owns stored data (RECONCILE_SOURCES: the
        config, the server directory including servers already marked left, the
        usage counts) is compared with the servers the bot is in. One the bot is
        not in, with no wipe record on file, gets a record due
        RECONCILED_WIPE_GRACE_SECONDS from now and a timer; the wipe itself runs
        through the usual path (_run_due_wipe: the record, the cache, then
        Discord, where only "unknown guild" or "no access" counts as gone), so a
        rejoin inside the window keeps everything.

        Fails safe: nothing runs before the gateway is ready and the startup
        phases are done, a bot that reports no servers judges nothing gone, an
        unavailable server (a Discord outage) is a server the bot is in, an id
        that names no real server is skipped, and one failing server does not
        stop the rest. Returns how many new records were written. Only the production
        application writes any (storage/settings/production_app.py).
        """
        bot = self.bot
        if not self._fully_started():
            self.logger.info("Departed-server check skipped: the bot has not finished starting")
            return 0
        if not owns_stored_data(bot):
            return 0
        # bot.guilds holds unavailable servers too (marked unavailable, never removed).
        present = {g.id for g in list(bot.guilds or [])}
        if not present:
            self.logger.warning(
                "Departed-server check skipped: the bot reports no servers, so none is judged gone"
            )
            return 0
        try:
            records = await self.pending_wipes.all()
        except Exception as e:
            self.logger.error(
                f"Departed-server check skipped: could not read the stored data cleanups "
                f"({type(e).__name__})"
            )
            return 0
        on_file = {stored_guild_id(r.get("guild_id")) for r in records}
        started = {stored_guild_id(r.get("guild_id")) for r in records if r.get("started_at")}

        # A record for a server the bot IS in is cancelled whenever it is seen, not only
        # when it falls due: the timer and the stored record (an unavailable server
        # counts as in). One whose delete phase has started (here or before a restart)
        # may have deleted part of the server already, so it ends the way a join does:
        # the pass in flight finishes, nothing more is deleted, and the server is set up
        # again (a rejoin during a gateway disconnect fires no on_guild_join).
        for guild_id in sorted(g for g in on_file if g is not None and g in present):
            try:
                if guild_id in started or self._wipe_in_progress(guild_id):
                    await self._stop_started_wipe_and_set_up(guild_id)
                    self.logger.info(
                        f"Guild {guild_id} has the bot in it; its started data cleanup is stopped "
                        f"and the server is set up again"
                    )
                    continue
                await self.cancel_pending_cleanup(guild_id)
                self.logger.info(f"Guild {guild_id} has the bot in it; its stored data cleanup is cancelled")
            except Exception as e:
                self.logger.error(
                    f"Could not cancel the data cleanup of guild {guild_id} ({type(e).__name__})"
                )

        stored: set = set()
        skipped_ids = 0
        for key in RECONCILE_SOURCES:
            try:
                raw_ids = await db_manager.get_collection_manager(key).collection.distinct("guild_id")
            except Exception as e:
                self.logger.error(f"Departed-server check could not read {key} ({type(e).__name__})")
                continue
            for raw in raw_ids:
                guild_id = stored_guild_id(raw)
                if guild_id is None:
                    skipped_ids += 1
                    continue
                stored.add(guild_id)
        if skipped_ids:
            self.logger.warning(f"Departed-server check skipped {skipped_ids} stored id(s) that name no server")

        departed = sorted(
            gid for gid in stored
            if gid not in present and gid not in on_file
            and gid not in self._pending_cleanups and not self._wipe_in_progress(gid)
        )
        if not departed:
            return 0
        now = now or datetime.now(timezone.utc)
        due_at = now + timedelta(seconds=RECONCILED_WIPE_GRACE_SECONDS)
        written = 0
        for guild_id in departed[:RECONCILE_MAX_NEW_PER_RUN]:
            try:
                name = await self._stored_guild_name(guild_id)
                # Read with no await before the write: a server that came back
                # while this ran is in the cache before on_guild_join fires.
                if bot.get_guild(guild_id) is not None:
                    continue
                on_file_due = await self.pending_wipes.schedule(guild_id, name, due_at, now=now)
            except Exception as e:
                self.logger.error(
                    f"Could not store the data cleanup of departed guild {guild_id} ({type(e).__name__})"
                )
                continue
            written += 1
            existing = self._pending_cleanups.get(guild_id)
            if existing is None or existing.done():
                self._pending_cleanups[guild_id] = asyncio.create_task(
                    self._delayed_cleanup(guild_id, name, due_at=on_file_due)
                )
            self.logger.info(
                f"Guild {name} ({guild_id}) holds stored data but the bot is not in it; "
                f"its data cleanup is due {on_file_due.isoformat()} unless the bot is added back"
            )
        if len(departed) > RECONCILE_MAX_NEW_PER_RUN:
            self.logger.info(
                f"Departed-server check: {len(departed) - RECONCILE_MAX_NEW_PER_RUN} more server(s) "
                f"wait for the next check"
            )
        return written

    async def reconcile_forever(self) -> None:
        """Run reconcile_departed_guilds after startup, then every RECONCILE_INTERVAL_SECONDS.

        Starts only once the gateway is ready and on_ready's startup phases have
        run (bot._init_done), and after the stored wipes were re-armed, so the
        comparison sees every record on file.
        """
        await self.bot.wait_until_ready()
        while not self._fully_started():
            await asyncio.sleep(RECONCILE_STARTUP_POLL_SECONDS)
        restore = self._restore_task
        if restore is not None and not restore.done():
            try:
                await asyncio.shield(restore)
            except Exception:
                pass  # restore logs its own errors
        while True:
            try:
                written = await self.reconcile_departed_guilds()
                if written:
                    self.logger.info(f"Departed-server check stored {written} new data cleanup(s)")
            except Exception as e:
                self.logger.error(f"Departed-server check failed ({type(e).__name__})", exc_info=True)
            await asyncio.sleep(RECONCILE_INTERVAL_SECONDS)

    async def _delayed_cleanup(self, guild_id: int, guild_name: str, *,
                               due_at: datetime = None, persist: bool = False) -> None:
        """Wait out the grace window, then wipe the guild's data if still gone.

        ``persist`` stores the due time first (a fresh removal); a schedule
        restored at startup is already on file. A wipe that could not be decided
        or did not finish is tried again every PENDING_WIPE_RETRY_SECONDS. One
        that is not due yet by this machine's clock waits for its stored due
        time and is tried again, so the timer never ends with the wipe on file.
        """
        if due_at is None:
            due_at = datetime.now(timezone.utc) + timedelta(seconds=GUILD_CLEANUP_GRACE_SECONDS)
        stored = not persist
        try:
            if persist:
                try:
                    due_at = await self.pending_wipes.schedule(
                        guild_id, guild_name, due_at, joined_at=self._last_joined.get(guild_id),
                    )
                    stored = True
                except Exception as e:
                    # Not stored: this timer still runs the wipe, storing the
                    # record when it falls due (the wipe only runs against a
                    # stored record, see mark_started); only a restart in
                    # between would lose it.
                    self.logger.error(
                        f"Could not store the data cleanup for guild {guild_id}: {e}", exc_info=True
                    )
            delay = (due_at - datetime.now(timezone.utc)).total_seconds()
            await asyncio.sleep(max(0.0, delay))
            while True:
                if not stored:
                    try:
                        await self.pending_wipes.schedule(
                            guild_id, guild_name, datetime.now(timezone.utc),
                            joined_at=self._last_joined.get(guild_id),
                        )
                        stored = True
                    except Exception as e:
                        self.logger.error(f"Could not store the data cleanup for guild {guild_id}: {e}")
                        await asyncio.sleep(PENDING_WIPE_RETRY_SECONDS)
                        continue
                outcome = await self._run_due_wipe(guild_id, guild_name)
                if outcome == WIPE_NOT_DUE:
                    # This clock is behind the stored due time: wait for it and
                    # ask again (the record, then membership, then the stamp).
                    await asyncio.sleep(await self._seconds_until_due(guild_id))
                    continue
                if outcome != WIPE_RETRY:
                    break
                await asyncio.sleep(PENDING_WIPE_RETRY_SECONDS)
        except asyncio.CancelledError:
            return  # rejoined within the window
        finally:
            if self._pending_cleanups.get(guild_id) is asyncio.current_task():
                self._pending_cleanups.pop(guild_id, None)

    async def _run_due_wipe(self, guild_id: int, guild_name: str) -> str:
        """Wipe a departed guild's data now, if it is still departed.

        Returns WIPE_DONE, WIPE_KEPT (the bot is back, or the wipe was
        cancelled), WIPE_NOT_DUE (on file but not due by this machine's clock)
        or WIPE_RETRY (could not decide, or nothing was deleted yet).

        Membership is checked LAST, immediately before the delete phase, and
        twice: the guild cache, then Discord itself. Only "unknown guild" or "no
        access" from Discord counts as gone; any other answer (an outage, a
        timeout) keeps the data and tries again later. Deleting real data on a
        guess is the one mistake this cannot undo.

        The rule above everything else: data is never deleted from a server the
        bot is in, except by the one delete pass already running when the bot
        was added back. A server that adds the bot back before the wipe starts
        keeps everything. One that adds it back while a pass is deleting lets
        that pass finish (a few seconds), then is set up fresh by the join path,
        which waits for that pass; if the pass did not finish, nothing more is
        deleted and the data it had not reached yet is kept.

        Only the production application goes further than this first check
        (WIPE_REFUSED: nothing read, written or deleted, the record left for it).
        """
        if not owns_stored_data(self.bot):
            return WIPE_REFUSED
        try:
            if await self.pending_wipes.get(guild_id) is None:
                self.logger.info(f"Data cleanup for guild {guild_id} was cancelled; keeping its data")
                return WIPE_KEPT
        except Exception as e:
            self.logger.error(f"Could not read the stored data cleanup for guild {guild_id}: {e}")
            return WIPE_RETRY

        if self.bot.get_guild(guild_id) is not None:
            self.logger.info(f"Skipping cleanup for guild {guild_id}: bot is back in the guild")
            # Set up too: a server that added the bot back inside a reconnect's
            # READY fires no on_guild_join.
            await self._drop_wipe_and_set_up(guild_id)
            return WIPE_KEPT
        try:
            await self.bot.fetch_guild(guild_id)
        except (discord.NotFound, discord.Forbidden):
            pass  # Discord confirms the bot is not in this guild
        except Exception as e:
            self.logger.warning(f"Could not confirm guild {guild_id} is gone ({e}); keeping its data for now")
            return WIPE_RETRY
        else:
            self.logger.info(f"Skipping cleanup for guild {guild_id}: Discord says the bot is in it")
            await self._drop_wipe_and_set_up(guild_id)  # sets up only once the guild is cached
            return WIPE_KEPT

        # The delete phase decides the rest: it stamps the record first (a
        # rejoin that removed it in the meantime stops it with nothing deleted)
        # and checks membership again before any pass after the first.
        # Shielded: this timer being cancelled does not reach a pass already
        # running. The wipe removes its own stored record as its last step.
        return await asyncio.shield(self._start_wipe(guild_id, guild_name))

    async def cancel_pending_cleanup_record(self, guild_id: int) -> None:
        """Delete the stored schedule only (the timer has already run)."""
        try:
            await self.pending_wipes.remove(guild_id)
        except Exception as e:
            self.logger.error(f"Could not remove the stored data cleanup for guild {guild_id}: {e}")

    async def _cleanup_guild_data(self, guild_id: int, guild_name: str) -> bool:
        """
        Delete all database records scoped to a guild after the bot is removed.

        Idempotent: every step deletes or unsets by guild id, so running it again
        (a retry after a partial failure, or a restart mid-wipe) only finds less
        to remove. Returns True when every step ran, False after an error. The
        stored PendingGuildWipes record is the final step, so a completed wipe
        leaves no record of itself and a failed one keeps its record for the retry.
        The migration m19 ``--wipe-never-ran`` mirrors this list; a parity test
        pins the two together.

        # TODO (future): Before deleting, check a per-guild opt-in preference that allows
        #   guild owners / members to retain their data (e.g. stats, profile themes) after
        #   the bot leaves.  If the guild opted in, skip the relevant collections or mark
        #   them as archived instead of deleting.
        """
        if stored_guild_id(guild_id) is None:
            # Never reaches a filter: an empty or zero id would match the wrong rows.
            self.logger.error(f"Refusing a data cleanup for an id that names no server: {guild_id!r}")
            return False
        self.logger.info(f"Starting data cleanup for guild {guild_name} ({guild_id})")
        totals: dict[str, int] = {}
        # Which step is running, so a failed pass can say where it stopped.
        step = {"name": "the start"}

        def col(key: str):
            step["name"] = key
            return db_manager.get_collection_manager(key)

        try:
            # --- Settings ---
            # delete_one returns bool; delete_many returns int (deleted count directly)
            totals["settings_guild_config"] = 1 if await col("settings_guild_config").delete_one({"guild_id": str(guild_id)}) else 0

            # Invalidate in-memory config cache
            step["name"] = "the config cache"
            manager = await get_guild_config_manager()
            await manager.invalidate_cache(guild_id)

            # --- WYR (Would You Rather) ---
            # Question pool is shared across guilds; only strip this guild's per-guild block.
            gid_str = str(guild_id)
            totals["daily_wyr"] = await col("daily_wyr").update_many(
                {f"guilds.{gid_str}": {"$exists": True}},
                {"$unset": {f"guilds.{gid_str}": ""}},
            )
            totals["daily_wyr_leaderboard"] = await col("daily_wyr_leaderboard").delete_many({"guild_id": gid_str})
            totals["daily_wyr_votes"] = await col("daily_wyr_votes").delete_many({"guild_id": gid_str})
            # Votes still to be reported to TheHost: the server id sits inside the request.
            totals["ipc_outbox"] = await col("ipc_outbox").delete_many({"params.guild_id": gid_str})
            totals["daily_wyr_mappings"] = await col("daily_wyr_mappings").delete_many({"guild_id": gid_str})
            totals["daily_wyr_notify_prefs"] = await col("daily_wyr_notify_prefs").delete_many({"guild_id": gid_str})
            totals["daily_wyr_submissions"] = await col("daily_wyr_submissions").delete_many({"guild_id": gid_str})
            # The server's own questions. Shared-bank questions carry no guild_id and
            # promoted ones had it unset, so only still-private questions match.
            totals["daily_wyr_guild_questions"] = await col("daily_wyr").delete_many(
                {"scope": "guild", "guild_id": gid_str}
            )

            # --- Suggestions (votes/notifications reference suggestion_id, not guild_id directly) ---
            suggestion_ids = await col("suggestions_suggestions").collection.distinct(
                "suggestion_id", {"guild_id": gid_str}
            )
            # A suggestion its author erased is gone, but the votes other members cast on
            # it were given this server's id at that moment (both privacy erasures do it),
            # so its id is still found through them. Matching by suggestion id, not by that
            # field, also takes a vote cast on the old post after the erasure.
            erased_ids = await col("suggestions_votes").collection.distinct(
                "suggestion_id", {"guild_id": gid_str}
            )
            suggestion_ids = suggestion_ids + [i for i in erased_ids if i not in suggestion_ids]
            if suggestion_ids:
                totals["suggestions_votes"] = await col("suggestions_votes").delete_many(
                    {"suggestion_id": {"$in": suggestion_ids}}
                )
                totals["suggestions_notification_queue"] = await col("suggestions_notification_queue").delete_many(
                    {"suggestion_id": {"$in": suggestion_ids}}
                )
            totals["suggestions_suggestions"] = await col("suggestions_suggestions").delete_many({"guild_id": gid_str})

            # --- Updates / Drops stats (compound _id embeds guild_id) ---
            totals["updates_monthly"] = await col("updates_monthly").delete_many({"_id.guild_id": gid_str})
            totals["updates_weekly"] = await col("updates_weekly").delete_many({"_id.guild_id": gid_str})
            totals["updates_totals"] = await col("updates_totals").delete_many({"_id.guild_id": gid_str})
            # Which Prime drops were already posted to this server.
            totals["prime_drops_sent_markers"] = await col("prime_drops").update_many(
                {f"sent_by_guild.{gid_str}": {"$exists": True}},
                {"$unset": {f"sent_by_guild.{gid_str}": ""}},
            )

            # --- ServerData ---
            totals["serverdata_boosts"] = await col("serverdata_boosts").delete_many({"guild_id": gid_str})
            totals["serverdata_boost_events"] = await col("serverdata_boost_events").delete_many({"guild_id": gid_str})
            totals["serverdata_whitelist"] = await col("serverdata_whitelist").delete_many({"guild_id": gid_str})
            totals["color_color_sets"] = await col("color_color_sets").delete_many({"guild_id": gid_str})
            totals["color_color_set_assignments"] = await col("color_color_set_assignments").delete_many({"guild_id": gid_str})

            # --- ServerData cache collections ---
            totals["serverdata_guilds"] = await col("serverdata_guilds").delete_many({"id": gid_str})
            totals["serverdata_channels"] = await col("serverdata_channels").delete_many({"guild_id": gid_str})
            totals["serverdata_members"] = await col("serverdata_members").delete_many({"guild_id": gid_str})
            totals["serverdata_roles"] = await col("serverdata_roles").delete_many({"guild_id": gid_str})
            totals["serverdata_analytics"] = await col("serverdata_analytics").delete_many({"guild_id": gid_str})
            totals["serverdata_events"] = await col("serverdata_events").delete_many({"guild_id": gid_str})

            # --- Guide content ---
            totals["guide_content"] = await col("guide_content").delete_many({"guild_id": gid_str})
            totals["guide_sessions"] = await col("guide_sessions").delete_many({"guild_id": gid_str})

            # --- Info board content ---
            totals["board_content"] = await col("board_content").delete_many({"guild_id": gid_str})

            # --- Short-lived state (stored since 2026-12-04) ---
            # Each of these also expires on its own TTL, but the wipe removes a
            # departed server's data when it promises to, not whenever a timer
            # gets round to it.
            totals["daily_wyr_schedule"] = await col("daily_wyr_schedule").delete_many({"guild_id": gid_str})
            totals["serverdata_dm_limits"] = await col("serverdata_dm_limits").delete_many({"guild_id": gid_str})
            totals["embed_edit_rights"] = await col("embed_edit_rights").delete_many({"guild_id": gid_str})
            # Members' unposted embeds from the builder (kept 24 h after their last change).
            totals["embed_drafts"] = await col("embed_drafts").delete_many({"guild_id": gid_str})

            # --- Gamertags members saved, share lists included ---
            totals["gamertags"] = await col("gamertags").delete_many({"guild_id": gid_str})

            # --- Permission incidents (stored since 2026-12-21) ---
            # The open "the bot is missing a permission" records the panel and the
            # dashboard show. Deleted straight from the collection, as every step
            # here is, so a failure stops the pass and the wipe is retried.
            totals["permission_incidents"] = await col("permission_incidents").delete_many({"guild_id": gid_str})

            # --- Usage counts and server list (stored since 2026-12-06) ---
            # The daily feature counts (their own 400 day TTL is no reason to keep
            # them) and the server's name, icon and member count go with the rest.
            # Unwritten counts first, or a later flush would bring a deleted day back.
            step["name"] = "the usage counter"
            # getattr on self: tests build the handler with __new__.
            usage_counter = getattr(getattr(self, "bot", None), "usage_counter", None)
            if usage_counter is not None:
                await usage_counter.forget(gid_str)
            totals["usage_daily"] = await col("usage_daily").delete_many({"guild_id": gid_str})
            totals["guild_directory"] = await col("guild_directory").delete_many({"guild_id": gid_str})
            # Last: the stored promise to run this wipe. Removed only after every
            # step above succeeded, so a wipe that fails part way stays on file
            # and is retried, and a finished one leaves nothing behind.
            totals["settings_pending_guild_wipes"] = await col("settings_pending_guild_wipes").delete_many(
                {"guild_id": gid_str}
            )

            deleted_total = sum(totals.values())
            self.logger.info(
                f"Guild data cleanup complete for {guild_name} ({guild_id}): "
                f"{deleted_total} records removed - {totals}"
            )
            return True

        except Exception as e:
            failed_at = step["name"]
            # Read by _finish_wipe's error log. getattr: tests build the handler
            # with __new__.
            failures = getattr(self, "_wipe_failed_step", None)
            if failures is not None:
                failures[guild_id] = failed_at
            self.logger.error(
                f"Error during guild data cleanup for {guild_name} ({guild_id}) at {failed_at}: {e}",
                exc_info=True
            )
            return False


# The guild event handler instance. Kept at module level because the admin
# panel's Send a Test Greeting node imports `guild_handler` directly; the
# listeners it relies on are registered explicitly in setup() below, so this
# feature loads through the normal cog loader rather than as an import side
# effect. (It used to be greetingtrigger.py doing that import - that file was
# only ever the two /greeting commands, and went away when they moved into the
# panel.)
guild_handler = GuildEventHandler(bot)


# ── Event handlers (registered as listeners in setup) ────────────────────────
# Plain functions, not @bot.event/@bot.listen: registration happens in setup()
# so loading is explicit. add_listener is additive - it never overrides the
# gateway's own interaction/member processing.

# ── Guild event trail (ServerData.Events) ────────────────────────────────────
#
# An append-only record of what changed in a server, kept for 30 days by a TTL
# index on ``created_at`` (declared in the collection registry, not enforced
# here). The engine writer has always existed; until 2026-08-17 nothing called
# it, so the collection was never written.
#
# It is logged from the listeners rather than from inside the handlers on
# purpose: the handlers own the real work, and a trail entry must never be able
# to delay or break a join. Every write is best-effort - the engine's own
# ``SnapshotEventLog.log`` already swallows and logs its errors, and the wrapper
# below catches anything before that (a missing service during startup).
#
# Scope note: this deliberately does NOT log the bot being added to or removed
# from a guild. Those are not events *in* a server's life, and on removal the
# guild's data is already being tombstoned for cleanup, so a trail entry would
# outlive what it describes.

async def _log_guild_event(guild, event_type: str, **data) -> None:
    """Append one entry to the guild's event trail. Never raises, never blocks."""
    if guild is None:
        return
    manager = getattr(guild_handler, "cache_manager", None)
    if manager is None:
        return
    try:
        await manager.log_guild_event(guild.id, event_type, data)
    except Exception as e:
        guild_handler.logger.error(
            f"Could not log {event_type!r} for guild {guild.id}: {e}", exc_info=True
        )


async def _event_opted_out(user_id, guild_id=None) -> bool:
    """Whether this member has turned off data collection for the member snapshot.

    The event trail reuses the EXISTING ``member_snapshot`` opt-out rather than
    introducing a new key, and that is a deliberate reading of the consent. A
    member who asked to be left out of the server's member snapshot has asked not
    to be recorded in the server's record of its own membership; logging their
    join or departure by user id would put back exactly what that switch takes
    out. Reusing the key can only ever REDUCE what is collected for that member,
    needs no new toggle on the privacy page, and needs no change to the published
    policy - all three of which would be true in reverse for a new key.

    Fails CLOSED, matching every other privacy gate in this bot (owner ruling
    2026-12-27): while the choices cannot be read, or the preference cache never
    attached, the answer is "opted out" and no join or departure is logged.
    ``is_opted_out`` already folds in the "all" master switch.
    """
    prefs = getattr(guild_handler.bot, "privacy_prefs", None)
    if prefs is None:
        return True
    try:
        return await prefs.is_opted_out(str(user_id), "member_snapshot", guild_id=guild_id)
    except Exception as e:
        guild_handler.logger.error(
            f"Could not read a member's privacy preferences ({type(e).__name__})")
        return True


async def on_interaction(interaction: discord.Interaction):
    await guild_handler.handle_interaction(interaction)


async def on_member_join(member):
    await guild_handler.handle_member_join(member)
    if not await _event_opted_out(member.id, member.guild.id):
        await _log_guild_event(
            member.guild, "member_join",
            user_id=str(member.id), is_bot=bool(member.bot),
        )


async def on_member_remove(member: discord.Member):
    await guild_handler.handle_member_remove(member)
    if not await _event_opted_out(member.id, member.guild.id):
        await _log_guild_event(
            member.guild, "member_remove",
            user_id=str(member.id), is_bot=bool(member.bot),
        )


async def on_guild_role_update(before: discord.Role, after: discord.Role):
    await guild_handler.handle_guild_role_update(before, after)
    # A rename is the change worth being able to read back later; everything else
    # is captured by the roles snapshot.
    await _log_guild_event(
        after.guild, "role_update",
        role_id=str(after.id), name=after.name,
        previous_name=(before.name if before.name != after.name else None),
    )


async def on_guild_channel_update(before: discord.abc.GuildChannel, after: discord.abc.GuildChannel):
    await guild_handler.handle_guild_channel_update(before, after)
    await _log_guild_event(
        after.guild, "channel_update",
        channel_id=str(after.id), name=after.name,
        previous_name=(before.name if before.name != after.name else None),
    )


async def on_guild_join(guild):
    guild_handler.logger.info(f"Event: on_guild_join - joined guild {guild.name} ({guild.id})")
    # A rejoin cancels any pending post-removal data wipe so a transient removal
    # keeps the guild's config and history: the timer and the stored schedule.
    # A delete pass already running is left to finish (a few seconds) and the
    # setup waits for that one pass, so it cannot delete the new setup; no
    # further pass runs against a server the bot is in.
    await guild_handler.cancel_pending_cleanup(guild.id)
    await guild_handler.wait_for_running_wipe(guild.id)
    await guild_handler.setup_joined_guild(guild)


async def on_guild_remove(guild):
    guild_handler.logger.info(f"Event: on_guild_remove - removed from guild {guild.name} ({guild.id})")
    # Clear in-memory guild cache
    if guild.id in guild_handler.guild_cache:
        del guild_handler.guild_cache[guild.id]
        guild_handler.logger.info(f"Cleared memory cache for guild {guild.id}")
    # Defer the database wipe behind a grace window instead of deleting
    # immediately, so a transient removal undone by a rejoin keeps all the data.
    guild_handler.schedule_guild_cleanup(guild.id, guild.name)
    # Drop in-memory snapshot state for the departed guild (leaves stored snapshots intact)
    if guild_handler.cache_manager:
        guild_handler.cache_manager.forget(guild.id)


async def on_guild_role_create(role):
    guild_handler.logger.info(f"Event: on_guild_role_create - {role.name} ({role.id}) in {role.guild.name}")
    # update role distribution cache
    try:
        await guild_handler.handle_guild_role_update(role, role)
    except Exception:
        # fallback to cache refresh
        await guild_handler.cache_manager.cache_roles(role.guild)
    # Logged outside the try/except above: the trail should record that the role
    # was created whether or not refreshing the cache happened to succeed.
    await _log_guild_event(
        role.guild, "role_create", role_id=str(role.id), name=role.name,
    )


async def on_guild_role_delete(role):
    guild_handler.logger.info(f"Event: on_guild_role_delete - {role.name} ({role.id}) in {role.guild.name}")
    # refresh roles cache
    try:
        await guild_handler.cache_manager.cache_roles(role.guild)
    except Exception as e:
        guild_handler.logger.error(f"Error updating roles cache after delete: {e}")
    await _log_guild_event(
        role.guild, "role_delete", role_id=str(role.id), name=role.name,
    )


async def setup(bot):
    """Register the guild lifecycle + interaction-routing listeners.

    joining.py is a plain manager module (no Cog), so it must be loaded
    explicitly. Registering here - rather than via import-time @bot.event -
    means the member/interaction system loads through the normal cog loader and
    no longer depends on another cog happening to import ``guild_handler``.
    """
    bot.add_listener(on_interaction, "on_interaction")
    bot.add_listener(on_member_join, "on_member_join")
    bot.add_listener(on_member_remove, "on_member_remove")
    bot.add_listener(on_guild_role_update, "on_guild_role_update")
    bot.add_listener(on_guild_channel_update, "on_guild_channel_update")
    bot.add_listener(on_guild_join, "on_guild_join")
    bot.add_listener(on_guild_remove, "on_guild_remove")
    bot.add_listener(on_guild_role_create, "on_guild_role_create")
    bot.add_listener(on_guild_role_delete, "on_guild_role_delete")
    guild_handler.logger.info("Guild event listeners registered")
    # Re-arm the data wipes of servers the bot left before a restart. Runs in
    # the background (it waits for the gateway) and is held on the handler so
    # the task cannot be garbage collected.
    if guild_handler._restore_task is None or guild_handler._restore_task.done():
        guild_handler._restore_task = asyncio.create_task(guild_handler.restore_pending_cleanups())
    # Find servers the bot is no longer in that still hold data (removed while
    # the bot was offline, or left over from an earlier removal): after startup,
    # then every few hours. Each gets a 48 hour wipe record (see
    # reconcile_departed_guilds).
    if guild_handler._reconcile_task is None or guild_handler._reconcile_task.done():
        guild_handler._reconcile_task = asyncio.create_task(guild_handler.reconcile_forever())