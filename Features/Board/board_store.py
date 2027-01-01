"""
Board Store - reads of the board_content collection.

One document per guild per board. ``board_id`` is always "main" today; it exists
so a second board per guild is an additive change later rather than a storage
redo.

Document shape:
    {
      guild_id: "123", board_id: "main",
      board_data: {                             # what is published; absent otherwise
        accent_color: "#4D0EB3",
        components: [ ... ],                    # the static message
        responses: [ { id, label, accent_color?, components: [...] } ]
      },
      board_draft, board_last_published,        # the same shape
      board_publishing,                         # who did the last steps, and the version
      channel_id: "456", message_id: "789",     # where it is posted, or was last
      posted_at,
      old_messages: [ { channel_id, message_id } ],   # still to be deleted
      updated_at, updated_by
    }

Nothing is written here: the content by ``storage.publishing`` (``storage/settings/
publishing.py`` names its fields), the place by ``board_posting.py``.
"""

from typing import Any, Dict, List, Optional

from storage import publishing
from storage.publishing import Item
from storage.settings.collections import db_manager
from storage.settings.publishing import BOARD, BOARD_COLLECTION, BOARD_ID, board_key


def board_documents() -> Any:
    """The raw collection the board is stored in."""
    return db_manager.get_collection_manager(BOARD_COLLECTION).collection


class BoardStore:
    """Reads board_content documents."""

    @property
    def _col(self):
        return db_manager.get_collection_manager(BOARD_COLLECTION)

    async def get_document(
        self, guild_id: int, board_id: str = BOARD_ID
    ) -> Optional[Dict[str, Any]]:
        """Get the full document, including where the board is posted."""
        return await self._col.find_one({"guild_id": str(guild_id), "board_id": board_id})

    async def get_board(
        self, guild_id: int, board_id: str = BOARD_ID
    ) -> Optional[Dict[str, Any]]:
        """The published board, exactly what members are served. None when none is published."""
        doc = await self.get_document(guild_id, board_id)
        return doc.get(BOARD.live) if doc else None

    async def read_item(self, guild_id: int) -> Item:
        """The board with its draft and its recalled copy. A failed read raises."""
        return await publishing.read(board_documents(), board_key(guild_id), BOARD)

    @staticmethod
    def find_response(board_data: Dict[str, Any], response_id: str) -> Optional[Dict[str, Any]]:
        """Look a named response up in a board's response pool."""
        for response in board_data.get("responses") or []:
            if response.get("id") == response_id:
                return response
        return None

    @staticmethod
    def list_responses(board_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        return list(board_data.get("responses") or [])


# Global instance
board_store = BoardStore()
