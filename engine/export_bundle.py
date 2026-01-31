"""Export notice bundles for internal review and archiving."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List

from engine import audit_logger, payload_builder


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _exports_root() -> Path:
    root = _root_dir() / "exports"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _timestamp_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)


def _evidence_manifest(notice: Dict[str, Any]) -> Dict[str, Any]:
    evidence = dict(notice.get("evidence_package", {}) or {})
    return {
        "notice_id": notice.get("notice_id"),
        "state": evidence.get("state"),
        "lock_hash": evidence.get("lock_hash"),
        "item_hashes": evidence.get("item_hashes", []) or [],
    }


def _audit_excerpt(notice_id: str) -> List[str]:
    log_path = audit_logger._audit_log_path()
    if not log_path.exists():
        return []
    lines: List[str] = []
    with log_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if notice_id in line:
                lines.append(line.rstrip("\n"))
    return lines


def export_notice_bundle(
    notice_id: str, method: str, actor_id: str, preview: bool = False
) -> str:
    context = payload_builder.build_payload_context(notice_id, method, preview)
    output_dir = _exports_root() / notice_id / _timestamp_slug()
    output_dir.mkdir(parents=True, exist_ok=True)

    _write_json(output_dir / "canonical_notice.json", context["notice"])
    _write_json(output_dir / "provider_payload.json", context["adapter_result"].payload)
    _write_json(output_dir / "review_packet.json", context["review_packet"])
    _write_json(output_dir / "evidence_manifest.json", _evidence_manifest(context["notice"]))

    excerpt_path = output_dir / "audit_excerpt.jsonl"
    with excerpt_path.open("w", encoding="utf-8") as handle:
        for line in _audit_excerpt(notice_id):
            handle.write(f"{line}\n")

    readme_path = output_dir / "README.txt"
    readme_lines = [
        "Notice Export Bundle",
        "",
        "Files:",
        "- canonical_notice.json: Canonical notice record.",
        "- provider_payload.json: Adapter payload output.",
        "- review_packet.json: Attorney review packet.",
        "- evidence_manifest.json: Evidence hashes and references.",
        "- audit_excerpt.jsonl: Audit log entries for this notice.",
    ]
    with readme_path.open("w", encoding="utf-8") as handle:
        handle.write("\n".join(readme_lines))

    audit_logger.append_event(
        actor_id=actor_id,
        action="NOTICE_BUNDLE_EXPORTED",
        before={},
        after={"notice_id": notice_id, "method": method, "preview": preview},
        meta={"output_dir": str(output_dir)},
    )

    return str(output_dir)
