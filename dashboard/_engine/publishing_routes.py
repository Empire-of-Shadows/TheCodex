# VENDORED from dashboard_engine/ - DO NOT EDIT HERE.
# Edit the master at EmpireSystems/dashboard_engine/ and run:
#     python EmpireSystems/tools/sync_dashboard_engine.py
# Drift is enforced by:
#     python EmpireSystems/tools/sync_dashboard_engine.py --check
"""Engine routes to draft, publish and recall content an admin builds (2026-12-31, opt-in).

The dashboard half of ``admin/publishing_flow.py``: the same checks at the same steps, the same
words and the same history actions, over the same ``storage.publishing``. Only a bot that
imports this module uses it, and that bot needs the storage engine's ``storage.publishing``.

    GUIDE = PublishedItem(
        name="the guide", path="guide",        # name as it reads inside a sentence
        spec=PublishSpec(...), collection=db.guides, key=lambda gid: {"guild_id": gid},
        schema_validator=validate, record=write_history_entry,
    )
    add_publishing_routes(router, GUIDE, guild_admin=reader, guild_admin_for_write=writer)

Routes, below ``/guilds/{guild_id}/<path>``:

- ``GET ""``: ``{summary, content, starter, actions, members_see, last_step, page_note}``.
  ``content`` is what an editor opens (the draft, else the published copy, else the recalled
  one, else the starter; null when there is none). ``actions`` is ``[{action, label,
  question}]``: ask ``question`` before sending, null means the action goes at once.
- ``PUT "/draft"`` with ``{content, version}``, ``POST "/publish"``, ``"/recall"``,
  ``"/restore"`` and ``"/clear"`` with ``{version}``: the same fields without ``page_note``,
  plus ``{done, changed, note, notices, advice}``.

``version`` is ``summary.version`` as the page read it. Every write reads the item again and
writes nothing unless it is still that version.

A request that is not carried out answers ``detail`` ``{message, code, summary}`` (``summary``
only where the item was read): 409 ``conflict``; 422 with a ``Refusal`` code of
``storage.publishing``, or ``invalid`` for content the validator refuses; 503 ``unreadable`` or
``unchecked`` (nothing was changed), ``unclear`` (the write failed and may have landed) or
``starter_saved`` (the starter became the draft and was not published). What ``go_live_check``
refuses is a 422 whose ``detail`` is the check's own answer.

**Content that is also put somewhere** (a posted message; opt-in, the panel's ``own_items``).
With ``own_items`` every answer also holds ``own`` ``{text, picker, steps}`` (``picker``
``{placeholder, picked}`` or null, ``steps`` ``[{key, label, danger}]``, and ``attention`` true only
when it must be seen without opening anything), every write takes a
``pick`` (a channel id) and answers ``outcome`` ``{title, text, ok, unexpected}`` or null, and a
check's own refusal also has a ``title`` and the code ``refused``. ``ok`` false on a step that
went through: the state is written, the rest failed. An action's answer also holds ``behind``
``{message, summary}``, when somebody else changed the item while ``after`` ran, or null. Two more
routes:

- ``GET "/own?version=&pick="``: ``{members_see, own}`` after another pick.
- ``POST "/step/{key}"`` with ``{version, pick}`` for each of ``own_steps``: work that changes no
  state and can be repeated. ``{outcome, behind, members_see, own}``; with
  ``behind`` there is no ``own``.

Logs hold the kind of an error and where it was raised, never its text, the content or a
member's id.
"""

from __future__ import annotations

import inspect
import logging
import traceback
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Optional, Union

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from dashboard._engine.discord_cache import _is_snowflake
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

__all__ = ["DRAFT", "STEP_DONE", "Outcome", "OwnItems", "OwnStep", "PublishedItem",
           "add_publishing_routes"]

logger = logging.getLogger("dashboard.publishing_routes")

#: The step a saved draft is, beside the four ``Action``s.
DRAFT = "draft"

#: What the change history and the page call each step (the panel's words, pinned by a test).
STEP_DONE = {
    DRAFT: "Draft saved",
    Action.PUBLISH: "Published",
    Action.RECALL: "Recalled",
    Action.RESTORE: "Restored",
    Action.CLEAR: "Cleared",
}

#: The title of a refused action (the panel's).
_REFUSED = {
    Action.PUBLISH: "Not published",
    Action.RECALL: "Not recalled",
    Action.RESTORE: "Not restored",
    Action.CLEAR: "Not cleared",
}

_CHANGED_MEANWHILE = ("Somebody else changed this meanwhile. Look at the latest version before you go on.")
_OWN_FAILED = "Part of this screen could not be loaded. Open it again in a moment."
_STEP_FAILED = "Not all of it may have been done. Check what this screen says now before you try again."

ADVICE = "The draft was saved. Look at this before you publish it:"

#: None goes ahead; a text, or a mapping holding a ``message``, refuses.
Refusal = Union[None, str, Mapping[str, Any]]


@dataclass(frozen=True)
class Outcome:
    """What became of the bot's own work: the answer of an own step, and of ``after`` when a text
    is not enough. ``ok=False`` says it did not work; ``unexpected`` that nobody can put it right
    from the page. ``title`` is what the change history calls a step that worked."""

    title: str
    text: str
    ok: bool = True
    unexpected: bool = False


@dataclass(frozen=True)
class OwnStep:
    """A button of the bot's own. ``key`` is one of ``PublishedItem.own_steps``."""

    key: str
    label: str
    danger: bool = False


@dataclass(frozen=True)
class OwnItems:
    """What the bot adds to the page. ``members_see`` takes the place of the state's sentence,
    ``placeholder`` offers a channel pick. ``attention``: an admin has to see this now, so a compact
    bar draws it on the page instead of behind its state button."""

    text: str = ""
    members_see: Optional[str] = None
    placeholder: Optional[str] = None
    steps: tuple[OwnStep, ...] = ()
    attention: bool = False


@dataclass(frozen=True)
class PublishedItem:
    """What a bot hands in about one kind of content. Every ``guild_id`` is text."""

    name: str                                     # "the guide", as it reads mid-sentence
    path: str                                     # the address segment, "guide"
    spec: PublishSpec
    collection: Callable[[], Any]                 # () -> the RAW async collection
    key: Callable[[str], Mapping[str, Any]]       # (guild_id) -> the document's key
    # async (session, guild_id, step, words) -> None: one change history entry. Never handed
    # the content.
    record: Callable[..., Awaitable[None]]
    # (guild_id, step, actor id) -> fields written in the same update; step is DRAFT or an Action
    also: Optional[Callable[[str, str, str], Mapping[str, Any]]] = None
    # Asked when a draft is saved: -> (ok, message)
    schema_validator: Optional[Callable[[Any], tuple]] = None
    normalize: Optional[Callable[[Any], Any]] = None
    # async (guild_id, content, item) -> Refusal. Asked before a Publish and a Restore, where a
    # check that raises refuses, and after a draft was saved, where it only advises.
    go_live_check: Optional[Callable[..., Awaitable[Refusal]]] = None
    # () -> content ready to store, offered while nothing is saved (may be async).
    starter: Optional[Callable[[], Any]] = None
    # async (guild_id, step, item) -> None or a text to show, after each step that was saved.
    # An Outcome when it did or did not work.
    after: Optional[Callable[..., Awaitable[Union[None, str, Outcome]]]] = None
    # async (guild_id) -> None or a text the page shows beside the state, read with the item.
    page_note: Optional[Callable[[str], Awaitable[Optional[str]]]] = None
    # async (guild_id, action, item) -> Refusal. Asked before a Recall and a Clear; raising refuses.
    leave_check: Optional[Callable[..., Awaitable[Refusal]]] = None
    # As go_live_check, for a saved draft in its place. None: go_live_check advises.
    draft_advice: Optional[Callable[..., Awaitable[Refusal]]] = None
    # async (guild_id, item, pick) -> OwnItems. With it the checks above and ``after`` also get
    # ``pick=``, the channel id picked on the page or None.
    own_items: Optional[Callable[..., Awaitable[OwnItems]]] = None
    # {key: async (guild_id, item, pick) -> Outcome}: every step own_items may offer.
    own_steps: Mapping[str, Callable[..., Awaitable[Outcome]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("PublishedItem.name is empty")
        if not isinstance(self.path, str) or not self.path or "/" in self.path or "{" in self.path:
            raise ValueError(f"PublishedItem.path is no single address segment: {self.path!r}")
        if self.own_steps and self.own_items is None:
            raise ValueError("PublishedItem.own_steps without own_items")
        for key in self.own_steps:
            if not key or "/" in key or "{" in key:
                raise ValueError(f"PublishedItem.own_steps has no usable key: {key!r}")


class DraftBody(BaseModel):
    content: dict
    version: str
    pick: Optional[str] = None                    # only read for an item with own_items


class StepBody(BaseModel):
    version: str
    pick: Optional[str] = None


# -- the words of the page ---------------------------------------------------------------


def _done(step: str, item: Item) -> str:
    """What the history and the page call ``step``, the last one done to ``item``. Saving a
    draft equal to the published or recalled copy leaves no draft."""
    return "Draft removed" if step == DRAFT and not item.has_draft else STEP_DONE[step]


def _last_step(item: Item) -> Optional[dict]:
    """The last step, who did it and when, or None when that is not stored. Clear leaves no
    name, so for an empty item the older steps would be misleading."""
    stamps = [(stamp.at or 0, order, step, stamp)
              for order, step in enumerate((DRAFT, Action.PUBLISH, Action.RECALL, Action.RESTORE))
              if (stamp := item.stamp(str(step))) is not None]
    if item.state is State.EMPTY or not stamps:
        return None
    _, _, step, stamp = max(stamps, key=lambda entry: entry[:2])
    return {"words": _done(step, item), "by": stamp.by, "at": stamp.at}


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
                "or edit it and save it as a draft.")
    return f"Members do not see {name}."


def _question(action: Action, item: Item, name: str) -> Optional[str]:
    """What to ask before ``action``. None: a first publish replaces nothing, so it goes at once."""
    draft_stays = " The draft stays as it is." if item.has_draft else ""
    if action is Action.PUBLISH:
        if item.state is State.RECALLED:
            return (f"Members will see the draft of {name}. The last published version is then not "
                    "kept, so you can no longer restore it.")
        if item.state is State.PUBLISHED_CHANGES:
            return (f"Members will see the draft in place of the published version of {name}. "
                    "The version they see now is not kept.")
        return None
    if action is Action.RECALL:
        return (f"Members will no longer see {name}. The published version is kept, so you can "
                f"restore it.{draft_stays}")
    if action is Action.RESTORE:
        return f"Members will see the last published version of {name} again.{draft_stays}"
    return f"This removes everything that is saved for {name}. This cannot be undone."


# -- the routes --------------------------------------------------------------------------


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


def _actor(session: Mapping[str, Any]) -> str:
    actor = (session.get("user_data") or {}).get("id") or session.get("user_id")
    if not actor:
        raise HTTPException(status_code=401, detail="Please sign in again.")
    return str(actor)


def _stop(status: int, code: str, message: str, item: Optional[Item] = None) -> HTTPException:
    detail: dict[str, Any] = {"message": message, "code": str(code)}
    if item is not None:
        detail["summary"] = item.summary()
    return HTTPException(status_code=status, detail=detail)


def _refused(answer: Refusal) -> Optional[dict]:
    """The refusal as an answer's ``detail``, None when ``answer`` lets through. Only None lets
    through; an answer of another shape raises."""
    if answer is None:
        return None
    if isinstance(answer, str):
        return {"message": answer or "It did not pass the check."}
    if isinstance(answer, Mapping) and isinstance(answer.get("message"), str):
        return dict(answer)
    raise TypeError(f"a check answered {type(answer).__name__}")


class _Steps:
    """The routes' work for one ``PublishedItem``."""

    def __init__(self, about: PublishedItem):
        self.about = about
        self.name = about.name
        self._Name = about.name[:1].upper() + about.name[1:]

    def _log(self, what: str, guild_id: str, exc: BaseException) -> None:
        """What kind of error it was and the line that raised it. Its text can hold content."""
        frames = traceback.extract_tb(exc.__traceback__)
        place = f" at {frames[-1].name}:{frames[-1].lineno}" if frames else ""
        logger.error("Could not %s %s in guild %s (%s%s)", what, self.about.path, guild_id,
                     describe_error(exc), place)

    # -- reading ------------------------------------------------------------

    def _document(self, guild_id: str) -> tuple:
        return self.about.collection(), self.about.key(guild_id)

    async def _read(self, guild_id: str, otherwise: str) -> Item:
        """The item as stored now, never from a cache. A failed read is a 503."""
        try:
            return await store.read(*self._document(guild_id), self.about.spec)
        except Exception as exc:
            self._log("read", guild_id, exc)
            raise _stop(503, "unreadable", f"Could not read {self.name}{otherwise}. "
                                           "Please try again in a moment.") from None

    async def _fresh(self, guild_id: str, version: str) -> Item:
        """The item as stored now, when it is still the one the page holds."""
        item = await self._read(guild_id, ", so nothing was changed")
        try:
            item.require_version(version)
        except PublishConflict as exc:
            raise _stop(409, exc.code, exc.text(self.name), item) from None
        return item

    async def _starter(self, guild_id: str) -> Any:
        """The starter content, None when there is none or it could not be made."""
        if self.about.starter is None:
            return None
        try:
            return await _maybe_await(self.about.starter())
        except Exception as exc:
            self._log("make the starter of", guild_id, exc)
            return None

    def _picked(self, pick: Optional[str]) -> dict:
        """What the bot's checks and hooks get beside their own arguments."""
        return {} if self.about.own_items is None else {"pick": pick}

    async def _own(self, guild_id: str, item: Item, pick: Optional[str]) -> dict:
        """What the page draws of the bot's own; empty for an item without any."""
        if self.about.own_items is None:
            return {}
        try:
            own = await self.about.own_items(guild_id, item, pick)
            unknown = [step.key for step in own.steps if step.key not in self.about.own_steps]
            if unknown:
                raise KeyError(f"own_items offers steps without a route: {unknown}")
        except Exception as exc:
            self._log("load the bot's own part of", guild_id, exc)
            own = OwnItems(_OWN_FAILED, attention=True)
        drawn: dict[str, Any] = {"own": {
            "text": own.text,
            "picker": None if own.placeholder is None else {"placeholder": own.placeholder, "picked": pick},
            "steps": [{"key": step.key, "label": step.label, "danger": step.danger} for step in own.steps],
        }}
        if own.attention:
            drawn["own"]["attention"] = True
        if own.members_see is not None:
            drawn["members_see"] = own.members_see
        return drawn

    async def _view(self, guild_id: str, item: Item, pick: Optional[str] = None) -> dict:
        """What the page draws."""
        starter = await self._starter(guild_id) if item.state is State.EMPTY else None
        has_starter = starter is not None
        actions = item.actions or ((Action.PUBLISH,) if has_starter else ())
        return {
            "summary": item.summary(),
            "content": starter if has_starter else item.editable,
            "starter": has_starter,
            "actions": [{"action": action.value, "label": action_label(action, item.state),
                         "question": _question(action, item, self.name)} for action in actions],
            "members_see": _members_see(item, self.name, has_starter),
            "last_step": _last_step(item),
            **await self._own(guild_id, item, pick),
        }

    async def show(self, guild_id: str) -> dict:
        view = await self._view(guild_id, await self._read(guild_id, ""))
        note = None
        if self.about.page_note is not None:
            try:
                note = await self.about.page_note(guild_id)
            except Exception as exc:
                self._log("read the note about", guild_id, exc)
        return {**view, "page_note": note}

    # -- checks -------------------------------------------------------------

    def _checked(self, guild_id: str, content: Any) -> Any:
        """The draft to store: normalized, and taken by the validator as sent and as stored. What
        is stored already is not judged again when it goes live, as on the panel: a copy saved
        before a limit was lowered can still be restored."""
        validate = self.about.schema_validator or (lambda _content: (True, ""))
        try:
            ok, why = validate(content)
            if ok and self.about.normalize is not None:
                content = self.about.normalize(content)
                ok, why = validate(content)
        except Exception as exc:
            self._log("check", guild_id, exc)
            raise self._unchecked("saved") from None
        if not ok or content is None:
            raise _stop(422, "invalid", str((not ok and why) or "It did not pass validation."))
        return content

    def _unchecked(self, nothing_was: str) -> HTTPException:
        return _stop(503, "unchecked", f"{self._Name} could not be checked, so nothing was "
                                       f"{nothing_was}. Please try again in a moment.")

    async def _passes(self, guild_id: str, action: Action, check: Optional[Callable[..., Awaitable[Refusal]]],
                      *about: Any, pick: Optional[str]) -> None:
        """Raise unless the bot's ``check`` lets ``action`` through. It fails closed."""
        if check is None:
            return
        try:
            answer = await check(guild_id, *about, **self._picked(pick))
            refused = _refused(answer)
            if refused is not None and isinstance(answer, str) and self.about.own_items is not None:
                refused.update(code="refused", title=_REFUSED[action])
        except Exception as exc:
            self._log("check", guild_id, exc)
            raise self._unchecked("changed") from None
        if refused is not None:
            raise HTTPException(status_code=422, detail=refused)

    async def _advice(self, guild_id: str, item: Item, pick: Optional[str]) -> Optional[dict]:
        """What the check says about a saved draft: shown, and refuses nothing."""
        check = self.about.draft_advice or self.about.go_live_check
        if check is None:
            return None
        try:
            refused = _refused(await check(guild_id, item.draft, item, **self._picked(pick)))
        except Exception as exc:
            self._log("advise on", guild_id, exc)
            refused = {"message": "It could not be checked for problems."}
        return None if refused is None else {"message": ADVICE, "detail": refused}

    # -- writing ------------------------------------------------------------

    async def _save(self, guild_id: str, item: Item, content: Any, actor: str) -> store.SavedDraft:
        return await store.save_draft(*self._document(guild_id), item, content, actor=actor,
                                      also=self._also(guild_id, DRAFT, actor))

    async def _move(self, action: Action, guild_id: str, item: Item, actor: str) -> Item:
        where = self._document(guild_id)
        also = self._also(guild_id, action, actor)
        if action is Action.CLEAR:
            return await store.clear(*where, item, also=also)
        transition = {Action.PUBLISH: store.publish, Action.RECALL: store.recall,
                      Action.RESTORE: store.restore}[action]
        return await transition(*where, item, actor=actor, also=also)

    def _also(self, guild_id: str, step: str, actor: str) -> Optional[Mapping[str, Any]]:
        return None if self.about.also is None else self.about.also(guild_id, step, actor)

    async def _went_through(self, session: dict, guild_id: str, step: str, item: Item,
                            pick: Optional[str] = None) -> list:
        """The bookkeeping of a step that was saved, and what the bot has to say about it: texts,
        or its ``Outcome``.
        Nothing in here can make a saved change look like one that failed."""
        logger.info("%s: %s in guild %s", self.about.path, _done(step, item), guild_id)
        try:
            await self.about.record(session, guild_id, str(step), _done(step, item))
        except Exception as exc:
            self._log(f"record ({step}) of", guild_id, exc)
        if self.about.after is None:
            return []
        try:
            told = await self.about.after(guild_id, step, item, **self._picked(pick))
        except Exception as exc:
            self._log(f"finish what follows a saved step ({step}) of", guild_id, exc)
            told = (f"The change to {self.name} was saved, but what should follow it did not work, "
                    "so it may not show everywhere yet.")
            return [Outcome(_done(step, item), told, ok=False, unexpected=True)
                    if self.about.own_items is not None else told]
        if isinstance(told, Outcome):
            return [told]
        return [str(told)] if told else []

    async def _failed(self, guild_id: str, exc: Exception,
                      half_done: Optional[str] = None) -> HTTPException:
        """Why a write did not go through. ``half_done`` is the version of the starter draft
        this request saved before the write that failed."""
        try:
            now = await store.read(*self._document(guild_id), self.about.spec)
        except Exception as read_exc:
            self._log("read", guild_id, read_exc)
            now = None
        if half_done is not None:
            # Each said only while it is true: the publish may have landed with its answer
            # lost, or somebody else may have changed the saved draft meanwhile.
            if now is not None and now.version == half_done:
                return _stop(503, "starter_saved", "The starter version was saved as the draft, but "
                                                   "it was not published.", now)
            if isinstance(exc, PublishConflict):
                return _stop(409, exc.code, "The starter version was saved as the draft, but "
                                            "somebody else changed it before it was published. Look "
                                            "at the latest version before you try again.", now)
        if isinstance(exc, PublishingError):
            status = 409 if isinstance(exc, PublishConflict) else 422
            return _stop(status, exc.code, exc.text(self.name), now)
        self._log("save", guild_id, exc)
        return _stop(503, "unclear", f"There was a problem saving {self.name}. Check what is saved "
                                     "now before you try again.", now)

    async def _answer(self, guild_id: str, step: str, item: Item, *, changed: bool = True,
                      note: Optional[str] = None, told: Optional[list] = None,
                      advice: Optional[dict] = None, pick: Optional[str] = None) -> dict:
        outcome = next((entry for entry in reversed(told or ()) if isinstance(entry, Outcome)), None)
        if step != DRAFT and (outcome is None or outcome.ok):
            pick = None      # used; a pick whose step failed waits for the next try
        answer = {**await self._view(guild_id, item, pick), "done": _done(step, item),
                  "changed": changed, "note": note,
                  "notices": [entry for entry in told or () if isinstance(entry, str)],
                  "advice": advice}
        if self.about.own_items is not None:
            answer["outcome"] = None if outcome is None else asdict(outcome)
        elif outcome is not None:
            answer["notices"].append(outcome.text)
        return answer

    async def save_draft(self, session: dict, guild_id: str, content: Any, version: str,
                         pick: Optional[str] = None) -> dict:
        actor = _actor(session)
        content = self._checked(guild_id, content)
        item = await self._fresh(guild_id, version)
        try:
            item, changed = await self._save(guild_id, item, content, actor)
        except Exception as exc:
            raise await self._failed(guild_id, exc) from None
        if not changed:
            return await self._answer(guild_id, DRAFT, item, changed=False, pick=pick,
                                      note="This is the same as what is saved, so nothing changed.")
        told = await self._went_through(session, guild_id, DRAFT, item, pick)
        if item.has_draft:
            return await self._answer(guild_id, DRAFT, item, told=told, pick=pick,
                                      advice=await self._advice(guild_id, item, pick))
        which = "last published" if item.state is State.RECALLED else "published"
        return await self._answer(guild_id, DRAFT, item, told=told, pick=pick, note=(
            f"This is the same as the {which} version, so there is no draft any more."))

    async def act(self, session: dict, guild_id: str, action: Action, version: str,
                  pick: Optional[str] = None) -> dict:
        actor = _actor(session)
        item = await self._fresh(guild_id, version)
        starter = None
        if action in (Action.PUBLISH, Action.RESTORE):
            content = item.last if action is Action.RESTORE else item.draft
            if action is Action.PUBLISH and item.state is State.EMPTY:
                content = starter = await self._starter(guild_id)
            if content is not None:
                await self._passes(guild_id, action, self.about.go_live_check, content, item, pick=pick)
        else:
            await self._passes(guild_id, action, self.about.leave_check, action, item, pick=pick)
        told: list = []
        half_done = None
        try:
            if starter is not None:
                item = (await self._save(guild_id, item, starter, actor)).item
                half_done = item.version
                told += await self._went_through(session, guild_id, DRAFT, item, pick)
            item = await self._move(action, guild_id, item, actor)
        except Exception as exc:
            raise await self._failed(guild_id, exc, half_done) from None
        told += await self._went_through(session, guild_id, action, item, pick)
        answer = await self._answer(guild_id, action, item, told=told, pick=pick)
        if self.about.own_items is not None:
            answer["behind"] = await self._behind(guild_id, item)
        return answer

    # -- the bot's own steps ------------------------------------------------

    async def _behind(self, guild_id: str, item: Item) -> Optional[dict]:
        """What to say when somebody else changed ``item`` while the bot's own work ran, which
        takes its time. None when nobody did, or when it cannot be read."""
        try:
            now = await store.read(*self._document(guild_id), self.about.spec)
        except Exception as exc:
            self._log("read", guild_id, exc)
            return None
        return None if now.version == item.version else {
            "message": _CHANGED_MEANWHILE, "summary": now.summary()}

    async def own(self, guild_id: str, version: str, pick: Optional[str]) -> dict:
        return await self._own_view(guild_id, await self._fresh(guild_id, version), pick)

    async def _own_view(self, guild_id: str, item: Item, pick: Optional[str]) -> dict:
        return {"members_see": _members_see(item, self.name, False),
                **await self._own(guild_id, item, pick)}

    async def own_step(self, session: dict, guild_id: str, key: str, version: str,
                       pick: Optional[str]) -> dict:
        """Work that changes no state: one history entry under its outcome's title, only when it
        worked."""
        _actor(session)
        item = await self._fresh(guild_id, version)
        outcome = None
        try:
            outcome = await self.about.own_steps[key](guild_id, item, pick)
            if not isinstance(outcome, Outcome):
                raise TypeError(f"an own step answered {type(outcome).__name__}")
        except Exception as exc:
            self._log(f"do a step of its own ({key}) on", guild_id, exc)
            outcome = None
        else:
            if outcome.ok:
                pick = None
                logger.info("%s: %s in guild %s", self.about.path, key, guild_id)
                try:
                    await self.about.record(session, guild_id, key, outcome.title)
                except Exception as exc:
                    self._log(f"record ({key}) of", guild_id, exc)
        # Read again: the step took its time, and the page must offer what is possible now.
        behind = await self._behind(guild_id, item)
        view = {} if behind else await self._own_view(guild_id, item, pick)
        if outcome is None:
            steps = (view.get("own") or {}).get("steps") or ()
            label = next((step["label"] for step in steps if step["key"] == key), "This step")
            outcome = Outcome(f"{label} failed", _STEP_FAILED, ok=False, unexpected=True)
        return {"outcome": asdict(outcome), "behind": behind, **view}


def _checked_id(guild_id: str) -> str:
    if not _is_snowflake(guild_id):
        raise HTTPException(status_code=400, detail="Invalid server id")
    return str(int(guild_id))


def _checked_pick(pick: Optional[str]) -> Optional[str]:
    if not pick:
        return None
    if len(pick) > 20 or not _is_snowflake(pick) or not int(pick):
        raise HTTPException(status_code=400, detail="Invalid channel id")
    return str(int(pick))


def add_publishing_routes(router: APIRouter, item: PublishedItem, *,
                          guild_admin: Callable[..., Any],
                          guild_admin_for_write: Callable[..., Any]) -> None:
    """Put ``item``'s six routes on the bot's own ``router``, and with ``own_items`` the ones of
    its own part.

    ``guild_admin`` / ``guild_admin_for_write`` are the bot's gates, as dependencies that take
    the ``guild_id`` path parameter, refuse anyone who may not open that server's panel, and
    return the session. The write one must ask Discord now, not a cached answer, and check CSRF
    unless the app does that for every request."""
    steps = _Steps(item)
    base = "/guilds/{guild_id}/" + item.path

    @router.get(base, name=f"read_{item.path}")
    async def read_item(guild_id: str, _session: dict = Depends(guild_admin)) -> dict:
        return await steps.show(_checked_id(guild_id))

    with_pick = item.own_items is not None

    def picked(pick: Optional[str]) -> Optional[str]:
        return _checked_pick(pick) if with_pick else None

    @router.put(f"{base}/draft", name=f"save_{item.path}_draft")
    async def save_draft(guild_id: str, body: DraftBody,
                         session: dict = Depends(guild_admin_for_write)) -> dict:
        return await steps.save_draft(session, _checked_id(guild_id), body.content, body.version,
                                      picked(body.pick))

    def add(action: Action) -> None:
        @router.post(f"{base}/{action.value}", name=f"{action.value}_{item.path}")
        async def act(guild_id: str, body: StepBody,
                      session: dict = Depends(guild_admin_for_write)) -> dict:
            return await steps.act(session, _checked_id(guild_id), action, body.version, picked(body.pick))

    for action in Action:
        add(action)
    if not with_pick:
        return

    @router.get(f"{base}/own", name=f"read_{item.path}_own")
    async def read_own(guild_id: str, version: str, pick: Optional[str] = None,
                       _session: dict = Depends(guild_admin)) -> dict:
        return await steps.own(_checked_id(guild_id), version, _checked_pick(pick))

    def add_own(key: str) -> None:
        @router.post(f"{base}/step/{key}", name=f"{key}_{item.path}")
        async def own_step(guild_id: str, body: StepBody,
                           session: dict = Depends(guild_admin_for_write)) -> dict:
            return await steps.own_step(session, _checked_id(guild_id), key, body.version, picked(body.pick))

    for key in item.own_steps:
        add_own(key)
