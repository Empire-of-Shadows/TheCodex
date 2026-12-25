import asyncio
import random
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
import pytz
import discord
from discord.ext import commands, tasks
from discord import app_commands
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from Features.daily import wyr_notify
from Features.daily.wyr_bank import (
    FORMAT_LABELS,
    FORMAT_OPEN,
    FORMATS,
    MAX_OPTIONS,
    normalize_text_key,
    question_options,
    validate_question,
    wyr_bank,
)
from Features.daily.wyr_submissions import wyr_submissions
from Features.daily.wyr_submit_views import (
    RejectReasonModal,
    SubmissionBuilderView,
    SubmissionReviewView,
    build_decision_dm_embed,
    build_review_embed,
)
from startup.bot import s
from storage.log import get_logger, PerformanceLogger
from storage.settings.collections import db_manager
from storage.settings.config_manager import get_config, get_guild_config_manager
from admin.actions.wyr_question_actions import WYRQuestionActions
from admin.setup_notice import send_setup_notice
from Features.interaction_errors import SupportAwareViewMixin
from commands.help.help_content import SUPPORT_LINE
from Features.channel_scope import in_guild
from utils.assets import (
    ART_WYR_DAILY,
    ART_WYR_LEADERBOARD,
    ART_WYR_RESULTS,
    ART_WYR_SUBMITTED,
    channel_can_attach,
    edit_with_art,
    interaction_can_attach,
    send_with_art,
)
from utils.env import load_project_env

# Load environment variables (the bot's own env files only)
load_project_env()

# Constants
OPTION1_EMOJI = "1️⃣"  # Reaction for option 1
OPTION2_EMOJI = "2️⃣"  # Reaction for option 2
OPTION3_EMOJI = "3️⃣"  # Reaction for option 3

#: Vote button emoji by option number. Indexed by ``question_options``, so the
#: ceiling here and ``MAX_OPTIONS`` move together.
OPTION_EMOJI = {1: OPTION1_EMOJI, 2: OPTION2_EMOJI, 3: OPTION3_EMOJI, 4: "4️⃣", 5: "5️⃣"}

_OPTION_PREFIX = "option"


def _option_label(option) -> str:
    """Human label for a vote option key: ``"option4"`` -> ``"Option 4"``.

    Derived from the key rather than looked up in a table, so it covers every
    option a view can build - the poll format goes up to ``MAX_OPTIONS``, and a
    fixed three-entry table raised KeyError on option 4 and 5 AFTER the vote had
    already been saved, telling the member their vote failed when it had not.

    Anything that is not an ``optionN`` key falls back to the key itself, which
    is still a usable confirmation rather than a lost vote.
    """
    text = str(option)
    number = text[len(_OPTION_PREFIX):]
    if text.startswith(_OPTION_PREFIX) and number.isdigit():
        return f"Option {int(number)}"
    return text

# Outcomes of a scheduled post attempt. The distinction that matters is
# NO_CONTENT vs FAILED: the first is settled for the day, the second retries on
# the next tick.
POST_SENT = "sent"
POST_NO_CONTENT = "no_content"
POST_FAILED = "failed"

# How a day on the daily schedule was settled, as stored in WYR_Schedule (one
# record per guild, for its current local day). A settled day is never re-run,
# not even after a restart: that is what stops a skipped first post, or a day
# with nothing to post, from going out after all when the bot comes back up.
# POST_FAILED is deliberately not here - a failure retries on the next tick.
DAY_SKIPPED = "skipped"
SETTLED_DAY_OUTCOMES = (POST_SENT, DAY_SKIPPED, POST_NO_CONTENT)

#: Why a day was skipped: the admin asked to skip the first catch-up post.
SKIP_REASON_INITIAL = "skip_initial_post"
#: Why a day had nothing to post.
NO_CONTENT_REASON = "no question available"

# Outcomes of ``record_vote``. A gone question is an expected refusal (trying
# again can never work); a failed write is unexpected and worth retrying.
VOTE_SAVED = "saved"
VOTE_QUESTION_GONE = "question_gone"
VOTE_FAILED = "failed"

#: What a member is told when the question they voted on has left the bank.
VOTE_QUESTION_GONE_NOTICE = "This question is no longer open for votes."

#: What a guild posts when its format list is missing or unusable. Mirrors
#: config_manager's own default so the two layers cannot disagree.
DEFAULT_QUESTION_FORMATS = ("wyr",)

logger = get_logger("WYR")

#: What an opted-out member is told when their vote is not saved.
OPTED_OUT_VOTE_NOTICE = (
    "Your vote was not recorded. You have turned off data collection, so votes "
    "cannot be saved against your account. You can turn it back on any time on "
    "the privacy page of the dashboard."
)

#: What an opted-out member is told when they try to suggest a question.
OPTED_OUT_SUBMIT_NOTICE = (
    "Your question was not sent. Suggesting a question stores your Discord ID "
    "with it so a moderator knows who to reply to, and you have turned off data "
    "collection. You can turn it back on any time on the privacy page of the "
    "dashboard."
)


#: How a vote's per-guild count on its question is kept exact. The vote
#: document and the count are two writes on two documents, so:
#:
#: * ``counted_option`` on the vote is the option the count holds for it. It
#:   changes only AFTER the count has. NOT_COUNTED ("") means nothing counted
#:   yet; no field at all is a vote from before this existed, counted under its
#:   own option.
#: * ``count_move`` on the vote ``{id, from, to, at}`` is the one move owed to
#:   the count, written BEFORE the count is touched. It is the recorded debt: if
#:   the count update fails, the move stays on file and any later click of that
#:   member, or the daily repair (WYR.repair_vote_counts), finishes it.
#: * ``vote_moves.<id>`` on the QUESTION is written in the same update as the
#:   count change, and that update only matches while the id is absent, so a
#:   move lands at most once however many clicks or sweeps try it. A removal
#:   that finds a move still in flight writes the id first as void, so it can
#:   never land after the vote is gone (see release_vote_tallies).
#:
#: There is no undo step, so there is nothing that can silently miss: the count
#: is only ever moved by a recorded move, once, in order.
COUNTED_FIELD = "counted_option"
NOT_COUNTED = ""
MOVE_FIELD = "count_move"
APPLIED_FIELD = "vote_moves"
#: A move older than this is treated as abandoned by the daily repair (a click
#: finishes its own move within seconds).
STALE_MOVE_SECONDS = 60
#: How long a landed move's id is kept on the question to block a late repeat.
APPLIED_MOVE_KEEP_SECONDS = 24 * 60 * 60
#: Marks a landed move's id that no vote points at any more; it is removed on a
#: run at least APPLIED_MOVE_KEEP_SECONDS later (see repair_vote_counts).
FORGET_KEY = "forget_at"


def _counted_option(vote: dict):
    """The option this vote is counted under right now ("" for none)."""
    if COUNTED_FIELD in vote:
        return vote[COUNTED_FIELD]
    return vote.get("option")


async def _apply_vote_move(question_id, gid: str, move: dict) -> None:
    """Apply one recorded move to the question's count, at most once (by its id).

    Tried twice. Matching nothing is success: the move already landed, a removal
    voided it, or the question is gone. Raises if both attempts fail; the move
    stays on the vote as the debt still owed.
    """
    inc = {}
    if move.get("to"):
        inc[f"guilds.{gid}.vote_counts.{move['to']}"] = 1
    if move.get("from"):
        inc[f"guilds.{gid}.vote_counts.{move['from']}"] = -1
    mark = f"{APPLIED_FIELD}.{move['id']}"
    update = {"$set": {mark: datetime.now(timezone.utc)}}
    if inc:
        update["$inc"] = inc
    for attempt in (1, 2):
        try:
            await db_manager.daily_wyr.update_one({"_id": question_id, mark: {"$exists": False}}, update)
            return
        except Exception as e:
            if attempt == 2:
                raise
            logger.warning(f"Vote count update for question {question_id} failed, trying once more: {e}")


async def _settle_vote_count(question_id, gid: str, key: dict) -> None:
    """Move the question's per-guild count to match the stored vote, exactly once.

    One move at a time per vote: a new move is claimed (a conditional write on
    the vote) only when none is in flight, and a move in flight, whoever
    started it, is finished first. Finishing someone else's move is safe because
    a move lands at most once. A failure raises with the move still on file, so
    the count is never moved by half a step and never by guesswork.
    """
    votes = db_manager.daily_wyr_votes.collection
    for _ in range(6):
        vote = await votes.find_one(key)
        if not vote:
            return  # removed meanwhile; the removal took care of its count
        move = vote.get(MOVE_FIELD)
        if not move:
            want = vote.get("option") or NOT_COUNTED
            have = _counted_option(vote) or NOT_COUNTED
            if want == have:
                return
            marker = {COUNTED_FIELD: vote[COUNTED_FIELD]} if COUNTED_FIELD in vote \
                else {COUNTED_FIELD: {"$exists": False}}
            move = {"id": uuid.uuid4().hex, "from": have, "to": want, "at": datetime.now(timezone.utc)}
            claimed = await votes.find_one_and_update(
                {**key, **marker, MOVE_FIELD: None}, {"$set": {MOVE_FIELD: move}},
            )
            if claimed is None:
                continue  # another click claimed a move first; look again
        await _apply_vote_move(question_id, gid, move)
        await votes.update_one(
            {**key, f"{MOVE_FIELD}.id": move["id"]},
            {"$set": {COUNTED_FIELD: move["to"]}, "$unset": {MOVE_FIELD: ""}},
        )
    logger.warning(f"Vote count for question {question_id} in guild {gid} still settling; the next click finishes it")


async def _opted_out(client, user_id, feature: str = "wyr", guild_id=None) -> bool:
    """Whether this member has turned off data collection for ``feature``.

    Fails OPEN. If the preference cache never attached (its startup wiring
    failed), voting and suggesting carry on exactly as they did before the
    opt-out existed rather than every write path in the feature going dark.
    ``is_opted_out`` already folds in the "all" master switch.

    The id is coerced to ``str`` HERE, in the bot's own seam, because the
    preference document stores it the way this bot's dashboard writes it - as a
    string, like every other snowflake in codex. The engine cache queries with
    the id exactly as it is handed over, so an int would match nothing and
    silently read as "not opted out". The coercion cannot move into the engine:
    another bot on the same class stores that field as an int.
    """
    prefs = getattr(client, "privacy_prefs", None)
    if prefs is None:
        return False
    try:
        return await prefs.is_opted_out(str(user_id), feature, guild_id=guild_id)
    except Exception as e:
        logger.error(
            f"Could not read privacy preferences for {user_id}: {e}", exc_info=True
        )
        return False


def _channel_allows_nsfw(channel) -> bool:
    """Whether NSFW questions may be posted in this channel.

    Only Discord's own age-restriction flag counts. Threads inherit the flag
    from their parent channel. Anything that cannot answer the question (DMs,
    a partially-resolved channel) is treated as not age-restricted.
    """
    try:
        return bool(channel.is_nsfw())
    except AttributeError:
        return False


def _format_wyr_string(template: str, question: dict, now: "datetime") -> str:
    """Substitute supported placeholders in a WYR thread format string.

    ``{question_num}`` reads ``id``, the int question number (1..5006 in
    production), NOT ``_id``, which is an ObjectId. They are different fields
    and only one of them is meant for human eyes.
    """
    tags = question.get("tags") or []
    category = tags[0].title() if tags else "General"
    out = (
        template
        .replace("{date}",         now.strftime("%m/%d"))
        .replace("{question_num}", str(question.get("id", "")))
        .replace("{category}",     category)
        .replace("{question}",     question.get("original", ""))
    )
    # Options are substituted for every slot the format supports, so a template
    # written for one format degrades to empty text rather than a literal
    # "{option_4}" when it meets a question that has fewer.
    for n in range(1, MAX_OPTIONS + 1):
        out = out.replace(f"{{option_{n}}}", question.get(f"option_{n}") or "")
    return out


def _simple_layout(text: str) -> discord.ui.LayoutView:
    """A one-message LayoutView, for replacing an ephemeral flow with its result."""
    view = discord.ui.LayoutView(timeout=None)
    container = discord.ui.Container()
    container.add_item(discord.ui.TextDisplay(text))
    view.add_item(container)
    return view


async def _private_error(interaction: discord.Interaction, message: str) -> None:
    """Tell the member something failed, privately, whether or not the command was
    already answered with a public "thinking" defer.

    Not yet answered: an ephemeral reply, as always. After a public defer the first
    followup would fill the public placeholder, so the placeholder is deleted first and
    the notice follows as an ephemeral followup; if the delete fails, the followup is
    sent anyway (the member still learns it failed)."""
    if not interaction.response.is_done():
        await interaction.response.send_message(message, ephemeral=True)
        return
    try:
        await interaction.delete_original_response()
    except Exception as e:
        logger.warning(f"Could not remove the public placeholder before an error notice: {e}")
    await interaction.followup.send(message, ephemeral=True)


def _thread_templates(guild_config, question: dict) -> tuple:
    """Pick the (thread name, starter message) templates for a question's format.

    Each format gets its own pair rather than sharing one. It has to be that
    way: every guild's SAVED thread_starter_message contains literal
    "1️⃣ {option_1}" lines, so reusing it for a question with different options
    (or none) renders leftover numbering with nothing beside it. Rewriting a
    template an admin customized would be worse than carrying three keys.
    """
    wyr = guild_config.wyr
    fmt = question.get("format") or "wyr"
    if fmt == "poll":
        suffix = "_poll"
    elif fmt == FORMAT_OPEN:
        suffix = "_open"
    else:
        suffix = ""
    defaults = _default_thread_templates(suffix)
    return (
        wyr.get(f"thread_name_format{suffix}") or defaults[0],
        wyr.get(f"thread_starter_message{suffix}") or defaults[1],
    )


def _default_thread_templates(suffix: str) -> tuple:
    """Fallback templates, used only when a guild's config predates the key."""
    if suffix == "_poll":
        return "📊 QOTD · Q{question_num} · {date}", "📊 **{question}**"
    if suffix == "_open":
        return "💬 QOTD · Q{question_num} · {date}", "💬 **{question}**"
    return "🎲 WYR · Q{question_num} · {date}", "🎲 **{question}**"


class WYRCommandGroup(app_commands.Group):
    """Command group for Would You Rather commands"""

    def __init__(self, cog):
        # guild_only: every WYR command scopes its queries by guild_id, so a DM
        # invocation would run a None-keyed lookup. Marking the group guild-only
        # registers all its commands DM-unavailable.
        super().__init__(name="wyr", description="Would You Rather commands", guild_only=True)
        self.cog = cog

    @app_commands.command(
        name="submit",
        description="Suggest a question for the daily post (a moderator approves it)",
    )
    @app_commands.checks.cooldown(1, 60)
    async def wyr_submit(self, interaction: discord.Interaction):
        """Open the suggestion builder.

        Every refusal happens BEFORE anything is stored, and each one says
        something different. In particular a server with submissions on but no
        reviewer and no review channel is refused outright: accepting a
        suggestion nobody can ever see is the exact dead end this feature was
        built to remove.
        """
        logger.info(f"WYR submit opened by {interaction.user} in guild {interaction.guild_id}")

        try:
            # Refused before the builder even opens: a suggestion cannot exist
            # without the submitter's id attached to it, so there is no version
            # of this that respects the opt-out.
            if await _opted_out(interaction.client, interaction.user.id, "wyr", interaction.guild_id):
                await interaction.response.send_message(
                    OPTED_OUT_SUBMIT_NOTICE, ephemeral=True
                )
                return

            settings = await WYRQuestionActions.get_submission_settings(interaction.guild_id)

            if not settings["enabled"]:
                await send_setup_notice(
                    interaction,
                    what="question suggestions",
                    path="WYR Settings -> Question Bank -> Member Suggestions",
                    detail="Suggestions are turned off in this server right now.",
                )
                return

            if not settings["review_channel_id"] and not settings["moderator_role_id"]:
                await interaction.response.send_message(
                    "Suggestions are turned on here, but nobody is set up to review "
                    "them yet, so yours would not reach anyone. Please let a server "
                    "admin know.",
                    ephemeral=True,
                )
                return

            waiting = await wyr_submissions.count_open_for_user(
                interaction.guild_id, interaction.user.id
            )
            if waiting >= settings["max_pending"]:
                await interaction.response.send_message(
                    f"You already have **{waiting}** suggestion(s) waiting to be "
                    f"reviewed. Once one of those is handled you can send another.",
                    ephemeral=True,
                )
                return

            formats = await WYRQuestionActions.get_question_formats(interaction.guild_id)
            view = SubmissionBuilderView(
                member_id=interaction.user.id,
                formats=formats,
                on_submit=self.cog.process_submission,
            )
            await interaction.response.send_message(view=view, ephemeral=True)
            from Features.usage_tracking import record_success
            record_success(interaction, "wyr", "submit_opened")

        except Exception as e:
            logger.error(f"Error opening WYR submit for {interaction.user}: {e}", exc_info=True)
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    f"❌ Something went wrong opening the suggestion box.\n\n{SUPPORT_LINE}",
                    ephemeral=True,
                )

    @app_commands.command(name="stats", description="Check WYR voting statistics for yourself or another user")
    @app_commands.describe(user="User to check stats for (defaults to yourself)")
    async def wyr_stats(self, interaction: discord.Interaction, user: discord.Member = None):
        """
        Check WYR voting statistics for yourself or another user.
        """
        target_user = user or interaction.user
        logger.info(f"WYR stats requested by {interaction.user} for user {target_user} (ID: {target_user.id})")

        try:
            with PerformanceLogger(logger, f"wyr_stats_lookup_{target_user.id}"):
                stats = await self.cog.get_user_stats(target_user.id, interaction.guild_id)

                embed = discord.Embed(
                    title=f" WYR Stats for {target_user.display_name}",
                    color=discord.Color.green()
                )

                embed.add_field(
                    name=f"{OPTION1_EMOJI} Option 1 Votes",
                    value=f"{stats['option1_votes']:,}",
                    inline=True
                )
                embed.add_field(
                    name=f"{OPTION2_EMOJI} Option 2 Votes",
                    value=f"{stats['option2_votes']:,}",
                    inline=True
                )
                # Options 3 and up only appear once the member has actually used
                # them, so a server posting two-option questions keeps the
                # compact layout it has always had.
                for number in range(3, MAX_OPTIONS + 1):
                    if stats.get(f"option{number}_votes", 0) > 0:
                        embed.add_field(
                            name=f"{OPTION_EMOJI[number]} Option {number} Votes",
                            value=f"{stats[f'option{number}_votes']:,}",
                            inline=True
                        )
                embed.add_field(
                    name="️ Total Votes",
                    value=f"{stats['total_votes']:,}",
                    inline=True
                )

                if stats['total_votes'] > 0:
                    total = stats['total_votes']
                    pref_lines = [
                        f"Option 1: {(stats['option1_votes'] / total) * 100:.1f}%",
                        f"Option 2: {(stats['option2_votes'] / total) * 100:.1f}%",
                    ]
                    for number in range(3, MAX_OPTIONS + 1):
                        votes = stats.get(f"option{number}_votes", 0)
                        if votes > 0:
                            pref_lines.append(f"Option {number}: {(votes / total) * 100:.1f}%")
                    embed.add_field(
                        name=" Voting Preference",
                        value="\n".join(pref_lines),
                        inline=False
                    )

                # Add timestamps if available
                if stats.get('first_vote'):
                    embed.add_field(
                        name=" First Vote",
                        value=f"<t:{int(stats['first_vote'].timestamp())}:R>",
                        inline=True
                    )
                if stats.get('last_vote'):
                    embed.add_field(
                        name=" Last Vote",
                        value=f"<t:{int(stats['last_vote'].timestamp())}:R>",
                        inline=True
                    )

                embed.set_thumbnail(url=target_user.display_avatar.url)
                await interaction.response.send_message(embed=embed)
                # Counted only once the stats are shown, never for the error below.
                from Features.usage_tracking import record_success
                record_success(interaction, "wyr", "stats")

                logger.info(f"WYR stats successfully displayed for {target_user} (Total votes: {stats['total_votes']})")

        except Exception as e:
            logger.error(f"Error retrieving WYR stats for {target_user}: {e}", exc_info=True)
            await interaction.response.send_message(
                f"❌ An error occurred while fetching stats.\n\n{SUPPORT_LINE}", ephemeral=True
            )

    @app_commands.command(name="notify", description="Get pinged (or stop being pinged) when a new WYR question is posted")
    async def wyr_notify_command(self, interaction: discord.Interaction):
        """Show the member's notification state with the one button that changes it."""
        logger.info(f"WYR notify settings opened by {interaction.user} (ID: {interaction.user.id})")

        try:
            content, view = await wyr_notify.build_status_view(interaction.user)
            # No view when notifications are unavailable; send_message rejects a None one.
            extra = {"view": view} if view is not None else {}
            await interaction.response.send_message(content=content, ephemeral=True, **extra)
            # Counted only when the menu came with its button: "not available here" is a
            # refusal, and an error below is not a use.
            if view is not None:
                from Features.usage_tracking import record_success
                record_success(interaction, "wyr", "notify_menu")
        except Exception as e:
            logger.error(f"Error opening WYR notify settings for {interaction.user}: {e}", exc_info=True)
            await interaction.response.send_message(
                f"❌ An error occurred while checking your notification settings.\n\n{SUPPORT_LINE}",
                ephemeral=True,
            )

    @app_commands.command(name="results", description="Show results for a specific WYR question")
    @app_commands.describe(message_id="Message ID of the WYR question to check results for")
    async def wyr_results(self, interaction: discord.Interaction, message_id: str = None):
        """
        Show results for a specific WYR question.
        """
        logger.info(f"WYR results requested by {interaction.user} for message ID: {message_id}")

        if not message_id:
            logger.warning(f"WYR results request missing message ID from {interaction.user}")
            await interaction.response.send_message(
                "Please provide the message ID of the WYR question you want to check results for.", ephemeral=True)
            return

        try:
            # Get question ID from mapping
            question_id = await self.cog.get_question_id_from_message(
                int(message_id), guild_id=interaction.guild_id)
            if not question_id:
                logger.warning(f"No question mapping found for message ID {message_id} by {interaction.user}")
                await interaction.response.send_message(
                    "No WYR question found for that message ID. It might be from an older post.", ephemeral=True)
                return

            # Get results using the question ID
            results = await self.cog.get_question_results(question_id, interaction.guild_id)
            if not results:
                logger.warning(f"Could not fetch results for question {question_id} from message {message_id}")
                await interaction.response.send_message("❌ Could not fetch results for that question.", ephemeral=True)
                return

            # An open-ended question has no options, so there is nothing to
            # tally. Say so rather than drawing empty bars for options that do
            # not exist.
            if results.get("format") == FORMAT_OPEN:
                await interaction.response.send_message(
                    "That one is an open-ended question - there are no options to tally. "
                    "Jump into its thread and add your answer.",
                    ephemeral=True,
                )
                return

            # Create visual progress bars
            def create_bar(percentage, length=20):
                filled = int(percentage / 100 * length)
                return "█" * filled + "░" * (length - filled)

            def results_embed():
                # Built fresh for each send: the art helper puts its thumbnail on it.
                embed = discord.Embed(
                    title="📊 Question Results",
                    color=discord.Color.green()
                )
                for entry in results.get("options") or []:
                    bar = create_bar(entry["percentage"])
                    embed.add_field(
                        name=f"{OPTION_EMOJI.get(entry['number'], '•')} {entry['text']}",
                        value=f"{bar} {entry['percentage']:.1f}% ({entry['votes']} votes)",
                        inline=False
                    )

                embed.add_field(
                    name=" Total Votes",
                    value=f"{results['total_votes']} people have voted",
                    inline=False
                )
                return embed

            # With the results crest as its thumbnail where the bot may attach files;
            # otherwise exactly as before (utils/assets.send_with_art).
            await send_with_art(
                interaction.response.send_message, ART_WYR_RESULTS,
                lambda: {"embed": results_embed()},
                can_attach=interaction_can_attach(interaction),
                guild_id=interaction.guild_id,
            )
            # Counted only once the results are shown: a missing or unknown id, an
            # open-ended question and an error are not a use.
            from Features.usage_tracking import record_success
            record_success(interaction, "wyr", "results")
            logger.info(f"Successfully showed results for question {question_id} via command")

        except (ValueError, discord.NotFound):
            logger.warning(f"Invalid or not found message ID {message_id} requested by {interaction.user}")
            await interaction.response.send_message("Invalid message ID or message not found.", ephemeral=True)
        except Exception as e:
            logger.error(f"Error fetching WYR results for message {message_id}: {e}", exc_info=True)
            await interaction.response.send_message(
                f"An error occurred while fetching results.\n\n{SUPPORT_LINE}", ephemeral=True
            )

    @app_commands.command(name="leaderboard", description="Show the WYR voting leaderboard")
    @app_commands.describe(limit="Number of users to show in leaderboard (default: 10)")
    async def wyr_leaderboard(self, interaction: discord.Interaction,
                              limit: app_commands.Range[int, 1, 25] = 10):
        """
        Show the WYR voting leaderboard using the dedicated leaderboard collection.
        """
        logger.info(f"WYR leaderboard requested by {interaction.user} with limit: {limit}")

        shown = False
        try:
            with PerformanceLogger(logger, f"wyr_leaderboard_generation_limit_{limit}"):
                # Get top users from leaderboard collection - filtered to current guild
                top_users = await db_manager.daily_wyr_leaderboard.find_many(
                    filter_dict={"guild_id": str(interaction.guild_id)},
                    sort=[("total_votes", -1)],
                    limit=limit
                )

                if not top_users:
                    logger.info("No WYR voting data available for leaderboard")
                    # No votes on a server with no WYR channel means questions were
                    # never switched on, so point at setup instead of implying
                    # nobody has voted.
                    guild_config = await get_config(interaction.guild_id)
                    if not guild_config.wyr.get("channel_id"):
                        await send_setup_notice(
                            interaction,
                            what="Would You Rather",
                            path="WYR Settings -> WYR Channel",
                            detail="No questions have been posted, so there is nothing to rank yet.",
                        )
                        return
                    await interaction.response.send_message("No voting data available yet!")
                    # An empty leaderboard is still the leaderboard; the setup notice
                    # above is not.
                    from Features.usage_tracking import record_success
                    record_success(interaction, "wyr", "stats")
                    return

                # Every refusal above was answered directly. The leaderboard is public
                # and carries an upload, so the command is answered publicly at once
                # (it shows as thinking) and the leaderboard follows, leaving the member
                # lookups and the upload out of Discord's three-second window.
                await interaction.response.defer(thinking=True)
                leaderboard_text = ""
                for i, user_data in enumerate(top_users, 1):
                    try:
                        user = await self.cog.bot.fetch_user(int(user_data["user_id"]))
                        emoji = "" if i == 1 else "" if i == 2 else "" if i == 3 else ""
                        vote_count = user_data["total_votes"]
                        leaderboard_text += f"{emoji} **{i}.** {user.mention} - {vote_count:,} votes\n"
                    except Exception:
                        vote_count = user_data["total_votes"]
                        leaderboard_text += f" **{i}.** Unknown User - {vote_count:,} votes\n"
                        logger.warning(f"Could not fetch user data for user ID {user_data.get('user_id')}")

                def leaderboard_embed():
                    # Built fresh for each send: the art helper puts its thumbnail on it.
                    embed = discord.Embed(
                        title=" WYR Voting Leaderboard",
                        description="Most active voters in Would You Rather questions",
                        color=discord.Color.gold()
                    )
                    embed.description = leaderboard_text
                    embed.set_footer(text=f"Showing top {min(limit, len(top_users))} voters")
                    return embed

                # With the leaderboard crest as its thumbnail where the bot may attach
                # files; otherwise exactly as before (utils/assets.send_with_art).
                await send_with_art(
                    interaction.followup.send, ART_WYR_LEADERBOARD,
                    lambda: {"embed": leaderboard_embed()},
                    can_attach=interaction_can_attach(interaction),
                    guild_id=interaction.guild_id,
                )
                shown = True
                from Features.usage_tracking import record_success
                record_success(interaction, "wyr", "stats")
                logger.info(f"WYR leaderboard successfully generated with {len(top_users)} users")

        except Exception as e:
            logger.error(f"Error generating WYR leaderboard: {e}", exc_info=True)
            if shown:
                # The leaderboard is up; nothing to take back or add.
                return
            await _private_error(
                interaction,
                f"❌ An error occurred while generating the leaderboard.\n\n{SUPPORT_LINE}",
            )


class WYR(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._posted_today: set = set()
        self._last_cleanup_date: str = ""
        # guild_id -> the local date a Skip First Post was decided for but could
        # not yet be stored (a database error). Retried every tick; it stops the
        # skip from moving on to the next day (see _evaluate_guild_due).
        self._skip_pending: dict = {}
        # Track startup tasks so cog_unload can cancel them (they wait_until_ready and
        # would otherwise linger past an unload/reload).
        self._bg_tasks = [
            self.bot.loop.create_task(self.initialize_database()),
            self.bot.loop.create_task(self._register_views()),
        ]
        # Add the command group to the bot
        self.wyr_commands = WYRCommandGroup(self)
        self.bot.tree.add_command(self.wyr_commands)

        logger.info("WYR cog initialized - starting database initialization")

    async def cog_unload(self):
        """Clean up when cog is unloaded"""
        logger.info("WYR cog unloading - cleaning up")

        for task in getattr(self, "_bg_tasks", []):
            task.cancel()

        if self.wyr_tick.is_running():
            self.wyr_tick.cancel()
        self.bot.tree.remove_command("wyr")
        logger.info("WYR command group removed from bot tree")

    def forget_guild(self, guild_id) -> None:
        """Drop what this process remembers about one server's daily schedule: the
        "already handled today" marks and a Skip First Post still waiting to be stored.

        For the admin panel's Delete Server Data (2026-12-22), which deletes the stored
        schedule; without this the memory would still call today settled for a server
        whose records are gone. Keys are compared as strings, so an int or str id both
        match."""
        gid = str(guild_id)
        self._posted_today = {key for key in self._posted_today if str(key[0]) != gid}
        skip_pending = getattr(self, "_skip_pending", None) or {}
        for key in [k for k in skip_pending if str(k) == gid]:
            del skip_pending[key]

    async def _register_views(self):
        """Register persistent views after bot is ready"""
        await self.bot.wait_until_ready()
        # Register the view without question_id and cog - they will be set when needed.
        # Registered with the full option set so wyr:option4 and wyr:option5 also
        # resolve on a post that outlived a restart; the question id is recovered
        # from the message mapping when a button is actually clicked.
        self.bot.add_view(WYRView(option_count=MAX_OPTIONS))
        # Review posts outlive restarts too. Registered with no submission id;
        # the handlers recover it from the message the buttons sit on.
        self.bot.add_view(SubmissionReviewView())
        logger.info("Persistent WYRView and SubmissionReviewView registered after bot ready")

    async def initialize_database(self):
        """
        Initialize the database connection using the new DatabaseManager.
        """
        try:
            with PerformanceLogger(logger, "wyr_database_initialization"):
                # Initialize the global database manager if not already initialized
                if not db_manager._initialized:
                    await db_manager.initialize()

                logger.info(f"{s}✅ WYR database initialized successfully")

                # Start the per-guild tick loop
                if not self.wyr_tick.is_running():
                    self.wyr_tick.start()
                    logger.info("WYR tick loop started")

        except Exception as e:
            logger.error(f"{s}❌ Failed to initialize WYR database: {e}", exc_info=True)

    async def store_message_question_mapping(self, message_id, question_id, channel_id=None, guild_id=None,
                                             manual=False):
        """
        Store the relationship between message ID and question ID in the database.

        ``manual`` marks an off-schedule post (Post a Question Now). The daily
        schedule ignores those when deciding whether today's question is already
        out, so a test post in a staff channel cannot cancel the real one.
        """
        try:
            with PerformanceLogger(logger, f"store_mapping_{message_id}"):
                # Snowflake IDs are stored as strings; question_id is an internal
                # question number, not a snowflake, and stays an int.
                mapping_data = {
                    "message_id": str(message_id),
                    "question_id": question_id,
                    "created_at": datetime.now(timezone.utc),
                    "channel_id": str(channel_id) if channel_id is not None else None,
                    "guild_id": str(guild_id) if guild_id is not None else None
                }
                if manual:
                    mapping_data["manual"] = True

                # Use the new database manager to create the mapping
                await db_manager.daily_wyr_mappings.create_one(mapping_data)
                logger.info(f"Stored message-question mapping: message {message_id} -> question {question_id}")

        except Exception as e:
            logger.error(f"Error storing message-question mapping for message {message_id}: {e}", exc_info=True)

    async def get_question_id_from_message(self, message_id, guild_id=None):
        """
        Get question ID from message ID using the stored mapping.

        ``guild_id`` is given when the id was typed by a member: a post of another
        server is then not found (a mapping stored without a server still is).
        """
        try:
            with PerformanceLogger(logger, f"get_question_id_{message_id}"):
                # Use the new database manager to find the mapping
                query = {"message_id": str(message_id)}
                if guild_id is not None:
                    query["guild_id"] = {"$in": [str(guild_id), None]}
                mapping = await db_manager.daily_wyr_mappings.find_one(query)

                if mapping:
                    question_id = mapping.get("question_id")
                    logger.info(f"Retrieved question ID {question_id} for message {message_id}")
                    return question_id
                else:
                    logger.warning(f"No mapping found for message ID {message_id}")
                    return None

        except Exception as e:
            logger.error(f"Error retrieving question ID for message {message_id}: {e}", exc_info=True)
            return None

    async def get_message_id_from_question(self, question_id):
        """
        Get message ID from question ID using the stored mapping.
        """
        try:
            with PerformanceLogger(logger, f"get_message_id_{question_id}"):
                # Use the new database manager to find the mapping
                mapping = await db_manager.daily_wyr_mappings.find_one({"question_id": question_id})

                if mapping:
                    message_id = mapping.get("message_id")
                    logger.info(f"Retrieved message ID {message_id} for question {question_id}")
                    return int(message_id) if message_id else None
                else:
                    logger.warning(f"No mapping found for question ID {question_id}")
                    return None

        except Exception as e:
            logger.error(f"Error retrieving message ID for question {question_id}: {e}", exc_info=True)
            return None

    async def repair_vote_counts(self) -> int:
        """Finish every vote count still owed, then forget old landed move ids.

        Runs once a day. A vote owes its count when a click could not finish
        it: a move left on file (``count_move``), or a stored option that is
        not the one counted. Each is settled the same way a click would settle
        it, so nothing lands twice. Returns how many votes were settled.

        A move's id stays on its question to block a repeat of the same move.
        It is forgotten in two steps, by order of operations so it can never
        let a move land twice:

        * An id is never forgotten while any vote still points at it (its move
          is still owed, or landed and not yet confirmed). An id is written to
          one vote when its move is claimed, before the move can land, and
          leaves that vote only with that move's confirm, so once no vote
          points at it none ever will again.
        * A settler may still hold a copy of the vote read just before the
          confirm. So an id older than a day with no vote pointing at it is
          first marked ``forget_at``, and only removed on a run at least a day
          later, checked again. A late repeat would need a settler stalled a
          whole day between reading the vote and counting it.
        """
        votes = getattr(db_manager, "daily_wyr_votes", None)
        questions = getattr(db_manager, "daily_wyr", None)
        if votes is None or questions is None:
            return 0
        now = datetime.now(timezone.utc)
        settled = 0
        try:
            owed = await votes.find_many({
                "updated_at": {"$lt": now - timedelta(seconds=STALE_MOVE_SECONDS)},
                "$or": [
                    {MOVE_FIELD: {"$exists": True}},
                    {COUNTED_FIELD: {"$exists": True},
                     "$expr": {"$ne": ["$option", f"${COUNTED_FIELD}"]}},
                ],
            })
            for vote in owed:
                key = {k: vote.get(k) for k in ("question_id", "guild_id", "user_id")}
                try:
                    await _settle_vote_count(vote.get("question_id"), str(vote.get("guild_id")), key)
                    settled += 1
                except Exception as e:
                    logger.error(f"Could not settle the vote count owed on question {vote.get('question_id')}: {e}")

            cutoff = now - timedelta(seconds=APPLIED_MOVE_KEEP_SECONDS)
            marked = await questions.find_many({APPLIED_FIELD: {"$exists": True}},
                                               projection={APPLIED_FIELD: 1})
            for question in marked:
                to_mark, to_remove = [], []
                for move_id, stamp in (question.get(APPLIED_FIELD) or {}).items():
                    if isinstance(stamp, dict) and FORGET_KEY in stamp:
                        when, bucket = stamp.get(FORGET_KEY), to_remove
                    else:
                        when = stamp.get("void_at") if isinstance(stamp, dict) else stamp
                        bucket = to_mark
                    if isinstance(when, datetime) and when.tzinfo is None:
                        when = when.replace(tzinfo=timezone.utc)
                    if isinstance(when, datetime) and when < cutoff:
                        bucket.append(move_id)
                if not to_mark and not to_remove:
                    continue
                # Read AFTER the candidates: a vote that points at one now keeps it.
                pointed = await votes.find_many(
                    {f"{MOVE_FIELD}.id": {"$in": to_mark + to_remove}}, projection={MOVE_FIELD: 1})
                in_use = {(vote.get(MOVE_FIELD) or {}).get("id") for vote in pointed}
                to_mark = [m for m in to_mark if m not in in_use]
                to_remove = [m for m in to_remove if m not in in_use]
                update: dict = {}
                if to_mark:
                    update["$set"] = {f"{APPLIED_FIELD}.{m}": {FORGET_KEY: now} for m in to_mark}
                if to_remove:
                    update["$unset"] = {f"{APPLIED_FIELD}.{m}": "" for m in to_remove}
                if update:
                    await questions.update_one({"_id": question["_id"]}, update)
            if settled:
                logger.info(f"Repaired {settled} vote count(s) a click could not finish")
        except Exception as e:
            logger.error(f"Error repairing vote counts: {e}", exc_info=True)
        return settled

    async def cleanup_old_mappings(self):
        """
        Clean up old message-question mappings per-guild using each guild's
        configured mapping_cleanup_days setting.
        """
        try:
            with PerformanceLogger(logger, "cleanup_old_mappings"):
                config_mgr = await get_guild_config_manager()
                guilds = await config_mgr.get_all_configured_guilds()
                total_deleted = 0

                for guild_id in guilds:
                    try:
                        guild_config = await config_mgr.get_config(guild_id)
                        days_old = guild_config.wyr.get("mapping_cleanup_days", 30)
                        cutoff_date = datetime.now(timezone.utc) - timedelta(days=days_old)

                        result = await db_manager.daily_wyr_mappings.delete_many({
                            "guild_id": str(guild_id),
                            "created_at": {"$lt": cutoff_date},
                        })
                        total_deleted += result or 0
                    except Exception as e:
                        logger.error(f"Error cleaning mappings for guild {guild_id}: {e}", exc_info=True)

                if total_deleted:
                    logger.info(f"Cleaned up {total_deleted} old message-question mappings")

        except Exception as e:
            logger.error(f"Error cleaning up old mappings: {e}", exc_info=True)

    async def get_last_post_time(self, guild_id):
        """Get the timestamp of the most recent scheduled post for a guild from the database.

        Manual posts (Post a Question Now) are excluded: they are off-schedule by
        definition and must not count as today's scheduled question. A mapping with
        no ``manual`` field is a scheduled post - or predates the field, when the
        two could not be told apart and counting it keeps the old behavior.
        """
        try:
            mappings = await db_manager.daily_wyr_mappings.find_many(
                filter_dict={"guild_id": str(guild_id), "manual": {"$ne": True}},
                sort=[("created_at", -1)],
                limit=1
            )
            if mappings:
                return mappings[0].get("created_at")
            return None
        except Exception as e:
            logger.error(f"Error getting last post time for guild {guild_id}: {e}", exc_info=True)
            return None

    async def get_day_outcome(self, guild_id):
        """The stored record of how this guild's latest scheduled day was settled.

        Returns the WYR_Schedule document (``local_date``, ``outcome``, ``reason``)
        or None. Fails open: if the record cannot be read the schedule behaves
        exactly as it did before records existed, falling back on the last
        scheduled post in the mapping collection.
        """
        try:
            return await db_manager.daily_wyr_schedule.find_one({"guild_id": str(guild_id)})
        except Exception as e:
            logger.error(f"Error reading the WYR day record for guild {guild_id}: {e}", exc_info=True)
            return None

    async def record_day_outcome(self, guild_id, local_date: str, outcome: str,
                                 reason: str = "", tz_name: str = "") -> bool:
        """Store how this guild's local day was settled, so a restart honours it.

        One document per guild, replaced in a single atomic upsert on the unique
        ``guild_id`` key. Two upserts racing to create it can collide on that
        key; the loser simply retries once and lands as an update.
        """
        gid = str(guild_id)
        update = {"$set": {
            "guild_id": gid,
            "local_date": local_date,
            "outcome": outcome,
            "reason": reason,
            "timezone": tz_name,
            # A BSON date on purpose: the collection's TTL index reads it.
            "recorded_at": datetime.now(timezone.utc),
        }}
        for attempt in (1, 2):
            try:
                await db_manager.daily_wyr_schedule.update_one(
                    {"guild_id": gid}, update, upsert=True,
                )
                return True
            except DuplicateKeyError:
                if attempt == 2:
                    logger.error(f"Could not record the WYR day for guild {guild_id}: duplicate key twice")
                    return False
            except Exception as e:
                logger.error(f"Could not record the WYR day for guild {guild_id}: {e}", exc_info=True)
                return False
        return False

    # Posts for guilds that are due in the same tick run concurrently (bounded),
    # so 200 servers sharing a 12:00 slot don't serialize into a multi-minute
    # backlog that pushes the next tick past its window.
    _POST_CONCURRENCY = 10

    @tasks.loop(minutes=1)
    async def wyr_tick(self):
        """Every minute, post for any guild that is due, with bounded concurrency."""
        try:
            config_mgr = await get_guild_config_manager()
            guilds = await config_mgr.get_all_configured_guilds()

            # Clean stale entries from _posted_today. Each key holds the GUILD's
            # local date, which can trail the UTC date by up to a day, so keep
            # anything from UTC yesterday on. Cutting at UTC today evicted a
            # western server's key at UTC midnight while its own day was still
            # running, and a skipped first post then went out that evening.
            now_utc = datetime.now(timezone.utc)
            today_str = now_utc.strftime("%Y-%m-%d")
            keep_from = (now_utc - timedelta(days=1)).strftime("%Y-%m-%d")
            self._posted_today = {
                key for key in self._posted_today
                if key[1] >= keep_from
            }

            # Run mapping cleanup once per UTC day
            if today_str != self._last_cleanup_date:
                self._last_cleanup_date = today_str
                await self.cleanup_old_mappings()
                await self.repair_vote_counts()

            # Phase 1 - figure out which guilds are due. Cheap (config + one DB
            # read each) and sequential so the schedule bookkeeping stays simple.
            due: list[tuple] = []
            for guild_id in guilds:
                try:
                    decision = await self._evaluate_guild_due(guild_id, config_mgr)
                    if decision is not None:
                        due.append(decision)
                except Exception as guild_error:
                    logger.error(f"Error checking WYR schedule for guild {guild_id}: {guild_error}", exc_info=True)

            if not due:
                return

            # Phase 2 - post concurrently with a cap. Mark a guild as posted only
            # on success so transient failures retry next tick.
            sem = asyncio.Semaphore(self._POST_CONCURRENCY)

            async def _run(guild_id, guild_config, today_key):
                async with sem:
                    try:
                        outcome = await self.post_daily_question_for_guild(guild_id, guild_config)
                    except Exception as e:
                        logger.error(f"Error posting WYR to guild {guild_id}: {e}", exc_info=True)
                        outcome = POST_FAILED
                    # "no_content" is a settled state, not a transient failure:
                    # a guild drawing only from its own empty bank has nothing to
                    # post and will still have nothing a minute from now. Treating
                    # it as a failure would re-evaluate that guild every minute for
                    # the rest of the day. Only a real failure retries.
                    if outcome in (POST_SENT, POST_NO_CONTENT):
                        self._posted_today.add(today_key)
                        # Stored too, so a restart later today does not run the
                        # day again. A "sent" day would also be found through the
                        # mapping, but "nothing to post" leaves no other trace.
                        await self.record_day_outcome(
                            guild_id, today_key[1], outcome,
                            reason=NO_CONTENT_REASON if outcome == POST_NO_CONTENT else "",
                            tz_name=guild_config.wyr.get("timezone", ""),
                        )

            await asyncio.gather(*(_run(*d) for d in due))

        except Exception as e:
            logger.error(f"Error in WYR tick loop: {e}", exc_info=True)

    async def _evaluate_guild_due(self, guild_id, config_mgr):
        """Decide whether a guild should post now.

        Returns (guild_id, guild_config, today_key) if it is due, else None.
        Guilds already handled today (in-memory or per the DB) and the
        skip-initial-post case are recorded in `_posted_today` here so they are
        not reconsidered, but they never enter the posting phase.
        """
        guild_config = await config_mgr.get_config(guild_id)
        if not guild_config.wyr.get("enabled", False) or not guild_config.wyr["channel_id"]:
            return None

        hour = guild_config.wyr["post_hour"]
        minute = guild_config.wyr["post_minute"]
        tz_name = guild_config.wyr["timezone"]
        tz = pytz.timezone(tz_name)
        now = datetime.now(tz)

        today_key = (guild_id, now.strftime("%Y-%m-%d"))

        # Fast in-memory check - already handled this guild today
        if today_key in self._posted_today:
            return None

        scheduled_now = now.hour == hour and now.minute == minute
        scheduled_passed = (now.hour > hour) or (now.hour == hour and now.minute >= minute)

        if not (scheduled_now or scheduled_passed):
            return None

        # The stored record of today, in the guild's own calendar. It survives
        # a restart, which the in-memory set does not, so a day settled before
        # the restart (posted, skipped, or nothing to post) stays settled.
        local_date = today_key[1]
        record = await self.get_day_outcome(guild_id)
        if (record and record.get("local_date") == local_date
                and record.get("outcome") in SETTLED_DAY_OUTCOMES):
            self._posted_today.add(today_key)
            logger.info(
                f"Skipping WYR for guild {guild_id}: today ({local_date} {tz_name}) "
                f"is already settled as {record.get('outcome')}"
                + (f" ({record.get('reason')})" if record.get("reason") else "")
            )
            return None

        # Check DB for the last post time - skip if already posted today
        last_post = await self.get_last_post_time(guild_id)

        if last_post:
            if last_post.tzinfo is None:
                last_post = last_post.replace(tzinfo=timezone.utc)
            last_post_local = last_post.astimezone(tz)
            if last_post_local.date() == now.date():
                self._posted_today.add(today_key)
                logger.info(
                    f"Skipping WYR for guild {guild_id}: already posted today "
                    f"({last_post_local.strftime('%Y-%m-%d %H:%M')} {tz_name})"
                )
                return None

        # First-time setup: allow admin to skip the initial catch-up post
        if not last_post and guild_config.wyr.get("skip_initial_post", False):
            skip_pending = getattr(self, "_skip_pending", None)
            if skip_pending is None:
                skip_pending = self._skip_pending = {}
            skip_day = skip_pending.get(guild_id, local_date)
            if skip_day == local_date:
                # Recorded BEFORE the flag is cleared, and the flag is cleared
                # ONLY once the skip is on record. A restart in between finds the
                # flag still set and skips again, which is the same answer; a
                # flag cleared without the record would send the skipped post.
                if not await self.record_day_outcome(
                    guild_id, local_date, DAY_SKIPPED, reason=SKIP_REASON_INITIAL, tz_name=tz_name,
                ):
                    # Not settled: no post now, and tried again next tick.
                    skip_pending[guild_id] = local_date
                    logger.warning(
                        f"Skipping initial WYR post for guild {guild_id}, but the skip could not be "
                        f"stored yet; keeping Skip First Post on and retrying"
                    )
                    return None
                skip_pending.pop(guild_id, None)
                self._posted_today.add(today_key)
                guild_config.wyr["skip_initial_post"] = False
                await config_mgr.save_config(guild_config)
                logger.info(f"Skipping initial WYR post for guild {guild_id} (skip_initial_post flag)")
                return None
            # The skip belonged to an earlier local day that never got on record
            # (the database was down all that day). That day is over, and one
            # skipped day is all the admin asked for: the flag is cleared and
            # today posts as normal.
            skip_pending.pop(guild_id, None)
            guild_config.wyr["skip_initial_post"] = False
            try:
                await config_mgr.save_config(guild_config)
            except Exception as e:
                logger.error(f"Could not clear Skip First Post for guild {guild_id}: {e}", exc_info=True)
            logger.info(
                f"Skip First Post for guild {guild_id} was meant for {skip_day}; "
                f"posting as normal on {local_date}"
            )

        if scheduled_now:
            logger.info(f"Posting scheduled WYR for guild {guild_id} at {hour:02d}:{minute:02d}")
        else:
            logger.info(
                f"Catch-up WYR post for guild {guild_id} "
                f"(scheduled {hour:02d}:{minute:02d}, now {now.strftime('%H:%M')})"
            )

        return (guild_id, guild_config, today_key)

    @wyr_tick.before_loop
    async def before_wyr_tick(self):
        """Wait until bot is ready before starting tick loop."""
        await self.bot.wait_until_ready()

    async def post_daily_question_for_guild(self, guild_id, guild_config) -> str:
        """
        Post a daily WYR question for a single guild using per-guild settings.

        Returns one of ``POST_SENT`` / ``POST_NO_CONTENT`` / ``POST_FAILED``.

        The three-way answer exists because "nothing to post" and "the post
        failed" need opposite handling. The caller retries a failure on the next
        tick, which is right for a permissions blip or a 5xx. It must NOT retry
        an empty bank: a guild drawing only from its own questions before it has
        added any would otherwise be re-evaluated every single minute for the
        rest of the day.
        """
        if not guild_config.wyr.get("enabled", False):
            return POST_NO_CONTENT

        logger.info(f"Posting scheduled WYR question for guild {guild_id}")

        try:
            with PerformanceLogger(logger, f"wyr_post_guild_{guild_id}"):
                channel = in_guild(
                    self.bot.get_channel(guild_config.wyr["channel_id"]), guild_id, where="WYR post",
                )
                if not channel:
                    # The channel may simply not be in cache yet after a restart,
                    # so this is a retryable failure rather than a settled state.
                    logger.warning(f"WYR channel {guild_config.wyr['channel_id']} not found for guild {guild_id}")
                    return POST_FAILED

                category = guild_config.wyr.get("default_category", "sfw")

                # The daily post is unattended, so an NSFW-only category aimed at
                # a channel that is not age-restricted falls back to SFW rather
                # than skipping the day entirely. A "mixed" category needs no
                # special case - the fetch narrows it to SFW on its own.
                allow_nsfw = _channel_allows_nsfw(channel)
                if category == "nsfw" and not allow_nsfw:
                    logger.warning(
                        f"Guild {guild_id} has WYR category 'nsfw' but channel "
                        f"{channel.id} is not age-restricted - posting an SFW question instead"
                    )
                    category = "sfw"

                question = await self.get_next_question(
                    category,
                    guild_id=guild_id,
                    allow_nsfw=allow_nsfw,
                    question_source=guild_config.wyr.get("question_source", "both"),
                    question_formats=guild_config.wyr.get("question_formats"),
                )
                if not question:
                    logger.warning(
                        f"Guild {guild_id} has no {category} question available to post "
                        f"(source: {guild_config.wyr.get('question_source', 'both')}, "
                        f"formats: {guild_config.wyr.get('question_formats')}). Add questions "
                        f"through the admin panel under WYR Settings -> Question Bank."
                    )
                    return POST_NO_CONTENT

                view = self.build_question_view(question)

                # Build ping content if role is configured
                ping_content = f"<@&{guild_config.wyr['ping_role_id']}>" if guild_config.wyr.get("ping_role_id") else None
                # Explicit override: the bot's global default suppresses role pings,
                # but the configured WYR ping role is an intentional ping.
                # The question crest rides along as the embed's thumbnail where the bot
                # may attach files; otherwise, or if Discord refuses it, the post goes
                # out exactly as before (utils/assets.send_with_art). The post is never
                # edited afterwards (a vote answers privately), so it uploads once.
                message = await send_with_art(
                    channel.send, ART_WYR_DAILY,
                    lambda: {
                        "content": ping_content,
                        "embed": self.create_question_embed(question),
                        "view": view,
                        "allowed_mentions": discord.AllowedMentions(roles=True),
                    },
                    can_attach=channel_can_attach(channel),
                    guild_id=guild_id,
                )

                # Store the message-question mapping with guild info
                await self.store_message_question_mapping(
                    message.id,
                    question["_id"],
                    channel_id=guild_config.wyr["channel_id"],
                    guild_id=guild_id
                )

                # Read thread settings from guild config, per format
                thread_name_fmt, starter_msg = _thread_templates(guild_config, question)
                archive_dur = guild_config.wyr.get("thread_auto_archive", 1440)
                tz_name = guild_config.wyr.get("timezone", "America/Chicago")
                tz = pytz.timezone(tz_name)
                now = datetime.now(tz)

                thread_name = _format_wyr_string(thread_name_fmt, question, now)[:100]
                try:
                    thread = await message.create_thread(
                        name=thread_name,
                        auto_archive_duration=archive_dur
                    )
                    await thread.send(_format_wyr_string(starter_msg, question, now))
                except discord.HTTPException as e:
                    # The question is up, so it still counts as used below.
                    logger.warning(f"Posted the daily WYR in guild {guild_id} but could not open its thread: {e}")

                await self.increment_used_count(question["_id"], guild_id)
                from Features.usage_tracking import record_feature
                record_feature(self.bot, guild_id, "wyr", "posted")
                logger.info(f"Posted WYR question {question['_id']} in guild {guild_id}, channel {guild_config.wyr['channel_id']}")
                return POST_SENT

        except Exception as e:
            logger.error(f"Error posting WYR to guild {guild_id}: {e}", exc_info=True)
            return POST_FAILED

    async def post_question_now(self, channel, *, category=None,
                                random_pick=False) -> tuple:
        """Post one question to a channel on demand. Returns ``(ok, message)``.

        This is what `/wyr post` used to be. It moved here so the admin panel
        can drive it: the command was a subcommand of `/wyr`, and Discord only
        honours ``default_member_permissions`` on TOP-LEVEL commands, so there
        was no way to hide it from members who could never use it. `/wyr` itself
        has to stay visible - the rest of its commands are for everyone.

        The channel is explicit rather than "wherever you typed", which also
        means an admin can post to a channel they are not currently in.
        """
        guild = channel.guild
        guild_config = await get_config(guild.id)
        if category is None:
            category = guild_config.wyr.get("default_category", "sfw")

        # NSFW questions only go to age-restricted channels. An explicit NSFW
        # request is refused outright rather than quietly answered with an SFW
        # question, so the admin knows why.
        allow_nsfw = _channel_allows_nsfw(channel)
        if category == "nsfw" and not allow_nsfw:
            return False, (
                f"{channel.mention} is not age-restricted, so NSFW questions "
                f"cannot be posted there. Turn on **Age-Restricted Channel** in "
                f"that channel's settings, or choose the `sfw` category."
            )

        source = guild_config.wyr.get("question_source", "both")
        formats = guild_config.wyr.get("question_formats")
        fetch = self.get_random_question if random_pick else self.get_next_question
        question = await fetch(
            category, guild_id=guild.id, allow_nsfw=allow_nsfw,
            question_source=source, question_formats=formats,
        )
        if not question:
            return False, (
                f"There are no {category} questions available right now.\n"
                f"Add some under **Question Bank** above."
            )

        try:
            view = self.build_question_view(question)
            # Same question crest as the daily post (utils/assets.send_with_art).
            message = await send_with_art(
                channel.send, ART_WYR_DAILY,
                lambda: {
                    "embed": self.create_question_embed(question),
                    "view": view,
                },
                can_attach=channel_can_attach(channel),
                guild_id=guild.id,
            )
        except (discord.Forbidden, discord.HTTPException) as e:
            logger.warning(f"Could not post a WYR question to {channel.id}: {e}")
            return False, f"I could not post in {channel.mention}."

        await self.store_message_question_mapping(
            message.id, question["_id"], channel_id=channel.id, guild_id=guild.id,
            manual=True,
        )

        thread_name_fmt, starter_msg = _thread_templates(guild_config, question)
        tz = pytz.timezone(guild_config.wyr.get("timezone", "America/Chicago"))
        now = datetime.now(tz)
        try:
            thread = await message.create_thread(
                name=_format_wyr_string(thread_name_fmt, question, now)[:100],
                auto_archive_duration=guild_config.wyr.get("thread_auto_archive", 1440),
            )
            await thread.send(_format_wyr_string(starter_msg, question, now))
        except (discord.Forbidden, discord.HTTPException) as e:
            # The question is up; only the discussion thread failed.
            logger.warning(f"Posted WYR question but could not open its thread: {e}")

        # A manual post counts toward the rotation exactly like a scheduled one,
        # or the same question could come back the next morning.
        await self.increment_used_count(question["_id"], guild.id)
        from Features.usage_tracking import record_feature
        record_feature(self.bot, guild.id, "wyr", "posted")
        logger.info(f"Posted WYR question {question.get('id')} on demand in guild {guild.id}")
        return True, (
            f"Posted question **#{question.get('id')}** in {channel.mention}.\n"
            f"[Jump to it]({message.jump_url})"
        )

    # ── Member submissions ───────────────────────────────────────────────

    async def process_submission(self, interaction, question_format, text, options, tags):
        """Store a member's suggestion and post it for review.

        Called from the builder's Send button. Everything that can refuse does
        so before the submission is stored, and if the review post cannot be
        delivered the submission is deleted again rather than left in a queue
        nobody can see.
        """
        guild_id = interaction.guild_id
        confirmed = False
        try:
            # Re-checked here as well as on `/wyr submit`: the builder is
            # ephemeral and long-lived, so the member may have turned data
            # collection off while it sat open.
            if await _opted_out(interaction.client, interaction.user.id, "wyr", interaction.guild_id):
                await interaction.response.send_message(
                    OPTED_OUT_SUBMIT_NOTICE, ephemeral=True
                )
                return

            ok, cleaned, error = validate_question(question_format, text, options, tags)
            if not ok:
                await interaction.response.send_message(f"❌ {error}", ephemeral=True)
                return

            text_key = normalize_text_key(
                cleaned["format"], cleaned["original"],
                [v for _, v in question_options(cleaned)],
            )

            if await wyr_bank.find_duplicate(text_key, guild_id):
                await interaction.response.send_message(
                    "This server already has that question, so there is nothing to add.",
                    ephemeral=True,
                )
                return
            if await wyr_submissions.find_duplicate(guild_id, text_key):
                await interaction.response.send_message(
                    "Somebody has already suggested that one.", ephemeral=True
                )
                return

            settings = await WYRQuestionActions.get_submission_settings(guild_id)
            submission = await wyr_submissions.create_submission(
                guild_id=guild_id, user_id=interaction.user.id, cleaned=cleaned
            )
            if not submission:
                await interaction.response.send_message(
                    f"❌ Could not save your suggestion. Please try again.\n\n{SUPPORT_LINE}",
                    ephemeral=True,
                )
                return

            posted = await self._post_submission_for_review(
                submission, guild_id, settings
            )
            if not posted:
                # Better that the member is told to try again than that their
                # question sits somewhere nobody will ever look.
                await wyr_submissions.delete_submission(submission["submission_id"])
                await interaction.response.send_message(
                    "❌ Your suggestion could not be sent to the review channel, so "
                    "it was not saved. Please let a server admin know.",
                    ephemeral=True,
                )
                return

            from Features.usage_tracking import record_feature
            record_feature(getattr(self, "bot", None), guild_id, "wyr", "submit")
            # Every refusal above was answered directly. The confirmation replaces the
            # private builder and carries an upload, so the press is acknowledged at
            # once (a silent update: nothing new is shown) and the builder is then
            # edited through the original response, leaving the upload out of
            # Discord's three-second window.
            await interaction.response.defer()
            # The builder turns into the confirmation, with the "submitted" crest beside
            # it where the bot may attach files; otherwise exactly as before
            # (utils/assets.edit_with_art). The builder never carried a file, so the
            # plain edit needs no attachments=[].
            await edit_with_art(
                interaction.edit_original_response, ART_WYR_SUBMITTED,
                lambda: {"view": _simple_layout(
                    "✅ **Sent for review.**\n"
                    "A moderator will take a look. You will get a DM either way."
                )},
                can_attach=interaction_can_attach(interaction),
                guild_id=guild_id,
            )
            confirmed = True
            logger.info(
                f"Submission {submission['submission_id'][:8]} queued in guild {guild_id}"
            )

        except Exception as e:
            logger.error(f"Error processing a submission in guild {guild_id}: {e}",
                         exc_info=True)
            notice = f"❌ Something went wrong sending your suggestion.\n\n{SUPPORT_LINE}"
            if not interaction.response.is_done():
                await interaction.response.send_message(notice, ephemeral=True)
            elif not confirmed:
                # After the silent update the builder is untouched: a private followup.
                await interaction.followup.send(notice, ephemeral=True)

    async def _post_submission_for_review(self, submission, guild_id, settings) -> bool:
        """Put the review post in the review channel. False if it could not be."""
        channel_id = settings.get("review_channel_id")
        if not channel_id:
            # A reviewer role with no channel is a valid setup: the queue is
            # worked through in the admin panel instead, under WYR Settings ->
            # Question Bank -> Member Suggestions -> Review Suggestions.
            return True

        channel = self.bot.get_channel(int(channel_id))
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(int(channel_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
                logger.warning(f"WYR review channel {channel_id} unreachable: {e}")
                return False
        # The lookups above search every server the bot is in; never post a
        # review into another server's channel (security review 2026-11-20).
        if in_guild(channel, guild_id, where="WYR review post") is None:
            return False

        warning = await WYRQuestionActions.warning_for_format(
            guild_id, submission.get("format")
        )
        try:
            message = await channel.send(
                embed=build_review_embed(submission, format_warning=warning),
                view=SubmissionReviewView(submission["submission_id"]),
            )
        except (discord.Forbidden, discord.HTTPException) as e:
            logger.warning(f"Could not post a WYR review message in guild {guild_id}: {e}")
            return False

        await wyr_submissions.set_review_message(
            submission["submission_id"], channel.id, message.id
        )
        return True

    async def _resolve_submission(self, interaction, view):
        """Find the submission behind a review post, or explain why not.

        A view rebuilt after a restart carries no id, so it is recovered from
        the message. Returns None having already answered the interaction.
        """
        submission_id = getattr(view, "submission_id", None)
        submission = None
        if submission_id:
            submission = await wyr_submissions.get_submission(submission_id)
        if submission is None:
            submission = await wyr_submissions.find_by_review_message(interaction.message.id)
        if submission is None:
            await interaction.response.send_message(
                "That suggestion is no longer on file.", ephemeral=True
            )
            return None
        return submission

    async def _reviewer_gate(self, interaction) -> bool:
        if await WYRQuestionActions.can_review(interaction.user):
            return True
        await interaction.response.send_message(
            "You do not have permission to review question suggestions.", ephemeral=True
        )
        return False

    async def handle_submission_nsfw_toggle(self, interaction, view):
        """Mark the pending question age-restricted before approving it.

        The choice is stored on the SUBMISSION, never on the view. After a restart
        one persistent view instance serves every review post, so anything written
        onto it (the flag, or the submission id) leaked into the next post a
        reviewer clicked - Approve on post B then approved post A.
        """
        if not await self._reviewer_gate(interaction):
            return
        submission = await self._resolve_submission(interaction, view)
        if submission is None:
            return

        nsfw = not bool(submission.get("nsfw"))
        if not await wyr_submissions.set_nsfw(submission["submission_id"], nsfw):
            await interaction.response.send_message(
                "Somebody else already handled that one.", ephemeral=True
            )
            return
        submission["nsfw"] = nsfw
        from Features.usage_tracking import record_success
        record_success(interaction, "wyr", "review_marked_nsfw" if nsfw else "review_unmarked_nsfw")

        warning = await WYRQuestionActions.warning_for_format(
            interaction.guild_id, submission.get("format")
        )
        state = "age-restricted" if nsfw else "not age-restricted"
        await interaction.response.edit_message(
            embed=build_review_embed(submission, format_warning=warning)
        )
        await interaction.followup.send(
            f"This question will be added as **{state}**.", ephemeral=True
        )

    async def handle_submission_approve(self, interaction, view, on_panel=None):
        """Approve a suggestion into the guild's own bank.

        ``on_panel`` is set when the decision comes from the admin panel's Review
        Suggestions screen: it redraws that screen, and the review post in the
        review channel is updated separately.

        Ordering matters and is not incidental: the submission is CLAIMED before
        anything is inserted. Without that, a double-click or two moderators
        acting at the same moment would both pass the status check and add the
        same question twice.
        """
        if not await self._reviewer_gate(interaction):
            return
        submission = await self._resolve_submission(interaction, view)
        if submission is None:
            return

        submission_id = submission["submission_id"]
        guild_id = interaction.guild_id

        if not await wyr_submissions.claim_for_review(submission_id, interaction.user.id):
            await interaction.response.send_message(
                "Somebody else already handled that one.", ephemeral=True
            )
            return

        try:
            # Re-checked after the claim: the question may have been added by
            # another route while this post sat in the channel.
            text_key = submission.get("text_key")
            if text_key and await wyr_bank.find_duplicate(text_key, guild_id):
                await wyr_submissions.release_claim(submission_id)
                await interaction.response.send_message(
                    "This server already has that question, so it was not added again.",
                    ephemeral=True,
                )
                return

            cleaned = {
                "format": submission.get("format") or "wyr",
                "original": submission.get("original", ""),
                "tags": list(submission.get("tags") or []),
            }
            for number, text in question_options(submission):
                cleaned[f"option_{number}"] = text

            question = await wyr_bank.insert_question(
                cleaned,
                guild_id=guild_id,
                source="submission",
                nsfw=bool(submission.get("nsfw")),
                submitted_by=submission.get("user_id"),
                approved_by=interaction.user.id,
            )
            if not question:
                # Put it back in the queue rather than stranding it as claimed.
                await wyr_submissions.release_claim(submission_id)
                await interaction.response.send_message(
                    "❌ Could not add that question. It has been put back in the queue."
                    f"\n\n{SUPPORT_LINE}",
                    ephemeral=True,
                )
                return

            # The question NUMBER, not the ObjectId: this is what the submitter
            # and the reviewer are shown, and what mark_approved stores as an int.
            await wyr_submissions.mark_approved(
                submission_id, question["id"], interaction.user.id
            )
            # Not an event: an approval only ever comes from a counted click (the review
            # post's wyr:sub:approve or the admin panel's eos: button), already one use.
            from Features.usage_tracking import record_feature
            record_feature(getattr(self, "bot", None), guild_id, "wyr", "review", event=False)
            await self._close_review_post(
                interaction, submission, outcome="approved",
                question_id=question["id"], on_panel=on_panel,
            )
            await self._notify_submitter(interaction, submission, approved=True)

            warning = await WYRQuestionActions.warning_for_format(
                guild_id, cleaned["format"]
            )
            if warning:
                await interaction.followup.send(
                    f"{warning}\nTurn it on under **WYR Settings -> Question Bank -> "
                    f"Question Types** in `/admin panel`.",
                    ephemeral=True,
                )
            logger.info(
                f"Submission {submission_id[:8]} approved as question "
                f"{question['id']} in guild {guild_id}"
            )

        except Exception as e:
            logger.error(f"Error approving submission {submission_id}: {e}", exc_info=True)
            await wyr_submissions.release_claim(submission_id)
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "❌ Something went wrong. The suggestion is back in the queue."
                    f"\n\n{SUPPORT_LINE}",
                    ephemeral=True,
                )

    async def handle_submission_reject(self, interaction, view, on_panel=None):
        """Decline a suggestion, optionally with a reason for the member.

        ``on_panel`` works as in :meth:`handle_submission_approve`."""
        if not await self._reviewer_gate(interaction):
            return
        submission = await self._resolve_submission(interaction, view)
        if submission is None:
            return

        submission_id = submission["submission_id"]

        async def _on_reason(modal_interaction, reason: str):
            # The same gate the Decline press ran, again on the submit's own member:
            # a reviewer who lost the right while the form was open declines nothing.
            # (Not the admin panel check: reviewers reach this from the review post.)
            if not await self._reviewer_gate(modal_interaction):
                return
            if not await wyr_submissions.claim_for_review(
                submission_id, modal_interaction.user.id
            ):
                await modal_interaction.response.send_message(
                    "Somebody else already handled that one.", ephemeral=True
                )
                return
            await wyr_submissions.mark_rejected(
                submission_id, modal_interaction.user.id, reason
            )
            from Features.usage_tracking import record_feature
            record_feature(getattr(self, "bot", None), interaction.guild_id, "wyr", "review")
            await self._close_review_post(
                modal_interaction, submission, outcome="rejected", reason=reason,
                on_panel=on_panel,
            )
            await self._notify_submitter(
                modal_interaction, submission, approved=False, reason=reason
            )
            logger.info(f"Submission {submission_id[:8]} declined in guild {interaction.guild_id}")

        await interaction.response.send_modal(RejectReasonModal(_on_reason))
        if on_panel is None:
            # The review post's Decline button; the admin panel's stays a panel press.
            from Features.usage_tracking import record_success
            record_success(interaction, "wyr", "reject_opened")

    async def _close_review_post(self, interaction, submission, *, outcome,
                                 question_id=None, reason="", on_panel=None):
        """Rewrite the review post to show the decision and drop its buttons.

        When the click came from the review post itself, that message is the one the
        interaction answers. When it came from the admin panel, the interaction's
        message is the Components v2 panel, which cannot carry an embed: the review
        post is fetched and edited on its own, and ``on_panel`` redraws the panel.
        """
        embed = build_review_embed(
            submission,
            decided_by=interaction.user,
            outcome=outcome,
            reason=reason,
            question_id=question_id,
        )
        review_message_id = submission.get("review_message_id")
        message = getattr(interaction, "message", None)
        from_review_post = (
            message is not None and review_message_id is not None
            and str(message.id) == str(review_message_id)
        )
        if not from_review_post:
            await self._edit_review_post(submission, embed)
            if on_panel is not None:
                await on_panel(interaction)
            elif not interaction.response.is_done():
                await interaction.response.send_message("Recorded.", ephemeral=True)
            return

        try:
            if interaction.response.is_done():
                await interaction.message.edit(embed=embed, view=None)
            else:
                await interaction.response.edit_message(embed=embed, view=None)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
            logger.warning(f"Could not update a WYR review post: {e}")
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    f"Recorded, but the review post could not be updated.", ephemeral=True
                )

    async def _edit_review_post(self, submission, embed) -> bool:
        """Edit a submission's review post by its stored ids. Best effort."""
        channel_id = submission.get("review_channel_id")
        message_id = submission.get("review_message_id")
        if not channel_id or not message_id:
            return False  # A reviewer-role-only setup never posts one.
        try:
            channel = self.bot.get_channel(int(channel_id))
            if channel is None:
                channel = await self.bot.fetch_channel(int(channel_id))
            if in_guild(channel, submission.get("guild_id"), where="WYR review edit") is None:
                return False
            post = await channel.fetch_message(int(message_id))
            await post.edit(embed=embed, view=None)
            return True
        except (discord.NotFound, discord.Forbidden, discord.HTTPException, ValueError) as e:
            logger.warning(
                f"Could not update the review post for submission "
                f"{str(submission.get('submission_id', ''))[:8]}: {e}"
            )
            return False

    async def _notify_submitter(self, interaction, submission, *, approved, reason=""):
        """DM the member the outcome. Best effort by design.

        Sent inline rather than through a queue: the click has already been
        answered, and a DM that cannot be delivered costs nothing - an approved
        question is in the bank and will post regardless.
        """
        try:
            user_id = int(submission.get("user_id"))
        except (TypeError, ValueError):
            return
        try:
            user = interaction.guild.get_member(user_id) or await self.bot.fetch_user(user_id)
            await user.send(embed=build_decision_dm_embed(
                submission,
                guild_name=interaction.guild.name,
                approved=approved,
                reason=reason,
            ))
        except (discord.Forbidden, discord.NotFound, discord.HTTPException, AttributeError):
            logger.info(
                f"Could not DM member {user_id} about submission "
                f"{str(submission.get('submission_id', ''))[:8]}"
            )

    async def update_user_leaderboard(self, user_id, guild_id, option_chosen):
        """
        Update user statistics in the WYR_Leaderboard collection (per-guild scoped).

        One atomic upsert: create-or-count in a single write, with every counter
        (``score`` included) moved by ``$inc``. It used to find the row, then
        create it or set ``score`` from the value it had read plus one, so two
        votes landing together lost one of their increments, and two first votes
        raced to create the row and the loser's vote was dropped by the unique
        index. ``score`` mirrors ``total_votes``, as it always has.
        """
        try:
            with PerformanceLogger(logger, f"update_user_leaderboard_{user_id}_{guild_id}"):
                user_id_str = str(user_id)
                gid_str = str(guild_id)
                now = datetime.now(timezone.utc)

                # A column per option, so a member whose first ever vote is
                # option 4 still gets a complete row rather than one missing
                # the field every later read expects. The chosen option is
                # left out here because $inc creates it, and Mongo refuses one
                # path under two operators.
                on_insert = {"first_vote": now}
                for number in range(1, MAX_OPTIONS + 1):
                    if option_chosen != f"option{number}":
                        on_insert[f"option{number}_votes"] = 0

                update_query = {
                    "$inc": {
                        "total_votes": 1,
                        "score": 1,
                        f"{option_chosen}_votes": 1,
                    },
                    "$set": {"last_vote": now},
                    "$setOnInsert": on_insert,
                }
                key = {"user_id": user_id_str, "guild_id": gid_str}
                for attempt in (1, 2):
                    try:
                        await db_manager.daily_wyr_leaderboard.update_one(
                            key, update_query, upsert=True,
                        )
                        break
                    except DuplicateKeyError:
                        # Two first votes raced to create the row; the loser
                        # retries once and lands as an update on the winner's.
                        if attempt == 2:
                            raise
                logger.info(
                    f"Counted a vote on the leaderboard for user {user_id} in guild {guild_id}: {option_chosen}"
                )

        except Exception as e:
            logger.error(f"Error updating user leaderboard for {user_id} in guild {guild_id}: {e}", exc_info=True)

    @staticmethod
    def _build_category_query(category: str, allow_nsfw: bool) -> dict | None:
        """Build the question filter for a category.

        `allow_nsfw` reflects the destination channel's age restriction and is
        the last word: unless it is True the filter always pins `nsfw: False`,
        so no category (including tag categories, which can name anything) can
        pull an NSFW question into a channel that is not age-restricted.
        Returns None when the category itself is NSFW-only and NSFW is not
        allowed, since there is no safe question to serve.
        """
        if category == "sfw":
            query = {"nsfw": False}
        elif category == "nsfw":
            if not allow_nsfw:
                return None
            query = {"nsfw": True}
        elif category == "mixed":
            query = {}
        else:
            query = {"tags": category}

        if not allow_nsfw:
            query["nsfw"] = False
        return query

    #: Matches the shared bank. A question with no ``scope`` at all predates
    #: private banks, and the bank was shared by every guild for its whole life
    #: before then - so missing means global. Without this the daily post would
    #: stop dead for every guild between deploying the code and running the
    #: backfill migration, which is an ordering dependency worth not having.
    _GLOBAL_SCOPE = {"$or": [{"scope": "global"}, {"scope": {"$exists": False}}]}

    @classmethod
    def _build_scope_clause(cls, gid_str: str | None, question_source: str) -> dict | None:
        """Build the filter deciding WHICH bank a guild draws from.

        Returns None when there is nothing this guild may ever be served, which
        is a settled state rather than a failure - "guild_only" with no guild.

        This clause is what keeps one server's private questions out of every
        other server. It is never optional, and never omitted on any code path.
        """
        if question_source == "global_only":
            return dict(cls._GLOBAL_SCOPE)
        if question_source == "guild_only":
            # A private question always carries both keys, so this branch needs
            # no legacy allowance - and must not have one, or a missing scope
            # would match every guild.
            return {"scope": "guild", "guild_id": gid_str} if gid_str else None
        if gid_str is None:
            return dict(cls._GLOBAL_SCOPE)
        return {"$or": [{"scope": "global"},
                        {"scope": {"$exists": False}},
                        {"scope": "guild", "guild_id": gid_str}]}

    @staticmethod
    def _build_formats_clause(question_formats) -> dict:
        """Restrict selection to the formats this guild posts.

        A question predating the format field is a Would You Rather, so when
        "wyr" is enabled the clause also accepts documents with no format at
        all - otherwise every question in the bank today would stop being
        selectable the moment this shipped.

        An empty or unrecognizable list falls back to the same default
        ``config_manager`` uses, NOT to "post everything". Treating no
        selection as every selection would let a corrupt value post a format
        the server had deliberately switched off, and would put the runtime at
        odds with the config layer, which already normalizes empty to ["wyr"].
        """
        wanted = [f for f in (question_formats or []) if f in FORMATS]
        if not wanted:
            wanted = list(DEFAULT_QUESTION_FORMATS)
        if len(wanted) == len(FORMATS):
            # Every format is wanted, so there is nothing to narrow.
            return {}
        if "wyr" in wanted:
            return {"$or": [{"format": {"$in": wanted}}, {"format": {"$exists": False}}]}
        return {"format": {"$in": wanted}}

    @classmethod
    def _assemble_question_query(cls, category, allow_nsfw, gid_str,
                                 question_source, question_formats,
                                 used_path=None, exclude_used=False) -> dict | None:
        """Combine the category, scope, format and usage filters into one query.

        Deliberately an explicit ``$and`` of independent clauses rather than one
        merged dict. Several of these clauses want a top-level ``$or``, and a
        dict can only hold one - merging them would let the last writer silently
        drop an earlier clause. If that clause were the scope filter, the result
        is a guild being served another server's private questions, with no
        error anywhere. Keep the clauses separate.
        """
        base = cls._build_category_query(category, allow_nsfw)
        if base is None:
            return None

        scope = cls._build_scope_clause(gid_str, question_source)
        if scope is None:
            return None

        clauses = [base, scope]

        formats = cls._build_formats_clause(question_formats)
        if formats:
            clauses.append(formats)

        if exclude_used and used_path:
            # Treat missing nested key (never posted in this guild) as zero.
            clauses.append({"$or": [
                {used_path: {"$exists": False}},
                {used_path: 0},
            ]})

        clauses = [c for c in clauses if c]
        if not clauses:
            return {}
        if len(clauses) == 1:
            return clauses[0]
        return {"$and": clauses}

    async def _find_least_used(self, category, allow_nsfw, gid_str, question_source,
                               question_formats, used_path, exclude_used=False):
        """One selection pass. Returns the least-used matching question, or None."""
        query = self._assemble_question_query(
            category, allow_nsfw, gid_str, question_source, question_formats,
            used_path=used_path, exclude_used=exclude_used,
        )
        if query is None:
            return None
        questions = await db_manager.daily_wyr.find_many(
            filter_dict=query,
            sort=[(used_path, 1)],
            limit=1,
        )
        return questions[0] if questions else None

    async def get_next_question(self, category="sfw", guild_id=None, exclude_used=False,
                                allow_nsfw=False, question_source="both",
                                question_formats=None):
        """
        Fetch the next question for a guild - the guild's own questions first.

        On "both", a server's own questions are not merely mixed in with the
        shared bank, they come FIRST. A server that has gone to the trouble of
        writing its own questions expects to see them, and under a single
        least-used sort they would just queue up behind whatever the shared bank
        happened to have used least.

        Three passes, in order:

          1. The guild's own questions it has not posted yet.
          2. The shared bank's questions it has not posted yet.
          3. Least-used across both, so an exhausted rotation keeps going
             rather than stopping dead.

        A guild with no questions of its own falls straight through to pass 2,
        which is exactly what it did before, so nothing changes for it.
        """
        try:
            with PerformanceLogger(logger, f"get_next_question_{category}_{guild_id}"):
                gid_str = str(guild_id) if guild_id is not None else None
                used_path = f"guilds.{gid_str}.used_count" if gid_str else "used_count"

                # Tiering only means something when both banks are in play, and
                # an explicit exclude_used caller is asking one specific thing -
                # neither should be second-guessed here.
                tiered = (
                    question_source == "both"
                    and gid_str is not None
                    and not exclude_used
                )

                question = None
                tier = "single"
                if tiered:
                    for tier_name, source in (("own", "guild_only"),
                                              ("shared", "global_only")):
                        question = await self._find_least_used(
                            category, allow_nsfw, gid_str, source, question_formats,
                            used_path, exclude_used=True,
                        )
                        if question:
                            tier = f"{tier_name}-unposted"
                            break

                if question is None:
                    # Pass 3, or the only pass for a single-source guild.
                    question = await self._find_least_used(
                        category, allow_nsfw, gid_str, question_source,
                        question_formats, used_path, exclude_used=exclude_used,
                    )
                    if question is not None and tiered:
                        tier = "least-used"

                if question is None:
                    logger.warning(
                        f"No {category} question available for guild {guild_id} "
                        f"(source: {question_source}, formats: {question_formats}, "
                        f"channel age-restricted: {allow_nsfw})"
                    )
                    return None

                used = (
                    ((question.get("guilds") or {}).get(gid_str) or {}).get("used_count", 0)
                    if gid_str else question.get("used_count", 0)
                )
                logger.info(
                    f"Retrieved next {category} question #{question.get('id')} for guild "
                    f"{guild_id} via {tier} (guild_used_count: {used}, "
                    f"scope: {question.get('scope', 'global')})"
                )
                return question

        except Exception as e:
            logger.error(f"Error fetching next WYR question ({category}, guild {guild_id}): {e}", exc_info=True)
            return None

    async def get_random_question(self, category="sfw", guild_id=None, allow_nsfw=False,
                                  question_source="both", question_formats=None):
        """
        Get a random question from the specified category using the new DatabaseManager.

        Carries the same scope and format filters as ``get_next_question``. It
        has to: without the scope clause this path would happily hand a guild a
        random question out of another server's private bank.
        """
        try:
            with PerformanceLogger(logger, f"get_random_question_{category}"):
                gid_str = str(guild_id) if guild_id is not None else None
                match_filter = self._assemble_question_query(
                    category, allow_nsfw, gid_str, question_source, question_formats,
                )
                if match_filter is None:
                    logger.warning(
                        f"No random question can be served to guild {guild_id}: category "
                        f"is {category} (channel age-restricted: {allow_nsfw}), source is "
                        f"{question_source}"
                    )
                    return None

                pipeline = [
                    {"$match": match_filter},
                    {"$sample": {"size": 1}}
                ]

                # Use the new database manager for aggregation
                questions = await db_manager.daily_wyr.aggregate(pipeline)

                if questions:
                    question = questions[0]
                    logger.info(f"Retrieved random {category} question: ID {question['_id']}")
                    return question
                else:
                    logger.warning(f"No {category} questions available for random selection")
                    return None

        except Exception as e:
            logger.error(f"Error fetching random WYR question ({category}): {e}", exc_info=True)
            return None

    async def get_user_stats(self, user_id, guild_id):
        """
        Get user voting statistics for a specific guild from the leaderboard collection.
        """
        default_stats = {f"option{n}_votes": 0 for n in range(1, MAX_OPTIONS + 1)}
        default_stats["total_votes"] = 0

        try:
            with PerformanceLogger(logger, f"get_user_stats_{user_id}_{guild_id}"):
                user_stats = await db_manager.daily_wyr_leaderboard.find_one(
                    {"user_id": str(user_id), "guild_id": str(guild_id)}
                )

                if not user_stats:
                    logger.info(f"No stats found for user {user_id} in guild {guild_id}")
                    return dict(default_stats)

                stats = {
                    f"option{n}_votes": user_stats.get(f"option{n}_votes", 0)
                    for n in range(1, MAX_OPTIONS + 1)
                }
                stats.update({
                    "total_votes": user_stats.get("total_votes", 0),
                    "first_vote": user_stats.get("first_vote"),
                    "last_vote": user_stats.get("last_vote"),
                })

                logger.info(f"Retrieved stats for user {user_id}: {stats['total_votes']} total votes")
                return stats

        except Exception as e:
            logger.error(f"Error fetching user stats for {user_id}: {e}", exc_info=True)
            return default_stats

    async def record_vote(self, question_id, user_id, guild_id, option):
        """
        Record a user's vote for a question (per-guild scoped) and update leaderboard.

        Per-user votes live in the ``daily_wyr_votes`` collection (one document per
        question/guild/user); the question document keeps only the bounded
        ``vote_counts`` aggregate.

        Returns ``VOTE_SAVED`` when the vote is on file (a repeat of the same vote
        counts), ``VOTE_QUESTION_GONE`` when the question is no longer in the
        bank, and ``VOTE_FAILED`` when the write failed, so the button never
        confirms a lost vote.

        The stored vote document decides what the counts do. The vote is written
        with one atomic upsert that hands back the document as it was just
        before, and only that pre-image says whether this click was a new vote, a
        change, or a repeat. Deciding from a separate read let two fast clicks
        both see "no vote yet" and both count, giving +2 for one stored vote.
        The unique (question, guild, user) index means there is only ever one
        document to decide on.
        """
        try:
            with PerformanceLogger(logger, f"record_vote_{user_id}_{guild_id}_{option}"):
                gid = str(guild_id)
                uid = str(user_id)
                key = {"question_id": question_id, "guild_id": gid, "user_id": uid}

                existing_question = await db_manager.daily_wyr.find_one({"_id": question_id})
                if not existing_question:
                    logger.error(f"Question {question_id} not found for vote recording")
                    return VOTE_QUESTION_GONE

                # Fast path only: a member clicking the option they already
                # picked, already counted, needs no write at all. Nothing is
                # COUNTED from this read; anything else goes on to the atomic
                # write below, which decides from its own pre-image.
                prior = await db_manager.daily_wyr_votes.find_one(key)
                if (prior and prior.get("option") == option and _counted_option(prior) == option
                        and not prior.get(MOVE_FIELD)):
                    logger.info(
                        f"Recorded duplicate vote for user {user_id} on question {question_id} "
                        f"in guild {guild_id}: {option}"
                    )
                    return VOTE_SAVED  # nothing changed, and the vote is on file
                if prior and COUNTED_FIELD not in prior:
                    # A vote from before the counted marker existed: it was
                    # counted under its option. Write that down first, or a
                    # change of option could not tell what to take back.
                    await db_manager.daily_wyr_votes.collection.update_one(
                        {**key, COUNTED_FIELD: {"$exists": False}, "option": prior.get("option")},
                        {"$set": {COUNTED_FIELD: prior.get("option")}},
                    )

                now = datetime.now(timezone.utc)
                on_insert = {
                    "question_id": question_id,
                    "guild_id": gid,
                    "user_id": uid,
                    "created_at": now,
                    # Nothing counted yet; _settle_vote_count counts it.
                    COUNTED_FIELD: NOT_COUNTED,
                }
                # The question's format travels with the vote, so anything
                # reading votes knows what kind of question was answered without
                # going back to the bank for it. Taken from the bank document
                # already loaded above - no extra query. A document with no
                # format is left without the field rather than guessed at, since
                # a wrong value is worse than a missing one.
                question_format = existing_question.get("format")
                if question_format:
                    on_insert["format"] = question_format

                update = {
                    "$set": {"option": option, "updated_at": now},
                    "$setOnInsert": on_insert,
                }
                before = None
                for attempt in (1, 2):
                    try:
                        before = await db_manager.daily_wyr_votes.collection.find_one_and_update(
                            key, update, upsert=True,
                            return_document=ReturnDocument.BEFORE,
                        )
                        break
                    except DuplicateKeyError:
                        # Two first clicks raced to create the document. The
                        # loser retries once; it then finds the winner's vote
                        # as its pre-image and counts only a real change.
                        if attempt == 2:
                            raise

                previous_vote = before.get("option") if before else None
                is_new_vote = previous_vote is None

                # The leaderboard first: it counts a member's FIRST vote only,
                # which only this click can know, so a failure below must not
                # skip it (it logs its own errors and never raises).
                if is_new_vote:
                    await self.update_user_leaderboard(user_id, guild_id, option)

                # The usage count likewise counts the stored vote once, here, where
                # this click changed it: a repeat of the same vote changed nothing,
                # and the retry after a failed tally below is such a repeat. Not an
                # event, because a vote only ever comes from a wyr:optionN button,
                # a counted click.
                if previous_vote != option:
                    from Features.usage_tracking import record_feature
                    record_feature(getattr(self, "bot", None), guild_id, "wyr",
                                   "vote_cast" if is_new_vote else "vote_changed", event=False)

                # Bring the per-guild count on the question in line with the
                # stored vote. A failure here is reported (VOTE_FAILED) with the
                # owed move on file, so the member's retry, any later click of
                # theirs, or the daily repair finishes it, exactly once.
                await _settle_vote_count(question_id, gid, key)

                if previous_vote == option:
                    logger.info(
                        f"Recorded duplicate vote for user {user_id} on question {question_id} "
                        f"in guild {guild_id}: {option}"
                    )
                    return VOTE_SAVED

                vote_type = "new" if is_new_vote else "changed"
                logger.info(
                    f"Recorded {vote_type} vote for user {user_id} on question {question_id} in guild {guild_id}: {option}"
                )
                return VOTE_SAVED

        except Exception as e:
            logger.error(
                f"Error recording vote (user: {user_id}, guild: {guild_id}, question: {question_id}, option: {option}): {e}",
                exc_info=True,
            )
            return VOTE_FAILED

    async def get_question_results(self, question_id, guild_id):
        """
        Get voting results for a specific question scoped to a guild.
        """
        try:
            with PerformanceLogger(logger, f"get_question_results_{question_id}_{guild_id}"):
                gid = str(guild_id)
                question = await db_manager.daily_wyr.find_one({"_id": question_id})
                if not question:
                    logger.warning(f"Question {question_id} not found for results")
                    return None

                guild_data = (question.get("guilds") or {}).get(gid) or {}
                vote_counts = guild_data.get("vote_counts") or {}
                options = question_options(question)

                # Only count options the question actually has. A stale
                # vote_counts entry for an option since removed must not inflate
                # the total and skew every percentage.
                total_votes = sum(vote_counts.get(f"option{n}", 0) for n, _ in options)

                results = {
                    "format": question.get("format") or "wyr",
                    "total_votes": total_votes,
                    "options": [],
                }
                for number, text in options:
                    votes = vote_counts.get(f"option{number}", 0)
                    percentage = (votes / total_votes * 100) if total_votes > 0 else 0
                    results["options"].append({
                        "number": number,
                        "text": text,
                        "votes": votes,
                        "percentage": percentage,
                    })
                    # Flat per-option keys kept alongside the list: /wyr results,
                    # the Show Results button and the embed builder all read them.
                    results[f"option{number}_votes"] = votes
                    results[f"option{number}_percentage"] = percentage

                # An option-less question still answers with zeroes rather than
                # a missing key, so a caller that reads option1_votes on one
                # gets 0 instead of a KeyError.
                for number in (1, 2):
                    results.setdefault(f"option{number}_votes", 0)
                    results.setdefault(f"option{number}_percentage", 0)

                logger.info(f"Retrieved results for question {question_id}: {total_votes} total votes")
                return results

        except Exception as e:
            logger.error(f"Error getting question results for {question_id}: {e}", exc_info=True)
            return None

    async def get_user_vote(self, question_id, guild_id, user_id):
        """Return the option a user voted for on a question (or None)."""
        try:
            doc = await db_manager.daily_wyr_votes.find_one(
                {"question_id": question_id, "guild_id": str(guild_id), "user_id": str(user_id)}
            )
            return doc.get("option") if doc else None
        except Exception as e:
            logger.error(
                f"Error fetching user vote for {user_id} on question {question_id}: {e}",
                exc_info=True,
            )
            return None

    async def increment_used_count(self, question_id, guild_id):
        """
        Increment the per-guild `used_count` for a specific question.
        """
        try:
            gid = str(guild_id)
            success = await db_manager.daily_wyr.update_one(
                {"_id": question_id},
                {
                    "$inc": {f"guilds.{gid}.used_count": 1},
                    "$set": {f"guilds.{gid}.last_posted": datetime.now(timezone.utc)},
                },
            )

            if success:
                logger.info(f"Incremented used_count for question {question_id} in guild {guild_id}")
            else:
                logger.warning(
                    f"No document modified when incrementing used_count for question {question_id} in guild {guild_id}"
                )

        except Exception as e:
            logger.error(
                f"Error updating used_count for question {question_id} in guild {guild_id}: {e}",
                exc_info=True,
            )

    def build_question_view(self, question):
        """Build the right view for a question's format.

        An open-ended question has nothing to vote on, so it gets a view with
        only the notification button rather than a set of dead vote buttons.
        """
        if question.get("format") == FORMAT_OPEN:
            return OpenQuestionView()
        return WYRView(
            question["_id"],
            self,
            option_count=len(question_options(question)),
        )

    def create_question_embed(self, question, show_results=False, results=None):
        """
        Create a Discord embed for a daily question.

        Would You Rather keeps the presentation it has always had: a fixed
        title and the options alone, with the ``original`` text deliberately
        not shown. The other two formats lead with the question text, because
        for them the options are the answer rather than the question.
        """
        try:
            fmt = question.get("format") or "wyr"
            options = question_options(question)

            if fmt == FORMAT_OPEN:
                # No option lines at all. Reading option_1 here used to raise
                # KeyError, land in the handler below and post a red "Error"
                # embed to the whole server.
                embed = discord.Embed(
                    title="💬 Question of the Day",
                    description=question.get("original", ""),
                    color=discord.Color.blurple(),
                )
                embed.set_footer(text="Jump into the thread and share your answer!")
                logger.debug(f"Created open-question embed for {question.get('_id', 'unknown')}")
                return embed

            option_lines = "\n".join(
                f"{OPTION_EMOJI.get(number, '•')} **{text}**" for number, text in options
            )

            if fmt == "poll":
                title = "📊 Question of the Day"
                description = f"{question.get('original', '')}\n\n{option_lines}"
                color = discord.Color.green()
            else:
                title = "❓ Would You Rather..."
                description = option_lines
                color = discord.Color.blue()

            embed = discord.Embed(title=title, description=description, color=color)

            if show_results and results:
                lines = []
                for entry in results.get("options") or []:
                    emoji = OPTION_EMOJI.get(entry["number"], "•")
                    lines.append(
                        f"{emoji} **{entry['percentage']:.1f}%** ({entry['votes']} votes)"
                    )
                results_text = "\n".join(lines)
                results_text += f"\n\n**Total Votes:** {results['total_votes']}"

                embed.add_field(
                    name=" Current Results",
                    value=results_text,
                    inline=False
                )

            embed.set_footer(text="Click a button to vote! • Show Results has the votes so far")
            logger.debug(f"Created embed for question {question.get('_id', 'unknown')}")
            return embed

        except Exception as e:
            logger.error(f"Error creating question embed: {e}", exc_info=True)
            # Return a basic error embed
            return discord.Embed(
                title="❌ Error",
                description="Failed to create question embed",
                color=discord.Color.red()
            )


class OpenQuestionView(SupportAwareViewMixin, discord.ui.View):
    """Persistent view for an open-ended question - discussion only.

    Deliberately NOT registered with ``bot.add_view``: its only component is
    ``wyr:notify``, which the persistent WYRView already registers. Registering
    the same custom_id twice would shadow the first handler.
    """

    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(wyr_notify.NotifyButton())


class WYRView(SupportAwareViewMixin, discord.ui.View):
    def __init__(self, question_id=None, cog=None, has_option3=False, option_count=None):
        super().__init__(timeout=None)
        self.question_id = question_id
        self.cog = cog

        # Options 1 and 2 stay as class-level decorated buttons below. Every
        # question ever posted resolves its votes through those two custom_ids
        # after a restart, so they are not made dynamic. Options 3 to 5 are
        # added here instead.
        if option_count is None:
            option_count = 3 if has_option3 else 2
        try:
            option_count = int(option_count)
        except (TypeError, ValueError):
            option_count = 2
        option_count = max(2, min(option_count, MAX_OPTIONS))
        self.option_count = option_count

        for number in range(3, option_count + 1):
            btn = discord.ui.Button(
                label=f"Option {number}", style=discord.ButtonStyle.primary,
                emoji=OPTION_EMOJI[number], custom_id=f"wyr:option{number}"
            )
            btn.callback = self._make_vote_callback(number)
            self.add_item(btn)

        if option_count > 2:
            # The decorated buttons put Show Results at index 2, so the extra
            # options land after it. Move it back to the end by custom_id
            # rather than by index, which stays correct however many were added.
            options = [c for c in self.children
                       if getattr(c, "custom_id", "") != "wyr:results"]
            results = [c for c in self.children
                       if getattr(c, "custom_id", "") == "wyr:results"]
            self.clear_items()
            for item in options + results:
                self.add_item(item)

        # Sits on its own row under the vote buttons: joining the ping role is
        # one click from any question, old posts included.
        self.add_item(wyr_notify.NotifyButton())
        if question_id:
            logger.debug(f"Created WYRView for question {question_id} ({option_count} options)")

    def _make_vote_callback(self, option_number: int):
        """Bind one vote callback per option.

        A factory, not a lambda in the loop: a closure over the loop variable
        would leave every button voting for the last option.
        """
        async def _callback(interaction: discord.Interaction):
            logger.info(
                f"Option {option_number} vote button clicked by {interaction.user} "
                f"(ID: {interaction.user.id}) for question {self.question_id}"
            )
            await self.handle_vote(interaction, f"option{option_number}")
        return _callback

    def _get_cog(self, interaction: discord.Interaction):
        """Get the cog instance from the bot"""
        cog = interaction.client.get_cog("WYR")
        if not cog:
            logger.error("WYR cog not found when handling button interaction")
            raise RuntimeError("WYR cog not available")
        return cog

    @discord.ui.button(label="Option 1", style=discord.ButtonStyle.primary, emoji=OPTION1_EMOJI,
                       custom_id="wyr:option1")
    async def option1_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        logger.info(
            f"Option 1 vote button clicked by {interaction.user} (ID: {interaction.user.id}) for question {self.question_id}")
        await self.handle_vote(interaction, "option1")

    @discord.ui.button(label="Option 2", style=discord.ButtonStyle.primary, emoji=OPTION2_EMOJI,
                       custom_id="wyr:option2")
    async def option2_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        logger.info(
            f"Option 2 vote button clicked by {interaction.user} (ID: {interaction.user.id}) for question {self.question_id}")
        await self.handle_vote(interaction, "option2")

    @discord.ui.button(label="Show Results", style=discord.ButtonStyle.secondary, custom_id="wyr:results")
    async def show_results_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        logger.info(
            f"Show results button clicked by {interaction.user} (ID: {interaction.user.id}) for question {self.question_id}")

        try:
            with PerformanceLogger(logger, f"show_results_{self.question_id}"):
                # Get the cog instance dynamically
                cog = self._get_cog(interaction)

                # Extract question_id from the message using mapping
                question_id = self.question_id
                if not question_id:
                    question_id = await cog.get_question_id_from_message(interaction.message.id)

                if not question_id:
                    logger.error(f"Could not determine question ID for results request from {interaction.user}")
                    await interaction.response.send_message("❌ Could not determine which question to show results for.",
                                                            ephemeral=True)
                    return

                results = await cog.get_question_results(question_id, interaction.guild_id)
                if not results:
                    logger.warning(f"Could not fetch results for question {question_id}")
                    await interaction.response.send_message("❌ Could not fetch results.", ephemeral=True)
                    return

                if results.get("format") == FORMAT_OPEN:
                    await interaction.response.send_message(
                        "That one is an open-ended question - there are no options to "
                        "tally. Jump into its thread and add your answer.",
                        ephemeral=True,
                    )
                    return

                # Look up which option this user voted for
                user_vote = await cog.get_user_vote(question_id, interaction.guild_id, interaction.user.id)

                # Create visual progress bars
                def create_bar(percentage, length=20):
                    filled = int(percentage / 100 * length)
                    return "█" * filled + "░" * (length - filled)

                def results_embed():
                    # Built fresh for each send: the art helper puts its thumbnail on it.
                    embed = discord.Embed(
                        title=" Current Results",
                        color=discord.Color.green()
                    )
                    for entry in results.get("options") or []:
                        bar = create_bar(entry["percentage"])
                        pick = " **<< Your pick**" if user_vote == f"option{entry['number']}" else ""
                        embed.add_field(
                            name=f"{OPTION_EMOJI.get(entry['number'], '•')} {entry['text']}",
                            value=f"{bar} {entry['percentage']:.1f}% ({entry['votes']} votes){pick}",
                            inline=False
                        )

                    embed.add_field(
                        name=" Total Votes",
                        value=f"{results['total_votes']} people have voted",
                        inline=False
                    )
                    return embed

                # Read once: it records that the member was offered the ping role.
                prompt = await wyr_notify.prompt_kwargs(interaction.user)
                # With the results crest where the bot may attach files; otherwise
                # exactly as before (utils/assets.send_with_art). The offer's buttons
                # later edit this reply without attachments=, which keeps the crest.
                await send_with_art(
                    interaction.response.send_message, ART_WYR_RESULTS,
                    lambda: {"embed": results_embed(), "ephemeral": True, **prompt},
                    can_attach=interaction_can_attach(interaction),
                    guild_id=interaction.guild_id,
                )
                # Counted only once the results are shown: an unknown question,
                # unreadable results, an open-ended question and an error are not a use.
                from Features.usage_tracking import record_success
                record_success(interaction, "wyr", "results")
                logger.info(f"Successfully showed results for question {question_id} to {interaction.user}")

        except Exception as e:
            logger.error(f"Error showing results: {e}", exc_info=True)
            await interaction.response.send_message(
                f"❌ An error occurred while fetching results.\n\n{SUPPORT_LINE}", ephemeral=True
            )

    async def handle_vote(self, interaction: discord.Interaction, option):
        try:
            with PerformanceLogger(logger, f"handle_vote_{option}"):
                # Checked before anything is read or written. A vote cannot be
                # stored without the voter's id, so an opted-out member is told
                # plainly rather than having a vote quietly dropped: no vote
                # document, no per-option count, no leaderboard row.
                if await _opted_out(interaction.client, interaction.user.id, "wyr", interaction.guild_id):
                    logger.info(
                        f"Vote from {interaction.user} (ID: {interaction.user.id}) not "
                        f"recorded: data collection is turned off for this member"
                    )
                    await interaction.response.send_message(
                        OPTED_OUT_VOTE_NOTICE, ephemeral=True
                    )
                    return

                # Get the cog instance dynamically
                cog = self._get_cog(interaction)

                # Extract question_id from the message using mapping
                question_id = self.question_id
                if not question_id:
                    question_id = await cog.get_question_id_from_message(interaction.message.id)

                if not question_id:
                    logger.error(f"Could not determine question ID for vote from {interaction.user}")
                    await interaction.response.send_message("❌ Could not determine which question you're voting on.",
                                                            ephemeral=True)
                    return

                outcome = await cog.record_vote(question_id, interaction.user.id, interaction.guild_id, option)
                # Not saved, so the member must not be told it was. A question
                # that left the bank is an expected refusal: no support line.
                if outcome == VOTE_QUESTION_GONE:
                    await interaction.response.send_message(
                        VOTE_QUESTION_GONE_NOTICE, ephemeral=True
                    )
                    return
                if outcome == VOTE_FAILED:
                    await interaction.response.send_message(
                        f"❌ Your vote could not be saved. Please try again.\n\n{SUPPORT_LINE}",
                        ephemeral=True,
                    )
                    return

                # Matches how the buttons themselves are labelled ("Option 4"),
                # for every option a poll can carry.
                option_text = _option_label(option)
                embed = discord.Embed(
                    title="✅ Vote Recorded!",
                    description=f"You voted for **{option_text}**",
                    color=discord.Color.green()
                )
                embed.set_footer(text="Your vote has been saved • You can change your vote anytime")

                # Riding along with the confirmation: members who already have
                # the ping role (or who said no thanks) get nothing extra.
                await interaction.response.send_message(
                    embed=embed,
                    ephemeral=True,
                    **await wyr_notify.prompt_kwargs(interaction.user),
                )
                logger.info(f"Vote successfully processed for {interaction.user} (ID: {interaction.user.id}): {option}")

        except Exception as e:
            logger.error(f"Error handling vote from {interaction.user} (ID: {interaction.user.id}): {e}", exc_info=True)
            try:
                await interaction.response.send_message(
                    f"❌ There was an error recording your vote. Please try again.\n\n{SUPPORT_LINE}",
                    ephemeral=True
                )
            except:
                logger.error(f"Failed to send error message to {interaction.user}")


async def setup(bot):
    logger.info("Setting up WYR cog")
    try:
        await bot.add_cog(WYR(bot))
        logger.info("WYR cog successfully added to bot")
    except Exception as e:
        logger.error(f"Failed to setup WYR cog: {e}", exc_info=True)
        raise