"""The new-account DM limit, stored per server and surviving a restart.

When a too-new account is screened out, the bot DMs it once to explain why
before the kick. A rejoin-loop account would otherwise be DMed on every loop,
so the DMs are limited: at most ``MAX_DMS_PER_HOUR`` in an hour, and an account
that hits that is blocked from further DMs for ``BLOCK_HOURS``. The kick itself
is never limited.

The limit used to live in memory, keyed by user across every server and reset
on every restart, which handed exactly the rejoin-loop accounts it exists for a
fresh allowance. It is now one document per (guild, user) in
``ServerData.DmRateLimits``:

    {guild_id, user_id, window_start, count, blocked_until, total_attempts,
     first_attempt, expire_at}

Every decision is ONE conditional write whose filter states the condition it
relies on, so two joins of the same account deciding at the same moment can
never both take the last slot: the second write finds its condition already
false and moves on to the next case. Nothing is decided from a read alone.

``expire_at`` is a BSON date (``expireAfterSeconds=0`` TTL index): the moment
the document stops carrying any limit. TTL deletion lags, so every filter here
still compares the window and block times itself.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from pymongo.errors import DuplicateKeyError

from storage.log import get_logger
from storage.settings.collections import db_manager

logger = get_logger("DmRateLimits")

#: DMs one account may get from one server in an hour.
MAX_DMS_PER_HOUR = 2
#: How long an account that hit the hourly limit gets no further DMs.
BLOCK_HOURS = 24
#: The window the hourly count runs over.
WINDOW = timedelta(hours=1)

#: How many times a decision is re-tried when the stored state changed under it.
_MAX_ROUNDS = 5

_COLLECTION_KEY = "serverdata_dm_limits"


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    """Stored dates come back naive (UTC) from this client; compare them as UTC."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _blocked_text(remaining: timedelta) -> str:
    return f"Blocked for {remaining.seconds // 3600}h {(remaining.seconds % 3600) // 60}m"


#: Filter clause: no block in force at ``now`` (missing, null, or run out).
def _not_blocked(now: datetime) -> dict:
    return {"$or": [{"blocked_until": None}, {"blocked_until": {"$lte": now}}]}


class DmRateLimitStore:
    """Atomic check-and-count over ``ServerData.DmRateLimits``."""

    def __init__(self, collection=None, *, max_per_hour: int = MAX_DMS_PER_HOUR,
                 block_hours: int = BLOCK_HOURS):
        # Injected in tests; resolved from the shared manager otherwise.
        self._collection = collection
        self.max_per_hour = max_per_hour
        self.block_hours = block_hours

    @property
    def _col(self):
        if self._collection is not None:
            return self._collection
        return db_manager.get_collection_manager(_COLLECTION_KEY)

    async def claim(self, guild_id, user_id, *, now: Optional[datetime] = None) -> Tuple[bool, str]:
        """Take one DM slot for this account in this server, or say why not.

        Returns ``(True, "Within limits")`` when a DM may be sent (the slot is
        already counted), ``(False, "Rate limit exceeded")`` when this attempt is
        the one that hit the limit and started the block, and
        ``(False, "Blocked for Xh Ym")`` while a block is in force.
        """
        now = now or datetime.now(timezone.utc)
        col = self._col
        key = {"guild_id": str(guild_id), "user_id": str(user_id)}
        window_floor = now - WINDOW
        window_end = now + WINDOW
        block_end = now + timedelta(hours=self.block_hours)

        for _ in range(_MAX_ROUNDS):
            # A block in force answers first: a rejoin loop mostly lands here.
            doc = await col.find_one(key)
            blocked_until = _aware((doc or {}).get("blocked_until"))
            if blocked_until is not None and blocked_until > now:
                await col.update_one(key, {"$inc": {"total_attempts": 1}})
                return False, _blocked_text(blocked_until - now)

            if doc is None:
                # First DM this account has ever been due from this server.
                try:
                    await col.create_one({
                        **key,
                        "window_start": now,
                        "count": 1,
                        "blocked_until": None,
                        "total_attempts": 1,
                        "first_attempt": now,
                        "expire_at": window_end,
                    })
                    return True, "Within limits"
                except DuplicateKeyError:
                    continue  # another join created it a moment ago; decide again

            # A free slot in the current hour.
            if await col.update_one(
                {**key, "window_start": {"$gt": window_floor},
                 "count": {"$lt": self.max_per_hour}, **_not_blocked(now)},
                {"$inc": {"count": 1, "total_attempts": 1},
                 "$max": {"expire_at": window_end}},
            ):
                return True, "Within limits"

            # The last window is over (or never started): a fresh hour.
            if await col.update_one(
                {**key, **_not_blocked(now),
                 "$and": [{"$or": [{"window_start": None},
                                   {"window_start": {"$lte": window_floor}}]}]},
                {"$set": {"window_start": now, "count": 1, "blocked_until": None},
                 "$inc": {"total_attempts": 1},
                 "$max": {"expire_at": window_end}},
            ):
                return True, "Within limits"

            # This hour is used up: this attempt starts the block.
            if await col.update_one(
                {**key, "window_start": {"$gt": window_floor},
                 "count": {"$gte": self.max_per_hour}, **_not_blocked(now)},
                {"$set": {"blocked_until": block_end},
                 "$inc": {"total_attempts": 1},
                 "$max": {"expire_at": block_end}},
            ):
                logger.warning(
                    f"User {user_id} hit the new-account DM limit in guild {guild_id}, "
                    f"blocked for {self.block_hours} hours"
                )
                return False, "Rate limit exceeded"
            # The state moved between the read and the writes; decide again.

        # Out of rounds means constant contention on one account. Not sending a
        # DM is the safe answer; the kick goes ahead regardless.
        logger.warning(f"DM limit for user {user_id} in guild {guild_id} undecided; not sending")
        return False, "Rate limit busy"

    async def release(self, guild_id, user_id) -> None:
        """Give back a slot whose DM was never delivered (DMs closed, or an error).

        Only a DM that actually reached the member counts against the limit, as
        it always has. Never takes the count below zero.
        """
        await self._col.update_one(
            {"guild_id": str(guild_id), "user_id": str(user_id), "count": {"$gt": 0}},
            {"$inc": {"count": -1}},
        )

    async def get(self, guild_id, user_id) -> Optional[dict]:
        """The stored state for one account in one server (for display and tests)."""
        return await self._col.find_one({"guild_id": str(guild_id), "user_id": str(user_id)})
