"""
Delete Server Data - the admin panel entry that empties this server's stored data.

Owner-approved 2026-12-22. One entry in the Main Configurations group of
``/admin panel``: it deletes what this bot stores for the server the admin is in
(what is kept is listed below) and puts every setting back to its default, so Would You Rather, New Members
Processing, Member Suggestions, the Guide, the trackers and Panel Access Roles all end
up off or unset. The bot stays in the server.

What is deleted is the departed-server wipe's own list. ``GuildEventHandler.
reset_guild_data`` (Features/NewMembers/joining.py) runs ``_cleanup_guild_data``, the
one list, and then sets the server up the way a rejoin does (default config, the
handler's cache). So the rule "new stored state goes in the wipe" covers this entry
too, with nothing to keep in step here. Kept, as the wipe keeps them: the admin audit
log (``settings_audit_log``) and each member's own privacy choices
(``settings_user_privacy``). Members' suggestion totals (``suggestions_userstats``, one
row per account across servers) and questions already promoted to the shared bank stay
too. Messages already posted in Discord are not removed.

The node is the engine's ``scoped_guild_action`` with ``runner=``, ``pre_check=`` and
``audit_action=`` (see ``admin/actions/structure/scoped.py``):

- only a member with Discord's Manage Server permission may run it, checked when the
  entry is picked, when Confirm is pressed and again on the typed form's own submit
  (panel access through a Panel Access Role is not enough);
- the admin confirms by typing the server id;
- a delete that did not finish is reported as a failure and audited as not completed
  (some data may already be gone), never as done;
- after a delete that went through, one audit entry is written through the panel's
  normal audit path.

Besides the delete and the set-up, the runner refreshes what other features keep in
memory for the server (``_refresh_feature_memory``), so each reads the defaults right
away: the guild directory row a join writes, the daily Would You Rather and drops
schedules, the guide cache, and the permission incident store's memory.
"""

from __future__ import annotations

from typing import Any, Dict

import discord

from storage.log import get_logger
from storage.settings.layout import describe, label

from ..auth import manage_guild_pre_check_saying
from ..views.panel_engine import PanelNode
from .structure import scoped_guild_action

logger = get_logger("ServerDataNodes")

NODE_KEY = "delete_server_data"
NODE_LABEL = label(NODE_KEY)

# The option text under the entry on the front-screen select (Discord caps it at 100),
# the layout's description (round J1).
NODE_DESCRIPTION = describe(NODE_KEY)

# The features the text names, as the layout names them (round J5, 2026-12-25).
_STAY_OFF = ", ".join(label(path) for path in (
    "wyr_settings", "new_members", "wyr_settings/wyr_questions/wyr_submissions",
    "guide_settings"))

CONFIRM_TEXT = (
    "This deletes what this bot stores for this server: every setting, daily "
    "questions, their votes and leaderboards, suggestions and their votes, members' "
    "gamertags, the guide, "
    "the info board, color sets, booster and drop records, saved embed drafts, and the "
    "server's stored member, channel and usage records.\n\n"
    "Every setting goes back to its default, so features switch off. "
    f"{_STAY_OFF} and {label('trackers')} stay off "
    f"until they are set up again, and {label('admin_roles')} are cleared.\n\n"
    "Kept: the change history, each member's own privacy choices, members' suggestion "
    "totals (they are counted per account, not per server), questions moved to the shared "
    "question bank, and messages already posted in Discord.\n\n"
    "This cannot be undone."
)

SUCCESS_TEXT = (
    "This server's stored data has been deleted, apart from what the confirmation listed as "
    "kept, and every setting is back to its default. Features stay off until you set them up "
    "again."
)

FAILURE_TEXT = (
    "Not all of this server's data could be deleted. Some of it may already be gone. "
    f"Run **{NODE_LABEL}** again to finish; anything already deleted is skipped."
)

PRE_CHECK_SENTENCE = (
    "Only members with the **Manage Server** permission can delete this server's data."
)

AUDIT_ACTION = "delete"
AUDIT_VALUE = "all server data deleted, settings back to defaults"


async def _refresh_feature_memory(guild: discord.Guild, bot: Any) -> None:
    """Make every feature that keeps per-server memory read the defaults right away.

    Each step stands alone and never raises: a memory refresh that fails is logged and
    must not hide whether the delete itself went through."""
    gid = guild.id

    # The guild directory row (deleted by the wipe list), written back as a join writes
    # it. The cog's own join handler gates it to the production application.
    try:
        usage = bot.get_cog("UsageTracking") if bot is not None else None
        if usage is not None:
            await usage.on_guild_join(guild)
    except Exception:
        logger.exception(f"Guild directory set-up after Delete Server Data failed for guild {gid}")

    # The daily Would You Rather and drops schedules remember "already handled today".
    for cog_name in ("WYR", "PrimeDrops"):
        try:
            cog = bot.get_cog(cog_name) if bot is not None else None
            forget = getattr(cog, "forget_guild", None)
            if forget is not None:
                forget(gid)
        except Exception:
            logger.exception(f"{cog_name} schedule memory not cleared for guild {gid}")

    # The next question asks for the guide again; its cached copy and search index go now.
    try:
        from Features.Guide.guide import guide_manager  # lazy, as guide_actions does

        guide_manager.invalidate_cache(gid)
    except Exception:
        logger.exception(f"Guide cache not cleared for guild {gid}")

    # The permission incident store remembers which incidents it already wrote.
    try:
        from storage.settings.incidents import get_incidents

        store = get_incidents.store
        if store is not None:
            await store.forget_guild(gid)
    except Exception:
        logger.exception(f"Permission incident memory not cleared for guild {gid}")


async def _reset_server(guild: discord.Guild, interaction: discord.Interaction) -> Dict[str, Any]:
    """The checked path's runner: delete, set up again, refresh memory, report.

    ``ok`` is the wipe list's own answer, so a delete that stopped part way is never
    reported as done. The set-up and the memory refresh run either way, as the wipe's
    rejoin path sets up a part-wiped server."""
    from Features.NewMembers.joining import guild_handler  # lazy, as greeting_nodes does

    done = await guild_handler.reset_guild_data(guild)
    await _refresh_feature_memory(guild, getattr(guild_handler, "bot", None))
    if not done:
        return {"ok": False, "message": FAILURE_TEXT}
    logger.info(f"Delete Server Data finished for guild {guild.id} (by user {interaction.user.id})")
    return {"ok": True, "message": SUCCESS_TEXT, "audit": AUDIT_VALUE}


def build_delete_server_data_node() -> PanelNode:
    """The Delete Server Data entry for MAIN_PANEL (under the Danger Zone divider, which
    the settings layout gives it)."""
    node = scoped_guild_action(
        NODE_KEY,
        label=NODE_LABEL,
        runner=_reset_server,
        typed_confirm=lambda guild: str(guild.id),
        confirm_text=CONFIRM_TEXT,
        description=NODE_DESCRIPTION,
        pre_check=manage_guild_pre_check_saying(PRE_CHECK_SENTENCE),
        audit_action=AUDIT_ACTION,
    )
    return node
