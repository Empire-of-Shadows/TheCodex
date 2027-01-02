"""Counts how often each feature is used, per server per day, for the fleet staff dashboard
and the server overview's feature usage section.

Two things are kept, both through the engine's ``storage.usage`` package:

- ``ServerData.UsageDaily``: every completed slash command or context menu, and every button,
  select menu or form submit whose id names one of this bot's features, counted per server
  per UTC day. Never who did it, never the channel, never the message. Its ``features`` map
  is what the server overview's feature usage section reads (owner rulings 2026-12-24), one
  server at a time, grouped by feature.
- ``ServerData.GuildDirectory``: the servers the bot is in (name, icon, member count), so the
  dashboard can open with the server and member totals without asking Discord.

What counts as a component is decided by ``USAGE_RULES``: an id prefix and how many leading
``:`` segments name the feature. ``g:nav:<page_id>`` is counted as ``g:nav``; ``eos:editor:select:...``
is counted as ``eos:editor:select``; an id no rule matches (discord.py's random ids, the legacy
admin ``save_<n>`` buttons) is not counted at all.

Member counts are refreshed every hour from ``fetch_guilds(with_counts=True)`` (Discord's
approximate count), falling back to ``guild.member_count`` for a server the fetch did not
return. When, and only when, the fetch ran to the end without an error and returned at least
one server, every directory server missing from it is marked as left (while unavailable
outage servers stay present).

Only the production application writes the server directory (``storage/settings/
production_app.py``, 2026-12-09): a development app invited to a production server, or
pointed at the production database, is in none of production's other servers, so its sync
and its hourly refresh would mark every one of them as left, and its join and leave events
would mark a production server present or left by what happened to the development app. In
any other process every directory write (sync, member counts, join, rename, leave) is
skipped, and the hourly refresh fetches nothing; usage counts are not affected.

The listeners never respond to an interaction and never raise; the error handler keeps
``bot.tree.on_error``.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, FrozenSet, Mapping, NamedTuple, Optional, Tuple

import discord
from discord.ext import commands

from storage.log import get_logger
from storage.settings.production_app import owns_stored_data
from storage.usage import (
    KIND_COMMAND,
    KIND_COMPONENT,
    GuildDirectory,
    UsageCounter,
    command_usage_name,
    component_usage_name,
)
from utils.component_builders import strip_duplicate_suffix

logger = get_logger("UsageTracking")


def record_feature(bot: Any, guild_id: Any, feature: str, metric: str = "use", *, count: int = 1,
                   event: bool = True) -> bool:
    """Record a per-feature, per-server domain event without raising.

    ``event`` is passed to ``UsageCounter.record_feature``: leave it True for a feature with
    no counted interaction of its own; ``record_success`` decides it for an action."""
    counter = getattr(bot, "usage_counter", None)
    if counter is None:
        return False
    try:
        return bool(counter.record_feature(guild_id, feature, metric, count=count, event=event))
    except Exception:
        return False


def counts_as_interaction(interaction: Any) -> bool:
    """Whether this cog counts the interaction itself in ``total``: a slash command or
    context menu (counted when it completes), or a component or form submit whose id
    ``USAGE_RULES`` names. Never raises."""
    try:
        if getattr(interaction, "type", None) == discord.InteractionType.application_command:
            return True
        return interaction_usage(interaction) is not None
    except Exception:
        return False


def record_success(interaction: Any, feature: str, metric: str) -> bool:
    """Count one member action that actually happened (owner rulings 2026-12-09).

    Called on the line after the action succeeded, never on a refusal or a press that
    changed nothing. When the interaction is already counted in ``total`` this is the
    filtered mirror of that click, so it is not an event (``event=False``, as a mapped
    press used to be) and the staff headline ``total + event_total`` stays one count per
    click; an interaction this cog does not count (a button with a random id, an
    unnamed form) is an event. Never raises."""
    return record_feature(
        getattr(interaction, "client", None),
        getattr(interaction, "guild_id", None),
        feature,
        metric,
        event=not counts_as_interaction(interaction),
    )


#: Map-derived feature counts are recorded when the command completes or the component
#: is pressed, so they suit only views and navigation, where pressing IS the use. Every
#: direct action is counted where it succeeds instead (owner rulings 2026-12-09): a
#: refusal, a cooldown, a failed check or a press that changed nothing records nothing,
#: and an undo has its own metric. Those hooks, each one ``record_success``:
#:
#: - ``embeds:create_opened`` / ``edit_opened`` (``EmbedGroup.create`` /
#:   ``EmbedGroup.edit``, once the builder is shown), ``embeds:clone_opened`` (``clone_embed``),
#:   ``wyr:submit_opened`` (``WYRCommandGroup.wyr_submit``) and ``wyr:reject_opened``
#:   (``WYR.handle_submission_reject``, review post only): once the form, builder or
#:   picker is actually shown. The finished actions were already counted where they
#:   succeed: ``embeds:create`` and ``embeds:edit`` (the builder's Post / Save changes
#:   press, ``embed_builder_flow._press_post``, once the embed is posted or updated; every
#:   other builder press is navigation and counts ``embeds:builder_step`` on the press;
#:   a Components message counts ``embeds:components_create`` / ``components_edit``
#:   the same way, in ``_press_post_components``),
#:   ``embeds:clone`` (``_CloneDestinationView._clone_to``),
#:   ``wyr:submit`` (``WYR.process_submission``), ``wyr:review`` (approve / reject),
#:   ``suggestions:submitted`` (``SuggestionCog._create_suggestion_post``), and
#:   ``suggestions:submit_opened`` (``suggest_command``, only when it opens the builder).
#: - ``wyr:vote_cast`` / ``vote_changed`` (``WYR.record_vote``; a repeat of the same vote
#:   is not counted), ``wyr:pings_on`` / ``pings_off`` (``wyr_notify.apply_subscription``),
#:   ``wyr:review_marked_nsfw`` / ``review_unmarked_nsfw``
#:   (``WYR.handle_submission_nsfw_toggle``), ``wyr:bank_added`` (``/questionbank add``'s form),
#:   ``wyr:results`` (``WYRView.show_results_button``, once the results are shown; its
#:   unknown-question, unreadable-results, open-ended and error answers are not counted).
#: - ``suggestions:vote_cast`` / ``vote_changed`` / ``vote_removed``
#:   (``SuggestionView._handle_vote``).
#: - ``guide:role_added`` / ``role_removed`` (``guide._handle_role_action``),
#:   ``board:role_added`` / ``role_removed`` (``board_actions._handle_role``),
#:   ``board:house_join`` / ``guide:house_join`` / ``greeting:house_join``
#:   (``house_join.join_house``, a join or switch TheHost made; its refusals, "already in
#:   that house" and no answer are not counted, and a house press counts nothing else).
#: - ``gamertags:manage_opened`` (``Gamertags.manage.open_manage``) once the form or the screen
#:   was shown, from ``/gamertag manage`` and from the ``gamertags`` button or menu option of the
#:   board, the guide and the greeting alike; such a press counts nothing else.
#: - Every guide click (``guide._dispatch_action`` and the page dropdowns in
#:   ``guide.dispatch_guide_interaction``): ``guide:nav`` / ``search`` / ``action`` under
#:   the metric its press had, once the guide answered it. A click on a closed guide or on
#:   someone else's (``guide._open_session``) is not counted.
#: - ``board:action`` for a board reply and a channel link (``board_actions._handle_reply``
#:   and ``_handle_channel``, buttons and ``b:_select`` picks alike), once it is shown; "no
#:   longer set up", "no longer available" and a recalled board are not counted.
#: - ``greeting:button`` for every greeting button and menu pick except a house and gamertags
#:   (``greeting_actions._answered``, called by each handler once its answer is shown);
#:   "Drops feature is not currently available.", "No rules channel found in this
#:   server.", a failed drops read and an error are not counted.
#: - ``admin:status_set`` / ``status_saved`` (the ``/status set`` and ``/status save``
#:   forms).
#: - Commands that answer a refusal or an error from inside their own body (not through an
#:   ``app_commands`` check, which stops the completion event): ``SUCCESS_COUNTED_COMMANDS``
#:   below, each counted under its old metric once the answer was actually shown.
#:
#: Each ``/questionbank`` subcommand has its own metric (they all read ``wyr:review`` until
#: 2026-12-09). The admin panel, the privacy panel and /help stay raw press counts. Every
#: command left in this map refuses only through a check (or not at all), so its
#: completion is its success.
COMMAND_FEATURE_MAP: Dict[str, Tuple[str, str]] = {
    "help": ("help", "view"),
    "privacy": ("privacy", "panel_open"),
    "drop": ("drops", "browse"),
    "admin panel": ("admin", "panel_open"),
    "embed colors": ("embeds", "utility"),
    "embed features": ("embeds", "utility"),
    "questionbank add": ("wyr", "bank_add_opened"),
    "questionbank stats": ("wyr", "bank_stats"),
    "status set": ("admin", "status_set_opened"),
    "status save": ("admin", "status_save_opened"),
    "status list": ("admin", "status_list"),
    "status clear": ("admin", "status_cleared"),
}

#: Commands counted where their answer was shown (review follow-up 2026-12-09), each under
#: the metric it had in the map: a refusal, a setup notice, an error or a bad argument they
#: answer themselves records no feature.
#:
#: - ``whitelist`` -> ``admin:command``: the card was sent (not "User Not Found", not an error).
#: - ``suggestions`` -> ``suggestions:view``: the browser was sent (not the setup notice).
#: - ``question stats`` / ``question leaderboard`` -> ``wyr:stats``: the stats or the leaderboard was
#:   sent ("No voting data available yet!" is an answer; the setup notice and errors are not).
#: - ``question notify`` -> ``wyr:notify_menu``: the menu with its button was sent (not "not
#:   available here", not an error).
#: - ``question results`` -> ``wyr:results``: the results were sent (not a missing or unknown id,
#:   an open-ended question or an error).
#: - ``questionbank review`` -> ``wyr:bank_review``: the review or "nothing to review" was sent
#:   (not "That is not a server ID.").
#: - ``gamertag manage`` -> ``gamertags:manage_opened``: the form or the screen was sent.
#: - ``gamertag view`` -> ``gamertags:view``: somebody's gamertags were shown (not the "nothing
#:   to see" answer). ``gamertag post`` -> ``gamertags:tags_posted``: the post went up. What is
#:   done on the screen (``tags_saved``, ``tag_changed``, ``tag_removed``, ``sharing_set``) and
#:   ``post_removed`` are counted where the write or the removal succeeded.
SUCCESS_COUNTED_COMMANDS = frozenset({
    "whitelist",
    "suggestions",
    "question stats",
    "question leaderboard",
    "question notify",
    "question results",
    "questionbank review",
    "gamertag manage",
    "gamertag view",
    "gamertag post",
})

COMPONENT_FEATURE_MAP: Dict[str, Tuple[str, str]] = {
    # Info Board
    "b:_select": ("board", "action"),
    # Help
    "codex:help:category": ("help", "interact"),
    "codex:help:close": ("help", "interact"),
}

#: Components whose feature metric is recorded where the action succeeds (see above), so
#: a press of one records no feature here. Listed so the ``g:`` and ``b:`` fallbacks
#: below cannot pick them up. The raw component count in ``components`` is unchanged.
SUCCESS_COUNTED_COMPONENTS = frozenset({
    "g:nav", "g:back", "g:home", "g:search", "g:channel", "g:role", "g:house", "g:gamertags",
    "g:_select", "g:_uselect", "g:_sections",
    "b:r", "b:channel", "b:role", "b:house", "b:gamertags",
    "gr:open_guide", "gr:server_info", "gr:channel_list", "gr:getting_started",
    "gr:suggest", "gr:browse_drops", "gr:server_rules", "gr:role_info", "gr:house",
    "gr:gamertags", "gr:_select",
    "wyr:option1", "wyr:option2", "wyr:option3", "wyr:option4", "wyr:option5",
    "wyr:notify",
    "wyr:results",
    "wyr:sub:reject", "wyr:sub:nsfw",
    "upvote", "downvote", "love", "thinking",
    "eb:post", "eb:bpost",
})

#: Dropdowns whose chosen option can be counted where it succeeds (a role toggle, a house
#: join, a board reply, a channel link, the member's gamertags): such a pick records nothing on the press, any other
#: pick is counted on the press. The guide's and the greeting's dropdowns are not
#: here: every pick in them is counted where it was answered (``SUCCESS_COUNTED_COMPONENTS``).
#: dropdown name -> the option actions counted where they succeed.
SUCCESS_COUNTED_SELECT_ACTIONS: Dict[str, FrozenSet[str]] = {
    "b:_select": frozenset({"role", "house", "reply", "channel", "gamertags"}),
}


def _select_picks_direct_action(interaction: Any, component_name: str) -> bool:
    """Whether ``interaction`` picked a dropdown option that is counted where it succeeds."""
    actions = SUCCESS_COUNTED_SELECT_ACTIONS.get(component_name)
    if not actions:
        return False
    data = getattr(interaction, "data", None)
    values = data.get("values") if isinstance(data, dict) else None
    if not values or not isinstance(values[0], str):
        return False
    from Features.Board.board_actions import decode_select_value
    return decode_select_value(values[0])[0] in actions


def command_feature_usage(command_name: Optional[str]) -> Optional[Tuple[str, str]]:
    if not command_name or command_name in SUCCESS_COUNTED_COMMANDS:
        return None
    return COMMAND_FEATURE_MAP.get(command_name)


def component_feature_usage(component_name: Optional[str]) -> Optional[Tuple[str, str]]:
    if not component_name or component_name in SUCCESS_COUNTED_COMPONENTS:
        return None
    mapped = COMPONENT_FEATURE_MAP.get(component_name)
    if mapped is not None:
        return mapped
    if component_name.startswith("gr:"):
        return ("greeting", "button")
    if component_name.startswith("g:"):
        return ("guide", "nav")
    if component_name.startswith("b:"):
        return ("board", "action")
    if component_name.startswith("eb:"):
        return ("embeds", "builder_step")
    if component_name.startswith("eos:privacy:"):
        return ("privacy", "panel_action")
    if component_name.startswith("eos:"):
        return ("admin", "panel_action")
    return None

#: Component id prefix -> leading ``:`` segments that form the counted name.
#: - ``g``: Guide buttons and selects (``Features/Guide/guide_actions.py``).
#: - ``gr``: Greeting buttons and selects (``Features/NewMembers/greeting_actions.py``).
#: - ``b``: Info Board buttons and selects (``Features/Board/board_actions.py``).
#: - ``eb``: Embed builder buttons and dropdowns ``eb:<action>:<slot>``
#:   (``Features/ce_utilities/helpers/embed_builder.py``).
#: - ``wyr`` / ``wyr:sub``: Would-You-Rather vote/results/notify buttons and submission
#:   review buttons (``Features/daily/WYR.py``, ``wyr_notify.py``, ``wyr_submit_views.py``).
#: - ``codex:help``: /help category select and Close button (``commands/help/help_commands.py``).
#: - ``eos``: Admin panel and /privacy panel ids ``eos:<module>:<action>`` (``admin/views/base.py``).
#: - ``upvote`` / ``downvote`` / ``love`` / ``thinking``: Suggestion reaction buttons
#:   (``Features/suggestion/suggest.py``).
USAGE_RULES: Dict[str, int] = {
    "g": 2,
    "gr": 2,
    "b": 2,
    "eb": 2,
    "wyr": 2,
    "wyr:sub": 3,
    "codex:help": 3,
    "eos": 3,
    "upvote": 1,
    "downvote": 1,
    "love": 1,
    "thinking": 1,
}

#: How often member counts are refreshed from Discord.
MEMBER_COUNT_INTERVAL_SECONDS = 60 * 60

#: Interaction types counted by custom id.
COUNTED_INTERACTION_TYPES = (discord.InteractionType.component, discord.InteractionType.modal_submit)


def interaction_usage(
    interaction: Any, rules: Mapping[str, int] = USAGE_RULES
) -> Optional[Tuple[int, str, str]]:
    """``(guild_id, "component", name)`` for a component or form submit this bot counts,
    or None (not a component, a DM, no id, or an id no rule names)."""
    if getattr(interaction, "type", None) not in COUNTED_INTERACTION_TYPES:
        return None
    guild_id = getattr(interaction, "guild_id", None)
    if guild_id is None:
        return None
    data = getattr(interaction, "data", None)
    custom_id = data.get("custom_id") if isinstance(data, dict) else None
    if isinstance(custom_id, str):
        custom_id = strip_duplicate_suffix(custom_id)
    name = component_usage_name(custom_id, rules)
    if name is None:
        return None
    return guild_id, KIND_COMPONENT, name


class GuildSnapshot(NamedTuple):
    """One hourly answer: member counts, and the complete list of servers the bot is in."""

    #: ``{guild_id: member_count}``: Discord's approximate count, else the connect-time one.
    counts: Dict[int, int]
    #: Every server ``fetch_guilds`` returned, or None when the fetch failed part way or
    #: returned nothing. Only a non-None list may be used to mark servers as left.
    listed_ids: Optional[FrozenSet[int]]


async def fetch_member_counts(bot: Any) -> GuildSnapshot:
    """Member counts for the servers the bot is in, and the fetched server list.

    Discord's approximate count from ``fetch_guilds(with_counts=True)`` where it answers, the
    connect-time ``guild.member_count`` for any server it did not return. A failed fetch is
    logged (type only), every server falls back, and ``listed_ids`` is None: what arrived
    before the error is used for counts but is never treated as the full list.
    """
    counts: Dict[int, int] = {}
    listed: set = set()
    complete = True
    try:
        async for guild in bot.fetch_guilds(limit=None, with_counts=True):
            listed.add(int(guild.id))
            count = getattr(guild, "approximate_member_count", None)
            if isinstance(count, int) and not isinstance(count, bool):
                counts[int(guild.id)] = count
    except Exception as exc:
        complete = False
        logger.warning(
            f"Member count fetch failed ({type(exc).__name__}); using connect-time counts"
        )
    for guild in list(getattr(bot, "guilds", []) or []):
        if int(guild.id) in counts:
            continue
        count = getattr(guild, "member_count", None)
        if isinstance(count, int) and not isinstance(count, bool):
            counts[int(guild.id)] = count
    return GuildSnapshot(counts, frozenset(listed) if complete and listed else None)


class UsageTracking(commands.Cog):
    def __init__(self, bot: commands.Bot, counter: UsageCounter, directory: GuildDirectory):
        self.bot = bot
        self.counter = counter
        self.directory = directory
        self._loop_task: asyncio.Task | None = None

    async def cog_load(self) -> None:
        self.counter.start()
        # Cogs load inside the first on_ready, so the on_ready listener below never sees that
        # one: the first directory sync runs from here once the bot reports ready.
        self._loop_task = asyncio.create_task(self._run_forever(), name="usage_tracking_loop")

    async def cog_unload(self) -> None:
        task, self._loop_task = self._loop_task, None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        try:
            flushed = await self.counter.close()
            logger.info(f"Usage counts flushed on unload: server_days={flushed}")
        except Exception as exc:
            logger.warning(f"Final usage flush failed ({type(exc).__name__})")

    async def _run_forever(self) -> None:
        await self.bot.wait_until_ready()
        await self.sync_directory()
        while True:
            await self.refresh_member_counts()
            await asyncio.sleep(MEMBER_COUNT_INTERVAL_SECONDS)

    # -- usage ---------------------------------------------------------------

    def record_command(self, interaction: Any, command: Any) -> bool:
        try:
            guild_id = getattr(interaction, "guild_id", None)
            name = command_usage_name(command)
            recorded = self.counter.record(guild_id, KIND_COMMAND, name)
            mapped = command_feature_usage(name)
            if mapped is not None:
                self.counter.record_feature(guild_id, mapped[0], mapped[1], event=False)
            return recorded
        except Exception:
            return False

    def record_interaction(self, interaction: Any) -> bool:
        try:
            usage = interaction_usage(interaction)
            if usage is None:
                return False
            recorded = self.counter.record(*usage)
            mapped = component_feature_usage(usage[2])
            if mapped is not None and not _select_picks_direct_action(interaction, usage[2]):
                self.counter.record_feature(usage[0], mapped[0], mapped[1], event=False)
            return recorded
        except Exception:
            return False

    @commands.Cog.listener()
    async def on_app_command_completion(self, interaction: discord.Interaction, command: Any) -> None:
        # Dispatched by discord.py only when the command ran without an error.
        self.record_command(interaction, command)

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction) -> None:
        self.record_interaction(interaction)

    # -- server directory ------------------------------------------------------

    def _owns_directory(self) -> bool:
        """Only the production application writes the server directory (see the module
        docstring). A refusal is logged once per process by ``owns_stored_data``."""
        return owns_stored_data(self.bot)

    async def sync_directory(self) -> Optional[Dict[str, Any]]:
        if not self._owns_directory():
            return None
        try:
            result = await self.directory.sync(list(self.bot.guilds), ready=self.bot.is_ready())
        except Exception as exc:
            logger.warning(f"Guild directory sync failed ({type(exc).__name__})")
            return None
        if not result.get("skipped"):
            logger.info(
                f"Guild directory synced: servers={result['upserted']} "
                f"failed={result['failed']} marked_left={result['marked_left']}"
            )
        return result

    async def refresh_member_counts(self) -> int:
        """One hourly refresh: mark as left every directory server missing from a COMPLETE,
        non-empty fetch (never from a failed or partial one), then store member counts. Any
        error is logged and the loop carries on. A process that is not the production
        application fetches nothing, writes nothing and returns 0.

        A server that joins while the fetch awaits is not in Discord's list, so the marking
        skips every row written since the pass began. It runs BEFORE the counts are stored,
        because storing a count rewrites the row too, including the row of a server the bot
        is no longer in, which would otherwise look freshly written and never be marked."""
        if not self._owns_directory():
            return 0
        # Taken before the server list is gathered: a server joined while this pass awaits
        # the fetch is written after it, so it is never marked as left below.
        started = self.directory.now()
        try:
            snapshot = await fetch_member_counts(self.bot)
        except Exception as exc:
            logger.warning(f"Member count refresh failed ({type(exc).__name__})")
            return 0
        if snapshot.listed_ids is not None:
            # An unavailable server (a Discord outage) is still one the bot is in.
            still_in = set(snapshot.listed_ids) | {
                int(g.id) for g in list(getattr(self.bot, "guilds", []) or [])
                if getattr(g, "unavailable", False)
            }
            try:
                marked = await self.directory.mark_missing_as_left(
                    still_in, written_before=started)
            except Exception as exc:
                logger.warning(f"Marking departed servers failed ({type(exc).__name__})")
            else:
                if marked:
                    logger.info(f"Guild directory: servers no longer listed by Discord={marked}")
        try:
            written = await self.directory.set_member_counts(snapshot.counts)
        except Exception as exc:
            logger.warning(f"Member count refresh failed ({type(exc).__name__})")
            return 0
        logger.debug(f"Member counts refreshed: servers={written}")
        return written

    async def _directory_call(self, what: str, guild_id: Any, call) -> None:
        try:
            await call
        except Exception as exc:
            logger.warning(
                f"Guild directory {what} failed for guild_id={guild_id} ({type(exc).__name__})"
            )

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        await self.sync_directory()

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        if not self._owns_directory():
            return
        await self._directory_call("join", guild.id, self.directory.upsert(guild))

    @commands.Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild) -> None:
        if before.name == after.name and before.icon == after.icon:
            return
        if not self._owns_directory():
            return
        await self._directory_call(
            "update", after.id, self.directory.upsert(after, with_member_count=False)
        )

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        if not self._owns_directory():
            return
        await self._directory_call("leave", guild.id, self.directory.mark_left(guild.id))


async def setup(bot: commands.Bot):
    db = getattr(bot, "db_manager", None)
    if db is None:
        logger.warning("Usage tracking not loaded: no db_manager attached")
        return
    counter = getattr(bot, "usage_counter", None)
    if counter is None:
        counter = UsageCounter(db.get_collection_manager("usage_daily"))
        bot.usage_counter = counter
    directory = GuildDirectory(db.get_collection_manager("guild_directory"))
    await bot.add_cog(UsageTracking(bot, counter, directory))
