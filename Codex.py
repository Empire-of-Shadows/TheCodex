"""
TheCodex Discord bot - main orchestrator.

Unified startup sequence (mirrors Ecom / TheHost / ImperialReminder):
    1. Load env from docker/.env
    2. setup_application_logging  → "Application logging initialized for: discord-bot-codex"
    3. main(): banner + Python/discord.py versions
    4. _async_main(): install signal handlers → init DatabaseManager → start health endpoint (50010)
       → start the Uptime Kuma status push (only when KUMA_PUSH_URL_BOT is set)
    5. start_services(): bot.start raced against shutdown_event
    6. on_ready (idempotent via _init_done): Database Attachment → Cog Loading → Command Sync → Status Setup
    7. shutdown_handler(): status push → health → IPC client → bot → permission incident writes → DB
"""

import asyncio
import logging
import os
import signal
import sys
import time
from pathlib import Path

# Load env from docker/.env before any other imports read env vars
from dotenv import load_dotenv
_env_dir = Path(__file__).parent / "docker"
load_dotenv(_env_dir / ".env")
# Dev override: docker/.env.local (gitignored, never deployed) wins locally.
load_dotenv(_env_dir / ".env.local", override=True)

import discord

from startup.bot import bot, TOKEN, s  # noqa: E402,F401
from storage.log import get_logger, setup_application_logging  # noqa: E402
from startup.sync import load_cogs, attach_databases, log_all_commands  # noqa: E402
from startup.phases import (  # noqa: E402
    log_startup_summary,
    startup_phase,
)
from health_endpoint import (  # noqa: E402
    initialize_health_server,
    status_verdict,
    stop_health_server,
)
from status_push import start_status_push, stop_status_push  # noqa: E402
from ipc import close_client as close_ipc_client  # noqa: E402
from ipc import start_outbox, stop_outbox  # noqa: E402
from storage.settings.production_app import owns_stored_data  # noqa: E402
from storage.permissions.guard import drain_incidents  # noqa: E402
from storage.settings.collections import db_manager  # noqa: E402

# Guild that owns the private, guild-scoped slash commands (/status, /questionbank).
# Environment-specific, so it is opt-in via env; guild sync is skipped if unset.
# Resolved in one place - see startup/owner_guild.py for why.
from startup.owner_guild import get_owner_guild_id  # noqa: E402

# Initialize application-wide logging
APPLICATION_NAME = "discord-bot-codex"
HEALTH_PORT = 50010

# The bot's Uptime Kuma push monitor. The dashboard pushes its own (KUMA_PUSH_URL_DASHBOARD).
_status_push_task = None

# How long shutdown waits for permission incident writes made in the background (the
# Auto-Kick's defer_incidents) before cancelling them; they need the database.
INCIDENT_DRAIN_SECONDS = 5

app_logger = setup_application_logging(
    app_name=APPLICATION_NAME,
    log_level=logging.INFO,  # Change to DEBUG for development
    log_dir="logs",
    enable_performance_logging=True,
    max_file_size=20 * 1024 * 1024,  # 20 MB
    backup_count=10,
)

# Main logger for this module
logger = get_logger("main")


async def on_ready():
    """
    Handle bot readiness. Idempotent across gateway reconnects via _init_done.

    On first ready: attach databases, load cogs, sync commands, set status,
    log startup summary. On reconnect: just refresh presence and return.
    """
    if getattr(bot, "_init_done", False):
        try:
            # Re-send the activity /status last applied: a presence update with no
            # activity clears it, which used to wipe a /status on every reconnect.
            await bot.change_presence(
                status=discord.Status.online,
                activity=getattr(bot, "status_activity", None),
            )
            logger.info("🔁 Reconnect detected - presence refreshed, init skipped.")
        except Exception as e:
            logger.error(f"❌ Error refreshing presence on reconnect: {e}")
        return

    logger.info(f"🚀 Bot logged in as {bot.user}")
    logger.info(
        f"📊 Connected to {len(bot.guilds)} guilds with "
        f"{sum(g.member_count or 0 for g in bot.guilds)} total members"
    )

    try:
        async with startup_phase("Database Attachment"):
            await attach_databases()
    except Exception:
        logger.error("❌ Error during database attachment", exc_info=True)
        return  # Can't operate without attached managers

    # The stored queue of reports to TheHost (first votes, for House Points). Before the
    # cogs, so the first vote has it. Production application only: a development bot on the
    # production database must never send production's reports.
    if owns_stored_data(bot):
        await start_outbox(db_manager)

    try:
        async with startup_phase("Cog Loading"):
            await load_cogs()
    except Exception as cog_error:
        logger.error(f"❌ Error during cog loading: {cog_error}", exc_info=True)

    try:
        async with startup_phase("Command Sync"):
            synced_global = await bot.tree.sync()
            owner_guild_id = get_owner_guild_id()
            if owner_guild_id:
                admin_guild = discord.Object(id=owner_guild_id)
                synced_admin = await bot.tree.sync(guild=admin_guild)
                logger.info(
                    f"🔄 Resynced commands: {len(synced_global)} global + "
                    f"{len(synced_admin)} private to guild {owner_guild_id}."
                )
            else:
                logger.info(
                    f"🔄 Resynced global commands: {len(synced_global)} registered "
                    f"(OWNER_GUILD_ID unset, skipped guild sync)."
                )
    except Exception as sync_error:
        logger.error(f"❌ Error during command sync: {sync_error}", exc_info=True)

    try:
        async with startup_phase("Status Setup"):
            await bot.change_presence(status=discord.Status.online)
    except Exception as status_error:
        logger.error(f"❌ Error during status setup: {status_error}", exc_info=True)

    log_startup_summary()
    logger.info("🎉 Bot is fully online and operational!")

    try:
        await log_all_commands(bot)
    except Exception as cmd_log_error:
        logger.error(f"❌ Error logging commands: {cmd_log_error}")

    bot._init_done = True


bot.event(on_ready)  # Register the event


async def shutdown_handler():
    """Graceful shutdown: status push → health server → IPC outbox → IPC client → bot →
    permission incident writes → database.

    The bot closes BEFORE the database: ``bot.close()`` runs every cog_unload hook
    (the usage counts' final flush among them), and those still write. Permission
    incident writes handed to the background (``defer_incidents``: the Auto-Kick, the
    role buttons of the Guide and Info Board, the WYR ping toggle and ``/whitelist``;
    ``storage/permissions/guard.py`` ``drain_incidents``) get INCIDENT_DRAIN_SECONDS
    after the bot closed, then are cancelled; they need the database too.
    """
    shutdown_start = time.perf_counter()
    logger.info("🛑 Initiating graceful shutdown...")

    # First, before the database closes: a push sent after that would report
    # "Database unavailable" on the public status page for every redeploy.
    try:
        await stop_status_push(_status_push_task)
    except Exception as e:
        logger.error(f"❌ Error stopping status push: {e}")

    try:
        stop_health_server()
    except Exception as e:
        logger.error(f"❌ Error stopping health server: {e}")

    # Before the client it sends with. A vote that still lands is stored for the next start.
    try:
        await stop_outbox()
    except Exception as e:
        logger.error(f"❌ Error stopping the IPC outbox: {type(e).__name__}")

    # The shared session for calls to other bots (the house buttons).
    try:
        await close_ipc_client()
    except Exception as e:
        logger.error(f"❌ Error closing the IPC client: {e}")

    try:
        if not bot.is_closed():
            await bot.close()
            logger.info("✅ Bot connection closed")
    except Exception as shutdown_error:
        logger.error(f"❌ Error during bot shutdown: {shutdown_error}")

    try:
        # A record or clear handed to the background (defer_incidents) still needs the
        # database: give it a moment before the connections close.
        await drain_incidents(timeout=INCIDENT_DRAIN_SECONDS)
    except Exception as e:
        logger.error(f"❌ Error finishing permission incident writes: {type(e).__name__}")

    try:
        logger.info("🔄 Closing database connections...")
        await db_manager.close()
        logger.info("✅ Database connections closed")
    except Exception as e:
        logger.error(f"❌ Error during database cleanup: {e}")

    duration = time.perf_counter() - shutdown_start
    logger.info(f"🏁 Graceful shutdown completed in {duration:.2f}s")


async def start_services(shutdown_event: asyncio.Event):
    """Start the bot and await either its exit or a shutdown signal."""
    bot_task = asyncio.create_task(bot.start(TOKEN), name="bot_task")
    shutdown_wait = asyncio.create_task(shutdown_event.wait(), name="shutdown_wait")

    try:
        done, pending = await asyncio.wait(
            [bot_task, shutdown_wait], return_when=asyncio.FIRST_COMPLETED
        )

        if shutdown_wait in done:
            logger.info("🛑 Shutdown signal received, stopping services...")
        elif bot_task in done:
            try:
                bot_task.result()
            except Exception as e:
                logger.error(f"💥 Bot stopped unexpectedly: {e}")

        for task in pending:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    except asyncio.CancelledError:
        logger.info("🔄 Services cancelled during shutdown")
    finally:
        if bot_task and not bot_task.done():
            bot_task.cancel()
            try:
                await bot_task
            except asyncio.CancelledError:
                pass
        await shutdown_handler()


def _install_signal_handlers(loop: asyncio.AbstractEventLoop, shutdown_event: asyncio.Event):
    """Install SIGINT/SIGTERM handlers (graceful no-op on Windows)."""
    def _signal_handler(sig_name: str):
        logger.info(f"📡 Received {sig_name} signal, initiating shutdown...")
        shutdown_event.set()

    signals_to_handle = []
    if hasattr(signal, "SIGINT"):
        signals_to_handle.append(signal.SIGINT)
    if hasattr(signal, "SIGTERM"):
        signals_to_handle.append(signal.SIGTERM)

    for sig in signals_to_handle:
        try:
            loop.add_signal_handler(sig, _signal_handler, sig.name)
        except NotImplementedError:
            pass
        except Exception as e:
            logger.warning(f"⚠️ Failed to register signal handler for {sig.name}: {e}")


async def _async_main(shutdown_event: asyncio.Event):
    """Async entry: install signals, init DB, start health, start services."""
    loop = asyncio.get_running_loop()
    _install_signal_handlers(loop, shutdown_event)

    try:
        logger.info("🔄 Initializing database manager...")
        await db_manager.initialize()
        logger.info("✅ Database manager initialized successfully")
    except Exception as e:
        logger.critical(f"💥 Failed to initialize database manager: {e}")
        raise

    try:
        initialize_health_server(
            port=HEALTH_PORT, bot=bot, db_manager=db_manager,
            bot_name="TheCodex", service="Discord Guide & FAQ Bot",
        )
        logger.info("✅ Health check endpoint initialized")
    except Exception as e:
        logger.error(f"❌ Failed to start health endpoint: {e}")

    # Same verdict as /health, pushed every 30 s. Off (one log line) when the URL is unset.
    global _status_push_task
    try:
        _status_push_task = start_status_push(
            os.getenv("KUMA_PUSH_URL_BOT"), status_verdict, label="TheCodex bot",
        )
    except Exception as e:
        logger.error(f"❌ Failed to start status push: {e}")

    await start_services(shutdown_event)


def main():
    """Process entry point."""
    logger.info(f"=== Starting {APPLICATION_NAME} ===")
    logger.info(f"🐍 Python version: {sys.version}")
    logger.info(f"🤖 Discord.py version: {discord.__version__}")

    shutdown_event = asyncio.Event()

    try:
        asyncio.run(_async_main(shutdown_event))
    except KeyboardInterrupt:
        logger.info("⌨️ Keyboard interrupt received.")
    except Exception:
        logger.critical("💥 Fatal error occurred in main execution", exc_info=True)
        raise
    finally:
        logger.info(f"=== {APPLICATION_NAME} shutdown complete ===")


if __name__ == "__main__":
    main()
