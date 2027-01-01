"""The greeting's stored content: what is published, drafted or recalled (2026-12-30).

It sits inside the server's settings document but is no setting: ``GuildConfig`` leaves its
four fields out (``storage/settings/publishing.py``), so it is always read here, past the
settings cache, and written only by ``storage.publishing``.
"""

from __future__ import annotations

from storage import publishing
from storage.publishing import Item
from storage.settings.publishing import GREETING, GREETING_COLLECTION, document_key

#: A button or menu pick on a posted greeting whose greeting was recalled since.
GREETING_RECALLED = "This greeting was recalled, so its buttons no longer work."


def greeting_documents():
    """The raw collection the greeting is stored in."""
    from storage.settings.collections import db_manager

    return db_manager.get_collection_manager(GREETING_COLLECTION).collection


async def read_greeting(guild_id: int) -> Item:
    """The server's greeting as stored now. A failed read raises."""
    return await publishing.read(greeting_documents(), document_key(guild_id), GREETING)
