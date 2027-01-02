"""Guild overview aggregation for the admin home.

One round trip that answers "is this server's Codex actually doing anything, and
what did it do lately". Every section here is built independently so the router
can gather them with ``return_exceptions=True`` and null out whatever failed -
one slow or broken collection must never blank the whole page.

Read-only, by design. Nothing in this module writes, and nothing creates an
index; the queries below ride indexes that already exist
(``storage/settings/collections.py``).

Data sources, and the writers that fill them:

  - ``Daily.WYR``             question bank; per-guild usage under
                              ``guilds.<gid>.{used_count,last_posted,vote_counts}``
                              (``Features/daily/WYR.py`` increment_used_count / record_vote)
  - ``Daily.WYR_Votes``       one doc per (question, guild, user), ``created_at`` on insert
  - ``Daily.WYR_Mappings``    what was posted where (message/channel/question/created_at)
  - ``Daily.WYR_Submissions`` member submissions and their review outcome
  - ``Suggestions.*``         suggestions + votes (Votes has NO guild_id - join on
                              ``suggestion_id``, mirroring
                              ``SuggestionDatabaseManager.get_vote_totals``)
  - ``ServerData.*``          guild/member/role snapshots, whitelist, boosts
  - ``Updates-Drops.*``       drop counts, already bucketed by (guild, coll, year, month)

Two collections are deliberately NOT read: ``ServerData.Analytics`` and
``ServerData.Events`` have no writer in this bot, so anything sourced from them
would be a permanent zero dressed up as a measurement.

Every stored snowflake is a STRING (migrations m4-m10). Querying with an int
matches nothing, silently.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import pytz

from dashboard import db
from dashboard._engine.discord_cache import discord_cache
from dashboard.services import staff
from Features.Board.board_record import OLD_MESSAGES, last_saved, stored_from_doc
from storage.log import get_logger
from storage.settings.embed_rules import TIERS, resolve_embed, tiers_with_roles
from storage.settings.layout import LAYOUT, NO_GREETING_MESSAGE, label, part_label, readout
from storage.settings.wyr_rules import (
    BLOCKED_CATEGORY,
    BLOCKED_CHANNEL,
    BLOCKED_EMPTY,
    BLOCKED_TYPE,
    daily_query,
    posted_formats,
    read_daily_bank,
)
from storage.usage import split_feature_key
from storage.publishing import PublishSpec, State, item_from_doc
from storage.settings.publishing import BOARD, GREETING, GUIDE, board_key

logger = get_logger("dashboard.services.overview")

# How far back the trend / recent-activity windows look.
TREND_DAYS = 30
#: Months in the members and drops series.
MONTHS_BACK = 6
#: Newest pending suggestions surfaced on the overview.
PENDING_SUGGESTIONS_LIMIT = 5
#: Seconds the overview waits for Discord before it uses what the bot stored. The engine's own
#: waits (a slow answer, a rate limit) are longer than this page may take.
_DISCORD_WAIT = 3.0
#: What the Guide reads while none is published: members then get no guide (2026-12-30).
NO_GUIDE = "No guide is published"
#: Asks of Discord the overview stopped waiting for, held so each can finish and fill the
#: engine's cache: a cancelled ask would keep nothing, and every later load would wait again.
_slow_asks: set[asyncio.Future] = set()


def _ask_ended(ask: asyncio.Future) -> None:
    _slow_asks.discard(ask)
    if not ask.cancelled() and ask.exception() is not None:
        logger.warning("A late answer about a WYR channel failed: %s",
                       type(ask.exception()).__name__)

#: What the strip says when the daily post would find no question, by the rule's own reason
#: (``storage/settings/wyr_rules.py``). The panel's View Status says the same.
NOTHING_TO_POST: dict[str, str] = {
    BLOCKED_EMPTY: "No questions in the bank yet",
    BLOCKED_TYPE: "No questions of a type this server posts",
    BLOCKED_CATEGORY: "No questions of the category this server posts",
    BLOCKED_CHANNEL: f"NSFW questions need an age-restricted {label('wyr_settings/wyr_channel')}",
}

#: Drop tracker categories, in the order the panel declares them
#: (``admin/actions/drops_actions.py`` TRACKER_CATEGORIES). The order is part of
#: the contract: the chart colours a category by its index, so reordering here
#: moves colours between renders.
DROP_CATEGORIES: tuple[str, ...] = ("Updates", "Free", "Prime")

#: A member row this much older than the newest one in the guild was not in the
#: last snapshot, which means the member is gone. The snapshot writes all rows
#: in one bulk pass (chunked at 1000), so the spread within a single refresh is
#: seconds; an hour is a generous safety margin.
_MEMBER_STALE_AFTER = timedelta(hours=1)


# ── Small shared helpers ─────────────────────────────────────────────────────


def _iso(value: Any) -> str | None:
    """Datetime -> ISO-8601 string. Naive values are read as UTC (that is how
    every writer in this bot stores them). Anything else becomes None."""
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _as_utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _guild_tz(timezone_name: Any) -> Any:
    """The guild's configured timezone, falling back to UTC on a bad value."""
    try:
        return pytz.timezone(str(timezone_name))
    except Exception:
        logger.debug("Unknown timezone %r on a guild config; using UTC", timezone_name)
        return pytz.UTC


def _localize(tz: Any, naive: datetime) -> datetime:
    """Attach ``tz`` to a naive local wall-clock time (pytz needs localize())."""
    localize = getattr(tz, "localize", None)
    if callable(localize):
        return localize(naive)
    return naive.replace(tzinfo=tz)


def _day_keys(days: int, *, end: Any = None) -> list[str]:
    """The last ``days`` YYYY-MM-DD keys in UTC, oldest first, ending today."""
    end_day = end or datetime.now(timezone.utc).date()
    start = end_day - timedelta(days=days - 1)
    return [(start + timedelta(days=i)).isoformat() for i in range(days)]


def fill_trend(counts: dict[str, int], days: int = TREND_DAYS) -> list[dict]:
    """Turn a sparse {YYYY-MM-DD: votes} map into a dense ``TrendPoint[]``.

    Zero-vote days are emitted, not skipped. A chart drawn from only the days
    that had votes reports a cadence the server never had.
    """
    return [{"date": key, "votes": int(counts.get(key, 0))} for key in _day_keys(days)]


def _month_keys(months: int) -> list[str]:
    """The last ``months`` YYYY-MM keys in UTC, oldest first, ending this month."""
    now = datetime.now(timezone.utc)
    year, month = now.year, now.month
    keys: list[str] = []
    for _ in range(months):
        keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    keys.reverse()
    return keys


def _window_start(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


async def _daily_counts(collection, match: dict, date_field: str) -> dict[str, int]:
    """{YYYY-MM-DD: count} for one collection over an already-bounded match."""
    pipeline = [
        {"$match": match},
        {"$group": {
            "_id": {"$dateToString": {
                "format": "%Y-%m-%d", "date": f"${date_field}", "timezone": "UTC",
            }},
            "count": {"$sum": 1},
        }},
    ]
    cursor = await collection.aggregate(pipeline)
    return {doc["_id"]: doc["count"] async for doc in cursor if doc.get("_id")}


def consecutive_day_streak(day_keys: set[str]) -> int:
    """Length of the run of consecutive days ending today or yesterday.

    Yesterday counts as the anchor so a member who has not voted yet today does
    not watch their streak read zero until they do. Returns 0 when the most
    recent day is older than that.
    """
    if not day_keys:
        return 0
    today = datetime.now(timezone.utc).date()
    anchor = None
    for candidate in (today, today - timedelta(days=1)):
        if candidate.isoformat() in day_keys:
            anchor = candidate
            break
    if anchor is None:
        return 0
    streak = 0
    cursor = anchor
    while cursor.isoformat() in day_keys:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


# ── WYR ──────────────────────────────────────────────────────────────────────


async def _wyr_today(gid: str, wyr_cfg: dict) -> dict | None:
    """The question posted today in this guild, in the guild's own timezone.

    "Today" is the guild's local day because that is the day its schedule runs
    on - a UTC day boundary would call a 6pm Chicago post "yesterday" for six
    hours every morning.
    """
    tz = _guild_tz(wyr_cfg.get("timezone", "America/Chicago"))
    now_local = datetime.now(tz)
    day_start = _localize(tz, datetime(now_local.year, now_local.month, now_local.day))
    day_start_utc = day_start.astimezone(timezone.utc)

    mapping = await db.daily_wyr_mappings().find_one(
        {"guild_id": gid, "created_at": {"$gte": day_start_utc}},
        sort=[("created_at", -1)],
    )
    if not mapping:
        return None

    question_ref = mapping.get("question_id")
    question = None
    if question_ref is not None:
        question = await db.daily_wyr().find_one({"_id": question_ref})

    guild_block = ((question or {}).get("guilds") or {}).get(gid) or {}
    vote_counts = guild_block.get("vote_counts") or {}
    votes = sum(int(v) for v in vote_counts.values() if isinstance(v, (int, float)))

    # WYR_Votes is unique on (question_id, guild_id, user_id), so the document
    # count IS the distinct voter count - no $group needed.
    voters = 0
    if question_ref is not None:
        voters = await db.daily_wyr_votes().count_documents(
            {"question_id": question_ref, "guild_id": gid}
        )

    return {
        # The int question number people see, NOT the ObjectId.
        "question_id": (question or {}).get("id"),
        "text": (question or {}).get("original") or "",
        "format": (question or {}).get("format") or "wyr",
        "votes": votes,
        "voters": voters,
        "posted_at": _iso(mapping.get("created_at")),
        # The post itself. A thread opened from a message shares that message's
        # id, but thread creation can fail while the post succeeds (WYR.py
        # catches exactly that), so a "thread id" derived this way would be a
        # dead link on precisely the servers where something went wrong.
        # Linking to the message is correct either way - Discord shows the
        # thread from the message when one exists.
        "message_id": mapping.get("message_id"),
        "channel_id": mapping.get("channel_id"),
    }


async def _wyr_channel_allows_nsfw(gid: str, wyr_cfg: dict) -> bool | None:
    """Whether the WYR Channel is age-restricted: Discord's own answer (the channel list the
    pickers read, up to a minute old), as the panel asks it. Only when Discord does not say,
    the flag the bot last stored, which it writes when a channel of the server changes and so
    can be old. None when neither knows."""
    if wyr_cfg.get("default_category", "sfw") == "sfw":
        return False  # SFW questions go to any channel, so there is nothing to ask
    channel_id = wyr_cfg.get("channel_id")
    if not channel_id:
        return None
    ask = asyncio.ensure_future(discord_cache.channel_is_age_restricted(gid, str(channel_id)))
    try:
        live = await asyncio.wait_for(asyncio.shield(ask), _DISCORD_WAIT)
    except asyncio.TimeoutError:
        # The ask goes on without this page, so the next load finds the answer cached.
        _slow_asks.add(ask)
        ask.add_done_callback(_ask_ended)
        logger.warning("Discord was slow about the WYR channel of guild %s", gid)
        live = None
    except Exception:
        logger.warning("Could not ask Discord about the WYR channel of guild %s", gid,
                       exc_info=True)
        live = None
    if live is not None:
        return live
    try:
        row = await db.serverdata_channels().find_one(
            {"guild_id": gid, "id": str(channel_id)}, {"nsfw": 1})
    except Exception:
        logger.warning("Could not read the WYR channel of guild %s", gid, exc_info=True)
        return None
    flag = (row or {}).get("nsfw")
    return flag if isinstance(flag, bool) else None


async def _wyr_bank(gid: str, wyr_cfg: dict) -> dict:
    """Bank sizes as this guild sees them, and what the daily post can pick from them.

    Counted by the daily post's own query (``storage/settings/wyr_rules.py``), so
    ``available``, ``used_here`` and ``left`` are about the same questions: the ones this
    guild can post, those of them it has posted, and those it has not.
    """
    collection = db.daily_wyr()
    allow_nsfw = await _wyr_channel_allows_nsfw(gid, wyr_cfg)
    bank = await read_daily_bank(collection.count_documents, gid, wyr_cfg, allow_nsfw=allow_nsfw)
    left = 0
    if bank.postable:
        left = min(bank.postable, await collection.count_documents(
            daily_query(gid, wyr_cfg, allow_nsfw=allow_nsfw, unposted=True)))

    return {
        # What this guild MAY draw from, so it is gated on the source setting: a guild_only
        # server never posts from the shared bank, and reporting its size would be wrong.
        "global": 0 if wyr_cfg.get("question_source", "both") == "guild_only" else bank.shared,
        # The guild's own bank is a fact about the guild, reported whether or not
        # question_source currently draws from it.
        "guild": bank.own,
        "available": bank.postable,
        "used_here": bank.postable - left,
        "left": left,
        "formats": posted_formats(wyr_cfg.get("question_formats")),
        # In the bank this guild draws from, but of a type it switched off; never part of
        # ``available``. Zero unless the guild narrowed question_formats.
        "unpostable": bank.other_type,
        # What the settings rail reads, so it agrees with the overview strip.
        "nothing_to_post": bank.nothing_to_post,
        "blocked_by": bank.blocked_by,
    }


async def build_wyr(gid: str, config_doc: dict) -> dict:
    """``WyrOverview`` - schedule, today's post, 30-day trend and bank health."""
    wyr_cfg = (config_doc or {}).get("wyr") or {}
    since = _window_start(TREND_DAYS)

    votes = db.daily_wyr_votes()
    trend_counts, voters_result, post_days, today, bank, pending = await asyncio.gather(
        _daily_counts(votes, {"guild_id": gid, "created_at": {"$gte": since}}, "created_at"),
        votes.distinct("user_id", {"guild_id": gid, "created_at": {"$gte": since}}),
        db.daily_wyr_mappings().distinct(
            "created_at", {"guild_id": gid, "created_at": {"$gte": since}}
        ),
        _wyr_today(gid, wyr_cfg),
        _wyr_bank(gid, wyr_cfg),
        db.daily_wyr_submissions().count_documents(
            {"guild_id": gid, "status": {"$in": ["pending", "reviewing"]}}
        ),
    )

    posted_days = {
        stamp.date().isoformat()
        for stamp in (_as_utc(s) for s in post_days)
        if stamp is not None
    }
    days_posted = len(posted_days)
    total_votes = sum(trend_counts.values())
    # Averaged over the days a question actually went up: dividing by a flat 30
    # would read as a drop in engagement on a server that simply posts less often.
    avg = round(total_votes / days_posted, 1) if days_posted else 0.0

    channel_id = wyr_cfg.get("channel_id")
    return {
        "enabled": bool(wyr_cfg.get("enabled", False)),
        "channel_id": str(channel_id) if channel_id is not None else None,
        "next_post_at": _next_post_at(wyr_cfg, today is not None),
        "today": today,
        "trend": fill_trend(trend_counts),
        "voters_30d": len(voters_result),
        "days_posted_30d": days_posted,
        "avg_votes_per_day": avg,
        "bank": bank,
        "submissions_pending": pending,
    }


def _next_post_at(wyr_cfg: dict, posted_today: bool) -> str | None:
    """When the daily question is next due, in the guild's own timezone.

    Null when the feature could not post anyway (off, or no channel). When today's
    slot has passed with nothing posted the value stays on today's slot: the tick
    loop does a catch-up post, so the next post really is imminent, not tomorrow.
    """
    if not wyr_cfg.get("enabled", False) or not wyr_cfg.get("channel_id"):
        return None
    tz = _guild_tz(wyr_cfg.get("timezone", "America/Chicago"))
    try:
        hour = int(wyr_cfg.get("post_hour", 6))
        minute = int(wyr_cfg.get("post_minute", 0))
    except (TypeError, ValueError):
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None

    now_local = datetime.now(tz)
    naive_slot = datetime(now_local.year, now_local.month, now_local.day, hour, minute)
    if posted_today:
        naive_slot += timedelta(days=1)
    return _localize(tz, naive_slot).isoformat()


# ── Suggestions ──────────────────────────────────────────────────────────────


async def vote_totals(suggestion_ids: list[str]) -> dict[str, int]:
    """{suggestion_id: vote count} for the given ids.

    Suggestions.Votes carries no guild_id, so a guild-scoped count has to start
    from guild-scoped suggestion ids and join back. Same shape the bot uses in
    ``SuggestionDatabaseManager.get_vote_totals``.
    """
    if not suggestion_ids:
        return {}
    pipeline = [
        {"$match": {"suggestion_id": {"$in": suggestion_ids}}},
        {"$group": {"_id": "$suggestion_id", "count": {"$sum": 1}}},
    ]
    cursor = await db.suggestions_votes().aggregate(pipeline)
    return {doc["_id"]: doc["count"] async for doc in cursor}


async def build_suggestions(gid: str, config_doc: dict) -> dict:
    """``SuggestionsOverview`` - the status split plus what is still waiting.

    A Discord jump link needs a channel as well as a message, so each pending item
    carries the channel its post was made in. A record from before that was stored
    has none, and its row opens through ``channel_id``, the channel set now (right
    unless the setting changed since). Without either the "waiting on you" rows can
    only open the server, which defeats the point of listing them.

    ``pending`` is a short list (``PENDING_SUGGESTIONS_LIMIT``); ``pending_total`` is how
    many really wait (round J4, 2026-12-25), so no page counts the list it was sent.
    """
    collection = db.suggestions_suggestions()
    channel_id = ((config_doc or {}).get("suggestions") or {}).get("channel_id")

    status_cursor = await collection.aggregate([
        {"$match": {"guild_id": gid}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ])
    by_status: dict[str, int] = {}
    total = 0
    async for doc in status_cursor:
        status = doc["_id"] or "Pending"
        by_status[status] = by_status.get(status, 0) + doc["count"]
        total += doc["count"]

    pending_docs = [
        doc async for doc in collection.find(
            {"guild_id": gid, "status": "Pending"},
            {"suggestion_id": 1, "text": 1, "created_at": 1, "message_id": 1, "channel_id": 1},
            sort=[("created_at", -1)],
            limit=PENDING_SUGGESTIONS_LIMIT,
        )
    ]
    totals = await vote_totals([d["suggestion_id"] for d in pending_docs if d.get("suggestion_id")])

    pending = [
        {
            "suggestion_id": str(doc.get("suggestion_id") or ""),
            "text": doc.get("text") or "",
            "votes": totals.get(doc.get("suggestion_id"), 0),
            "created_at": _iso(doc.get("created_at")),
            "message_id": doc.get("message_id"),
            "channel_id": str(doc["channel_id"]) if doc.get("channel_id") else None,
        }
        for doc in pending_docs
    ]

    return {
        "total": total,
        "by_status": by_status,
        "pending": pending,
        "pending_total": by_status.get("Pending", 0),
        "channel_id": str(channel_id) if channel_id else None,
    }


# ── Members ──────────────────────────────────────────────────────────────────


async def build_members(gid: str) -> dict:
    """``MembersOverview`` - snapshot totals, joins, departures and whitelist size.

    ``total`` comes from the guild snapshot rather than counting member rows:
    the member snapshot only ever upserts, so rows for people who left stay for
    about six months (``Features/NewMembers/tasks/departed_member_cleanup.py``) and
    counting them would over-report the server.

    Departures are inferred: every member present at the last refresh has a
    fresh ``updated_at`` (the engine stamps it on every write), while someone
    who left keeps the timestamp from the last refresh that still saw them.
    """
    guild_doc, whitelisted = await asyncio.gather(
        db.serverdata_guilds().find_one(
            {"id": gid}, {"member_count": 1, "updated_at": 1}
        ),
        db.serverdata_whitelist().count_documents({"guild_id": gid, "is_active": True}),
    )

    members = db.serverdata_members()
    since_30d = _window_start(TREND_DAYS)
    month_keys = _month_keys(MONTHS_BACK)
    first_year, first_month = (int(part) for part in month_keys[0].split("-"))
    month_start = datetime(first_year, first_month, 1, tzinfo=timezone.utc)

    newest_cursor = await members.aggregate([
        {"$match": {"guild_id": gid}},
        {"$group": {"_id": None, "newest": {"$max": "$updated_at"}}},
    ])
    newest_rows = [doc async for doc in newest_cursor]
    newest_seen = _as_utc(newest_rows[0]["newest"]) if newest_rows else None

    left_30d = 0
    if newest_seen is not None:
        left_30d = await members.count_documents({
            "guild_id": gid,
            "updated_at": {"$lt": newest_seen - _MEMBER_STALE_AFTER, "$gte": since_30d},
        })

    joined_30d, monthly_counts = await asyncio.gather(
        members.count_documents({"guild_id": gid, "joined_at": {"$gte": since_30d}}),
        _joined_by_month(gid, month_start),
    )

    monthly = [
        {"month": key, "joined": int(monthly_counts.get(key, 0))}
        for key in month_keys
    ]

    # No snapshot yet is not the same fact as a server with nobody in it.
    total = (guild_doc or {}).get("member_count")
    return {
        "total": int(total) if isinstance(total, (int, float)) else None,
        "joined_30d": joined_30d,
        "left_30d": left_30d,
        "whitelisted": whitelisted,
        "monthly": monthly,
        "snapshot_at": _iso((guild_doc or {}).get("updated_at")),
    }


async def _joined_by_month(gid: str, since: datetime) -> dict[str, int]:
    cursor = await db.serverdata_members().aggregate([
        {"$match": {"guild_id": gid, "joined_at": {"$gte": since}}},
        {"$group": {
            "_id": {"$dateToString": {
                "format": "%Y-%m", "date": "$joined_at", "timezone": "UTC",
            }},
            "count": {"$sum": 1},
        }},
    ])
    return {doc["_id"]: doc["count"] async for doc in cursor if doc.get("_id")}


# ── Drops ────────────────────────────────────────────────────────────────────


async def build_drops(gid: str, config_doc: dict) -> dict:
    """``DropsOverview`` - read straight off the pre-bucketed monthly counters.

    ``Updates-Drops.StatsMonthly`` is already keyed by
    ``_id: {coll, year, month, guild_id}`` with a matching index, so there is
    nothing to aggregate: the rows ARE the buckets.

    The counts are the messages posted in the tracked channels, whoever posted them
    (``Features/updates-drops/drops-tracker.py``), not the drops the bot posted.
    """
    drops_cfg = (config_doc or {}).get("drops") or {}
    wanted_months = _month_keys(MONTHS_BACK)
    buckets: dict[str, dict[str, int]] = {m: {c: 0 for c in DROP_CATEGORIES} for m in wanted_months}

    async for doc in db.updates_monthly().find({"_id.guild_id": gid}):
        key = doc.get("_id") or {}
        year, month, coll = key.get("year"), key.get("month"), key.get("coll")
        if not isinstance(year, int) or not isinstance(month, int):
            continue
        month_key = f"{year:04d}-{month:02d}"
        if month_key not in buckets or coll not in DROP_CATEGORIES:
            continue
        buckets[month_key][coll] += int(doc.get("count") or 0)

    this_month_key = wanted_months[-1]
    this_month = sum(buckets[this_month_key].values())

    all_time = 0
    async for doc in db.updates_totals().find({"_id.guild_id": gid}):
        if (doc.get("_id") or {}).get("coll") in DROP_CATEGORIES:
            all_time += int(doc.get("total_count") or 0)

    return {
        "enabled": bool(drops_cfg.get("enabled", False)),
        "this_month": this_month,
        "all_time": all_time,
        "categories": list(DROP_CATEGORIES),
        "monthly": [{"month": m, "counts": buckets[m]} for m in wanted_months],
    }


# ── Content ──────────────────────────────────────────────────────────────────


def _count_guide_pages(guide_data: Any) -> int:
    """Total pages in the tree, including nested children."""
    if not isinstance(guide_data, dict):
        return 0

    def walk(pages: Any) -> int:
        if not isinstance(pages, list):
            return 0
        return sum(
            1 + walk(page.get("children"))
            for page in pages
            if isinstance(page, dict)
        )

    return walk(guide_data.get("pages"))


def _published(doc: dict | None, spec: PublishSpec) -> tuple[Any, dict]:
    """What members get of a drafted and published item (None: nothing) and the ``exists``,
    ``updated_at`` and ``updated_by`` of its tile. The stamp is the last publish or restore, so
    a draft never shows; content published before steps were recorded has none."""
    item = item_from_doc(doc, spec)
    stamps = [stamp for step in ("publish", "restore") if (stamp := item.stamp(step)) is not None]
    latest = max(stamps, key=lambda stamp: stamp.at or 0) if item.live is not None and stamps else None
    at = latest.at if latest is not None else None
    return item.live, {
        "exists": item.live is not None,
        "updated_at": _iso(datetime.fromtimestamp(at, tz=timezone.utc)) if at else None,
        "updated_by": latest.by if latest is not None else None,
    }


def _board(doc: dict | None) -> dict:
    """The board's tile. ``exists`` is that one is published, as for the other two; ``posted_*``
    only while the published board is posted: the message of a recalled one may still be up, and
    ``status`` then says so. ``count`` and the stamp are of the layout that waits when none is
    published (``last_saved``)."""
    stored = stored_from_doc(doc)
    item = stored.item
    layout = item.live if item.live is not None else item.editable
    responses = layout.get("responses") if isinstance(layout, dict) else None
    at, by = last_saved(doc, item)
    posted = stored.usable if item.live is not None else None
    return {
        "exists": item.live is not None,
        "state": item.state.value,
        "status": _board_status(item.state, posted is not None, bool(stored.standing)),
        "count": len(responses) if isinstance(responses, list) else 0,
        "updated_at": _iso(datetime.fromtimestamp(at, tz=timezone.utc)) if at else None,
        "updated_by": by,
        "posted_channel_id": posted.channel_id if posted is not None else None,
        "posted_at": _iso(stored.posted_at) if posted is not None else None,
    }


def _board_status(state: State, posted: bool, on_file: bool) -> str:
    """Where the board stands in a few words, by what is on file (Discord is not asked)."""
    if state is State.EMPTY:
        return "Not built yet"
    if state in (State.PUBLISHED, State.PUBLISHED_CHANGES):
        return "Posted" if posted else "Published but not posted"
    words = "Recalled" if state is State.RECALLED else "Built but not published"
    return f"{words}, its message is still up" if on_file else words


async def build_content(gid: str, config_doc: dict) -> dict:
    """``ContentOverview`` - guide, board and greeting, with their stamps.

    The guide and the greeting are what members get, stamped with the last publish or restore. The
    guide's own ``updated_at`` / ``updated_by`` move with every step, a draft included, so they
    count only while the guide has no publishing record at all. Migration m31 and a first draft both
    start that record without a publish in it: such a guide ``exists`` with no stamp, and the page
    says its date is not known. A greeting published before the record has no stamp either: the settings document's ``updated_at`` moves on ANY settings save, so reporting it
    would be a fabrication. The board's are who last saved its layout and when (``_board``).
    """
    guide_doc, board_doc = await asyncio.gather(
        db.guide_content().find_one(
            {"guild_id": gid},
            {GUIDE.live: 1, GUIDE.meta: 1, "updated_at": 1, "updated_by": 1},
        ),
        db.board_content().find_one(
            board_key(gid),
            {**dict.fromkeys(BOARD.paths, 1), "updated_at": 1, "updated_by": 1,
             "channel_id": 1, "message_id": 1, "posted_at": 1, OLD_MESSAGES: 1},
        ),
    )

    guide_data, guide = _published(guide_doc, GUIDE)
    if guide["exists"] and not (guide_doc or {}).get(GUIDE.meta):
        guide["updated_at"] = _iso(guide_doc.get("updated_at"))
        guide["updated_by"] = guide_doc.get("updated_by")
    guide["count"] = _count_guide_pages(guide_data)

    _, greeting = _published(config_doc, GREETING)
    greeting["count"] = 1 if greeting["exists"] else 0

    return {"guide": guide, "board": _board(board_doc), "greeting": greeting}


# ── Trackers ─────────────────────────────────────────────────────────────────


async def build_trackers(gid: str, config_doc: dict) -> dict:
    """``TrackersOverview`` - server-tag wearers and current boosters.

    ``wearing`` comes from the role snapshot's own ``member_count``
    (``storage/discord/extractors.py`` extract_roles). It is null when no role is
    configured or the snapshot has never seen it: "nobody is wearing the tag" and
    "we have never looked" must not render as the same zero.
    """
    tag_cfg = (config_doc or {}).get("tag_tracker") or {}
    role_id = tag_cfg.get("role_id")

    wearing = None
    if role_id is not None:
        role_doc = await db.serverdata_roles().find_one(
            {"guild_id": gid, "id": str(role_id)}, {"member_count": 1}
        )
        count = (role_doc or {}).get("member_count")
        if isinstance(count, (int, float)):
            wearing = int(count)

    boost_count, guild_doc = await asyncio.gather(
        db.serverdata_boosts().count_documents({"guild_id": gid}),
        db.serverdata_guilds().find_one({"id": gid}, {"premium_tier": 1}),
    )
    tier = (guild_doc or {}).get("premium_tier")

    server_tag = tag_cfg.get("server_tag")
    return {
        "tag": {
            "enabled": bool(tag_cfg.get("enabled", False)),
            "server_tag": str(server_tag) if server_tag else None,
            "wearing": wearing,
        },
        "boost": {
            "count": boost_count,
            "tier": int(tier) if isinstance(tier, (int, float)) else None,
        },
    }


# ── Feature usage ────────────────────────────────────────────────────────────

#: Recent window, in UTC dates ending today: "is this feature being used now".
USAGE_RECENT_DAYS = 30
#: Baseline window, in UTC dates ending today: "was it used before". Must be
#: comfortably longer than the recent window or nothing can ever look like it went
#: quiet.
USAGE_BASELINE_DAYS = 90
#: How many entries each list on the tile carries.
USAGE_LIST_LIMIT = 5


#: How far back the activity tile looks. The collection's TTL index drops rows at
#: 30 days, so asking for more than that can only ever return the same thing.
EVENTS_WINDOW_DAYS = 30
#: Most recent entries shown in the tile's list.
EVENTS_RECENT_LIMIT = 8


async def build_activity(gid: str) -> dict | None:
    """``ActivityOverview`` - what has changed in this server lately.

    Reads ServerData.Events, written by the listeners in
    ``Features/NewMembers/joining.py`` since 2026-08-17.

    Returns None when the guild has no events at all, so the tile renders an
    honest empty state rather than a row of zeros claiming nothing happened. That
    is the expected state everywhere at first, because the trail only started
    being written on 2026-08-17 and nothing backfills it.

    The counts are deliberately NOT a member census. `member_join` minus
    `member_remove` over 30 days is churn, not growth, and the tile labels it
    that way - the member section above it owns the actual totals, which come
    from the snapshot and are always current.
    """
    cutoff = datetime.now(tz=timezone.utc) - timedelta(days=EVENTS_WINDOW_DAYS)

    # Rides the (guild_id, created_at desc) index the collection declares. The
    # window bound is belt-and-braces next to the TTL: a row cannot outlive it,
    # but an index scan bounded by both is what the index was built for.
    rows = await db.serverdata_events().find(
        {"guild_id": gid, "created_at": {"$gte": cutoff}},
        {"event_type": 1, "data": 1, "created_at": 1},
    ).sort("created_at", -1).to_list(length=1000)

    if not rows:
        return None

    breakdown: dict[str, int] = {}
    for row in rows:
        key = row.get("event_type") or "unknown"
        breakdown[key] = breakdown.get(key, 0) + 1

    def _describe(row: dict) -> dict:
        """One list row. Deliberately carries no user id to the browser.

        The stored join/departure rows are user-keyed, but nobody reading this
        tile needs to know WHO - the question it answers is "what has been
        happening here". Sending ids would put personal data on a screen that
        does not use it, so the shape stops at the event and its timestamp.
        """
        data = row.get("data") or {}
        event = row.get("event_type") or "unknown"
        name = data.get("name")
        previous = data.get("previous_name")
        return {
            "event_type": event,
            "name": name,
            "previous_name": previous,
            "at": row.get("created_at"),
        }

    return {
        "window_days": EVENTS_WINDOW_DAYS,
        "total_events": len(rows),
        "breakdown": breakdown,
        "joins": breakdown.get("member_join", 0),
        "departures": breakdown.get("member_remove", 0),
        "structural_changes": sum(
            n for k, n in breakdown.items()
            if k.startswith("role_") or k.startswith("channel_")
        ),
        "recent": [_describe(r) for r in rows[:EVENTS_RECENT_LIMIT]],
    }


async def build_feature_usage(gid: str) -> dict | None:
    """``FeatureUsageOverview`` - which parts of Codex are actually being used.

    Reads ``ServerData.UsageDaily`` (owner rulings 2026-12-24, which retired the
    older tracker this section read until then), written by
    ``Features/usage_tracking.py``: one document per server per UTC day whose
    ``features`` map counts ``"<feature>:<metric>"`` -> n, each direct action only
    where it succeeded. Each feature's figure is the sum of its metrics (the part
    of the key before the first colon is the feature, ``split_feature_key``; a key
    with no colon is a feature of its own), so the tile names features, not
    metrics. Aggregate only: the documents contain no user id at all, so nothing
    here is personal data.

    The windows are EXACTLY ``USAGE_RECENT_DAYS`` and ``USAGE_BASELINE_DAYS`` UTC
    dates ending today (the staff page's ``window_dates``). ``counted_since`` is
    the first date this server has any usage document for when that date is inside
    the baseline window (counting began then, so the windows are shorter than they
    say), and None when the server's records reach back further.

    WHY "QUIET" MEANS *USED BEFORE, NOT NOW*
    ----------------------------------------
    The owner's reason for wanting this was "I don't remember why I stopped using
    those features", so the useful list is the ones that went quiet - not a
    popularity ranking, which buries exactly those.

    Saying "never used" would need the full command registry, and this process has
    no bot and no command tree to ask. Comparing two windows of the bot's own
    history needs neither: a feature with uses in the last 90 days but none in the
    last 30 has demonstrably been dropped, which is the actual question. It also
    self-maintains - a feature added or renamed later needs no list updating.

    Returns None when nothing has been recorded for this guild in the baseline
    window, so the tile can say "nothing recorded yet" instead of rendering a wall
    of honest zeros.
    """
    today = datetime.now(tz=timezone.utc).date()
    baseline_dates = staff.window_dates(USAGE_BASELINE_DAYS, today)
    recent_dates = set(staff.window_dates(USAGE_RECENT_DAYS, today))
    in_baseline = set(baseline_dates)

    collection = db.usage_daily()
    # At most USAGE_BASELINE_DAYS small documents - cheap to sum in Python, and it
    # rides the (guild_id, date) unique index the collection declares.
    cursor = await collection.find(
        {"guild_id": gid, "date": {"$in": baseline_dates}},
        {"_id": 0, "date": 1, "features": 1},
    ).to_list(length=USAGE_BASELINE_DAYS + 1)

    if not cursor:
        return None

    baseline: dict[str, int] = {}
    recent: dict[str, int] = {}
    last_seen: dict[str, str] = {}
    seen_dates: set[str] = set()

    for doc in cursor:
        date = doc.get("date") if isinstance(doc, dict) else None
        # One document per server per day; a stray duplicate or a date outside the
        # window must not count.
        if not isinstance(date, str) or date not in in_baseline or date in seen_dates:
            continue
        seen_dates.add(date)
        is_recent = date in recent_dates
        # Only well-formed positive counts (the staff page's reader), so a zero or a
        # junk value never creates a feature.
        for key, uses in staff._counts(doc.get("features")).items():
            parts = split_feature_key(key)
            if parts is None:
                continue
            feature = parts[0]
            baseline[feature] = baseline.get(feature, 0) + uses
            if date > last_seen.get(feature, ""):
                last_seen[feature] = date
            if is_recent:
                recent[feature] = recent.get(feature, 0) + uses

    # The first day this server was counted at all, by the same (guild_id, date)
    # index. Inside the baseline window it means the windows are shorter than they
    # say, which the tile tells the reader.
    first = await collection.find_one(
        {"guild_id": gid}, {"_id": 0, "date": 1}, sort=[("date", 1)],
    )
    first_date = (first or {}).get("date")
    counted_since = first_date if isinstance(first_date, str) and first_date in in_baseline \
        else None

    # Used at some point in the baseline, not once in the recent window.
    quiet = [
        {"feature": f, "uses_before": n, "last_used": last_seen.get(f)}
        for f, n in baseline.items()
        if recent.get(f, 0) == 0
    ]
    quiet.sort(key=lambda row: (-row["uses_before"], row["feature"]))

    used_now = sorted(recent.items(), key=lambda kv: (kv[1], kv[0]))

    return {
        "recent_days": USAGE_RECENT_DAYS,
        "baseline_days": USAGE_BASELINE_DAYS,
        "counted_since": counted_since,
        "total_uses": sum(recent.values()),
        "active_features": len(recent),
        "known_features": len(baseline),
        "quiet": quiet[:USAGE_LIST_LIMIT],
        "least_used": [
            {"feature": f, "uses": n} for f, n in used_now[:USAGE_LIST_LIMIT]
        ],
        "top": [
            {"feature": f, "uses": n} for f, n in reversed(used_now[-USAGE_LIST_LIMIT:])
        ],
    }


# ── Names ────────────────────────────────────────────────────────────────────


def overview_labels() -> dict[str, str]:
    """``OverviewLabels`` - the settings layout's names for the numbers and facts this page
    shares with the panel and the settings page (round J6b, 2026-12-25). The page gets no
    layout, so it draws these and writes none of them itself."""
    return {
        "suggestions_total": readout("suggestions", "total"),
        "whitelisted_members": label("new_members/nm_whitelist_browse"),
        "board_last_saved": readout("board_settings", "last_saved"),
        "tracked_posts": readout("updates_drops", "tracked_posts"),
        # A state, not a layout name: said here, in the strip and on the settings page.
        "no_guide": NO_GUIDE,
        "no_greeting_message": NO_GREETING_MESSAGE,
    }


# ── Feature status rail ──────────────────────────────────────────────────────


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return f"{count} {singular if count == 1 else (plural or singular + 's')}"


# The sections this rail reads, named here rather than at the call site so a
# section added to the overview cannot silently break it. It used to be handed
# every section the page gathers, which meant adding the feature_usage and
# activity analytics sections made every call raise TypeError - swallowed by the
# caller, leaving the rail empty on every request for every guild.
FEATURE_SECTIONS = ("wyr", "suggestions", "members", "drops", "content", "trackers")


#: The features with no switch of their own on this strip, and the word drawn for one that is
#: ready (``stateWords.ts`` ``SET_UP``). Trackers has none either, but its two parts each do,
#: so it reads as they do.
NO_SWITCH_FEATURES = ("suggestions", "guide_settings", "board_settings", "announcements")
SET_UP = "Set up"


def build_features(
    config_doc: dict,
    *,
    wyr: dict | None,
    suggestions: dict | None,
    members: dict | None,
    drops: dict | None,
    content: dict | None,
    trackers: dict | None,
) -> list[dict]:
    """One ``FeatureStatus`` per feature, in the order the home page shows them.

    "needs_setup" is the state that earns this rail: enabled, looks alive, and
    missing the one value it cannot run without. A bot that reports itself online
    while silently doing nothing is the complaint this exists to answer.

    Keys, names and order are the settings layout's (round G1b, 2026-12-23, owner
    rulings: the panel and the dashboard use the same order and the panel's names,
    declared once in ``storage/settings/layout.py``): each status is filed under its
    layout feature key, and the strip lists them in the layout's order with the layout's
    labels, each linking to that feature's settings entry (``settings_key``).

    The strip draws the state word (Enabled / Needs setup / Disabled, round J4,
    2026-12-25), so a switched-off feature has no detail to add, and a detail naming a
    setting names it by its layout label.

    A feature with no switch of its own (Suggestions, Guide, Info Board, Announcements: no
    ``switch`` in the layout) is never enabled or disabled (round J5, owner ruling
    2026-12-25): it is "needs_setup", or "on" and drawn with ``SET_UP``. One rule each, the
    settings rail's too (``railBadge`` in AdminSettingsPage.tsx): its channel is set, for the
    Guide that one is published (2026-12-30), and for the Info Board that it is built and
    posted.
    """
    config_doc = config_doc or {}
    wyr_cfg = config_doc.get("wyr") or {}
    new_members_cfg = config_doc.get("new_members") or {}
    suggestions_cfg = config_doc.get("suggestions") or {}
    drops_cfg = config_doc.get("drops") or {}
    tag_cfg = config_doc.get("tag_tracker") or {}
    boost_cfg = config_doc.get("boost") or {}
    announcement_cfg = config_doc.get("announcement") or {}

    # Layout feature key -> (state, detail).
    status: dict[str, tuple[str, str]] = {}

    # -- Daily question ------------------------------------------------------
    if not wyr_cfg.get("enabled", False):
        state, detail = "off", ""
    elif not wyr_cfg.get("channel_id"):
        state, detail = "needs_setup", f"No {label('wyr_settings/wyr_channel')} set"
    else:
        state = "on"
        today = (wyr or {}).get("today")
        bank = (wyr or {}).get("bank") or {}
        if today:
            detail = f"Posted today - {_plural(int(today.get('votes') or 0), 'vote')}"
        elif bank.get("nothing_to_post"):
            state, detail = "needs_setup", NOTHING_TO_POST[bank["blocked_by"]]
        else:
            detail = "Nothing posted yet today"
    status["wyr_settings"] = (state, detail)

    # -- Suggestions ---------------------------------------------------------
    # No on/off switch: the channel is what makes it work at all.
    if not suggestions_cfg.get("channel_id"):
        state, detail = "needs_setup", f"No {label('suggestions/sug_channel')} set"
    else:
        state = "on"
        waiting = (suggestions or {}).get("by_status", {}).get("Pending", 0)
        detail = f"{waiting} waiting" if waiting else "Nothing waiting"
    status["suggestions"] = (state, detail)

    # -- Gamertags -----------------------------------------------------------
    # The switch alone: the platform roles are optional, and how many members saved a tag
    # is nobody else's business.
    gamertags_on = bool((config_doc.get("gamertags") or {}).get("enabled", False))
    status["gamertags"] = ("on" if gamertags_on else "off", "")

    # -- New members ---------------------------------------------------------
    # No "needs setup" for an unset greeting channel (owner ruling 2026-12-22): the
    # greeting runs while a channel is set (``greeting_is_on``) and is simply off without
    # one, so screening that is on is on.
    if not new_members_cfg.get("enabled", False):
        state, detail = "off", ""
    else:
        state = "on"
        joined = (members or {}).get("joined_30d")
        detail = (
            f"{_plural(int(joined), 'new member')} in 30 days"
            if isinstance(joined, int) else "Watching new joins"
        )
    status["new_members"] = (state, detail)

    # -- Guide ---------------------------------------------------------------
    # No switch since publishing (2026-12-30): members get a guide while one is published. A
    # guide that could not be read gets no card, as the board below.
    guide_doc = (content or {}).get("guide") or {}
    if content is not None:
        if guide_doc.get("exists"):
            state, detail = "on", _plural(int(guide_doc.get("count") or 0), "page")
        else:
            state, detail = "needs_setup", NO_GUIDE
        status["guide_settings"] = (state, detail)

    # -- Info board ----------------------------------------------------------
    # Content-only: no settings of its own, but it has its own settings entry (round G1b,
    # the panel's Info Board), which leads to the Board Builder.
    # A board that could not be read gets no card, as it gets no badge on the settings rail:
    # "Needs setup" would send an admin to build a board that may be live.
    board_doc = (content or {}).get("board") or {}
    if content is not None:
        if not board_doc.get("exists") or not board_doc.get("posted_channel_id"):
            state, detail = "needs_setup", board_doc.get("status") or "Not built yet"
        else:
            state = "on"
            detail = f"Posted - {_plural(int(board_doc.get('count') or 0), 'private response')}"
        status["board_settings"] = (state, detail)

    # -- Drops ---------------------------------------------------------------
    # Judged by the Drops Channel (round J4, 2026-12-25): the daily post goes there and
    # nothing is posted without one. The tracked channels only feed the statistics, and
    # those count every message in them, so the detail says posts, not drops.
    tracker_channels = drops_cfg.get("tracker_channels") or {}
    tracked = [name for name, value in tracker_channels.items() if value]
    if not drops_cfg.get("enabled", False):
        state, detail = "off", ""
    elif not drops_cfg.get("channel_id"):
        state, detail = "needs_setup", f"No {label('updates_drops/drops_channel')} set"
    elif not tracked:
        state, detail = "on", "Posting drops daily"
    else:
        state = "on"
        this_month = (drops or {}).get("this_month")
        detail = (
            f"{_plural(int(this_month), 'post')} in tracked channels this month"
            if isinstance(this_month, int) else f"Watching {_plural(len(tracked), 'channel')}"
        )
    status["updates_drops"] = (state, detail)

    # -- Trackers (server tag + boosts) --------------------------------------
    tag_on = bool(tag_cfg.get("enabled", False))
    boost_on = bool(boost_cfg.get("enabled", False))
    if not tag_on and not boost_on:
        state, detail = "off", ""
    elif tag_on and not tag_cfg.get("role_id"):
        # Only the role is needed: the tag text is filled in by the bot (2026-11-20).
        state, detail = "needs_setup", (
            f"No {part_label('trackers/tag_tracker', 'tag_tracker.role_id')} set")
    elif boost_on and not boost_cfg.get("channel_id"):
        state, detail = "needs_setup", (
            f"No {part_label('trackers/boost_tracker', 'boost.channel_id')} set")
    else:
        state = "on"
        parts = []
        wearing = ((trackers or {}).get("tag") or {}).get("wearing")
        if tag_on and isinstance(wearing, int):
            parts.append(f"{_plural(wearing, 'member')} wearing the tag")
        boosters = ((trackers or {}).get("boost") or {}).get("count")
        if boost_on and isinstance(boosters, int):
            parts.append(_plural(boosters, "booster"))
        detail = ", ".join(parts) if parts else "Watching"
    status["trackers"] = (state, detail)

    # -- Announcement threads ------------------------------------------------
    # No switch of its own: Thread Auto-Create is one of its settings.
    if not announcement_cfg.get("channel_id"):
        state, detail = "needs_setup", f"No {label('announcements/ann_channel')} set"
    elif not announcement_cfg.get("thread_auto_create", True):
        state, detail = "on", (
            f"{label('announcements/ann_settings/ann_thread_auto_create')} is Disabled")
    else:
        state, detail = "on", "Opening a thread on each announcement"
    status["announcements"] = (state, detail)

    # -- Embed Settings (round G3a, 2026-12-23) ------------------------------
    # As the bot reads the switch (never set: on while a tier holds a role). No "needs
    # setup": with no tier holding a role, admins can still use /embed create.
    embed_cfg = resolve_embed(config_doc.get("embed"))
    held = tiers_with_roles(embed_cfg.get("role_tier"))
    if not embed_cfg.get("enabled"):
        state, detail = "off", ""
    elif not held:
        state, detail = "on", "Only admins until a tier has roles"
    else:
        state = "on"
        detail = f"{len([t for t in TIERS if t in held])} of {len(TIERS)} tiers have roles"
    status["embed_settings"] = (state, detail)

    # The layout's order and names; a status no dashboard entry of the layout has is never
    # shown (a test pins every key above to one).
    features: list[dict] = []
    for feature in LAYOUT.features("dashboard"):
        if feature.key in status:
            state, detail = status[feature.key]
            features.append({"key": feature.key, "label": feature.label, "state": state,
                             "detail": detail, "settings_key": feature.key,
                             "state_word": SET_UP if state == "on"
                             and feature.key in NO_SWITCH_FEATURES else None})
    return features
