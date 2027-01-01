"""The starter guide: a ready guide an admin can publish as it is or replace.

One loader for both processes (2026-12-26): the admin panel's Guide screen offers it while
nothing is saved, and the dashboard's Guide Builder opens with it, unsaved. Members are served it
only once an admin published it (2026-12-30; the bot used to store it by itself when a member
first opened the guide). No discord and no database here, so the dashboard can import it.
"""

import json
import os
from typing import Any, Dict

from storage.log import get_logger

logger = get_logger("StarterGuide")

_TEMPLATE_PATH = os.path.join(
	os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
	"defaults", "guide_template.json",
)


def load_starter_guide() -> Dict[str, Any]:
	"""The guide in defaults/guide_template.json, or a one-page guide when it cannot be read."""
	try:
		with open(_TEMPLATE_PATH, "r", encoding="utf-8") as f:
			return json.load(f)
	except Exception as e:
		logger.error(f"Failed to load default guide template: {e}", exc_info=True)
		# Return minimal fallback
		return {
			"accent_color": "#4D0EB3",
			"pages": [
				{
					"id": "welcome",
					"label": "Welcome",
					"description": "Welcome to the server guide",
					"content": {
						"components": [
							{"type": "text", "content": "# Server Guide\nThis guide is being set up. Check back soon!"}
						]
					}
				}
			]
		}
