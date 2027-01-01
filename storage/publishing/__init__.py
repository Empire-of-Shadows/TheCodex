# ---------------------------------------------------------------------------
# VENDORED from storage_engine/ - DO NOT EDIT HERE.
# Edit the master at <repo-root>/EmpireSystems/storage_engine/ and run:
#     python tools/sync_storage_engine.py
# Drift is enforced by:  python tools/sync_storage_engine.py --check
# ---------------------------------------------------------------------------
"""storage_engine.publishing - publishing and recalling of content an admin builds.

An admin's Save changes only a draft; members see only the published copy; Recall takes it
from members but keeps it, so it can be restored. Opt-in: inert until a bot wires it. Works on
RAW async pymongo collections, so the bot process and its dashboard share it. No discord.py,
no ``db_manager``, nothing bot-specific.

    SPEC = PublishSpec(live="page_data", draft="page_draft",
                       last="page_last_published", meta="page_publishing")
    KEY = {"guild_id": str(guild_id)}

    item = await read(collection, KEY, SPEC)
    saved = await save_draft(collection, KEY, item, content, actor=user_id)
    item = await publish(collection, KEY, saved.item, actor=user_id)

A member-facing reader needs none of this: it reads the live path, which holds what members
may see and nothing else. A document that only ever had its live field reads as published,
revision 0; no migration.

A browser cannot hold an ``Item``, so a dashboard sends ``summary()["version"]`` with the page
and gets it back with the save. Read the item again and check it before anything else:

    item = await read(collection, KEY, SPEC)
    item.require_version(body.version)          # PublishConflict when it is another write

``model`` holds the rules (and what happens to damaged ``meta``), ``store`` the writes and
what a bot must provide, ``words`` every text shown.
"""

from .model import (
    UNREADABLE_REV,
    Item,
    PublishConflict,
    PublishingError,
    PublishRefused,
    PublishSpec,
    Stamp,
    item_from_doc,
)
from .store import (
    SavedDraft,
    clear,
    publish,
    read,
    recall,
    restore,
    save_draft,
    still_as_read,
)
from .words import CONFLICT, Action, Refusal, State, action_label, sentence, state_label

__all__ = [
    "PublishSpec",
    "Item",
    "Stamp",
    "State",
    "Action",
    "Refusal",
    "CONFLICT",
    "UNREADABLE_REV",
    "item_from_doc",
    "read",
    "save_draft",
    "publish",
    "recall",
    "restore",
    "clear",
    "still_as_read",
    "SavedDraft",
    "PublishingError",
    "PublishRefused",
    "PublishConflict",
    "state_label",
    "action_label",
    "sentence",
]
