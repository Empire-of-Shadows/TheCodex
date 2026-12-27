"""Which questions the daily post may pick, declared once (bot-owned seam, rounds J6a and J6c,
2026-12-25).

The daily post builds its query here (``Features/daily/WYR.py``), and the dashboard's overview
strip, question tile and settings rail (``dashboard/services/overview.py``) and the admin
panel's WYR status screen (``admin/actions/wyr_question_actions.py``) count by the same query,
so none of them can call a server ready that the post would find nothing for.

No discord and no database here, so the dashboard process imports it: a caller hands
:func:`read_daily_bank` its own collection's count.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable, Mapping

import pytz

#: Every format the bank accepts, in display order.
FORMATS: tuple[str, ...] = ("wyr", "poll", "open")

#: What a guild posts when its format list is missing or unusable. Mirrors
#: config_manager's own default so the two layers cannot disagree.
DEFAULT_QUESTION_FORMATS: tuple[str, ...] = ("wyr",)

#: Matches the shared bank. A question with no ``scope`` at all predates private banks, and
#: the bank was shared by every guild for its whole life before then - so missing means
#: shared. Without this the daily post would stop dead for every guild between deploying the
#: code and running the backfill migration, an ordering dependency worth not having.
SHARED_BANK: dict[str, Any] = {"$or": [{"scope": "global"}, {"scope": {"$exists": False}}]}


def local_day(tz_name: str, moment: datetime) -> str:
    """A server's calendar date at ``moment`` (timezone-aware), as ``YYYY-MM-DD``.

    The one way the daily schedule names a day: the tick's "handled today", the stored day
    record and the day a Skip First Post was pressed for.
    """
    return moment.astimezone(pytz.timezone(tz_name)).strftime("%Y-%m-%d")


def channel_allows_nsfw(channel: Any) -> bool:
    """Whether NSFW questions may be posted in this Discord channel.

    Only Discord's own age-restriction flag counts. Threads inherit the flag from their parent
    channel. Anything that cannot answer the question (DMs, a partially-resolved channel) is
    treated as not age-restricted.
    """
    try:
        return bool(channel.is_nsfw())
    except AttributeError:
        return False


# -- The daily post's query ---------------------------------------------------------------

def category_clause(category: Any, allow_nsfw: bool) -> dict | None:
    """The question filter for a category (WYR Category).

    ``allow_nsfw`` reflects the destination channel's age restriction and is the last word:
    unless it is True the filter always pins ``nsfw: False``, so no category (including tag
    categories, which can name anything) can pull an NSFW question into a channel that is not
    age-restricted. None when the category itself is NSFW-only and NSFW is not allowed, since
    there is no safe question to serve.
    """
    if category == "sfw":
        query: dict[str, Any] = {"nsfw": False}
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


def own_bank(gid: str) -> dict[str, Any]:
    """Matches a server's own questions. They always carry both keys, so there is no legacy
    allowance - and must not be one, or a missing scope would match every server."""
    return {"scope": "guild", "guild_id": gid}


def scope_clause(gid: str | None, question_source: Any) -> dict | None:
    """Which bank a server draws from (Where Questions Come From). None: nothing, ever.

    This clause is what keeps one server's private questions out of every other server. It is
    never optional, and never omitted on any code path.
    """
    if question_source == "global_only":
        return dict(SHARED_BANK)
    if question_source == "guild_only":
        return own_bank(gid) if gid else None
    if gid is None:
        return dict(SHARED_BANK)
    return {"$or": [*SHARED_BANK["$or"], own_bank(gid)]}


def posted_formats(question_formats: Any) -> list[str]:
    """The formats a server posts (Question Types).

    An empty or unrecognizable list falls back to the same default ``config_manager`` uses,
    NOT to "post everything": treating no selection as every selection would let a corrupt
    value post a format the server had deliberately switched off.
    """
    return [f for f in (question_formats or []) if f in FORMATS] or list(DEFAULT_QUESTION_FORMATS)


def formats_clause(question_formats: Any) -> dict:
    """Restrict selection to the formats a server posts; empty when it posts them all.

    A question predating the format field is a Would You Rather, so when "wyr" is posted the
    clause also accepts documents with no format at all.
    """
    wanted = posted_formats(question_formats)
    if len(wanted) == len(FORMATS):
        return {}
    if "wyr" in wanted:
        return {"$or": [{"format": {"$in": wanted}}, {"format": {"$exists": False}}]}
    return {"format": {"$in": wanted}}


def question_query(category: Any, allow_nsfw: bool, gid: str | None, question_source: Any,
                   question_formats: Any, used_path: str | None = None,
                   exclude_used: bool = False) -> dict | None:
    """The category, scope, format and usage filters as one query. None: nothing, ever.

    Deliberately an explicit ``$and`` of independent clauses rather than one merged dict.
    Several of these clauses want a top-level ``$or``, and a dict can only hold one - merging
    them would let the last writer silently drop an earlier clause. If that clause were the
    scope filter, the result is a guild being served another server's private questions, with
    no error anywhere. Keep the clauses separate.
    """
    base = category_clause(category, allow_nsfw)
    if base is None:
        return None
    scope = scope_clause(gid, question_source)
    if scope is None:
        return None

    clauses = [base, scope, formats_clause(question_formats)]
    if exclude_used and used_path:
        # Treat missing nested key (never posted in this guild) as zero.
        clauses.append({"$or": [{used_path: {"$exists": False}}, {used_path: 0}]})

    clauses = [c for c in clauses if c]
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def daily_category(category: Any, allow_nsfw: bool) -> Any:
    """The category the daily post really uses: it is unattended, so an NSFW-only category
    aimed at a channel that is not age-restricted posts SFW rather than skipping the day."""
    return "sfw" if category == "nsfw" and not allow_nsfw else category


def daily_query(gid: str, wyr: Mapping[str, Any], *, allow_nsfw: bool | None,
                unposted: bool = False) -> dict | None:
    """Every question the daily post could pick for a server right now.

    ``wyr`` is the server's stored ``wyr`` section, ``allow_nsfw`` whether its WYR Channel is
    age-restricted. None there means it is not known: then a question postable either way
    counts, so nothing is called missing that may be there. Questions already posted count,
    because the post starts over with the least used once every one has been posted;
    ``unposted`` leaves them out.
    """
    if allow_nsfw is None:
        return {"$or": [daily_query(gid, wyr, allow_nsfw=known, unposted=unposted)
                        for known in (True, False)]}
    return question_query(
        daily_category(wyr.get("default_category", "sfw"), allow_nsfw), allow_nsfw, gid,
        wyr.get("question_source", "both"), wyr.get("question_formats"),
        used_path=f"guilds.{gid}.used_count", exclude_used=unposted)


# -- Whether there is anything to post ----------------------------------------------------

#: Why the daily post finds nothing (``DailyBank.blocked_by``).
BLOCKED_EMPTY = "empty"        # the bank the server draws from holds no question
BLOCKED_TYPE = "type"          # it does, but none of a type that is on (Question Types)
BLOCKED_CATEGORY = "category"  # of those, none in the category (WYR Category)
BLOCKED_CHANNEL = "channel"    # only NSFW ones, and the WYR Channel is not age-restricted


@dataclass(frozen=True)
class DailyBank:
    """A server's questions as the daily post sees them."""

    shared: int             # in the shared bank, whether or not the server draws from it
    own: int                # in the server's own bank, likewise
    other_type: int         # in the bank it draws from, of a type that is off
    postable: int           # the daily post could pick
    blocked_by: str | None  # why ``postable`` is 0 (BLOCKED_*), else None

    @property
    def nothing_to_post(self) -> bool:
        return self.blocked_by is not None


async def read_daily_bank(count: Callable[[dict], Awaitable[int]], gid: str,
                          wyr: Mapping[str, Any], *, allow_nsfw: bool | None) -> DailyBank:
    """Count a server's questions by :func:`daily_query`, and say why there are none.

    ``count`` counts the question bank's documents matching a query. What it raises is raised
    here: a failed read is never an empty bank.
    """
    source = wyr.get("question_source", "both")
    shared = await count(dict(SHARED_BANK))
    own = await count(own_bank(gid))
    drawn = {"global_only": shared, "guild_only": own}.get(source, shared + own)

    of_type = drawn
    formats = formats_clause(wyr.get("question_formats"))
    if drawn and formats:
        of_type = await count({"$and": [scope_clause(gid, source), formats]})
    postable = await count(daily_query(gid, wyr, allow_nsfw=allow_nsfw)) if of_type else 0

    blocked_by = None
    if not drawn:
        blocked_by = BLOCKED_EMPTY
    elif not of_type:
        blocked_by = BLOCKED_TYPE
    elif not postable:
        blocked_by = BLOCKED_CATEGORY
        if allow_nsfw is False and await count(daily_query(gid, wyr, allow_nsfw=True)):
            blocked_by = BLOCKED_CHANNEL
    return DailyBank(shared=shared, own=own, other_type=max(0, drawn - of_type),
                     postable=postable, blocked_by=blocked_by)
