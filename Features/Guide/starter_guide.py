"""The starter guide: what a server's guide is until the server saves one of its own.

One loader for both processes (2026-12-26): the bot serves it the first time a member opens
the guide (``guide_store.get_or_create_guide``, which also saves it), and the dashboard's Guide
Builder opens with it, unsaved (``dashboard/routers/builder.py``). No discord and no database
here, so the dashboard can import it.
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
