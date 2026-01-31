"""Constitution guard checks for governance."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List


FORBIDDEN_IMPORTS = {"requests", "urllib", "socket", "sockets"}


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _source_paths() -> List[Path]:
    root = _root_dir()
    return [
        root / "engine",
        root / "adapters",
        root / "scripts",
    ]


def _iter_py_files(paths: List[Path]) -> List[Path]:
    files: List[Path] = []
    for base in paths:
        if not base.exists():
            continue
        for path in base.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            files.append(path)
    return sorted(files)


def _check_forbidden_imports(files: List[Path]) -> List[Dict[str, Any]]:
    violations: List[Dict[str, Any]] = []
    import_re = re.compile(r"^\s*(import|from)\s+([a-zA-Z0-9_\.]+)")
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
        for idx, line in enumerate(lines, start=1):
            match = import_re.match(line)
            if not match:
                continue
            module = match.group(2).split(".")[0]
            if module in FORBIDDEN_IMPORTS:
                violations.append(
                    {
                        "violation": "forbidden_import",
                        "path": str(path),
                        "line": idx,
                        "module": module,
                    }
                )
    return violations


def _extract_cli_commands(main_path: Path) -> List[str]:
    commands: List[str] = []
    if not main_path.exists():
        return commands
    text = main_path.read_text(encoding="utf-8")
    for match in re.finditer(r'command\s*==\s*"([^"]+)"', text):
        commands.append(match.group(1))
    return sorted(set(commands))


def _check_allowed_commands(main_path: Path) -> List[Dict[str, Any]]:
    allowed_commands = {
        "resolve",
        "build-notice",
        "submit-review",
        "reject",
        "sign",
        "promote",
        "approve",
        "new-draft",
        "add-counter",
        "forward-counter",
        "compute-deadlines",
        "set-escalation",
        "build-payload",
        "export-bundle",
        "queue-send",
        "preview-send",
        "attach-receipt",
        "cancel-send",
        "retry-send",
        "record-observation",
        "dashboard",
        "export-reports",
        "defense-pack",
        "risk-review",
        "readiness-check",
        "list-insights",
        "record-insight",
        "add-discovery",
        "list-discovery",
        "set-discovery-status",
        "rebuild-discovery-index",
        "compute-match",
        "list-matches",
        "set-match-status",
        "rebuild-match-index",
        "add-evidence",
        "lock-evidence",
        "verify-evidence",
        "list-evidence",
        "rebuild-evidence-index",
        "register-client",
        "register-work",
        "register-authority",
        "list-authorities",
        "assisted-search",
        "web-hunt",
        "web-hunt-run",
        "web-hunt-list",
        "web-hunt-export",
        "sergio-status",
    }
    violations: List[Dict[str, Any]] = []
    for command in _extract_cli_commands(main_path):
        if command not in allowed_commands:
            violations.append(
                {
                    "violation": "unknown_cli_command",
                    "command": command,
                    "path": str(main_path),
                }
            )
    return violations


def _check_audit_actions(files: List[Path]) -> List[Dict[str, Any]]:
    expected_actions = {
        "build-notice": ["build_canonical_notice"],
        "submit-review": ["NOTICE_SUBMITTED_FOR_REVIEW"],
        "reject": ["NOTICE_REJECTED"],
        "sign": ["NOTICE_SIGNED"],
        "promote": ["NOTICE_PROMOTED_TO_OFFICIAL"],
        "approve": ["NOTICE_APPROVED"],
        "new-draft": ["DRAFT_REGENERATED"],
        "add-counter": ["COUNTER_NOTICE_CREATED"],
        "forward-counter": ["COUNTER_NOTICE_FORWARDED"],
        "compute-deadlines": ["DEADLINES_COMPUTED"],
        "set-escalation": ["LITIGATION_HOLD_SET", "ALLOW_RESTORATION_DECIDED"],
        "build-payload": ["PAYLOAD_PREVIEWED", "PAYLOAD_BUILT"],
        "export-bundle": ["NOTICE_BUNDLE_EXPORTED"],
        "queue-send": ["TRANSMISSION_JOB_CREATED"],
        "preview-send": ["OUTBOX_PREVIEWED"],
        "attach-receipt": ["TRANSMISSION_RECEIPT_ATTACHED"],
        "cancel-send": ["TRANSMISSION_JOB_CANCELED"],
        "retry-send": ["TRANSMISSION_RETRY_REQUESTED"],
        "record-observation": ["POST_SEND_OBSERVATION_RECORDED"],
        "add-discovery": ["DISCOVERY_ADDED"],
        "set-discovery-status": ["DISCOVERY_STATUS_CHANGED"],
        "rebuild-discovery-index": ["DISCOVERY_INDEX_REBUILT"],
        "assisted-search": ["ASSISTED_SEARCH_IMPORTED"],
        "web-hunt": ["WEB_HUNT_CAPTURED"],
        "web-hunt-run": ["HUNTER_JOB_CREATED", "HUNTER_JOB_COMPLETED"],
        "compute-match": ["MATCH_COMPUTED"],
        "set-match-status": ["MATCH_STATUS_CHANGED"],
        "rebuild-match-index": ["MATCH_INDEX_REBUILT"],
        "add-evidence": ["EVIDENCE_ADDED"],
        "lock-evidence": ["EVIDENCE_LOCKED"],
        "verify-evidence": ["EVIDENCE_VERIFY_RUN"],
        "rebuild-evidence-index": ["EVIDENCE_INDEX_REBUILT"],
        "export-reports": ["REPORT_EXPORTED"],
    }

    source_text = "\n".join(path.read_text(encoding="utf-8") for path in files if path.exists())
    violations: List[Dict[str, Any]] = []
    for command, actions in expected_actions.items():
        if not any(action in source_text for action in actions):
            violations.append(
                {
                    "violation": "missing_audit_action",
                    "command": command,
                    "expected_actions": actions,
                }
            )
    return violations


def run_guard_checks() -> List[Dict[str, Any]]:
    files = _iter_py_files(_source_paths())
    violations: List[Dict[str, Any]] = []
    violations.extend(_check_forbidden_imports(files))
    violations.extend(_check_allowed_commands(_root_dir() / "engine" / "__main__.py"))
    violations.extend(_check_audit_actions(files))
    return violations
