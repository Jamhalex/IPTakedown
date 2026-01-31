"""Rights and authority registry for clients and works."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _rights_dir() -> Path:
    path = _root_dir() / "data" / "rights"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _rights_dir_for(base_dir: Optional[str]) -> Path:
    if not base_dir:
        return _rights_dir()
    path = Path(base_dir) / "rights"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path(name: str) -> Path:
    return _rights_dir() / f"{name}.json"


def _path_for(base_dir: Optional[str], name: str) -> Path:
    return _rights_dir_for(base_dir) / f"{name}.json"


def _load_list(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, list):
        raise ValueError(f"Invalid registry file: {path}")
    return list(payload)


def _save_list(path: Path, records: List[Dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(records, handle, sort_keys=True, ensure_ascii=True, indent=2)


def _parse_iso8601(value: str) -> Optional[datetime]:
    if not value:
        return None
    candidate = value
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_expired(expires_at: Optional[str]) -> bool:
    if not expires_at:
        return False
    parsed = _parse_iso8601(expires_at)
    if not parsed:
        return True
    return parsed < datetime.now(timezone.utc)


def _load_clients() -> List[Dict[str, Any]]:
    return _load_list(_path("clients"))


def _load_matters() -> List[Dict[str, Any]]:
    return _load_list(_path("matters"))


def _load_works() -> List[Dict[str, Any]]:
    return _load_list(_path("works"))


def _load_authorities() -> List[Dict[str, Any]]:
    return _load_list(_path("authorities"))


def register_client(payload: Dict[str, Any]) -> Dict[str, Any]:
    required = ["client_id", "name", "contact_info", "status"]
    missing = [field for field in required if not payload.get(field)]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")
    clients = _load_clients()
    if any(client.get("client_id") == payload["client_id"] for client in clients):
        raise ValueError("client_id already exists.")
    clients.append(dict(payload))
    _save_list(_path("clients"), clients)
    return dict(payload)


def register_matter(payload: Dict[str, Any]) -> Dict[str, Any]:
    required = ["matter_id", "client_id", "description", "opened_at", "status"]
    missing = [field for field in required if not payload.get(field)]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")
    if not any(client.get("client_id") == payload["client_id"] for client in _load_clients()):
        raise ValueError("client_id not found.")
    matters = _load_matters()
    if any(matter.get("matter_id") == payload["matter_id"] for matter in matters):
        raise ValueError("matter_id already exists.")
    matters.append(dict(payload))
    _save_list(_path("matters"), matters)
    return dict(payload)


def register_work(payload: Dict[str, Any]) -> Dict[str, Any]:
    required = ["work_id", "client_id", "title", "type", "identifiers"]
    missing = [field for field in required if payload.get(field) in (None, "", [])]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")
    if not any(client.get("client_id") == payload["client_id"] for client in _load_clients()):
        raise ValueError("client_id not found.")
    works = _load_works()
    if any(work.get("work_id") == payload["work_id"] for work in works):
        raise ValueError("work_id already exists.")
    if not isinstance(payload.get("identifiers"), list):
        raise ValueError("identifiers must be a list.")
    works.append(dict(payload))
    _save_list(_path("works"), works)
    return dict(payload)


def register_authority(payload: Dict[str, Any]) -> Dict[str, Any]:
    required = ["authority_id", "client_id", "scope", "signed_at", "document_ref"]
    missing = [field for field in required if not payload.get(field)]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")
    if not any(client.get("client_id") == payload["client_id"] for client in _load_clients()):
        raise ValueError("client_id not found.")
    authorities = _load_authorities()
    if any(auth.get("authority_id") == payload["authority_id"] for auth in authorities):
        raise ValueError("authority_id already exists.")
    scope = payload.get("scope") or {}
    if not isinstance(scope, dict):
        raise ValueError("scope must be an object.")
    action_types = scope.get("action_types")
    if not isinstance(action_types, list) or not action_types:
        raise ValueError("scope.action_types must be a non-empty list.")
    authorities.append(dict(payload))
    _save_list(_path("authorities"), authorities)
    return dict(payload)


def list_authorities(client_id: Optional[str] = None) -> List[Dict[str, Any]]:
    authorities = _load_authorities()
    if client_id:
        return [auth for auth in authorities if auth.get("client_id") == client_id]
    return authorities


def client_exists(client_id: str, base_dir: Optional[str] = None) -> bool:
    if not client_id:
        return False
    clients = _load_list(_path_for(base_dir, "clients"))
    return any(client.get("client_id") == client_id for client in clients)


def matter_exists(matter_id: str, base_dir: Optional[str] = None) -> bool:
    if not matter_id:
        return False
    matters = _load_list(_path_for(base_dir, "matters"))
    return any(matter.get("matter_id") == matter_id for matter in matters)


def get_work(work_id: str, base_dir: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not work_id:
        return None
    works = _load_list(_path_for(base_dir, "works"))
    for work in works:
        if work.get("work_id") == work_id:
            return work
    return None


def _get_work(work_id: str) -> Optional[Dict[str, Any]]:
    for work in _load_works():
        if work.get("work_id") == work_id:
            return work
    return None


def _get_authority(authority_id: str) -> Optional[Dict[str, Any]]:
    for authority in _load_authorities():
        if authority.get("authority_id") == authority_id:
            return authority
    return None


def _scope_allows(scope: Dict[str, Any], work_id: str, action_type: str) -> bool:
    action_types = scope.get("action_types") or []
    if action_type not in action_types:
        return False
    if scope.get("all_works") is True:
        return True
    work_ids = scope.get("work_ids") or []
    return work_id in work_ids


def validate_authority(client_id: str, work_id: str, action_type: str) -> Dict[str, str]:
    if not client_id:
        return {"status": "FAIL", "reason": "client_id is required"}
    if not work_id:
        return {"status": "FAIL", "reason": "work_id is required"}
    if not action_type:
        return {"status": "FAIL", "reason": "action_type is required"}
    work = _get_work(work_id)
    if not work:
        return {"status": "FAIL", "reason": "work_id not found"}
    if work.get("client_id") != client_id:
        return {"status": "FAIL", "reason": "work does not belong to client"}
    for authority in _load_authorities():
        if authority.get("client_id") != client_id:
            continue
        if _is_expired(authority.get("expires_at")):
            continue
        scope = authority.get("scope") or {}
        if _scope_allows(scope, work_id, action_type):
            return {"status": "PASS", "reason": "authorized"}
    return {"status": "FAIL", "reason": "no active authority covers scope"}


def validate_authority_reference(
    authority_id: str, client_id: str, work_id: str, action_type: str
) -> Dict[str, str]:
    if not authority_id:
        return {"status": "FAIL", "reason": "authority_id is required"}
    authority = _get_authority(authority_id)
    if not authority:
        return {"status": "FAIL", "reason": "authority_id not found"}
    if authority.get("client_id") != client_id:
        return {"status": "FAIL", "reason": "authority does not belong to client"}
    if _is_expired(authority.get("expires_at")):
        return {"status": "FAIL", "reason": "authority expired"}
    scope = authority.get("scope") or {}
    if not _scope_allows(scope, work_id, action_type):
        return {"status": "FAIL", "reason": "authority scope does not cover work/action"}
    return {"status": "PASS", "reason": "authorized"}


def list_authorized_works(client_id: str) -> List[str]:
    works = [work for work in _load_works() if work.get("client_id") == client_id]
    authorized: List[str] = []
    for work in works:
        work_id = work.get("work_id")
        if not work_id:
            continue
        for authority in _load_authorities():
            if authority.get("client_id") != client_id:
                continue
            if _is_expired(authority.get("expires_at")):
                continue
            scope = authority.get("scope") or {}
            if scope.get("all_works") is True or work_id in (scope.get("work_ids") or []):
                authorized.append(work_id)
                break
    return sorted(set(authorized))
