"""Persistence for send button intents."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _sends_dir(base_dir: str = "data") -> Path:
    if base_dir == "data":
        path = _root_dir() / "data" / "sends"
    else:
        path = Path(base_dir) / "sends"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _as_intent_dict(intent: Any) -> Dict[str, Any]:
    if is_dataclass(intent):
        return asdict(intent)
    if isinstance(intent, dict):
        return dict(intent)
    raise TypeError("intent must be a dataclass or dict")


def save_intent(intent: Any, base_dir: str = "data") -> Path:
    intent_dict = _as_intent_dict(intent)
    send_id = intent_dict.get("send_id")
    if not send_id:
        raise ValueError("send_id is required to save a send intent.")

    sends_dir = _sends_dir(base_dir)
    status = intent_dict.get("status")

    if status == "confirmed":
        path = sends_dir / f"{send_id}__confirmed.json"
        if path.exists():
            return path
        with path.open("w", encoding="utf-8") as handle:
            json.dump(intent_dict, handle, sort_keys=True, ensure_ascii=True, indent=2)
        return path

    path = sends_dir / f"{send_id}.json"
    with path.open("w", encoding="utf-8") as handle:
        json.dump(intent_dict, handle, sort_keys=True, ensure_ascii=True, indent=2)
    return path


def create_intent(intent: Any, base_dir: str = "data") -> Path:
    intent_dict = _as_intent_dict(intent)
    send_id = intent_dict.get("send_id")
    if not send_id:
        raise ValueError("send_id is required to create a send intent.")
    notice_id = intent_dict.get("notice_id")
    if notice_id:
        existing = find_open_intent_for_notice(str(notice_id), base_dir=base_dir)
        if existing:
            existing_id = existing.get("send_id") or "unknown"
            raise ValueError(
                "Open send intent already exists for notice "
                f"{notice_id}: {existing_id}. Confirm it before creating another."
            )
    sends_dir = _sends_dir(base_dir)
    path = sends_dir / f"{send_id}.json"
    if path.exists():
        raise ValueError(f"send_id already exists: {send_id}")
    return save_intent(intent_dict, base_dir=base_dir)


def get_intent(send_id: str, base_dir: str = "data") -> Dict[str, Any]:
    sends_dir = _sends_dir(base_dir)
    confirmed_path = sends_dir / f"{send_id}__confirmed.json"
    open_path = sends_dir / f"{send_id}.json"

    if confirmed_path.exists():
        with confirmed_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    if open_path.exists():
        with open_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    raise FileNotFoundError(f"Send intent not found: {send_id}")


def list_intents(
    base_dir: str = "data", status: Optional[str] = None
) -> List[Dict[str, Any]]:
    sends_dir = _sends_dir(base_dir)
    intents: Dict[str, Dict[str, Any]] = {}
    confirmed_ids: set[str] = set()

    for path in sorted(sends_dir.glob("*.json")):
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict):
            continue
        send_id = payload.get("send_id") or path.stem.split("__")[0]
        if not send_id:
            continue
        is_confirmed = "__confirmed" in path.stem
        if is_confirmed:
            confirmed_ids.add(send_id)
        if send_id in intents and send_id in confirmed_ids and not is_confirmed:
            continue
        intents[str(send_id)] = payload

    records = list(intents.values())
    if status:
        records = [intent for intent in records if intent.get("status") == status]
    return records


def find_open_intent_for_notice(
    notice_id: str, base_dir: str = "data"
) -> Optional[Dict[str, Any]]:
    if not notice_id:
        return None
    for intent in list_intents(base_dir=base_dir, status="queued"):
        if str(intent.get("notice_id") or "") == notice_id:
            return intent
    return None


def update_intent_status(
    send_id: str,
    status: str,
    base_dir: str = "data",
    receipt: Optional[Dict[str, Any]] = None,
    confirmed_at: Optional[str] = None,
    audit_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    intent = get_intent(send_id, base_dir=base_dir)
    updated = dict(intent)
    updated["status"] = status
    if receipt is not None:
        updated["receipt"] = receipt
    if confirmed_at is not None:
        updated["confirmed_at"] = confirmed_at
    if audit_meta is not None:
        updated["audit_meta"] = audit_meta
    save_intent(updated, base_dir=base_dir)
    return updated
