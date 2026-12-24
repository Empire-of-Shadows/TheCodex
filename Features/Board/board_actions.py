"""
Info Board Action Registry & Dispatcher

Named action system for info board component interactions.

All custom_ids use the "b:" prefix. The guide uses "g:", the greeting uses "gr:",
and WYR uses "wyr:" - every decoder matches its prefix WITH the colon, so none of
them collide.

Unlike the greeting's fixed VALID_ACTIONS registry, a board button's main action
points at a *response the admin authored themselves*: a named Components v2 layout
stored alongside the board. That is the whole point of the feature - the extra
information a click reveals is content, not code.

Encodings:
    b:r:<response_id>   send the named response, privately
    b:channel:<id>      point the clicker at a channel
    b:role:<id>         toggle a self-assignable role on the clicker
    b:house:<id>        ask TheHost to put the clicker in that house (see below)
    b:_select          the board's dropdown; the action rides in the option value

Link buttons carry a URL instead of a custom_id and never reach this module.

The ``house`` action is the one that is not this bot's to decide. Houses belong
to TheHost: whether they are on, whether that role is a house, whether the
member may switch right now, and the sentence the member reads. This module
asks TheHost over IPC and shows the answer. It never gives or removes the role
itself, including when TheHost cannot be reached.
"""

from typing import Optional, Tuple

import discord

from storage.log import get_logger
from Features.interaction_errors import send_unexpected_failure
from commands.help.help_content import SUPPORT_LINE
from Features.role_safety import blocked_role_reason, is_blocked
from ipc import get_client, is_engine_code
from storage.permissions.guard import GuardRefused, guarded, note_refusal
from utils.component_builders import strip_duplicate_suffix

logger = get_logger("BoardActions")

_PREFIX = "b"

# Board actions that a button or a select option can carry. Kept as a set (not a
# handler-bearing registry like the greeting's) because each one's behaviour is
# parameterised by the target, not by a distinct hardcoded handler.
VALID_ACTIONS = {"reply", "channel", "role", "house"}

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

# A role button pressed on a message whose board no longer exists.
BOARD_GONE_NO_ROLE = (
    "This board is no longer set up, so it cannot give roles. "
    "Ask a server admin to post it again."
)

# A role button pressed on an older copy of the board, for a role the board no longer
# offers.
BOARD_ROLE_REMOVED = (
    "This board no longer offers that role. Use the latest copy of the board, "
    "or ask a server admin."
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

CUSTOM_ID_SELECT = f"{_PREFIX}:_select"


# ─────────────────────────────────────────────────────────────────────────────
# Custom ID Encoding / Decoding
# ─────────────────────────────────────────────────────────────────────────────

def encode_reply(response_id: str) -> str:
    """Encode a private-reply action: ``b:r:<response_id>``."""
    return f"{_PREFIX}:r:{response_id}"


def encode_channel(channel_id: str) -> str:
    """Encode a channel-pointer action: ``b:channel:<channel_id>``."""
    return f"{_PREFIX}:channel:{channel_id}"


def encode_role(role_id: str) -> str:
    """Encode a role-toggle action: ``b:role:<role_id>``."""
    return f"{_PREFIX}:role:{role_id}"


def encode_custom_id(action: str, target: str) -> str:
    """Encode any board action + target into a custom_id.

    Used by both the renderer and the schema validator, so the validator measures
    exactly the string Discord will receive.
    """
    if action == "reply":
        return encode_reply(target)
    if action == "channel":
        return encode_channel(target)
    if action == "role":
        return encode_role(target)
    return f"{_PREFIX}:{action}:{target}"


def decode_custom_id(raw: str) -> Tuple[Optional[str], Optional[str]]:
    """Decode a custom_id into (action, target).

    Returns:
        ("reply", response_id)   for b:r:<response_id>
        ("channel", channel_id)  for b:channel:<channel_id>
        ("role", role_id)        for b:role:<role_id>
        ("house", role_id)       for b:house:<role_id>
        ("_select", None)       for b:_select
        (None, None)             if this is not a board custom_id

    A repeat number added by the renderer (``b:r:faq~2``) is ignored, so every
    copy of a button does the same thing.
    """
    if not raw.startswith(f"{_PREFIX}:"):
        return None, None
    rest = strip_duplicate_suffix(raw)[len(_PREFIX) + 1:]

    if rest.startswith("r:"):
        return "reply", rest[2:]
    if rest.startswith("channel:"):
        return "channel", rest[8:]
    if rest.startswith("role:"):
        return "role", rest[5:]
    if rest.startswith("house:"):
        return "house", rest[6:]
    if rest == "_select":
        return "_select", None

    return None, None


def encode_select_value(action: str, target: str) -> str:
    """Encode a select option value as ``<action>:<target>``."""
    return f"{action}:{target}"


def decode_select_value(value: str) -> Tuple[str, str]:
    """Decode a select option value into (action, target).

    Defaults to a reply action when the value carries no action prefix, so a
    bare response id still resolves.
    """
    if ":" in value:
        action, target = value.split(":", 1)
    else:
        action, target = "reply", value
    return action, target


# ─────────────────────────────────────────────────────────────────────────────
# Handlers
# ─────────────────────────────────────────────────────────────────────────────

async def _handle_reply(interaction: discord.Interaction, response_id: str) -> None:
    """Send the named response layout, privately, to whoever clicked."""
    from Features.Board.board_renderer import BoardRenderer
    from Features.Board.board_store import board_store

    board_data = await board_store.get_board(interaction.guild.id)
    if not board_data:
        await interaction.response.send_message(
            "This board is no longer set up.", ephemeral=True
        )
        return

    response = board_store.find_response(board_data, response_id)
    if response is None:
        # The board was re-saved without this response while the old message was
        # still on screen. Say so plainly rather than failing silently.
        logger.warning(
            f"Board response '{response_id}' not found for guild {interaction.guild.id}"
        )
        await interaction.response.send_message(
            "That option is no longer available. The board may have been updated - "
            "try again from the latest message.",
            ephemeral=True,
        )
        return

    layout = BoardRenderer.render_response(
        response, board_data, guild=interaction.guild, member=interaction.user
    )
    await interaction.response.send_message(view=layout, ephemeral=True)
    # Counted only once the reply is shown: a board that is gone or an option that no
    # longer exists is not a use.
    from Features.usage_tracking import record_success
    record_success(interaction, "board", "action")


async def _handle_channel(interaction: discord.Interaction, channel_id: str) -> None:
    """Point the clicker at a channel."""
    await interaction.response.send_message(
        f"Head over to <#{channel_id}>!", ephemeral=True
    )


async def _handle_role(interaction: discord.Interaction, role_id: str) -> None:
    """Toggle a self-assignable role on the clicker."""
    guild = interaction.guild
    member = interaction.user
    if not guild or not isinstance(member, discord.Member):
        await interaction.response.send_message(
            "This action is only available in a server.", ephemeral=True
        )
        return

    try:
        role = guild.get_role(int(role_id))
    except (TypeError, ValueError):
        role = None
    if not role:
        await interaction.response.send_message(
            "That role no longer exists.", ephemeral=True
        )
        return

    # Both role changes run under the permission guard (feature "board"): Manage Roles,
    # an integration-managed role and the role's place below the bot's top role are
    # checked from the cache first, and a skip or Discord's refusal is recorded for the
    # admin. The member reads the same sentence either way (GuardRefused joins the
    # Forbidden branch). A removal never clears the incident: taking a role away says
    # nothing about whether the bot can give one. The incident writes run in the
    # background (defer_incidents=True, 2026-12-21), so the member's answer never waits
    # on the database; Codex.py drains them at shutdown. Each role keeps its own
    # incident (target=role, the manifest's per_target, owner ruling 2026-12-21), so one
    # role working never closes another role's failure.
    from Features.usage_tracking import record_success
    try:
        if role in member.roles:
            taken = await guarded(
                guild, "board",
                lambda: member.remove_roles(role, reason="Info board role toggle"),
                role=role, role_use="remove", where="info board role button",
                clear_on_success=False, defer_incidents=True, target=role,
            )
            if taken.refused:
                raise GuardRefused(taken)
            record_success(interaction, "board", "role_removed")
            await interaction.response.send_message(
                f"Removed **{role.name}** from you.", ephemeral=True
            )
        else:
            # A reset (Delete Server Data), a deleted board or an edited one changes
            # the stored board but cannot change the message already posted, so its
            # buttons stay on screen with their role ids in them. A role is given only
            # while it is still a role button on the stored board (owner ruling
            # 2026-12-23, "a reset should stop them"; tightened the same day after the
            # commit's security review: any board at all was not enough, an old message
            # could still hand out a role the admin had taken off the board). Taking a
            # role back off, above, stays possible.
            from Features.Board.board_store import board_store, role_button_targets
            board_data = await board_store.get_board(guild.id)
            if not board_data:
                await interaction.response.send_message(BOARD_GONE_NO_ROLE, ephemeral=True)
                return
            if str(role.id) not in role_button_targets(board_data):
                await interaction.response.send_message(BOARD_ROLE_REMOVED, ephemeral=True)
                return
            if is_blocked(role, where="info board"):
                # The member keeps this sentence; the admin gets the same refusal as a
                # permission incident (the manifest's verdict for the role, 2026-12-21).
                await note_refusal(guild, "board", role=role, where="info board role button",
                                   defer_incidents=True, target=role)
                await interaction.response.send_message(blocked_role_reason(role), ephemeral=True)
                return
            given = await guarded(
                guild, "board",
                lambda: member.add_roles(role, reason="Info board role toggle"),
                role=role, role_use="assign", where="info board role button",
                defer_incidents=True, target=role,
            )
            if given.refused:
                raise GuardRefused(given)
            record_success(interaction, "board", "role_added")
            await interaction.response.send_message(
                f"Gave you **{role.name}**!", ephemeral=True
            )
    except (discord.Forbidden, GuardRefused):
        await interaction.response.send_message(
            "I don't have permission to manage that role.", ephemeral=True
        )
    except discord.HTTPException as e:
        logger.error(f"Board role toggle error: {e}", exc_info=True)
        await interaction.response.send_message(
            f"Something went wrong managing the role.\n\n{SUPPORT_LINE}", ephemeral=True
        )


async def _handle_house(interaction: discord.Interaction, role_id: str) -> None:
    """Ask TheHost to put the clicker in a house, and show its answer.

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
            record_success(interaction, "board", "house_join")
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
            f"houses.join got no verdict for guild {guild.id}: "
            f"{result.code or 'no code'} ({result.reason or 'no reason'})"
        )
        not_run = result.code in _NOT_RUN or result.code == _REFUSED_CALLER
        text = HOUSES_UNAVAILABLE if not_run else HOUSES_UNCLEAR

    # The text was written by another service, so it may never ping anyone.
    await interaction.followup.send(
        text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
    )


_HANDLERS = {
    "reply": _handle_reply,
    "channel": _handle_channel,
    "role": _handle_role,
    "house": _handle_house,
}


# ─────────────────────────────────────────────────────────────────────────────
# Dispatcher
# ─────────────────────────────────────────────────────────────────────────────

async def dispatch_board_interaction(interaction: discord.Interaction) -> bool:
    """Route a board component interaction to its handler.

    Returns True if handled, False if the custom_id isn't ours.

    A posted board outlives every restart, so routing deliberately happens here -
    by custom_id prefix on the raw interaction - rather than through a registered
    persistent View. Nothing needs re-registering when the bot comes back up.
    """
    if interaction.type != discord.InteractionType.component:
        return False

    raw_id = interaction.data.get("custom_id", "")
    action, target = decode_custom_id(raw_id)
    if action is None:
        return False

    # The dropdown carries its action in the chosen value, not the custom_id.
    if action == "_select":
        values = interaction.data.get("values", [])
        if not values:
            return False
        action, target = decode_select_value(values[0])

    handler = _HANDLERS.get(action)
    if handler is None:
        logger.warning(f"Board action '{action}' has no handler")
        return False

    # A raw on_interaction listener never reaches a view's on_error, so this is
    # the only thing between an exception and a bare "This interaction failed".
    try:
        await handler(interaction, target)
    except Exception as e:
        await send_unexpected_failure(interaction, e, f"board action {action!r}")

    return True
