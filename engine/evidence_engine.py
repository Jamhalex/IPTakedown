"""Evidence engine for immutable, traceable artifacts."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid

from engine import audit_events, audit_logger, discovery, matching, rights_registry


ALLOWED_KINDS = {
    "screenshot",
    "html",
    "html_snapshot",
    "video",
    "image",
    "pdf",
    "text",
    "other",
}
ALLOWED_SOURCE_TYPES = {
    "manual_upload",
    "screenshot_ref",
    "url_snapshot_ref",
    "note",
    "manual_paste",
    "web_hunter",
}


@dataclass
class EvidenceRecord:
    evidence_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    client_id: Optional[str] = None
    matter_id: Optional[str] = None
    item_id: Optional[str] = None
    work_id: Optional[str] = None
    match_pair_id: Optional[str] = None
    kind: str = ""
    source_type: str = ""
    source_ref: str = ""
    storage_uri: str = ""
    source: str = ""
    captured_at: str = ""
    created_at: str = ""
    created_by: Optional[str] = None
    sha256: str = ""
    size_bytes: Optional[int] = None
    locked: bool = False
    locked_at: Optional[str] = None
    locked_by_actor_id: Optional[str] = None
    chain_prev_hash: Optional[str] = None
    record_hash: str = ""
    notes: Optional[str] = None
    supersedes_evidence_id: Optional[str] = None
    version: int = 1


def _evidence_dir(base_dir: str) -> Path:
    return Path(base_dir) / "evidence"


def _records_path(base_dir: str) -> Path:
    return _evidence_dir(base_dir) / "records.jsonl"


def _index_path(base_dir: str) -> Path:
    return _evidence_dir(base_dir) / "index.json"


def ensure_evidence_dirs(base_dir: str = "data") -> Path:
    path = _evidence_dir(base_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def compute_file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8192), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in {"1", "true", "yes"}


def _immutability_enabled() -> bool:
    return _env_flag("EVIDENCE_IMMUTABLE_ENABLED", "false")


def _record_payload(record: Dict[str, Any]) -> Dict[str, Any]:
    payload = dict(record)
    payload.pop("record_hash", None)
    return payload


def _hash_record(record: Dict[str, Any]) -> str:
    payload = _record_payload(record)
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _append_record(record: Dict[str, Any], base_dir: str) -> None:
    path = _records_path(base_dir)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=True))
        handle.write("\n")


def _blob_signature(record: Dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(record.get("storage_uri") or record.get("source_ref") or ""),
        str(record.get("sha256") or ""),
        str(record.get("captured_at") or ""),
        str(record.get("source") or record.get("source_type") or ""),
    )


def _resolve_sha256_and_size(
    source_ref: str,
    existing_sha256: Optional[str] = None,
    existing_size: Optional[int] = None,
) -> tuple[str, Optional[int], Optional[str]]:
    path = Path(source_ref)
    if path.exists() and path.is_file():
        if existing_sha256:
            return existing_sha256, existing_size, None
        sha256_value = compute_file_sha256(path)
        size_bytes = path.stat().st_size
        return sha256_value, size_bytes, None
    return "", None, "source_ref_missing"


def _load_index(base_dir: str) -> Optional[Dict[str, Dict[str, Any]]]:
    path = _index_path(base_dir)
    if not path.exists():
        return None
    records_path = _records_path(base_dir)
    if records_path.exists():
        try:
            if path.stat().st_mtime < records_path.stat().st_mtime:
                return None
        except OSError:
            return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return {key: value for key, value in payload.items() if isinstance(value, dict)}


def _load_latest_records(base_dir: str) -> Dict[str, Dict[str, Any]]:
    path = _records_path(base_dir)
    records: Dict[str, Dict[str, Any]] = {}
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, dict):
                continue
            evidence_id = payload.get("evidence_id")
            if not evidence_id:
                continue
            records[str(evidence_id)] = payload
    return records


def _validate_references(
    client_id: Optional[str],
    matter_id: Optional[str],
    item_id: Optional[str],
    work_id: Optional[str],
    match_pair_id: Optional[str],
    base_dir: str,
) -> None:
    if client_id and not rights_registry.client_exists(client_id, base_dir=base_dir):
        raise ValueError("client_id not found.")
    if matter_id and not rights_registry.matter_exists(matter_id, base_dir=base_dir):
        raise ValueError("matter_id not found.")
    if work_id and not rights_registry.get_work(work_id, base_dir=base_dir):
        raise ValueError("work_id not found.")
    if item_id and not discovery.get_discovery_item(item_id, base_dir=base_dir):
        raise ValueError("item_id not found.")
    if match_pair_id and not matching.get_match_result(match_pair_id, base_dir=base_dir):
        raise ValueError("match_pair_id not found.")


def add_evidence_record(
    kind: str,
    source_type: str,
    source_ref: str,
    actor_id: str,
    client_id: Optional[str] = None,
    matter_id: Optional[str] = None,
    item_id: Optional[str] = None,
    work_id: Optional[str] = None,
    match_pair_id: Optional[str] = None,
    notes: Optional[str] = None,
    captured_at: Optional[str] = None,
    supersedes_evidence_id: Optional[str] = None,
    version: Optional[int] = None,
    base_dir: str = "data",
) -> EvidenceRecord:
    if not str(actor_id or "").strip():
        raise ValueError("actor_id is required.")
    if kind not in ALLOWED_KINDS:
        raise ValueError("kind is invalid.")
    if source_type not in ALLOWED_SOURCE_TYPES:
        raise ValueError("source_type is invalid.")
    if not str(source_ref or "").strip():
        raise ValueError("source_ref is required.")

    _validate_references(client_id, matter_id, item_id, work_id, match_pair_id, base_dir)

    ensure_evidence_dirs(base_dir)

    path = Path(source_ref)
    sha256_value = ""
    size_bytes = None
    warning = None
    if path.exists() and path.is_file():
        sha256_value = compute_file_sha256(path)
        size_bytes = path.stat().st_size
    else:
        warning = "source_ref_missing"
        if notes:
            notes = f"{notes} (source_ref_missing)"
        else:
            notes = "source_ref_missing"

    timestamp = captured_at or _now_iso()

    record = EvidenceRecord(
        evidence_id=str(uuid.uuid4()),
        client_id=client_id,
        matter_id=matter_id,
        item_id=item_id,
        work_id=work_id,
        match_pair_id=match_pair_id,
        kind=kind,
        source_type=source_type,
        source_ref=source_ref,
        storage_uri=source_ref,
        source=source_type,
        captured_at=timestamp,
        created_at=timestamp,
        created_by=actor_id,
        sha256=sha256_value,
        size_bytes=size_bytes,
        locked=False,
        chain_prev_hash=None,
        record_hash="",
        notes=notes,
        supersedes_evidence_id=supersedes_evidence_id,
        version=version or 1,
    )

    record_dict = asdict(record)
    record_dict["record_hash"] = _hash_record(record_dict)
    record.record_hash = record_dict["record_hash"]

    _append_record(record_dict, base_dir)

    meta = {
        "evidence_id": record.evidence_id,
        "kind": record.kind,
        "source_type": record.source_type,
        "source_ref": record.source_ref,
        "sha256_present": bool(record.sha256),
        "actor_id": actor_id,
        "item_id": record.item_id,
        "work_id": record.work_id,
        "match_pair_id": record.match_pair_id,
    }
    if warning:
        meta["warning"] = warning
    audit_logger.append_event(
        actor_id=actor_id,
        action="EVIDENCE_ADDED",
        before={},
        after={"evidence_id": record.evidence_id},
        meta=meta,
    )
    audit_events.record_crud(
        entity_type="evidence",
        entity_id=record.evidence_id,
        action="create",
        before={},
        after=record_dict,
        actor_id=actor_id,
        base_dir=base_dir,
        meta={"kind": record.kind, "source_type": record.source_type},
    )
    return record


def update_evidence_record(
    evidence_id: str,
    actor_id: str,
    *,
    kind: Optional[str] = None,
    source_type: Optional[str] = None,
    source_ref: Optional[str] = None,
    notes: Optional[str] = None,
    captured_at: Optional[str] = None,
    base_dir: str = "data",
) -> EvidenceRecord:
    if not str(evidence_id or "").strip():
        raise ValueError("evidence_id is required.")
    if not str(actor_id or "").strip():
        raise ValueError("actor_id is required.")

    latest = _load_latest_records(base_dir)
    current = latest.get(evidence_id)
    if not current:
        raise ValueError("evidence_id not found.")

    updated = dict(current)
    if kind is not None:
        updated["kind"] = kind
    if source_type is not None:
        updated["source_type"] = source_type
        updated["source"] = source_type
    if source_ref is not None:
        updated["source_ref"] = source_ref
        updated["storage_uri"] = source_ref
    if captured_at is not None:
        updated["captured_at"] = captured_at
    if notes is not None:
        updated["notes"] = notes

    if not updated.get("storage_uri"):
        updated["storage_uri"] = updated.get("source_ref", "")
    if not updated.get("source"):
        updated["source"] = updated.get("source_type", "")
    if not updated.get("created_at"):
        updated["created_at"] = current.get("created_at") or current.get("captured_at") or _now_iso()
    if not updated.get("created_by"):
        updated["created_by"] = current.get("created_by") or actor_id
    if not updated.get("version"):
        updated["version"] = current.get("version") or 1

    source_changed = str(updated.get("source_ref") or "") != str(current.get("source_ref") or "")
    if source_changed or not current.get("sha256"):
        sha256_value, size_bytes, warning = _resolve_sha256_and_size(
            str(updated.get("source_ref") or ""),
            existing_sha256=None,
            existing_size=None,
        )
        updated["sha256"] = sha256_value
        updated["size_bytes"] = size_bytes
        if warning:
            note_value = updated.get("notes") or ""
            updated["notes"] = f"{note_value} ({warning})".strip()
    else:
        updated["sha256"] = current.get("sha256") or ""
        updated["size_bytes"] = current.get("size_bytes")

    if captured_at is None and source_changed:
        updated["captured_at"] = _now_iso()

    blob_changed = _blob_signature(updated) != _blob_signature(current)

    if blob_changed and _immutability_enabled():
        new_id = str(uuid.uuid4())
        created_at = _now_iso()
        version = int(current.get("version") or 1) + 1
        new_record = dict(updated)
        new_record.update(
            {
                "evidence_id": new_id,
                "locked": False,
                "locked_at": None,
                "locked_by_actor_id": None,
                "chain_prev_hash": None,
                "record_hash": "",
                "supersedes_evidence_id": evidence_id,
                "version": version,
                "created_at": created_at,
                "created_by": actor_id,
            }
        )
        new_record["record_hash"] = _hash_record(new_record)
        _append_record(new_record, base_dir)

        audit_logger.append_event(
            actor_id=actor_id,
            action="EVIDENCE_VERSIONED",
            before=current,
            after=new_record,
            meta={
                "supersedes_evidence_id": evidence_id,
                "new_evidence_id": new_id,
            },
        )
        audit_events.record_crud(
            entity_type="evidence",
            entity_id=new_id,
            action="create",
            before={},
            after=new_record,
            actor_id=actor_id,
            base_dir=base_dir,
            meta={"supersedes_evidence_id": evidence_id, "version": version},
        )
        return EvidenceRecord(**new_record)

    updated["chain_prev_hash"] = current.get("record_hash")
    updated["record_hash"] = _hash_record(updated)
    _append_record(updated, base_dir)

    audit_logger.append_event(
        actor_id=actor_id,
        action="EVIDENCE_UPDATED",
        before=current,
        after=updated,
        meta={"evidence_id": evidence_id},
    )
    audit_events.record_crud(
        entity_type="evidence",
        entity_id=str(evidence_id),
        action="update",
        before=current,
        after=updated,
        actor_id=actor_id,
        base_dir=base_dir,
    )
    return EvidenceRecord(**updated)


def lock_evidence(
    evidence_id: str,
    actor_id: str,
    reason: Optional[str] = None,
    base_dir: str = "data",
) -> EvidenceRecord:
    if not str(evidence_id or "").strip():
        raise ValueError("evidence_id is required.")
    if not str(actor_id or "").strip():
        raise ValueError("actor_id is required.")

    latest = _load_latest_records(base_dir)
    current = latest.get(evidence_id)
    if not current:
        raise ValueError("evidence_id not found.")
    if current.get("locked") is True:
        return EvidenceRecord(**current)

    updated = dict(current)
    updated["locked"] = True
    updated["locked_at"] = _now_iso()
    updated["locked_by_actor_id"] = actor_id
    if reason:
        updated["notes"] = reason
    updated["chain_prev_hash"] = current.get("record_hash")
    updated["record_hash"] = _hash_record(updated)

    _append_record(updated, base_dir)

    audit_logger.append_event(
        actor_id=actor_id,
        action="EVIDENCE_LOCKED",
        before={"evidence_id": evidence_id, "locked": current.get("locked")},
        after={"evidence_id": evidence_id, "locked": True},
        meta={"evidence_id": evidence_id, "actor_id": actor_id, "reason": reason},
    )
    audit_events.record_crud(
        entity_type="evidence",
        entity_id=str(evidence_id),
        action="update",
        before=current,
        after=updated,
        actor_id=actor_id,
        base_dir=base_dir,
        meta={"change": "lock"},
    )
    return EvidenceRecord(**updated)


def verify_evidence_integrity(
    evidence_id: str,
    base_dir: str = "data",
    actor_id: Optional[str] = None,
) -> Dict[str, Any]:
    if not str(evidence_id or "").strip():
        raise ValueError("evidence_id is required.")
    latest = _load_latest_records(base_dir)
    current = latest.get(evidence_id)
    if not current:
        raise ValueError("evidence_id not found.")

    source_ref = str(current.get("source_ref") or "")
    expected_sha256 = str(current.get("sha256") or "")
    actual_sha256 = ""
    path = Path(source_ref)
    if path.exists() and path.is_file():
        actual_sha256 = compute_file_sha256(path)
    mismatch = expected_sha256 != actual_sha256
    ok = bool(actual_sha256) and not mismatch
    result = {
        "ok": ok,
        "expected_sha256": expected_sha256,
        "actual_sha256": actual_sha256,
        "path": source_ref,
        "mismatch": mismatch,
    }

    audit_logger.append_event(
        actor_id=actor_id or "system",
        action="EVIDENCE_VERIFY_RUN",
        before={},
        after={"evidence_id": evidence_id},
        meta={
            "evidence_id": evidence_id,
            "ok": ok,
            "mismatch": mismatch,
            "actor_id": actor_id,
            "path": source_ref,
        },
    )
    return result


def list_evidence(
    locked: Optional[bool] = None,
    client_id: Optional[str] = None,
    item_id: Optional[str] = None,
    limit: Optional[int] = None,
    base_dir: str = "data",
) -> List[EvidenceRecord]:
    if locked is not None and not isinstance(locked, bool):
        raise ValueError("locked must be true or false.")
    if limit is not None and (not isinstance(limit, int) or limit <= 0):
        raise ValueError("limit must be a positive integer.")

    records = _load_index(base_dir) or _load_latest_records(base_dir)
    results: List[EvidenceRecord] = []
    for record in records.values():
        if locked is not None and record.get("locked") is not locked:
            continue
        if client_id and record.get("client_id") != client_id:
            continue
        if item_id and record.get("item_id") != item_id:
            continue
        results.append(EvidenceRecord(**record))
    results.sort(key=lambda entry: (entry.captured_at or "", entry.evidence_id or ""))
    if limit is not None:
        return results[:limit]
    return results


def rebuild_evidence_index(base_dir: str = "data") -> Dict[str, Any]:
    records = _load_latest_records(base_dir)
    path = _index_path(base_dir)
    ensure_evidence_dirs(base_dir)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(records, handle, sort_keys=True, ensure_ascii=True, indent=2)

    audit_logger.append_event(
        actor_id="system",
        action="EVIDENCE_INDEX_REBUILT",
        before={},
        after={"total_evidence_ids": len(records)},
        meta={"total_evidence_ids": len(records), "output_path": str(path)},
    )
    return {"total_evidence_ids": len(records), "index_path": str(path)}


def is_locked(evidence_id: str, base_dir: str = "data") -> bool:
    if not str(evidence_id or "").strip():
        return False
    records = _load_index(base_dir) or _load_latest_records(base_dir)
    record = records.get(evidence_id)
    if not record:
        return False
    return bool(record.get("locked") is True)


def extract_evidence_ids(evidence_package: Dict[str, Any]) -> List[str]:
    for key in ("evidence_ids", "item_hashes", "items"):
        value = evidence_package.get(key)
        if value is None:
            continue
        if isinstance(value, list):
            return [str(item) for item in value if str(item)]
        return [str(value)] if str(value) else []
    return []


def verify_locked(evidence_ids: List[str], base_dir: str = "data") -> bool:
    if not evidence_ids:
        return True
    for evidence_id in evidence_ids:
        if not is_locked(evidence_id, base_dir=base_dir):
            return False
    return True


def get_evidence_record(evidence_id: str, base_dir: str = "data") -> Optional[EvidenceRecord]:
    if not str(evidence_id or "").strip():
        return None
    records = _load_index(base_dir) or _load_latest_records(base_dir)
    record = records.get(evidence_id)
    if isinstance(record, dict):
        return EvidenceRecord(**record)
    return None
