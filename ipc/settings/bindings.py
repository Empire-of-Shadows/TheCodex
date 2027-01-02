"""ipc_engine bindings - TheCodex.

The single integration point between the vendored IPC engine and this bot's
environment. Everything under ``ipc/_engine/`` is vendored (banner-marked) engine
code; this file is the hand-written seam.

Template: ``EmpireSystems/Settings/ipc/bindings_reference.py``.

TheCodex is a pure CONSUMER: it calls other services and provides nothing, so
there is no ``ipc/capabilities/`` package and no listener is started. Its 51010
slot (index 10 in ``portsRules.md``) stays reserved for the day that changes.

It makes two calls. A first vote on a daily question is reported to TheHost for House
Points (``houses.activity``, ``Features/daily/house_vote.py``) through the stored outbox
below. And a button or dropdown option with the ``house`` action, on
the info board, in the guide or in the greeting, asks TheHost to put the member in
a house (``houses.join``). See ``Features/house_join.py``.

Env note: ``IPC_SHARED_SECRET`` is loaded by the entrypoint (``Codex.py`` reads
``docker/.env`` / ``.env.local`` before anything imports this seam), so reading
it at import time is safe. An unset secret does not fail open: TheHost refuses
the call and the member is told Houses is unavailable.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional, Set

# -- Identity (ENGINE CONTRACT: SERVICE_NAME) -----------------------------------
# TheHost lists this name in its ALLOWED_CALLERS and in the capability itself.
SERVICE_NAME = "codex"


# -- Listener (ENGINE CONTRACT: BIND_HOST / BIND_PORT) --------------------------
# Reserved, unused: TheCodex provides no capabilities, so the engine never binds.
BIND_HOST = "0.0.0.0"
BIND_PORT = int(os.getenv("IPC_PORT", "51010"))


# -- Auth (ENGINE CONTRACT: SHARED_SECRET / ALLOWED_CALLERS) --------------------
SHARED_SECRET = os.getenv("IPC_SHARED_SECRET", "")
ALLOWED_CALLERS: Optional[Set[str]] = None


# -- Peers (ENGINE CONTRACT: PEERS) ---------------------------------------------
# service name -> base URL. Container names resolve over the shared
# ``obsidian_grid`` network, so the host part is the peer's compose
# ``container_name`` and the port is its 510NN IPC slot.
PEERS: Dict[str, str] = {
    "host": os.getenv("IPC_PEER_HOST", "http://host:51011"),
}


# TheHost's bot user id (public, the ``client_id`` of its invite). A report about a server
# TheHost is not in would hand over a member's activity for nothing.
HOST_BOT_ID = 1499073778880086096


# -- Timeouts (ENGINE CONTRACT: DEFAULT_TIMEOUT) --------------------------------
# The house button passes its own, longer timeout; this is the fallback for any
# later call that does not.
DEFAULT_TIMEOUT = 5.0


# -- Idempotency store (ENGINE CONTRACT: build_idempotency_store) ---------------
def build_idempotency_store(db_manager: Any):
    """Not needed: the store is the SERVER's side of the contract, and TheCodex
    does not serve. Its job is to SEND a stable key, which TheHost dedupes on."""
    return None


# -- Outbox (ENGINE CONTRACT: build_outbox_store) -------------------------------
def build_outbox_store(db_manager: Any):
    """The stored outbound queue, ``Settings.IpcOutbox`` (registry key ``ipc_outbox``:
    ascending index on ``next_attempt_at``, no TTL). Returns the RAW driver collection the
    engine outbox writes, or None (no outbox) without a database.

    Its requests name a server and a member, so the member's erasure and the server wipe
    take them out.
    """
    if db_manager is None:
        return None
    try:
        return db_manager.get_collection_manager("ipc_outbox").collection
    except Exception:
        return None
