"""Tell TheHost that a member answered a daily question, so it can count toward their house.

TheHost owns House Points: whether a vote earns anything, and how much, is its answer
(capability ``houses.activity``). This bot reports only that a first vote was cast, never the
question's text or the option picked, and copies no rule: a server with House Points off
simply gets "worth 0" back.

Nobody waits on the answer, so the report goes into the stored outbox
(``Settings.IpcOutbox``) and is sent within a minute, and again until TheHost answers, for up
to 30 days. It names a member, so the member's erasure and the server wipe take it out.

Only the production application reports, and only for a server TheHost is in.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any, Dict, Optional

from storage.log import get_logger
from storage.settings.production_app import owns_stored_data

logger = get_logger("HouseVote")

PEER = "host"
CAPABILITY = "houses.activity"
KIND = "house_vote"
OUTBOX_KEY = "ipc_outbox"


def _host_is_here(bot: Any, guild_id: Any) -> bool:
    from ipc.settings.bindings import HOST_BOT_ID

    guild = bot.get_guild(int(guild_id))
    return guild is not None and guild.get_member(HOST_BOT_ID) is not None


async def report_first_vote(bot: Any, question_id: Any, user_id: Any, guild_id: Any) -> bool:
    """Queue one first vote. True when it was stored. Never raises: a saved vote must not
    depend on House Points."""
    try:
        if bot is None or not owns_stored_data(bot) or not _host_is_here(bot, guild_id):
            return False
        from ipc import enqueue

        # Hashed, because the key appears in both bots' logs.
        fact = f"{guild_id}:{user_id}:{question_id}"
        stored = await enqueue(
            PEER, CAPABILITY,
            {
                "guild_id": str(guild_id), "user_id": str(user_id), "kind": "question",
                "units": 1, "at": int(time.time()),
            },
            idempotency_key=f"{KIND}:{hashlib.sha256(fact.encode()).hexdigest()[:40]}",
            kind=KIND,
        )
        return stored == "queued"
    except Exception as e:
        logger.error(f"A vote could not be reported for House Points ({type(e).__name__})")
        return False


def member_reports(user_id: Any, guild_id: Optional[Any]) -> Dict[str, Any]:
    """The queued reports about one member, in one server or in all of them."""
    query: Dict[str, Any] = {"kind": KIND, "params.user_id": str(user_id)}
    if guild_id is not None:
        query["params.guild_id"] = str(guild_id)
    return query
