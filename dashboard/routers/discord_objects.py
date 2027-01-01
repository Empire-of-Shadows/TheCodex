"""Create a role or a channel from the settings page (added 2026-11-20).

The dashboard half of the admin panel's inline Create button. The routes are the dashboard
engine's (``dashboard/_engine/create_routes.py``, adopted 2027-01-01); what may be created, the
names and Discord's limits are in ``dashboard/_engine/discord_objects.py``. TheCodex's part: its
own gates (the admin tier, live Manage Server or a Panel Access role, which is also who can
create from the panel; the write one asks Discord now) and the change history entry.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from dashboard import db
from dashboard._engine.create_routes import make_create_router
from dashboard.auth.panel_role import require_guild_admin, require_guild_admin_for_write

#: What the change history calls each kind. Older entries hold these keys too.
HISTORY_KEYS = {
    "role": "discord.role",
    "text": "discord.text_channel",
    "voice": "discord.voice_channel",
    "category": "discord.category",
}


def _actor(session: dict) -> tuple[Optional[str], str]:
    user_data = session.get("user_data") or {}
    actor_id = user_data.get("id") or session.get("user_id")
    actor_name = (
        user_data.get("global_name")
        or user_data.get("username")
        or str(actor_id or "unknown")
    )
    return (str(actor_id) if actor_id is not None else None), str(actor_name)[:128]


async def _created(session: dict, guild_id: str, kind: str, created: dict) -> None:
    """One change history entry per create. A failure is logged by the engine and never
    fails the request: the role or channel exists by then."""
    actor_id, actor_name = _actor(session)
    if actor_id is None:
        return
    await db.audit_log().insert_one({
        "guild_id": guild_id,
        "actor_id": actor_id,
        "actor_name": actor_name,
        "source": "dashboard",
        "section": "discord",
        "key": HISTORY_KEYS[kind],
        "old_value": None,
        "new_value": {"id": created["id"], "name": created["name"]},
        "action": "create",
        "created_at": datetime.now(timezone.utc),
    })


router = make_create_router(
    guild_admin=require_guild_admin,
    guild_admin_for_write=require_guild_admin_for_write,
    on_created=_created,
    channel_kinds=("text", "voice", "category"),
)
