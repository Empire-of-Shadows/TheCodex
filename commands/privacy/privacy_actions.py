"""
Privacy Actions for TheCodex - opt-out toggles and user data erasure.

Mirrors dashboard/services/user_data.py directly over the bot's db_manager so
toggles invalidate bot.privacy_prefs immediately and erasure matches the
dashboard across every collection (including atomic WYR vote tally release).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from discord.ext import commands

from Features.daily.house_vote import member_reports
from Features.Gamertags.store import forget_in_share_lists
from storage.log import get_logger

logger = get_logger("PrivacyActions")

PRIVACY_FEATURES: tuple[str, ...] = (
    "all",
    "wyr",
    "suggestions",
    "boosts",
    "member_snapshot",
)


def _default_features() -> dict[str, bool]:
    return {name: False for name in PRIVACY_FEATURES}


def _normalize_features(stored: dict | None) -> dict[str, bool]:
    stored = stored or {}
    return {name: bool(stored.get(name, False)) for name in PRIVACY_FEATURES}


async def get_privacy_flags(
    bot: commands.Bot, user_id: int, guild_id: int | None = None
) -> dict[str, bool]:
    """Load the member's opt-out flags (account-wide or per-server) from Settings.UserPrivacy."""
    db_manager = getattr(bot, "db_manager", None)
    if not db_manager:
        return _default_features()
    mgr = db_manager.get_collection_manager("settings_user_privacy")
    doc = await mgr.find_one({"user_id": str(user_id)})
    if not doc:
        return _default_features()
    if guild_id is None:
        return _normalize_features(doc.get("features"))
    return _normalize_features((doc.get("guilds") or {}).get(str(guild_id)))


async def set_privacy_flag(
    bot: commands.Bot, user_id: int, guild_id: int | None, key: str, value: bool
) -> dict[str, bool]:
    """Persist one opt-out flag (account-wide or per-server) and invalidate bot.privacy_prefs."""
    current = await get_privacy_flags(bot, user_id, guild_id)
    if key not in current:
        return current
    current[key] = bool(value)

    db_manager = getattr(bot, "db_manager", None)
    if db_manager:
        mgr = db_manager.get_collection_manager("settings_user_privacy")
        now = int(time.time())
        target_field = "features" if guild_id is None else f"guilds.{guild_id}"
        # Write only the switch that changed: writing the whole map would undo a
        # dashboard save to another switch that landed after the read above. A new
        # document still gets the full map, with the other switches off.
        siblings = {f"{target_field}.{name}": False for name in current if name != key}
        await mgr.collection.update_one(
            {"user_id": str(user_id)},
            {
                "$set": {f"{target_field}.{key}": current[key], "updated_at": now},
                "$setOnInsert": {"user_id": str(user_id), "created_at": now, **siblings},
            },
            upsert=True,
        )

    privacy_prefs = getattr(bot, "privacy_prefs", None)
    if privacy_prefs is not None:
        try:
            privacy_prefs.invalidate(str(user_id))
        except Exception:
            pass
    if db_manager and value and key in ("all", "wyr"):
        # A vote not yet reported to TheHost is not sent after the member paused it.
        try:
            await db_manager.get_collection_manager("ipc_outbox").delete_many(
                member_reports(user_id, guild_id)
            )
        except Exception as e:
            logger.error(f"Queued reports of a member who opted out stay queued ({type(e).__name__})")
    return current


async def _erase_votes(db_manager: Any, match: dict) -> list[dict]:
    votes_col = db_manager.get_collection_manager("daily_wyr_votes").collection
    removed: list[dict] = []
    while True:
        gone = await votes_col.find_one_and_delete(match)
        if gone is None:
            return removed
        removed.append(gone)


async def _release_vote_tallies(db_manager: Any, votes: list[dict]) -> None:
    wyr_col = db_manager.get_collection_manager("daily_wyr").collection
    for vote in votes:
        question_id = vote.get("question_id")
        gid = vote.get("guild_id")
        if question_id is None or not gid:
            continue
        try:
            option = vote["counted_option"] if "counted_option" in vote else vote.get("option")
            move = vote.get("count_move")
            if move and move.get("id"):
                mark = f"vote_moves.{move['id']}"
                voided = await wyr_col.update_one(
                    {"_id": question_id, mark: {"$exists": False}},
                    {"$set": {mark: {"void_at": datetime.now(timezone.utc)}}},
                )
                if not getattr(voided, "modified_count", 0):
                    option = move.get("to")
        except Exception:
            logger.warning("Could not settle a WYR vote's count move during erasure", exc_info=True)
            continue
        if not option:
            continue
        path = f"guilds.{gid}.vote_counts.{option}"
        try:
            await wyr_col.update_one(
                {"_id": question_id, path: {"$gt": 0}}, {"$inc": {path: -1}}
            )
        except Exception:
            logger.warning("Could not reduce a WYR tally during erasure", exc_info=True)


async def _name_server_on_other_votes(db_manager: Any, sugg_match: dict[str, Any]) -> None:
    """Write the server's id on the votes on the suggestions about to be erased.

    Other members' votes on them stay, and without the suggestion nothing says which
    server they belong to, so that server's data wipe could no longer find them. Runs
    BEFORE the suggestions are deleted; a failure stops the erasure there, so a second
    try finds them still on file. Mirrors dashboard/services/user_data.py.
    """
    suggestions = await db_manager.get_collection_manager("suggestions_suggestions").find_many(
        sugg_match, projection={"suggestion_id": 1, "guild_id": 1}
    )
    by_guild: dict[str, list[str]] = {}
    for doc in suggestions:
        if doc.get("suggestion_id") and doc.get("guild_id"):
            by_guild.setdefault(str(doc["guild_id"]), []).append(doc["suggestion_id"])
    for gid, ids in by_guild.items():
        await db_manager.get_collection_manager("suggestions_votes").update_many(
            {"suggestion_id": {"$in": ids}}, {"$set": {"guild_id": gid}}
        )


async def delete_user_data(
    bot: commands.Bot, user_id: int, guild_id: int | None
) -> dict[str, int]:
    """Erase the member's Codex data in one server or across all servers."""
    db_manager = getattr(bot, "db_manager", None)
    if not db_manager:
        logger.error("db_manager not available for user data deletion")
        return {}

    uid = str(user_id)
    gid = str(guild_id) if guild_id is not None else None

    def _scoped(field: str = "user_id") -> dict[str, Any]:
        q: dict[str, Any] = {field: uid}
        if gid is not None:
            q["guild_id"] = gid
        return q

    sugg_vote_match: dict[str, Any] = {"user_id": uid}
    sugg_notif_match: dict[str, Any] = {"user_id": uid}
    if gid is not None:
        sugg_col = db_manager.get_collection_manager("suggestions_suggestions").collection
        scoped_ids = await sugg_col.distinct("suggestion_id", {"guild_id": gid})
        # Suggestions their author erased: found through the votes left on them.
        votes_col = db_manager.get_collection_manager("suggestions_votes").collection
        erased_ids = await votes_col.distinct("suggestion_id", {"guild_id": gid})
        scoped_ids = scoped_ids + [sid for sid in erased_ids if sid not in scoped_ids]
        sugg_vote_match["suggestion_id"] = {"$in": scoped_ids}
        sugg_notif_match["suggestion_id"] = {"$in": scoped_ids}

    deleted: dict[str, int] = {}
    deleted["wyr_leaderboard"] = await db_manager.get_collection_manager(
        "daily_wyr_leaderboard"
    ).delete_many(_scoped())

    erased_votes = await _erase_votes(db_manager, _scoped())
    deleted["wyr_votes"] = len(erased_votes)
    await _release_vote_tallies(db_manager, erased_votes)

    # Votes not yet reported to TheHost for House Points.
    deleted["queued_house_reports"] = await db_manager.get_collection_manager(
        "ipc_outbox"
    ).delete_many(member_reports(uid, gid))

    deleted["wyr_submissions"] = await db_manager.get_collection_manager(
        "daily_wyr_submissions"
    ).delete_many(_scoped())
    deleted["wyr_notify_prefs"] = await db_manager.get_collection_manager(
        "daily_wyr_notify_prefs"
    ).delete_many(_scoped())

    wyr_q_match: dict[str, Any] = {"submitted_by": uid}
    if gid is not None:
        wyr_q_match["$or"] = [{"guild_id": gid}, {"origin_guild_id": gid}]
    deleted["wyr_questions_unattributed"] = await db_manager.get_collection_manager(
        "daily_wyr"
    ).update_many(wyr_q_match, {"$unset": {"submitted_by": ""}})

    deleted["suggestion_votes"] = await db_manager.get_collection_manager(
        "suggestions_votes"
    ).delete_many(sugg_vote_match)
    deleted["suggestion_notifications"] = await db_manager.get_collection_manager(
        "suggestions_notification_queue"
    ).delete_many(sugg_notif_match)
    await _name_server_on_other_votes(db_manager, _scoped())
    deleted["suggestions"] = await db_manager.get_collection_manager(
        "suggestions_suggestions"
    ).delete_many(_scoped())

    deleted["boosts"] = await db_manager.get_collection_manager(
        "serverdata_boosts"
    ).delete_many(_scoped())
    deleted["boost_events"] = await db_manager.get_collection_manager(
        "serverdata_boost_events"
    ).delete_many(_scoped())
    deleted["member_snapshots"] = await db_manager.get_collection_manager(
        "serverdata_members"
    ).delete_many(_scoped("id"))
    deleted["dm_limit_records"] = await db_manager.get_collection_manager(
        "serverdata_dm_limits"
    ).delete_many(_scoped())
    deleted["embed_edit_rights"] = await db_manager.get_collection_manager(
        "embed_edit_rights"
    ).delete_many(_scoped())
    deleted["embed_drafts"] = await db_manager.get_collection_manager(
        "embed_drafts"
    ).delete_many(_scoped())
    # The member's join and leave records, and their open guide messages: a guide whose
    # session is gone turns into the "Guide closed" card on its next click.
    deleted["member_events"] = await db_manager.get_collection_manager(
        "serverdata_events"
    ).delete_many(_scoped("data.user_id"))
    deleted["guide_sessions"] = await db_manager.get_collection_manager(
        "guide_sessions"
    ).delete_many(_scoped("owner_id"))

    # The member's gamertags, and their id in the lists of people others share theirs with.
    gamertags = db_manager.get_collection_manager("gamertags")
    deleted["gamertags"] = await gamertags.delete_many(_scoped())
    deleted["gamertag_share_lists"] = await forget_in_share_lists(gamertags.collection, uid, gid)

    if guild_id is None:
        deleted["suggestion_stats"] = await db_manager.get_collection_manager(
            "suggestions_userstats"
        ).delete_many({"user_id": uid})

    logger.info(
        f"User data deletion complete for user {uid} (guild={guild_id}): {deleted}"
    )
    return deleted
