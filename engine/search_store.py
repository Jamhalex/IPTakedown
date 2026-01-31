"""Append-only JSONL storage for automated hunt artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional


ADVISORY_DISCLAIMER = (
    "Results are advisory only. Candidate links require verification and attorney approval before any action."
)


def append_jsonl(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=True)
    existing = ""
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        if existing and not existing.endswith("\n"):
            existing += "\n"
    payload = existing + line + "\n"
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(payload, encoding="utf-8")
    os.replace(temp_path, path)


def sha256_json(obj: Any) -> str:
    payload = json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def now_utc_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def get_rights_dir(data_dir: Optional[Path] = None) -> Path:
    if data_dir is None:
        base_override = os.environ.get("UI_BASE_DIR")
        if base_override:
            data_dir = Path(base_override).expanduser().resolve() / "data"
        else:
            data_dir = _repo_root() / "data"
    else:
        data_dir = Path(data_dir)
    path = data_dir / "rights"
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_manual_run(
    client_id: str,
    created_by: str,
    prompt_text: str,
    status: str = "manual_only",
    data_dir: Optional[Path] = None,
) -> str:
    run_id = str(uuid.uuid4())
    created_at = now_utc_iso()
    run_record = {
        "run_id": run_id,
        "org_id": os.environ.get("UI_ORG_ID")
        or os.environ.get("EXPORT_ORG_ID")
        or os.environ.get("TECHLAW_DEFAULT_ORG")
        or "",
        "client_id": client_id,
        "matter_id": None,
        "created_at": created_at,
        "created_by": created_by,
        "provider": "none",
        "region": "",
        "safe": "",
        "query_pack": [prompt_text],
        "status": status,
        "stats": {"queries": 1, "results": 0, "candidates": 0},
        "errors": [],
        "advisory_disclaimer": ADVISORY_DISCLAIMER,
        "locked_at": None,
    }
    rights_dir = get_rights_dir(data_dir)
    append_jsonl(rights_dir / "search_runs.jsonl", run_record)
    return run_id


def load_latest_run_for_client(
    client_id: str, data_dir: Optional[Path] = None
) -> Optional[Dict[str, Any]]:
    rights_dir = get_rights_dir(data_dir)
    path = rights_dir / "search_runs.jsonl"
    if not path.exists():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(record.get("client_id") or "") == client_id:
            return record
    return None
