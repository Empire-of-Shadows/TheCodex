"""The Components message builder's model and layout: no Discord calls, no storage.

The second kind of thing ``/embed create`` can build: a Components v2 message
made of text, dividers and containers. Its draft uses the same store and the
same ``eb:<action>:<slot>`` custom ids as the embed builder; its ``data`` is

    {"kind": "components", "next": <counter>, "blocks": [<block>, ...]}

    {"id", "type": "text", "text", "thumb": url | absent}
    {"id", "type": "divider", "line": bool, "large": bool}
    {"id", "type": "gallery", "images": [url, ...]}
    {"id", "type": "container", "color": int | None, "blocks": [text / divider / gallery]}

A text piece with a ``thumb`` is sent as a Section (the text plus a Thumbnail
beside it), which costs three components instead of one; a gallery costs one
however many pictures it holds.

A Components v2 message cannot carry plain content or an embed, so the builder
IS a Components v2 message: a header, the member's message as the live preview
between two dividers, then the controls. Discord gives one message 40
components (nested ones counted) and 4000 characters over all its text, and
the builder's own header and controls come out of both. That is where
``MAX_PIECES`` and ``MAX_MEMBER_TEXT`` come from: what fits in the builder is
what can be built, so the preview is always the whole message.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from typing import Iterator, Optional

import discord
from discord import ui

from Features.ce_utilities.helpers.embed_builder import (
    BuilderAccess,
    MAX_SELECT_OPTIONS,
    TargetChannel,
    channel_label,
    channel_options,
    channel_page,
    custom_id,
    is_edit,
    picking_channel,
    post_to,
    target_lines,
)
from storage.permissions.mentions import (
    MentionDecision,
    MentionRights,
    decide_mentions,
    mentions_in,
)
from storage.settings.color_rules import UNNAMED_SET

KIND = "components"

# Discord's ceilings for one Components v2 message.
MAX_MESSAGE_COMPONENTS = 40
MAX_MESSAGE_TEXT = 4000

#: Components the builder itself needs at its fullest: header, two dividers
#: around the preview, the add row (row + 4), the piece menu (row + menu), the
#: row for the picked piece (row + 5) and the ending row (row + 3). The Color
#: panel swaps the menu and the picked row for groups of the same size.
#:
#: The Channel button of a new message (2026-12-29) is one more. It does not make room for
#: a piece less, which would strand messages already built: only a message of MAX_PIECES
#: pieces with every other row at its fullest is one over, and there ``render_components``
#: leaves out Add container, which cannot be pressed with no room left anyway.
BUILDER_COMPONENTS = 20
#: Characters kept back for the header, a notice, the line about mentions that will
#: not notify anyone and the "empty" markers.
BUILDER_TEXT = 800
NOTICE_LIMIT = 300
QUIET_MENTIONS_LIMIT = 200
QUIET_MENTIONS_LEAD = "These mentions will show but not notify anyone: "
#: The same for pings the member may make and the bot cannot (owner ruling 2026-12-29).
BOT_MENTIONS_LEAD = "I need Mention Everyone in that channel to notify these, so for now they only show: "

#: Pieces a member's message may hold (a container counts itself and each
#: piece in it), and the characters all its text may total.
MAX_PIECES = MAX_MESSAGE_COMPONENTS - BUILDER_COMPONENTS
MAX_MEMBER_TEXT = MAX_MESSAGE_TEXT - BUILDER_TEXT

EMPTY_CONTAINER_MARK = "*Empty container*"
#: Why Add container is greyed out with one piece of room left.
CONTAINER_ROOM_HINT = "-# A container takes 2 pieces, so it needs 2 free."
#: The piece menu's first entry: nothing picked, so a new piece goes to the
#: end of the message, outside every container.
END_VALUE = "_end"
MAX_GALLERY_IMAGES = 10
#: Longest image link a piece holds: ten of them, one per line, still fit the
#: gallery form's box (4000), or Discord would refuse to open the form.
MAX_IMAGE_LINK = 390

#: Feature keys (Embed Settings -> Feature Access) -> what the member reads.
COMPONENT_GATES = {
    "component_containers": "Containers",
    "component_dividers": "Dividers",
    "component_images": "Images",
}


def is_components(data: Optional[dict]) -> bool:
    return bool(data) and data.get("kind") == KIND


def empty_components_data() -> dict:
    return {"kind": KIND, "next": 1, "blocks": []}


# -- reading the tree ---------------------------------------------------------


def walk(data: dict) -> Iterator[tuple[dict, list, int, Optional[dict]]]:
    """Every block in reading order: ``(block, siblings, index, container)``."""
    for i, block in enumerate(data.get("blocks") or []):
        yield block, data["blocks"], i, None
        if block.get("type") == "container":
            for j, child in enumerate(block.get("blocks") or []):
                yield child, block["blocks"], j, block


def find(data: dict, block_id) -> Optional[tuple[dict, list, int, Optional[dict]]]:
    for found in walk(data):
        if found[0].get("id") == block_id:
            return found
    return None


def block_cost(block: dict) -> int:
    """Components one piece costs. A text with a picture beside it is three
    (section, text, thumbnail). An empty container still costs two: the preview
    has to put a marker inside it, because Discord draws no empty one."""
    kind = block.get("type")
    if kind == "container":
        return 1 + max(1, sum(block_cost(child) for child in block.get("blocks") or []))
    if kind == "text" and block.get("thumb"):
        return 3
    return 1


def piece_count(data: dict) -> int:
    """Components this message costs, the number ``MAX_PIECES`` limits."""
    return sum(block_cost(block) for block in data.get("blocks") or [])


def text_total(data: dict) -> int:
    return sum(len(b.get("text") or "") for b, *_ in walk(data) if b.get("type") == "text")


def text_limit(access: BuilderAccess) -> int:
    """Characters this member's message may total: their tier's limit, capped
    by what fits beside the builder's own text."""
    return max(1, min(access.max_length, MAX_MEMBER_TEXT))


def new_block(data: dict, kind: str, **fields) -> dict:
    """A block with an id no other block of this draft has had."""
    number = int(data.get("next") or 1)
    data["next"] = number + 1
    block = {"id": f"n{number}", "type": kind, **fields}
    if kind == "container":
        block.setdefault("color", None)
        block.setdefault("blocks", [])
    if kind == "gallery":
        block.setdefault("images", [])
    return block


def insert_block(data: dict, block: dict, selected_id) -> None:
    """Put ``block`` where the member is working.

    Into the picked container (or the container the picked piece is in), right
    after the picked piece; otherwise after the picked top-level piece, or at
    the end. A container never goes inside another: Discord has one level.
    """
    found = find(data, selected_id) if selected_id else None
    if found is None:
        data["blocks"].append(block)
        return
    picked, siblings, index, container = found
    if block["type"] == "container":
        top = data["blocks"]
        anchor = container if container is not None else picked
        top.insert(top.index(anchor) + 1, block)
    elif picked.get("type") == "container":
        picked["blocks"].append(block)
    else:
        siblings.insert(index + 1, block)


def move_block(data: dict, block_id, step: int) -> bool:
    """Move a piece one place up (``step`` -1) or down (+1) in reading order.

    Inside a container a piece swaps with its neighbour, and at the
    container's edge it steps OUT, to just before or after the container. At
    the top level a text, divider or gallery steps INTO a container it meets
    (at the near end) instead of jumping over it, so every piece can reach
    every place. A container itself swaps with its top-level neighbour.
    False when the piece is already first or last, or is not there.
    """
    found = find(data, block_id)
    if found is None:
        return False
    block, siblings, index, container = found
    target = index + step
    if container is not None:
        if 0 <= target < len(siblings):
            siblings[index], siblings[target] = siblings[target], siblings[index]
            return True
        top = data["blocks"]
        del siblings[index]
        top.insert(top.index(container) + (1 if step > 0 else 0), block)
        return True
    if not 0 <= target < len(siblings):
        return False
    neighbour = siblings[target]
    if block.get("type") != "container" and neighbour.get("type") == "container":
        del siblings[index]
        inside = neighbour.setdefault("blocks", [])
        inside.insert(0 if step > 0 else len(inside), block)
        return True
    siblings[index], siblings[target] = siblings[target], siblings[index]
    return True


def can_move(data: dict, block_id, step: int) -> bool:
    """Whether ``move_block`` would move the piece (it changes nothing here)."""
    return move_block(copy.deepcopy(data), block_id, step)


# -- loading a posted message --------------------------------------------------


def _holdable_link(url: str) -> bool:
    return url.startswith("https://") and len(url) <= MAX_IMAGE_LINK


def _block_from_component(component, counter: list) -> Optional[dict]:
    kind = type(component).__name__
    counter[0] += 1
    block_id = f"b{counter[0]}"
    if kind == "TextDisplay":
        return {"id": block_id, "type": "text", "text": component.content or ""}
    if kind == "SeparatorComponent":
        return {
            "id": block_id, "type": "divider",
            "line": bool(component.visible),
            "large": component.spacing == discord.SeparatorSpacing.large,
        }
    if kind == "MediaGalleryComponent":
        # A description or a spoiler on a picture is something the builder
        # cannot hold, so such a gallery is not one it can rebuild.
        images = []
        for picture in component.items:
            url = getattr(picture.media, "url", "") or ""
            if picture.spoiler or picture.description or not _holdable_link(url):
                return None
            images.append(url)
        if not 1 <= len(images) <= MAX_GALLERY_IMAGES:
            return None
        return {"id": block_id, "type": "gallery", "images": images}
    if kind == "SectionComponent":
        accessory = component.accessory
        children = list(component.children)
        if type(accessory).__name__ != "ThumbnailComponent" or len(children) != 1 \
                or type(children[0]).__name__ != "TextDisplay":
            return None
        url = getattr(accessory.media, "url", "") or ""
        if accessory.spoiler or accessory.description or not _holdable_link(url):
            return None
        return {"id": block_id, "type": "text", "text": children[0].content or "", "thumb": url}
    return None


def data_from_components_message(message: discord.Message) -> Optional[dict]:
    """The stored shape of a posted Components message, or None when it holds
    anything the builder cannot rebuild (buttons, files, a spoiler, a picture
    with a description): saving such a message from here would silently drop
    that part.
    """
    counter = [0]
    blocks = []
    for component in message.components:
        if type(component).__name__ == "Container":
            if getattr(component, "spoiler", False):
                return None
            counter[0] += 1
            colour = getattr(component, "accent_colour", None)
            container = {
                "id": f"b{counter[0]}", "type": "container",
                "color": colour.value if colour is not None else None,
                "blocks": [],
            }
            for child in component.children:
                block = _block_from_component(child, counter)
                if block is None:
                    return None
                container["blocks"].append(block)
            blocks.append(container)
            continue
        block = _block_from_component(component, counter)
        if block is None:
            return None
        blocks.append(block)
    if not blocks:
        return None
    return {"kind": KIND, "next": 1, "blocks": blocks}


# -- rules ---------------------------------------------------------------------


def effective_components(data: dict, base: dict, access: BuilderAccess) -> tuple[dict, list[str]]:
    """``data`` as this member may post it, and what was held back.

    The same promise as the embed builder's ``effective_data``: the preview and
    Post both use this, so the tiers hold even when a role is taken away while
    a builder is open. A divider or a gallery the member's roles do not include
    is left out, a picture beside a text is taken off, and a container is
    opened up with its pieces kept. Pieces the message already
    had when the builder opened (same id in ``base``) stay as they are. A
    container color has to be one of the member's, or the one it already had.
    """
    base_blocks = {b.get("id"): b for b, *_ in walk(base or {})}
    held_back: list[str] = []

    def note(label: str) -> None:
        if label not in held_back:
            held_back.append(label)

    def keep_divider(block: dict) -> bool:
        if access.has("component_dividers") or block.get("id") in base_blocks:
            return True
        note(COMPONENT_GATES["component_dividers"])
        return False

    def keep_leaf(block: dict) -> bool:
        """Whether a piece stays; a picture the roles do not include is put
        back to what the posted message had (none for a new piece)."""
        kind = block.get("type")
        if kind == "divider":
            return keep_divider(block)
        if access.has("component_images"):
            return True
        was = base_blocks.get(block.get("id")) or {}
        if kind == "gallery":
            if was.get("type") == "gallery":
                if block.get("images") != was.get("images"):
                    block["images"] = list(was.get("images") or [])
                    note(COMPONENT_GATES["component_images"])
                return True
            note(COMPONENT_GATES["component_images"])
            return False
        if kind == "text" and (block.get("thumb") or None) != (was.get("thumb") or None):
            if was.get("thumb"):
                block["thumb"] = was["thumb"]
            else:
                block.pop("thumb", None)
            note(COMPONENT_GATES["component_images"])
        return True

    result = copy.deepcopy(data)
    top: list = []
    for block in result.get("blocks") or []:
        kind = block.get("type")
        if kind != "container":
            if keep_leaf(block):
                top.append(block)
        else:
            children = [c for c in block.get("blocks") or [] if keep_leaf(c)]
            if not access.has("component_containers") and block.get("id") not in base_blocks:
                note(COMPONENT_GATES["component_containers"])
                top.extend(children)
                continue
            block["blocks"] = children
            color = block.get("color")
            was = (base_blocks.get(block.get("id")) or {}).get("color")
            if color is not None and color != was:
                if not access.may_use_color(color):
                    block["color"] = was
                    note("Color")
            top.append(block)
    result["blocks"] = top
    return result, held_back


def components_problem(data: dict, base: dict, access: BuilderAccess) -> Optional[str]:
    """Why this message cannot be sent, in the member's words, or None."""
    blocks = data.get("blocks") or []
    if not any(
        (b.get("type") == "text" and (b.get("text") or "").strip())
        or (b.get("type") == "gallery" and b.get("images"))
        for b, *_ in walk(data)
    ):
        return "There is nothing to post yet. Add some text or images first."
    for block in blocks:
        if block.get("type") == "container" and not block.get("blocks"):
            return "One of your containers is empty. Add something inside it or remove it."
    pieces = piece_count(data)
    if pieces > MAX_PIECES:
        return f"This message has {pieces} pieces and the builder holds {MAX_PIECES}. Remove some."
    total = text_total(data)
    if total > MAX_MEMBER_TEXT:
        return (
            f"This message holds {total} characters and {MAX_MEMBER_TEXT} fit. Shorten the text."
        )
    # The tier limit is only asked of text that changed, so an admin's longer
    # message can still have a divider moved by someone with a lower limit.
    limit = text_limit(access)
    if total > limit and _texts(data) != _texts(base or {}):
        return (
            f"Your text adds up to {total} characters and your roles allow {limit}. "
            "Shorten it."
        )
    return None


def _texts(data: dict) -> list:
    return [b.get("text") or "" for b, *_ in walk(data) if b.get("type") == "text"]


# -- mentions ------------------------------------------------------------------


def posted_mentions(data: dict, rights: MentionRights) -> MentionDecision:
    """Who the message ``data`` may notify. ``data`` is the message as it goes out
    (``effective_components``); every text piece counts, inside containers too."""
    return decide_mentions(_texts(data), rights)


def allowed_wide_mentions(data: dict, decision: MentionDecision) -> tuple[str, ...]:
    """The mentions of ``data`` the decision lets through that Discord also asks the BOT
    a permission for: @everyone, @here and roles, as they are written."""
    roles = {f"<@&{role_id}>" for role_id in decision.role_ids}
    return tuple(
        m for m in mentions_in(_texts(data))
        if m in roles or (decision.everyone and m.startswith("@"))
    )


def quiet_mentions_text(quiet, lead: str = QUIET_MENTIONS_LEAD) -> Optional[str]:
    """The builder's line naming the mentions that will not notify anyone, at most
    ``QUIET_MENTIONS_LIMIT`` characters, or None when there are none."""
    names = [f"`{m}`" if m.startswith("@") else m for m in quiet]
    for shown in range(len(names), 0, -1):
        left = len(names) - shown
        line = lead + ", ".join(names[:shown]) + (f" and {left} more." if left else ".")
        if len(line) <= QUIET_MENTIONS_LIMIT:
            return line
    return None


# -- drawing -------------------------------------------------------------------


def _draw_block(block: dict, *, preview: bool):
    kind = block.get("type")
    if kind == "text":
        text = ui.TextDisplay(block.get("text") or "-")
        if block.get("thumb"):
            return ui.Section(text, accessory=ui.Thumbnail(block["thumb"]))
        return text
    if kind == "gallery":
        return ui.MediaGallery(*(
            discord.MediaGalleryItem(url)
            for url in (block.get("images") or [])[:MAX_GALLERY_IMAGES]
        ))
    if kind == "divider":
        return ui.Separator(
            visible=bool(block.get("line", True)),
            spacing=discord.SeparatorSpacing.large if block.get("large")
            else discord.SeparatorSpacing.small,
        )
    children = [_draw_block(child, preview=preview) for child in block.get("blocks") or []]
    if not children and preview:
        children = [ui.TextDisplay(EMPTY_CONTAINER_MARK)]
    return ui.Container(*children, accent_colour=block.get("color"))


def build_posted_view(data: dict) -> ui.LayoutView:
    """The member's message as it is sent: their pieces and nothing else."""
    view = ui.LayoutView(timeout=None)
    for block in data.get("blocks") or []:
        view.add_item(_draw_block(block, preview=False))
    return view


def text_view(text: str) -> ui.LayoutView:
    """A Components v2 message that only says ``text`` (a closed builder)."""
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.TextDisplay(text[:MAX_MESSAGE_TEXT]))
    return view


def _clip(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _button(action: str, slot: str, label: str, *,
            style: discord.ButtonStyle = discord.ButtonStyle.secondary,
            disabled: bool = False) -> ui.Button:
    return ui.Button(label=label, style=style, custom_id=custom_id(action, slot), disabled=disabled)


def selected_block(draft: dict) -> Optional[tuple[dict, list, int, Optional[dict]]]:
    """The piece picked in the menu, if it still exists."""
    return find(draft["data"], (draft.get("ui") or {}).get("block"))


def _option_label(number: str, block: dict) -> str:
    kind = block.get("type")
    if kind == "text":
        label = "Text with picture" if block.get("thumb") else "Text"
        return _clip(f"{number} {label}: {block.get('text') or ''}", 100)
    if kind == "gallery":
        count = len(block.get("images") or [])
        return f"{number} Images ({count})"
    if kind == "divider":
        return f"{number} Divider" + ("" if block.get("line", True) else " (space only)")
    return f"{number} Container ({len(block.get('blocks') or [])} inside)"


def _piece_menu(draft: dict) -> Optional[ui.ActionRow]:
    data = draft["data"]
    chosen = (draft.get("ui") or {}).get("block")
    options = []
    top = 0
    for block, _siblings, index, container in walk(data):
        if container is None:
            top += 1
            number = f"{top}."
        else:
            number = f"{top}.{index + 1}"
        options.append(discord.SelectOption(
            label=_option_label(number, block), value=str(block.get("id")),
            default=block.get("id") == chosen,
        ))
    if not options:
        return None
    # Picking this lets go of the picked piece: the way out of a container.
    options.insert(0, discord.SelectOption(
        label="End of message", value=END_VALUE,
        description="Nothing picked: new pieces go to the end, outside any container",
        default=selected_block(draft) is None,
    ))
    return ui.ActionRow(ui.Select(
        custom_id=custom_id("bsel", draft["slot"]),
        placeholder="Pick a piece to change, move or remove",
        min_values=1, max_values=1, options=options[:MAX_SELECT_OPTIONS],
    ))


def _add_row(draft: dict, access: BuilderAccess, *, containers: bool = True) -> ui.ActionRow:
    slot = draft["slot"]
    data = draft["data"]
    room = MAX_PIECES - piece_count(data)
    found = selected_block(draft)
    # Adding inside an empty container fills the slot its marker held.
    into_empty = (
        found is not None and found[0].get("type") == "container" and not found[0].get("blocks")
    )
    no_room = room < 1 and not into_empty
    row = ui.ActionRow()
    row.add_item(_button("btext", slot, "Add text", style=discord.ButtonStyle.primary,
                         disabled=no_room))
    if access.has("component_images"):
        row.add_item(_button("bimg", slot, "Add images", disabled=no_room))
    if access.has("component_dividers"):
        row.add_item(_button("bdiv", slot, "Add divider", disabled=no_room))
    if containers and access.has("component_containers"):
        row.add_item(_button("bbox", slot, "Add container", disabled=room < 2))
    return row


def _end_row(draft: dict, target: Optional[TargetChannel] = None) -> ui.ActionRow:
    slot = draft["slot"]
    row = ui.ActionRow(
        _button("bpost", slot, "Save changes" if is_edit(draft) else "Post",
                style=discord.ButtonStyle.success),
        _button("breset", slot, "Start over"),
        _button("bclose", slot, "Discard", style=discord.ButtonStyle.danger),
    )
    if target is not None:
        row.add_item(_button(
            "bchan", slot, channel_label(target),
            style=discord.ButtonStyle.primary if picking_channel(draft, target) or not target.name
            else discord.ButtonStyle.secondary,
        ))
    return row


def _channel_rows(draft: dict, target: TargetChannel) -> list[ui.ActionRow]:
    """The channel picker: at most 5 components, in the place of the piece menu and the
    picked piece's buttons (8)."""
    slot = draft["slot"]
    options = channel_options(draft, target)
    if not options:
        return []
    page, pages = channel_page(draft, target)
    rows = [ui.ActionRow(ui.Select(
        custom_id=custom_id("bchsel", slot),
        placeholder="Pick the channel to post in"
        + (f" (page {page + 1} of {pages})" if pages > 1 else ""),
        min_values=1, max_values=1, options=options,
    ))]
    if pages > 1:
        rows.append(ui.ActionRow(
            _button("bchprev", slot, "Previous channels", disabled=page == 0),
            _button("bchnext", slot, "More channels", disabled=page == pages - 1),
        ))
    return rows


def _picked_row(draft: dict, access: BuilderAccess) -> Optional[ui.ActionRow]:
    """The buttons for the piece picked in the menu; None when none is."""
    slot = draft["slot"]
    found = selected_block(draft)
    if found is None:
        return None
    block, siblings, index, _container = found
    kind = block.get("type")
    row = ui.ActionRow()
    if kind == "text":
        row.add_item(_button("bedit", slot, "Edit text", style=discord.ButtonStyle.primary))
    elif kind == "gallery":
        row.add_item(_button("bgal", slot, "Edit images", style=discord.ButtonStyle.primary))
    elif kind == "divider":
        row.add_item(_button("bline", slot, "Line: On" if block.get("line", True) else "Line: Off"))
        row.add_item(_button("bspace", slot, "Space: Large" if block.get("large") else "Space: Small"))
    elif access.can_color:
        row.add_item(_button("bcolor", slot, "Color", style=discord.ButtonStyle.primary))
    data = draft["data"]
    row.add_item(_button("bup", slot, "Move up",
                         disabled=not can_move(data, block.get("id"), -1)))
    row.add_item(_button("bdown", slot, "Move down",
                         disabled=not can_move(data, block.get("id"), 1)))
    row.add_item(_button("bdel", slot, "Remove", style=discord.ButtonStyle.danger))
    return row


def selected_color_set(draft: dict, access: BuilderAccess) -> Optional[int]:
    index = (draft.get("ui") or {}).get("cset")
    sets = access.color_sets[:MAX_SELECT_OPTIONS]
    if isinstance(index, int) and 0 <= index < len(sets):
        return index
    return None


def _color_rows(draft: dict, access: BuilderAccess, block: dict) -> list[ui.ActionRow]:
    slot = draft["slot"]
    rows: list[ui.ActionRow] = []
    sets = access.color_sets[:MAX_SELECT_OPTIONS]
    chosen = selected_color_set(draft, access)
    current = block.get("color")
    if sets:
        rows.append(ui.ActionRow(ui.Select(
            custom_id=custom_id("bcs", slot), placeholder="Choose a color set",
            min_values=1, max_values=1,
            options=[
                discord.SelectOption(
                    label=(cs.get("name") or UNNAMED_SET)[:100], value=str(i),
                    description=f"{len(cs.get('colors', []))} colors"[:100],
                    default=(i == chosen),
                )
                for i, cs in enumerate(sets)
            ],
        )))
        if chosen is not None:
            colors = [c for c in sets[chosen].get("colors", []) if c.get("name")]
            if colors:
                rows.append(ui.ActionRow(ui.Select(
                    custom_id=custom_id("bcp", slot),
                    placeholder=f"Choose a color from {sets[chosen].get('name', 'this set')}"[:150],
                    min_values=1, max_values=1,
                    options=[
                        discord.SelectOption(
                            label=str(c["name"])[:100], value=str(c["value"]),
                            description=f"#{int(c['value']):06X}",
                            default=(int(c["value"]) == current),
                        )
                        for c in colors[:MAX_SELECT_OPTIONS]
                    ],
                )))
    buttons = ui.ActionRow()
    if access.free_colors:
        buttons.add_item(_button("bch", slot, "Type a color", style=discord.ButtonStyle.primary))
    buttons.add_item(_button("bcd", slot, "No color", disabled=current is None))
    buttons.add_item(_button("bcx", slot, "Done", style=discord.ButtonStyle.success))
    rows.append(buttons)
    return rows


def header_text(draft: dict, shown: dict, access: BuilderAccess, *,
                held_back: list[str], notice: Optional[str],
                quiet_line: Optional[str] = None, bot_line: Optional[str] = None,
                target: Optional[TargetChannel] = None) -> str:
    edit = is_edit(draft)
    lines = [
        "**Editing your message**" if edit else "**Message builder**",
        "Your message is between the two lines below. Add pieces with the buttons, pick one "
        "in the menu to change it. A new piece lands beside the picked one (inside it, for a "
        "container); pick **End of message** to add at the end. Then press "
        + ("**Save changes**." if edit else f"**Post** to send it to {post_to(target)}."),
        f"-# Lost this? Run `/embed {'edit' if edit else 'create'}` again and it reopens. "
        f"Text {text_total(shown)} of {text_limit(access)} characters, "
        f"{piece_count(shown)} of {MAX_PIECES} pieces.",
    ]
    if not shown.get("blocks"):
        lines.append("Nothing here yet. Start with **Add text**.")
    elif any(b.get("thumb") for b, *_ in walk(shown)):
        lines.append("-# A picture beside a text counts as 3 pieces.")
    # Said where the Add container button is greyed out while Add text is not.
    if MAX_PIECES - piece_count(draft["data"]) == 1 and access.has("component_containers"):
        lines.append(CONTAINER_ROOM_HINT)
    if held_back:
        lines.append(
            "Your roles do not include: " + ", ".join(held_back) + ". Those are left out."
        )
    if quiet_line:
        lines.append(quiet_line)
    if bot_line:
        lines.append(bot_line)
    lines += target_lines(draft, target, notice)
    text = "\n".join(lines)
    if notice:
        text += "\n\n" + (notice if len(notice) <= NOTICE_LIMIT else notice[: NOTICE_LIMIT - 3] + "...")
    return text


def _fit_header(draft: dict, shown: dict, access: BuilderAccess, held_back: list[str],
                notice: Optional[str], room: int, quiet_line: Optional[str] = None,
                bot_line: Optional[str] = None, target: Optional[TargetChannel] = None) -> str:
    """The header cut to ``room`` characters: the help lines give way, and what is
    left out of the message, the lines about mentions, the channel's problem and the
    notice (what just went wrong) stay whole. Without room for all of them the lines
    about mentions go first (the bot's last); without room even for the rest, the whole
    text is cut."""
    # The help lines alone: nothing of the target but the name Post sends it to.
    quiet_target = None if target is None else replace(target, problem=None)
    help_draft = draft if target is None else {
        **draft, "ui": {**(draft.get("ui") or {}), "panel": None}}
    help_text = header_text(help_draft, shown, access, held_back=[], notice=None,
                            target=quiet_target)
    full = header_text(draft, shown, access, held_back=held_back, notice=notice,
                       quiet_line=quiet_line, bot_line=bot_line, target=target)
    # What is left out, the mentions lines, the channel's and "\n\n" + the notice,
    # whichever there are.
    tail = full[len(help_text):]
    left = room - len(tail)
    if left >= 4:
        return help_text[: left - 3] + "..." + tail
    if quiet_line:
        return _fit_header(draft, shown, access, held_back, notice, room,
                           bot_line=bot_line, target=target)
    if bot_line:
        return _fit_header(draft, shown, access, held_back, notice, room, target=target)
    return full[: max(1, room - 3)] + "..."


def render_components(draft: dict, access: BuilderAccess, *,
                      notice: Optional[str] = None,
                      rights: MentionRights = MentionRights(),
                      target: Optional[TargetChannel] = None) -> dict:
    """The builder message for a Components draft: ``{"view": LayoutView}``.

    ``rights`` is who the member may ping right now; without it nobody. ``target`` is
    where a new message will be posted (None on an edit)."""
    shown, held_back = effective_components(draft["data"], draft.get("base") or {}, access)
    # Discord notifies nobody about an edit, whoever makes it.
    quiet = mentions_in(_texts(shown)) if is_edit(draft) else posted_mentions(shown, rights).quiet
    quiet_line = quiet_mentions_text(quiet)
    bot_line = quiet_mentions_text(target.mentions, BOT_MENTIONS_LEAD) if target else None
    view = ui.LayoutView(timeout=600)
    # The header takes what the member's text leaves of Discord's 4000.
    markers = sum(
        len(EMPTY_CONTAINER_MARK) for b in shown.get("blocks") or []
        if b.get("type") == "container" and not b.get("blocks")
    )
    room = max(1, MAX_MESSAGE_TEXT - text_total(shown) - markers)
    header = header_text(draft, shown, access, held_back=held_back, notice=notice,
                         quiet_line=quiet_line, bot_line=bot_line, target=target)
    if len(header) > room:
        header = _fit_header(draft, shown, access, held_back, notice, room, quiet_line,
                             bot_line, target)
    view.add_item(ui.TextDisplay(header))
    view.add_item(ui.Separator(spacing=discord.SeparatorSpacing.large))
    for block in shown.get("blocks") or []:
        view.add_item(_draw_block(block, preview=True))
    view.add_item(ui.Separator(spacing=discord.SeparatorSpacing.large))

    found = selected_block(draft)
    coloring = (
        (draft.get("ui") or {}).get("panel") == "color"
        and found is not None and found[0].get("type") == "container" and access.can_color
    )
    rows: list[ui.ActionRow] = []
    if coloring:
        rows += _color_rows(draft, access, found[0])
    elif picking_channel(draft, target):
        rows += _channel_rows(draft, target)
    else:
        rows += [row for row in (_piece_menu(draft), _picked_row(draft, access)) if row is not None]
    rows.append(_end_row(draft, target))
    adding = _add_row(draft, access)
    used = 3 + piece_count(shown) + sum(1 + len(row.children) for row in [adding, *rows])
    if used > MAX_MESSAGE_COMPONENTS:
        adding = _add_row(draft, access, containers=False)
    for row in [adding, *rows]:
        view.add_item(row)
    return {"view": view}


__all__ = [
    "BOT_MENTIONS_LEAD", "allowed_wide_mentions",
    "BUILDER_COMPONENTS", "COMPONENT_GATES", "CONTAINER_ROOM_HINT", "END_VALUE", "KIND", "MAX_GALLERY_IMAGES", "MAX_IMAGE_LINK", "MAX_MEMBER_TEXT",
    "MAX_PIECES", "block_cost", "build_posted_view", "can_move", "move_block", "components_problem", "data_from_components_message",
    "effective_components", "empty_components_data", "find", "insert_block", "is_components",
    "new_block", "piece_count", "posted_mentions", "quiet_mentions_text", "render_components",
    "selected_block",
    "selected_color_set", "text_limit", "text_total", "text_view", "walk",
]
