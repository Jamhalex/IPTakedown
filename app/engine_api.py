from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TypeVar

from engine import (
    audit_logger,
    deadline_store,
    discovery,
    evidence_engine,
    kpi,
    matching,
    notice_builder,
    notice_store,
    ops_index,
    rights_registry,
    review_decisions,
    send_button,
    send_button_store,
    case_links,
)
from .db import fetch_all
from .http_api import create_http_app

try:
    app = create_http_app()
    ENGINE_API_AVAILABLE = True
except RuntimeError:
    app = None  # type: ignore[assignment]
    ENGINE_API_AVAILABLE = False

T = TypeVar("T")


class EngineAPIError(RuntimeError):
    """Raised when a desktop engine action fails."""


_base_dir: Optional[str] = None

_original_notices_dir = notice_store._notices_dir
_original_audit_log_path = audit_logger._audit_log_path
_original_rights_dir = rights_registry._rights_dir
_original_rights_dir_for = rights_registry._rights_dir_for
_original_deadlines_dir = deadline_store._deadlines_dir


def configure_engine(base_dir: str) -> None:
    """Patch core storage helpers to point at a writable base directory."""
    global _base_dir
    resolved = str(Path(base_dir).resolve())
    _base_dir = resolved
    _patch_notice_store(resolved)
    _patch_audit_logger(resolved)
    _patch_rights_registry(resolved)
    _patch_deadline_store(resolved)


def reset_engine() -> None:
    """Restore the original engine helpers and drop configured base."""
    global _base_dir
    _base_dir = None
    notice_store._notices_dir = _original_notices_dir
    audit_logger._audit_log_path = _original_audit_log_path
    rights_registry._rights_dir = _original_rights_dir
    rights_registry._rights_dir_for = _original_rights_dir_for
    deadline_store._deadlines_dir = _original_deadlines_dir


def _ensure_configured() -> str:
    if not _base_dir:
        raise EngineAPIError("Engine is not configured. Call configure_engine().")
    return _base_dir


def _safe_execute(func: Callable[[], T]) -> T:
    try:
        return func()
    except EngineAPIError:
        raise
    except Exception as exc:
        raise EngineAPIError(str(exc)) from exc


def _load_registry_records(kind: str) -> List[Dict[str, Any]]:
    base_dir = _ensure_configured()
    path = rights_registry._path_for(base_dir, kind)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, list):
        raise ValueError(f"Invalid registry file: {path}")
    return [dict(record) for record in payload if isinstance(record, dict)]


def list_clients() -> List[Dict[str, Any]]:
    return _safe_execute(lambda: _load_registry_records("clients"))


def list_matters() -> List[Dict[str, Any]]:
    return _safe_execute(lambda: _load_registry_records("matters"))


def list_works() -> List[Dict[str, Any]]:
    return _safe_execute(lambda: _load_registry_records("works"))


def list_authorities() -> List[Dict[str, Any]]:
    return _safe_execute(lambda: _load_registry_records("authorities"))


def ops_dashboard() -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        index = ops_index.load_ops_index(base_dir=base_dir)
        counts = _dashboard_counts(index)
        meta: Dict[str, Any] = {
            "notices": index.notices,
            "send_intents": index.send_intents,
            "discovery_items": index.discovery_items,
            "matching_results": index.matching_results,
            "audit_events": index.audit_events,
            "kpis": kpi.compute_kpis(index),
            "meta": index.meta,
        }
        return {"counts": counts, "meta": meta}

    return _safe_execute(runner)


def _dashboard_counts(index: ops_index.OpsIndex) -> Dict[str, int]:
    discovery_pending = sum(
        1 for record in index.discovery_items.values() if record.get("status") == "discovered"
    )
    matches_pending = sum(
        1 for record in index.matching_results.values() if record.get("status") == "computed"
    )
    notices_in_review = sum(
        1 for record in index.notices.values() if record.get("state") == "in_review"
    )
    notices_approved = sum(
        1 for record in index.notices.values() if record.get("state") == "approved"
    )
    send_queue = sum(
        1 for record in index.send_intents.values() if record.get("status") == "queued"
    )
    return {
        "discovery_pending": discovery_pending,
        "matches_pending": matches_pending,
        "notices_in_review": notices_in_review,
        "notices_approved": notices_approved,
        "send_queue": send_queue,
    }


def add_discovery(
    url: str,
    actor_id: str,
    *,
    source: str = "desktop",
    client_id: Optional[str] = None,
    matter_id: Optional[str] = None,
    status: str = "discovered",
    metadata: Optional[Dict[str, Any]] = None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        item = discovery.DiscoveryItem(
            client_id=client_id,
            matter_id=matter_id,
            source=source,
            url=url,
            status=status,
            discovered_by=actor_id,
            metadata=metadata,
            notes=notes,
        )
        record = discovery.add_discovery_item(item, base_dir=base_dir)
        payload = asdict(record)
        return {"items": [payload]}

    return _safe_execute(runner)


def list_discovery() -> List[Dict[str, Any]]:
    return _safe_execute(lambda: discovery.list_discovery_items(base_dir=_ensure_configured()))


def compute_match(work_id: str, item_id: str, actor_id: str) -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        record = matching.compute_match(
            work_id, item_id, base_dir=base_dir, actor_id=actor_id
        )
        return asdict(record)

    return _safe_execute(runner)


def list_matches() -> List[Dict[str, Any]]:
    def runner() -> List[Dict[str, Any]]:
        base_dir = _ensure_configured()
        return [asdict(result) for result in matching.list_matches(base_dir=base_dir)]

    return _safe_execute(runner)


def set_match_status(
    pair_id: str, new_status: str, actor_id: str, *, reason: Optional[str] = None
) -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        record = matching.mark_match_status(
            pair_id, new_status, actor_id, reason=reason, base_dir=base_dir
        )
        return asdict(record)

    return _safe_execute(runner)


def evidence_add_record(
    kind: str,
    source_type: str,
    source_ref: str,
    actor_id: str,
    *,
    client_id: Optional[str] = None,
    matter_id: Optional[str] = None,
    item_id: Optional[str] = None,
    work_id: Optional[str] = None,
    match_pair_id: Optional[str] = None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        record = evidence_engine.add_evidence_record(
            kind=kind,
            source_type=source_type,
            source_ref=source_ref,
            actor_id=actor_id,
            client_id=client_id,
            matter_id=matter_id,
            item_id=item_id,
            work_id=work_id,
            match_pair_id=match_pair_id,
            notes=notes,
            base_dir=base_dir,
        )
        return asdict(record)

    return _safe_execute(runner)


def evidence_list() -> List[Dict[str, Any]]:
    return _safe_execute(
        lambda: [asdict(record) for record in evidence_engine.list_evidence(base_dir=_ensure_configured())]
    )


def evidence_lock(evidence_id: str, actor_id: str, *, reason: Optional[str] = None) -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        record = evidence_engine.lock_evidence(
            evidence_id, actor_id, reason=reason, base_dir=base_dir
        )
        return asdict(record)

    return _safe_execute(runner)


def notice_build_draft(payload: Dict[str, Any], actor_id: str) -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        notice = notice_builder.build_canonical_notice(payload, base_dir=base_dir)
        notice_store.save_notice(asdict(notice))
        return {"notice": asdict(notice)}

    return _safe_execute(runner)


def notice_submit_review(notice_id: str, actor_id: str) -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        notice = notice_store.load_notice(notice_id)
        notice_obj = notice_builder.notice_from_dict(notice, base_dir=base_dir)
        updated = notice_builder.submit_for_review(notice_obj, actor_id)
        notice_store.save_notice(asdict(updated))
        return asdict(updated)

    return _safe_execute(runner)


def notice_approve(notice_id: str, actor_id: str) -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        notice = notice_store.load_notice(notice_id)
        notice_obj = notice_builder.notice_from_dict(notice, base_dir=base_dir)
        updated = notice_builder.approve_notice(
            notice_obj, actor_id, base_dir=base_dir
        )
        notice_store.save_notice(asdict(updated))
        return asdict(updated)

    return _safe_execute(runner)


def press_send(notice_id: str, actor_id: str) -> Dict[str, Any]:
    return _safe_execute(lambda: send_button.press_send(notice_id, actor_id, base_dir=_ensure_configured()))


def confirm_send(send_id: str, actor_id: str, receipt_payload: Dict[str, Any]) -> Dict[str, Any]:
    return _safe_execute(
        lambda: send_button.confirm_sent(
            send_id, actor_id, receipt_payload, base_dir=_ensure_configured()
        )
    )


def audit_timeline(notice_id: Optional[str] = None, send_id: Optional[str] = None) -> List[Dict[str, Any]]:
    def runner() -> List[Dict[str, Any]]:
        base_dir = _ensure_configured()
        target_notice_id = notice_id
        if not target_notice_id:
            if not send_id:
                raise ValueError("notice_id or send_id is required.")
            intent = send_button_store.get_intent(send_id, base_dir=base_dir)
            target_notice_id = str(intent.get("notice_id") or "")
            if not target_notice_id:
                raise ValueError("Send intent is missing notice_id.")
        log_path = Path(base_dir) / "audit.log"
        return audit_logger.build_send_timeline(target_notice_id, log_path=log_path)

    return _safe_execute(runner)


def link_evidence_to_work(case_id: str, evidence_id: str, work_id: str, actor_id: str) -> Dict[str, Any]:
    return _safe_execute(
        lambda: case_links.linkEvidenceToWork(
            case_id=case_id,
            evidence_id=evidence_id,
            work_id=work_id,
            actor_id=actor_id,
        )
    )


def link_target_to_case(case_id: str, target_id: str, actor_id: str) -> Dict[str, Any]:
    return _safe_execute(
        lambda: case_links.linkTargetToCase(
            case_id=case_id,
            target_id=target_id,
            actor_id=actor_id,
        )
    )


def create_review_decision(
    case_id: str,
    review_type: str,
    decision: str,
    rationale: Optional[str],
    reviewer_id: str,
) -> Dict[str, Any]:
    return _safe_execute(
        lambda: review_decisions.create_review_decision(
            case_id=case_id,
            review_type=review_type,
            decision=decision,
            rationale=rationale,
            reviewer_id=reviewer_id,
            base_dir=_ensure_configured(),
        )
    )


def list_review_decisions(case_id: str) -> List[Dict[str, Any]]:
    return _safe_execute(lambda: review_decisions.list_review_decisions(case_id))


def register_authority(payload: Dict[str, Any]) -> Dict[str, Any]:
    def runner() -> Dict[str, Any]:
        base_dir = _ensure_configured()
        record = rights_registry.register_authority(payload)
        return dict(record)

    return _safe_execute(runner)


def _patch_notice_store(base_dir: str) -> None:
    def notices_dir() -> Path:
        path = Path(base_dir) / "notices"
        path.mkdir(parents=True, exist_ok=True)
        return path

    notice_store._notices_dir = notices_dir


def _patch_audit_logger(base_dir: str) -> None:
    def audit_log_path() -> Path:
        path = Path(base_dir) / "audit.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        return path

    audit_logger._audit_log_path = audit_log_path


def _patch_rights_registry(base_dir: str) -> None:
    def rights_dir() -> Path:
        path = Path(base_dir) / "rights"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def rights_dir_for(override: Optional[str]) -> Path:
        if override:
            target = Path(override) / "rights"
        else:
            target = Path(base_dir) / "rights"
        target.mkdir(parents=True, exist_ok=True)
        return target

    rights_registry._rights_dir = rights_dir
    rights_registry._rights_dir_for = rights_dir_for


def _patch_deadline_store(base_dir: str) -> None:
    def deadlines_dir(_: str = "data") -> Path:
        path = Path(base_dir) / "deadlines"
        path.mkdir(parents=True, exist_ok=True)
        return path

    deadline_store._deadlines_dir = deadlines_dir


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in {"1", "true", "yes"}


if __name__ == "__main__":
    host = os.getenv("FLASK_RUN_HOST", "0.0.0.0")
    port = int(os.getenv("FLASK_RUN_PORT", "5000"))
    debug = _env_flag("FLASK_DEBUG")
    app.run(host=host, port=port, debug=debug)
