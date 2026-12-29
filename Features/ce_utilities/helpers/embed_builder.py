"""The embed builder's model and layout: no Discord calls, no storage.

A draft's ``data`` is a plain dict (see ``empty_data``), so it stores as it is.
This module turns it into the real ``discord.Embed`` for the live preview and
into the builder's controls, and holds every rule about what an embed may
contain. The clicks themselves are handled in ``embed_builder_flow.py``.

The builder is deliberately a classic ``discord.ui.View`` on a regular
ephemeral message and not a Components v2 ``LayoutView``: a message flagged as
Components v2 cannot carry an embed, and the point of the preview is to show
the member the REAL embed before it goes public. A classic message has five
rows of controls, which is why Fields and Color open as panels in rows three
to five instead of being on screen all the time.

Every control's custom id is ``eb:<action>:<slot>``. Nothing is held in the
view: a press is answered from the stored draft, so the buttons keep working
after a restart and on an older copy of the builder.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import discord
from storage.settings.color_rules import UNNAMED_SET

#: Custom id prefix of every builder control.
PREFIX = "eb"

# Discord's ceilings.
MAX_TITLE_LENGTH = 256
MAX_DESCRIPTION_LENGTH = 4000  # a modal text input holds no more
MAX_FOOTER_LENGTH = 2048
MAX_AUTHOR_LENGTH = 256
MAX_FIELD_NAME_LENGTH = 256
MAX_FIELD_VALUE_LENGTH = 1024
MAX_FIELDS = 25
MAX_EMBED_CHARACTERS = 6000
MAX_SELECT_OPTIONS = 25

#: Stored colour of an embed that has none (an edited embed that was posted
#: without one keeps it that way). ``None`` means "the server's default colour".
NO_COLOR = -1

#: The parts a server can hand out per tier (Embed Settings -> Feature Access),
#: beside ``basic_embed`` itself: feature key -> what the member reads.
GATED_PARTS = {
    "title_link": "Title link",
    "author_line": "Author line",
    "image_field": "Images",
    "footer_field": "Footer",
    "embed_fields": "Fields",
    "timestamp": "Timestamp",
}


@dataclass
class BuilderAccess:
    """What this member may use right now, resolved fresh on every press."""

    features: set = field(default_factory=set)
    max_length: int = MAX_DESCRIPTION_LENGTH
    default_color: Optional[int] = None
    color_sets: list = field(default_factory=list)
    free_colors: bool = False
    # Name -> value, for a TYPED name only: two colors may share a name, and this keeps one.
    # Whether a value is allowed is may_use_color's question.
    allowed_colors: dict = field(default_factory=dict)

    @property
    def allowed_values(self) -> set:
        """Every color value in the member's sets: what the pickers offer, no more (a color
        without a name is never shown)."""
        return {color["value"] for color_set in self.color_sets
                for color in color_set.get("colors", []) if color.get("name")}

    def may_use_color(self, value: int) -> bool:
        return self.free_colors or value in self.allowed_values

    def has(self, feature: str) -> bool:
        return feature in self.features

    @property
    def can_color(self) -> bool:
        return self.free_colors or bool(self.color_sets)


# -- the stored shape --------------------------------------------------------


def empty_data() -> dict:
    return {
        "title": "",
        "description": "",
        "url": "",
        "color": None,
        "author": {"name": "", "icon": "", "url": ""},
        "thumbnail": "",
        "image": "",
        "footer": {"text": "", "icon": ""},
        "fields": [],
        "timestamp_on": False,
        # Unix seconds the timestamp shows when on; None means "now".
        "timestamp_at": None,
    }


def data_from_message(message: discord.Message) -> dict:
    """The stored shape of a posted embed, losing nothing the embed carries."""
    embed = message.embeds[0] if message.embeds else discord.Embed()
    data = empty_data()
    data["title"] = embed.title or ""
    data["description"] = embed.description or ""
    data["url"] = embed.url or ""
    data["color"] = embed.color.value if embed.color is not None else NO_COLOR
    data["author"] = {
        "name": getattr(embed.author, "name", None) or "",
        "icon": getattr(embed.author, "icon_url", None) or "",
        "url": getattr(embed.author, "url", None) or "",
    }
    data["thumbnail"] = getattr(embed.thumbnail, "url", None) or ""
    data["image"] = getattr(embed.image, "url", None) or ""
    data["footer"] = {
        "text": getattr(embed.footer, "text", None) or "",
        "icon": getattr(embed.footer, "icon_url", None) or "",
    }
    data["fields"] = [
        {"name": f.name or "", "value": f.value or "", "inline": bool(f.inline)}
        for f in embed.fields
    ]
    data["timestamp_on"] = embed.timestamp is not None
    # Switching the timestamp back on restores the time the embed had, and
    # falls back to the MESSAGE's creation time when it had none - never the
    # time of the edit. The feature is "the time your embed was created", so
    # stamping an edit made a week later with today would print a creation
    # time that is not one.
    stamp = embed.timestamp or message.created_at
    data["timestamp_at"] = int(stamp.timestamp()) if stamp is not None else None
    return data


# -- rules -------------------------------------------------------------------


def total_characters(data: dict) -> int:
    """What Discord counts against an embed's 6000 character ceiling."""
    return (
        len(data.get("title") or "")
        + len(data.get("description") or "")
        + len((data.get("author") or {}).get("name") or "")
        + len((data.get("footer") or {}).get("text") or "")
        + sum(len(f.get("name") or "") + len(f.get("value") or "") for f in data.get("fields") or [])
    )


def has_content(data: dict) -> bool:
    """Whether there is anything Discord would draw. Text that is only spaces
    or line breaks counts as nothing: Discord would refuse an embed of it."""
    def written(text) -> bool:
        return bool((text or "").strip())

    return bool(
        written(data.get("title"))
        or written(data.get("description"))
        or data.get("fields")
        or data.get("image")
        or data.get("thumbnail")
        or written((data.get("author") or {}).get("name"))
        or written((data.get("footer") or {}).get("text"))
    )


def _part(data: dict, feature: str):
    """The slice of ``data`` one gated feature owns."""
    if feature == "title_link":
        return data.get("url") or ""
    if feature == "author_line":
        author = data.get("author") or {}
        return (author.get("name") or "", author.get("icon") or "")
    if feature == "image_field":
        return (data.get("thumbnail") or "", data.get("image") or "")
    if feature == "footer_field":
        footer = data.get("footer") or {}
        return (footer.get("text") or "", footer.get("icon") or "")
    if feature == "embed_fields":
        return data.get("fields") or []
    if feature == "timestamp":
        return bool(data.get("timestamp_on"))
    raise KeyError(feature)


def _restore_part(data: dict, base: dict, feature: str) -> None:
    if feature == "title_link":
        data["url"] = base.get("url") or ""
    elif feature == "author_line":
        data["author"] = copy.deepcopy(base.get("author") or {"name": "", "icon": "", "url": ""})
    elif feature == "image_field":
        data["thumbnail"] = base.get("thumbnail") or ""
        data["image"] = base.get("image") or ""
    elif feature == "footer_field":
        data["footer"] = copy.deepcopy(base.get("footer") or {"text": "", "icon": ""})
    elif feature == "embed_fields":
        data["fields"] = copy.deepcopy(base.get("fields") or [])
    elif feature == "timestamp":
        data["timestamp_on"] = bool(base.get("timestamp_on"))


def effective_data(data: dict, base: dict, access: "BuilderAccess") -> tuple[dict, list[str]]:
    """``data`` as this member may post it, and the parts that were held back.

    A part the member's roles do not include goes out as it was when the
    builder opened (nothing for a new embed, the posted embed's own for an
    edit), never as the draft has it. The preview is drawn from this too, so
    what the member sees is exactly what Post sends. This is what enforces the
    tiers when a role is taken away while a builder is open; the buttons being
    hidden is only the courtesy.
    """
    result = copy.deepcopy(data)
    held_back = []
    for feature, label in GATED_PARTS.items():
        if feature in access.features:
            continue
        if _part(data, feature) != _part(base, feature):
            _restore_part(result, base, feature)
            held_back.append(label)

    # Colours are strict the same way: a colour the member picked must still be
    # one of theirs (any colour when the server opened colours up).
    color = data.get("color")
    if color not in (None, NO_COLOR) and color != base.get("color"):
        if not access.may_use_color(color):
            result["color"] = base.get("color")
            held_back.append("Color")
    return result, held_back


def description_problem(data: dict, base: dict, max_length: int) -> Optional[str]:
    """Why a CHANGED description is too long for this member, or None.

    A description left as it was is never refused, so an admin's longer embed
    can still have its footer or colour changed by someone with a lower limit.
    """
    description = data.get("description") or ""
    if description != (base.get("description") or "") and len(description) > max_length:
        return (
            f"Your description is {len(description)} characters and your roles allow "
            f"{max_length}. Shorten it under **Text**."
        )
    return None


def length_problem(data: dict) -> Optional[str]:
    """Which single text is over Discord's ceiling for it, or None.

    The form boxes carry the same limits, but a box limit is the client's
    promise; this is the check on the way in.
    """
    checks = [
        ("The title", data.get("title"), MAX_TITLE_LENGTH),
        ("The author name", (data.get("author") or {}).get("name"), MAX_AUTHOR_LENGTH),
        ("The footer text", (data.get("footer") or {}).get("text"), MAX_FOOTER_LENGTH),
    ]
    for f in data.get("fields") or []:
        checks.append(("A field title", f.get("name"), MAX_FIELD_NAME_LENGTH))
        checks.append(("A field text", f.get("value"), MAX_FIELD_VALUE_LENGTH))
    for what, text, limit in checks:
        if len(text or "") > limit:
            return f"{what} is limited to {limit} characters."
    if len(data.get("fields") or []) > MAX_FIELDS:
        return f"An embed holds {MAX_FIELDS} fields at most."
    return None


def post_problem(data: dict) -> Optional[str]:
    """Why this embed cannot be sent, in the member's words, or None."""
    if not has_content(data):
        return "There is nothing to post yet. Add a title, a description, a field or an image first."
    total = total_characters(data)
    if total > MAX_EMBED_CHARACTERS:
        return (
            f"This embed holds {total} characters and Discord allows {MAX_EMBED_CHARACTERS} "
            "in one embed. Shorten the text or remove a field."
        )
    return None


# -- the real embed ----------------------------------------------------------


def build_embed(data: dict, default_color: Optional[int], *,
                now: Optional[datetime] = None) -> Optional[discord.Embed]:
    """The embed this data describes, or None when there is nothing to draw."""
    if not has_content(data):
        return None

    color = data.get("color")
    if color == NO_COLOR:
        embed_color = None
    elif color is None:
        # No colour chosen: the server default, or black as it always was.
        embed_color = default_color if default_color is not None else 0x000000
    else:
        embed_color = color

    embed = discord.Embed(
        title=data.get("title") or None,
        description=data.get("description") or None,
        url=(data.get("url") or None) if data.get("title") else None,
        color=embed_color,
    )

    author = data.get("author") or {}
    if author.get("name"):
        embed.set_author(
            name=author["name"],
            url=author.get("url") or None,
            icon_url=author.get("icon") or None,
        )
    if data.get("thumbnail"):
        embed.set_thumbnail(url=data["thumbnail"])
    if data.get("image"):
        embed.set_image(url=data["image"])
    footer = data.get("footer") or {}
    if footer.get("text"):
        embed.set_footer(text=footer["text"], icon_url=footer.get("icon") or None)
    for f in (data.get("fields") or [])[:MAX_FIELDS]:
        embed.add_field(name=f.get("name") or "\u200b", value=f.get("value") or "\u200b",
                        inline=bool(f.get("inline")))

    if data.get("timestamp_on"):
        # The native property, not ``<t:...>`` markdown: that renders in a
        # description but is NOT parsed inside a footer, so the small localized
        # time Discord draws beside the footer is only reachable this way.
        stamp = data.get("timestamp_at")
        embed.timestamp = (
            datetime.fromtimestamp(stamp, tz=timezone.utc) if stamp is not None
            else (now or datetime.now(tz=timezone.utc))
        )
    return embed


# -- the builder message -----------------------------------------------------


def custom_id(action: str, slot: str) -> str:
    return f"{PREFIX}:{action}:{slot}"


def parse_custom_id(raw: str) -> Optional[tuple[str, str]]:
    """``(action, slot)`` of a builder control, or None for anything else."""
    parts = (raw or "").split(":")
    if len(parts) != 3 or parts[0] != PREFIX or not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2]


def is_edit(draft: dict) -> bool:
    return draft.get("slot") != "new"


#: What the button says while there is nowhere to post, and with it the notice's cue.
PICK_CHANNEL_LABEL = "Pick a channel"
NO_CHANNELS_TEXT = "There is no channel here you can post in right now."


@dataclass(frozen=True)
class TargetChannel:
    """Where a new message will be posted, as the builder shows it (``None`` instead of
    this: an edit, which has no channel to pick).

    ``name`` / ``mention``: the channel, empty ``name`` when it cannot be posted in, with
    ``problem`` saying why. ``here``: it is the channel the builder is open in.
    ``choices``: ``(id, name, category)`` of every channel this person may post in, read
    only while the picker is open. ``mentions``: the pings the bot cannot make there."""

    channel_id: Optional[str] = None
    name: str = ""
    mention: str = ""
    here: bool = True
    problem: Optional[str] = None
    choices: tuple = ()
    mentions: tuple = ()


def picking_channel(draft: dict, target: Optional[TargetChannel]) -> bool:
    """Whether the channel picker is open (never on an edit)."""
    return target is not None and (draft.get("ui") or {}).get("panel") == "channel"


def channel_label(target: TargetChannel) -> str:
    """The Channel button's label, at most Discord's 80 characters."""
    return _clip(f"Channel: #{target.name}", 80) if target.name else PICK_CHANNEL_LABEL


def channel_page(draft: dict, target: TargetChannel) -> tuple[int, int]:
    """``(page, pages)`` of the channel picker, 0-based. Until a page is turned it is the
    one holding the picked channel; a page that is gone is the last one."""
    pages = max(1, -(-len(target.choices) // MAX_SELECT_OPTIONS))
    page = (draft.get("ui") or {}).get("chpage")
    if not isinstance(page, int):
        ids = [choice[0] for choice in target.choices]
        page = ids.index(target.channel_id) // MAX_SELECT_OPTIONS if target.channel_id in ids else 0
    return min(max(page, 0), pages - 1), pages


def channel_options(draft: dict, target: TargetChannel) -> list[discord.SelectOption]:
    """The channels on the page being shown (at most 25)."""
    page, _pages = channel_page(draft, target)
    start = page * MAX_SELECT_OPTIONS
    return [
        discord.SelectOption(
            label=_clip(f"#{name}", 100), value=str(channel_id),
            description=_clip(category, 100) or None,
            default=str(channel_id) == target.channel_id,
        )
        for channel_id, name, category in target.choices[start:start + MAX_SELECT_OPTIONS]
    ]


def _add_channel_panel(view: discord.ui.View, draft: dict, target: TargetChannel) -> None:
    slot = draft["slot"]
    options = channel_options(draft, target)
    if not options:
        return
    page, pages = channel_page(draft, target)
    view.add_item(discord.ui.Select(
        custom_id=custom_id("chsel", slot),
        placeholder="Pick the channel to post in"
        + (f" (page {page + 1} of {pages})" if pages > 1 else ""),
        min_values=1, max_values=1, row=2, options=options,
    ))
    if pages > 1:
        view.add_item(_button("chprev", slot, "Previous channels", 3, disabled=page == 0))
        view.add_item(_button("chnext", slot, "More channels", 3, disabled=page == pages - 1))


def _button(action: str, slot: str, label: str, row: int, *,
            style: discord.ButtonStyle = discord.ButtonStyle.secondary,
            disabled: bool = False) -> discord.ui.Button:
    return discord.ui.Button(
        label=label, style=style, custom_id=custom_id(action, slot), row=row, disabled=disabled
    )


def _clip(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def build_view(draft: dict, access: BuilderAccess,
               target: Optional[TargetChannel] = None) -> discord.ui.View:
    """The builder's controls for this draft and this member. ``target`` (a new embed's
    channel) adds the Channel button and its picker."""
    slot = draft["slot"]
    data = draft["data"]
    ui = draft.get("ui") or {}
    panel = ui.get("panel")
    # The buttons answer from the stored draft through the raw dispatcher, so
    # this view carries no callbacks and nothing is lost when it times out.
    view = discord.ui.View(timeout=600)

    # Row 0: the parts that open a form.
    view.add_item(_button("text", slot, "Text", 0, style=discord.ButtonStyle.primary))
    if access.has("author_line"):
        view.add_item(_button("author", slot, "Author", 0))
    if access.has("image_field"):
        view.add_item(_button("images", slot, "Images", 0))
    if access.has("footer_field"):
        view.add_item(_button("footer", slot, "Footer", 0))
    if access.has("timestamp"):
        on = bool(data.get("timestamp_on"))
        view.add_item(_button(
            "ts", slot, "Timestamp: On" if on else "Timestamp: Off", 0,
            style=discord.ButtonStyle.primary if on else discord.ButtonStyle.secondary,
        ))

    # Row 1: the two panels, then what ends the builder.
    if access.has("embed_fields"):
        count = len(data.get("fields") or [])
        view.add_item(_button(
            "fields", slot, f"Fields ({count})" if count else "Fields", 1,
            style=discord.ButtonStyle.primary if panel == "fields" else discord.ButtonStyle.secondary,
        ))
    if access.can_color:
        view.add_item(_button(
            "color", slot, "Color", 1,
            style=discord.ButtonStyle.primary if panel == "color" else discord.ButtonStyle.secondary,
        ))
    view.add_item(_button(
        "post", slot, "Save changes" if is_edit(draft) else "Post", 1,
        style=discord.ButtonStyle.success,
    ))
    view.add_item(_button("reset", slot, "Start over", 1))
    view.add_item(_button("close", slot, "Discard", 1, style=discord.ButtonStyle.danger))

    if panel == "fields" and access.has("embed_fields"):
        _add_fields_panel(view, draft)
    elif panel == "color" and access.can_color:
        _add_color_panel(view, draft, access)
    elif picking_channel(draft, target):
        _add_channel_panel(view, draft, target)
    if target is not None:
        # The last row: the one every panel leaves room on (rows 0 and 1 can be full).
        view.add_item(_button(
            "chan", slot, channel_label(target), 4,
            style=discord.ButtonStyle.primary if picking_channel(draft, target) or not target.name
            else discord.ButtonStyle.secondary,
        ))
    return view


def selected_field(draft: dict) -> Optional[int]:
    """Index of the field picked in the Fields panel, if it still exists."""
    index = (draft.get("ui") or {}).get("field")
    fields = draft["data"].get("fields") or []
    if isinstance(index, int) and 0 <= index < len(fields):
        return index
    return None


def _add_fields_panel(view: discord.ui.View, draft: dict) -> None:
    slot = draft["slot"]
    fields = (draft["data"].get("fields") or [])[:MAX_FIELDS]
    chosen = selected_field(draft)

    if fields:
        view.add_item(discord.ui.Select(
            custom_id=custom_id("fsel", slot),
            placeholder="Pick a field to change, move or remove",
            min_values=1, max_values=1, row=2,
            options=[
                discord.SelectOption(
                    label=_clip(f"{i + 1}. {f.get('name') or 'Untitled'}", 100),
                    value=str(i),
                    description=_clip(f.get("value") or "", 100) or None,
                    default=(i == chosen),
                )
                for i, f in enumerate(fields)
            ],
        ))

    none = chosen is None
    inline = (not none) and bool(fields[chosen].get("inline"))
    view.add_item(_button("fadd", slot, "Add field", 3, style=discord.ButtonStyle.primary,
                          disabled=len(fields) >= MAX_FIELDS))
    view.add_item(_button("fedit", slot, "Edit field", 3, disabled=none))
    view.add_item(_button("finl", slot, "Side by side: On" if inline else "Side by side: Off", 3,
                          disabled=none))
    view.add_item(_button("fup", slot, "Move up", 3, disabled=none or chosen == 0))
    view.add_item(_button("fdel", slot, "Remove field", 3, style=discord.ButtonStyle.danger,
                          disabled=none))


def selected_color_set(draft: dict, access: BuilderAccess) -> Optional[int]:
    index = (draft.get("ui") or {}).get("cset")
    sets = access.color_sets[:MAX_SELECT_OPTIONS]
    if isinstance(index, int) and 0 <= index < len(sets):
        return index
    return None


def _add_color_panel(view: discord.ui.View, draft: dict, access: BuilderAccess) -> None:
    slot = draft["slot"]
    sets = access.color_sets[:MAX_SELECT_OPTIONS]
    chosen = selected_color_set(draft, access)
    current = draft["data"].get("color")

    if sets:
        view.add_item(discord.ui.Select(
            custom_id=custom_id("cset", slot),
            placeholder="Choose a color set",
            min_values=1, max_values=1, row=2,
            options=[
                discord.SelectOption(
                    label=(cs.get("name") or UNNAMED_SET)[:100],
                    value=str(i),
                    description=f"{len(cs.get('colors', []))} colors"[:100],
                    default=(i == chosen),
                )
                for i, cs in enumerate(sets)
            ],
        ))
        if chosen is not None:
            colors = [c for c in sets[chosen].get("colors", []) if c.get("name")]
            if colors:
                view.add_item(discord.ui.Select(
                    custom_id=custom_id("cpick", slot),
                    placeholder=f"Choose a color from {sets[chosen].get('name', 'this set')}"[:150],
                    min_values=1, max_values=1, row=3,
                    options=[
                        discord.SelectOption(
                            label=str(c["name"])[:100],
                            value=str(c["value"]),
                            description=f"#{int(c['value']):06X}",
                            default=(int(c["value"]) == current),
                        )
                        for c in colors[:MAX_SELECT_OPTIONS]
                    ],
                ))

    if access.free_colors:
        view.add_item(_button("chex", slot, "Type a color", 4, style=discord.ButtonStyle.primary))
    view.add_item(_button("cdef", slot, "Use the server's color", 4, disabled=current is None))


EXPIRED_TEXT = (
    "This builder is no longer open. Run `/embed create` to start a new embed, "
    "or `/embed edit` to change one you posted."
)


def post_to(target: Optional[TargetChannel]) -> str:
    """Where Post sends it, for the help line."""
    if target is None or target.here or not target.name:
        return "this channel"
    return target.mention


def target_lines(draft: dict, target: Optional[TargetChannel], notice: Optional[str]) -> list[str]:
    """What the builder says about the channel: why it cannot be posted in (unless the
    notice already says exactly that), and an open picker with nothing to pick."""
    lines = []
    if target is not None and target.problem and target.problem != notice:
        lines.append(f"**This cannot be posted yet.** {target.problem}")
    if picking_channel(draft, target) and not target.choices:
        lines.append(NO_CHANNELS_TEXT)
    return lines


def header_text(draft: dict, *, held_back: list[str], empty: bool, notice: Optional[str],
                target: Optional[TargetChannel] = None) -> str:
    """The text above the preview."""
    if is_edit(draft):
        lines = [
            "**Editing your embed**",
            "This is how it will look. Change it with the buttons, then press **Save changes**.",
            "-# Lost this message? Run `/embed edit` on the same embed and it reopens "
            "with everything you changed.",
        ]
    else:
        lines = [
            "**Embed builder**",
            "This is how your embed will look. Change it with the buttons, then press "
            f"**Post** to send it to {post_to(target)}.",
            "-# Lost this message? Run `/embed create` again and it reopens with "
            "everything you entered.",
        ]
    lines += target_lines(draft, target, notice)
    if empty:
        lines.append("Nothing to show yet. Start with **Text**.")
    if held_back:
        lines.append(
            "Your roles no longer include: " + ", ".join(held_back)
            + ". Those parts are left as they were."
        )
    text = "\n".join(lines)
    if notice:
        text += f"\n\n{notice}"
    return text


def render(draft: dict, access: BuilderAccess, *, notice: Optional[str] = None,
           now: Optional[datetime] = None, target: Optional[TargetChannel] = None) -> dict:
    """``content`` / ``embeds`` / ``view`` of the builder message for this draft.
    ``target``: where a new embed will be posted (None on an edit)."""
    shown, held_back = effective_data(draft["data"], draft.get("base") or empty_data(), access)
    embed = build_embed(shown, access.default_color, now=now)
    return {
        "content": header_text(draft, held_back=held_back, empty=embed is None, notice=notice,
                               target=target),
        "embeds": [embed] if embed is not None else [],
        "view": build_view(draft, access, target),
    }


__all__ = [
    "BuilderAccess", "EXPIRED_TEXT", "GATED_PARTS", "MAX_SELECT_OPTIONS", "NO_CHANNELS_TEXT",
    "NO_COLOR", "PICK_CHANNEL_LABEL", "PREFIX", "TargetChannel",
    "build_embed", "build_view", "channel_label", "channel_options", "channel_page",
    "custom_id", "data_from_message", "description_problem", "picking_channel", "post_to",
    "target_lines",
    "effective_data",
    "empty_data", "has_content", "header_text", "is_edit", "length_problem",
    "parse_custom_id", "post_problem",
    "render", "selected_color_set", "selected_field", "total_characters",
]
