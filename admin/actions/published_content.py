"""The Guide and the New Members Greeting as the panel's publishing screens take them
(2026-12-30): where each is stored, what is checked, and what follows a step.

The screens are the engine's (``admin/publishing_flow.py``), the states and writes the storage
engine's (``storage.publishing``), the field names both processes share
``storage/settings/publishing.py``. The Info Board, which is also posted, is in
``board_content.py``.
"""

from __future__ import annotations

from typing import Any, Callable

import discord

from Features.Guide.guide_schema import normalize_pages, validate_guide_schema
from Features.Guide.starter_guide import load_starter_guide
from Features.NewMembers.greeting_schema import validate_greeting_schema
from Features.NewMembers.greeting_store import greeting_documents
from storage.publishing import Item
from storage.settings.config_manager import get_guild_config_manager
from storage.settings.publishing import (
    GREETING,
    GUIDE,
    GUIDE_COLLECTION,
    document_key,
    greeting_also,
    guide_also,
)
from storage.settings.role_buttons import role_targets

from ..publishing_flow import DRAFT, PublishedContent
from .role_button_uploads import role_button_live_check


def _guide_documents() -> Any:
    from storage.settings.collections import db_manager

    return db_manager.get_collection_manager(GUIDE_COLLECTION).collection


async def _after_guide(guild: discord.Guild, step: str, item: Item) -> None:
    """The next member gets what is stored now. Once what members see changed, the incidents of
    the role buttons it no longer has close: a draft changes nothing they see."""
    # Lazy: this module imports `admin`, whose panel tree imports this file.
    from Features.Guide.guide import guide_manager
    from storage.settings.incidents import get_incidents

    guide_manager.invalidate_cache(guild.id)
    if step != DRAFT:
        await get_incidents().clear_targets_except(guild.id, "guide", role_targets(item.live or {}))


async def _after_greeting(guild: discord.Guild, step: str, item: Item) -> None:
    """The greeting shares its document with the settings, whose cached copy is now old."""
    manager = await get_guild_config_manager()
    await manager.invalidate_cache(guild.id)


def guide_content(template_data: Callable[[], tuple]) -> PublishedContent:
    check_roles = role_button_live_check("guide")
    return PublishedContent(
        name="the server guide",
        file_name="guide",
        spec=GUIDE,
        collection=_guide_documents,
        key=document_key,
        also=guide_also,
        normalize=normalize_pages,
        schema_validator=validate_guide_schema,
        go_live_check=check_roles,
        upload_advice=check_roles,
        template_data=template_data,
        starter=load_starter_guide,
        after=_after_guide,
    )


def greeting_content(template_data: Callable[[], tuple]) -> PublishedContent:
    """No role check: no greeting button gives a role of this bot's (a house button asks
    TheHost, which checks its own)."""
    return PublishedContent(
        name="the greeting",
        file_name="greeting",
        spec=GREETING,
        collection=greeting_documents,
        key=document_key,
        also=greeting_also,
        schema_validator=validate_greeting_schema,
        template_data=template_data,
        after=_after_greeting,
    )
