"""The Info Board's publishing screen without the screen (2026-12-31): what it says about the
board's message, which buttons it has, what is checked and what follows a step.

The admin panel (``admin/actions/board_content.py``) and the dashboard
(``dashboard/routers/builder.py``) both draw and run this, so the two cannot differ.
What happens on Discord is ``board_posting.py``'s; each side hands in its own ``BoardPoster``.
No discord and no ``db_manager`` here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from Features.Board import board_posting as posting
from Features.Board.board_posting import BoardPoster, Place, Result
from Features.Board.board_schema import validate_board_schema
from storage.publishing import Action, Item, State
from storage.settings.layout import readout

UPDATE_BUTTON = "Update message"
POST_BUTTON = "Post message"
MOVE_BUTTON = "Move message"

#: The steps that change no state, by the action the change history stores.
UPDATE_STEP = "board_message_update"
REMOVE_STEP = "board_message_remove"

PICK_TO_POST = "Post the board in..."
PICK_TO_MOVE = "Move the board to..."


@dataclass(frozen=True)
class Button:
    key: str                        # UPDATE_STEP or REMOVE_STEP
    label: str


@dataclass(frozen=True)
class Screen:
    """What is shown beside the board's state. ``members_see`` None: the state's own sentence."""

    text: str
    members_see: Optional[str] = None
    placeholder: Optional[str] = None             # of the channel pick; None: nothing to pick
    buttons: tuple[Button, ...] = ()
    #: Something to put right or to pick now: the dashboard then shows it without being asked.
    attention: bool = False


def _where(messages) -> str:
    return ", ".join(dict.fromkeys(f"<#{m.channel_id}>" for m in messages))


# -- what the screen shows ---------------------------------------------------------------


async def screen(poster: BoardPoster, item: Item, picked: Optional[str]) -> Screen:
    place = await poster.look()
    if item.live is None:
        return _not_published(item, place, picked)

    here = place.here
    buttons, lines, members_see = [], [], None
    waits = (" There are unpublished changes: members do not see the draft until you publish it."
             if item.has_draft else "")
    if here is None:
        label = POST_BUTTON
        target = picked or place.stored.channel_id
        members_see = ("The info board is published, but only an old copy of it is up, which may "
                       f"show an older version.{waits}" if place.up else
                       "The info board is published, but it is not posted in any channel, so members "
                       f"do not see it.{waits}")
        lines.append(f"Press **{POST_BUTTON}** to post it in <#{target}>." if target else
                     f"Pick a channel below, then press **{POST_BUTTON}**.")
    else:
        label = UPDATE_BUTTON
        lines.append(f"**{readout('board_settings', 'posted_in')}:** <#{here.channel_id}> - [jump]({poster.link(here)})")
        if place.stored.out_of_date:
            members_see = ("The info board is published, but its message was not updated and still "
                           f"shows an older version. Press **{UPDATE_BUTTON}** to try again.{waits}")
        if picked not in (None, here.channel_id):
            label = MOVE_BUTTON
            lines.append(f"Press **{MOVE_BUTTON}** to move it to <#{picked}>. The old message is "
                         "removed." + (" Publishing the changes moves it too." if item.has_draft else ""))
    buttons.append(Button(UPDATE_STEP, label))
    copies = [m for m in place.up if m != here]
    if copies:
        lines.append(f"An old copy is still in {_where(copies)}. Press "
                     f"**{posting.REMOVE_OLD_BUTTON}** to remove it.")
        buttons.append(Button(REMOVE_STEP, posting.REMOVE_OLD_BUTTON))
    return Screen("\n".join(lines), members_see, PICK_TO_POST if here is None else PICK_TO_MOVE,
                  tuple(buttons), attention=members_see is not None or bool(copies))


def _not_published(item: Item, place: Place, picked: Optional[str]) -> Screen:
    buttons, members_see = (), None
    if place.up:
        members_see = (f"The info board is not published, but its message is still in "
                       f"{_where(place.up)}. Its buttons give nothing. Press "
                       f"**{posting.REMOVE_BUTTON}** to remove it.")
        buttons = (Button(REMOVE_STEP, posting.REMOVE_BUTTON),)
    if item.state is State.EMPTY:
        return Screen("", members_see, None, buttons, attention=bool(place.up))
    target = picked or place.stored.channel_id
    text = (f"It will be posted in <#{target}>." if target else
            "Pick the channel it will be posted in, then publish it.")
    return Screen(text, members_see, PICK_TO_POST, buttons, attention=bool(place.up) or not target)


# -- the checks --------------------------------------------------------------------------


async def refusal_to_go_live(poster: BoardPoster, content: Any, picked: Optional[str]) -> Optional[str]:
    """What can be known before the state is written: afterwards the board counts as published
    whether or not it can be posted. The role buttons are each side's own check before this."""
    ok, why = validate_board_schema(content)
    if not ok:
        return f"The saved board layout is invalid: {why}"
    return await poster.refusal(picked)


async def refusal_to_leave(poster: BoardPoster, action: Action) -> Optional[str]:
    """A Clear forgets the board, so its message has to be gone first. A Recall always goes."""
    if action is not Action.CLEAR:
        return None
    up = (await poster.look()).up
    if not up:
        return None
    return (f"The board's message is still in {_where(up)}. Press "
            f"**{posting.REMOVE_BUTTON}** first: once the board is cleared, nothing here "
            "would know about that message any more.")


# -- what follows a step -----------------------------------------------------------------


async def follow(poster: BoardPoster, action: Action, done: str, picked: Optional[str]) -> Optional[Result]:
    """Put the message right after ``action``, which is saved and called ``done``. None: nothing
    to do."""
    if action is Action.CLEAR:
        return None
    if action is Action.RECALL:
        result = await poster.take_down(recalling=True)
        if result.ok:
            return Result(True, done, result.text)
        if result.overtaken:
            return result
        return Result(False, "Recalled, but its message is still up",
                      f"The board's buttons give nothing any more. {result.text}", result.unexpected)
    result = await poster.show(picked)
    if result.ok:
        return Result(True, done, result.text)
    if result.overtaken:
        return Result(False, posting.NOT_POSTED, result.text, result.unexpected)
    return Result(False, f"{done}, but its message was not updated",
                  f"The info board is published, but Discord does not show it yet. {result.text}\n\n"
                  "This screen has a button to try again.", result.unexpected)
