# ---------------------------------------------------------------------------
# VENDORED from admin_engine/ - DO NOT EDIT HERE.
# Edit the master at <repo-root>/admin_engine/ and run:
#     python tools/sync_admin_engine.py
# Drift is enforced by:  python tools/sync_admin_engine.py --check
# ---------------------------------------------------------------------------
"""
admin_engine - one panel screen to publish and recall content an admin builds (2026-12-30).

Opt-in: only a bot that imports this module uses it, and that bot needs the storage engine's
``storage.publishing`` package, which holds the states, the writes and the words. It takes the
place of a ``kind="file_upload"`` node whose upload was live at once: here an upload is a
draft, and members see it when an admin publishes it.

    from admin.publishing_flow import PublishedContent, publishing_node

    GUIDE = PublishedContent(
        name="the guide",                       # as it reads inside a sentence
        file_name="guide",
        spec=PublishSpec(live="guide_data", draft="guide_draft",
                         last="guide_last_published", meta="guide_publishing"),
        collection=lambda: db_manager.get_collection_manager("guides").collection,
        key=lambda guild_id: {"guild_id": str(guild_id)},
        also=lambda guild_id, step, actor: {"updated_at": int(time.time())},
        normalize=normalize_pages, schema_validator=validate_guide_schema,
        go_live_check=check_roles, upload_advice=check_roles,
        template_data=guide_template, starter=default_guide, after=drop_guide_caches,
    )
    NODE = publishing_node(GUIDE, key="guide_upload", label="Guide", description="...")

**A menu that locks or hides its settings** while a feature is off (``permission_lock``) covers
this node like any setting, and then Recall and Clear are out of reach. Give the node
``permission_switch="<that master switch>"``: such a child is never locked or hidden. Without
it that lock refuses Upload, Publish and Restore here as it refuses any other save. To refuse
them while a feature is off all the same, set ``PublishedContent.lock_setting``;
Recall and Clear are always allowed.

**Content that also has to be put somewhere** (a message to post, a page to push) takes four
more fields, all off by default: ``own_items`` draws items of the bot's own on the screen (a
picker, ``OwnStep`` buttons that repeat what follows a step), ``leave_check`` may refuse a
Recall or a Clear, and ``after`` may answer an ``Outcome`` that says the rest went wrong. The
state is always written first; the screen then offers whatever ``own_items`` answers for what
is stored now, so a step that failed can be tried again.

**What a press works on.** Every button carries the ``version`` of the item it was drawn with.
A press reads the item again and stops with the conflict sentence unless it is still that
version, and the write itself is guarded by that reading.

Logs hold the kind of an error and where it was raised, never its text, the content or a
member's id. The panel is ephemeral, so the mention of who did the last step notifies nobody.
"""

from __future__ import annotations

import io
import json
import logging
import traceback
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from itertools import count
from typing import Any, Optional, Union

import discord
from storage import publishing as store
from storage.error_text import describe_error
from storage.publishing import (
    Action,
    Item,
    PublishConflict,
    PublishingError,
    PublishSpec,
    State,
    action_label,
)

from .flow import PanelFlow
from .permission_checks import (
    LOCKED_TITLE,
    _seam_binding,
    lock_save_refusal,
    permission_manifest,
    usable_grant_link,
    with_grant_sentence,
)
from .views.base import (
    AdminLayoutBuilder,
    build_failure_notice_layout,
    build_notice_layout,
    cid,
    editable_container,
    readonly_container,
    with_support_line,
)
from .views.panel_engine import (
    EMPTY,
    ActionContext,
    PanelFileUploadModal,
    PanelNode,
    _effective_label,
)
from .views.panel_views import set_screen_picture

__all__ = ["DRAFT", "STEP_DONE", "Outcome", "OwnItems", "OwnStep", "PublishedContent",
           "publishing_node"]

logger = logging.getLogger("PublishingFlow")

#: The step a saved draft is, beside the four ``Action``s.
DRAFT = "draft"

#: What the change history and the screen call each step.
STEP_DONE = {
    DRAFT: "Draft saved",
    Action.PUBLISH: "Published",
    Action.RECALL: "Recalled",
    Action.RESTORE: "Restored",
    Action.CLEAR: "Cleared",
}

#: The panel row of an item that could not be read: never the word for "nothing saved".
UNREADABLE = "Could not be read"

_STYLES = {
    Action.PUBLISH: discord.ButtonStyle.success,
    Action.RECALL: discord.ButtonStyle.danger,
    Action.RESTORE: discord.ButtonStyle.success,
    Action.CLEAR: discord.ButtonStyle.danger,
}

#: The title of a refused action.
_REFUSED = {
    Action.PUBLISH: "Not published",
    Action.RECALL: "Not recalled",
    Action.RESTORE: "Not restored",
    Action.CLEAR: "Not cleared",
}

#: What a ``file_upload`` node carries and this screen takes from ``PublishedContent`` instead.
_UPLOAD_FIELDS = frozenset({"set_values", "clear_values", "schema_validator", "upload_check",
                            "template_data", "clear_check", "post_save_hook"})

#: Longest text of a bot's own that one notice shows; a message holds 4000 characters.
_MAX_NOTICE = 3500

#: A refusal: ``None`` or ``(True, ...)`` to go ahead, else ``(False, reason)`` or
#: ``(False, reason, grant link or None)``, as ``PanelNode.upload_check`` answers.
Verdict = Optional[tuple]
#: A text to show, alone or with a Grant permissions link.
Told = Union[None, str, tuple]


@dataclass(frozen=True)
class Outcome:
    """What became of the bot's own work: the answer of an ``OwnStep``, and of ``after`` when a
    text is not enough. ``ok=False`` says it did not work (the admin's pick is then kept);
    ``unexpected`` adds the support line, for a failure nobody can put right."""

    title: str
    text: str = ""
    ok: bool = True
    unexpected: bool = False


@dataclass(frozen=True)
class OwnStep:
    """A button that repeats work beside the content and changes neither its state nor its
    version. A press passes the same checks as the engine's own buttons."""

    key: str                                      # the history action; one per screen
    label: str
    # async (interaction, guild, item, pick) -> Outcome. A step that worked is one entry in the
    # change history, under its title: never put content in it.
    run: Callable[..., Awaitable[Outcome]]
    style: discord.ButtonStyle = discord.ButtonStyle.primary
    # A step that shows members something is refused under a lock, as Publish is. False for one
    # that only takes something away.
    shows: bool = True


@dataclass(frozen=True)
class OwnItems:
    """What a bot adds to the screen for the item as it is now."""

    text: str = ""                                # under the status, also beside a question
    # Replaces the sentence on what members see, for when the state alone does not say it.
    members_see: Optional[str] = None
    # One new select menu; what is picked is kept on the screen and handed on as ``pick``.
    picker: Optional[discord.ui.Item] = None
    steps: tuple[OwnStep, ...] = ()               # at most five


@dataclass(frozen=True)
class PublishedContent:
    """What a bot hands in about one kind of content. ``read``, ``save_draft`` and ``move``
    are the only ways the screen reaches the database; a bot may override them in a subclass.
    """

    name: str                                     # "the guide", as it reads mid-sentence
    spec: PublishSpec
    collection: Callable[[], Any]                 # () -> the RAW async collection (may be async)
    key: Callable[[int], Mapping[str, Any]]       # (guild_id) -> the document's key
    # (guild_id, step, actor id) -> fields written in the same update; step is DRAFT or an Action
    also: Optional[Callable[[int, str, int], Mapping[str, Any]]] = None
    file_name: str = "content"                    # downloads are <file_name>_draft.json, ...

    # An uploaded file: schema_validator(parsed), normalize(parsed), then schema_validator again
    # on what will be stored.
    schema_validator: Optional[Callable[[Any], tuple]] = None        # -> (ok, message)
    normalize: Optional[Callable[[Any], Any]] = None
    # async (interaction, guild, content, item) -> Verdict. Asked before a Publish and a
    # Restore; content that is live already is ``item.live``. A check that raises refuses.
    go_live_check: Optional[Callable[..., Awaitable[Verdict]]] = None
    # The same call after a draft was saved: its text is shown and refuses nothing.
    upload_advice: Optional[Callable[..., Awaitable[Told]]] = None

    template_data: Optional[Callable[[], tuple]] = None              # () -> (bytes, filename)
    # () -> content ready to store, offered while nothing is saved (may be async).
    starter: Optional[Callable[[], Any]] = None
    # async (guild, step, item) -> Told or an Outcome, after each step that was saved.
    after: Optional[Callable[..., Awaitable[Union[Told, Outcome]]]] = None
    # async (interaction, guild, action, item) -> Verdict. Asked before a Recall and a Clear; one
    # that raises refuses, so answer None at once for the action it is not about.
    leave_check: Optional[Callable[..., Awaitable[Verdict]]] = None
    # async (guild, item, pick) -> OwnItems, asked for every drawing. With it, every check,
    # ``upload_advice`` and ``after`` also get ``pick=``: the values picked, or ().
    own_items: Optional[Callable[..., Awaitable[OwnItems]]] = None
    # A manifest setting a ``SettingsLock`` covers: Upload, Publish and Restore are refused
    # while its master switch is off or cannot be read, and while no lock covers the setting
    # (a mistake in the bot, logged). None: only the parent menu's own ``permission_lock``.
    lock_setting: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("PublishedContent.name is empty")

    async def _document(self, guild_id: int) -> tuple:
        return await discord.utils.maybe_coroutine(self.collection), self.key(guild_id)

    def _also(self, guild_id: int, step: str, actor: int) -> Optional[Mapping[str, Any]]:
        return None if self.also is None else self.also(guild_id, step, actor)

    async def read(self, guild_id: int) -> Item:
        """The item as stored now, never from a cache. A failed read raises."""
        return await store.read(*await self._document(guild_id), self.spec)

    async def save_draft(self, guild_id: int, item: Item, content: Any, actor: int):
        return await store.save_draft(*await self._document(guild_id), item, content,
                                      actor=actor, also=self._also(guild_id, DRAFT, actor))

    async def move(self, action: Action, guild_id: int, item: Item, actor: int) -> Item:
        """Publish, recall, restore or clear."""
        also = self._also(guild_id, action, actor)
        where = await self._document(guild_id)
        if action is Action.CLEAR:
            return await store.clear(*where, item, also=also)
        transition = {Action.PUBLISH: store.publish, Action.RECALL: store.recall,
                      Action.RESTORE: store.restore}[action]
        return await transition(*where, item, actor=actor, also=also)


def publishing_node(content: PublishedContent, *, key: str, label: str, description: str = "",
                    **fields) -> PanelNode:
    """The ``action`` node of ``content``'s screen. ``fields`` are further ``PanelNode``
    fields: ``inline_action=True`` draws it on an ``inline_pickers`` menu page,
    ``permission_switch`` keeps it reachable under a lock (see the module docstring). A field of
    the ``file_upload`` kind raises: it would never be asked here, and a check that silently
    stops running is a hole."""
    unused = sorted(_UPLOAD_FIELDS & fields.keys())
    if unused:
        raise ValueError(f"{', '.join(unused)} would never run on a publishing screen: "
                         "it takes its checks and hooks from PublishedContent")

    async def _summary(guild_id: int) -> str:
        try:
            item = await content.read(guild_id)
        except Exception as exc:
            _log_failure("read", key, guild_id, exc)
            return UNREADABLE
        return EMPTY if item.state is State.EMPTY else item.label

    async def _values(guild_id: int) -> list:
        summary = await _summary(guild_id)
        return [] if summary == EMPTY else [summary]

    async def _run(cog, interaction: discord.Interaction, guild: discord.Guild,
                   ctx: ActionContext) -> None:
        await _PublishingScreen(cog, guild, ctx, node, content).start(interaction)

    node = PanelNode(key=key, label=label, kind="action", description=description, on_run=_run,
                     get_values=_values, summary_builder=_summary, counts_as_setting=True,
                     **fields)
    return node


# -- helpers -----------------------------------------------------------------------------


def _log_failure(what: str, node_key: str, guild_id: int, exc: BaseException) -> None:
    """What kind of error it was and the line that raised it. Its text can hold content."""
    frames = traceback.extract_tb(exc.__traceback__)
    place = f" at {frames[-1].name}:{frames[-1].lineno}" if frames else ""
    logger.error("Could not %s %s in guild %s (%s%s)", what, node_key, guild_id,
                 describe_error(exc), place)


def _outcome_view(outcome: Outcome) -> discord.ui.LayoutView:
    if outcome.unexpected:
        return build_failure_notice_layout(outcome.title, str(outcome.text)[:_MAX_NOTICE])
    return _notice_view(outcome.title, outcome.text)


def _told(answer: Told) -> Optional[tuple]:
    """``(text, usable link or None)`` of a text, or of a text and a link; None for nothing."""
    text, link = answer if isinstance(answer, tuple) else (answer, None)
    return (str(text), usable_grant_link(link)) if text else None


def _refused(answer: Verdict) -> Optional[tuple]:
    """``(reason, usable link or None)`` when ``answer`` refuses, None when it lets through.
    Only None and an ``ok`` that is True let through; an answer of another shape raises."""
    if answer is None:
        return None
    if not isinstance(answer, tuple) or len(answer) not in (2, 3):
        raise TypeError(f"a check answered {type(answer).__name__}")
    if answer[0] is True:
        return None
    link = answer[2] if len(answer) == 3 else None
    return _told((answer[1] or "It did not pass the check.", link))


def _notice_view(title: str, text: Any, link: Optional[str] = None) -> discord.ui.LayoutView:
    text = str(text)      # a validator may answer an exception
    if len(text) > _MAX_NOTICE:
        text = text[:_MAX_NOTICE - 3] + "..."
    if link is None:
        return build_notice_layout(title, text)
    return build_notice_layout(title, with_grant_sentence(text), link_url=link)


def _as_json(content: Any) -> bytes:
    return json.dumps(content, indent=2, ensure_ascii=False, default=str).encode("utf-8")


def _done(step: str, item: Item) -> str:
    """What the history and the screen call ``step``, the last one done to ``item``. Saving a
    draft equal to the published or recalled copy leaves no draft."""
    return "Draft removed" if step == DRAFT and not item.has_draft else STEP_DONE[step]


def _last_step(item: Item) -> str:
    """Who did the last step and when, or "" when that is not stored. Clear leaves no name,
    so for an empty item the older steps would be misleading."""
    stamps = [(stamp.at or 0, order, step, stamp)
              for order, step in enumerate((DRAFT, Action.PUBLISH, Action.RECALL, Action.RESTORE))
              if (stamp := item.stamp(str(step))) is not None]
    if item.state is State.EMPTY or not stamps:
        return ""
    _, _, step, stamp = max(stamps, key=lambda entry: entry[:2])
    who = f" by <@{stamp.by}>" if stamp.by and stamp.by.isascii() and stamp.by.isdigit() else ""
    when = f", <t:{stamp.at}:f> (<t:{stamp.at}:R>)" if stamp.at else ""
    return f"**Last step:** {_done(step, item)}{who}{when}"


def _members_see(item: Item, name: str, has_starter: bool) -> str:
    """What members see now, and whether anything waits to be published."""
    if item.state is State.PUBLISHED:
        return f"Members see the published version of {name}. There are no unpublished changes."
    if item.state is State.PUBLISHED_CHANGES:
        return (f"Members see the published version of {name}. There are unpublished changes: "
                "members do not see the draft until you publish it.")
    if item.state is State.RECALLED:
        text = (f"Members no longer see {name}. The last published version is kept, so you can "
                "restore it.")
        if item.has_draft:
            text += (" There are unpublished changes: publishing the draft shows members the draft, "
                     "and the last published version is then not kept.")
        return text
    if item.state is State.DRAFT:
        return f"Members do not see {name} yet. The draft waits until you publish it."
    if has_starter:
        return (f"Members do not see {name}. A starter version is ready: publish it as it is, "
                "or upload your own.")
    return f"Members do not see {name}."


def _question(action: Action, item: Item, name: str) -> str:
    draft_stays = " The draft stays as it is." if item.has_draft else ""
    if action is Action.PUBLISH and item.state is State.RECALLED:
        return (f"Members will see the draft of {name}. The last published version is then not "
                "kept, so you can no longer restore it.")
    if action is Action.PUBLISH:
        return (f"Members will see the draft in place of the published version of {name}. "
                "The version they see now is not kept.")
    if action is Action.RECALL:
        return (f"Members will no longer see {name}. The published version is kept, so you can "
                f"restore it.{draft_stays}")
    if action is Action.RESTORE:
        return f"Members will see the last published version of {name} again.{draft_stays}"
    return f"This removes everything that is saved for {name}. This cannot be undone."


# -- the screen --------------------------------------------------------------------------


class _PublishingScreen(PanelFlow):
    """One admin's open screen. ``confirming`` is the action waiting for a yes and the version
    it was asked about; ``note`` is one sentence drawn on the screen until the next press."""

    def __init__(self, cog, guild: discord.Guild, ctx: ActionContext, node: PanelNode,
                 content: PublishedContent):
        super().__init__(cog, guild, ctx, node)
        self.node_key = node.key
        # The section a file_upload node in this place stored its entries under.
        self.audit_section = cog._resolve_section(node, ctx.parent_node)
        self.content = content
        self.name = content.name
        self.note = ""
        self.confirming: Optional[tuple] = None
        self.pick: tuple = ()
        self._drawings = count()
        self._owner = self.items      # one object: an inline page knows its open section by it

    def _log(self, what: str, exc: BaseException) -> None:
        _log_failure(what, self.node_key, self.guild.id, exc)

    @property
    def _picked(self) -> dict:
        """What the hooks of a screen with ``own_items`` get besides their arguments."""
        return {} if self.content.own_items is None else {"pick": self.pick}

    # -- reading ------------------------------------------------------------

    async def _read(self) -> Optional[Item]:
        """The item as stored now, None when it could not be read (logged)."""
        try:
            return await self.content.read(self.guild.id)
        except Exception as exc:
            self._log("read", exc)
            return None

    async def _starter(self) -> Any:
        """The starter content, None when there is none or it could not be made."""
        if self.content.starter is None:
            return None
        try:
            return await discord.utils.maybe_coroutine(self.content.starter)
        except Exception as exc:
            self._log("make the starter of", exc)
            return None

    async def _fresh(self, interaction: discord.Interaction, version: str) -> Optional[Item]:
        """The item as stored now, when it is still the one the pressed button was drawn with.
        None: the admin was answered, and nothing may be written."""
        await self.cog._ack(interaction, self.node_key)
        item = await self._read()
        if item is None:
            await self._failure_notice(
                interaction, "Failed to load",
                f"Could not read {self.name}, so nothing was changed. Please try again in a moment.")
            return None
        try:
            item.require_version(version)
        except PublishConflict as exc:
            await self._draw(interaction, item, note=exc.text(self.name))
            return None
        return item

    # -- drawing ------------------------------------------------------------

    def _button(self, label: str, what: str, style: discord.ButtonStyle, callback,
                version: str = "") -> discord.ui.Button:
        # Discord finds a pressed button by its custom id, so the id names the version: a press
        # on an older screen never lands on the button of a newer one.
        custom_id = cid("publishing", what, self.node.key) + (f":{version[-8:]}" if version else "")
        button = discord.ui.Button(label=label, style=style, custom_id=custom_id)
        button.callback = callback
        return button

    @staticmethod
    def _row(*buttons: discord.ui.Button) -> discord.ui.ActionRow:
        row = discord.ui.ActionRow()
        for button in buttons:
            row.add_item(button)
        return row

    async def items(self) -> list:
        """The screen's items from what is stored now (an inline page redraws with this)."""
        return self._heading() + await self._items(await self._read())

    def _heading(self) -> list:
        """The label and description on an inline page, as its pickers draw theirs; a screen of
        its own has both above its items (``_page``)."""
        if self.ctx.inline_host is None:
            return []
        label = f"**{_effective_label(self.node, self.ctx.is_premium)}**"
        return [discord.ui.TextDisplay("\n".join(filter(None, (label, self.node.description))))]

    async def _items(self, item: Optional[Item]) -> list:
        note = [discord.ui.TextDisplay(f"**{self.note}**")] if self.note else []
        if item is None:
            return [
                *note,
                discord.ui.TextDisplay(with_support_line(
                    f"**Status:** {UNREADABLE}\nWhat is saved for {self.name} could not be read. "
                    "Please try again in a moment.")),
                self._row(self._button("Try again", "reload", discord.ButtonStyle.primary,
                                       self._on_reload)),
            ]
        has_starter = item.state is State.EMPTY and await self._starter() is not None
        own = await self._own(item)
        lines = [f"**Status:** {item.label}",
                 own.members_see or _members_see(item, self.name, has_starter),
                 _last_step(item), own.text]
        items: list = [discord.ui.TextDisplay("\n".join(line for line in lines if line)), *note]
        version = item.version
        asked, about = self.confirming or (None, "")
        if asked is not None and about == version:
            async def _yes(interaction):
                await self._on_yes(interaction, asked, version)

            items += [
                discord.ui.TextDisplay(_question(asked, item, self.name)),
                self._row(
                    self._button(action_label(asked, item.state), f"yes_{asked}", _STYLES[asked],
                                 _yes, version),
                    self._button("Cancel", "cancel", discord.ButtonStyle.secondary,
                                 self._on_reload),
                ),
            ]
            return items

        async def _upload(interaction):
            await self._open_form(interaction, version)

        async def _download(interaction):
            await self._on_download(interaction, version)

        files = [self._button("Upload draft", "upload", discord.ButtonStyle.primary, _upload, version)]
        if has_starter or item.state is not State.EMPTY:
            files.append(self._button("Download", "download", discord.ButtonStyle.secondary,
                                      _download, version))
        if self.content.template_data is not None:
            files.append(self._button("Download Template", "template",
                                      discord.ButtonStyle.secondary, self._on_template))
        items.append(self._row(*files))

        actions = item.actions or ((Action.PUBLISH,) if has_starter else ())
        if actions:
            items.append(self._row(*(self._action_button(a, item.state, version) for a in actions)))
        if own.picker is not None:
            items.append(self._row(self._own_picker(own.picker, version)))
        if own.steps:
            items.append(self._row(*(self._step_button(step, version) for step in own.steps)))
        return items

    async def _own(self, item: Item) -> OwnItems:
        """The bot's own items. A failure leaves them out and says so: the engine's own buttons
        must stay reachable."""
        if self.content.own_items is None:
            return OwnItems()
        try:
            return await self.content.own_items(self.guild, item, self.pick)
        except Exception as exc:
            self._log("draw the bot's own items of", exc)
            return OwnItems(with_support_line(
                "Part of this screen could not be loaded. Open it again in a moment."))

    def _own_picker(self, picker: discord.ui.Item, version: str) -> discord.ui.Item:
        async def _pick(interaction):
            await self._on_pick(interaction, version)

        # A new id for every drawing, or Discord keeps showing an older pick.
        picker.custom_id = cid("publishing", "pick",
                               self.node.key) + f":{version[-8:]}.{next(self._drawings)}"
        picker.callback = _pick
        return picker

    def _step_button(self, step: OwnStep, version: str) -> discord.ui.Button:
        async def _press(interaction):
            await self._on_step(interaction, step, version)

        return self._button(step.label, f"own_{step.key}", step.style, _press, version)

    def _action_button(self, action: Action, state: State, version: str) -> discord.ui.Button:
        async def _press(interaction):
            await self._on_action(interaction, action, version)

        return self._button(action_label(action, state), str(action), _STYLES[action], _press, version)

    async def _page(self, items: list, opening: bool) -> discord.ui.LayoutView:
        """The parent page with ``items`` as this section, or a screen of its own."""
        if self.ctx.inline_host is not None:
            return await self.ctx.inline_host(self._heading() + items, self._owner, opening)
        builder = AdminLayoutBuilder()
        builder.add_header(f"## {_effective_label(self.node, self.ctx.is_premium)}")
        if self.node.description:
            builder.add_item(readonly_container(discord.ui.TextDisplay(self.node.description)))
        builder.add_item(editable_container(*items))
        back_label = self.ctx.back_label or "Back"
        style = (discord.ButtonStyle.danger if back_label == "Close"
                 else discord.ButtonStyle.secondary)
        builder.add_item(self._row(self._button(back_label, "back", style, self._on_back)))
        return set_screen_picture(builder.build(), self.node.picture)

    async def _draw(self, interaction: discord.Interaction, item: Optional[Item], *,
                    note: str = "", confirming: Optional[Action] = None,
                    opening: bool = False) -> None:
        """Draw ``item`` on an interaction that was answered already."""
        self.note = note
        self.confirming = None if confirming is None else (confirming, item.version)
        await self._render(interaction, await self._page(await self._items(item), opening))

    async def start(self, interaction: discord.Interaction) -> None:
        """Open the screen: on the message the press came from, or as a new message 2."""
        if self.ctx.edit or self.ctx.inline_host is not None:
            await self.cog._ack(interaction, self.node_key)
        elif not interaction.response.is_done():
            # The new message is this response, so the panel finds it to close it later.
            self.cog._log_answer_time(interaction, self.node_key)
            await interaction.response.defer(ephemeral=True, thinking=True)
        await self._draw(interaction, await self._read(), opening=True)

    # -- presses that write nothing -----------------------------------------

    async def _on_reload(self, interaction: discord.Interaction) -> None:
        await self.cog._ack(interaction, self.node_key)
        await self._draw(interaction, await self._read())

    async def _on_back(self, interaction: discord.Interaction) -> None:
        if self.ctx.parent_node is not None:
            await self.cog._ack_navigation(interaction, self.ctx.parent_node)
        await self._back_to_parent(interaction)

    async def _on_template(self, interaction: discord.Interaction) -> None:
        await self.cog._ack(interaction, self.node_key)
        await self._send_files(interaction, lambda: [self.content.template_data()])

    async def _on_download(self, interaction: discord.Interaction, version: str) -> None:
        item = await self._fresh(interaction, version)
        if item is None:
            return
        copies = {"draft": item.draft, "published": item.live, "last_published": item.last}
        if item.state is State.EMPTY:
            copies = {"starter": await self._starter()}
        await self._send_files(interaction, lambda: [
            (_as_json(content), f"{self.content.file_name}_{which}.json")
            for which, content in copies.items() if content is not None])

    async def _send_files(self, interaction: discord.Interaction, build: Callable[[], list]) -> None:
        try:
            files = [discord.File(io.BytesIO(data), filename=name) for data, name in build()]
            await interaction.followup.send(files=files, ephemeral=True)
        except Exception as exc:
            self._log("send the file of", exc)
            await self._failure_notice(interaction, "Download failed",
                                       "The file could not be sent. Please try again in a moment.")

    # -- uploading a draft --------------------------------------------------

    async def _open_form(self, interaction: discord.Interaction, version: str) -> None:
        async def _submit(submit: discord.Interaction, attachment: discord.Attachment) -> None:
            await self._on_upload(submit, attachment, version)

        # The form itself checks again that its member still has panel access.
        await interaction.response.send_modal(PanelFileUploadModal(
            title=f"Upload {self.node.label}"[:45], on_submit_callback=_submit))

    async def _content_of(self, interaction: discord.Interaction,
                          attachment: discord.Attachment) -> Optional[tuple]:
        """``(content,)`` ready to store, or None when the file was refused and the admin told."""
        try:
            text = (await attachment.read()).decode("utf-8")
        except UnicodeDecodeError:
            await self._notice(interaction, "Invalid file", "The uploaded file is not valid UTF-8 text.")
            return None
        except Exception as exc:
            self._log("read an upload for", exc)
            await self._failure_notice(interaction, "Upload failed", "Could not read the file.")
            return None
        try:
            content = json.loads(text)
        except (ValueError, RecursionError) as exc:
            why = f": {exc}" if isinstance(exc, json.JSONDecodeError) else "."
            await self._notice(interaction, "Invalid JSON", f"The file is not valid JSON{why}")
            return None
        validate = self.content.schema_validator or (lambda _content: (True, ""))
        try:
            ok, why = validate(content)
            if ok and self.content.normalize is not None:
                content = self.content.normalize(content)
                ok, why = validate(content)
        except Exception as exc:
            self._log("check an upload for", exc)
            await self._failure_notice(
                interaction, "Upload failed",
                "The file could not be checked, so nothing was saved. Please try again in a moment.")
            return None
        if not ok or content is None:
            await self._send_ephemeral(interaction, _notice_view(
                "Invalid file", (not ok and why) or "The file did not pass validation."), "refusal")
            return None
        return (content,)

    async def _on_upload(self, interaction: discord.Interaction, attachment: discord.Attachment,
                         version: str) -> None:
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        await self.cog._ack(interaction, self.node_key)
        if await self._locked(interaction):
            return
        checked = await self._content_of(interaction, attachment)
        if checked is None:
            return
        item = await self._fresh(interaction, version)
        if item is None:
            return
        try:
            saved = await self.content.save_draft(self.guild.id, item, checked[0], interaction.user.id)
        except Exception as exc:
            await self._write_failed(interaction, exc)
            return
        item = saved.item
        if not saved.changed:
            await self._draw(interaction, item,
                             note="This file is the same as what is saved, so nothing changed.")
            return
        notices = await self._went_through(interaction, DRAFT, item)
        note = ""
        if item.has_draft:
            notices += await self._advice(interaction, item)
        else:
            which = "last published" if item.state is State.RECALLED else "published"
            note = f"This file is the same as the {which} version, so there is no draft any more."
        await self._finish(interaction, item, notices, note=note)

    async def _advice(self, interaction: discord.Interaction, item: Item) -> list:
        if self.content.upload_advice is None:
            return []
        try:
            answer = await self.content.upload_advice(interaction, self.guild, item.draft, item,
                                                      **self._picked)
            # A go-live check may be passed here as it is: its refusal is then the advice.
            verdict = isinstance(answer, tuple) and isinstance(answer[0], bool)
            told = _refused(answer) if verdict else _told(answer)
        except Exception as exc:
            self._log("advise on an upload for", exc)
            told = ("It could not be checked for problems.", None)
        if told is None:
            return []
        return [_notice_view(STEP_DONE[DRAFT], f"The draft was saved. Look at this before you "
                                               f"publish it:\n\n{told[0]}", told[1])]

    # -- publish, recall, restore, clear ------------------------------------

    async def _on_action(self, interaction: discord.Interaction, action: Action, version: str) -> None:
        item = await self._fresh(interaction, version)
        if item is None:
            return
        # A first publish replaces nothing, so it goes at once.
        if action is not Action.PUBLISH or item.state in (State.PUBLISHED_CHANGES, State.RECALLED):
            await self._draw(interaction, item, confirming=action)
            return
        await self._run(interaction, action, item)

    async def _on_yes(self, interaction: discord.Interaction, action: Action, version: str) -> None:
        item = await self._fresh(interaction, version)
        if item is not None:
            await self._run(interaction, action, item)

    async def _run(self, interaction: discord.Interaction, action: Action, item: Item) -> None:
        """Do ``action`` on ``item``, the fresh reading the admin's screen was drawn with."""
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        actor = interaction.user.id
        starter = None
        if action in (Action.PUBLISH, Action.RESTORE):
            if await self._locked(interaction):
                return
            content = item.last if action is Action.RESTORE else item.draft
            if action is Action.PUBLISH and item.state is State.EMPTY:
                content = starter = await self._starter()
            if content is not None and not await self._passes(
                    interaction, action, item, self.content.go_live_check, content, item):
                return
        elif not await self._passes(interaction, action, item, self.content.leave_check, action, item):
            return
        notices: list = []
        half_done = None
        try:
            if starter is not None:
                item = (await self.content.save_draft(self.guild.id, item, starter, actor)).item
                half_done = item.version
                notices += await self._went_through(interaction, DRAFT, item)
            item = await self.content.move(action, self.guild.id, item, actor)
        except Exception as exc:
            # A step before this one may have been saved: ``notices`` still belong to it.
            await self._write_failed(interaction, exc, notices, half_done=half_done)
            return
        notices += await self._went_through(interaction, action, item)
        if self.content.own_items is not None:
            # Read again: ``after`` took its time, and the screen must show what is saved now.
            item = await self._read() or item
        await self._finish(interaction, item, notices)

    async def _locked(self, interaction: discord.Interaction) -> bool:
        """Whether a lock refuses new content now; the admin was told. The parent menu's lock
        first, the backstop every engine write path has."""
        refusal = await lock_save_refusal(self.node, self.ctx.parent_node, self.guild)
        if refusal is not None:
            await self._send_ephemeral(interaction, refusal, "refusal")
            return True
        setting = self.content.lock_setting
        if setting is None:
            return False
        text = await self.lock_text(setting, fail_closed=True)
        if text is not None:
            await self._notice(interaction, LOCKED_TITLE, text)
            return True
        # None also means "could not be judged": no lock covers it, or no reader of settings.
        finder = getattr(permission_manifest(), "lock_for", None)
        if (finder is not None and finder(setting) is not None
                and _seam_binding("PERMISSION_VALUES") is not None):
            return False
        logger.error("%s names lock_setting %r, which no lock of the manifest covers or the bot "
                     "has no PERMISSION_VALUES to read", self.node_key, setting)
        await self._failure_notice(
            interaction, "Failed to save",
            f"It could not be checked whether {self.name} may be changed now, so nothing was changed.")
        return True

    async def _passes(self, interaction: discord.Interaction, action: Action, item: Item,
                      check: Optional[Callable[..., Awaitable[Verdict]]], *about: Any) -> bool:
        """Whether the bot's ``check`` lets ``action`` through; if not, the admin was told."""
        if check is None:
            return True
        title = _REFUSED[action]
        try:
            refused = _refused(await check(interaction, self.guild, *about, **self._picked))
        except Exception as exc:
            self._log("check", exc)
            view = build_failure_notice_layout(
                title, f"{self._Name} could not be checked, so nothing was changed. "
                       "Please try again in a moment.")
        else:
            if refused is None:
                return True
            view = _notice_view(title, *refused)
        await self._finish(interaction, item, [view])
        return False

    @property
    def _Name(self) -> str:
        return self.name[:1].upper() + self.name[1:]

    # -- the bot's own items ------------------------------------------------

    async def _on_pick(self, interaction: discord.Interaction, version: str) -> None:
        item = await self._fresh(interaction, version)
        if item is not None:
            self.pick = tuple((interaction.data or {}).get("values") or ())
            await self._draw(interaction, item)

    async def _on_step(self, interaction: discord.Interaction, step: OwnStep, version: str) -> None:
        item = await self._fresh(interaction, version)
        if item is None:
            return
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        if step.shows and await self._locked(interaction):
            return
        try:
            outcome = await step.run(interaction, self.guild, item, self.pick)
            view = _outcome_view(outcome)
        except Exception as exc:
            self._log(f"do a step of its own ({step.key}) on", exc)
            view = build_failure_notice_layout(
                f"{step.label} failed", "Not all of it may have been done. Check what this screen "
                                        "says now before you try again.")
        else:
            if outcome.ok:
                self.pick = ()
                try:
                    await self._after_write(interaction, step.key, None, outcome.title)
                except Exception as exc:
                    self._log(f"finish the bookkeeping ({step.key}) of", exc)
        # Read again: the step took its time, and the screen must offer what is possible now.
        await self._finish(interaction, await self._read(), [view])

    # -- after a write ------------------------------------------------------

    async def _went_through(self, interaction: discord.Interaction, step: str, item: Item) -> list:
        """The bookkeeping of a step that was saved, and the notices the bot has about it.
        Nothing in here can make a saved change look like one that failed."""
        done = _done(step, item)
        try:
            await self._after_write(interaction, str(step), None, done)
        except Exception as exc:
            self._log(f"finish the bookkeeping ({step}) of", exc)
        if self.content.after is None:
            return []
        try:
            answer = await self.content.after(self.guild, step, item, **self._picked)
            outcome = answer if isinstance(answer, Outcome) else None
            told = _told(answer) if outcome is None else None
            if step != DRAFT and (outcome is None or outcome.ok):
                self.pick = ()       # used; a pick whose step failed waits for the next try
            if outcome is not None:
                return [_outcome_view(outcome)]
        except Exception as exc:
            self._log(f"finish what follows a saved step ({step}) of", exc)
            return [build_failure_notice_layout(
                done, f"The change to {self.name} was saved, but what should follow it did not work, "
                      "so it may not show everywhere yet.")]
        return [] if told is None else [_notice_view(done, *told)]

    async def _finish(self, interaction: discord.Interaction, item: Optional[Item], notices: list, *,
                      note: str = "") -> None:
        """Redraw with ``item``, then send ``notices``."""
        try:
            await self._draw(interaction, item, note=note)
        except Exception as exc:
            self._log("redraw", exc)
            notices = [*notices, build_failure_notice_layout(
                "Screen not refreshed", "This screen could not be redrawn. Open it again to see "
                                        "what is saved now.")]
        for view in notices:
            await self._send_ephemeral(interaction, view, "notice")

    async def _write_failed(self, interaction: discord.Interaction, exc: Exception,
                            notices: Optional[list] = None, *,
                            half_done: Optional[str] = None) -> None:
        """Show what is stored now and why the write did not go through. ``half_done`` is the
        version of the starter draft this press saved before the write that failed."""
        notices = list(notices or ())
        item = await self._read()
        note = ""
        if half_done is not None:
            # Each said only while it is true: the publish may have landed with its answer
            # lost, or somebody else may have changed the saved draft meanwhile.
            if item is not None and item.version == half_done:
                note = "The starter version was saved as the draft, but it was not published."
            elif isinstance(exc, PublishConflict):
                note = ("The starter version was saved as the draft, but somebody else changed "
                        "it before it was published. Look at the latest version before you try "
                        "again.")
        if isinstance(exc, PublishingError):
            note = note or exc.text(self.name)
        else:
            self._log("save", exc)
            # Its answer may be all that was lost, so nothing cached is trusted.
            try:
                self.cog._invalidate_guild_caches(self.guild.id)
            except Exception as cache_exc:
                self._log("drop the caches of", cache_exc)
            notices.append(build_failure_notice_layout(
                "Failed to save", f"There was a problem saving {self.name}. Check what this screen "
                                  "says now before you try again."))
        await self._finish(interaction, item, notices, note=note)
