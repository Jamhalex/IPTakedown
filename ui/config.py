"""Configuration helpers for Sergio Mode app data."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Optional


APP_DIR_NAME = "IPTakedown"


def get_app_data_dir() -> Path:
    env_override = os.environ.get("UI_BASE_DIR")
    if env_override:
        return Path(env_override).expanduser().resolve()

    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or str(Path.home())
        return (Path(base) / APP_DIR_NAME).expanduser().resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / APP_DIR_NAME).resolve()
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return (Path(xdg) / APP_DIR_NAME).expanduser().resolve()
    return (Path.home() / ".local" / "share" / APP_DIR_NAME).resolve()


def ensure_app_data_dir(path: Optional[Path] = None) -> Path:
    target = path or get_app_data_dir()
    target.mkdir(parents=True, exist_ok=True)
    return target


def get_registry_dir(app_data_dir: Optional[Path] = None) -> Path:
    env_override = os.environ.get("UI_REGISTRY_DIR")
    if env_override:
        return Path(env_override).expanduser().resolve()

    repo_candidate = Path(__file__).resolve().parents[1] / "registry" / "providers"
    if repo_candidate.exists():
        return repo_candidate.resolve()

    base_root = app_data_dir or ensure_app_data_dir()
    return (base_root / "registry" / "providers").resolve()
