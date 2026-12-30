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
thing sent as a new message is the finished embed: in the channel the builder is
open in, or in the one the member picked with the Channel button (``embed_channels``
decides which they may pick, and is asked again on Post).

Every button and dropdown is answered by ``dispatch_builder_interaction`` (a
raw ``on_interaction`` listener, registered by the cog) from the stored draft,
never from an object in memory. That is what lets a press work after a restart
and on an older copy of the builder. No view ``on_error`` runs for a raw
dispatcher, so it calls ``send_unexpected_failure`` itself.

Access is resolved again on EVERY press and every form submit: a role can be
taken away while a builder is open. So is the Embed Settings switch
(``embed_switch``): while embeds are off a press or a form changes nothing and
the builder says so; only closing it (``_PRESSES_WHILE_OFF``) still works.
"""

from __future__ import annotations

import asyncio
import copy
import re
import secrets
import time
from collections import OrderedDict
from typing import Optional

import discord

from Features.ce_utilities.embed_channels import (
    TARGET_GONE,
    bot_missing,
    embed_scope,
    ping_settings,
    rule_id,
)
from Features.ce_utilities.embed_drafts import NEW_SLOT, UNCHANGED, drafts
from Features.ce_utilities.embed_edit_rights import SAVE_GRACE_SECONDS, edit_rights
from Features.ce_utilities.embed_switch import embeds_off_notice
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
from Features.interaction_errors import SupportAwareModalMixin, send_unexpected_failure, who
from commands.help.help_content import SUPPORT_LINE
from storage.log import get_logger
from storage.permissions.mentions import MentionDecision, MentionRights
from storage.settings.embed_rules import may_ping, read_never_ping

logger = get_logger("EmbedBuilder")

#: A member's hour to edit their embed is checked when the builder opens. Saving
#: is allowed this much past it (the stored right is kept that long for it).
EDIT_SAVE_GRACE_SECONDS = SAVE_GRACE_SECONDS

NOTHING_CHANGED_NOTICE = "Nothing has changed yet, so there is nothing to save."

CHANGED_ELSEWHERE_NOTICE = (
    "This builder was changed from another copy of it. Here is where it stands now."
)
NO_ACCESS_NOTICE = (
    "Your roles no longer include embed creation, so this cannot be posted. "
    "Press **Discard** to close this builder."
)
NO_COMPONENTS_NOTICE = (
    "Your roles no longer include Components messages, so this cannot be posted. "
    "Press **Discard** to close this builder."
)
#: The one answer that is a new private message: without the stored draft the
#: builder cannot be drawn at all.
STORAGE_SLOW_NOTICE = (
    "The builder's storage is not answering right now. Your work is kept; try again in a minute."
)
#: How long a press or a command waits for the stored draft before saying so.
STORAGE_WAIT_SECONDS = 2.0
FORM_GONE_NOTICE = "That form no longer fits what you are building. Nothing was changed."
#: Work of the other kind under way, keyed by the kind that is under way.
OTHER_WORK_NOTICES = {
    "components": (
        "You have a Components message under way. Post it, or press **Discard** and run "
        "`/embed create` to build an embed instead."
    ),
    "embed": (
        "You have an embed under way. Post it, or press **Discard** and run "
        "`/embed create` to build a Components message instead."
    ),
}
OTHER_KIND_NOTICE = (
    "That was an older copy of the builder. This is what you are building now."
)
OTHER_KIND_CLOSED = (
    "This copy of the builder is out of date. Run `/embed create` again to carry on."
)
PIECE_GONE_NOTICE = "Pick a piece in the menu first."
#: Discord did not answer about the channel: nothing is posted, the draft stays.
CHANNEL_UNCHECKED_NOTICE = (
    "I could not check the channel just now. Your work is kept; try again in a minute."
)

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


async def mention_rights(interaction: discord.Interaction, channel_id=None, *,
                         target=None) -> MentionRights:
    """Who this member may ping in a Components message, as of this press.

    Only themselves; users and roles too for an embed admin (``is_admin_check``); and
    @everyone / @here for an embed admin who personally holds Mention Everyone in the
    channel the message is in. ``interaction.permissions`` is Discord's own answer for the
    channel (or thread) of the press. A new message for another channel (``target``, the
    channel itself) is judged by what the member holds THERE; a message in another one
    known only by its id (``channel_id``: an edit, or a picked channel that is gone)
    leaves @everyone quiet. Whatever cannot be read counts as not held.

    The server's own rules (owner rulings 2026-12-29, ``embed_rules``) come on top: Ping
    Rules let a member ping who they name, in the channels Ping Channels allows (a thread
    counts as its channel), only for a new message whose channel is known; Never Ping holds
    for everybody. Raises when the server's settings cannot be read.
    """
    from Features.ce_utilities.create_embed import is_admin_check
    embed = await ping_settings(interaction.guild.id)
    admin = everyone = False
    try:
        admin = await is_admin_check(interaction) is True
        if admin and target is not None and target.id != interaction.channel_id:
            everyone = target.permissions_for(interaction.user).mention_everyone is True
        elif admin and (channel_id is None or channel_id == interaction.channel_id):
            everyone = interaction.permissions.mention_everyone is True
    except Exception as e:
        logger.warning(f"Could not read who a member may ping, so only themselves: {type(e).__name__}")
        admin = everyone = False
    may_roles, may_members = ([], []) if target is None else may_ping(
        embed, member_id=interaction.user.id, guild_id=interaction.guild.id,
        role_ids=[role.id for role in getattr(interaction.user, "roles", ())],
        channel_id=rule_id(target),
    )
    never = read_never_ping(embed)
    return MentionRights(
        author_id=interaction.user.id, guild_id=interaction.guild.id,
        users_and_roles=admin, everyone=everyone,
        may_ping_users=may_members, may_ping_roles=may_roles,
        never_users=never.members, never_roles=never.roles,
    )


def _allowed_mentions(decision: MentionDecision) -> discord.AllowedMentions:
    """The decision as explicit id lists, so nothing falls back to the bot's defaults."""
    return discord.AllowedMentions(
        everyone=decision.everyone,
        users=[discord.Object(i) for i in decision.user_ids],
        roles=[discord.Object(i) for i in decision.role_ids],
        replied_user=False,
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


def _bot_cannot_ping(interaction, scope, channel, mentions) -> tuple:
    """Those of ``mentions`` (@everyone, @here, roles) that the bot cannot make in
    ``channel``: all of them without Mention Everyone there, except a role anyone may
    mention. Owner ruling 2026-12-29."""
    if not mentions or scope.bot_permissions(channel).mention_everyone is True:
        return ()
    blocked = []
    for mention in mentions:
        if not mention.startswith("@"):
            role = interaction.guild.get_role(int(mention.strip("<@&>")))
            if role is None or role.mentionable:
                continue
        blocked.append(mention)
    return tuple(blocked)


async def _target_on_screen(interaction, draft: dict,
                            access: BuilderAccess) -> tuple[eb.TargetChannel, MentionRights]:
    """Where a new message would go, as the builder shows it, and who it may ping there.

    Never raises: the builder has to be drawn whatever happens, so a channel that cannot
    be checked is shown as one that cannot be posted in. Post asks again and decides."""
    components = cb.is_components(draft["data"])
    picked = draft.get("channel_id")
    channel_id = str(picked if picked is not None else interaction.channel_id)
    try:
        scope = await embed_scope(interaction)
        channel = await scope.find(picked)
        problem = await scope.post_problem(channel, embed_links=not components)
        choices = ()
        if (draft.get("ui") or {}).get("panel") == "channel":
            choices = tuple(
                (str(c.id), c.name, getattr(getattr(c, "category", None), "name", None) or "")
                for c in scope.choices(embed_links=not components,
                                        also=channel if problem is None else None)
            )
        if problem is not None:
            return (
                eb.TargetChannel(channel_id=channel_id, problem=problem, choices=choices),
                await mention_rights(interaction, picked),
            )
        rights = await mention_rights(interaction, target=channel)
        blocked = ()
        if components:
            shown, _held_back = cb.effective_components(
                draft["data"], draft.get("base") or {}, access)
            blocked = _bot_cannot_ping(interaction, scope, channel, cb.allowed_wide_mentions(
                shown, cb.posted_mentions(shown, rights)))
        return eb.TargetChannel(
            channel_id=channel_id, name=channel.name, mention=f"<#{channel.id}>",
            here=channel.id == interaction.channel_id, choices=choices, mentions=blocked,
        ), rights
    except Exception as e:
        logger.warning(f"Could not check where a new message would go for {who(interaction)}: {e!r}")
        return (
            eb.TargetChannel(channel_id=channel_id, problem=CHANNEL_UNCHECKED_NOTICE),
            MentionRights(author_id=interaction.user.id, guild_id=interaction.guild.id,
                          never_users=None, never_roles=None),
        )


async def _post_target(interaction, draft: dict) -> tuple[Optional[object], Optional[str]]:
    """``(channel, None)`` for the channel a new message goes to, every rule asked again
    now, or ``(None, why not)``. Raises when the server's settings cannot be read."""
    scope = await embed_scope(interaction)
    try:
        channel = await scope.find(draft.get("channel_id"))
        problem = await scope.post_problem(
            channel, embed_links=not cb.is_components(draft["data"]))
    except (discord.HTTPException, asyncio.TimeoutError) as e:
        logger.warning(f"Could not check a channel to post in for {who(interaction)}: {e!r}")
        return None, CHANNEL_UNCHECKED_NOTICE
    return (channel, None) if problem is None else (None, problem)


async def _refuse_target(interaction, draft: dict, access: BuilderAccess, problem: str) -> None:
    """Post was refused over its channel: the draft stays and the picker is opened."""
    ui = _with_ui(draft, panel="channel", chpage=None)
    await _redraw(interaction, draft, access,
                  ui=ui if ui != (draft.get("ui") or {}) else None, notice=problem)


async def _send_new(interaction, channel, **payload):
    """Post the finished message as an ordinary message of the bot in ``channel``.

    In the channel the builder is open in, a bot that may not write there still posts it as
    the reply to the press, which needs no permission. Only then: Discord draws "Original
    message was deleted" above a reply to a private builder (owner, 2026-12-30). A 403 means
    nothing was posted, so the reply that follows it cannot be a second copy; any other
    failure may have landed and is raised."""
    payload.setdefault("allowed_mentions", discord.AllowedMentions.none())
    if channel.id != interaction.channel_id:
        return await channel.send(**payload)
    if not bot_missing(interaction.app_permissions, channel, embed_links="embed" in payload):
        try:
            return await channel.send(**payload)
        except discord.Forbidden as e:
            logger.info(f"Could not post an ordinary message, so as a reply: {e!r}")
    return await interaction.followup.send(wait=True, **payload)


async def _render(interaction, draft: dict, access: BuilderAccess, *,
                  notice: Optional[str] = None) -> dict:
    target = None
    if eb.is_edit(draft):
        # Nobody is pinged by an edit, and it has no channel to pick.
        rights = await mention_rights(interaction) if cb.is_components(draft["data"]) else None
    else:
        target, rights = await _target_on_screen(interaction, draft, access)
    if cb.is_components(draft["data"]):
        return cb.render_components(draft, access, notice=notice, rights=rights, target=target)
    return eb.render(draft, access, notice=notice, target=target)


async def _show(interaction: discord.Interaction, **payload) -> None:
    """Put ``payload`` on the builder message this interaction came from. It shows
    member-written text, so it never pings anyone, whoever that text names."""
    payload = {**payload, "allowed_mentions": discord.AllowedMentions.none()}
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
            await interaction.followup.send(
                view=payload["view"], ephemeral=True, allowed_mentions=payload["allowed_mentions"])
        else:
            await interaction.response.send_message(
                view=payload["view"], ephemeral=True, allowed_mentions=payload["allowed_mentions"])


async def _show_closed(interaction: discord.Interaction, text: str) -> None:
    if _is_v2(interaction):
        await _show(interaction, view=cb.text_view(text))
    else:
        await _show(interaction, content=text, embeds=[], view=None)


def _discord_said(e: discord.HTTPException) -> str:
    """Discord's refusal of a message (HTTP 400) in the member's words.

    For a malformed part (code 50035) discord.py's text reads like
    ``Invalid Form Body\\nIn embeds.0.image.url: Not a well formed URL.``; the
    path says which part, and Discord's own reason follows it.
    """
    text = str(getattr(e, "text", "") or "")
    if getattr(e, "code", None) == 50035:
        for line in text.splitlines():
            found = re.match(r"\s*In ([^:]+):\s*(.+)", line)
            if found is None:
                continue
            path, reason = found.group(1).lower(), found.group(2).strip()
            if "thumbnail" in path:
                part = "the thumbnail"
            elif "image" in path:
                part = "the large image"
            elif "author" in path:
                part = "the author picture"
            elif "footer" in path:
                part = "the footer picture"
            elif "media" in path:
                part = "an image link"
            else:
                part = "one part of it"
            reason = reason[:150].rstrip(".")
            return f"Discord would not accept {part}: {reason}."
    first = (text.splitlines() or [""])[0].strip()[:150].rstrip(".") or "it was refused"
    return f"Discord would not accept that: {first}."


def _is_refusal(e: BaseException) -> bool:
    """Whether Discord answered 400: the message itself was refused."""
    return isinstance(e, discord.HTTPException) and getattr(e, "status", None) == 400


async def _redraw(interaction: discord.Interaction, draft: dict, access: BuilderAccess, *,
                  data: Optional[dict] = None, ui: Optional[dict] = None,
                  channel_id=UNCHANGED,
                  notice: Optional[str] = None, retry: Optional[dict] = None) -> None:
    """Store a change (if any) and draw the builder as it stands afterwards.
    ``channel_id`` is a channel just picked for a new message.

    If Discord refuses to draw the stored change (HTTP 400, for example an
    image link it will not take), the change is taken back and the builder is
    drawn as it was, saying what Discord refused. ``retry`` is what a form had
    typed: it is kept for the form's next opening when that happens.
    """
    current = draft
    stored = False
    if data is not None or ui is not None or channel_id is not UNCHANGED:
        current = await drafts.update(draft, data=data, ui=ui, channel_id=channel_id)
        if current is None:
            # Another press or another copy of the builder got there first.
            current = await drafts.load(draft["guild_id"], draft["user_id"], draft["slot"])
            if current is None:
                await _show_closed(interaction, eb.EXPIRED_TEXT)
                return
            notice = CHANGED_ELSEWHERE_NOTICE
        else:
            stored = True
    try:
        await _show(interaction, **await _render(interaction, current, access, notice=notice))
    except discord.HTTPException as e:
        if not stored or not _is_refusal(e):
            raise
        logger.info(f"Discord refused a builder change, taking it back: {e}")
        back_ui = dict(draft.get("ui") or {})
        if retry is not None:
            back_ui["retry"] = retry
        restored = await drafts.update(current, data=draft["data"], ui=back_ui,
                                       channel_id=draft.get("channel_id"))
        if restored is None:
            restored = await drafts.load(draft["guild_id"], draft["user_id"], draft["slot"])
            if restored is None:
                await _show_closed(interaction, eb.EXPIRED_TEXT)
                return
        # If this draw fails too, it is not the change: let it reach the
        # dispatcher's unexpected-failure answer.
        await _show(interaction, **await _render(
            interaction, restored, access, notice=_discord_said(e) + " Nothing was changed."))


async def _load_or_slow(interaction, guild_id, user_id, slot) -> tuple[bool, Optional[dict]]:
    """``(answered, draft)``: the stored draft, waited for at most
    ``STORAGE_WAIT_SECONDS``. When storage does not answer in time the member
    is told so in a private message and ``answered`` is True."""
    try:
        draft = await asyncio.wait_for(drafts.load(guild_id, user_id, slot), STORAGE_WAIT_SECONDS)
    except asyncio.TimeoutError:
        logger.warning(f"Embed builder storage did not answer within {STORAGE_WAIT_SECONDS}s")
        await interaction.response.send_message(STORAGE_SLOW_NOTICE, ephemeral=True)
        return True, None
    return False, draft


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


async def open_create(interaction: discord.Interaction) -> bool:
    """Answer ``/embed create``: the unfinished work if there is any, else the
    builder for the one kind the member may build, else the question which.

    True when a builder or the question was shown; False when storage did not
    answer (the member was told so)."""
    guild_id, user_id = interaction.guild.id, interaction.user.id
    access = await resolve_access(guild_id, interaction.user)
    answered, draft = await _load_or_slow(interaction, guild_id, user_id, NEW_SLOT)
    if answered:
        return False
    kinds = allowed_kinds(access)
    if draft is not None and _has_work(draft["data"]):
        under_way = _kind(draft)
        notice = (
            OTHER_WORK_NOTICES[under_way] if kinds and under_way not in kinds
            else _resumed_notice(draft)
        )
        await _send_builder(interaction, draft, access, notice)
        return True
    if len(kinds) > 1:
        await interaction.response.send_message(
            CHOOSER_TEXT, view=chooser_view(access), ephemeral=True
        )
        return True
    kind = kinds[0] if kinds else "embed"
    if draft is None or _kind(draft) != kind:
        draft = await drafts.start(guild_id, user_id, NEW_SLOT, data=_empty(kind))
    await _send_builder(interaction, draft, access, None)
    return True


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


async def open_edit(interaction: discord.Interaction, message: discord.Message) -> bool:
    """Answer ``/embed edit`` with the builder loaded from a posted embed.

    True when the builder was shown; False when storage did not answer (the
    member was told so)."""
    guild_id, user_id, slot = interaction.guild.id, interaction.user.id, str(message.id)
    answered, draft = await _load_or_slow(interaction, guild_id, user_id, slot)
    if answered:
        return False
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
    return True


async def _send_builder(interaction, draft, access, notice) -> None:
    payload = await _render(interaction, draft, access, notice=notice)
    if not payload.get("embeds"):
        payload.pop("embeds", None)
    await interaction.response.send_message(
        ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **payload)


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


#: A form this process sent answers its own submit; after a restart (or once
#: it timed out) nothing in memory knows it, and the listener rebuilds it from
#: its custom id ``ebf:<FormClass>:<slot>:<key or ->:<nonce>`` and the draft.
FORM_PREFIX = "ebf"
FORM_TIMEOUT_SECONDS = 15 * 60
MAX_LIVE_FORMS = 2000
_live_forms: "OrderedDict[str, None]" = OrderedDict()


def _remember_form(nonce: str) -> None:
    _live_forms[nonce] = None
    _live_forms.move_to_end(nonce)
    while len(_live_forms) > MAX_LIVE_FORMS:
        _live_forms.popitem(last=False)


def _forget_form(nonce: str) -> None:
    _live_forms.pop(nonce, None)


class _BuilderModal(SupportAwareModalMixin, discord.ui.Modal):
    """A form opened from the builder. Its answer is always the builder itself.

    Its values are read through ``typed`` only, so a form rebuilt after a
    restart can be fed what the member typed (``feed``) and run the same code.
    """

    def __init__(self, draft: dict, *, title: str):
        super().__init__(title=title, timeout=FORM_TIMEOUT_SECONDS)
        self.draft = draft
        self.nonce = secrets.token_hex(8)
        self._fed: Optional[dict] = None

    def form_key(self):
        """What this form is about within the draft (a field, a piece), or None."""
        return None

    def text_inputs(self) -> dict:
        """``{attribute name: box}`` for every box this form shows."""
        return {name: box for name, box in vars(self).items()
                if isinstance(box, discord.ui.TextInput)}

    def stamp(self) -> None:
        """Give the form and its boxes the stable ids a restart can read back."""
        key = self.form_key()
        self.custom_id = (
            f"{FORM_PREFIX}:{type(self).__name__}:{self.draft['slot']}:"
            f"{'-' if key is None else key}:{self.nonce}"
        )
        for name, box in self.text_inputs().items():
            box.custom_id = name

    def feed(self, values: dict) -> None:
        """Use these typed values (``{box attribute name: text}``) instead of the boxes'."""
        self._fed = dict(values)

    def typed(self, name: str) -> Optional[str]:
        """What the member typed into box ``name``; None when the form that was
        sent did not have that box."""
        if self._fed is not None:
            value = self._fed.get(name)
            return value if isinstance(value, str) else None
        box = getattr(self, name, None)
        return box.value if isinstance(box, discord.ui.TextInput) else None

    def retry_record(self) -> dict:
        """What was typed, kept so a refused form reopens with it."""
        values = {}
        for name in self.text_inputs():
            value = self.typed(name)
            if value is not None:
                values[name] = value
        return {"form": type(self).__name__, "key": self.form_key(), "values": values}

    async def on_timeout(self) -> None:
        _forget_form(self.nonce)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        off = await embeds_off_notice(interaction.guild.id)
        access = await resolve_access(interaction.guild.id, interaction.user)
        if off is not None:
            await self._refuse(interaction, access, off, keep_typed=False)
            return
        data = copy.deepcopy(self.draft["data"])
        problem = self.apply(data, access, interaction)
        if problem is None:
            problem = self.whole_problem(data, access)
        if problem is not None:
            await self._refuse(interaction, access, problem)
            return
        next_ui = self.next_ui()
        ui = dict(next_ui if next_ui is not None else (self.draft.get("ui") or {}))
        ui.pop("retry", None)
        await _redraw(interaction, self.draft, access, data=data, ui=ui,
                      retry=self.retry_record())

    async def _refuse(self, interaction, access, problem: str, *, keep_typed: bool = True) -> None:
        """Say what is wrong over the draft as it is stored NOW, keeping what was typed
        (``keep_typed=False`` stores nothing at all: embeds are switched off)."""
        current = await drafts.load(self.draft["guild_id"], self.draft["user_id"], self.draft["slot"])
        if current is None:
            await _show_closed(interaction, eb.EXPIRED_TEXT)
            return
        if cb.is_components(current["data"]) != isinstance(self, _ComponentsModal):
            await _show_closed(interaction, OTHER_KIND_CLOSED)
            return
        ui = {**(current.get("ui") or {}), "retry": self.retry_record()} if keep_typed else None
        await _redraw(interaction, current, access, ui=ui, notice=problem)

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
        description = self.typed("description_input") or ""
        if not description.strip():
            # Only spaces or line breaks: Discord would refuse an embed of it.
            description = ""
        if self.keeps_long_description and not description:
            description = self.draft["data"].get("description") or ""
        if description != (self.draft["data"].get("description") or "") and \
                len(description) > access.max_length:
            return (
                f"Your description is {len(description)} characters and your roles allow "
                f"{access.max_length}. Nothing was changed."
            )
        data["title"] = (self.typed("title_input") or "").strip()
        data["description"] = description
        # A form sent without the link box (rebuilt after a restart) keeps the link.
        if self.url_input is not None and self.typed("url_input") is not None:
            url = (self.typed("url_input") or "").strip()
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
        name = (self.typed("name_input") or "").strip()
        icon, problem = _resolve_image(self.typed("icon_input"), current.get("icon") or "", interaction.user)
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
            self.typed("thumbnail_input"), current.get("thumbnail") or "", interaction.user)
        if problem:
            return problem + " Nothing was changed."
        image, problem = _resolve_image(
            self.typed("image_input"), current.get("image") or "", interaction.user)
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
        text = (self.typed("text_input") or "").strip()
        # 'none' removed a footer in the old edit form; it still does.
        if text.lower() == "none":
            text = ""
        icon, problem = _resolve_image(self.typed("icon_input"), current.get("icon") or "", interaction.user)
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
        name = (self.typed("name_input") or "").strip()
        value = (self.typed("value_input") or "").strip()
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

    def form_key(self):
        return self.index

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
        color, problem = _read_color(self.typed("color_input"), access)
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
    if not access.may_use_color(parsed):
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
            pictured = any(
                b.get("thumb") for source in (self.draft["data"], data) for b, *_ in cb.walk(source)
            )
            return (
                f"That would make {pieces} pieces and the builder holds {cb.MAX_PIECES}. "
                "Nothing was changed."
                + (" A picture beside a text counts as 3." if pictured else "")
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
        text = (self.typed("text_input") or "").strip("\n")
        if not text.strip():
            return "A text piece cannot be empty. Nothing was changed."
        thumb = self.current_thumb
        # A form sent without the picture box (rebuilt after a restart) keeps the picture.
        if self.thumb_input is not None and self.typed("thumb_input") is not None:
            thumb, problem = _resolve_image(
                self.typed("thumb_input"), self.current_thumb, interaction.user)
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

    def form_key(self):
        return self.block_id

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
        lines = [line.strip() for line in (self.typed("links_input") or "").splitlines()]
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

    def form_key(self):
        return self.block_id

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
        color, problem = _read_color(self.typed("color_input"), access)
        if problem is not None:
            return problem
        found[0]["color"] = color
        return None

    def form_key(self):
        return self.block_id


# -- presses -----------------------------------------------------------------


def _values(interaction: discord.Interaction) -> list:
    data = interaction.data if isinstance(interaction.data, dict) else {}
    return list(data.get("values") or [])


def _with_ui(draft: dict, **changes) -> dict:
    return {**(draft.get("ui") or {}), **changes}


def _prefill_retry(form: _BuilderModal) -> None:
    """Show what was typed into this same form when it was last refused."""
    retry = (form.draft.get("ui") or {}).get("retry")
    if not isinstance(retry, dict):
        return
    if retry.get("form") != type(form).__name__ or retry.get("key") != form.form_key():
        return
    values = retry.get("values") if isinstance(retry.get("values"), dict) else {}
    boxes = form.text_inputs()
    for name, value in values.items():
        box = boxes.get(name)
        if box is None or not isinstance(value, str):
            continue
        # Discord refuses a form whose box starts with more than it can hold.
        # A box without a limit of its own holds Discord's 4000.
        if len(value) > (box.max_length if box.max_length is not None else 4000):
            continue
        box.default = value or None


async def _send_form(interaction: discord.Interaction, form: _BuilderModal) -> None:
    """Every builder form is sent through here: what was typed into it last
    time it was refused, the ids a restart can read back, and the record that
    this process still holds the form."""
    _prefill_retry(form)
    form.stamp()
    _remember_form(form.nonce)
    await interaction.response.send_modal(form)


async def _open_form(interaction, draft, access, feature: Optional[str], modal_cls, *args) -> None:
    if feature is not None and not access.has(feature):
        await _redraw(interaction, draft, access,
                      notice=f"Your roles no longer include: {eb.GATED_PARTS[feature]}.")
        return
    await _send_form(interaction, modal_cls(draft, access, *args))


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


async def _press_channel(interaction, draft, access):
    """Open or close the channel picker of a new message."""
    if eb.is_edit(draft):
        await _redraw(interaction, draft, access)
        return
    open_now = (draft.get("ui") or {}).get("panel") == "channel"
    await _redraw(interaction, draft, access,
                  ui=_with_ui(draft, panel=None if open_now else "channel", chpage=None))


async def _press_channel_select(interaction, draft, access):
    """Keep the channel that was picked, if this person may post there right now."""
    if eb.is_edit(draft):
        await _redraw(interaction, draft, access)
        return
    values = _values(interaction)
    if not values or not str(values[0]).isdigit():
        await _redraw(interaction, draft, access, notice=TARGET_GONE)
        return
    _channel, problem = await _post_target(interaction, {**draft, "channel_id": str(values[0])})
    if problem is not None:
        await _redraw(interaction, draft, access, notice=problem)
        return
    await _redraw(interaction, draft, access, channel_id=str(values[0]),
                  ui=_with_ui(draft, panel=None, chpage=None))


async def _turn_channel_page(interaction, draft, access, step: int) -> None:
    if eb.is_edit(draft):
        await _redraw(interaction, draft, access)
        return
    target, _rights = await _target_on_screen(
        interaction, {**draft, "ui": _with_ui(draft, panel="channel")}, access)
    page, _pages = eb.channel_page(draft, target)
    await _redraw(interaction, draft, access,
                  ui=_with_ui(draft, panel="channel", chpage=max(0, page + step)))


async def _press_channel_previous(interaction, draft, access):
    await _turn_channel_page(interaction, draft, access, -1)


async def _press_channel_next(interaction, draft, access):
    await _turn_channel_page(interaction, draft, access, 1)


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
    if not access.may_use_color(value):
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
    await _send_form(interaction, ColorModal(draft, access))


async def _press_color_default(interaction, draft, access):
    data = copy.deepcopy(draft["data"])
    data["color"] = None
    await _redraw(interaction, draft, access, data=data)


async def _fetch_target(interaction, draft) -> tuple[Optional[discord.Message], Optional[str]]:
    """The posted message an edit draft belongs to, or why it cannot be reached."""
    client = interaction.client
    noun = "message" if cb.is_components(draft["data"]) else "embed"
    # Each of these is for good: only closing the builder is left to do.
    close = " Press **Discard** to close this builder."
    try:
        channel_id, message_id = int(draft["channel_id"]), int(draft["slot"])
        channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
        message = await channel.fetch_message(message_id)
    except (TypeError, ValueError, discord.NotFound):
        return None, f"That {noun} is no longer there, so there is nothing to change." + close
    except discord.Forbidden:
        return None, f"I can no longer see the channel that {noun} is in." + close
    except discord.HTTPException as e:
        # Passing, so the member is asked to try again rather than to close.
        logger.error(f"Could not fetch the {noun} being edited by {who(interaction)}: {e}", exc_info=True)
        return None, f"The {noun} could not be loaded just now. Please try again.\n\n{SUPPORT_LINE}"
    # The draft is only ever started by /embed edit on a message of this
    # server; asked again here so a stored channel id can never reach across.
    if getattr(message.guild, "id", None) != interaction.guild.id:
        return None, f"That {noun} is not in this server." + close
    if cb.is_components(draft["data"]):
        if message.author.id != client.user.id:
            return None, "That message is no longer one of mine." + close
        if editable_kind(message) != cb.KIND:
            return None, "That message now holds parts this builder cannot change." + close
        return message, None
    if message.author.id != client.user.id or not message.embeds:
        return None, "That message is no longer one of my embeds." + close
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
    await _show(interaction, **await _render(interaction, restarted, access))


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
    if not eb.is_edit(draft):
        # /embed edit never asked for these, so Save does not either.
        if not await has_embed_access(interaction) or not access.has("basic_embed"):
            return NO_ACCESS_NOTICE
    elif not eb.has_content(shown):
        return (
            "There is nothing left in this embed. Add a title, a description, a field or "
            "an image before saving."
        )
    return (
        eb.post_problem(shown)
        or eb.description_problem(shown, draft.get("base") or eb.empty_data(), access.max_length)
    )


def _send_failure(e: BaseException, *, editing: bool, components: bool,
                  where: str = "this channel") -> tuple[str, bool]:
    """``(notice, ends with the support line)`` for a Post or Save that failed.
    ``where`` is the channel a Post was going to.

    A refusal by Discord (400) is the member's to fix and names the part; any
    other failure may or may not have landed, so the member is told to look
    before pressing again, and only those carry the support line.
    """
    if isinstance(e, discord.Forbidden):
        if editing:
            return "I don't have permission to edit that message.", False
        if components:
            return f"I don't have permission to send messages in {where}.", False
        return f"I don't have permission to send embeds in {where}.", False
    done = "changed" if editing else "posted"
    if _is_refusal(e):
        return f"{_discord_said(e)} Nothing was {done}. Fix that part and press again.", False
    button = "**Save changes**" if editing else "**Post**"
    return (
        "Something went wrong while sending. It may or may not have gone through: "
        f"check {'the channel' if where == 'this channel' else where} before pressing "
        f"{button} again.",
        True,
    )


async def _hand_back(interaction, draft: dict, access: BuilderAccess, base: dict,
                     e: BaseException, *, editing: bool, channel=None) -> None:
    """After a failed Post or Save: put the claimed draft back and say why.
    If the draft cannot be put back either, the builder closes saying so."""
    components = cb.is_components(draft["data"])
    what = "Components message" if components else "embed"
    if isinstance(e, discord.Forbidden):
        pass
    elif _is_refusal(e):
        logger.warning(f"Discord refused a {what} built by {who(interaction)}: {e}")
    else:
        logger.error(f"Sending a {what} built by {who(interaction)} failed: {e!r}", exc_info=e)
    notice, support = _send_failure(e, editing=editing, components=components,
                                    where=_where(interaction, channel) or "this channel")
    tail = f"\n\n{SUPPORT_LINE}" if support else ""
    try:
        # The claim took the draft out of storage.
        restored = await drafts.start(
            draft["guild_id"], draft["user_id"], draft["slot"],
            data=draft["data"], base=base, channel_id=draft.get("channel_id"),
        )
        restored = await drafts.update(restored, ui=draft.get("ui") or {}) or restored
    except Exception as restore_error:
        logger.error(f"Could not put a builder draft back after a failed send by {who(interaction)}: "
                     f"{restore_error!r}",
                     exc_info=restore_error)
        await _show_closed(interaction, notice + " Your unfinished work could not be kept." + tail)
        return
    await _show(interaction, **await _render(interaction, restored, access, notice=notice + tail))


def _where(interaction, channel) -> Optional[str]:
    """``<#id>`` of the channel a new message went to, or None for the one the builder
    is open in."""
    if channel is None or channel.id == interaction.channel_id:
        return None
    return f"<#{channel.id}>"


async def _grant_edit_right(interaction, message, *, components: bool, channel=None) -> str:
    """Store the hour to edit; the closing text of a Post says whether it was, and
    where it went when that is not the channel the builder is open in."""
    noun = "Message" if components else "Embed"
    where = _where(interaction, channel)
    posted = f"{noun} posted in {where}." if where else f"{noun} posted."
    try:
        await edit_rights.grant(message.id, interaction.user.id, interaction.guild.id)
    except Exception as e:
        # It is posted; the worst case is asking an admin to change it.
        logger.error(f"Could not store edit rights for message {message.id} for {who(interaction)}: {e}", exc_info=True)
        return (
            f"{posted} It could not be set up for editing, so ask an admin if it "
            "needs a change."
        )
    return f"{posted} You can change it for the next hour with `/embed edit`."


async def _take_draft(interaction, draft, access, *, editing: bool) -> bool:
    """Answer the press (a silent defer) and take the draft out of storage.

    The defer comes first: if it fails, the draft is still stored. False when
    another press took it first; the member has been shown what stands."""
    await interaction.response.defer()
    # Taking the draft is what makes two presses of this button one result.
    if await drafts.claim(draft):
        return True
    current = await drafts.load(draft["guild_id"], draft["user_id"], draft["slot"])
    if current is None:
        await _show_closed(
            interaction,
            "This one was already saved." if editing else "This one was already posted.",
        )
    elif cb.is_components(current["data"]) or not cb.is_components(draft["data"]):
        await _show(interaction, **await _render(
            interaction, current, access, notice=CHANGED_ELSEWHERE_NOTICE))
    else:
        # Never an embed payload on a Components message.
        await _show_closed(interaction, OTHER_KIND_CLOSED)
    return False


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

    # Asked again after the waits above: embeds may have been switched off meanwhile.
    off = await embeds_off_notice(interaction.guild.id)
    if off is not None:
        await _redraw(interaction, draft, access, notice=off)
        return

    channel = None
    if not editing:
        # The last thing asked: the rules for the channel, as they are now.
        channel, problem = await _post_target(interaction, draft)
        if channel is None:
            await _refuse_target(interaction, draft, access, problem)
            return

    if not await _take_draft(interaction, draft, access, editing=editing):
        return
    try:
        if editing:
            # Only the first embed is the builder's; any others stay as posted.
            await message.edit(embeds=[embed, *message.embeds[1:]])
        else:
            message = await _send_new(interaction, channel, embed=embed)
    except Exception as e:
        await _hand_back(interaction, draft, access, base, e, editing=editing, channel=channel)
        return

    from Features.usage_tracking import record_success
    if editing:
        record_success(interaction, "embeds", "edit")
        logger.info(f"Embed {message.id} updated by {interaction.user} ({interaction.user.id})")
        await _show_closed(interaction, "Embed updated.")
        return

    record_success(interaction, "embeds", "create")
    logger.info(f"Embed posted by {interaction.user} ({interaction.user.id}) - message {message.id}")
    await _show_closed(interaction, await _grant_edit_right(
        interaction, message, components=False, channel=channel))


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
    await _send_form(interaction, BlockTextModal(draft, access))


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
    await _send_form(interaction, GalleryModal(draft, access))


async def _press_block_gallery(interaction, draft, access):
    found = cb.selected_block(draft)
    if found is None or found[0].get("type") != "gallery":
        await _redraw(interaction, draft, access, notice="Pick an images piece in the menu first.")
        return
    if not access.has("component_images"):
        await _redraw(interaction, draft, access, notice=_gate_notice("component_images"))
        return
    await _send_form(interaction, GalleryModal(draft, access, found[0]["id"]))


async def _press_block_edit(interaction, draft, access):
    found = cb.selected_block(draft)
    if found is None or found[0].get("type") != "text":
        await _redraw(interaction, draft, access, notice="Pick a text piece in the menu first.")
        return
    await _send_form(interaction, BlockTextModal(draft, access, found[0]["id"]))


async def _add_block(interaction, draft, access, feature: str, kind: str, **fields) -> None:
    if not access.has(feature):
        await _redraw(interaction, draft, access, notice=_gate_notice(feature))
        return
    data = copy.deepcopy(draft["data"])
    block = cb.new_block(data, kind, **fields)
    cb.insert_block(data, block, (draft.get("ui") or {}).get("block"))
    if cb.piece_count(data) > cb.MAX_PIECES:
        if kind == "container" and cb.piece_count(draft["data"]) < cb.MAX_PIECES:
            # One piece of room left: say why a container does not fit in it.
            notice = "A container takes 2 pieces, so it needs 2 free. Remove a piece first."
        else:
            notice = f"The builder holds {cb.MAX_PIECES} pieces. Remove one first."
        await _redraw(interaction, draft, access, notice=notice)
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
    # A container with pieces in it is removed on a second press (owner ruling
    # 2026-12-19). The first press stores which container and the revision
    # the draft has after that write; any change in between asks again.
    ui_now = draft.get("ui") or {}
    found = cb.find(draft["data"], ui_now.get("block"))
    if found is not None and found[0].get("type") == "container" and found[0].get("blocks"):
        block_id = found[0]["id"]
        if ui_now.get("confirm") != [block_id, draft["rev"]]:
            count = len(found[0]["blocks"])
            await _redraw(
                interaction, draft, access,
                ui={**ui_now, "confirm": [block_id, draft["rev"] + 1]},
                notice=(
                    "This container holds 1 piece. Press **Remove** again to delete it and "
                    "that piece." if count == 1 else
                    f"This container holds {count} pieces. Press **Remove** again to delete "
                    "it and them."
                ),
            )
            return

    def remove(block, siblings, index):
        del siblings[index]
        return {"block": None, "panel": None, "confirm": None}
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
    if not access.may_use_color(value):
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
    await _send_form(interaction, ContainerColorModal(draft, access, container["id"]))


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
        if not await has_embed_access(interaction) or not access.has(KIND_FEATURES[cb.KIND]):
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

    # Asked again after the waits above: embeds may have been switched off meanwhile.
    off = await embeds_off_notice(interaction.guild.id)
    if off is not None:
        await _redraw(interaction, draft, access, notice=off)
        return

    channel = None
    if not editing:
        # The last thing asked: the rules for the channel, as they are now.
        channel, problem = await _post_target(interaction, draft)
        if channel is None:
            await _refuse_target(interaction, draft, access, problem)
            return

    if not await _take_draft(interaction, draft, access, editing=editing):
        return
    try:
        posted = cb.build_posted_view(shown)
        # Decided now, from this press, never from the draft (owner ruling 2026-12-28):
        # a mention the member may not ping is posted and notifies nobody.
        rights = (
            await mention_rights(interaction, message.channel.id) if editing
            else await mention_rights(interaction, target=channel)
        )
        allowed = _allowed_mentions(cb.posted_mentions(shown, rights))
        if editing:
            await message.edit(view=posted, allowed_mentions=allowed)
        else:
            message = await _send_new(interaction, channel, view=posted, allowed_mentions=allowed)
    except Exception as e:
        await _hand_back(interaction, draft, access, base, e, editing=editing, channel=channel)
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
    await _show_closed(interaction, await _grant_edit_right(
        interaction, message, components=True, channel=channel))


async def _press_kind(interaction, action: str) -> None:
    """A press on the chooser: open the builder for the kind that was picked."""
    off = await embeds_off_notice(interaction.guild.id)
    if off is not None:
        await _show_closed(interaction, off)
        return
    kind = cb.KIND if action == "kcmp" else "embed"
    guild_id, user_id = interaction.guild.id, interaction.user.id
    access = await resolve_access(guild_id, interaction.user)
    answered, draft = await _load_or_slow(interaction, guild_id, user_id, NEW_SLOT)
    if answered:
        return
    if draft is not None and _has_work(draft["data"]):
        # An older copy of the chooser: the work under way wins, and the
        # member who picked the other kind is told how to get to it.
        under_way = _kind(draft)
        notice = OTHER_WORK_NOTICES[under_way] if under_way != kind else _resumed_notice(draft)
        await _show(interaction, **await _render(interaction, draft, access, notice=notice))
        return
    if not access.has(KIND_FEATURES[kind]):
        if not allowed_kinds(access):
            await _show_closed(interaction, "Your roles no longer include embed creation.")
            return
        await _show(interaction, content=CHOOSER_TEXT + "\n\nYour roles do not include that one.",
                    embeds=[], view=chooser_view(access))
        return
    # A channel already picked stays picked when only the kind is chosen anew.
    draft = await drafts.start(guild_id, user_id, NEW_SLOT, data=_empty(kind),
                               channel_id=(draft or {}).get("channel_id"))
    await _show(interaction, **await _render(interaction, draft, access))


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
    "bchan": _press_channel,
    "bchsel": _press_channel_select,
    "bchprev": _press_channel_previous,
    "bchnext": _press_channel_next,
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
    "chan": _press_channel,
    "chsel": _press_channel_select,
    "chprev": _press_channel_previous,
    "chnext": _press_channel_next,
    "post": _press_post,
    "reset": _press_reset,
    "close": _press_close,
}


#: The presses that still work while embeds are switched off: Discard only closes the
#: member's own builder, nothing is posted or changed on the server.
_PRESSES_WHILE_OFF = frozenset({"close", "bclose"})


_FORMS = {
    cls.__name__: cls for cls in (
        TextModal, AuthorModal, ImagesModal, FooterModal, FieldModal, ColorModal,
        BlockTextModal, GalleryModal, ContainerColorModal,
    )
}
#: The piece type a keyed Components form works on.
_FORM_PIECE = {BlockTextModal: "text", GalleryModal: "gallery", ContainerColorModal: "container"}


def parse_form_id(raw: str) -> Optional[tuple[str, str, Optional[str], str]]:
    """``(form class name, slot, key or None, nonce)`` of a builder form, or None."""
    parts = (raw or "").split(":")
    if len(parts) != 5 or parts[0] != FORM_PREFIX or not all(parts[1:]):
        return None
    name, slot, key, nonce = parts[1:]
    if name not in _FORMS:
        return None
    return name, slot, (None if key == "-" else key), nonce


def _typed_values(node, found: Optional[dict] = None) -> dict:
    """``{box id: text}`` from a form submit's components. Discord sends the
    boxes inside action rows or label wrappers, so every level is searched."""
    found = {} if found is None else found
    if isinstance(node, dict):
        if isinstance(node.get("custom_id"), str) and isinstance(node.get("value"), str):
            found[node["custom_id"]] = node["value"]
        for value in node.values():
            _typed_values(value, found)
    elif isinstance(node, list):
        for value in node:
            _typed_values(value, found)
    return found


def _rebuild_form(cls, draft: dict, access: BuilderAccess, key: Optional[str]) -> _BuilderModal:
    """The form ``cls`` for ``key`` built from the draft as stored now.
    Raises LookupError when what it was about is gone."""
    data = draft["data"]
    if cls is FieldModal:
        if key is None:
            return cls(draft, access)
        index = int(key)
        if not 0 <= index < len(data.get("fields") or []):
            raise LookupError(key)
        return cls(draft, access, index)
    if cls in _FORM_PIECE:
        if key is None and cls is not ContainerColorModal:
            return cls(draft, access)
        found = cb.find(data, key)
        if found is None or found[0].get("type") != _FORM_PIECE[cls]:
            raise LookupError(key)
        return cls(draft, access, key)
    if key is not None:
        raise LookupError(key)
    return cls(draft, access)


async def _submit_unknown_form(interaction: discord.Interaction, name: str, slot: str,
                               key: Optional[str]) -> None:
    """A form this process did not send (a restart came between, or it timed
    out): build it again from the stored draft and run the usual submit."""
    cls = _FORMS[name]
    if issubclass(cls, _ComponentsModal):
        _mark_v2(interaction)
    answered, draft = await _load_or_slow(interaction, interaction.guild.id, interaction.user.id, slot)
    if answered:
        return
    if draft is None:
        await _show_closed(interaction, eb.EXPIRED_TEXT)
        return
    access = await resolve_access(interaction.guild.id, interaction.user)
    if cb.is_components(draft["data"]) != issubclass(cls, _ComponentsModal):
        await _show_closed(interaction, OTHER_KIND_CLOSED)
        return
    try:
        form = _rebuild_form(cls, draft, access, key)
    except (LookupError, ValueError, TypeError):
        await _redraw(interaction, draft, access, notice=FORM_GONE_NOTICE)
        return
    data = interaction.data if isinstance(interaction.data, dict) else {}
    form.feed(_typed_values(data.get("components") or []))
    await form.on_submit(interaction)


async def dispatch_builder_interaction(interaction: discord.Interaction) -> None:
    """``on_interaction`` listener: answer a press on an embed builder, and a
    builder form that no form object of this process is waiting for."""
    if interaction.type == discord.InteractionType.modal_submit:
        await _dispatch_form(interaction)
        return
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
        answered, draft = await _load_or_slow(interaction, interaction.guild.id,
                                              interaction.user.id, slot)
        if answered:
            return
        if draft is None:
            await _show_closed(interaction, eb.EXPIRED_TEXT)
            return
        off = (
            None if action in _PRESSES_WHILE_OFF else await embeds_off_notice(interaction.guild.id)
        )
        access = await resolve_access(interaction.guild.id, interaction.user)
        if cb.is_components(draft["data"]) != from_components:
            # A copy of the builder for the other kind than the one stored
            # now. It must not act on a draft it does not show. An embed copy
            # can become the Components builder; the reverse is not possible.
            if from_components:
                await _show_closed(interaction, OTHER_KIND_CLOSED)
            else:
                await _show(interaction, **await _render(
                    interaction, draft, access, notice=OTHER_KIND_NOTICE))
            return
        if off is not None:
            await _redraw(interaction, draft, access, notice=off)
            return
        await press(interaction, draft, access)
    except Exception as e:
        await send_unexpected_failure(interaction, e, f"embed builder press {action!r}")


async def _dispatch_form(interaction: discord.Interaction) -> None:
    data = interaction.data if isinstance(interaction.data, dict) else {}
    parsed = parse_form_id(data.get("custom_id", ""))
    if parsed is None or interaction.guild is None:
        return
    name, slot, key, nonce = parsed
    if nonce in _live_forms:
        # The form object this process sent answers it itself.
        return
    try:
        await _submit_unknown_form(interaction, name, slot, key)
    except Exception as e:
        await send_unexpected_failure(interaction, e, f"embed builder form {name!r}")


__all__ = [
    "AuthorModal", "BlockTextModal", "ColorModal", "ContainerColorModal", "FieldModal",
    "FooterModal", "GalleryModal", "ImagesModal", "TextModal", "allowed_kinds", "chooser_view",
    "dispatch_builder_interaction", "editable_kind", "mention_rights", "open_create", "open_edit",
    "parse_form_id", "resolve_access",
]
