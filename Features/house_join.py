"""The one call behind every "Join a House" button and dropdown option.

The info board, the server guide and the greeting message can each carry a
``house`` action (``b:house:<role id>``, ``g:house:<role id>``,
``gr:house:<role id>``). All three end here, so a press behaves the same on each.

Houses belong to TheHost: whether they are on, whether that role is a house,
whether the member may switch right now, and the sentence the member reads. This
module asks TheHost over IPC and shows the answer. It never gives or removes the
role itself, including when TheHost cannot be reached.
"""

import discord

from ipc import get_client, is_engine_code
from Features.interaction_errors import who
from storage.log import get_logger

logger = get_logger("HouseJoin")

# How long one try at TheHost may take. A join is two role changes and a
# database write, which can take several seconds when Discord is slow, and
# TheHost finishes the join even if this bot stops waiting. So the wait is long:
# giving up early would tell a member nothing happened while their house (and
# their one allowed switch) changed. The press is deferred first, so Discord's
# 3-second window does not apply.
HOUSE_TIMEOUT = 10.0

# The call never ran: nothing changed.
HOUSES_UNAVAILABLE = "Houses is not available right now. Try again in a moment."

# The call may have run: do not claim either way.
HOUSES_UNCLEAR = (
    "I did not get a clear answer about your house. Check `/house info` to see "
    "which house you are in before trying again."
)

# Engine codes that mean TheHost never started the join. Any other unanswered
# outcome (a timeout, a crash on the other side, an unreadable reply) is unknown.
_NOT_RUN = frozenset({
    "unreachable", "not_ready", "unauthorized", "unknown_capability",
    "unknown_service", "bad_request",
})

# TheHost refusing THIS BOT (a wiring fault, worded for a log, not a member).
_REFUSED_CALLER = "not_allowed"

# TheHost's successful answer that changed nothing: the member is already in
# that house. Only the usage count reads it.
_HOUSE_NO_CHANGE = "already_in_house"


async def join_house(interaction: discord.Interaction, role_id: str, *, feature: str) -> None:
    """Ask TheHost to put the clicker in a house, and show its answer.

    ``feature`` is the usage feature the join is counted under (``board``,
    ``guide`` or ``greeting``); it changes nothing the member sees.

    Deferred first: the answer comes from another bot. The key is built from the
    interaction id, so the engine's one retry replays TheHost's first answer
    instead of counting a second switch.

    Three outcomes: TheHost's answer (shown as written), the call never ran
    (``HOUSES_UNAVAILABLE``), or nobody knows (``HOUSES_UNCLEAR``).
    """
    guild = interaction.guild
    member = interaction.user
    if not guild or not isinstance(member, discord.Member):
        await interaction.response.send_message(
            "This action is only available in a server.", ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)

    result = await get_client().call(
        "host",
        "houses.join",
        {"guild_id": str(guild.id), "user_id": str(member.id), "role_id": str(role_id)},
        idempotency_key=f"codex:houses.join:{interaction.id}",
        timeout=HOUSE_TIMEOUT,
    )

    if result.ok:
        text = str(result.data.get("message") or "") or "You are in that house now."
        # Counted once TheHost has made the change. Its "already in that house"
        # answer changed nothing, so it is not. A success carries its code in data.
        if str(result.data.get("code") or "") != _HOUSE_NO_CHANGE:
            from Features.usage_tracking import record_success
            record_success(interaction, feature, "house_join")
    elif (
        result.answered
        and result.reason
        and result.code != _REFUSED_CALLER
        and not is_engine_code(result.code)
    ):
        # TheHost's own refusal, written for the member.
        text = result.reason
    else:
        # No verdict. The role is never handed out from here instead.
        logger.warning(
            f"houses.join ({feature}) got no verdict for {who(interaction)}: "
            f"{result.code or 'no code'} ({result.reason or 'no reason'})"
        )
        not_run = result.code in _NOT_RUN or result.code == _REFUSED_CALLER
        text = HOUSES_UNAVAILABLE if not_run else HOUSES_UNCLEAR

    # The text was written by another service, so it may never ping anyone.
    await interaction.followup.send(
        text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
    )
