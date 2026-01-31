"""Engine access layer for the Lawyer Interface."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from engine import (
    audit_logger,
    evidence_engine,
    notice_builder,
    ops_index,
    payload_builder,
    provider_registry,
    readiness_check,
    rights_registry,
    send_button,
    send_button_store,
    work_queues,
)
from engine import notice_store
from ui import config
from ui import system_ops


def get_base_paths() -> Tuple[Path, Path, Path]:
    base_root = config.ensure_app_data_dir()
    data_dir = base_root / "data"
    registry_dir = config.get_registry_dir(base_root)
    return base_root, data_dir, registry_dir


def mark_client_hunt_completed_and_activate(client_id, data_dir, registry_dir):
    from pathlib import Path
    import json

    clients_path = Path(data_dir) / "rights" / "clients.json"
    if not clients_path.exists():
        raise ValueError("Client not found")

    raw = clients_path.read_text(encoding="utf-8")
    try:
        clients = json.loads(raw) if raw.strip() else []
    except json.JSONDecodeError:
        raise ValueError("Invalid client registry.")

    client = None
    for record in clients:
        if str(record.get("client_id") or "") == client_id:
            client = record
            break

    if not client:
        raise ValueError("Client not found")

    client["hunt_completed"] = True
    client["status"] = "active"

    clients_path.write_text(json.dumps(clients, indent=2))


@contextmanager
def _engine_paths(data_dir: Path, registry_dir: Path) -> Iterable[None]:
    original_notices_dir = notice_store._notices_dir
    original_audit_path = audit_logger._audit_log_path
    original_registry_dir = provider_registry._registry_dir
    original_rights_dir = rights_registry._rights_dir

    def _patched_notices_dir() -> Path:
        path = data_dir / "notices"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _patched_audit_path() -> Path:
        path = data_dir / "audit.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _patched_registry_dir() -> Path:
        return registry_dir

    def _patched_rights_dir() -> Path:
        path = data_dir / "rights"
        path.mkdir(parents=True, exist_ok=True)
        return path

    notice_store._notices_dir = _patched_notices_dir
    audit_logger._audit_log_path = _patched_audit_path
    provider_registry._registry_dir = _patched_registry_dir
    rights_registry._rights_dir = _patched_rights_dir
    try:
        yield
    finally:
        notice_store._notices_dir = original_notices_dir
        audit_logger._audit_log_path = original_audit_path
        provider_registry._registry_dir = original_registry_dir
        rights_registry._rights_dir = original_rights_dir


def load_ops_index(data_dir: Path) -> ops_index.OpsIndex:
    return ops_index.load_ops_index(base_dir=str(data_dir))


def build_work_queues(index: ops_index.OpsIndex) -> Dict[str, List[Dict[str, Any]]]:
    now_iso = datetime.now(timezone.utc).isoformat()
    return work_queues.build_work_queues(index, now_iso)


def run_readiness_check(data_dir: Path, registry_dir: Path) -> Dict[str, Any]:
    return readiness_check.run_readiness_check(
        base_dir=str(data_dir), registry_dir=str(registry_dir)
    )


def list_cases(data_dir: Path) -> List[Dict[str, Any]]:
    index = load_ops_index(data_dir)
    records = list(index.notices.values())
    records.sort(key=lambda item: str(item.get("notice_id") or ""))
    return records


def get_case(notice_id: str, data_dir: Path) -> Dict[str, Any]:
    index = load_ops_index(data_dir)
    notice = index.notices.get(notice_id)
    if not notice:
        raise FileNotFoundError(f"Notice not found: {notice_id}")
    return notice


def list_send_intents(
    data_dir: Path, status: Optional[str] = None
) -> List[Dict[str, Any]]:
    return send_button_store.list_intents(base_dir=str(data_dir), status=status)


def find_open_intent(notice_id: str, data_dir: Path) -> Optional[Dict[str, Any]]:
    return send_button_store.find_open_intent_for_notice(
        notice_id, base_dir=str(data_dir)
    )


def generate_review_packet(
    notice_id: str, data_dir: Path, registry_dir: Path
) -> Dict[str, Any]:
    notice = get_case(notice_id, data_dir)
    provider_id = (notice.get("provider_routing") or {}).get("provider_id")
    if not provider_id:
        raise ValueError("provider_id is required in provider_routing.")

    with _engine_paths(data_dir, registry_dir):
        provider = provider_registry.load_provider(str(provider_id))
        method = send_button._select_method(notice, provider)
        context = payload_builder.build_payload_context(
            notice_id, method, preview=True
        )
        packet = context["review_packet"]
        if is_dataclass(packet):
            return asdict(packet)
        if isinstance(packet, dict):
            return dict(packet)
        raise ValueError("review_packet is invalid.")


def submit_review(
    notice_id: str, actor_id: str, data_dir: Path, registry_dir: Path
) -> Dict[str, Any]:
    with _engine_paths(data_dir, registry_dir):
        notice = notice_store.load_notice(notice_id)
        notice_obj = notice_builder.notice_from_dict(
            notice, base_dir=str(data_dir)
        )
        updated = notice_builder.submit_for_review(notice_obj, actor_id)
        notice_store.save_notice(asdict(updated))
        return asdict(updated)


def approve(
    notice_id: str, actor_id: str, data_dir: Path, registry_dir: Path
) -> Dict[str, Any]:
    with _engine_paths(data_dir, registry_dir):
        notice = notice_store.load_notice(notice_id)
        notice_obj = notice_builder.notice_from_dict(
            notice, base_dir=str(data_dir)
        )
        updated = notice_builder.approve_notice(
            notice_obj, actor_id, base_dir=str(data_dir)
        )
        notice_store.save_notice(asdict(updated))
        return asdict(updated)


def press_send(
    notice_id: str, actor_id: str, data_dir: Path, registry_dir: Path
) -> Dict[str, Any]:
    with _engine_paths(data_dir, registry_dir):
        return send_button.press_send(
            notice_id, actor_id, base_dir=str(data_dir)
        )


def confirm_send(
    send_id: str,
    actor_id: str,
    receipt_payload: Dict[str, Any],
    data_dir: Path,
    registry_dir: Path,
) -> Dict[str, Any]:
    with _engine_paths(data_dir, registry_dir):
        return send_button.confirm_sent(
            send_id, actor_id, receipt_payload, base_dir=str(data_dir)
        )


def list_registry(kind: str, data_dir: Path) -> List[Dict[str, Any]]:
    path = rights_registry._path_for(str(data_dir), kind)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, list):
        raise ValueError(f"Invalid registry file: {path}")
    return list(payload)


def add_client(payload: Dict[str, Any], data_dir: Path, registry_dir: Path) -> Dict[str, Any]:
    with _engine_paths(data_dir, registry_dir):
        record = rights_registry.register_client(payload)
    return dict(record)


def add_matter(payload: Dict[str, Any], data_dir: Path, registry_dir: Path) -> Dict[str, Any]:
    with _engine_paths(data_dir, registry_dir):
        record = rights_registry.register_matter(payload)
    return dict(record)


def add_work(payload: Dict[str, Any], data_dir: Path, registry_dir: Path) -> Dict[str, Any]:
    with _engine_paths(data_dir, registry_dir):
        record = rights_registry.register_work(payload)
    return dict(record)


def add_authority(payload: Dict[str, Any], data_dir: Path, registry_dir: Path) -> Dict[str, Any]:
    with _engine_paths(data_dir, registry_dir):
        record = rights_registry.register_authority(payload)
    return dict(record)


def list_evidence(data_dir: Path) -> List[Dict[str, Any]]:
    records = evidence_engine.list_evidence(base_dir=str(data_dir))
    return [asdict(record) for record in records]


def lock_evidence(
    evidence_id: str,
    actor_id: str,
    reason: Optional[str],
    data_dir: Path,
    registry_dir: Path,
) -> Dict[str, Any]:
    with _engine_paths(data_dir, registry_dir):
        record = evidence_engine.lock_evidence(
            evidence_id, actor_id, reason=reason, base_dir=str(data_dir)
        )
    if is_dataclass(record):
        return asdict(record)
    return dict(record)


def report_evidence_integrity(evidence_id: str, data_dir: Path) -> Dict[str, Any]:
    record = evidence_engine.get_evidence_record(evidence_id, base_dir=str(data_dir))
    if not record:
        raise ValueError("evidence_id not found.")
    source_ref = str(record.source_ref or "")
    actual_sha256 = ""
    path = Path(source_ref)
    if path.exists() and path.is_file():
        actual_sha256 = evidence_engine.compute_file_sha256(path)
    expected_sha256 = str(record.sha256 or "")
    mismatch = bool(actual_sha256) and expected_sha256 != actual_sha256
    return {
        "evidence_id": record.evidence_id,
        "expected_sha256": expected_sha256,
        "actual_sha256": actual_sha256,
        "path": source_ref,
        "mismatch": mismatch,
        "locked": bool(record.locked),
    }


def list_providers(data_dir: Path, registry_dir: Path) -> List[Dict[str, Any]]:
    with _engine_paths(data_dir, registry_dir):
        return provider_registry._load_registry()


def load_outbox_artifacts(outbox_path: str) -> Dict[str, str]:
    path = Path(outbox_path)
    artifacts: Dict[str, str] = {}
    if not path.exists():
        return artifacts

    instructions = path / "instructions.txt"
    if instructions.exists():
        artifacts["instructions"] = instructions.read_text(encoding="utf-8")

    email_path = path / "notice.eml"
    if email_path.exists():
        artifacts["email_text"] = email_path.read_text(encoding="utf-8")

    form_fields = path / "form_fields.json"
    if form_fields.exists():
        with form_fields.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        artifacts["form_text"] = json.dumps(
            payload, sort_keys=True, ensure_ascii=True, indent=2
        )

    payload_path = path / "payload.json"
    if payload_path.exists():
        with payload_path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        artifacts["payload_text"] = json.dumps(
            payload, sort_keys=True, ensure_ascii=True, indent=2
        )

    return artifacts


def open_outbox_folder(notice_id: str, data_dir: Path) -> None:
    intent = find_open_intent(notice_id, data_dir)
    if not intent:
        raise ValueError("No open send packet for this case.")
    outbox_path = str(intent.get("outbox_path") or "")
    if not outbox_path:
        raise ValueError("Outbox path not available.")
    outbox_dir = data_dir / "outbox"
    if not system_ops.is_within_base(Path(outbox_path), outbox_dir):
        raise ValueError("Outbox path is outside the app data directory.")
    system_ops.open_folder(outbox_path)


def send_timeline(notice_id: str, data_dir: Path) -> List[Dict[str, Any]]:
    audit_path = data_dir / "audit.log"
    return audit_logger.build_send_timeline(notice_id, log_path=audit_path)


def notice_audit_events(
    notice_id: str, data_dir: Path
) -> List[Dict[str, Any]]:
    index = load_ops_index(data_dir)
    events = []
    for event in index.audit_events:
        meta = event.get("meta") or {}
        event_notice_id = (
            meta.get("notice_id")
            or (event.get("after") or {}).get("notice_id")
            or (event.get("before") or {}).get("notice_id")
        )
        if str(event_notice_id or "") == notice_id:
            events.append(event)
    return events
