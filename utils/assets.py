"""Central lookup for TheCodex's in-bot artwork under ``assets/``.

All paths resolve relative to the bot root (``Path(__file__).resolve().parents[1]``)
so lookups work regardless of the process working directory. Every helper returns
``None`` when the expected file is absent so views can fall back cleanly.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
SUGGESTIONS_DIR = ASSETS_DIR / "suggestions"
WYR_DIR = ASSETS_DIR / "wyr"
GUIDE_DIR = ASSETS_DIR / "guide"
SYSTEM_DIR = ASSETS_DIR / "system"

_SUGGESTION_STATUS_FILES = {
    "pending": "status_pending.png",
    "under_review": "status_under_review.png",
    "under review": "status_under_review.png",
    "approved": "status_approved.png",
    "implemented": "status_implemented.gif",
    "rejected": "status_rejected.png",
    "on_hold": "status_on_hold.png",
    "on hold": "status_on_hold.png",
}


def _existing(path: Path) -> Optional[Path]:
    return path if path.is_file() else None


def suggestion_status_asset(status: str) -> Optional[Path]:
    """Resolve artwork for a suggestion status (pending..implemented)."""
    filename = _SUGGESTION_STATUS_FILES.get((status or "pending").strip().lower())
    return _existing(SUGGESTIONS_DIR / filename) if filename else None


def wyr_asset(filename: str) -> Optional[Path]:
    """Resolve a Would You Rather asset under ``assets/wyr/``."""
    return _existing(WYR_DIR / filename)


def guide_asset(filename: str) -> Optional[Path]:
    """Resolve a Guide / Board / Screening asset under ``assets/guide/``."""
    return _existing(GUIDE_DIR / filename)


def system_asset(filename: str) -> Optional[Path]:
    """Resolve a Drops / Boosts / Tag / Privacy asset under ``assets/system/``."""
    return _existing(SYSTEM_DIR / filename)
