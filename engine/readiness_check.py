"""System readiness checks (read-only)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple

from engine import evidence_engine, notice_builder


FAILED_JOB_THRESHOLD_DAYS = 7


@dataclass
class Finding:
    severity: str
    finding: str
    detail: str


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _data_dir(base_dir: str = "data") -> Path:
    if base_dir == "data":
        return _root_dir() / "data"
    return Path(base_dir)


def _registry_dir(registry_dir: str | None = None) -> Path:
    if registry_dir:
        return Path(registry_dir)
    return _root_dir() / "registry" / "providers"


def _parse_iso8601(value: str) -> datetime | None:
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


def _load_json(path: Path) -> Dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if isinstance(payload, dict):
            return payload
    except Exception:
        return None
    return None


def _check_directories(findings: List[Finding], data_dir: Path, registry_dir: Path) -> None:
    required = [
        data_dir,
        data_dir / "notices",
        data_dir / "transmissions",
        data_dir / "counter_notices",
        data_dir / "post_send",
        registry_dir,
    ]
    for path in required:
        if not path.exists():
            findings.append(
                Finding(
                    severity="FAIL",
                    finding="missing_directory",
                    detail=f"Missing directory: {path}",
                )
            )


def _check_audit_log_writable(findings: List[Finding], data_dir: Path) -> None:
    audit_path = data_dir / "audit.log"
    if audit_path.exists():
        if not os.access(audit_path, os.W_OK):
            findings.append(
                Finding(
                    severity="FAIL",
                    finding="audit_log_not_writable",
                    detail=f"Audit log not writable: {audit_path}",
                )
            )
        return
    if data_dir.exists() and not os.access(data_dir, os.W_OK):
        findings.append(
            Finding(
                severity="FAIL",
                finding="audit_log_dir_not_writable",
                detail=f"Audit log directory not writable: {data_dir}",
            )
        )


def _check_notice_states(findings: List[Finding], data_dir: Path) -> None:
    notices_dir = data_dir / "notices"
    if not notices_dir.exists():
        return
    illegal: List[str] = []
    for path in notices_dir.glob("*.json"):
        payload = _load_json(path)
        if not payload:
            continue
        state = payload.get("state")
        if state not in notice_builder.NOTICE_STATES:
            notice_id = payload.get("notice_id") or path.stem.split("__")[0]
            illegal.append(str(notice_id))
    if illegal:
        findings.append(
            Finding(
                severity="FAIL",
                finding="illegal_notice_state",
                detail=f"Illegal notice states for: {', '.join(sorted(illegal))}",
            )
        )


def _check_provider_registry(findings: List[Finding], registry_dir: Path) -> None:
    index_path = registry_dir / "index.json"
    if not index_path.exists():
        findings.append(
            Finding(
                severity="FAIL",
                finding="provider_registry_missing",
                detail=f"Missing provider registry index: {index_path}",
            )
        )


def _check_failed_jobs(findings: List[Finding], data_dir: Path) -> None:
    transmissions_dir = data_dir / "transmissions"
    if not transmissions_dir.exists():
        return
    now = datetime.now(timezone.utc)
    stale: List[str] = []
    for path in transmissions_dir.glob("*.json"):
        payload = _load_json(path)
        if not payload:
            continue
        if payload.get("state") != "failed":
            continue
        created_at = _parse_iso8601(str(payload.get("created_at") or ""))
        if not created_at:
            stale.append(payload.get("job_id") or path.stem.split("__")[0])
            continue
        if now - created_at >= timedelta(days=FAILED_JOB_THRESHOLD_DAYS):
            stale.append(payload.get("job_id") or path.stem.split("__")[0])
    if stale:
        findings.append(
            Finding(
                severity="WARN",
                finding="stale_failed_jobs",
                detail=f"Failed jobs beyond threshold: {', '.join(sorted(stale))}",
            )
        )


def _check_rate_limits(findings: List[Finding], registry_dir: Path) -> None:
    if not registry_dir.exists():
        return
    missing: List[str] = []
    for path in registry_dir.glob("*.json"):
        if path.name == "index.json":
            continue
        payload = _load_json(path) or {}
        provider_id = payload.get("provider_id") or path.stem
        constraints = payload.get("constraints") or {}
        rate_limit = constraints.get("rate_limit") or {}
        if not rate_limit.get("max_per_day") and not rate_limit.get("max_per_hour"):
            missing.append(str(provider_id))
    if missing:
        findings.append(
            Finding(
                severity="WARN",
                finding="rate_limit_missing",
                detail=f"Rate limits missing for providers: {', '.join(sorted(missing))}",
            )
        )


def _check_evidence_index(findings: List[Finding], data_dir: Path) -> None:
    evidence_dir = data_dir / "evidence"
    records_path = evidence_dir / "records.jsonl"
    if not records_path.exists():
        return
    index_path = evidence_dir / "index.json"
    if not index_path.exists():
        findings.append(
            Finding(
                severity="WARN",
                finding="evidence_index_missing",
                detail=f"Evidence index missing: {index_path}",
            )
        )
        return
    try:
        if index_path.stat().st_mtime < records_path.stat().st_mtime:
            findings.append(
                Finding(
                    severity="WARN",
                    finding="evidence_index_stale",
                    detail=f"Evidence index stale: {index_path}",
                )
            )
    except OSError:
        findings.append(
            Finding(
                severity="WARN",
                finding="evidence_index_unreadable",
                detail=f"Evidence index unreadable: {index_path}",
            )
        )


def _check_notice_evidence(findings: List[Finding], data_dir: Path) -> None:
    notices_dir = data_dir / "notices"
    if not notices_dir.exists():
        return
    missing: List[str] = []
    unlocked: List[str] = []
    base_dir = str(data_dir)
    for path in notices_dir.glob("*.json"):
        payload = _load_json(path)
        if not payload:
            continue
        state = payload.get("state")
        if state != "approved":
            continue
        evidence = payload.get("evidence_package") or {}
        if evidence.get("state") != "locked":
            missing.append(str(payload.get("notice_id") or path.stem.split("__")[0]))
            continue
        evidence_ids = evidence_engine.extract_evidence_ids(evidence)
        if evidence_ids and not evidence_engine.verify_locked(evidence_ids, base_dir=base_dir):
            unlocked.append(str(payload.get("notice_id") or path.stem.split("__")[0]))
    if missing:
        findings.append(
            Finding(
                severity="WARN",
                finding="approved_notice_missing_evidence_lock",
                detail=f"Approved notices missing lock: {', '.join(sorted(set(missing)))}",
            )
        )
    if unlocked:
        findings.append(
            Finding(
                severity="WARN",
                finding="approved_notice_unlocked_evidence",
                detail=f"Approved notices with unlocked evidence: {', '.join(sorted(set(unlocked)))}",
            )
        )


def run_readiness_check(
    base_dir: str = "data", registry_dir: str | None = None
) -> Dict[str, Any]:
    findings: List[Finding] = []
    data_dir = _data_dir(base_dir=base_dir)
    providers_dir = _registry_dir(registry_dir)

    _check_directories(findings, data_dir, providers_dir)
    _check_audit_log_writable(findings, data_dir)
    _check_notice_states(findings, data_dir)
    _check_provider_registry(findings, providers_dir)
    _check_failed_jobs(findings, data_dir)
    _check_rate_limits(findings, providers_dir)
    _check_evidence_index(findings, data_dir)
    _check_notice_evidence(findings, data_dir)

    severity_order = {"FAIL": 2, "WARN": 1, "PASS": 0}
    max_severity = max((severity_order.get(finding.severity, 0) for finding in findings), default=0)
    status = "PASS"
    if max_severity == 2:
        status = "FAIL"
    elif max_severity == 1:
        status = "WARN"

    return {
        "status": status,
        "findings": [finding.__dict__ for finding in findings],
    }
