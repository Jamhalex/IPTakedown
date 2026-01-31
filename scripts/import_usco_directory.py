"""Import a local USCO directory snapshot into the registry."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from engine import audit_logger


@dataclass
class ServiceProvider:
    provider_id: str
    legal_name: str
    submission_methods: List[str]
    domain_patterns: List[str]
    constraints: Dict[str, Any]
    record_version: str
    status: str


@dataclass
class EvidencePackage:
    state: str
    lock_hash: str


@dataclass
class DMCANotice:
    notice_id: str
    claim_type: str
    copyrighted_works: List[str]
    infringing_locations: List[str]
    evidence_package: EvidencePackage
    provider_routing: Dict[str, Any]
    statements: Dict[str, bool]
    state: str
    approved_by: Optional[str] = None


@dataclass
class AdapterResult:
    adapter_id: str
    payload: Dict[str, Any]
    status: str
    errors: List[str] = field(default_factory=list)


@dataclass
class ValidationReport:
    ok: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


# TODO: Add schema validation and snapshot integrity hashes.


def _parse_args(argv: List[str]) -> Dict[str, str]:
    if len(argv) < 2:
        raise ValueError("Usage: import_usco_directory.py <input_json> [--date YYYYMMDD]")
    input_path = argv[1]
    date_override = None
    if len(argv) == 4 and argv[2] == "--date":
        date_override = argv[3]
    elif len(argv) != 2:
        raise ValueError("Usage: import_usco_directory.py <input_json> [--date YYYYMMDD]")
    if date_override and (len(date_override) != 8 or not date_override.isdigit()):
        raise ValueError("Date override must be YYYYMMDD.")
    return {"input_path": input_path, "date_override": date_override or ""}


def _count_records(payload: Any) -> int:
    if isinstance(payload, list):
        return len(payload)
    if isinstance(payload, dict):
        for key in ("records", "providers"):
            if isinstance(payload.get(key), list):
                return len(payload[key])
    return 1


def main(argv: List[str]) -> int:
    try:
        parsed = _parse_args(argv)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1

    input_path = Path(parsed["input_path"])
    if not input_path.exists():
        print(json.dumps({"ok": False, "error": "Input file not found."}))
        return 1

    with input_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    date_tag = parsed["date_override"] or datetime.now(timezone.utc).strftime("%Y%m%d")
    root = Path(__file__).resolve().parents[1]
    snapshot_dir = root / "registry" / "snapshots"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    output_path = snapshot_dir / f"usco_designated_agents_{date_tag}.json"

    with output_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)

    audit_logger.append_event(
        actor_id="system",
        action="IMPORT_USCO_SNAPSHOT",
        before={},
        after={"snapshot_path": str(output_path)},
        meta={
            "source_file": str(input_path),
            "snapshot_file": str(output_path),
            "record_count": _count_records(payload),
        },
    )

    print(json.dumps({"ok": True, "snapshot_path": str(output_path)}, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
