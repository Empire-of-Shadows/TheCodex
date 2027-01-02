"""storage_engine - collection registry + manager for TheCodex (bot-owned, NOT vendored).

This one file declares TheCodex's collections AND constructs the shared ``db_manager`` the
rest of the bot imports. It replaces the old ``define_collections`` + ``database_properties``
+ ``manager`` trio: the engine base builds the attribute-accessor map itself from the
registry, so every collection is reachable as ``db_manager.<registry_key>`` (and
``db_manager.<accessor>`` when a ``CollectionConfig`` sets an alias).

The 12 pre-migration hand-written properties were each named exactly their registry key, so
the auto-derived accessors reproduce them byte-for-byte - no ``accessor=`` alias is required
here. The other 15 collections become attribute-reachable by their registry key too.

ENGINE CONTRACT: the registry is a ``dict[str, CollectionConfig]`` passed as
``collection_configs=``. The dict key is the *registry key* passed to
``db_manager.get_collection_manager(key)`` and listed in ``bindings.WATCHED_COLLECTIONS``.

Import it as ``from storage.settings.collections import db_manager``.
Template: ``EmpireSystems/Settings/storage/collections_reference.py``.
"""

from __future__ import annotations

from pymongo import IndexModel

from storage.core.collection_config import CollectionConfig
from storage.database_manager import DatabaseManagerBase
from . import bindings


# ── TheCodex's collections (registry_key -> CollectionConfig) ───────────────────
COLLECTIONS: dict[str, CollectionConfig] = {
    # Daily collections
    # The question bank. Holds both the shared bank every guild draws from
    # (scope="global") and each guild's own private questions
    # (scope="guild" + guild_id). Selection always filters on scope, so a
    # guild's private questions can never surface in another server.
    'daily_wyr': CollectionConfig(
        name='WYR',
        database='Daily',
        connection='primary',
        indexes=[
            IndexModel([('created_at', -1)]),
            # The global branch of the selection filter. Narrows the scan
            # before the per-guild used_count sort, which no static index can
            # serve because its path contains the guild id.
            IndexModel([('scope', 1), ('format', 1), ('nsfw', 1)],
                       name='scope_format_nsfw'),
            # The guild-bank branch. Partial so it stays proportional to the
            # private questions rather than the whole bank.
            IndexModel([('guild_id', 1), ('format', 1), ('nsfw', 1)],
                       name='guildbank_format_nsfw',
                       partialFilterExpression={'scope': 'guild'}),
            # Duplicate detection on add / import / approve.
            IndexModel([('text_key', 1)], name='text_key_lookup'),
            # The int question number - separate from the ObjectId _id, unique,
            # and what the panel selects by and {question_num} renders. Partial
            # so a document without one cannot collide on a missing value.
            IndexModel([('id', 1)], name='question_number_unique', unique=True,
                       partialFilterExpression={'id': {'$type': 'int'}}),
            # Tag categories - the else-branch of _build_category_query.
            IndexModel([('tags', 1), ('nsfw', 1)], name='tag_nsfw'),
        ]
    ),

    # Atomic sequence counters. Currently one document,
    # {_id: "wyr_question_id", seq: int}, handing out Daily.WYR.id values - the
    # int question number shown to people. It is NOT the document _id, which is
    # an ObjectId assigned by Mongo and is what WYR_Mappings.question_id and
    # WYR_Votes.question_id store.
    'daily_counters': CollectionConfig(
        name='Counters',
        database='Daily',
        connection='primary',
        indexes=[]
    ),

    'daily_wyr_leaderboard': CollectionConfig(
        name='WYR_Leaderboard',
        database='Daily',
        connection='primary',
        indexes=[
            IndexModel([('user_id', 1), ('guild_id', 1)], unique=True, name='user_guild_unique'),
            IndexModel([('guild_id', 1), ('total_votes', -1)], name='guild_leaderboard'),
            IndexModel([('score', -1)]),
            IndexModel([('updated_at', -1)])
        ]
    ),

    'daily_wyr_mappings': CollectionConfig(
        name='WYR_Mappings',
        database='Daily',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1)]),
            IndexModel([('created_at', -1)]),
            # Every vote or results click on a post that outlived a restart
            # resolves its question through this lookup.
            IndexModel([('message_id', 1)], name='message_lookup'),
            IndexModel([('question_id', 1), ('guild_id', 1)],
                       name='question_guild_lookup'),
        ]
    ),

    # Per-user WYR votes - one document per (question, guild, user). Keeps the
    # unbounded per-voter data out of the shared question document.
    'daily_wyr_votes': CollectionConfig(
        name='WYR_Votes',
        database='Daily',
        connection='primary',
        indexes=[
            IndexModel([('question_id', 1), ('guild_id', 1), ('user_id', 1)],
                       unique=True, name='question_guild_user_unique'),
            IndexModel([('question_id', 1), ('guild_id', 1)], name='question_guild'),
            IndexModel([('created_at', -1)]),
        ]
    ),

    # Per-member WYR notification-role preferences - one document per
    # (guild, user). Remembers a "not interested" dismissal and when the
    # subscriber role was last advertised, so the in-line prompt cannot nag.
    'daily_wyr_notify_prefs': CollectionConfig(
        name='WYR_NotifyPrefs',
        database='Daily',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('user_id', 1)],
                       unique=True, name='guild_user_unique'),
            IndexModel([('updated_at', -1)]),
        ]
    ),

    # Member-submitted questions awaiting a moderator decision. Approving one
    # copies it into daily_wyr as a guild-scoped question; the submission
    # document stays as the record of who sent it and who decided.
    'daily_wyr_submissions': CollectionConfig(
        name='WYR_Submissions',
        database='Daily',
        connection='primary',
        indexes=[
            IndexModel([('submission_id', 1)], unique=True,
                       name='submission_id_unique'),
            # The review queue: oldest pending first.
            IndexModel([('guild_id', 1), ('status', 1), ('created_at', 1)],
                       name='guild_status_created'),
            # The per-user pending cap.
            IndexModel([('guild_id', 1), ('user_id', 1), ('status', 1)],
                       name='guild_user_status'),
            # Recovers the submission behind a review post whose view was
            # rebuilt after a restart and carries no submission id.
            IndexModel([('review_message_id', 1)], name='review_message_lookup',
                       partialFilterExpression={'review_message_id': {'$type': 'string'}}),
            IndexModel([('guild_id', 1), ('text_key', 1)], name='guild_text_key'),
            IndexModel([('created_at', -1)]),
        ]
    ),

    # What the daily question schedule decided for each guild's current local
    # day: one document per guild, {guild_id, local_date, outcome, reason,
    # timezone, recorded_at}. outcome is "sent", "skipped" or "no_content". It
    # is what stops a restart from re-running a day that was already settled
    # (a skipped first post, or a day with nothing to post). Only the current
    # local day is ever read, so a week-old record is garbage: the TTL on
    # recorded_at (a BSON date) clears records of servers that stopped posting.
    'daily_wyr_schedule': CollectionConfig(
        name='WYR_Schedule',
        database='Daily',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1)], unique=True, name='guild_id_unique'),
            IndexModel([('recorded_at', 1)], name='recorded_at_ttl',
                       expireAfterSeconds=604800),
        ]
    ),

    # Guide V2: single document per guild with full page tree
    'guide_content': CollectionConfig(
        name='Content',
        database='Guide',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1)], unique=True, name='guild_id_unique'),
            IndexModel([('updated_at', -1)], name='updated_at_desc'),
        ]
    ),

    # Open guide messages: one document per posted guide (message_id), holding who
    # it is for, that guide's Back history, and when it closes (expires_at, int
    # Unix seconds). Short-lived: the guide sweep deletes each one as it closes the
    # message, about 10 minutes after its owner last used it.
    'guide_sessions': CollectionConfig(
        name='Sessions',
        database='Guide',
        connection='primary',
        indexes=[
            IndexModel([('message_id', 1)], unique=True, name='message_id_unique'),
            # The sweep's "what has expired" scan.
            IndexModel([('expires_at', 1)], name='expires_at_asc'),
            IndexModel([('guild_id', 1)], name='guild_lookup'),
        ]
    ),

    # Info Board: one document per guild per board (board_id is "main" today;
    # the compound key leaves room for a second board without a storage redo).
    'board_content': CollectionConfig(
        name='Content',
        database='Board',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('board_id', 1)],
                       unique=True, name='guild_board_unique'),
            IndexModel([('updated_at', -1)], name='updated_at_desc'),
        ]
    ),

    # Prime Drops Collections
    'prime_drops': CollectionConfig(
        name='AmazonPrime',
        database='PrimeDrops',
        connection='primary',
        indexes=[
            IndexModel([('uid', 1)], unique=True, name='uid_unique'),
            IndexModel([('short_href', 1)], name='short_href_lookup'),
            IndexModel([('label', 'text'), ('description', 'text')], name='text_search')
        ]
    ),

    # Suggestions collections
    'suggestions_suggestions': CollectionConfig(
        name='Suggestions',
        database='Suggestions',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('status', 1)]),
            # Documents store the submitter under `user_id` (not `author_id`);
            # this indexes the "Mine only" filter and author-filtered searches
            # in /suggestions.
            IndexModel([('user_id', 1)]),
            IndexModel([('created_at', -1)]),
            # One server's suggestions, newest first: the admin panel's Update Status
            # dropdown pages through them (skip and limit), so a page is read off this
            # index however many suggestions the server holds.
            IndexModel([('guild_id', 1), ('created_at', -1)], name='guild_newest_first'),
            IndexModel([('guild_id', 1), ('suggestion_id', 1)], unique=True),
            # Full-text search over the suggestion body - powers the /suggestions
            # search box and the duplicate-suggestion check. Without a text index, $text
            # queries error and were being silently swallowed (returned nothing).
            IndexModel([('text', 'text')], name='suggestion_text_search'),
            # message_id lookup: lets the persistent vote view recover which
            # suggestion a button belongs to after a bot restart.
            IndexModel([('message_id', 1)], name='suggestion_message_lookup'),
        ]
    ),

    'suggestions_votes': CollectionConfig(
        name='Votes',
        database='Suggestions',
        connection='primary',
        indexes=[
            IndexModel([('suggestion_id', 1), ('user_id', 1)], unique=True),
            IndexModel([('suggestion_id', 1)]),
            IndexModel([('user_id', 1), ('created_at', -1)]),
            # A new vote stores `guild_id`; one cast before 2026-12-27 does not (its
            # suggestion names the server). When a suggestion's author erases it, the older
            # votes other members cast on it are given `guild_id`, so that server's wipe
            # still finds them.
            IndexModel([('guild_id', 1)], name='vote_guild_lookup', sparse=True),
        ]
    ),

    'suggestions_userstats': CollectionConfig(
        name='UserStats',
        database='Suggestions',
        connection='primary',
        indexes=[
            IndexModel([('user_id', 1)], unique=True, name='user_id_unique'),
            IndexModel([('last_activity', -1)], name='last_activity_desc')
        ]
    ),

    'suggestions_notification_queue': CollectionConfig(
        name='NotificationQueue',
        database='Suggestions',
        connection='primary',
        indexes=[
            IndexModel(
                [('sent', 1), ('created_at', 1)],
                name='pending_by_created_at',
                partialFilterExpression={'sent': False}
            ),
            IndexModel(
                [('user_id', 1), ('suggestion_id', 1), ('type', 1)],
                name='unique_pending_per_user_suggestion_type',
                unique=True,
                partialFilterExpression={'sent': False}
            ),
            IndexModel([('user_id', 1), ('suggestion_id', 1)], name='user_suggestion_lookup')
        ]
    ),

    # Updates and Drops collections
    'updates_monthly': CollectionConfig(
        name='StatsMonthly',
        database='Updates-Drops',
        connection='primary',
        indexes=[
            IndexModel([('_id.coll', 1), ('_id.year', -1), ('_id.month', -1)], name='by_coll_year_month_desc'),
            IndexModel([('_id.guild_id', 1), ('_id.coll', 1), ('_id.year', -1), ('_id.month', -1)], name='by_guild_coll_year_month'),
            IndexModel([('updated_at', -1)], name='updated_at_desc')
        ]
    ),

    'updates_weekly': CollectionConfig(
        name='StatsWeekly',
        database='Updates-Drops',
        connection='primary',
        indexes=[
            IndexModel([('_id.coll', 1), ('_id.year', -1), ('_id.week', -1)], name='by_coll_year_week_desc'),
            IndexModel([('_id.guild_id', 1), ('_id.coll', 1), ('_id.year', -1), ('_id.week', -1)], name='by_guild_coll_year_week'),
            IndexModel([('updated_at', -1)], name='updated_at_desc')
        ]
    ),

    'updates_totals': CollectionConfig(
        name='StatsTotals',
        database='Updates-Drops',
        connection='primary',
        indexes=[
            IndexModel([('_id.guild_id', 1)], name='by_guild_id'),
            IndexModel([('updated_at', -1)], name='updated_at_desc')
        ]
    ),

    # Bot status presets (single-guild admin tool)
    'bot_statuses': CollectionConfig(
        name='BotStatuses',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('preset_name', 1)], unique=True, name='preset_name_unique'),
            IndexModel([('updated_at', -1)], name='updated_at_desc'),
        ]
    ),

    # Boost Tracking collections
    'serverdata_boosts': CollectionConfig(
        name='Boosts',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('user_id', 1)]),
            IndexModel([('guild_id', 1)]),
            IndexModel([('boost_start', -1)]),
            IndexModel([('guild_id', 1), ('user_id', 1)], unique=True),
            IndexModel([('guild_id', 1), ('boost_start', -1)])
        ]
    ),

    'serverdata_boost_events': CollectionConfig(
        name='Boost_Events',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('timestamp', -1)]),
            IndexModel([('user_id', 1), ('timestamp', -1)]),
            IndexModel([('event_type', 1)]),
            IndexModel([('timestamp', -1)])
        ]
    ),

    # Guild Cache collections (channels, members, roles, analytics, events)
    'serverdata_guilds': CollectionConfig(
        name='Guilds',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('id', 1)], unique=True, name='id_unique'),
            IndexModel([('updated_at', -1)], name='updated_at_desc'),
        ]
    ),

    'serverdata_channels': CollectionConfig(
        name='Channels',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('id', 1)], unique=True, name='guild_channel_unique'),
            IndexModel([('guild_id', 1), ('type', 1)], name='guild_type'),
        ]
    ),

    'serverdata_members': CollectionConfig(
        name='Members',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('id', 1)], unique=True, name='guild_member_unique'),
            IndexModel([('guild_id', 1), ('bot', 1)], name='guild_bot'),
            # The daily sweep of departed members' rows (Features/NewMembers/tasks/
            # departed_member_cleanup.py): a server's newest refresh, and the rows a
            # long way behind it. The dashboard overview reads both the same way.
            IndexModel([('guild_id', 1), ('updated_at', -1)], name='guild_updated_desc'),
        ]
    ),

    'serverdata_roles': CollectionConfig(
        name='Roles',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('id', 1)], unique=True, name='guild_role_unique'),
            IndexModel([('guild_id', 1), ('position', 1)], name='guild_position'),
        ]
    ),

    'serverdata_analytics': CollectionConfig(
        name='Analytics',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('date', -1)], unique=True, name='guild_date_unique'),
            IndexModel([('date', -1)], name='date_desc'),
        ]
    ),

    # How often each command and component is used, per server per UTC day (the engine
    # ``storage.usage.UsageCounter``, fed by ``Features/usage_tracking.py``; read by the
    # dashboard for fleet staff and by the server overview's feature usage section). One
    # document per (guild_id, date): ``total`` plus ``commands`` / ``components`` /
    # ``features`` count maps. Never records who used anything.
    #
    # ``guild_id`` is a STRING. TTL: a day's document is removed 400 days after that day
    # (``expires_at``, set on insert).
    'usage_daily': CollectionConfig(
        name='UsageDaily',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('date', 1)], unique=True, name='usage_guild_date_uq'),
            IndexModel([('date', 1)], name='usage_date_idx'),
            IndexModel([('expires_at', 1)], name='usage_ttl', expireAfterSeconds=0),
        ]
    ),

    # The bot's own list of the servers it is in (the engine ``storage.usage.GuildDirectory``,
    # kept by ``Features/usage_tracking.py``): name, icon hash, member count, present/left.
    # Lets the dashboard show the server and member totals without asking Discord.
    'guild_directory': CollectionConfig(
        name='GuildDirectory',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1)], unique=True, name='guild_directory_guild_id_uq'),
            IndexModel([('present', 1)], name='guild_directory_present_idx'),
        ]
    ),

    'serverdata_events': CollectionConfig(
        name='Events',
        database='ServerData',
        connection='primary',
        indexes=[
            # SnapshotEventLog keys events off the stamped created_at datetime.
            IndexModel([('guild_id', 1), ('created_at', -1)], name='guild_created_desc'),
            # One member's join and leave records, for their export and erasure (role and
            # channel records name no member, so they are not in this index).
            IndexModel([('data.user_id', 1)], name='event_member_lookup', sparse=True),
            # Auto-expire events after 30 days (replaces the old manual event pruning).
            IndexModel([('created_at', 1)], name='created_at_ttl', expireAfterSeconds=2592000),
        ]
    ),

    # Whitelist collections
    'serverdata_whitelist': CollectionConfig(
        name='Whitelist',
        database='ServerData',
        connection='primary',
        indexes=[
            # Unique whitelist entry per guild and user
            IndexModel([('guild_id', 1), ('user_id', 1)], unique=True, name='guild_user_unique'),
            # Lookup by guild for listing
            IndexModel([('guild_id', 1), ('added_at', -1)], name='guild_added_at'),
            # Lookup by user ID for quick checks
            IndexModel([('user_id', 1)], name='user_id_lookup'),
            # Lookup by username (case-sensitive) for resolution
            IndexModel([('guild_id', 1), ('username', 1)], name='guild_username_lookup'),
            # Find active whitelisted users
            IndexModel([('guild_id', 1), ('is_active', 1)], name='guild_active'),
            # Track by who added them
            IndexModel([('added_by', 1), ('added_at', -1)], name='added_by_time')
        ]
    ),

    # The new-account DM limit: one document per (guild, user) counting the
    # "your account is too new" DMs sent in the current hour, and the 24 hour
    # block that follows. Kept in Mongo so a restart does not hand a rejoin-loop
    # account a fresh allowance. expire_at (a BSON date, expireAfterSeconds=0) is
    # the moment the document stops carrying any limit; reads still check the
    # window and block times themselves, because TTL deletion lags.
    'serverdata_dm_limits': CollectionConfig(
        name='DmRateLimits',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('user_id', 1)], unique=True,
                       name='guild_user_unique'),
            IndexModel([('expire_at', 1)], name='expire_at_ttl', expireAfterSeconds=0),
        ]
    ),

    # Guild Configuration collection for multi-guild support
    'settings_guild_config': CollectionConfig(
        name='GuildConfig',
        database='Settings',
        connection='primary',
        indexes=[
            # Unique guild_id - one config per guild
            IndexModel([('guild_id', 1)], unique=True, name='guild_id_unique'),
            # Updated timestamp for tracking changes
            IndexModel([('updated_at', -1)], name='updated_at_desc')
        ],
        # The setup-gate listener (admin/settings/setup_gatekeeper.py) reads the changed
        # server from fullDocument.guild_id.
        watch_full_document=True,
    ),

    # Audit Log - admin setting mutations (1 year TTL on created_at)
    'settings_audit_log': CollectionConfig(
        name='AuditLog',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('created_at', -1)], name='guild_created_desc'),
            IndexModel([('created_at', 1)], name='created_at_ttl',
                       expireAfterSeconds=31536000),
        ]
    ),

    # Who may edit an embed they just made with /embed create, for one hour:
    # one document per posted embed (message_id), {guild_id, user_id,
    # expires_at (int Unix seconds, what the code reads), expire_at (BSON date,
    # what the TTL index reads)}. Stored so a restart does not take the right
    # away early. The /embed edit check compares expires_at itself; TTL is only
    # the garbage collector.
    'embed_edit_rights': CollectionConfig(
        name='EmbedEditRights',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('message_id', 1)], unique=True, name='message_id_unique'),
            IndexModel([('guild_id', 1)], name='guild_lookup'),
            IndexModel([('expire_at', 1)], name='expire_at_ttl', expireAfterSeconds=0),
        ]
    ),

    # A member's unposted embed from the /embed builder: one document per
    # (guild, user, slot), slot being "new" or the id of the message being
    # edited, {channel_id, data (the member's own text, image links, fields),
    # ui, rev, touched_at, expires_at (int Unix seconds, what the code reads),
    # expire_at (BSON date, what the TTL index reads)}. Kept 24 hours after the
    # member's last change so a restart or a lost builder message does not
    # throw the work away. Reads compare expires_at themselves; TTL is only the
    # garbage collector. Holds member-written text, so it is in the server wipe
    # and the privacy export and erase.
    'embed_drafts': CollectionConfig(
        name='EmbedDrafts',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('user_id', 1), ('slot', 1)], unique=True,
                       name='guild_user_slot_unique'),
            IndexModel([('user_id', 1)], name='user_lookup'),
            IndexModel([('expire_at', 1)], name='expire_at_ttl', expireAfterSeconds=0),
        ]
    ),

    # Gamertags members saved (Features/Gamertags, 2027-01-01): one document per member and
    # server, {guild_id, user_id, tags: {<platform>: {value, share, people, updated_at}},
    # created_at, updated_at, left_at}, times in Unix seconds. `people` are ids of other
    # members. In the server wipe and the privacy export and erase; a departed member's goes
    # 30 days after they left (Features/Gamertags/departed.py), so there is no TTL.
    'gamertags': CollectionConfig(
        name='Gamertags',
        database='ServerData',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1), ('user_id', 1)], unique=True, name='guild_user_unique'),
            IndexModel([('user_id', 1)], name='user_lookup'),
        ]
    ),

    # Servers the bot was removed from, waiting out the 24 hour grace window
    # before their data is wiped: one document per guild, {guild_id, guild_name,
    # removed_at, due_at (BSON dates)}. Stored so a restart neither forgets a
    # wipe (data kept forever) nor loses the rejoin cancel. Deliberately NO TTL:
    # this document is the promise to delete a departed server's data, and
    # letting it expire would silently break that promise. It is deleted when
    # the wipe finishes or the bot rejoins.
    'settings_pending_guild_wipes': CollectionConfig(
        name='PendingGuildWipes',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1)], unique=True, name='guild_id_unique'),
            IndexModel([('due_at', 1)], name='due_at_asc'),
        ]
    ),

    # Per-user data-collection opt-out: one document per person, holding the
    # account-wide switches (`features`) and the ones set for a single server
    # (`guilds.<guild id>`), each a feature flag map plus the `all` master
    # switch. A reader acting in a server must honour both maps. A missing
    # document (or a missing key) means the member has not opted out of
    # anything, so every read path can treat absence as consent.
    # Forward-only - opting out stops future collection and never deletes what
    # was already stored.
    'settings_user_privacy': CollectionConfig(
        name='UserPrivacy',
        database='Settings',
        connection='primary',
        indexes=[
            # One privacy document per person. Every read is a point lookup on
            # this key, and the uniqueness is what keeps two half-written
            # documents from disagreeing about the same member.
            IndexModel([('user_id', 1)], unique=True, name='user_id_unique'),
        ]
    ),

    # Color Set collections
    'color_color_sets': CollectionConfig(
        name='ColorSets',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1)]),
            IndexModel([('guild_id', 1), ('name', 1)], unique=True, name='guild_name_unique'),
            IndexModel([('created_at', -1)]),
        ]
    ),

    # Which avatar and banner the bot last gave ITSELF (Features/profile_art.py):
    # one document per application, {application_id, set, avatar, banner (content
    # hashes), format, applied_at}. Stored so a restart does not upload the same
    # profile pictures again (Discord allows only a few changes an hour). Holds
    # nothing about a server or a member, so it is in no wipe or privacy path.
    'settings_profile_art': CollectionConfig(
        name='ProfileArt',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('application_id', 1)], unique=True, name='application_id_unique'),
        ]
    ),

    # First votes still to be reported to TheHost for House Points (the IPC outbox,
    # ipc/settings/bindings.build_outbox_store). `params` names a server and a member, so
    # the member's erasure and the server wipe remove its requests. NO TTL: a request
    # leaves when it is answered or past the outbox's 30-day limit.
    'ipc_outbox': CollectionConfig(
        name='IpcOutbox',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('next_attempt_at', 1)], name='next_attempt_at'),
        ]
    ),

    # Open permission incidents (the storage engine's PermissionIncidents,
    # storage/settings/incidents.py): one document per server and feature that stopped
    # working for a missing Discord permission, {_id "<guild_id>:<feature>", guild_id
    # (STRING), feature, missing, where, text, server_scope, first_seen, last_seen,
    # count (integer Unix seconds)}. The Info Board and Guide role buttons keep one per
    # role (the manifest's per_target, 2026-12-21): _id "<guild_id>:<feature>:<role_id>"
    # plus a target field; no index change. The admin panel shows a feature's open incident on
    # its page and closes it when the permission is back. Server-scoped: a departed
    # server's incidents belong in the wipe (delete_many by string guild_id).
    'permission_incidents': CollectionConfig(
        name='PermissionIncidents',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1)], name='guild_id_1'),
        ]
    ),

    'color_color_set_assignments': CollectionConfig(
        name='ColorSetAssignments',
        database='Settings',
        connection='primary',
        indexes=[
            IndexModel([('guild_id', 1)]),
            IndexModel([('guild_id', 1), ('color_set_id', 1)]),
            IndexModel([('guild_id', 1), ('target_type', 1), ('target_id', 1)]),
            IndexModel(
                [('guild_id', 1), ('color_set_id', 1), ('target_type', 1), ('target_id', 1)],
                unique=True, name='unique_assignment'
            ),
        ]
    ),
}


# ── The shared manager (constructed from bindings + the registry above) ──────────
# Instantiated at module import - the same ordering the pre-migration
# ``db_manager = DatabaseManager()`` relied on. The base builds its accessor map from
# COLLECTIONS; no concrete subclass is needed.
db_manager = DatabaseManagerBase(
    primary_uri=bindings.MONGO_URIS["primary"],
    cache=bindings.build_cache(),
    watched_collections=bindings.WATCHED_COLLECTIONS,
    collection_configs=COLLECTIONS,
)
