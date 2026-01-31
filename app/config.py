"""Config helpers for the desktop application."""

from __future__ import annotations

import shutil
from pathlib import Path

import platformdirs


def get_base_dir() -> str:
    """Return the user-local base directory for IPTakedown data."""
    base_dir = Path(platformdirs.user_data_dir("IPTakedown", "SJLawFirm"))
    base_dir.mkdir(parents=True, exist_ok=True)
    _ensure_subdirs(base_dir)
    _seed_rights_data(base_dir)
    _touch_audit_log(base_dir)
    return str(base_dir)


def _ensure_subdirs(base_dir: Path) -> None:
    for subdir in (
        "discovery",
        "matching",
        "evidence",
        "notices",
        "sends",
        "outbox",
        "transmissions",
        "counter_notices",
        "deadlines",
        "post_send",
    ):
        path = base_dir / subdir
        path.mkdir(parents=True, exist_ok=True)


def _seed_rights_data(base_dir: Path) -> None:
    source_dir = Path(__file__).resolve().parents[1] / "data" / "rights"
    target_dir = base_dir / "rights"
    target_dir.mkdir(parents=True, exist_ok=True)
    if not source_dir.exists():
        return
    for entry in source_dir.glob("*.json"):
        target_path = target_dir / entry.name
        if target_path.exists():
            continue
        shutil.copy(entry, target_path)


def _touch_audit_log(base_dir: Path) -> None:
    log_path = base_dir / "audit.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.touch(exist_ok=True)
