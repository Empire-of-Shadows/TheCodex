# ---------------------------------------------------------------------------
# VENDORED from storage_engine/ - DO NOT EDIT HERE.
# Edit the master at <repo-root>/EmpireSystems/storage_engine/ and run:
#     python tools/sync_storage_engine.py
# Drift is enforced by:  python tools/sync_storage_engine.py --check
# ---------------------------------------------------------------------------
"""The plain words of publishing and recalling, for the admin panel and the dashboard alike.

One home, so both sides say the same thing. No sentence names what kind of content it is
about: a bot passes the item's own name (``name="the welcome page"``) where one is used.
"""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "Action",
    "CONFLICT",
    "Refusal",
    "State",
    "action_label",
    "sentence",
    "state_label",
]


class State(StrEnum):
    """What an item is, worked out from which copies are stored; never stored itself."""

    EMPTY = "empty"
    DRAFT = "draft"
    PUBLISHED = "published"
    PUBLISHED_CHANGES = "published_changes"
    RECALLED = "recalled"


class Action(StrEnum):
    """What an admin may do beside saving a draft, which is always allowed."""

    PUBLISH = "publish"
    RECALL = "recall"
    RESTORE = "restore"
    CLEAR = "clear"


class Refusal(StrEnum):
    """Why an action is not possible in the item's present state. The values are stable."""

    NO_DRAFT = "no_draft"
    NOT_PUBLISHED = "not_published"
    NOT_RECALLED = "not_recalled"
    STILL_PUBLISHED = "still_published"
    NOTHING_SAVED = "nothing_saved"


# The stable code of "somebody else changed it", which is no refusal: the same action may
# well be possible on the latest version.
CONFLICT = "conflict"

_STATE_LABELS = {
    State.EMPTY: "Nothing saved yet",
    State.DRAFT: "Draft",
    State.PUBLISHED: "Published",
    State.PUBLISHED_CHANGES: "Published, with unpublished changes",
    State.RECALLED: "Recalled",
}

_ACTION_LABELS = {
    Action.PUBLISH: "Publish",
    Action.RECALL: "Recall",
    Action.RESTORE: "Restore last published",
    Action.CLEAR: "Clear",
}

_SENTENCES = {
    Refusal.NO_DRAFT: "There is no draft to publish. Save a draft first.",
    Refusal.NOT_PUBLISHED: "{Name} is not published, so there is nothing to recall.",
    Refusal.NOT_RECALLED: "{Name} is not recalled, so there is nothing to restore.",
    Refusal.STILL_PUBLISHED: "{Name} is still published. Recall it first, then clear it.",
    Refusal.NOTHING_SAVED: "Nothing is saved for {name}, so there is nothing to clear.",
    CONFLICT: ("Somebody else changed this while you had it open. Nothing was saved. "
               "Look at the latest version before you try again."),
}


def state_label(state: State) -> str:
    return _STATE_LABELS[State(state)]


def action_label(action: Action, state: State) -> str:
    """The button text. While recalled, "Publish" would leave open which version goes live."""
    action = Action(action)
    if action is Action.PUBLISH and state == State.RECALLED:
        return "Publish draft"
    return _ACTION_LABELS[action]


def sentence(code: str, name: str = "this item") -> str:
    """The sentence for a ``Refusal`` or ``CONFLICT``. ``name`` as it reads mid-sentence."""
    return _SENTENCES[code].replace("{Name}", name[:1].upper() + name[1:]).replace("{name}", name)
