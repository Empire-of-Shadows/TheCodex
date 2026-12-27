"""Which role buttons a guide or board may be saved with (2026-12-26): the one judgement the
dashboard's builder saves (``dashboard/routers/builder.py``) and the panel's JSON uploads
(``admin/actions/role_button_uploads.py``) both ask, so neither accepts a role the other
refuses. Until then the upload checked only the file's shape.

A guide or board button (or menu option) with action "role" lets ANY member give themselves
that role. The save is refused for exactly what the bot would be refused when a member
presses the button: the permission core's assign rules for the manifest's per-role
``guide`` / ``board`` features (owner ruling 2026-12-21, "no drift"; the runtime guard checks
each press the same way). That is Manage Roles missing, the @everyone role, a role an
integration manages, a role at or above the bot's top role, and a role with moderator
powers (owner ruling 2026-11-20). The bot also refuses at click time
(``Features/role_safety.py``), which covers a role that gains a permission later.

- A "house" button is not judged: TheHost gives that role and checks it.
- FAILS CLOSED (owner ruling 2026-12-21): role buttons are refused while the server's role
  list, the bot's permissions or its place cannot be read. A role id that is not in the
  server is skipped.
- Only the roles a save ADDS to the stored content are judged (B11, 2026-12-21), so a text
  edit saves although a stored button would be refused today. Every role is judged when
  the stored content cannot be read.

No discord and no database here: each side hands in how it reads the stored content and
the server.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from storage.log import get_logger

from ..permissions import Verdict, evaluate_action
from .permissions import MANIFEST

logger = get_logger("RoleButtons")


def canonical_role_id(value: Any) -> str | None:
    """The role id as Discord writes it (no spaces around it, no leading zeros), or None for
    a value that is no role id. A press reads its target as a number, so " 60 " and "0060"
    both give role 60: compare ids, and key by them, only in this form."""
    text = str(value).strip()
    if not (text.isascii() and text.isdigit()):
        return None
    return text.lstrip("0") or "0"


def role_targets(node: Any) -> set[str]:
    """Every role id a guide or board layout lets members toggle, at any depth, each as
    ``canonical_role_id`` writes it. The one scanner of role buttons: the save checks, the
    board's own button, and the incidents of both the panel and the dashboard ask it."""
    found: set[str] = set()
    if isinstance(node, dict):
        if node.get("action") == "role" and node.get("target"):
            role_id = canonical_role_id(node["target"])
            if role_id is not None:
                found.add(role_id)
        for v in node.values():
            found |= role_targets(v)
    elif isinstance(node, list):
        for v in node:
            found |= role_targets(v)
    return found


async def judge_role_buttons(feature_key: str, data: Any, *,
                             read_stored: Callable[[], Awaitable[Any]],
                             read_facts: Callable[[], Awaitable[Any]]) -> Verdict:
    """The permission core's verdict on the roles ``data`` adds to the stored ``guide`` or
    ``board`` (``feature_key``), every problem at once, each text once.

    ``read_stored()`` answers the stored content (raise when it cannot be read);
    ``read_facts()`` answers the server's ``Facts`` and is asked only when a role was added.
    """
    wanted = role_targets(data)
    try:
        stored = role_targets(await read_stored())
    except Exception as exc:
        logger.warning("Stored %s unreadable, judging every role button (%s)",
                       feature_key, type(exc).__name__)
        stored = set()
    added = sorted(wanted - stored, key=lambda rid: (len(rid), rid))
    if not added:
        return Verdict()
    facts = await read_facts()
    return Verdict.merge(*(evaluate_action(MANIFEST, feature_key, facts, role_id=rid)
                           for rid in added))
