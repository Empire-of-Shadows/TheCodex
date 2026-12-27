"""Daily removal of the snapshot rows of members who left about six months ago.

``ServerData.Members`` holds one row per member, refreshed (``updated_at``) by every member
snapshot. Nothing marks a departure: a leaver's row simply stops being refreshed. The
dashboard overview counts "left in 30 days" and six months of joins from those rows, so a
row is kept for that long and then removed (owner ruling 2026-12-27).

"Long ago" is measured against that server's own NEWEST refresh, never against the clock
alone: after an outage every row is old, and none of them says anything about who left.
A member the bot can see in the server right now is never touched, however old their row is
(a member who turned the snapshot off is still there, with a row nothing refreshes).

Deletes stored data, so it runs only in the production application (``owns_stored_data``).
Logs counts only, never a member.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from discord.ext import commands, tasks

from storage.log import get_logger
from storage.settings.collections import db_manager
from storage.settings.production_app import owns_stored_data

logger = get_logger("DepartedMemberCleanup")

#: The dashboard overview counts joins from the first day of the month five months back, and
#: six calendar months are at most 184 days (July to December, for one). Never shorter.
DEPARTED_ROW_KEPT = timedelta(days=184)

#: Rows per delete. Who is in the server is asked again before each one.
DELETE_BATCH = 500


def _utc(value: datetime) -> datetime:
    """The database hands dates back without a zone; they are UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _in_server(guild: Any, stored_id: Any) -> bool:
    """Whether a row's member is in the server now. An id that cannot be read is kept."""
    if not str(stored_id).isdigit():
        return True
    return guild.get_member(int(stored_id)) is not None


def _member_list_known(guild: Any) -> bool:
    """False for a server Discord reports unavailable or whose member list is not fully
    loaded: "not in the list" would then not mean "gone"."""
    return not getattr(guild, "unavailable", False) and bool(guild.chunked)


async def remove_departed_rows(guild: Any, members: Any) -> int:
    """Delete one server's rows of members gone for longer than ``DEPARTED_ROW_KEPT``.

    Returns how many went. Does nothing while the member list is not known.
    """
    if not _member_list_known(guild):
        return 0
    gid = str(guild.id)
    newest_rows = await members.find_many(
        {"guild_id": gid}, projection={"updated_at": 1}, sort=[("updated_at", -1)], limit=1
    )
    newest = newest_rows[0].get("updated_at") if newest_rows else None
    if not isinstance(newest, datetime):
        return 0
    # A stamp from a clock that ran ahead must not bring the limit forward.
    cutoff = min(_utc(newest), datetime.now(timezone.utc)) - DEPARTED_ROW_KEPT

    old = await members.find_many(
        {"guild_id": gid, "updated_at": {"$lt": cutoff}}, projection={"id": 1}
    )
    ids = [row["id"] for row in old if row.get("id") is not None]
    removed = 0
    for start in range(0, len(ids), DELETE_BATCH):
        if not _member_list_known(guild):
            break
        gone = [mid for mid in ids[start:start + DELETE_BATCH] if not _in_server(guild, mid)]
        if gone:
            # The age is part of the delete too: a member who came back and was
            # refreshed since the read keeps their row.
            removed += await members.delete_many(
                {"guild_id": gid, "id": {"$in": gone}, "updated_at": {"$lt": cutoff}}
            )
    return removed


async def sweep_departed_members(bot: Any, members: Any) -> int:
    """One pass over every server the bot is in. Returns how many rows went."""
    if not owns_stored_data(bot):
        return 0
    removed = failed = skipped = 0
    for guild in list(bot.guilds):
        if not _member_list_known(guild):
            skipped += 1
            continue
        try:
            removed += await remove_departed_rows(guild, members)
        except Exception as e:
            failed += 1
            logger.error(
                f"Departed member cleanup failed for guild {guild.id} ({type(e).__name__}); "
                f"tried again tomorrow"
            )
    logger.info(f"Departed member cleanup: {removed} rows removed, {failed} servers failed, "
                f"{skipped} skipped (member list not loaded)")
    return removed


class DepartedMemberCleanupTask(commands.Cog):
    """Runs ``sweep_departed_members`` at startup and once a day after that."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.cleanup_departed_members.start()

    def cog_unload(self):
        self.cleanup_departed_members.cancel()

    @tasks.loop(hours=24)
    async def cleanup_departed_members(self):
        try:
            await sweep_departed_members(
                self.bot, db_manager.get_collection_manager("serverdata_members")
            )
        except Exception as e:
            # An error that escaped would end the loop until the next restart.
            logger.error(f"Departed member cleanup failed ({type(e).__name__})")

    @cleanup_departed_members.before_loop
    async def before_cleanup(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(DepartedMemberCleanupTask(bot))
