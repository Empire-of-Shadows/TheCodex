"""
Privacy Cog - /privacy command for TheCodex.

Uses the shared admin.views.privacy_panel.PrivacySession for tabbed
Overview / Toggles / Delete Data navigation.
"""

import discord
from discord import app_commands
from discord.ext import commands

from admin.views.base import with_support_line
from admin.views.privacy_panel import (
    PrivacyDeleteResult,
    PrivacyPanelConfig,
    PrivacySession,
    PrivacyToggleDef,
)
from commands.help.help_content import DASHBOARD_URL
from commands.privacy.privacy_actions import (
    delete_user_data,
    get_privacy_flags,
    set_privacy_flag,
)
from storage.log import get_logger
from storage.settings.layout import DAILY_QUESTIONS
from utils.assets import ART_PRIVACY, art_picture
from utils.holiday_art import holiday_for_guild

logger = get_logger("PrivacyCog")

_TOGGLES = (
    PrivacyToggleDef(
        key="all",
        label="Pause all data collection",
        description="One switch covering all four features below. Codex keeps working, it just stops writing new data about you.",
        is_master=True,
    ),
    PrivacyToggleDef(
        key="wyr",
        label=f"Pause {DAILY_QUESTIONS}",
        description="Your votes are acknowledged but not counted, and you cannot submit new questions.",
    ),
    PrivacyToggleDef(
        key="suggestions",
        label="Pause suggestions",
        description="Your suggestions post anonymously with no record tied to you, and your votes on other suggestions are not recorded.",
    ),
    PrivacyToggleDef(
        key="boosts",
        label="Pause boost tracking",
        description="Codex stops recording when you boost a server.",
    ),
    PrivacyToggleDef(
        key="member_snapshot",
        label="Pause member snapshot",
        description="Codex stops caching your server profile (nickname, roles, and join date).",
    ),
)


class PrivacyCog(commands.Cog):
    """User-facing privacy toggles and data deletion for TheCodex."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _build_config(self, holiday: str | None = None) -> PrivacyPanelConfig:
        async def _get_toggles(user_id: int, guild_id: int | None) -> dict[str, bool]:
            return await get_privacy_flags(self.bot, user_id, guild_id)

        async def _set_toggle(
            user_id: int, guild_id: int | None, key: str, value: bool
        ) -> dict[str, bool]:
            return await set_privacy_flag(self.bot, user_id, guild_id, key, value)

        async def _delete_data(
            user_id: int, guild_id: int | None
        ) -> PrivacyDeleteResult:
            deleted = await delete_user_data(self.bot, user_id, guild_id)
            total = sum(deleted.values())
            wyr_count = (
                deleted.get("wyr_leaderboard", 0)
                + deleted.get("wyr_votes", 0)
                + deleted.get("wyr_submissions", 0)
                + deleted.get("wyr_notify_prefs", 0)
                + deleted.get("wyr_questions_unattributed", 0)
            )
            sugg_count = (
                deleted.get("suggestions", 0)
                + deleted.get("suggestion_votes", 0)
                + deleted.get("suggestion_notifications", 0)
                + deleted.get("suggestion_stats", 0)
            )
            boost_count = deleted.get("boosts", 0) + deleted.get("boost_events", 0)
            other_count = (
                deleted.get("member_snapshots", 0)
                + deleted.get("dm_limit_records", 0)
                + deleted.get("embed_edit_rights", 0)
                + deleted.get("embed_drafts", 0)
            )

            lines = []
            if wyr_count:
                lines.append(f"- {wyr_count} {DAILY_QUESTIONS} record(s)")
            if sugg_count:
                lines.append(f"- {sugg_count} suggestion record(s)")
            if boost_count:
                lines.append(f"- {boost_count} boost history record(s)")
            if other_count:
                lines.append(f"- {other_count} snapshot/utility record(s)")

            summary = "**Removed:**\n" + "\n".join(lines) if lines else ""
            return PrivacyDeleteResult(
                total=total,
                summary=summary,
                empty_message="No data was found for your account in that scope.",
            )

        return PrivacyPanelConfig(
            bot_name="TheCodex",
            stored_summary=(
                f"- {DAILY_QUESTIONS} votes, submissions, and notification preferences\n"
                "- Named suggestions you sent and votes you cast on suggestions\n"
                "- Member profile snapshots, boost history, and temporary utility records\n"
                "- An embed you started in the builder and have not posted yet (kept for a day)"
            ),
            not_stored_summary=(
                "- Your general messages or DMs\n"
                "- Identity behind anonymous suggestions\n"
                "- Personal information (email, IP, location)"
            ),
            toggles=_TOGGLES,
            toggles_intro=(
                "Use the scope button below to choose **this server** or **all servers**. "
                "Switches only stop future collection."
            ),
            delete_summary=(
                f"- {DAILY_QUESTIONS} votes, leaderboard rows, submissions, and notification preferences\n"
                "- Named suggestions, suggestion votes, boost history, member snapshots, and temporary edit/DM records"
            ),
            delete_keeps=(
                "- Staff-authored whitelist entries and the change history of admin actions\n"
                "- Anonymous suggestions (unlinkable by design)\n"
                "- Your privacy switches above"
            ),
            dashboard_url=f"{DASHBOARD_URL}/me/privacy",
            get_toggles=_get_toggles,
            set_toggle=_set_toggle,
            delete_data=_delete_data,
            # The privacy crest beside the panel's title. A callable, so a missing file
            # draws the panel exactly as before; the engine owns Attach Files, refusal,
            # re-upload and removal (admin/views/panel_views.py ScreenPicture).
            # ``holiday`` is the holiday this server is shown (resolved by /privacy
            # before the panel opens; None = the standard crest).
            picture=art_picture(ART_PRIVACY, holiday),
        )

    @app_commands.command(name="privacy", description="View and manage your stored data and privacy toggles")
    @app_commands.checks.cooldown(1, 60.0)
    async def privacy(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message(
                "This command can only be used in a server.",
                ephemeral=True,
            )
            return

        session = PrivacySession(
            self._build_config(await holiday_for_guild(interaction.guild.id)),
            user_id=interaction.user.id,
            guild_id=interaction.guild.id,
            guild_name=interaction.guild.name,
        )
        await session.start(interaction)

    @privacy.error
    async def privacy_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ):
        if isinstance(error, app_commands.CommandOnCooldown):
            message = f"Please wait {error.retry_after:.0f} seconds before using this command again."
        else:
            logger.error(
                f"Privacy command error: {error}",
                exc_info=(type(error), error, error.__traceback__),
            )
            message = with_support_line("An unexpected error occurred.")
        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException as exc:
            logger.warning(f"Could not send /privacy error reply: {exc}")


async def setup(bot: commands.Bot):
    await bot.add_cog(PrivacyCog(bot))
