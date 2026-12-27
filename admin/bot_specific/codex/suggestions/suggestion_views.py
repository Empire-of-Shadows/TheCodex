# ---------------------------------------------------------------------------
# VENDORED from admin_engine/ - DO NOT EDIT HERE.
# Edit the master at <repo-root>/admin_engine/ and run:
#     python tools/sync_admin_engine.py
# Drift is enforced by:  python tools/sync_admin_engine.py --check
# ---------------------------------------------------------------------------
"""
Suggestion Config Views using Discord Components v2.

The three sections the Suggestions admin page draws below its category dropdown
(Update Status, Export, View Status) and the reason modal of a status change.
Each ``build_*_items`` returns plain items: the page they are placed on is built by
the flow in ``suggestion_nodes.py`` (the Suggestions menu page itself, through the
engine's ``ActionContext.inline_host``). The channel select is handled by the generic
panel engine (panel_configs.py).
"""

from datetime import datetime
from typing import Any, Callable, Awaitable, Dict, List, Optional

import discord

from ....auth import ensure_panel_access
from ....views.base import SupportAwareModal, cid
from ....views.panel_engine import NOT_SET

# Display order, in the spellings the bot stores
_STATUS_ORDER = ["Pending", "Under Review", "Approved", "Implemented", "Rejected", "On Hold"]

# Suggestions offered per page of the Update Status dropdown (Discord's cap on a select).
PAGE_SIZE = 25

# The status buttons, in order: (status as stored, custom id slug, button style). One
# row, so at most five. The statuses are the ones ``SuggestionActions.VALID_STATUSES``
# accepts; "Pending" is where a suggestion starts and is never set from the panel.
STATUS_BUTTONS = [
    ("Under Review", "under_review", discord.ButtonStyle.primary),
    ("Approved", "approved", discord.ButtonStyle.success),
    ("Implemented", "implemented", discord.ButtonStyle.success),
    ("Rejected", "rejected", discord.ButtonStyle.danger),
    ("On Hold", "on_hold", discord.ButtonStyle.secondary),
]

# How much of a suggestion's text the detail block shows (the full text is on its post).
_DETAIL_TEXT_LIMIT = 1000
_DETAIL_LINE_LIMIT = 20

EXPORT_FORMATS = [
    ("CSV", "Comma-separated values"),
    ("JSON", "JSON file"),
]


def format_suggestion_status(stats: Dict[str, Any], guild: discord.Guild) -> str:
    """Format a read-only status overview of the suggestion system as markdown text.

    The body of the View Status section (see ``build_status_items``).
    """
    channel_id = stats.get("channel_id")
    total_suggestions = stats.get("total_suggestions", 0)
    status_breakdown = stats.get("status_breakdown", {})
    category_breakdown = stats.get("category_breakdown", {})
    top_contributors = stats.get("top_contributors", [])
    total_votes = stats.get("total_votes", 0)

    if channel_id:
        channel = guild.get_channel(channel_id)
        channel_display = channel.mention if channel else f"Not found ({channel_id})"
    else:
        channel_display = NOT_SET

    sections: list[str] = [
        f"**Server:** {discord.utils.escape_markdown(guild.name)}\n"
        f"**Suggestion Channel:** {channel_display}\n"
        f"**Total Suggestions:** {total_suggestions}\n"
        f"**Total Votes Cast:** {total_votes}"
    ]

    if status_breakdown:
        counts: Dict[str, int] = {}
        for key, count in status_breakdown.items():
            # A record with no status is Pending, as everywhere else in this file.
            name = str(key).replace("_", " ").title() if key else "Pending"
            counts[name] = counts.get(name, 0) + count
        # A status this file does not know comes after the known ones.
        ordered = _STATUS_ORDER + [name for name in counts if name not in _STATUS_ORDER]
        status_lines = [f"**{name}:** {counts[name]}" for name in ordered if counts.get(name)]
        if status_lines:
            sections.append("**Status Breakdown**\n" + "\n".join(status_lines))

    if category_breakdown:
        cat_counts: Dict[str, int] = {}
        for cat, count in category_breakdown.items():
            # A record with no category is Other, as everywhere else in this file.
            cat_counts[cat or "Other"] = cat_counts.get(cat or "Other", 0) + count
        cat_lines = [f"**{cat}:** {count}" for cat, count in cat_counts.items() if count]
        if cat_lines:
            sections.append("**Category Breakdown**\n" + "\n".join(cat_lines))

    if top_contributors:
        contrib_lines = [
            f"**{discord.utils.escape_markdown(str(c['display_name']))}:** {c['count']}"
            for c in top_contributors[:5]
        ]
        sections.append("**Top Contributors**\n" + "\n".join(contrib_lines))

    return "\n\n".join(sections)


# -- Update Status ---------------------------------------------------------------


class SuggestionStatusReasonModal(SupportAwareModal):
    """The reason for a status change. The suggestion and the new status were already
    picked on the page (a dropdown and a button), so this asks for the one thing that
    has to be typed. ``callback(interaction, reason)`` gets the reason stripped; it may
    be empty when only spaces were typed, and the caller refuses that."""

    def __init__(
        self,
        callback: Callable[[discord.Interaction, str], Awaitable[None]],
        *,
        status: str,
    ):
        super().__init__(title=f"Mark as {status}"[:45])
        self._callback = callback
        self.reason_input = discord.ui.TextInput(
            label="Reason",
            style=discord.TextStyle.paragraph,
            placeholder="Explain the status change. A named author is sent this.",
            min_length=1,
            max_length=500,
            required=True,
        )
        self.add_item(self.reason_input)

    async def on_submit(self, interaction: discord.Interaction):
        # A form submit does not pass through the panel's press check: access is checked
        # here, on the submit's own member, before the status is changed.
        if not await ensure_panel_access(interaction, where="suggestion status form"):
            return
        await self._callback(interaction, (self.reason_input.value or "").strip())


def _one_line(text: str, limit: int) -> str:
    """``text`` on one line, cut to ``limit`` characters."""
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 3].rstrip() + "..."


def _suggestion_option(doc: Dict[str, Any], selected_id: Optional[str]) -> discord.SelectOption:
    suggestion_id = str(doc.get("suggestion_id") or "")
    return discord.SelectOption(
        # A template suggestion is stored as "**Title**\n\n..."; a select option shows
        # markdown as typed, so the bold marks are dropped from the label.
        label=_one_line((doc.get("text") or "").replace("**", ""), 100) or "(no text)",
        value=suggestion_id,
        description=_one_line(
            f"{doc.get('status') or 'Pending'} | {doc.get('category') or 'Other'} | {suggestion_id[:8]}",
            100,
        ),
        default=bool(selected_id) and suggestion_id == selected_id,
    )


def _posted_text(created_at: Any) -> Optional[str]:
    """A Discord date for the stored creation time (a datetime; Unix seconds also read)."""
    try:
        if isinstance(created_at, datetime):
            return f"<t:{int(created_at.timestamp())}:d>"
        if isinstance(created_at, (int, float)) and created_at > 0:
            return f"<t:{int(created_at)}:d>"
    except (OverflowError, OSError, ValueError):
        return None
    return None


def format_suggestion_detail(
    doc: Dict[str, Any], votes: Dict[str, int], post_url: Optional[str],
) -> str:
    """The detail block of the picked suggestion. An anonymous suggestion never names
    its author (none is stored for it either)."""
    suggestion_id = str(doc.get("suggestion_id") or "")
    status = doc.get("status") or "Pending"
    category = doc.get("category") or "Other"
    if doc.get("anonymous") or not doc.get("user_id"):
        author = "Anonymous"
    else:
        author = f"<@{doc['user_id']}>"

    facts = [f"**ID:** `{suggestion_id[:8]}`", f"**By:** {author}"]
    posted = _posted_text(doc.get("created_at"))
    if posted:
        facts.append(f"**Posted:** {posted}")

    lines = [
        f"**{discord.utils.escape_markdown(str(category))} - {status}**",
        " | ".join(facts),
        (
            f"**Votes:** \U0001f44d {votes.get('upvote', 0)} | \U0001f44e {votes.get('downvote', 0)}"
            f" | ❤️ {votes.get('love', 0)} | \U0001f914 {votes.get('thinking', 0)}"
        ),
    ]
    reason = doc.get("status_reason")
    if reason:
        lines.append(f"**Last reason:** {_one_line(str(reason), 300)}")
    if post_url:
        lines.append(f"[Open the post]({post_url})")

    quote = _quoted(doc.get("text") or "")
    if quote:
        lines.append(quote)
    return "\n".join(lines)


def _quoted(text: str) -> str:
    """The suggestion's text as a quote, cut to ``_DETAIL_TEXT_LIMIT`` characters and
    ``_DETAIL_LINE_LIMIT`` lines. Both caps matter: every line gains a ``> `` prefix, so
    a text of mostly line breaks would otherwise grow past the page's character limit
    (Discord then refuses the whole page)."""
    text = (text or "").strip()
    cut = len(text) > _DETAIL_TEXT_LIMIT
    if cut:
        text = text[:_DETAIL_TEXT_LIMIT].rstrip()
    rows = [row for row in text.split("\n") if row.strip()]
    if len(rows) > _DETAIL_LINE_LIMIT:
        rows = rows[:_DETAIL_LINE_LIMIT]
        cut = True
    if not rows:
        return ""
    if cut:
        rows[-1] = rows[-1].rstrip() + "..."
    return "\n".join(f"> {row}" for row in rows)


def build_update_status_items(
    *,
    suggestions: List[Dict[str, Any]],
    total: int,
    page: int,
    selected: Optional[Dict[str, Any]],
    votes: Dict[str, int],
    post_url: Optional[str],
    on_pick: Callable[[discord.Interaction, str], Awaitable[None]],
    on_page: Callable[[discord.Interaction, int], Awaitable[None]],
    on_status: Callable[[discord.Interaction, str, str], Awaitable[None]],
    nonce: str,
) -> List[discord.ui.Item]:
    """The Update Status section.

    A dropdown of this page's suggestions (newest first), Newer / Older buttons when
    the server has more than one page, and, once one is picked, its detail and one
    button per status. ``on_pick(interaction, suggestion_id)``,
    ``on_page(interaction, delta)`` and ``on_status(interaction, suggestion_id, status)``
    are the flow's handlers. ``nonce`` makes the dropdown a new component on every draw,
    so the client never keeps an old pick highlighted.
    """
    items: List[discord.ui.Item] = [discord.ui.TextDisplay(
        "**Update Status**\nPick a suggestion to see it, then press its new status."
    )]
    if not suggestions:
        items.append(discord.ui.TextDisplay("No suggestions have been submitted on this server yet."))
        return items

    selected_id = str(selected.get("suggestion_id")) if selected else None
    select = discord.ui.Select(
        placeholder="Pick a suggestion...",
        custom_id=f'{cid("suggestion", "pick", "sug_update_status")}:{nonce}',
        options=[_suggestion_option(doc, selected_id) for doc in suggestions[:PAGE_SIZE]],
    )

    async def _picked(interaction: discord.Interaction):
        await on_pick(interaction, interaction.data["values"][0])

    select.callback = _picked
    select_row = discord.ui.ActionRow()
    select_row.add_item(select)
    items.append(select_row)

    if total > PAGE_SIZE:
        first = page * PAGE_SIZE + 1
        last = min(total, page * PAGE_SIZE + len(suggestions))
        newer = discord.ui.Button(
            label="Newer", style=discord.ButtonStyle.secondary, disabled=page <= 0,
            custom_id=cid("suggestion", "newer", "sug_update_status"),
        )
        older = discord.ui.Button(
            label="Older", style=discord.ButtonStyle.secondary, disabled=last >= total,
            custom_id=cid("suggestion", "older", "sug_update_status"),
        )

        async def _newer(interaction: discord.Interaction):
            await on_page(interaction, -1)

        async def _older(interaction: discord.Interaction):
            await on_page(interaction, 1)

        newer.callback = _newer
        older.callback = _older
        page_row = discord.ui.ActionRow()
        page_row.add_item(newer)
        page_row.add_item(older)
        items.append(page_row)
        items.append(discord.ui.TextDisplay(
            f"-# Suggestions {first} to {last} of {total}, newest first"
        ))

    if selected is None:
        return items

    items.append(discord.ui.Separator())
    items.append(discord.ui.TextDisplay(format_suggestion_detail(selected, votes, post_url)))

    # Every status stays pressable, the current one included: pressing it again is how
    # an admin corrects the reason without moving the suggestion through another status
    # (which would message the author twice and spend the thread's renames).
    status_row = discord.ui.ActionRow()
    for status, slug, style in STATUS_BUTTONS:
        button = discord.ui.Button(
            label=status, style=style,
            custom_id=cid("suggestion", "status", slug),
        )

        async def _pressed(interaction: discord.Interaction, _status: str = status):
            await on_status(interaction, selected_id, _status)

        button.callback = _pressed
        status_row.add_item(button)
    items.append(status_row)
    return items


# -- Export ------------------------------------------------------------------------


def build_export_items(
    *,
    selected_format: str,
    on_format: Callable[[discord.Interaction, str], Awaitable[None]],
    on_export: Callable[[discord.Interaction], Awaitable[None]],
) -> List[discord.ui.Item]:
    """The Export section: a format dropdown and the Export button.

    ``on_format(interaction, format)`` records the pick; ``on_export(interaction)``
    sends the file. Drawn on a support-aware page, so an export that raises (see
    ``SuggestionActions.export_suggestions``) is answered with the failure notice.
    """
    format_select = discord.ui.Select(
        placeholder="Select export format...",
        custom_id=cid("editor", "select", "suggestion_export_format"),
        options=[
            discord.SelectOption(
                label=name, value=name, description=description, default=(name == selected_format),
            )
            for name, description in EXPORT_FORMATS
        ],
    )

    async def _format_picked(interaction: discord.Interaction):
        await on_format(interaction, interaction.data["values"][0])

    format_select.callback = _format_picked

    export_btn = discord.ui.Button(
        label="Export",
        style=discord.ButtonStyle.primary,
        custom_id=cid("editor", "export", "suggestion_export"),
    )
    export_btn.callback = on_export

    select_row = discord.ui.ActionRow()
    select_row.add_item(format_select)
    btn_row = discord.ui.ActionRow()
    btn_row.add_item(export_btn)

    return [
        discord.ui.TextDisplay(
            "**Export**\nPick a format, then press **Export**. The file is sent to you privately."
        ),
        select_row,
        btn_row,
    ]


# -- View Status -------------------------------------------------------------------


def build_status_items(body: str) -> List[discord.ui.Item]:
    """The View Status section: the stats text under its name."""
    return [
        discord.ui.TextDisplay("**View Status**"),
        discord.ui.TextDisplay(body or "*No data.*"),
    ]
