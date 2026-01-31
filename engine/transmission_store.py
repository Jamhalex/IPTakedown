"""Persistence for transmission jobs."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
import json
from pathlib import Path
from typing import Any, Dict


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _transmissions_dir() -> Path:
    path = _root_dir() / "data" / "transmissions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _as_job_dict(job: Any) -> Dict[str, Any]:
    if is_dataclass(job):
        return asdict(job)
    if isinstance(job, dict):
        return dict(job)
    raise TypeError("job must be a dataclass or dict")


def save_job(job: Any) -> Path:
    job_dict = _as_job_dict(job)
    job_id = job_dict.get("job_id")
    if not job_id:
        raise ValueError("job_id is required to save a transmission job.")

    transmissions_dir = _transmissions_dir()
    state = job_dict.get("state")

    if state == "completed":
        path = transmissions_dir / f"{job_id}__completed.json"
        if path.exists():
            return path
        with path.open("w", encoding="utf-8") as handle:
            json.dump(job_dict, handle, sort_keys=True, ensure_ascii=True, indent=2)
        return path

    path = transmissions_dir / f"{job_id}.json"
    with path.open("w", encoding="utf-8") as handle:
        json.dump(job_dict, handle, sort_keys=True, ensure_ascii=True, indent=2)
    return path


def load_job(job_id: str) -> Dict[str, Any]:
    transmissions_dir = _transmissions_dir()
    completed_path = transmissions_dir / f"{job_id}__completed.json"
    open_path = transmissions_dir / f"{job_id}.json"

    if completed_path.exists():
        with completed_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    if open_path.exists():
        with open_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    raise FileNotFoundError(f"Transmission job not found: {job_id}")
