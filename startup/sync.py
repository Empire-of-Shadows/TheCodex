"""
Startup sync seam for TheCodex (bot-owned, NOT vendored).

The generic cog-loading machinery (discovery, priority/parallel loading, attribute
attachment, command-table logging) lives in the vendored runtime engine at
``startup/loader.py``. This file supplies only what is Codex-specific: the cog
discovery roots, the quiet handler for mention-prefix text, and
``attach_databases()`` (which managers exist and how they wire onto the bot).
There are no prefix commands: the owner-only ``load_cogs`` mention command was
removed 2026-11-08 (fleet rule: slash commands only). ``Codex.py`` keeps importing ``load_cogs`` / ``attach_databases`` /
``log_all_commands`` from here.
"""

from discord.ext import commands

from startup.bot import bot, s
from startup.loader import (  # noqa: F401 - log_all_commands is re-exported for Codex.py
    attach_attribute,
    load_cogs as _engine_load_cogs,
    log_all_commands,
)
from storage.log import get_logger

logger = get_logger("Sync")


# Cog discovery roots. Priority cogs load first (sequential) for DB-dependent setup;
# the rest load in parallel for a faster boot.
COG_DIRECTORIES = ["./commands", "./admin", "./Features"]
PRIORITY_COG_DIRECTORIES: list[str] = []


async def load_cogs():
    """Load all cogs from the configured directories (engine loader)."""
    await _engine_load_cogs(bot, COG_DIRECTORIES, PRIORITY_COG_DIRECTORIES)


async def on_command_error(ctx: commands.Context, error: commands.CommandError):
    """Quiet handler for the mention-prefix text command surface.

    ``when_mentioned`` makes every message that starts with a bot mention a
    text-command attempt, and the guide answers exactly those messages - so
    "@TheCodex rules" is a normal guide question, not a failed command. The
    library default logged each one as an error with a traceback.
    """
    if isinstance(error, commands.CommandNotFound):
        return
    logger.error(f"Text command {ctx.invoked_with!r} failed: {error}", exc_info=error)


bot.add_listener(on_command_error, "on_command_error")


async def attach_databases():
    """
    Initialize and attach the DB-dependent managers onto the bot instance.
    Groups successfully attached (`✅`) and failed (`❌`) attributes in one log.
    """
    success_logs = [f"{s}🔄 Starting database attachment process...\n"]
    failed_logs = []

    try:
        # Initialize DatabaseManager first (all other managers depend on it)
        from storage.settings.collections import db_manager
        try:
            await db_manager.initialize()
            result, is_success = await attach_attribute(bot, "db_manager", db_manager)
            (success_logs if is_success else failed_logs).append(result)
        except Exception as db_error:
            failed_logs.append(f"{s}❌ db_manager → Error: {db_error}\n")
            raise  # Can't continue without db_manager

        # Per-user data-collection opt-out. Account-wide (not per-guild) and read on
        # every user-keyed write path, so it is a short-TTL cache rather than a query
        # per event. ``is_opted_out(user_id, key)`` already ORs in the "all" master
        # switch - no caller needs to check that separately.
        try:
            from storage.services import UserPreferenceCache
            privacy_prefs = UserPreferenceCache(
                db_manager.get_collection_manager("settings_user_privacy"),
                flags_field="features",
                keys=("wyr", "suggestions", "boosts", "member_snapshot"),
                global_key="all",
            )
            result, is_success = await attach_attribute(bot, "privacy_prefs", privacy_prefs)
            (success_logs if is_success else failed_logs).append(result)
            # A member saving on the dashboard (another process) changes Settings.UserPrivacy
            # behind this cache's back. The change event carries only the Mongo _id, so the
            # whole cache is emptied (one small entry per recently seen member). Fires only
            # while the key is in bindings.WATCHED_COLLECTIONS and a change stream is live;
            # otherwise the 60 s TTL stays the bound.
            db_manager.add_change_listener(
                "settings_user_privacy", lambda key, change: privacy_prefs.invalidate_all())
        except Exception as privacy_error:
            failed_logs.append(f"{s}❌ privacy_prefs → Error: {privacy_error}\n")

        # Guild snapshot service (snapshots discord objects into the ServerData collections)
        try:
            from storage.discord import create_guild_snapshot_service, GuildSnapshotConfig

            privacy_collection = db_manager.get_collection_manager("settings_user_privacy")

            async def _snapshot_opt_outs(guild):
                """Members who asked to be left out of the member snapshot.

                One query per snapshot, not one per member. The opt-out is
                account-wide, so the guild is not part of the filter; either the
                member-snapshot flag or the "all" master switch is enough. The
                engine logs and ignores a failure here, so a snapshot never breaks
                because this could not be read.
                """
                docs = await privacy_collection.find_many(
                    {"$or": [
                        {"features.member_snapshot": True},
                        {"features.all": True},
                    ]},
                    projection={"user_id": 1},
                )
                return {str(doc["user_id"]) for doc in docs if doc.get("user_id")}

            guild_snapshots = create_guild_snapshot_service(
                db_manager, config=GuildSnapshotConfig(timezone="America/Chicago"),
                member_exclude=_snapshot_opt_outs)
            result, is_success = await attach_attribute(bot, "guild_snapshots", guild_snapshots)
            (success_logs if is_success else failed_logs).append(result)
        except Exception as snapshot_error:
            failed_logs.append(f"{s}❌ guild_snapshots → Error: {snapshot_error}\n")

        # Unified GuildConfigManager (structured config + flat settings)
        try:
            from storage.settings.config_manager import get_guild_config_manager
            guild_config_manager = await get_guild_config_manager(db_manager)
            result, is_success = await attach_attribute(bot, "guild_config_manager", guild_config_manager)
            (success_logs if is_success else failed_logs).append(result)

            result, is_success = await attach_attribute(bot, "storage_config_manager", guild_config_manager)
            (success_logs if is_success else failed_logs).append(result)
        except Exception as config_error:
            failed_logs.append(f"{s}❌ guild_config_manager / storage_config_manager → Error: {config_error}\n")

        try:
            from storage.usage import UsageCounter
            usage_counter = UsageCounter(db_manager.get_collection_manager("usage_daily"))
            result, is_success = await attach_attribute(bot, "usage_counter", usage_counter)
            (success_logs if is_success else failed_logs).append(result)
        except Exception as usage_error:
            failed_logs.append(f"{s}❌ usage_counter → Error: {usage_error}\n")
    except Exception as e:
        failed_logs.append(f"{s}❌ Encountered a critical error during database attachment → {e}\n")

    if failed_logs:
        failed_logs.insert(0, f"{s}❌ Failed to attach the following attributes:\n")
    if success_logs:
        success_logs.insert(1 if failed_logs else 0, f"{s}✅ Successfully attached the following attributes:\n")

    final_log = failed_logs + success_logs
    logger.info("\n" + "".join(final_log) + f"{s}✅ Database attachment process completed.\n")
