"""Central lookup for TheCodex's in-bot artwork under ``assets/``, and how the bot sends it.

All paths resolve relative to the bot root (``Path(__file__).resolve().parents[1]``)
so lookups work regardless of the process working directory. Every helper returns
``None`` when the expected file is absent so views can fall back cleanly.

Every picture is a square crest, so it goes where /help puts its crest: the thumbnail of
an embed, or the accessory beside the first text of a Components v2 message. The
``/help`` crests (``assets/help_*``) are sent by ``commands/help/help_commands.py``;
everything else goes out through ``send_with_art`` (a new message) or ``edit_with_art``
(a Components v2 message edited in place), or, for the panels the vendored admin engine
draws, through ``art_picture`` (the engine sends those pictures itself).

The art never costs a message. It is left off, and the message goes out exactly as it
did before the art existed, when the bot may not attach files there (no Attach Files, or
a DM), when the file is missing, or when the message has no place for it. A send or edit
WITH the file that Discord answers with any HTTP 4xx (it changed nothing) is made once
more without it; a 5xx or a non-HTTP error is raised to the caller as before, never
retried (the request may have landed, so a retry could post twice).

Upload rules (discord.py 2.7.1, checked in the installed package): a new message gets
``file=``; an edit without ``attachments=`` sends no attachments key, so Discord keeps the
files the message already has; ``attachments=[file]`` makes that list the message's
files (replacing, never stacking) and ``attachments=[]`` removes them. A Components v2
message whose screen changes is never trusted to keep a thumbnail across an edit that
sends no file: a pictured screen re-uploads on every draw (as /help does) and an
unpictured one sends ``attachments=[]``. A fresh ``discord.File`` is opened for every
send and closed afterwards.

Holiday versions (2026-12-16). Every picture has a holiday version at
``assets/holidays/<holiday>/<the same path>`` with the same file name, so the attachment
name, the thumbnail URL and every rule above are the same whichever version goes out.
``utils/holiday_art.py`` says which holiday a server is shown (the calendar, unless the
server switched holiday artwork off in the admin panel); ``art_path`` takes that holiday
and falls back to the standard picture when the holiday one is missing. ``send_with_art``
and ``edit_with_art`` ask for the server themselves (``guild_id=``, which every caller
passes: tests/test_holiday_art.py fails on a call without it); the callers that hand a
path to someone else (/help, the /privacy panel, the suggestion status crest) resolve the
holiday first and pass it to ``art_path`` / ``art_picture``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

import discord

from storage.log import get_logger
from utils.holiday_art import holiday_for_guild

logger = get_logger("CodexArt")

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
#: Folder under ``assets/`` holding one folder per holiday, each mirroring ``assets/``.
HOLIDAYS_FOLDER = "holidays"
SUGGESTIONS_DIR = ASSETS_DIR / "suggestions"
WYR_DIR = ASSETS_DIR / "wyr"
GUIDE_DIR = ASSETS_DIR / "guide"
SYSTEM_DIR = ASSETS_DIR / "system"

_SUGGESTION_STATUS_FILES = {
    "pending": "status_pending.png",
    "under_review": "status_under_review.png",
    "under review": "status_under_review.png",
    "approved": "status_approved.png",
    "implemented": "status_implemented.gif",
    "rejected": "status_rejected.png",
    "on_hold": "status_on_hold.png",
    "on hold": "status_on_hold.png",
}


def _existing(path: Path) -> Optional[Path]:
    return path if path.is_file() else None


def suggestion_status_asset(status: str) -> Optional[Path]:
    """Resolve artwork for a suggestion status (pending..implemented)."""
    filename = _SUGGESTION_STATUS_FILES.get((status or "pending").strip().lower())
    return _existing(SUGGESTIONS_DIR / filename) if filename else None


def wyr_asset(filename: str) -> Optional[Path]:
    """Resolve a Would You Rather asset under ``assets/wyr/``."""
    return _existing(WYR_DIR / filename)


def guide_asset(filename: str) -> Optional[Path]:
    """Resolve a Guide / Board / Screening asset under ``assets/guide/``."""
    return _existing(GUIDE_DIR / filename)


def system_asset(filename: str) -> Optional[Path]:
    """Resolve a Drops / Boosts / Tag / Privacy asset under ``assets/system/``."""
    return _existing(SYSTEM_DIR / filename)


# ---------------------------------------------------------------------------
# The pictures in use, each named once here (a path under ``assets/``) next to the message
# that shows it. tests/test_codex_art.py fails when a picture under the four art folders
# is not used by a message outside this module.
# ---------------------------------------------------------------------------

ART_WYR_DAILY = "wyr/wyr_daily.gif"              # the question post (WYR.py, daily and Post a Question Now)
ART_WYR_RESULTS = "wyr/wyr_results.png"          # /question results and the Show Results button
ART_WYR_LEADERBOARD = "wyr/wyr_leaderboard.png"  # /question leaderboard
ART_WYR_SUBMITTED = "wyr/wyr_submitted.gif"      # "Sent for review." after a /question submit
ART_GUIDE_SEARCH = "guide/guide_search.gif"      # the guide's search results (Features/Guide/guide.py)
ART_GUIDE_HOME = "guide/guide_home.png"          # "How to Use the Server Guide" (Features/Guide/guide.py)
ART_BOOST = "system/boost_celebrate.gif"         # the "Server Boosted" post (boost_tracker.py)
ART_DROPS = "system/drops_prime.gif"             # the "Free Gaming Drops" summary (greeting_actions.py)
# The suggestion post's status crest (Features/suggestion/suggest.py SUGGESTION_STATUS_ART):
# the post carries the pending one; a status change made in the admin panel swaps it through
# the bindings seam's suggestion_status_crest (admin/settings/bindings.py).
ART_SUGGESTION_PENDING = "suggestions/status_pending.png"
ART_SUGGESTION_UNDER_REVIEW = "suggestions/status_under_review.png"
ART_SUGGESTION_APPROVED = "suggestions/status_approved.png"
ART_SUGGESTION_IMPLEMENTED = "suggestions/status_implemented.gif"
ART_SUGGESTION_REJECTED = "suggestions/status_rejected.png"
ART_SUGGESTION_ON_HOLD = "suggestions/status_on_hold.png"
# Drawn by the vendored admin engine through art_picture (below), not by send_with_art:
ART_PRIVACY = "system/privacy_shield.png"        # the /privacy panel (commands/privacy/privacy_cog.py)


def art_path(art: str, holiday: Optional[str] = None) -> Optional[Path]:
    """The file behind an ``ART_*`` name (any path under ``assets/``), or None when it is
    missing. With a ``holiday`` (a folder name from ``utils/holiday_art.py``) the holiday
    version is returned when it exists, the standard picture otherwise."""
    if holiday:
        seasonal = _existing(ASSETS_DIR / HOLIDAYS_FOLDER / holiday / art)
        if seasonal is not None:
            return seasonal
    return _existing(ASSETS_DIR / art)


def art_filename(art: str) -> str:
    """The attachment name an ``ART_*`` picture is sent under (its file name)."""
    return Path(art).name


def attachment_url(filename: str) -> str:
    """How an embed or a component points at a file sent with the same message."""
    return f"attachment://{filename}"


def art_picture(art: str, holiday: Optional[str] = None) -> Callable[[], Optional[Path]]:
    """A ``picture=`` source for the vendored admin engine (``PrivacyPanelConfig.picture``,
    ``PanelNode.picture``): a zero-argument callable the engine resolves on every draw,
    returning the picture's path or None when the file is missing. The engine itself
    handles Attach Files, DMs, a refused upload, re-upload and removal. ``holiday`` is
    the holiday the caller resolved for the server (``holiday_for_guild``); the engine's
    callable takes no argument, so the server cannot be asked at draw time."""
    def _resolve() -> Optional[Path]:
        return art_path(art, holiday)
    return _resolve


def art_file(art: str, holiday: Optional[str] = None) -> Optional[discord.File]:
    """A NEW ``discord.File`` for one send (a File is read to its end by the send that
    carries it, so it is never reused), or None when the picture is missing or unreadable.
    The holiday version carries the standard file name, so the message points at it the
    same way."""
    path = art_path(art, holiday)
    if path is None:
        return None
    try:
        return discord.File(path, filename=art_filename(art))
    except OSError as e:
        logger.warning(f"Art {art} could not be opened, sending without it: {e}")
        return None


def interaction_can_attach(interaction: Any) -> bool:
    """May a reply to (or edit through) this interaction carry a file?

    Discord checks Attach Files even on an ephemeral reply. ``app_permissions`` is what
    the bot holds where the interaction happened; missing data counts as allowed, as on
    /help (the send falls back if Discord says no). A DM interaction (``guild_id`` None)
    is answered without art: no permission of a server applies there to check first.
    """
    if getattr(interaction, "guild_id", 0) is None:
        return False
    perms = getattr(interaction, "app_permissions", None)
    return perms is None or bool(getattr(perms, "attach_files", False))


def channel_can_attach(channel: Any) -> bool:
    """May the bot attach a file in this channel? A channel outside a server (a DM) gets
    no art; in a server, unknown counts as allowed (the send falls back if Discord says no)."""
    guild = getattr(channel, "guild", None)
    if guild is None:
        return False
    me = getattr(guild, "me", None)
    permissions_for = getattr(channel, "permissions_for", None)
    if me is None or permissions_for is None:
        return True
    try:
        perms = permissions_for(me)
    except Exception:
        return True
    return bool(getattr(perms, "attach_files", False))


# Discord's cap on components in one message (nested ones included). Placing the crest
# turns one TextDisplay into a Section holding it plus the Thumbnail.
_MAX_COMPONENTS = 40


def _add_thumbnail(kwargs: dict, url: str) -> Optional[Callable[[], None]]:
    """Put the picture on the message these send kwargs build, in place.

    An ``embed=`` without a thumbnail gets it as its thumbnail. A ``view=`` LayoutView
    gets it beside its first text, the /help header layout: the first text is the view's
    first item when that is a TextDisplay, or the first item of a leading Container when
    that is one; that text becomes a Section holding the same text with the crest as its
    accessory, and nothing else moves. Returns a callable that puts the message back
    exactly as it was built (used before a send without the picture, so a builder that
    hands back the same object never sends a crest whose file is not attached), or None
    (nothing changed) for any other shape, or when the message has no room for two more
    components.
    """
    embed = kwargs.get("embed")
    if isinstance(embed, discord.Embed):
        if embed.thumbnail.url:
            return None
        embed.set_thumbnail(url=url)
        return lambda: embed.set_thumbnail(url=None)
    view = kwargs.get("view")
    if not isinstance(view, discord.ui.LayoutView):
        return None
    children = list(view.children)
    if not children:
        return None
    holder = header = None
    if isinstance(children[0], discord.ui.TextDisplay):
        holder, header = view, children[0]
    elif isinstance(children[0], discord.ui.Container):
        inner = list(children[0].children)
        if inner and isinstance(inner[0], discord.ui.TextDisplay):
            holder, header = children[0], inner[0]
    if holder is None:
        return None
    if view.total_children_count + 2 > _MAX_COMPONENTS:
        return None
    items = list(holder.children)
    section = discord.ui.Section(
        discord.ui.TextDisplay(header.content),
        accessory=discord.ui.Thumbnail(media=url),
    )
    holder.clear_items()
    holder.add_item(section)
    for item in items[1:]:
        holder.add_item(item)

    def _restore() -> None:
        holder.clear_items()
        for item in items:
            holder.add_item(item)

    return _restore


def _refused_for_the_file(error: discord.HTTPException) -> bool:
    """The expected refusals of a picture: no permission (403, for example no Attach
    Files), a body too large (413), or Discord's "request entity too large" (40005).
    Every 4xx falls back to the plain message; these are logged as info, the rest as a
    warning."""
    return (
        isinstance(error, discord.Forbidden)
        or getattr(error, "status", None) in (403, 413)
        or getattr(error, "code", None) == 40005
    )


def rejected_before_anything_changed(error: discord.HTTPException) -> bool:
    """Any HTTP 4xx: Discord answered the request without creating or changing anything, so
    the message can be made once more without the picture and can never be posted twice.
    A 5xx (the request may have landed) and any non-HTTP error are never retried."""
    status = getattr(error, "status", None)
    return isinstance(status, int) and 400 <= status < 500


def _log_art_fallback(what: str, art: str, error: discord.HTTPException) -> None:
    """One line per fallback: info for the expected refusals (403, 413, 40005), a warning
    for any other 4xx, which means Discord rejected the art itself (a thumbnail or layout)."""
    message = (
        f"{what} with art {art} rejected ({getattr(error, 'status', '?')}/"
        f"{getattr(error, 'code', '?')}); retrying once without it"
    )
    if _refused_for_the_file(error):
        logger.info(message)
    else:
        logger.warning(message)


async def send_with_art(
    send: Callable[..., Awaitable[Any]],
    art: str,
    build: Callable[[], dict],
    *,
    can_attach: bool = True,
    plain: Optional[Callable[[], dict]] = None,
    guild_id: Optional[int] = None,
) -> Any:
    """Send a NEW message with an ``ART_*`` crest as its thumbnail, never at the message's cost.

    ``build()`` returns the send kwargs of the message (an ``embed=``, or a ``view=``
    LayoutView, plus anything else such as ``content=`` or ``ephemeral=``); it is called
    again, for a clean copy, only when the send with the picture is refused. ``plain()``
    returns the kwargs of the message exactly as it is sent without art (default:
    ``build``). The message is sent as ``plain()`` when ``can_attach`` is False, the file
    is missing, or the message has no place for it. A send WITH the picture that Discord
    answers with any 4xx (403 and 413 and 40005 as expected refusals, any other 4xx as a
    rejection of the art itself) is sent once more as ``plain()``: a 4xx created nothing,
    so this cannot double-post. A 5xx or a non-HTTP error, and any failure of the send
    without the picture, is raised to the caller as before, never retried.

    ``guild_id`` is the server the message is for: it decides whether the holiday version
    of the crest goes out (the calendar, and that server's Holiday Artwork switch). Every
    caller passes it; without one the calendar alone decides.
    """
    plain = plain or build
    art_upload = art_file(art, await holiday_for_guild(guild_id)) if can_attach else None
    if art_upload is None:
        return await send(**plain())
    try:
        kwargs = build()
        restore = _add_thumbnail(kwargs, attachment_url(art_filename(art)))
        if restore is None:
            return await send(**plain())
        try:
            return await send(file=art_upload, **kwargs)
        except discord.HTTPException as e:
            if not rejected_before_anything_changed(e):
                raise
            _log_art_fallback("Send", art, e)
        restore()
        return await send(**plain())
    finally:
        art_upload.close()


async def edit_with_art(
    edit: Callable[..., Awaitable[Any]],
    art: str,
    build: Callable[[], dict],
    *,
    can_attach: bool = True,
    clear: bool = False,
    guild_id: Optional[int] = None,
) -> Any:
    """Draw a Components v2 screen with an ``ART_*`` crest onto an EXISTING message.

    ``edit`` is a discord.py edit (``interaction.response.edit_message``,
    ``message.edit``, ...). ``build()`` returns its kwargs (``view=`` plus anything else).
    With the picture the edit carries ``attachments=[fresh file]``, so it replaces every
    file on the message (never stacks) and the thumbnail points at a file sent in that
    very request. Without it (no Attach Files, a DM, a missing file, no place for it, or
    Discord answering the edit with any 4xx, which changed nothing, then edited once more
    without it) the edit is exactly as before the art existed; ``clear=True`` makes that
    edit send ``attachments=[]`` instead, for a message that may still carry an earlier
    crest. A 5xx or a non-HTTP error is raised as before, never retried. ``guild_id``
    is the server the message is in, as for ``send_with_art``.
    """
    plain_extra = {"attachments": []} if clear else {}
    art_upload = art_file(art, await holiday_for_guild(guild_id)) if can_attach else None
    if art_upload is None:
        return await edit(**build(), **plain_extra)
    try:
        kwargs = build()
        restore = _add_thumbnail(kwargs, attachment_url(art_filename(art)))
        if restore is None:
            return await edit(**kwargs, **plain_extra)
        try:
            return await edit(attachments=[art_upload], **kwargs)
        except discord.HTTPException as e:
            if not rejected_before_anything_changed(e):
                raise
            _log_art_fallback("Edit", art, e)
        restore()
        return await edit(**build(), **plain_extra)
    finally:
        art_upload.close()
