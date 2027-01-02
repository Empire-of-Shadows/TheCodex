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
from Features.interaction_errors import who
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
        description="One switch for all four features below. It stops their optional records about you, and you cannot save new gamertags.",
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
        description="Your suggestions post anonymously and nothing stored links them to you, so staff cannot see who sent them either. Your votes on suggestions are not recorded.",
    ),
    PrivacyToggleDef(
        key="boosts",
        label="Pause boost tracking",
        description="Codex stops recording when you boost a server.",
    ),
    PrivacyToggleDef(
        key="member_snapshot",
        label="Pause member snapshot",
        description=(
            "Codex stops refreshing its copy of your server profile: your user ID, names, "
            "roles, join date, whether the account is a bot, and when the copy was last "
            "refreshed. "
            "Your joins and departures are also left out of the server's 30-day record."
        ),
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
            tag_count = deleted.get("gamertags", 0) + deleted.get("gamertag_share_lists", 0)
            other_count = (
                deleted.get("member_snapshots", 0)
                + deleted.get("dm_limit_records", 0)
                + deleted.get("embed_edit_rights", 0)
                + deleted.get("embed_drafts", 0)
                + deleted.get("member_events", 0)
                + deleted.get("guide_sessions", 0)
                + deleted.get("queued_house_reports", 0)
            )

            lines = []
            if wyr_count:
                lines.append(f"- {wyr_count} {DAILY_QUESTIONS} record(s)")
            if sugg_count:
                lines.append(f"- {sugg_count} suggestion record(s)")
            if boost_count:
                lines.append(f"- {boost_count} boost history record(s)")
            if tag_count:
                lines.append(f"- {tag_count} gamertag and share list record(s)")
            if other_count:
                lines.append(f"- {other_count} server profile, join/leave and short-lived record(s)")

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
                "- Suggestions you sent under your name and the status messages about them, votes you "
                "cast on suggestions, and totals of both\n"
                "- Anonymous suggestions, without your ID. If you only tick Anonymous, server staff "
                "still see you on their copy in the staff channel\n"
                "- Your server profile, your boost history, and when you joined or left (join and "
                "leave records are kept for 30 days)\n"
                "- Gamertags you save, and the IDs of the people you share them with. Your own ID is "
                "in the record of anyone who shares one with you\n"
                "- Short-lived records: an open guide, an unfinished embed (a day), your right to edit "
                "an embed you posted (an hour and a quarter), and a counter of messages to new accounts\n"
                "- Your whitelist entry if staff added one, your ID in a server's ping settings if "
                "staff named you there, admin actions you took (one year), your ID on the record of a "
                "guide, greeting or info board you handled as staff (until the server's data is deleted, "
                "even if it is cleared), and your privacy choices\n"
                "- In a server that also has TheHost, that you answered a daily question (not what you "
                "picked) is sent to TheHost for House Points\n"
                "- Technical logs, which can hold your ID and name, and your IP address when you use the "
                "dashboard, for a limited time"
            ),
            not_stored_summary=(
                "- Your general messages or DMs\n"
                "- Who sent a suggestion while data collection was paused for them\n"
                "- Your email address or location"
            ),
            toggles=_TOGGLES,
            toggles_intro=(
                "Use the scope button below to choose **this server** or **all servers**. A choice "
                "for one server adds to your choices for all servers. Switches stop future "
                "collection and remove nothing already stored. While everything is paused you can "
                "still see, post and remove your gamertags and share them with fewer people.\n"
                "**Still stored while paused:** what you create yourself (an unfinished embed, the "
                "right to edit an embed you posted, an open guide), gamertags you saved before, your ID "
                "if another member shares a gamertag with you, a short-lived anti-spam counter "
                "for new accounts, status messages about suggestions you sent under your name before, "
                "a whitelist entry staff add, your ID in a server's ping settings if staff name you "
                "there, admin actions you take (your ID stays on a guide, greeting or info board you handled), "
                "these choices, your dashboard login session, technical logs, and your ID in a server's own records: the server's "
                "record if you own the server, and the change history when staff take you off the "
                "whitelist or name you in a ping setting."
            ),
            delete_summary=(
                f"- {DAILY_QUESTIONS} votes, leaderboard rows, submissions, and notification preferences\n"
                "- Suggestions sent under your name and their status messages, suggestion votes, boost "
                "history, your server profile, join and leave records, open guides, unfinished embeds, "
                "embed edit rights, and the new-account message counter\n"
                "- Your gamertags with their share lists, and your ID in other people's share lists\n"
                "- Your suggestion totals, only when you delete for all servers (they are counted "
                "per account, not per server)\n"
                "Deleting does not stop collection: your server profile is stored again the next time "
                "the server's members are refreshed. To stop it, pause it under Toggles."
            ),
            delete_keeps=(
                "- Whitelist entries staff wrote, and the change history of admin actions (one year)\n"
                "- Your ID in a server's ping settings, until staff remove it or the server's data is "
                "deleted\n"
                "- Your ID on records you handled as staff, such as a question you approved or a "
                "guide, greeting or info board you drafted, published, recalled, restored or cleared, in a "
                "server's own record if you own the server, and in the change history if staff took "
                "you off the whitelist or named you in a ping setting\n"
                "- Questions you submitted that staff approved, without your ID\n"
                "- Anonymous suggestions: the stored record does not say who sent it, so it cannot "
                "be found\n"
                "- Messages already posted in Discord, including a suggestion post, its thread and "
                "the staff copy, and gamertags you posted (press Remove on them)\n"
                "- Your privacy choices, your dashboard login session, and technical logs (kept for a "
                "limited time)"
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
                f"Privacy command error for {who(interaction)}: {error}",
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
