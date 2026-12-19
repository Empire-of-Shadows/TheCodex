"""The builder's clicks, forms and endings, for both kinds of message.

``/embed create`` builds one of two things: a classic embed
(``embed_builder``) or a Components message of text, dividers and containers
(``components_builder``). When a member's roles include both, the command
first asks which (two buttons on the same private reply). Both kinds share
the draft store, the ``eb:<action>:<slot>`` ids and everything below; a
Components action is one listed in ``_COMPONENT_PRESSES`` (names start ``b``).

``/embed create`` and ``/embed edit`` open the builder (``open_create`` /
``open_edit``): ONE private reply that is edited in place from then on. Nothing
here ever sends a second private message for a step, a refusal or a mistake -
those are written into the builder itself as a notice above the preview - so
the member never has to chase a reply that a busy channel pushed away. The one
thing sent as a new message is the finished embed.

Every button and dropdown is answered by ``dispatch_builder_interaction`` (a
raw ``on_interaction`` listener, registered by the cog) from the stored draft,
never from an object in memory. That is what lets a press work after a restart
and on an older copy of the builder. No view ``on_error`` runs for a raw
dispatcher, so it calls ``send_unexpected_failure`` itself.

Access is resolved again on EVERY press and every form submit: a role can be
taken away while a builder is open.
"""

from __future__ import annotations

import copy
import re
import time
from typing import Optional

import discord

from Features.ce_utilities.embed_drafts import NEW_SLOT, drafts
from Features.ce_utilities.embed_edit_rights import SAVE_GRACE_SECONDS, edit_rights
from Features.ce_utilities.helpers import components_builder as cb
from Features.ce_utilities.helpers import embed_builder as eb
from Features.ce_utilities.helpers.embed_builder import BuilderAccess
from Features.ce_utilities.helpers.embed_modal import (
    _is_valid_image_url,
    _parse_color_to_int,
    get_allowed_colors,
    get_allowed_features,
    get_default_color,
    get_free_color_access,
    get_max_description_length,
    get_user_color_sets,
)
from Features.interaction_errors import SupportAwareModalMixin, send_unexpected_failure
from commands.help.help_content import SUPPORT_LINE
from storage.log import get_logger
from storage.settings.config_manager import get_config

logger = get_logger("EmbedBuilder")

#: A member's hour to edit their embed is checked when the builder opens. Saving
#: is allowed this much past it (the stored right is kept that long for it).
EDIT_SAVE_GRACE_SECONDS = SAVE_GRACE_SECONDS

NOTHING_CHANGED_NOTICE = "Nothing has changed yet, so there is nothing to save."

CHANGED_ELSEWHERE_NOTICE = (
    "This builder was changed from another copy of it. Here is where it stands now."
)
EMBEDS_OFF_NOTICE = "Embed creation is switched off on this server, so this cannot be posted."
NO_ACCESS_NOTICE = "Your roles no longer include embed creation, so this cannot be posted."
NO_COMPONENTS_NOTICE = (
    "Your roles no longer include Components messages, so this cannot be posted."
)
OTHER_KIND_NOTICE = (
    "That was an older copy of the builder. This is what you are building now."
)
OTHER_KIND_CLOSED = (
    "This copy of the builder is out of date. Run `/embed create` again to carry on."
)
PIECE_GONE_NOTICE = "Pick a piece in the menu first."

CHOOSER_TEXT = (
    "**What would you like to build?**\n"
    "**Embed** - the classic colored card: title, description, images, fields, footer.\n"
    "**Components message** - free text with dividers and colored containers.\n"
    "-# Lost this? Run `/embed create` again."
)

#: Feature key that opens each kind (Embed Settings -> Feature Access).
KIND_FEATURES = {"embed": "basic_embed", cb.KIND: "component_message"}


# -- access ------------------------------------------------------------------


async def resolve_access(guild_id: int, member) -> BuilderAccess:
    """Everything this member may use in the builder, as the server has it now."""
    user_roles = {role.id for role in getattr(member, "roles", [])}
    color_sets = await get_user_color_sets(guild_id, user_roles)
    return BuilderAccess(
        features=set(await get_allowed_features(guild_id, user_roles)),
        max_length=await get_max_description_length(guild_id, user_roles),
        default_color=await get_default_color(guild_id),
        color_sets=color_sets,
        free_colors=await get_free_color_access(guild_id),
        allowed_colors=await get_allowed_colors(guild_id, user_roles),
    )


# -- answering ---------------------------------------------------------------


def _mark_v2(interaction) -> None:
    """Note that this press or form came from a Components builder message."""
    extras = getattr(interaction, "extras", None)
    if isinstance(extras, dict):
        extras["eb_v2"] = True


def _is_v2(interaction) -> bool:
    """Whether the builder message being answered is a Components v2 message.

    Such a message cannot go back to plain content or an embed, and a classic
    one has to have both cleared in the edit that turns it into one.
    """
    extras = getattr(interaction, "extras", None)
    if isinstance(extras, dict) and extras.get("eb_v2"):
        return True
    flags = getattr(getattr(interaction, "message", None), "flags", None)
    return getattr(flags, "components_v2", False) is True


def _kind(draft: dict) -> str:
    return cb.KIND if cb.is_components(draft["data"]) else "embed"


def _empty(kind: str) -> dict:
    return cb.empty_components_data() if kind == cb.KIND else eb.empty_data()


def _has_work(data: dict) -> bool:
    return bool(data.get("blocks")) if cb.is_components(data) else eb.has_content(data)


def _render(draft: dict, access: BuilderAccess, *, notice: Optional[str] = None) -> dict:
    if cb.is_components(draft["data"]):
        return cb.render_components(draft, access, notice=notice)
    return eb.render(draft, access, notice=notice)


async def _show(interaction: discord.Interaction, **payload) -> None:
    """Put ``payload`` on the builder message this interaction came from."""
    upgrading = isinstance(payload.get("view"), discord.ui.LayoutView) and not _is_v2(interaction)
    if upgrading:
        # The chooser (a classic message) becoming the Components builder:
        # Discord wants content and embeds cleared in that same edit.
        payload = {**payload, "content": None, "embeds": [], "attachments": []}
    try:
        if interaction.response.is_done():
            await interaction.edit_original_response(**payload)
        else:
            await interaction.response.edit_message(**payload)
    except discord.HTTPException as e:
        if not upgrading:
            raise
        # Discord would not turn the message into a Components one. The
        # builder still has to open, so this once it comes as a new reply.
        logger.warning(f"Could not turn the chooser into the Components builder: {e}")
        if interaction.response.is_done():
            await interaction.followup.send(view=payload["view"], ephemeral=True)
        else:
            await interaction.response.send_message(view=payload["view"], ephemeral=True)


async def _show_closed(interaction: discord.Interaction, text: str) -> None:
    if _is_v2(interaction):
        await _show(interaction, view=cb.text_view(text))
    else:
        await _show(interaction, content=text, embeds=[], view=None)


async def _redraw(interaction: discord.Interaction, draft: dict, access: BuilderAccess, *,
                  data: Optional[dict] = None, ui: Optional[dict] = None,
                  notice: Optional[str] = None) -> None:
    """Store a change (if any) and draw the builder as it stands afterwards."""
    current = draft
    if data is not None or ui is not None:
        current = await drafts.update(draft, data=data, ui=ui)
        if current is None:
            # Another press or another copy of the builder got there first.
            current = await drafts.load(draft["guild_id"], draft["user_id"], draft["slot"])
            if current is None:
                await _show_closed(interaction, eb.EXPIRED_TEXT)
                return
            notice = CHANGED_ELSEWHERE_NOTICE
    await _show(interaction, **_render(current, access, notice=notice))


# -- opening -----------------------------------------------------------------


def _resumed_notice(draft: dict) -> str:
    return (
        f"Picked up where you left off (last change <t:{int(draft.get('touched_at') or 0)}:R>). "
        "Press **Start over** for a clean slate."
    )


def allowed_kinds(access: BuilderAccess) -> list[str]:
    """The kinds of message this member's roles let them build."""
    return [kind for kind, feature in KIND_FEATURES.items() if access.has(feature)]


def chooser_view(access: BuilderAccess) -> discord.ui.View:
    view = discord.ui.View(timeout=600)
    if access.has(KIND_FEATURES["embed"]):
        view.add_item(discord.ui.Button(
            label="Embed", style=discord.ButtonStyle.primary,
            custom_id=eb.custom_id("kemb", NEW_SLOT),
        ))
    if access.has(KIND_FEATURES[cb.KIND]):
        view.add_item(discord.ui.Button(
            label="Components message", style=discord.ButtonStyle.primary,
            custom_id=eb.custom_id("kcmp", NEW_SLOT),
        ))
    return view


async def open_create(interaction: discord.Interaction) -> None:
    """Answer ``/embed create``: the unfinished work if there is any, else the
    builder for the one kind the member may build, else the question which."""
    guild_id, user_id = interaction.guild.id, interaction.user.id
    access = await resolve_access(guild_id, interaction.user)
    draft = await drafts.load(guild_id, user_id, NEW_SLOT)
    if draft is not None and _has_work(draft["data"]):
        await _send_builder(interaction, draft, access, _resumed_notice(draft))
        return
    kinds = allowed_kinds(access)
    if len(kinds) > 1:
        await interaction.response.send_message(
            CHOOSER_TEXT, view=chooser_view(access), ephemeral=True
        )
        return
    kind = kinds[0] if kinds else "embed"
    if draft is None or _kind(draft) != kind:
        draft = await drafts.start(guild_id, user_id, NEW_SLOT, data=_empty(kind))
    await _send_builder(interaction, draft, access, None)


def editable_kind(message) -> Optional[str]:
    """Which builder can edit this posted message, or None for neither."""
    if getattr(getattr(message, "flags", None), "components_v2", False) is True:
        data = cb.data_from_components_message(message)
        # One of mine that is bigger than the builder can show (it shares
        # Discord's limits with its own controls) cannot be opened in it.
        if data is None or cb.piece_count(data) > cb.MAX_PIECES \
                or cb.text_total(data) > cb.MAX_MEMBER_TEXT:
            return None
        return cb.KIND
    return "embed" if message.embeds else None


async def open_edit(interaction: discord.Interaction, message: discord.Message) -> None:
    """Answer ``/embed edit`` with the builder loaded from a posted embed."""
    guild_id, user_id, slot = interaction.guild.id, interaction.user.id, str(message.id)
    draft = await drafts.load(guild_id, user_id, slot)
    notice = None
    if draft is None:
        draft = await drafts.start(
            guild_id, user_id, slot,
            data=(
                cb.data_from_components_message(message)
                if editable_kind(message) == cb.KIND else eb.data_from_message(message)
            ),
            channel_id=message.channel.id,
        )
    elif draft["data"] != draft.get("base"):
        notice = _resumed_notice(draft)
    access = await resolve_access(guild_id, interaction.user)
    await _send_builder(interaction, draft, access, notice)


async def _send_builder(interaction, draft, access, notice) -> None:
    payload = _render(draft, access, notice=notice)
    if not payload.get("embeds"):
        payload.pop("embeds", None)
    await interaction.response.send_message(ephemeral=True, **payload)


# -- forms -------------------------------------------------------------------


def _resolve_image(raw: str, current: str, user) -> tuple[str, Optional[str]]:
    """``(url, error)`` for an image box: a link, ``pp``, or empty for none.

    A link left exactly as the embed already had it is kept without a check,
    so an older embed's picture is never refused on an edit of something else.
    """
    raw = (raw or "").strip()
    if not raw or raw.lower() == "none":
        return "", None
    if raw == current:
        return raw, None
    if raw.lower() == "pp":
        avatar = getattr(user, "avatar", None)
        return (avatar.url if avatar else user.default_avatar.url), None
    if not _is_valid_image_url(raw):
        return "", (
            f"`{raw[:80]}` is not a usable image link. Use an https link that ends in "
            "an image type (png, jpg, gif, webp), or `pp` for your profile picture."
        )
    return raw, None


def _valid_link(url: str) -> bool:
    return bool(re.fullmatch(r"https://[^\s<>]{3,2000}", url or ""))


class _BuilderModal(SupportAwareModalMixin, discord.ui.Modal):
    """A form opened from the builder. Its answer is always the builder itself."""

    def __init__(self, draft: dict, *, title: str):
        super().__init__(title=title)
        self.draft = draft

    async def on_submit(self, interaction: discord.Interaction) -> None:
        access = await resolve_access(interaction.guild.id, interaction.user)
        data = copy.deepcopy(self.draft["data"])
        problem = self.apply(data, access, interaction)
        if problem is None:
            problem = self.whole_problem(data, access)
        if problem is not None:
            await _redraw(interaction, self.draft, access, notice=problem)
            return
        await _redraw(interaction, self.draft, access, data=data, ui=self.next_ui())

    def apply(self, data: dict, access: BuilderAccess, interaction) -> Optional[str]:
        """Write the form into ``data``; return a refusal for the member, or None."""
        raise NotImplementedError

    def whole_problem(self, data: dict, access: BuilderAccess) -> Optional[str]:
        """What is wrong with the whole draft once the form is written into it."""
        problem = eb.length_problem(data)
        if problem is not None:
            return problem + " Nothing was changed."
        if eb.total_characters(data) > eb.MAX_EMBED_CHARACTERS:
            return (
                f"That would bring the embed to {eb.total_characters(data)} characters and "
                f"Discord allows {eb.MAX_EMBED_CHARACTERS} in one embed. Nothing was changed."
            )
        return None

    def next_ui(self) -> Optional[dict]:
        return None


class TextModal(_BuilderModal):
    def __init__(self, draft: dict, access: BuilderAccess):
        super().__init__(draft, title="Embed text")
        data = draft["data"]
        current = data.get("description") or ""
        # Never below what the embed already holds, or Discord refuses the form.
        limit = max(1, min(max(access.max_length, len(current)), eb.MAX_DESCRIPTION_LENGTH))
        self.title_input = discord.ui.TextInput(
            label="Title", placeholder="Optional", required=False,
            max_length=eb.MAX_TITLE_LENGTH, default=data.get("title") or None,
        )
        # A posted embed may hold more than a form box can (4096 against 4000).
        # Such a description cannot be shown for editing: the box starts empty
        # and leaving it empty keeps the description as it is.
        self.keeps_long_description = len(current) > eb.MAX_DESCRIPTION_LENGTH
        self.description_input = discord.ui.TextInput(
            label="Description",
            placeholder=(
                "Too long to show here. Leave empty to keep it, or type a new one."
                if self.keeps_long_description
                else f"Up to {min(access.max_length, eb.MAX_DESCRIPTION_LENGTH)} characters"
            ),
            style=discord.TextStyle.paragraph, required=False,
            max_length=limit,
            default=None if self.keeps_long_description else (current or None),
        )
        self.add_item(self.title_input)
        self.add_item(self.description_input)
        self.url_input = None
        if access.has("title_link"):
            self.url_input = discord.ui.TextInput(
                label="Title link", placeholder="https://... (makes the title clickable)",
                required=False, max_length=2000, default=data.get("url") or None,
            )
            self.add_item(self.url_input)

    def apply(self, data, access, interaction):
        description = self.description_input.value or ""
        if self.keeps_long_description and not description:
            description = self.draft["data"].get("description") or ""
        if description != (self.draft["data"].get("description") or "") and \
                len(description) > access.max_length:
            return (
                f"Your description is {len(description)} characters and your roles allow "
                f"{access.max_length}. Nothing was changed."
            )
        data["title"] = (self.title_input.value or "").strip()
        data["description"] = description
        if self.url_input is not None:
            url = (self.url_input.value or "").strip()
            if url and not access.has("title_link"):
                return "Your roles do not include a title link. Nothing was changed."
            if url and not _valid_link(url):
                return "The title link has to be a full https link. Nothing was changed."
            if url and not data["title"]:
                return "A title link needs a title to click on. Nothing was changed."
            data["url"] = url
        return None


class AuthorModal(_BuilderModal):
    def __init__(self, draft: dict, access: BuilderAccess):
        super().__init__(draft, title="Author line")
        author = draft["data"].get("author") or {}
        self.name_input = discord.ui.TextInput(
            label="Name", placeholder="Shown in small text above the title. Empty removes it.",
            required=False, max_length=eb.MAX_AUTHOR_LENGTH, default=author.get("name") or None,
        )
        self.icon_input = discord.ui.TextInput(
            label="Small picture", placeholder="Image link, or pp for your profile picture",
            required=False, default=author.get("icon") or None,
        )
        self.add_item(self.name_input)
        self.add_item(self.icon_input)

    def apply(self, data, access, interaction):
        if not access.has("author_line"):
            return "Your roles do not include the author line. Nothing was changed."
        current = self.draft["data"].get("author") or {}
        name = (self.name_input.value or "").strip()
        icon, problem = _resolve_image(self.icon_input.value, current.get("icon") or "", interaction.user)
        if problem:
            return problem + " Nothing was changed."
        if icon and not name:
            return "The author picture needs a name beside it. Nothing was changed."
        # The author link is not editable here, but an embed that has one keeps it.
        data["author"] = {
            "name": name,
            "icon": icon,
            "url": (current.get("url") or "") if name else "",
        }
        return None


class ImagesModal(_BuilderModal):
    def __init__(self, draft: dict, access: BuilderAccess):
        super().__init__(draft, title="Images")
        data = draft["data"]
        self.thumbnail_input = discord.ui.TextInput(
            label="Thumbnail (small, top right)",
            placeholder="Image link, pp for your profile picture, or empty for none",
            required=False, default=data.get("thumbnail") or None,
        )
        self.image_input = discord.ui.TextInput(
            label="Large image (under the text)",
            placeholder="Image link, or empty for none",
            required=False, default=data.get("image") or None,
        )
        self.add_item(self.thumbnail_input)
        self.add_item(self.image_input)

    def apply(self, data, access, interaction):
        if not access.has("image_field"):
            return "Your roles do not include embed images. Nothing was changed."
        current = self.draft["data"]
        thumbnail, problem = _resolve_image(
            self.thumbnail_input.value, current.get("thumbnail") or "", interaction.user)
        if problem:
            return problem + " Nothing was changed."
        image, problem = _resolve_image(
            self.image_input.value, current.get("image") or "", interaction.user)
        if problem:
            return problem + " Nothing was changed."
        data["thumbnail"], data["image"] = thumbnail, image
        return None


class FooterModal(_BuilderModal):
    def __init__(self, draft: dict, access: BuilderAccess):
        super().__init__(draft, title="Footer")
        footer = draft["data"].get("footer") or {}
        self.text_input = discord.ui.TextInput(
            label="Footer text", placeholder="Small text at the bottom. Empty removes it.",
            style=discord.TextStyle.paragraph, required=False,
            max_length=eb.MAX_FOOTER_LENGTH, default=footer.get("text") or None,
        )
        self.icon_input = discord.ui.TextInput(
            label="Small picture", placeholder="Image link, or pp for your profile picture",
            required=False, default=footer.get("icon") or None,
        )
        self.add_item(self.text_input)
        self.add_item(self.icon_input)

    def apply(self, data, access, interaction):
        if not access.has("footer_field"):
            return "Your roles do not include embed footers. Nothing was changed."
        current = self.draft["data"].get("footer") or {}
        text = (self.text_input.value or "").strip()
        # 'none' removed a footer in the old edit form; it still does.
        if text.lower() == "none":
            text = ""
        icon, problem = _resolve_image(self.icon_input.value, current.get("icon") or "", interaction.user)
        if problem:
            return problem + " Nothing was changed."
        if icon and not text:
            return "The footer picture needs footer text beside it. Nothing was changed."
        data["footer"] = {"text": text, "icon": icon}
        return None


class FieldModal(_BuilderModal):
    """Add a field (``index`` None) or change the one at ``index``."""

    def __init__(self, draft: dict, access: BuilderAccess, index: Optional[int] = None):
        super().__init__(draft, title="Add a field" if index is None else "Edit field")
        self.index = index
        current = draft["data"]["fields"][index] if index is not None else {}
        self.name_input = discord.ui.TextInput(
            label="Field title", required=True,
            max_length=eb.MAX_FIELD_NAME_LENGTH, default=current.get("name") or None,
        )
        self.value_input = discord.ui.TextInput(
            label="Field text", style=discord.TextStyle.paragraph, required=True,
            max_length=eb.MAX_FIELD_VALUE_LENGTH, default=current.get("value") or None,
        )
        self.add_item(self.name_input)
        self.add_item(self.value_input)
        self._landed_at: Optional[int] = None

    def apply(self, data, access, interaction):
        if not access.has("embed_fields"):
            return "Your roles do not include embed fields. Nothing was changed."
        name = (self.name_input.value or "").strip()
        value = (self.value_input.value or "").strip()
        if not name or not value:
            return "A field needs both a title and text. Nothing was changed."
        fields = data.setdefault("fields", [])
        if self.index is None:
            if len(fields) >= eb.MAX_FIELDS:
                return f"An embed holds {eb.MAX_FIELDS} fields at most. Nothing was added."
            fields.append({"name": name, "value": value, "inline": False})
            self._landed_at = len(fields) - 1
        else:
            if not 0 <= self.index < len(fields):
                return "That field is no longer there. Nothing was changed."
            fields[self.index] = {**fields[self.index], "name": name, "value": value}
            self._landed_at = self.index
        return None

    def next_ui(self):
        # Leave the field just written selected, with its panel open.
        return {**(self.draft.get("ui") or {}), "panel": "fields", "field": self._landed_at}


class ColorModal(_BuilderModal):
    def __init__(self, draft: dict, access: BuilderAccess):
        super().__init__(draft, title="Embed color")
        current = draft["data"].get("color")
        self.color_input = discord.ui.TextInput(
            label="Color",
            placeholder="A hex code like #FF0000, or empty for the server's color",
            required=False, max_length=32,
            default=f"#{current:06X}" if isinstance(current, int) and current >= 0 else None,
        )
        self.add_item(self.color_input)

    def apply(self, data, access, interaction):
        color, problem = _read_color(self.color_input.value, access)
        if problem is not None:
            return problem
        data["color"] = color
        return None


def _read_color(raw: Optional[str], access: BuilderAccess) -> tuple[Optional[int], Optional[str]]:
    """``(color, refusal)`` for a typed color; an empty box is no color."""
    raw = (raw or "").strip()
    if not raw:
        return None, None
    named = access.allowed_colors.get(raw.lower())
    if named is not None:
        return named, None
    parsed = _parse_color_to_int(raw)
    if parsed is None:
        return None, f"`{raw}` is not a color. Use a hex code like `#FF0000`. Nothing was changed."
    # Any hex when the server opened colors up; otherwise only one of the
    # member's palette colors.
    if not access.free_colors and parsed not in access.allowed_colors.values():
        return None, f"`{raw}` is not one of the colors your roles include. Nothing was changed."
    return parsed, None


class _ComponentsModal(_BuilderModal):
    """A form opened from the Components builder."""

    async def on_submit(self, interaction: discord.Interaction) -> None:
        _mark_v2(interaction)
        await super().on_submit(interaction)

    def whole_problem(self, data, access):
        pieces = cb.piece_count(data)
        if pieces > cb.MAX_PIECES:
            return (
                f"That would make {pieces} pieces and the builder holds {cb.MAX_PIECES}. "
                "Nothing was changed."
            )
        total = cb.text_total(data)
        if total > cb.MAX_MEMBER_TEXT:
            return (
                f"That would bring your message to {total} characters and {cb.MAX_MEMBER_TEXT} "
                "fit in one message. Nothing was changed."
            )
        limit = cb.text_limit(access)
        if total > limit and total > cb.text_total(self.draft["data"]):
            return (
                f"That would bring your text to {total} characters and your roles allow "
                f"{limit}. Nothing was changed."
            )
        return None


class BlockTextModal(_ComponentsModal):
    """Add a text piece (``block_id`` None) or change the one with that id."""

    def __init__(self, draft: dict, access: BuilderAccess, block_id: Optional[str] = None):
        super().__init__(draft, title="Add text" if block_id is None else "Edit text")
        self.block_id = block_id
        data = draft["data"]
        found = cb.find(data, block_id) if block_id is not None else None
        current = (found[0].get("text") or "") if found else ""
        room = cb.text_limit(access) - (cb.text_total(data) - len(current))
        # Never below what the piece already holds, or Discord refuses the form.
        limit = max(1, min(max(room, len(current)), cb.MAX_MESSAGE_TEXT))
        self.text_input = discord.ui.TextInput(
            label="Text",
            placeholder="Markdown works: # headings, **bold**, lists, links, -# small text",
            style=discord.TextStyle.paragraph, required=True,
            max_length=limit, default=current or None,
        )
        self.add_item(self.text_input)
        # The picture beside the text, for members whose roles include images.
        # Without them the box is not shown and a picture already there stays.
        self.current_thumb = (found[0].get("thumb") or "") if found else ""
        self.thumb_input = None
        if access.has("component_images"):
            self.thumb_input = discord.ui.TextInput(
                label="Small picture beside the text",
                placeholder="Optional: image link, or pp for your profile picture",
                required=False, max_length=2000, default=self.current_thumb or None,
            )
            self.add_item(self.thumb_input)
        self._landed: Optional[str] = block_id

    def apply(self, data, access, interaction):
        text = (self.text_input.value or "").strip("\n")
        if not text.strip():
            return "A text piece cannot be empty. Nothing was changed."
        thumb = self.current_thumb
        if self.thumb_input is not None:
            thumb, problem = _resolve_image(
                self.thumb_input.value, self.current_thumb, interaction.user)
            if problem:
                return problem + " Nothing was changed."
            if thumb != self.current_thumb and len(thumb) > cb.MAX_IMAGE_LINK:
                return _long_link_notice()
            if thumb != self.current_thumb and not access.has("component_images"):
                return _gate_notice("component_images") + " Nothing was changed."
        if self.block_id is None:
            block = cb.new_block(data, "text", text=text)
            cb.insert_block(data, block, (self.draft.get("ui") or {}).get("block"))
            self._landed = block["id"]
        else:
            found = cb.find(data, self.block_id)
            if found is None or found[0].get("type") != "text":
                return "That piece is no longer there. Nothing was changed."
            block = found[0]
            block["text"] = text
        if thumb:
            block["thumb"] = thumb
        else:
            block.pop("thumb", None)
        return None

    def next_ui(self):
        return {**(self.draft.get("ui") or {}), "block": self._landed, "panel": None}


def _long_link_notice() -> str:
    return (
        f"An image link can be {cb.MAX_IMAGE_LINK} characters at most here. "
        "Nothing was changed."
    )


class GalleryModal(_ComponentsModal):
    """Add a gallery of pictures (``block_id`` None) or change the one with that id."""

    def __init__(self, draft: dict, access: BuilderAccess, block_id: Optional[str] = None):
        super().__init__(draft, title="Add images" if block_id is None else "Edit images")
        self.block_id = block_id
        found = cb.find(draft["data"], block_id) if block_id is not None else None
        self.current = list(found[0].get("images") or []) if found else []
        self.links_input = discord.ui.TextInput(
            label=f"Image links, one per line (up to {cb.MAX_GALLERY_IMAGES})",
            placeholder="https://.../picture.png\npp for your profile picture",
            style=discord.TextStyle.paragraph, required=True, max_length=4000,
            default="\n".join(self.current) or None,
        )
        self.add_item(self.links_input)
        self._landed: Optional[str] = block_id

    def apply(self, data, access, interaction):
        if not access.has("component_images"):
            return _gate_notice("component_images") + " Nothing was changed."
        lines = [line.strip() for line in (self.links_input.value or "").splitlines()]
        lines = [line for line in lines if line]
        if not lines:
            return "A gallery needs at least one image link. Nothing was changed."
        if len(lines) > cb.MAX_GALLERY_IMAGES:
            return (
                f"A gallery holds {cb.MAX_GALLERY_IMAGES} images and you entered {len(lines)}. "
                "Nothing was changed."
            )
        images = []
        for line in lines:
            # A link the gallery already had is kept without a new check.
            url, problem = _resolve_image(line, line if line in self.current else "",
                                          interaction.user)
            if problem:
                return problem + " Nothing was changed."
            if len(url) > cb.MAX_IMAGE_LINK:
                return _long_link_notice()
            if not url:
                return f"`{line[:80]}` is not an image link. Nothing was changed."
            images.append(url)
        if self.block_id is None:
            block = cb.new_block(data, "gallery", images=images)
            cb.insert_block(data, block, (self.draft.get("ui") or {}).get("block"))
            self._landed = block["id"]
            return None
        found = cb.find(data, self.block_id)
        if found is None or found[0].get("type") != "gallery":
            return "That piece is no longer there. Nothing was changed."
        found[0]["images"] = images
        return None

    def next_ui(self):
        return {**(self.draft.get("ui") or {}), "block": self._landed, "panel": None}


class ContainerColorModal(_ComponentsModal):
    def __init__(self, draft: dict, access: BuilderAccess, block_id: str):
        super().__init__(draft, title="Container color")
        self.block_id = block_id
        found = cb.find(draft["data"], block_id)
        current = found[0].get("color") if found else None
        self.color_input = discord.ui.TextInput(
            label="Color", placeholder="A hex code like #FF0000, or empty for no color",
            required=False, max_length=32,
            default=f"#{current:06X}" if isinstance(current, int) and current >= 0 else None,
        )
        self.add_item(self.color_input)

    def apply(self, data, access, interaction):
        found = cb.find(data, self.block_id)
        if found is None or found[0].get("type") != "container":
            return "That container is no longer there. Nothing was changed."
        color, problem = _read_color(self.color_input.value, access)
        if problem is not None:
            return problem
        found[0]["color"] = color
        return None


# -- presses -----------------------------------------------------------------


def _values(interaction: discord.Interaction) -> list:
    data = interaction.data if isinstance(interaction.data, dict) else {}
    return list(data.get("values") or [])


def _with_ui(draft: dict, **changes) -> dict:
    return {**(draft.get("ui") or {}), **changes}


async def _open_form(interaction, draft, access, feature: Optional[str], modal_cls, *args) -> None:
    if feature is not None and not access.has(feature):
        await _redraw(interaction, draft, access,
                      notice=f"Your roles no longer include: {eb.GATED_PARTS[feature]}.")
        return
    await interaction.response.send_modal(modal_cls(draft, access, *args))


async def _press_text(interaction, draft, access):
    await _open_form(interaction, draft, access, None, TextModal)


async def _press_author(interaction, draft, access):
    await _open_form(interaction, draft, access, "author_line", AuthorModal)


async def _press_images(interaction, draft, access):
    await _open_form(interaction, draft, access, "image_field", ImagesModal)


async def _press_footer(interaction, draft, access):
    await _open_form(interaction, draft, access, "footer_field", FooterModal)


async def _press_timestamp(interaction, draft, access):
    if not access.has("timestamp"):
        await _redraw(interaction, draft, access, notice="Your roles no longer include: Timestamp.")
        return
    data = copy.deepcopy(draft["data"])
    data["timestamp_on"] = not data.get("timestamp_on")
    await _redraw(interaction, draft, access, data=data)


async def _press_panel(interaction, draft, access, panel: str):
    open_now = (draft.get("ui") or {}).get("panel")
    await _redraw(interaction, draft, access,
                  ui=_with_ui(draft, panel=None if open_now == panel else panel))


async def _press_fields(interaction, draft, access):
    await _press_panel(interaction, draft, access, "fields")


async def _press_color(interaction, draft, access):
    if not access.can_color:
        await _redraw(interaction, draft, access,
                      notice="Your roles do not come with a color choice on this server.")
        return
    await _press_panel(interaction, draft, access, "color")


async def _press_field_select(interaction, draft, access):
    try:
        index = int(_values(interaction)[0])
    except (IndexError, ValueError):
        index = None
    await _redraw(interaction, draft, access, ui=_with_ui(draft, panel="fields", field=index))


async def _press_field_add(interaction, draft, access):
    if len(draft["data"].get("fields") or []) >= eb.MAX_FIELDS:
        await _redraw(interaction, draft, access,
                      notice=f"An embed holds {eb.MAX_FIELDS} fields at most.")
        return
    await _open_form(interaction, draft, access, "embed_fields", FieldModal)


async def _press_field_edit(interaction, draft, access):
    index = eb.selected_field(draft)
    if index is None:
        await _redraw(interaction, draft, access, notice="Pick a field in the dropdown first.")
        return
    await _open_form(interaction, draft, access, "embed_fields", FieldModal, index)


async def _change_fields(interaction, draft, access, change) -> None:
    """Run ``change(fields, index)`` on the picked field; it returns the index to keep picked."""
    index = eb.selected_field(draft)
    if not access.has("embed_fields"):
        await _redraw(interaction, draft, access, notice="Your roles no longer include: Fields.")
        return
    if index is None:
        await _redraw(interaction, draft, access, notice="Pick a field in the dropdown first.")
        return
    data = copy.deepcopy(draft["data"])
    keep = change(data["fields"], index)
    await _redraw(interaction, draft, access, data=data, ui=_with_ui(draft, panel="fields", field=keep))


async def _press_field_inline(interaction, draft, access):
    def flip(fields, index):
        fields[index]["inline"] = not fields[index].get("inline")
        return index
    await _change_fields(interaction, draft, access, flip)


async def _press_field_up(interaction, draft, access):
    def up(fields, index):
        if index == 0:
            return index
        fields[index - 1], fields[index] = fields[index], fields[index - 1]
        return index - 1
    await _change_fields(interaction, draft, access, up)


async def _press_field_remove(interaction, draft, access):
    def remove(fields, index):
        del fields[index]
        return None
    await _change_fields(interaction, draft, access, remove)


async def _press_color_set(interaction, draft, access):
    try:
        index = int(_values(interaction)[0])
    except (IndexError, ValueError):
        index = None
    await _redraw(interaction, draft, access, ui=_with_ui(draft, panel="color", cset=index))


async def _press_color_pick(interaction, draft, access):
    try:
        value = int(_values(interaction)[0])
    except (IndexError, ValueError):
        await _redraw(interaction, draft, access, notice="That color could not be read. Pick another.")
        return
    if not access.free_colors and value not in access.allowed_colors.values():
        await _redraw(interaction, draft, access,
                      notice="That color is no longer one your roles include.")
        return
    data = copy.deepcopy(draft["data"])
    data["color"] = value
    await _redraw(interaction, draft, access, data=data)


async def _press_color_hex(interaction, draft, access):
    if not access.free_colors:
        await _redraw(interaction, draft, access,
                      notice="This server hands colors out per role, so pick one from your sets.")
        return
    await interaction.response.send_modal(ColorModal(draft, access))


async def _press_color_default(interaction, draft, access):
    data = copy.deepcopy(draft["data"])
    data["color"] = None
    await _redraw(interaction, draft, access, data=data)


async def _fetch_target(interaction, draft) -> tuple[Optional[discord.Message], Optional[str]]:
    """The posted message an edit draft belongs to, or why it cannot be reached."""
    client = interaction.client
    try:
        channel_id, message_id = int(draft["channel_id"]), int(draft["slot"])
        channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
        message = await channel.fetch_message(message_id)
    except (TypeError, ValueError, discord.NotFound):
        return None, "That embed is no longer there, so there is nothing to change."
    except discord.Forbidden:
        return None, "I can no longer see the channel that embed is in."
    except discord.HTTPException as e:
        logger.error(f"Could not fetch the embed being edited: {e}", exc_info=True)
        return None, f"The embed could not be loaded just now. Please try again.\n\n{SUPPORT_LINE}"
    # The draft is only ever started by /embed edit on a message of this
    # server; asked again here so a stored channel id can never reach across.
    if getattr(message.guild, "id", None) != interaction.guild.id:
        return None, "That embed is not in this server."
    if cb.is_components(draft["data"]):
        if message.author.id != client.user.id:
            return None, "That message is no longer one of mine."
        if editable_kind(message) != cb.KIND:
            return None, "That message now holds parts this builder cannot change."
        return message, None
    if message.author.id != client.user.id or not message.embeds:
        return None, "That message is no longer one of my embeds."
    return message, None


async def _press_reset(interaction, draft, access):
    if eb.is_edit(draft):
        message, problem = await _fetch_target(interaction, draft)
        if message is None:
            await _redraw(interaction, draft, access, notice=problem)
            return
        fresh = (
            cb.data_from_components_message(message) if cb.is_components(draft["data"])
            else eb.data_from_message(message)
        )
    else:
        fresh = _empty(_kind(draft))
    restarted = await drafts.start(
        draft["guild_id"], draft["user_id"], draft["slot"],
        data=fresh, channel_id=draft.get("channel_id"),
    )
    await _show(interaction, **_render(restarted, access))


async def _press_close(interaction, draft, access):
    await drafts.delete(draft["guild_id"], draft["user_id"], draft["slot"])
    await _show_closed(
        interaction,
        (
            "Builder closed. Your message was left as it is." if cb.is_components(draft["data"])
            else "Builder closed. Your embed was left as it is."
        ) if eb.is_edit(draft)
        else "Builder closed. Nothing was posted.",
    )


async def _may_still_edit(interaction, message_id) -> bool:
    """The check ``/embed edit`` made when the builder opened, made again on Save."""
    from Features.ce_utilities.create_embed import is_admin_check
    if await is_admin_check(interaction):
        return True
    right = await edit_rights.get(message_id)
    if right is None or str(right.get("user_id")) != str(interaction.user.id):
        return False
    return int(right.get("expires_at") or 0) + EDIT_SAVE_GRACE_SECONDS > time.time()


async def _finish_problem(interaction, draft, access, shown: dict) -> Optional[str]:
    """Why this draft cannot be posted or saved right now, or None."""
    from Features.ce_utilities.create_embed import has_embed_access
    config = await get_config(interaction.guild.id)
    if not eb.is_edit(draft):
        # /embed edit never asked for these, so Save does not either.
        if not config.embed.get("enabled", False):
            return EMBEDS_OFF_NOTICE
        if not await has_embed_access(interaction) or not access.has("basic_embed"):
            return NO_ACCESS_NOTICE
    return (
        eb.post_problem(shown)
        or eb.description_problem(shown, draft.get("base") or eb.empty_data(), access.max_length)
    )


async def _press_post(interaction, draft, access):
    """Post the new embed, or save the edit. The one press counted as a result."""
    base = draft.get("base") or eb.empty_data()
    shown, _held_back = eb.effective_data(draft["data"], base, access)
    problem = await _finish_problem(interaction, draft, access, shown)
    if problem is not None:
        await _redraw(interaction, draft, access, notice=problem)
        return
    embed = eb.build_embed(shown, access.default_color)

    editing = eb.is_edit(draft)
    message = None
    if editing:
        if not await _may_still_edit(interaction, draft["slot"]):
            await drafts.delete(draft["guild_id"], draft["user_id"], draft["slot"])
            await _show_closed(
                interaction,
                "Your hour to change this embed is over, so it was left as it is. "
                "An admin can still edit it.",
            )
            return
        message, problem = await _fetch_target(interaction, draft)
        if message is None:
            await _redraw(interaction, draft, access, notice=problem)
            return
        # Asked last, so an expired hour or a deleted embed is what the member
        # hears about first. A Save that changes nothing edits nothing and is
        # not counted as an edit.
        if shown == base:
            await _redraw(interaction, draft, access, notice=NOTHING_CHANGED_NOTICE)
            return

    # Taking the draft is what makes two presses of this button one result.
    if not await drafts.claim(draft):
        current = await drafts.load(draft["guild_id"], draft["user_id"], draft["slot"])
        if current is None:
            await _show_closed(
                interaction,
                "This one was already saved." if editing else "This one was already posted.",
            )
        else:
            await _show(interaction, **_render(current, access, notice=CHANGED_ELSEWHERE_NOTICE))
        return

    await interaction.response.defer()
    try:
        if editing:
            # Only the first embed is the builder's; any others stay as posted.
            await message.edit(embeds=[embed, *message.embeds[1:]])
        else:
            message = await interaction.followup.send(embed=embed, wait=True)
    except discord.HTTPException as e:
        if isinstance(e, discord.Forbidden):
            notice = (
                "I don't have permission to edit that message." if editing
                else "I don't have permission to send embeds in this channel."
            )
        else:
            logger.error(f"Discord refused a member-built embed: {e}", exc_info=True)
            notice = (
                f"Discord did not accept the embed. Nothing was "
                f"{'changed' if editing else 'posted'}; please try again.\n\n{SUPPORT_LINE}"
            )
        # Hand the work back: the claim took the draft out of storage.
        restored = await drafts.start(
            draft["guild_id"], draft["user_id"], draft["slot"],
            data=draft["data"], base=base, channel_id=draft.get("channel_id"),
        )
        restored = await drafts.update(restored, ui=draft.get("ui") or {}) or restored
        await _show(interaction, **_render(restored, access, notice=notice))
        return

    from Features.usage_tracking import record_success
    if editing:
        record_success(interaction, "embeds", "edit")
        logger.info(f"Embed {message.id} updated by {interaction.user} ({interaction.user.id})")
        await _show_closed(interaction, "Embed updated.")
        return

    record_success(interaction, "embeds", "create")
    logger.info(f"Embed posted by {interaction.user} ({interaction.user.id}) - message {message.id}")
    try:
        await edit_rights.grant(message.id, interaction.user.id, interaction.guild.id)
    except Exception as e:
        # The embed is posted; the worst case is asking an admin to edit it.
        logger.error(f"Could not store edit rights for embed {message.id}: {e}", exc_info=True)
    await _show_closed(
        interaction,
        "Embed posted. You can change it for the next hour with `/embed edit`.",
    )


# -- the Components builder's presses ------------------------------------------


def _gate_notice(feature: str) -> str:
    return f"Your roles do not include: {cb.COMPONENT_GATES[feature]}."


async def _press_block_select(interaction, draft, access):
    values = _values(interaction)
    picked = values[0] if values else None
    if picked == cb.END_VALUE:
        picked = None
    await _redraw(interaction, draft, access, ui=_with_ui(draft, block=picked, panel=None))


async def _press_block_text(interaction, draft, access):
    # Asked before the form opens, so nobody types into a box that cannot be kept.
    data = draft["data"]
    picked = cb.selected_block(draft)
    into_empty = (
        picked is not None and picked[0].get("type") == "container" and not picked[0].get("blocks")
    )
    if cb.piece_count(data) >= cb.MAX_PIECES and not into_empty:
        await _redraw(interaction, draft, access,
                      notice=f"The builder holds {cb.MAX_PIECES} pieces. Remove one first.")
        return
    limit = cb.text_limit(access)
    if cb.text_total(data) >= limit:
        await _redraw(interaction, draft, access,
                      notice=f"Your text is at its limit of {limit} characters. Shorten a piece first.")
        return
    await interaction.response.send_modal(BlockTextModal(draft, access))


async def _press_block_images(interaction, draft, access):
    if not access.has("component_images"):
        await _redraw(interaction, draft, access, notice=_gate_notice("component_images"))
        return
    picked = cb.selected_block(draft)
    into_empty = (
        picked is not None and picked[0].get("type") == "container" and not picked[0].get("blocks")
    )
    if cb.piece_count(draft["data"]) >= cb.MAX_PIECES and not into_empty:
        await _redraw(interaction, draft, access,
                      notice=f"The builder holds {cb.MAX_PIECES} pieces. Remove one first.")
        return
    await interaction.response.send_modal(GalleryModal(draft, access))


async def _press_block_gallery(interaction, draft, access):
    found = cb.selected_block(draft)
    if found is None or found[0].get("type") != "gallery":
        await _redraw(interaction, draft, access, notice="Pick an images piece in the menu first.")
        return
    if not access.has("component_images"):
        await _redraw(interaction, draft, access, notice=_gate_notice("component_images"))
        return
    await interaction.response.send_modal(GalleryModal(draft, access, found[0]["id"]))


async def _press_block_edit(interaction, draft, access):
    found = cb.selected_block(draft)
    if found is None or found[0].get("type") != "text":
        await _redraw(interaction, draft, access, notice="Pick a text piece in the menu first.")
        return
    await interaction.response.send_modal(BlockTextModal(draft, access, found[0]["id"]))


async def _add_block(interaction, draft, access, feature: str, kind: str, **fields) -> None:
    if not access.has(feature):
        await _redraw(interaction, draft, access, notice=_gate_notice(feature))
        return
    data = copy.deepcopy(draft["data"])
    block = cb.new_block(data, kind, **fields)
    cb.insert_block(data, block, (draft.get("ui") or {}).get("block"))
    if cb.piece_count(data) > cb.MAX_PIECES:
        await _redraw(interaction, draft, access,
                      notice=f"The builder holds {cb.MAX_PIECES} pieces. Remove one first.")
        return
    await _redraw(interaction, draft, access, data=data,
                  ui=_with_ui(draft, block=block["id"], panel=None))


async def _press_block_divider(interaction, draft, access):
    await _add_block(interaction, draft, access, "component_dividers", "divider",
                     line=True, large=False)


async def _press_block_container(interaction, draft, access):
    await _add_block(interaction, draft, access, "component_containers", "container")


async def _change_block(interaction, draft, access, change, *, kind: Optional[str] = None,
                        feature: Optional[str] = None) -> None:
    """Run ``change(block, siblings, index)`` on the picked piece. It returns
    the ui changes to keep, or a notice (a string) when it changed nothing."""
    if feature is not None and not access.has(feature):
        await _redraw(interaction, draft, access, notice=_gate_notice(feature))
        return
    data = copy.deepcopy(draft["data"])
    found = cb.find(data, (draft.get("ui") or {}).get("block"))
    if found is None or (kind is not None and found[0].get("type") != kind):
        await _redraw(interaction, draft, access, notice=PIECE_GONE_NOTICE)
        return
    block, siblings, index, _container = found
    result = change(block, siblings, index)
    if isinstance(result, str):
        await _redraw(interaction, draft, access, notice=result)
        return
    await _redraw(interaction, draft, access, data=data, ui=_with_ui(draft, **(result or {})))


async def _press_block_line(interaction, draft, access):
    def flip(block, siblings, index):
        block["line"] = not block.get("line", True)
    await _change_block(interaction, draft, access, flip, kind="divider",
                        feature="component_dividers")


async def _press_block_space(interaction, draft, access):
    def flip(block, siblings, index):
        block["large"] = not block.get("large")
    await _change_block(interaction, draft, access, flip, kind="divider",
                        feature="component_dividers")


async def _move_block(interaction, draft, access, step: int) -> None:
    """Move the picked piece one place in reading order (``cb.move_block``)."""
    data = copy.deepcopy(draft["data"])
    block_id = (draft.get("ui") or {}).get("block")
    if cb.find(data, block_id) is None:
        await _redraw(interaction, draft, access, notice=PIECE_GONE_NOTICE)
        return
    if not cb.move_block(data, block_id, step):
        await _redraw(interaction, draft, access,
                      notice="That piece is already last." if step > 0
                      else "That piece is already first.")
        return
    # Stepping out of a container that then stands empty costs one more
    # piece: the empty container still takes two.
    if cb.piece_count(data) > cb.MAX_PIECES:
        await _redraw(interaction, draft, access,
                      notice=f"That would leave an empty container and pass the {cb.MAX_PIECES} "
                             "pieces the builder holds. Remove the container or a piece first.")
        return
    await _redraw(interaction, draft, access, data=data)


async def _press_block_up(interaction, draft, access):
    await _move_block(interaction, draft, access, -1)


async def _press_block_down(interaction, draft, access):
    await _move_block(interaction, draft, access, 1)


async def _press_block_remove(interaction, draft, access):
    def remove(block, siblings, index):
        del siblings[index]
        return {"block": None, "panel": None}
    await _change_block(interaction, draft, access, remove)


def _picked_container(draft: dict) -> Optional[dict]:
    found = cb.selected_block(draft)
    return found[0] if found is not None and found[0].get("type") == "container" else None


async def _press_block_color(interaction, draft, access):
    if _picked_container(draft) is None:
        await _redraw(interaction, draft, access, notice="Pick a container in the menu first.")
        return
    if not access.can_color:
        await _redraw(interaction, draft, access,
                      notice="Your roles do not come with a color choice on this server.")
        return
    await _press_panel(interaction, draft, access, "color")


async def _press_block_color_set(interaction, draft, access):
    try:
        index = int(_values(interaction)[0])
    except (IndexError, ValueError):
        index = None
    await _redraw(interaction, draft, access, ui=_with_ui(draft, panel="color", cset=index))


async def _press_block_color_pick(interaction, draft, access):
    try:
        value = int(_values(interaction)[0])
    except (IndexError, ValueError):
        await _redraw(interaction, draft, access, notice="That color could not be read. Pick another.")
        return
    if not access.free_colors and value not in access.allowed_colors.values():
        await _redraw(interaction, draft, access,
                      notice="That color is no longer one your roles include.")
        return

    def paint(block, siblings, index):
        block["color"] = value
    await _change_block(interaction, draft, access, paint, kind="container")


async def _press_block_color_hex(interaction, draft, access):
    container = _picked_container(draft)
    if container is None:
        await _redraw(interaction, draft, access, notice="Pick a container in the menu first.")
        return
    if not access.free_colors:
        await _redraw(interaction, draft, access,
                      notice="This server hands colors out per role, so pick one from your sets.")
        return
    await interaction.response.send_modal(ContainerColorModal(draft, access, container["id"]))


async def _press_block_color_none(interaction, draft, access):
    def clear(block, siblings, index):
        block["color"] = None
    await _change_block(interaction, draft, access, clear, kind="container")


async def _press_block_color_done(interaction, draft, access):
    await _redraw(interaction, draft, access, ui=_with_ui(draft, panel=None))


async def _press_post_components(interaction, draft, access):
    """Post the new Components message, or save the edit of one."""
    base = draft.get("base") or cb.empty_components_data()
    shown, _held_back = cb.effective_components(draft["data"], base, access)
    editing = eb.is_edit(draft)

    problem = None
    if not editing:
        # /embed edit never asked for these, so Save does not either.
        from Features.ce_utilities.create_embed import has_embed_access
        config = await get_config(interaction.guild.id)
        if not config.embed.get("enabled", False):
            problem = EMBEDS_OFF_NOTICE
        elif not await has_embed_access(interaction) or not access.has(KIND_FEATURES[cb.KIND]):
            problem = NO_COMPONENTS_NOTICE
    problem = problem or cb.components_problem(shown, base, access)
    if problem is not None:
        await _redraw(interaction, draft, access, notice=problem)
        return

    message = None
    if editing:
        if not await _may_still_edit(interaction, draft["slot"]):
            await drafts.delete(draft["guild_id"], draft["user_id"], draft["slot"])
            await _show_closed(
                interaction,
                "Your hour to change this message is over, so it was left as it is. "
                "An admin can still edit it.",
            )
            return
        message, problem = await _fetch_target(interaction, draft)
        if message is None:
            await _redraw(interaction, draft, access, notice=problem)
            return
        if shown.get("blocks") == base.get("blocks"):
            await _redraw(interaction, draft, access, notice=NOTHING_CHANGED_NOTICE)
            return

    # Taking the draft is what makes two presses of this button one result.
    if not await drafts.claim(draft):
        current = await drafts.load(draft["guild_id"], draft["user_id"], draft["slot"])
        if current is None:
            await _show_closed(
                interaction,
                "This one was already saved." if editing else "This one was already posted.",
            )
        elif cb.is_components(current["data"]):
            await _show(interaction, **_render(current, access, notice=CHANGED_ELSEWHERE_NOTICE))
        else:
            await _show_closed(interaction, OTHER_KIND_CLOSED)
        return

    await interaction.response.defer()
    posted = cb.build_posted_view(shown)
    try:
        if editing:
            await message.edit(view=posted)
        else:
            # Member-written text pings whoever it names (owner ruling
            # 2026-12-18): the bot's quiet default is lifted for this send.
            message = await interaction.followup.send(
                view=posted, wait=True, allowed_mentions=discord.AllowedMentions.all()
            )
    except discord.HTTPException as e:
        if isinstance(e, discord.Forbidden):
            notice = (
                "I don't have permission to edit that message." if editing
                else "I don't have permission to send messages in this channel."
            )
        else:
            logger.error(f"Discord refused a member-built Components message: {e}", exc_info=True)
            notice = (
                f"Discord did not accept the message. Nothing was "
                f"{'changed' if editing else 'posted'}; please try again."
            )
        # Hand the work back: the claim took the draft out of storage.
        restored = await drafts.start(
            draft["guild_id"], draft["user_id"], draft["slot"],
            data=draft["data"], base=base, channel_id=draft.get("channel_id"),
        )
        restored = await drafts.update(restored, ui=draft.get("ui") or {}) or restored
        await _show(interaction, **_render(restored, access, notice=notice))
        return

    from Features.usage_tracking import record_success
    if editing:
        record_success(interaction, "embeds", "components_edit")
        logger.info(f"Components message {message.id} updated by {interaction.user} ({interaction.user.id})")
        await _show_closed(interaction, "Message updated.")
        return

    record_success(interaction, "embeds", "components_create")
    logger.info(
        f"Components message posted by {interaction.user} ({interaction.user.id}) - message {message.id}"
    )
    try:
        await edit_rights.grant(message.id, interaction.user.id, interaction.guild.id)
    except Exception as e:
        # The message is posted; the worst case is asking an admin to edit it.
        logger.error(f"Could not store edit rights for message {message.id}: {e}", exc_info=True)
    await _show_closed(
        interaction,
        "Message posted. You can change it for the next hour with `/embed edit`.",
    )


async def _press_kind(interaction, action: str) -> None:
    """A press on the chooser: open the builder for the kind that was picked."""
    kind = cb.KIND if action == "kcmp" else "embed"
    guild_id, user_id = interaction.guild.id, interaction.user.id
    access = await resolve_access(guild_id, interaction.user)
    draft = await drafts.load(guild_id, user_id, NEW_SLOT)
    if draft is not None and _has_work(draft["data"]):
        # An older copy of the chooser: the work under way wins.
        await _show(interaction, **_render(draft, access, notice=_resumed_notice(draft)))
        return
    if not access.has(KIND_FEATURES[kind]):
        if not allowed_kinds(access):
            await _show_closed(interaction, "Your roles no longer include embed creation.")
            return
        await _show(interaction, content=CHOOSER_TEXT + "\n\nYour roles do not include that one.",
                    embeds=[], view=chooser_view(access))
        return
    draft = await drafts.start(guild_id, user_id, NEW_SLOT, data=_empty(kind))
    await _show(interaction, **_render(draft, access))


_COMPONENT_PRESSES = {
    "bsel": _press_block_select,
    "btext": _press_block_text,
    "bedit": _press_block_edit,
    "bimg": _press_block_images,
    "bgal": _press_block_gallery,
    "bdiv": _press_block_divider,
    "bbox": _press_block_container,
    "bline": _press_block_line,
    "bspace": _press_block_space,
    "bup": _press_block_up,
    "bdown": _press_block_down,
    "bdel": _press_block_remove,
    "bcolor": _press_block_color,
    "bcs": _press_block_color_set,
    "bcp": _press_block_color_pick,
    "bch": _press_block_color_hex,
    "bcd": _press_block_color_none,
    "bcx": _press_block_color_done,
    "bpost": _press_post_components,
    "breset": _press_reset,
    "bclose": _press_close,
}

_PRESSES = {
    "text": _press_text,
    "author": _press_author,
    "images": _press_images,
    "footer": _press_footer,
    "ts": _press_timestamp,
    "fields": _press_fields,
    "color": _press_color,
    "fsel": _press_field_select,
    "fadd": _press_field_add,
    "fedit": _press_field_edit,
    "finl": _press_field_inline,
    "fup": _press_field_up,
    "fdel": _press_field_remove,
    "cset": _press_color_set,
    "cpick": _press_color_pick,
    "chex": _press_color_hex,
    "cdef": _press_color_default,
    "post": _press_post,
    "reset": _press_reset,
    "close": _press_close,
}


async def dispatch_builder_interaction(interaction: discord.Interaction) -> None:
    """``on_interaction`` listener: answer a press on an embed builder."""
    if interaction.type != discord.InteractionType.component:
        return
    data = interaction.data if isinstance(interaction.data, dict) else {}
    parsed = eb.parse_custom_id(data.get("custom_id", ""))
    if parsed is None:
        return
    action, slot = parsed
    from_components = action in _COMPONENT_PRESSES
    press = _COMPONENT_PRESSES.get(action) or _PRESSES.get(action)
    if (press is None and action not in ("kemb", "kcmp")) or interaction.guild is None:
        return
    if from_components:
        _mark_v2(interaction)
    try:
        if press is None:
            await _press_kind(interaction, action)
            return
        draft = await drafts.load(interaction.guild.id, interaction.user.id, slot)
        if draft is None:
            await _show_closed(interaction, eb.EXPIRED_TEXT)
            return
        access = await resolve_access(interaction.guild.id, interaction.user)
        if cb.is_components(draft["data"]) != from_components:
            # A copy of the builder for the other kind than the one stored
            # now. It must not act on a draft it does not show. An embed copy
            # can become the Components builder; the reverse is not possible.
            if from_components:
                await _show_closed(interaction, OTHER_KIND_CLOSED)
            else:
                await _show(interaction, **_render(draft, access, notice=OTHER_KIND_NOTICE))
            return
        await press(interaction, draft, access)
    except Exception as e:
        await send_unexpected_failure(interaction, e, f"embed builder press {action!r}")


__all__ = [
    "AuthorModal", "BlockTextModal", "ColorModal", "ContainerColorModal", "FieldModal",
    "FooterModal", "GalleryModal", "ImagesModal", "TextModal", "allowed_kinds", "chooser_view",
    "dispatch_builder_interaction", "editable_kind", "open_create", "open_edit",
    "resolve_access",
]
