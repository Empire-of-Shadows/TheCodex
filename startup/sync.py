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

# What the member snapshot (ServerData.Members) stores, beside the store's own updated_at:
# the fields something reads, and the member's names and roles (owner ruling 2026-12-27).
# No avatar link: its one reader, the main site's avatar strip, was removed that day.
# The privacy policy, the Privacy page and /privacy list exactly these; a field added here
# is stored about every member, so change those texts with it (test_privacy_texts.py).
MEMBER_SNAPSHOT_FIELDS = (
    "guild_id", "id", "username", "global_name", "display_name", "roles",
    "bot", "joined_at",
)


def guild_snapshot_config():
    """The snapshot engine's settings for this bot: the fields above, and channels stored
    without the members in them (who is in a voice channel, a permission set for a member)."""
    from storage.discord import GuildSnapshotConfig

    return GuildSnapshotConfig(
        timezone="America/Chicago", member_fields=MEMBER_SNAPSHOT_FIELDS,
        store_channel_members=False)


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

        # Per-user data-collection opt-out, account-wide (``features``) and per server
        # (``guilds.<guild id>``). Read on every user-keyed write path, so it is a
        # short-TTL cache rather than a query per event.
        # ``is_opted_out(user_id, key, guild_id=)`` already ORs in the "all" master
        # switch and, given the server, that server's own choices - so every caller
        # must name the server it is acting in. A read that fails answers "opted out"
        # (``unknown_opts_out``): while the choices are unknown, nothing is collected. For
        # the next 15 s (the engine's ``unknown_window``) nobody else waits on the database
        # that just failed either; then it is asked again.
        try:
            from storage.services import UserPreferenceCache
            privacy_prefs = UserPreferenceCache(
                db_manager.get_collection_manager("settings_user_privacy"),
                flags_field="features",
                keys=("wyr", "suggestions", "boosts", "member_snapshot"),
                global_key="all",
                unknown_opts_out=True,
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
            from storage.discord import create_guild_snapshot_service

            privacy_collection = db_manager.get_collection_manager("settings_user_privacy")

            async def _snapshot_opt_outs(guild):
                """Members who asked to be left out of the member snapshot.

                One query per snapshot, not one per member. The rule is the
                preference cache's own (``UserPreferenceCache.is_opted_out``): the
                member-snapshot switch or the "all" master switch, account-wide or
                for this server.

                Fails CLOSED. The engine ignores a ``member_exclude`` that raises and
                writes everyone, so a failed read is caught here and names every
                member instead: that refresh writes nobody's row, and the next one
                tries again. The ids are taken before the read, because the engine
                built the rows before calling this and a member who leaves while the
                read is under way is still among them.
                """
                everyone = {str(member.id) for member in guild.members}
                server = f"guilds.{guild.id}"
                try:
                    docs = await privacy_collection.find_many(
                        {"$or": [
                            {"features.member_snapshot": True},
                            {"features.all": True},
                            {f"{server}.member_snapshot": True},
                            {f"{server}.all": True},
                        ]},
                        projection={"user_id": 1},
                    )
                    return {str(doc["user_id"]) for doc in docs if doc.get("user_id")}
                except Exception as e:
                    logger.warning(
                        f"Member snapshot of guild {guild.id} written for nobody: the privacy "
                        f"choices could not be read ({type(e).__name__})"
                    )
                    return everyone

            guild_snapshots = create_guild_snapshot_service(
                db_manager, config=guild_snapshot_config(),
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
