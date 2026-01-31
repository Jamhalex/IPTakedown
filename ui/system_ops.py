"""Local OS actions for Sergio Mode."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from typing import Optional


def is_within_base(path: Path, base: Path) -> bool:
    try:
        path = path.resolve()
        base = base.resolve()
    except OSError:
        return False
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def open_folder(path_str: str) -> None:
    path = Path(path_str).expanduser()
    if not path.exists():
        raise ValueError("Folder does not exist.")

    if sys.platform.startswith("win"):
        if hasattr(os, "startfile"):
            os.startfile(str(path))
            return
        subprocess.Popen(["explorer.exe", str(path)], close_fds=True)
        return
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)], close_fds=True)
        return
    subprocess.Popen(["xdg-open", str(path)], close_fds=True)
