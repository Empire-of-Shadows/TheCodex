"""Store the id of a whitelist role the bot found by its name (owner ruling 2026-12-21).

Servers whose whitelist role the bot created before 2026-12-21 never stored its id: the
bot finds that role by the stored ``new_members.whitelist_role_name``. The four places
that find it (the join, ``/whitelist``, the hourly role cleanup and the panel's removal)
call ``remember_found_whitelist_role`` when they found the role by name with no id
stored, so from then on the role is an ordinary picked Whitelist Role: a changed role
closes its incidents, and Clear (which blanks the name too) stops the whitelist (owner
ruling 2026-12-22: the whitelist runs while a role is set, there is no switch).

The write is one dotted ``$set`` of ``new_members.whitelist_role_id`` whose filter
decides it (2026-12-21, B6): it lands only while no id is stored AND the stored role
name is not blank, so a stored id is never overwritten and a role an admin cleared in
between (Clear also blanks the name, B5) is never stored again. (Not "the name equals":
a document that never stored a name reads the default, and an equality filter would
never match it.)
It never raises: a failed write is logged and the member's join, the ``/whitelist``
answer or the cleanup goes on exactly as before.

A BLANK stored name finds no role (2026-12-21, B5, ``find_whitelist_role_by_name``): the
panel's Clear and a dashboard save that empties the Whitelist Role blank it, so a cleared
role is not found again by its name. Every name lookup goes through that helper.
"""

from __future__ import annotations

from typing import Any

from storage.log import get_logger
from storage.settings.config_manager import get_guild_config_manager

logger = get_logger("WhitelistRole")


def find_whitelist_role_by_name(guild: Any, name: Any) -> Any:
    """The server's role named exactly ``name``, or None. A blank or missing stored name
    finds nothing (2026-12-21, B5): that is what an admin clearing the Whitelist Role
    leaves, and the bot must not find the cleared role again by its old name."""
    if not isinstance(name, str) or not name.strip():
        return None
    import discord

    return discord.utils.get(getattr(guild, "roles", None) or [], name=name)


async def remember_found_whitelist_role(guild_id: Any, role: Any) -> bool:
    """Save ``role``'s id as the server's Whitelist Role when none is stored.

    Returns True only when this call wrote it. False when an id is already stored (left
    as it is), when the server has no saved config to diff against (nothing is created
    for it), when ``role`` has no id, or when the write failed (logged, never raised)."""
    role_id = getattr(role, "id", None)
    if not role_id:
        return False
    try:
        manager = await get_guild_config_manager()
        # Fresh from the database, not the 30 s cache: a stored id written by another
        # caller (or an earlier call) since the cached read is seen and left alone.
        config = await manager.get_config(int(guild_id), use_cache=False)
        if getattr(config, "_loaded_snapshot", None) is None:
            # No saved document (or the read failed): there is no loaded baseline, so
            # this would not be the one-key surgical save it is meant to be.
            return False
        if config.new_members.get("whitelist_role_id"):
            return False
        name = getattr(role, "name", None)
        if not isinstance(name, str) or name != config.new_members.get("whitelist_role_name"):
            # Not the role the stored name finds (the name was changed or blanked since).
            return False
        # Decided inside the write (B6): still no id stored, and the name not cleared.
        if not await manager.set_if(
            int(guild_id),
            {"new_members.whitelist_role_id": int(role_id)},
            {"new_members.whitelist_role_id": None,
             "new_members.whitelist_role_name": {"$ne": ""}},
        ):
            logger.info(f"The found whitelist role was not stored for guild {guild_id}: "
                        "an id was stored or the role was cleared meanwhile, or the write failed")
            return False
        logger.info(f"Stored the whitelist role found by name ({role_id}) for guild {guild_id}")
        return True
    except Exception:
        logger.warning(f"Could not store the found whitelist role id for guild {guild_id}",
                       exc_info=True)
        return False
