"""The one ``PermissionIncidents`` store of this process (bot-owned seam).

The storage engine's ``storage.permissions.PermissionIncidents`` records a feature that
stopped working for a missing Discord permission and remembers, per process, which
incidents are closed (so a working feature costs no write). Everything in one process
must therefore share ONE instance: the admin panel reads it through
``admin/settings/bindings.PERMISSION_INCIDENTS``, and a runtime guard, when the bot gets
one, records into the same object.

Collection ``PermissionIncidents`` in the Settings database (registry key
``permission_incidents``, ``storage/settings/collections.py``), keyed by STRING
``guild_id``. Built on first use, so importing this module touches no database.
"""

from __future__ import annotations

from typing import Optional

from storage.permissions import PermissionIncidents

#: The registry key of the incident collection.
INCIDENTS_COLLECTION_KEY = "permission_incidents"

_INCIDENTS: Optional[PermissionIncidents] = None


def get_incidents() -> PermissionIncidents:
    """The process-wide incident store, created on the first call."""
    global _INCIDENTS
    if _INCIDENTS is None:
        from storage.settings.collections import db_manager

        _INCIDENTS = PermissionIncidents(db_manager.get_collection_manager(INCIDENTS_COLLECTION_KEY))
    return _INCIDENTS
