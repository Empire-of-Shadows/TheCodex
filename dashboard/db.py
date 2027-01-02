"""MongoDB clients for the dashboard service.

Two clients: ``_client`` (MONGO_URI) holds Codex's own data (Guide, Settings, Daily,
Suggestions, ServerData); ``_shared_client`` (SHARED_SESSIONS_URI) holds the shared
cross-bot session store (WebSessions.SharedSessions + WebSessions.OAuthStates), kept on
its own client so the SSO store can live on a separate Mongo. SHARED_SESSIONS_URI is
required and has no fallback - see the note in ``config.py`` for why inheriting MONGO_URI
was the wrong default here.
"""

from pymongo import AsyncMongoClient

from dashboard.config import MONGO_URI, SHARED_SESSIONS_URI

_client: AsyncMongoClient | None = None
_shared_client: AsyncMongoClient | None = None


async def connect():
    global _client, _shared_client
    if not MONGO_URI:
        raise RuntimeError("MONGO_URI environment variable is required")
    _client = AsyncMongoClient(MONGO_URI)
    await _client.admin.command("ping")
    # Dedicated client for the shared cross-bot session store. Its URI is validated at
    # import time in config.py, so it is always explicitly set by the time we get here.
    _shared_client = AsyncMongoClient(SHARED_SESSIONS_URI)
    await _shared_client.admin.command("ping")


async def close():
    global _client, _shared_client
    if _client:
        await _client.close()
        _client = None
    if _shared_client:
        await _shared_client.close()
        _shared_client = None


def _get_client() -> AsyncMongoClient:
    if _client is None:
        raise RuntimeError("Database not connected - call connect() first")
    return _client


def _get_shared_client() -> AsyncMongoClient:
    if _shared_client is None:
        raise RuntimeError("Database not connected - call connect() first")
    return _shared_client


# Collection accessors matching define_collections.py mappings

def guide_content():
    """Guide.Content - one document per guild: the published guide (`guide_data`), its draft,
    the recalled copy and the publishing record. Written only through `storage.publishing`
    (fields: storage/settings/publishing.py)."""
    return _get_client()["Guide"]["Content"]


def guide_sessions():
    """Guide.Sessions - one document per open guide message (`message_id`), holding who the
    guide is for (`owner_id`), its `guild_id` (strings) and that member's Back history.

    Personal data: the privacy export lists it and an erasure deletes it. Short-lived: the
    bot deletes it when it closes the guide, about 10 minutes after the last use. A guide
    whose session is gone turns into the "Guide closed" card on its next click.
    """
    return _get_client()["Guide"]["Sessions"]


def board_content():
    """Board.Content - one document per guild per board (board_id is "main" today)."""
    return _get_client()["Board"]["Content"]


def guild_config():
    """Settings.GuildConfig - per-guild configuration."""
    return _get_client()["Settings"]["GuildConfig"]


def audit_log():
    """Settings.AuditLog - admin setting mutation audit trail."""
    return _get_client()["Settings"]["AuditLog"]


def user_privacy():
    """Settings.UserPrivacy - per-user data-collection opt-out, one document per user.

    Bot-side registry key `settings_user_privacy`. Keyed by `user_id` (string, unique
    index declared bot side); `features` holds the five opt-out booleans that apply in
    every server, `guilds.<guild id>` the same five for that server only. A missing
    document means every toggle is off, so the absence of a document is a valid state
    and must never be treated as an error.
    """
    return _get_client()["Settings"]["UserPrivacy"]


def embed_edit_rights():
    """Settings.EmbedEditRights - the one-hour `/embed edit` right of an embed's maker.

    One document per posted embed (`message_id`), carrying `guild_id` and the
    maker's `user_id` (strings). Personal data: the privacy export lists it and an
    erasure deletes it. Expires on its own (TTL on `expire_at`).
    """
    return _get_client()["Settings"]["EmbedEditRights"]


def ipc_outbox():
    """Settings.IpcOutbox - votes the bot has still to report to TheHost for House Points.
    Written by the bot only; read for the export and cleaned by a member's erasure."""
    return _get_client()["Settings"]["IpcOutbox"]


def embed_drafts():
    """Settings.EmbedDrafts - a member's unposted embed from the embed builder.

    One document per (`guild_id`, `user_id`, `slot`), strings; `slot` is "new" or the
    id of the message being edited. Holds text the member wrote (`data`), so the
    privacy export lists the whole document and an erasure deletes it. Kept 24 hours
    after the member's last change (TTL on `expire_at`).
    """
    return _get_client()["Settings"]["EmbedDrafts"]


def gamertags():
    """ServerData.Gamertags - a member's saved gamertags, one document per (`guild_id`,
    `user_id`), strings. Each tag holds the ids of the members it is shared with, so an
    erasure also takes the member out of other members' lists. Read for the privacy page
    only: no admin page shows a gamertag or a count of them."""
    return _get_client()["ServerData"]["Gamertags"]


def shared_sessions():
    """WebSessions.SharedSessions - cross-subdomain OAuth session storage (shared client)."""
    return _get_shared_client()["WebSessions"]["SharedSessions"]


def oauth_states():
    """WebSessions.OAuthStates - short-lived OAuth state for CSRF protection (shared client).

    TTL-indexed on `created_at` (10 minutes).
    """
    return _get_shared_client()["WebSessions"]["OAuthStates"]


def staff_registry():
    """WebSessions.Staff - the fleet staff registry (one document per staff member).

    Shared by every dashboard and written only by the main site's owner-only staff page;
    this dashboard only reads it, through ``_engine/auth/staff.py``. ``user_id`` is a STRING.
    """
    return _get_shared_client()["WebSessions"]["Staff"]


def wyr_leaderboard():
    """Daily.WYR_Leaderboard - WYR voting stats per user."""
    return _get_client()["Daily"]["WYR_Leaderboard"]


def daily_wyr():
    """Daily.WYR - the question bank (shared `scope: global` + per-guild `scope: guild`)."""
    return _get_client()["Daily"]["WYR"]


def daily_wyr_votes():
    """Daily.WYR_Votes - one document per (question, guild, user). `created_at` on insert."""
    return _get_client()["Daily"]["WYR_Votes"]


def daily_wyr_mappings():
    """Daily.WYR_Mappings - what was posted where: message_id / question_id / channel_id."""
    return _get_client()["Daily"]["WYR_Mappings"]


def daily_wyr_submissions():
    """Daily.WYR_Submissions - member-submitted questions awaiting a moderator decision."""
    return _get_client()["Daily"]["WYR_Submissions"]


def daily_wyr_notify_prefs():
    """Daily.WYR_NotifyPrefs - per-member WYR notification preferences, one per (guild, user)."""
    return _get_client()["Daily"]["WYR_NotifyPrefs"]


def suggestions_suggestions():
    """Suggestions.Suggestions - user-submitted suggestions."""
    return _get_client()["Suggestions"]["Suggestions"]


def suggestions_votes():
    """Suggestions.Votes - one document per (suggestion, user).

    A vote cast since 2026-12-27 stores `guild_id` (string); an older one does not, so a
    guild-scoped vote figure still joins through `suggestion_id`. When a suggestion's
    author erases it, the older votes other members cast on it are given `guild_id` too,
    which is then the only thing tying them to their server.
    """
    return _get_client()["Suggestions"]["Votes"]


def suggestions_userstats():
    """Suggestions.UserStats - aggregated suggestion user stats."""
    return _get_client()["Suggestions"]["UserStats"]


def suggestions_notification_queue():
    """Suggestions.NotificationQueue - queued suggestion DMs.

    Carries NO guild_id, exactly like Suggestions.Votes - the guild only exists on
    the suggestion document, so guild scoping has to join through `suggestion_id`.
    """
    return _get_client()["Suggestions"]["NotificationQueue"]


def serverdata_boosts():
    """ServerData.Boosts - active boost records."""
    return _get_client()["ServerData"]["Boosts"]


def usage_daily():
    """ServerData.UsageDaily - per server per UTC day, how often each command and button was
    used, with no record of who (``guild_id`` is a STRING). Written by the bot
    (``Features/usage_tracking.py``); read here for staff holding ``codex.stats``
    (``services/staff.py``) and, for one server at a time, by the server overview's
    feature usage section (``services/overview.py`` ``build_feature_usage``, since
    2026-12-24)."""
    return _get_client()["ServerData"]["UsageDaily"]


def guild_directory():
    """ServerData.GuildDirectory - one document per server the bot is or was in: name, icon
    hash, member count, present (``guild_id`` is a STRING). Written by the bot
    (``Features/usage_tracking.py``); read here only for the staff dashboard
    (``services/staff.py``)."""
    return _get_client()["ServerData"]["GuildDirectory"]


def serverdata_boost_events():
    """ServerData.Boost_Events - the boost start/stop event history per (guild, user)."""
    return _get_client()["ServerData"]["Boost_Events"]


def serverdata_events():
    """ServerData.Events - the 30-day trail of what changed in a guild.

    Written by the listeners in Features/NewMembers/joining.py through the engine
    SnapshotEventLog. Rows expire on their own: the collection carries a TTL index
    on `created_at`, so nothing here needs pruning and no query needs a lower
    bound to avoid ancient data.

    Member joins and departures are recorded by user id (`data.user_id`, a string) and
    ARE personal data: the writer skips members who turned off the member snapshot, the
    privacy export lists them and an erasure deletes them.
    Role and channel rows are structural and carry no user id.
    """
    return _get_client()["ServerData"]["Events"]


def serverdata_guilds():
    """ServerData.Guilds - the guild snapshot root doc, keyed by `id` (string)."""
    return _get_client()["ServerData"]["Guilds"]


def serverdata_channels():
    """ServerData.Channels - per-channel snapshot rows, keyed by (guild_id, id)."""
    return _get_client()["ServerData"]["Channels"]


def serverdata_members():
    """ServerData.Members - per-member snapshot rows, keyed by (guild_id, id)."""
    return _get_client()["ServerData"]["Members"]


def serverdata_roles():
    """ServerData.Roles - per-role snapshot rows, keyed by (guild_id, id)."""
    return _get_client()["ServerData"]["Roles"]


def serverdata_whitelist():
    """ServerData.Whitelist - new-member whitelist entries (soft-deleted via is_active)."""
    return _get_client()["ServerData"]["Whitelist"]


def serverdata_dm_limits():
    """ServerData.DmRateLimits - the new-account DM limit, one document per (guild_id, user_id).

    How many "your account is too new" DMs the bot sent that account in that
    server this hour, and any 24 hour block. Personal data: the privacy export
    lists it and an erasure deletes it. Expires on its own (TTL on `expire_at`).
    """
    return _get_client()["ServerData"]["DmRateLimits"]


def color_sets():
    """Settings.ColorSets - named embed colour palettes, per guild."""
    return _get_client()["Settings"]["ColorSets"]


def color_set_assignments():
    """Settings.ColorSetAssignments - which tier/role a colour set is granted to."""
    return _get_client()["Settings"]["ColorSetAssignments"]


def permission_incidents():
    """Settings.PermissionIncidents - the bot's open runtime permission failures, one
    record per server and manifest feature (``guild_id`` is a STRING). Written and cleared
    by the bot (the vendored ``storage.permissions.guard``); read here, for the overview
    and the settings pages, by the engine's ``GET /guilds/{id}/permission-incidents``,
    which takes this raw collection and reads it through ``find`` only, at most
    ``INCIDENTS_READ_LIMIT`` (100) records (it never writes). The dashboard writes
    in two places, never failing the save before it: the settings save's clear
    (``routers/settings.py`` ``update_settings``, 2026-12-21), which hands this accessor to
    the dashboard engine's ``clear_incidents_after_save`` (a changed role setting or a switch
    saved off closes the features the manifest names), and the builder's
    (``routers/builder.py``), which closes the records of role buttons the board, or the
    published guide, no longer has. Registry:
    storage/settings/collections.py ``permission_incidents``."""
    return _get_client()["Settings"]["PermissionIncidents"]


def updates_monthly():
    """Updates-Drops.StatsMonthly - drop counts pre-bucketed into a compound _id."""
    return _get_client()["Updates-Drops"]["StatsMonthly"]


def updates_totals():
    """Updates-Drops.StatsTotals - all-time drop counts per (guild_id, coll)."""
    return _get_client()["Updates-Drops"]["StatsTotals"]