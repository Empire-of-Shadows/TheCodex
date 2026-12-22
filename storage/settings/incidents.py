"""The one ``PermissionIncidents`` store of this process (bot-owned seam; a declaration
since 2026-12-22).

The storage engine's ``storage.permissions.PermissionIncidents`` records a feature that
stopped working for a missing Discord permission and remembers, per process, which
incidents are closed (so a working feature costs no write). Everything in one process
must therefore share ONE instance: the admin panel reads it through
``admin/settings/bindings.PERMISSION_INCIDENTS``, and the runtime guard
(``storage/permissions/guard.py``, every guarded call site) records into the same object.

Collection ``PermissionIncidents`` in the Settings database (registry key
``permission_incidents``, ``storage/settings/collections.py``), keyed by STRING
``guild_id``. The accessor is the storage engine's ``ProcessIncidents`` (round D3): built
on first use, so importing this module touches no database.
"""

from __future__ import annotations

from storage.permissions import ProcessIncidents

#: The registry key of the incident collection.
INCIDENTS_COLLECTION_KEY = "permission_incidents"

#: The process-wide incident store (``get_incidents()``; ``get_incidents.store`` once built).
get_incidents = ProcessIncidents(INCIDENTS_COLLECTION_KEY)
