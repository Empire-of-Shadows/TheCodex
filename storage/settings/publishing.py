"""Where TheCodex keeps the content an admin drafts, publishes and recalls (2026-12-30).

The one declaration for both processes: the bot (reads, the admin panel's screens) and the
dashboard. No discord here, so the dashboard can import it. The states, the guarded writes and
the words are the storage engine's ``storage.publishing``; use it over a RAW collection, which
is a collection manager's ``.collection`` in the bot and the ``db`` accessor in the dashboard.

The live field holds exactly what members are served and is absent (or null) otherwise, so no
reader needs to know about drafts.

Every write of an item also stamps the document's ``updated_at`` (a UTC date, as each writer of
these documents always stored it): ``Features/Guide/guide.py`` trusts its cached guide while
that stamp stands still, so a transition without it would keep serving the old copy.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from storage.publishing import Item, PublishSpec

#: The registry keys (``storage/settings/collections.py``). The first two have a unique
#: ``guild_id``, the board a unique ``guild_id`` and ``board_id``.
GUIDE_COLLECTION = "guide_content"
GREETING_COLLECTION = "settings_guild_config"
BOARD_COLLECTION = "board_content"

#: The one board a server has today; a second one would be another id.
BOARD_ID = "main"

GUIDE = PublishSpec(
    live="guide_data",
    draft="guide_draft",
    last="guide_last_published",
    meta="guide_publishing",
)

GREETING = PublishSpec(
    live="new_members.greeting_components",
    draft="new_members.greeting_draft",
    last="new_members.greeting_last_published",
    meta="new_members.greeting_publishing",
)

#: Where the board is posted (``channel_id``, ``message_id``, ``posted_at``, ``old_messages``)
#: stands beside these and is written by ``Features/Board/board_posting.py`` alone.
BOARD = PublishSpec(
    live="board_data",
    draft="board_draft",
    last="board_last_published",
    meta="board_publishing",
)

#: The greeting's four fields as they are named inside the ``new_members`` section. They share
#: that section with ordinary settings, so whatever reads or writes the whole section leaves
#: them out: only ``storage.publishing`` writes them.
GREETING_KEYS = frozenset(path.partition(".")[2] for path in GREETING.paths)


def document_key(guild_id: Any) -> Dict[str, str]:
    """The key of the server's document in the guide's and the greeting's collection."""
    return {"guild_id": str(int(guild_id))}


def board_key(guild_id: Any) -> Dict[str, str]:
    return {**document_key(guild_id), "board_id": BOARD_ID}


def was_recalled(item: Item) -> bool:
    """Whether the content was published once and taken back since: nothing is published, and
    either the recalled copy is still kept or the record says somebody recalled it (Clear
    removes the copy, never the record). A posted message outlives its content, so a press on
    one asks this. Content that was never published is not recalled: a message of it is a test,
    or older than this record, and its buttons go on working."""
    if item.live is not None:
        return False
    return item.last is not None or item.stamp("recall") is not None


def guide_also(guild_id: Any, step: str, actor: Any) -> Dict[str, Any]:
    """The guide document's own edit stamps, written with every step."""
    return {"updated_at": datetime.now(timezone.utc), "updated_by": str(actor)}


def board_also(guild_id: Any, step: str, actor: Any) -> Dict[str, Any]:
    """The board document's own edit stamps. A draft leaves the date alone: for a board from
    before publishing existed it is the only record of when what is live was last saved, and
    ``board_posting.Stored.out_of_date`` reads it. ``board_publishing`` holds the draft's date."""
    stamps: Dict[str, Any] = {"updated_by": str(actor)}
    if step != "draft":
        stamps["updated_at"] = datetime.now(timezone.utc)
    return stamps


def greeting_also(guild_id: Any, step: str, actor: Any) -> Dict[str, Any]:
    """The settings document's edit stamp, written with every step."""
    return {"updated_at": datetime.now(timezone.utc)}
