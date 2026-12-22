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
    """Guide.Content - one document per guild with full page tree."""
    return _get_client()["Guide"]["Content"]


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
    index declared bot side); `features` holds the five opt-out booleans. A missing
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


def embed_drafts():
    """Settings.EmbedDrafts - a member's unposted embed from the embed builder.

    One document per (`guild_id`, `user_id`, `slot`), strings; `slot` is "new" or the
    id of the message being edited. Holds text the member wrote (`data`), so the
    privacy export lists the whole document and an erasure deletes it. Kept 24 hours
    after the member's last change (TTL on `expire_at`).
    """
    return _get_client()["Settings"]["EmbedDrafts"]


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

    Carries NO guild_id - the guild is only on the suggestion document, so any
    guild-scoped vote figure has to join through `suggestion_id`.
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


def serverdata_feature_usage():
    """ServerData.FeatureUsage - per-guild, per-day feature usage counters.

    Written by Features/trackers/usage/usage_tracker.py. Aggregate only: no user
    id is stored, by design, so nothing here is personal data.
    """
    return _get_client()["ServerData"]["FeatureUsage"]


def usage_daily():
    """ServerData.UsageDaily - per server per UTC day, how often each command and button was
    used, with no record of who (``guild_id`` is a STRING). Written by the bot
    (``Features/usage_tracking.py``); read here only for staff holding ``codex.stats``
    (``services/staff.py``)."""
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

    Member joins and departures are recorded by user id and ARE personal data,
    which is why the writer skips members who turned off the member snapshot.
    Role and channel rows are structural and carry no user id.
    """
    return _get_client()["ServerData"]["Events"]


def serverdata_guilds():
    """ServerData.Guilds - the guild snapshot root doc, keyed by `id` (string)."""
    return _get_client()["ServerData"]["Guilds"]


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
    ``INCIDENTS_READ_LIMIT`` (100) records (it never writes). The dashboard's one write is
    ``clear_permission_incident`` below. Registry: storage/settings/collections.py
    ``permission_incidents``."""
    return _get_client()["Settings"]["PermissionIncidents"]


async def clear_permission_incident(guild_id, feature: str) -> None:
    """Delete one server's open incident for one manifest feature: ONE ``delete_one`` by
    its ``_id`` (``"<guild_id>:<feature>"``, the engine's ``incident_id``). The dashboard's
    only incident write (2026-12-21, as on TheHost's dashboard): a settings save that
    changes the role an incident was about (``routers/settings.py``
    ``_clear_changed_role_incidents``), since the role that failed is no longer
    configured. Raises on a database error; the caller logs it and never fails the save
    over it.

    A feature that keeps one incident per role (the manifest's ``per_target``: the Info
    Board and Guide role buttons, 2026-12-21) has a record per role, ``_id``
    ``"<guild_id>:<feature>:<role_id>"``, so closing the feature (Guide Enabled saved
    off) is ONE ``delete_many`` of every record of that feature in that server."""
    from storage.settings.permissions import MANIFEST

    if MANIFEST.is_per_target(feature):
        await permission_incidents().delete_many({"guild_id": str(guild_id), "feature": feature})
        return
    await permission_incidents().delete_one({"_id": f"{guild_id}:{feature}"})


def updates_monthly():
    """Updates-Drops.StatsMonthly - drop counts pre-bucketed into a compound _id."""
    return _get_client()["Updates-Drops"]["StatsMonthly"]


def updates_totals():
    """Updates-Drops.StatsTotals - all-time drop counts per (guild_id, coll)."""
    return _get_client()["Updates-Drops"]["StatsTotals"]