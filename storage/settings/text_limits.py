"""The longest text each free-text setting may hold, declared once (round G2b, 2026-12-23).

Read by the admin panel (each text form's ``modal_max_length`` in
``admin/settings/panel_configs.py``, so Discord stops a longer value in the form) and by
the dashboard's settings save (``dashboard/routers/settings.py`` refuses a longer value
with a 400 naming the field by its layout label and this limit). The dashboard's fields
carry the same numbers as ``maxLength`` (``components/settings/sections.tsx``), pinned
equal to this table by ``test_round_g2b_codex.py``. No discord import: the dashboard
process reads it.

A new free-text setting with a panel form goes here, and its form and its dashboard field
read it from here.
"""

from __future__ import annotations

#: Discord's own cap on a thread's name: the WYR and announcement thread name formats.
THREAD_NAME_MAX = 100
#: The first message the bot posts in a WYR discussion thread.
WYR_STARTER_MESSAGE_MAX = 500
#: The first message the bot posts in an announcement's discussion thread.
ANNOUNCEMENT_WELCOME_MAX = 500
#: Discord's own cap on a role's name: the Whitelist Role Name.
ROLE_NAME_MAX = 100

#: Stored setting -> the most characters it may hold.
TEXT_LIMITS: dict[str, int] = {
    "wyr.thread_name_format": THREAD_NAME_MAX,
    "wyr.thread_starter_message": WYR_STARTER_MESSAGE_MAX,
    "wyr.thread_name_format_poll": THREAD_NAME_MAX,
    "wyr.thread_starter_message_poll": WYR_STARTER_MESSAGE_MAX,
    "wyr.thread_name_format_open": THREAD_NAME_MAX,
    "wyr.thread_starter_message_open": WYR_STARTER_MESSAGE_MAX,
    "new_members.whitelist_role_name": ROLE_NAME_MAX,
    "announcement.thread_name_format": THREAD_NAME_MAX,
    "announcement.thread_welcome_message": ANNOUNCEMENT_WELCOME_MAX,
}
