# ---------------------------------------------------------------------------
# VENDORED from admin_engine/ - DO NOT EDIT HERE.
# Edit the master at <repo-root>/admin_engine/ and run:
#     python tools/sync_admin_engine.py
# Drift is enforced by:  python tools/sync_admin_engine.py --check
# ---------------------------------------------------------------------------
"""
Suggestion Actions - Business logic for Suggestion configuration via admin panel.

All read/write goes through storage.settings.config_manager (GuildConfigManager).
Suggestion settings live inside config.suggestions on the GuildConfig dataclass.
"""

import asyncio
import inspect
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import discord
from pymongo.errors import DuplicateKeyError

from storage.log import get_logger
from storage.settings.config_manager import get_config, get_guild_config_manager
from storage.settings.collections import db_manager

from ....actions.collections.documents import count_documents, list_documents
from ....actions.collections.export import export_documents
from ....views.base import with_support_line

logger = get_logger("SuggestionActions")

# Export goes through the engine exporter (actions/collections/export.py) instead of a
# hand-rolled serializer; these pin the columns and the safety cap it is called with.
_EXPORT_FIELDS = [
    "suggestion_id", "user_id", "text", "category", "status", "anonymous",
    "created_at", "updated_at",
]
_EXPORT_LIMIT = 1000

# Valid statuses for admin updates
VALID_STATUSES = ["Under Review", "Approved", "Implemented", "Rejected", "On Hold"]

# How long a status change waits for the thread rename before moving on (seconds).
_THREAD_RENAME_TIMEOUT = 8.0

# How long a suggestion's archived thread is waited for when it is asked for (seconds).
_THREAD_FETCH_TIMEOUT = 8.0

# Embed colours keyed by status string
_STATUS_COLORS = {
    "Pending": discord.Color.blue(),
    "Under Review": discord.Color.orange(),
    "Approved": discord.Color.green(),
    "Implemented": discord.Color.gold(),
    "Rejected": discord.Color.red(),
    "On Hold": discord.Color.purple(),
}


def apply_status_to_embed(embed: discord.Embed, status: str) -> None:
    """Write ``status`` into a suggestion post's embed: its Status field (added when the
    embed has none) and the status colour. The one place both are produced, used by a
    status change here and by a vote's re-render in the bot (so a vote never puts an old
    status back)."""
    for i, field in enumerate(embed.fields):
        if field.name == "Status":
            embed.set_field_at(i, name="Status", value=status, inline=True)
            break
    else:
        embed.add_field(name="Status", value=status, inline=True)
    embed.color = _STATUS_COLORS.get(status, discord.Color.blue())


# -- Status crest -----------------------------------------------------------
# The picture shown as the suggestion post's thumbnail for its current status. The engine
# never imports bot code: the bot hands it over through its bindings seam as an optional
# ``suggestion_status_crest(status, guild_id) -> path or None`` (a plain function or an
# async one; ``guild_id`` is the server the post is in, so the bot can pick a version of
# the crest per server). Without that binding a status change edits the post exactly as
# before (``embed=`` only, attachments untouched).

def _status_crest_binding() -> Optional[Callable[..., Any]]:
    """The bot's ``suggestion_status_crest`` from the bindings seam, or None when unset.

    Read lazily (bindings imports engine modules) and never raises."""
    try:
        from ....settings import bindings  # lazy: optional seam value
    except Exception:
        return None
    crest = getattr(bindings, "suggestion_status_crest", None)
    return crest if callable(crest) else None


def _can_attach(channel: Any) -> bool:
    """Whether the bot may attach files in ``channel``. No guild (a DM) is no; a channel
    whose permissions cannot be read is yes (a refused upload is retried without it)."""
    guild = getattr(channel, "guild", None)
    if guild is None:
        return False
    me = getattr(guild, "me", None)
    if me is None or not hasattr(channel, "permissions_for"):
        return True
    try:
        return bool(getattr(channel.permissions_for(me), "attach_files", False))
    except Exception:
        return True


def _refused_for_the_file(error: discord.HTTPException) -> bool:
    """The expected refusals of the file (no Attach Files, too large). Every 4xx is retried
    without the crest; these are logged as info, any other 4xx as a warning."""
    return (
        isinstance(error, discord.Forbidden)
        or getattr(error, "status", None) in (403, 413)
        or getattr(error, "code", None) == 40005
    )


def _rejected_before_anything_changed(error: discord.HTTPException) -> bool:
    """Any HTTP 4xx: Discord answered without changing the post, so the edit can be made
    once more without the crest. A 5xx (the edit may have landed) is never retried."""
    status = getattr(error, "status", None)
    return isinstance(status, int) and 400 <= status < 500


async def _status_crest_file(
    crest: Callable[..., Any], status: str, guild_id: Optional[int],
) -> Optional[discord.File]:
    """A NEW ``discord.File`` of the crest for ``status`` in the server ``guild_id``, or
    None when there is none, the file is missing or unreadable, or the binding misbehaves
    (raises, or returns something that is not a path). The binding may be a plain function
    or an async one. Never raises, so a bad binding can never stop the post edit."""
    try:
        value = crest(status, guild_id)
        if inspect.isawaitable(value):
            value = await value
        if not value:
            return None
        path = Path(value)
        if not path.is_file():
            return None
        return discord.File(path, filename=path.name)
    except Exception as e:
        logger.warning(f"Suggestion status crest for {status!r} could not be used: {e}")
        return None


async def _edit_status_post(message: Any, embed: discord.Embed, status: str, channel: Any) -> None:
    """Edit a suggestion post for its new status, swapping its status crest.

    With the bot's crest binding, the post's thumbnail becomes the new status crest,
    uploaded fresh with ``attachments=[file]`` so it REPLACES the old one (never stacked).
    Without Attach Files, or with no crest file, the thumbnail is cleared and
    ``attachments=[]`` is passed, so a stale status crest can never stay on the post. An
    edit WITH the file that Discord answers with any 4xx (it changed nothing) is made once
    more without it, thumbnail cleared and ``attachments=[]``, so the post never keeps the
    old status crest; a 5xx or a non-HTTP error is raised to the caller as before, never
    retried. Without the binding the edit is exactly the old one."""
    crest = _status_crest_binding()
    if crest is None:
        await message.edit(embed=embed)
        return

    guild_id = getattr(getattr(channel, "guild", None), "id", None)
    upload = await _status_crest_file(crest, status, guild_id) if _can_attach(channel) else None
    if upload is None:
        embed.set_thumbnail(url=None)
        await message.edit(embed=embed, attachments=[])
        return
    try:
        embed.set_thumbnail(url=f"attachment://{upload.filename}")
        try:
            await message.edit(embed=embed, attachments=[upload])
            return
        except discord.HTTPException as e:
            if not _rejected_before_anything_changed(e):
                raise
            note = (
                f"Suggestion status crest {upload.filename} rejected "
                f"({getattr(e, 'status', '?')}/{getattr(e, 'code', '?')}); editing without it"
            )
            if _refused_for_the_file(e):
                logger.info(note)
            else:
                logger.warning(note)
        embed.set_thumbnail(url=None)
        await message.edit(embed=embed, attachments=[])
    finally:
        upload.close()


async def _queue_status_notification(
    user_id: Any, suggestion_id: str, status: str, reason: str,
) -> None:
    """Queue the submitter's DM about a status change, keeping only the LATEST change.

    The queue holds at most one unsent entry per member, suggestion and type (the unique
    index ``unique_pending_per_user_suggestion_type``), and the bot sends it up to five
    minutes later. A second change inside that wait used to be a plain insert, which that
    index refused, so the member was told the first status and reason, not the final ones.
    The unsent entry is now updated in place (inserted when there is none), so the DM
    always carries the newest status and reason. Once an entry is sent, the next change
    queues a new one as before.

    Two changes at the same moment can both try to insert; the loser gets a
    DuplicateKeyError and its second try updates the winner's entry."""
    notif_cm = db_manager.get_collection_manager("suggestions_notification_queue")
    pending = {
        "user_id": user_id,
        "suggestion_id": suggestion_id,
        "type": "status_update",
        "sent": False,
    }
    update = {
        "$set": {"status": status, "reason": reason},
        # update_one stamps updated_at only; the sender reads created_at to give up on
        # an entry that has been undeliverable for too long.
        "$setOnInsert": {"created_at": datetime.now(tz=timezone.utc)},
    }
    try:
        await notif_cm.update_one(pending, update, upsert=True)
    except DuplicateKeyError:
        await notif_cm.update_one(pending, update, upsert=True)


async def _find_thread(suggestion: Dict[str, Any], bot: discord.Client) -> Any:
    """A suggestion's discussion thread, or None: it has none, or it cannot be read (a
    deleted one included). An archived thread is not in the bot's cache, so it is asked
    for, with a bounded wait. Never raises."""
    if not suggestion.get("thread_id"):
        return None
    try:
        thread_id = int(suggestion["thread_id"])
        return bot.get_channel(thread_id) or await asyncio.wait_for(
            bot.fetch_channel(thread_id), timeout=_THREAD_FETCH_TIMEOUT,
        )
    except Exception as e:
        logger.info("Could not read the suggestion thread %s: %r", suggestion["thread_id"], e)
        return None


async def _rename_status_thread(thread: Any, status: str) -> None:
    """Put ``status`` in front of a suggestion thread's name, archived or not.

    Discord refuses to rename a thread that stays archived: it is opened with the rename
    and archived again after it, so an old discussion does not come back to the channel
    list."""
    # Strip any existing "[Status]" prefix first so repeated status changes don't
    # accumulate (and blow the 100-char cap).
    base_name = re.sub(r"^\[[^\]]*\]\s*", "", thread.name)
    name = f"[{status}] {base_name}"[:100]
    if not getattr(thread, "archived", False):
        await thread.edit(name=name)
        return
    await thread.edit(name=name, archived=False)
    await thread.edit(archived=True)


class SuggestionActions:
    """Static async methods for managing suggestion configuration."""

    # -- Channel ------------------------------------------------------------

    @staticmethod
    async def get_suggestion_channel_as_list(guild_id: int) -> list:
        config = await get_config(guild_id)
        ch = config.suggestions.get("channel_id")
        return [str(ch)] if ch else []

    @staticmethod
    async def set_suggestion_channel(guild_id: int, channel_id: int) -> bool:
        manager = await get_guild_config_manager()
        return await manager.set_channel(guild_id, 'suggestions', channel_id)

    @staticmethod
    async def clear_suggestion_channel(guild_id: int) -> bool:
        manager = await get_guild_config_manager()
        return await manager.set_channel(guild_id, 'suggestions', None)

    # -- Overview -----------------------------------------------------------

    @staticmethod
    async def get_overview(guild_id: int, bot: Optional[discord.Client] = None) -> Dict[str, Any]:
        """Get suggestion config and stats for the status view.

        When *bot* is provided the overview includes category_distribution and
        top_contributors with resolved display names. Raises when a read fails.
        """
        config = await get_config(guild_id)
        if getattr(config, "_load_failed", False):
            # A failed settings read answers the defaults, which would say "Not set".
            raise RuntimeError("the server's settings could not be read")
        channel_id = config.suggestions.get("channel_id")

        status_breakdown: Dict[str, int] = {}
        category_breakdown: Dict[str, int] = {}
        top_contributors: list[Dict[str, Any]] = []
        total_votes = 0

        # A read that fails is raised, never answered as zeros: the section then says it
        # could not load.
        suggestions_cm = db_manager.get_collection_manager("suggestions_suggestions")
        gid = str(guild_id)

        total_suggestions = await suggestions_cm.count_documents({"guild_id": gid})

        # Status distribution
        for doc in await suggestions_cm.aggregate([
            {"$match": {"guild_id": gid}},
            {"$group": {"_id": "$status", "count": {"$sum": 1}}},
        ]):
            status_breakdown[doc["_id"]] = doc["count"]

        # Category distribution
        for doc in await suggestions_cm.aggregate([
            {"$match": {"guild_id": gid}},
            {"$group": {"_id": "$category", "count": {"$sum": 1}}},
        ]):
            category_breakdown[doc["_id"]] = doc["count"]

        # Top contributors (up to 5, non-anonymous)
        for doc in await suggestions_cm.aggregate([
            {"$match": {"guild_id": gid, "anonymous": False}},
            {"$group": {"_id": "$user_id", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
            {"$limit": 5},
        ]):
            user_id = doc["_id"]
            display = f"User {user_id}"
            if bot and user_id is not None:
                # Stored user ids are strings; discord.py wants ints.
                user = bot.get_user(int(user_id))
                if user:
                    display = user.display_name
            top_contributors.append({"display_name": display, "count": doc["count"]})

        votes_cm = db_manager.get_collection_manager("suggestions_votes")
        # Vote docs key off suggestion_id, not guild_id, so join through this
        # guild's suggestions to count its votes (mirrors the guild-cleanup join).
        suggestion_ids = await suggestions_cm.collection.distinct(
            "suggestion_id", {"guild_id": gid}
        )
        if suggestion_ids:
            total_votes = await votes_cm.count_documents(
                {"suggestion_id": {"$in": suggestion_ids}}
            )

        return {
            "channel_id": channel_id,
            "total_suggestions": total_suggestions,
            "status_breakdown": status_breakdown,
            "category_breakdown": category_breakdown,
            "top_contributors": top_contributors,
            "total_votes": total_votes,
        }

    # -- Picking a suggestion (the Update Status section) --------------------

    @staticmethod
    async def list_suggestions(
        guild_id: int, page: int, page_size: int,
    ) -> Tuple[list, int]:
        """One page of this server's suggestions, newest first, and the total.

        ``page`` counts from 0. Paged in the query (skip and limit), never in memory,
        so a page costs the same however many suggestions the server holds."""
        suggestions_cm = db_manager.get_collection_manager("suggestions_suggestions")
        query = {"guild_id": str(guild_id)}
        total = await suggestions_cm.count_documents(query)
        docs = await suggestions_cm.find_many(
            query, sort=[("created_at", -1)], skip=max(page, 0) * page_size, limit=page_size,
        )
        return list(docs), int(total)

    @staticmethod
    async def get_suggestion(guild_id: int, suggestion_id: str) -> Optional[Dict[str, Any]]:
        """This server's suggestion with exactly this id, or None."""
        suggestions_cm = db_manager.get_collection_manager("suggestions_suggestions")
        return await suggestions_cm.find_one(
            {"guild_id": str(guild_id), "suggestion_id": suggestion_id}
        )

    @staticmethod
    async def get_vote_counts(suggestion_id: str) -> Dict[str, int]:
        """``{vote_type: count}`` for one suggestion; empty when the read fails (the
        counts are extra detail on the panel, never a reason to hide the suggestion)."""
        try:
            votes_cm = db_manager.get_collection_manager("suggestions_votes")
            rows = await votes_cm.aggregate([
                {"$match": {"suggestion_id": suggestion_id}},
                {"$group": {"_id": "$vote_type", "count": {"$sum": 1}}},
            ])
            return {row["_id"]: row["count"] for row in rows}
        except Exception as e:
            logger.warning("Failed to count votes for %s: %s", suggestion_id, e)
            return {}

    @staticmethod
    async def get_suggestion_channel_id(guild_id: int) -> Optional[int]:
        """The configured suggestion channel id, or None. Raises when the settings could not
        be read: the defaults that read answers would say no channel is set."""
        config = await get_config(guild_id)
        if getattr(config, "_load_failed", False):
            raise RuntimeError("the server's settings could not be read")
        channel_id = config.suggestions.get("channel_id")
        return int(channel_id) if channel_id else None

    @staticmethod
    async def get_post_channel_id(
        guild_id: int, suggestion: Dict[str, Any], bot: discord.Client,
    ) -> Optional[int]:
        """The channel a suggestion's post is in, or None.

        The setting can change after a suggestion was posted, so it is asked last: first
        the channel stored with the post, then (a record from before that was stored) the
        channel its discussion thread hangs off. A thread that cannot be read, a deleted
        one included, leaves the setting."""
        thread = None if suggestion.get("channel_id") else await _find_thread(suggestion, bot)
        return await SuggestionActions._post_channel_id(guild_id, suggestion, thread)

    @staticmethod
    async def _post_channel_id(
        guild_id: int, suggestion: Dict[str, Any], thread: Any,
    ) -> Optional[int]:
        """``get_post_channel_id`` for a caller that has looked the thread up already."""
        channel_id = suggestion.get("channel_id") or getattr(thread, "parent_id", None)
        if channel_id:
            return int(channel_id)
        return await SuggestionActions.get_suggestion_channel_id(guild_id)

    # -- Update Status ------------------------------------------------------

    @staticmethod
    async def update_suggestion_status(
        guild_id: int,
        suggestion_id: str,
        status: str,
        admin_id: int,
        reason: str,
        bot: discord.Client,
    ) -> Dict[str, Any]:
        """Update one suggestion's status, its post and its thread name.

        ``suggestion_id`` is the suggestion's full id (the panel picks the suggestion
        from a list, so nobody types an id any more), resolved inside this server by
        one indexed read.

        Returns ``{"success": bool, "message": str}``, and on success ``old_status``, the
        status it replaced (for the change history). A saved status whose post could not
        be found or edited is a success, and the message says the post was not updated.
        """
        short_id = str(suggestion_id)[:8]
        try:
            suggestions_cm = db_manager.get_collection_manager("suggestions_suggestions")

            match = {"guild_id": str(guild_id), "suggestion_id": suggestion_id}
            suggestion = await suggestions_cm.find_one(match)
            if not suggestion:
                return {
                    "success": False,
                    "message": "That suggestion could not be found. It may have been removed.",
                }
            full_id = suggestion["suggestion_id"]
            old_status = suggestion.get("status") or "Pending"

            # Update in DB
            update_doc: Dict[str, Any] = {"status": status, "last_updated_by": str(admin_id)}
            if reason:
                update_doc["status_reason"] = reason
            changed = await suggestions_cm.update_one(match, {"$set": update_doc})
            # Nothing changed: it was deleted since the read above (or the write put back
            # what was there, which the second read tells apart).
            if not changed and not await suggestions_cm.find_one(match):
                return {
                    "success": False,
                    "message": "That suggestion no longer exists, so its status was not changed.",
                }

            # Queue notification for non-anonymous suggestions
            if suggestion and not suggestion.get("anonymous") and suggestion.get("user_id"):
                try:
                    await _queue_status_notification(
                        suggestion["user_id"], full_id, status, reason,
                    )
                except Exception as notif_err:
                    logger.warning("Failed to queue notification: %s", notif_err)

            # Update the suggestion embed in the channel. None: there is no post to update.
            post_updated: Optional[bool] = None
            if suggestion and suggestion.get("message_id"):
                post_updated = False
                # Asked for once: it can say which channel the post is in, and is renamed below.
                thread = await _find_thread(suggestion, bot)
                try:
                    channel_id = await SuggestionActions._post_channel_id(
                        guild_id, suggestion, thread,
                    )
                    channel = bot.get_channel(channel_id) if channel_id else None
                    if channel:
                        message = await channel.fetch_message(int(suggestion["message_id"]))
                        if message and message.embeds:
                            embed = message.embeds[0]
                            # Status field and colour
                            apply_status_to_embed(embed, status)
                            await _edit_status_post(message, embed, status, channel)
                            post_updated = True
                    if not post_updated:
                        logger.warning("The post of suggestion %s could not be found", full_id)
                except Exception as edit_err:
                    logger.error("Failed to update suggestion embed for %s: %s", full_id, edit_err, exc_info=True)

                # Rename thread
                if thread and hasattr(thread, "edit"):
                    try:
                        # Discord allows two renames of a channel per ten minutes and
                        # discord.py waits out the limit, so a third status change in a
                        # row would hold the admin's answer for minutes. The status is
                        # saved and the post edited by now: give the rename a bounded
                        # wait and move on. Cut off between its two steps, an archived
                        # thread is left open, and Discord archives it again by itself.
                        await asyncio.wait_for(
                            _rename_status_thread(thread, status),
                            timeout=_THREAD_RENAME_TIMEOUT,
                        )
                    except asyncio.TimeoutError:
                        logger.warning(
                            "The rename of thread %s for %s did not finish: Discord's rename limit",
                            suggestion["thread_id"], status,
                        )
                    except Exception as thread_err:
                        logger.warning("Could not finish renaming thread %s: %s", suggestion["thread_id"], thread_err)

            logger.info("Admin %s updated suggestion %s to %s", admin_id, short_id, status)
            message_text = f"Updated suggestion `{short_id}` to **{status}**."
            if post_updated is False:
                message_text += " The status is saved, but its post could not be updated."
            return {"success": True, "message": message_text, "old_status": old_status}

        except Exception as e:
            logger.error("Error updating suggestion status: %s", e, exc_info=True)
            # An unexpected failure, so it ends with the support-server line (a
            # "no suggestion found" above is a refusal and does not).
            return {
                "success": False,
                "message": with_support_line("An error occurred while updating the suggestion."),
            }

    # -- Export -------------------------------------------------------------

    @staticmethod
    async def export_suggestions(
        guild_id: int,
        format_type: str,
    ) -> Optional[Tuple[discord.File, int, int]]:
        """Export a guild's suggestions as CSV or JSON, at most ``_EXPORT_LIMIT`` of them:
        a server with more gets its newest ones.

        Returns ``(discord.File, exported, total)`` or ``None`` if there are no
        suggestions; ``exported`` below ``total`` means the export was cut.
        A failure is logged and re-raised rather than returned as ``None``: ``None``
        reads as "nothing to export", which told the admin their suggestions were
        missing when the export had broken. The panel layout's support-aware
        ``on_error`` answers the raised error instead.
        """
        try:
            query = {"guild_id": str(guild_id)}
            total = await count_documents("suggestions_suggestions", query)
            if not total:
                return None

            exported = total
            if total > _EXPORT_LIMIT:
                # The exporter takes a limit but no sort, so the ones to keep are picked
                # here and the exporter is asked for exactly those.
                newest = await list_documents(
                    "suggestions_suggestions", query,
                    sort=[("created_at", -1)], limit=_EXPORT_LIMIT,
                )
                query = {**query, "_id": {"$in": [doc["_id"] for doc in newest]}}
                exported = len(newest)

            file = await export_documents(
                "suggestions_suggestions", query,
                fmt="csv" if format_type == "CSV" else "json",
                filename="suggestions",
                fields=_EXPORT_FIELDS,
                limit=_EXPORT_LIMIT,
            )
            return file, exported, total

        except Exception as e:
            logger.error("Error exporting suggestions: %s", e, exc_info=True)
            raise
