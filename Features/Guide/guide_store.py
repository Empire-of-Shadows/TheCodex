"""
Guide Store - reads of the guide_content collection.

One document per guild. Members are served ``guide_data``, the published guide, and nothing
else: a draft, the recalled copy and who did what sit beside it in the same document
(``storage/settings/publishing.py``). Nothing here writes. An admin's publish, recall, restore
and clear go through ``storage.publishing``, so nothing a member does can change the guide.
"""

from typing import Any, Dict, Optional

from storage.settings.collections import db_manager
from storage.settings.publishing import GUIDE, GUIDE_COLLECTION, document_key


class GuideNotPublished(Exception):
	"""The server has no published guide: never made, still a draft, or recalled. A guide that
	could not be READ raises the database's error instead, so it is never told as this."""


class GuideStore:
	"""Reads guide_content documents from MongoDB. A failed read raises."""

	def __init__(self):
		self._collection_key = GUIDE_COLLECTION

	@property
	def _col(self):
		return db_manager.get_collection_manager(self._collection_key)

	async def get_guide(self, guild_id: int) -> Optional[Dict[str, Any]]:
		"""The published guide of a guild, None when there is none."""
		doc = await self.get_raw_document(guild_id)
		return doc.get(GUIDE.live) if doc else None

	async def is_published(self, guild_id: int) -> bool:
		"""Whether the guild has a published guide, without loading it."""
		return await self._col.find_one(
			{**document_key(guild_id), GUIDE.live: {"$ne": None}}, projection={"_id": 1},
		) is not None

	async def get_raw_document(self, guild_id: int) -> Optional[Dict[str, Any]]:
		"""Get the full document including metadata."""
		return await self._col.find_one(document_key(guild_id))


# Global instance
guide_store = GuideStore()
