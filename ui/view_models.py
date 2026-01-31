"""UI view models with safe demo data for the IPTakedown interface."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

DEFAULT_DATE = datetime(2026, 1, 30)


def _format_date(value: Optional[str], fallback: datetime) -> str:
    if not value:
        return fallback.strftime("%Y-%m-%d")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.strftime("%Y-%m-%d")
    except ValueError:
        return fallback.strftime("%Y-%m-%d")


def _format_optional_date(value: Optional[str]) -> str:
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.strftime("%Y-%m-%d")
    except ValueError:
        return value


def _normalize_client(raw: Dict[str, Any]) -> Dict[str, Any]:
    contact = raw.get("contact_info") or {}
    hunt_completed = raw.get("hunt_completed")
    if hunt_completed is None:
        hunt_completed = raw.get("status") == "active"
    created_at = _format_optional_date(raw.get("created_at") or raw.get("created"))
    updated_at = _format_optional_date(
        raw.get("updated_at") or raw.get("last_activity") or raw.get("updated")
    )
    return {
        "client_id": str(raw.get("client_id") or raw.get("id") or ""),
        "name": raw.get("name") or "Unnamed client",
        "client_type": raw.get("client_type") or raw.get("type") or "empresa",
        "jurisdiction": raw.get("jurisdiction") or raw.get("applicable_law") or "US_DMCA",
        "status": raw.get("status") or "draft",
        "hunt_completed": bool(hunt_completed),
        "contact_email": raw.get("contact_email") or contact.get("email") or "",
        "notes": raw.get("notes") or "",
        "created_at": created_at,
        "updated_at": updated_at,
        "last_activity": _format_optional_date(
            raw.get("last_activity") or raw.get("updated_at") or raw.get("created_at")
        ),
        "claimants": raw.get("claimants") or 1,
    }


def _demo_clients() -> List[Dict[str, Any]]:
    return [
        {
            "client_id": "client-001",
            "name": "Sample Client",
            "client_type": "empresa",
            "jurisdiction": "US_DMCA",
            "status": "active",
            "hunt_completed": True,
            "contact_email": "legal@example.com",
            "notes": "Rights holder for flagship catalog.",
            "last_activity": "2026-01-29",
            "created_at": "2026-01-15",
            "updated_at": "2026-01-29",
            "claimants": 2,
        }
    ]


def _demo_works() -> List[Dict[str, Any]]:
    return [
        {
            "work_id": "work-001",
            "client_id": "client-001",
            "title": "Sample Work",
            "type": "video",
            "identifiers": ["work-identifier-001"],
        }
    ]


def _demo_matters() -> List[Dict[str, Any]]:
    return [
        {
            "matter_id": "matter-001",
            "client_id": "client-001",
            "description": "Unauthorized reupload on StreamHub",
            "opened_at": "2026-01-26T10:20:00+00:00",
            "status": "in_review",
        },
        {
            "matter_id": "matter-002",
            "client_id": "client-001",
            "description": "Mirror listing on ShareDrive",
            "opened_at": "2026-01-22T14:15:00+00:00",
            "status": "draft",
        },
    ]


def _seed_matters_from_clients(clients: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not clients:
        return []
    matters = []
    for index, client in enumerate(clients[:2]):
        opened_at = (DEFAULT_DATE - timedelta(days=3 + index)).isoformat()
        matters.append(
            {
                "matter_id": f"matter-seed-{index + 1}",
                "client_id": client["client_id"],
                "description": f"Revision inicial para {client['name']}",
                "opened_at": opened_at,
                "status": "in_review" if index == 0 else "draft",
            }
        )
    return matters


def _normalize_matter(raw: Dict[str, Any]) -> Dict[str, Any]:
    normalized = {
        "matter_id": str(raw.get("matter_id") or raw.get("id") or ""),
        "client_id": str(raw.get("client_id") or ""),
        "description": raw.get("description") or raw.get("title") or "Matter",
        "opened_at": _format_date(raw.get("opened_at") or raw.get("created_at"), DEFAULT_DATE),
        "status": raw.get("status") or "draft",
    }
    case_id = raw.get("case_id")
    if case_id:
        normalized["case_id"] = str(case_id)
    return normalized


def _normalize_cases(
    matters: List[Dict[str, Any]],
    clients: List[Dict[str, Any]],
    works: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    if not matters:
        return []

    client_lookup = {client["client_id"]: client for client in clients}
    work_lookup: Dict[str, List[Dict[str, Any]]] = {}
    for work in works:
        work_lookup.setdefault(str(work.get("client_id") or ""), []).append(work)

    cases = []
    for matter in matters:
        client_id = str(matter.get("client_id") or "")
        client = client_lookup.get(client_id, {})
        opened_at = _format_date(matter.get("opened_at"), DEFAULT_DATE)
        deadline = _format_date(
            None,
            datetime.strptime(opened_at, "%Y-%m-%d") + timedelta(days=10),
        )
        client_works = work_lookup.get(client_id, [])
        work_title = client_works[0]["title"] if client_works else ""
        status = str(matter.get("status") or "draft")
        cases.append(
            {
                "case_id": str(matter.get("matter_id") or ""),
                "title": matter.get("description") or "Matter",
                "client_id": client_id,
                "client_name": client.get("name") or "Unknown client",
                "status": status,
                "next_deadline": deadline,
                "last_activity": opened_at,
                "work_title": work_title,
                "provider": matter.get("provider") or "",
                "approval_state": "pending" if status in {"draft", "in_review"} else "approved",
                "decisions": {
                    "standing": "Pending",
                    "good_faith": "Needs review",
                    "fair_use": "Unknown",
                },
                "timeline": [
                    {"label": "Draft created", "date": opened_at, "detail": "Matter opened."},
                    {"label": "Evidence captured", "date": opened_at, "detail": "Awaiting lock."},
                ],
            }
        )
    return cases


def _demo_cases(clients: List[Dict[str, Any]], works: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    client = clients[0]
    work_title = works[0]["title"] if works else "Sample Work"
    return [
        {
            "case_id": "matter-001",
            "title": "Unauthorized reupload on StreamHub",
            "client_id": client["client_id"],
            "client_name": client["name"],
            "status": "in_review",
            "next_deadline": "2026-02-05",
            "last_activity": "2026-01-29",
            "work_title": work_title,
            "provider": "StreamHub",
            "approval_state": "pending",
            "decisions": {
                "standing": "Pending",
                "good_faith": "Needs review",
                "fair_use": "Unknown",
            },
            "timeline": [
                {"label": "Draft created", "date": "2026-01-26", "detail": "Matter opened."},
                {"label": "Evidence captured", "date": "2026-01-28", "detail": "Awaiting lock."},
            ],
        },
        {
            "case_id": "matter-002",
            "title": "Mirror listing on ShareDrive",
            "client_id": client["client_id"],
            "client_name": client["name"],
            "status": "draft",
            "next_deadline": "2026-02-02",
            "last_activity": "2026-01-24",
            "work_title": work_title,
            "provider": "ShareDrive",
            "approval_state": "pending",
            "decisions": {
                "standing": "Pending",
                "good_faith": "Needs review",
                "fair_use": "Unknown",
            },
            "timeline": [
                {"label": "Draft created", "date": "2026-01-22", "detail": "Matter opened."},
                {"label": "Evidence captured", "date": "2026-01-23", "detail": "Awaiting lock."},
            ],
        },
    ]


def _build_evidence(cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    evidence = []
    for case in cases:
        case_id = case["case_id"]
        evidence.append(
            {
                "case_id": case_id,
                "evidence_id": f"ev-{case_id}",
                "hash": "b41e9f3c7a...",
                "captured_at": case.get("last_activity"),
                "state": "draft" if case.get("status") == "draft" else "final",
            }
        )
    return evidence


def _build_alerts(cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    alerts = []
    for case in cases:
        due = case.get("next_deadline") or DEFAULT_DATE.strftime("%Y-%m-%d")
        status = "overdue" if due < "2026-01-30" else "upcoming"
        alerts.append(
            {
                "case_id": case["case_id"],
                "client_name": case.get("client_name"),
                "label": "Deadline de restauracion" if status == "overdue" else "Deadline de respuesta",
                "due_date": due,
                "status": status,
            }
        )
    return alerts


def _build_approvals(cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    approvals = []
    for case in cases:
        if case.get("approval_state") != "pending":
            continue
        approvals.append(
            {
                "case_id": case["case_id"],
                "client_name": case.get("client_name"),
                "requested_by": "Ops Team",
                "age": "2d",
                "status": "Pendiente",
            }
        )
    return approvals


def _dashboard_stats(
    clients: List[Dict[str, Any]],
    cases: List[Dict[str, Any]],
    alerts: List[Dict[str, Any]],
) -> Dict[str, Any]:
    active_clients = [c for c in clients if c.get("status") == "active"]
    review_cases = [c for c in cases if c.get("status") in {"in_review", "pending"}]
    overdue = [a for a in alerts if a.get("status") == "overdue"]
    upcoming = [a for a in alerts if a.get("status") == "upcoming"]
    exports_ready = [c for c in cases if c.get("status") in {"approved", "ready"}]
    return {
        "active_clients": len(active_clients),
        "review_cases": len(review_cases),
        "deadlines_overdue": len(overdue),
        "deadlines_upcoming": len(upcoming),
        "exports_ready": len(exports_ready),
        "exports_enabled": False,
    }


def build_ui_state(
    clients: List[Dict[str, Any]],
    works: List[Dict[str, Any]],
    matters: List[Dict[str, Any]],
) -> Dict[str, Any]:
    demo_mode = False
    if not clients:
        demo_mode = True
        clients = _demo_clients()
        works = _demo_works()
        matters = _demo_matters()

    normalized_clients = [_normalize_client(client) for client in clients]
    normalized_matters = [_normalize_matter(matter) for matter in matters]
    if demo_mode and not normalized_matters:
        seeded_matters = _seed_matters_from_clients(normalized_clients)
        normalized_matters = [_normalize_matter(matter) for matter in seeded_matters]

    cases = _normalize_cases(normalized_matters, normalized_clients, works)
    if demo_mode and not cases and normalized_clients:
        cases = _demo_cases(normalized_clients, works)

    evidence = _build_evidence(cases)
    alerts = _build_alerts(cases)
    approvals = _build_approvals(cases)

    case_counts: Dict[str, int] = {}
    for case in cases:
        case_counts[case["client_id"]] = case_counts.get(case["client_id"], 0) + 1

    work_counts: Dict[str, int] = {}
    for work in works:
        work_counts[str(work.get("client_id") or "")] = work_counts.get(
            str(work.get("client_id") or ""), 0
        ) + 1

    alert_counts: Dict[str, int] = {}
    for alert in alerts:
        client_name = alert.get("client_name") or ""
        for client in normalized_clients:
            if client.get("name") == client_name:
                alert_counts[client["client_id"]] = alert_counts.get(client["client_id"], 0) + 1

    for client in normalized_clients:
        client_id = client["client_id"]
        client["cases_count"] = case_counts.get(client_id, 0)
        client["works_count"] = work_counts.get(client_id, 0)
        client["alerts_count"] = alert_counts.get(client_id, 0)

    stats = _dashboard_stats(normalized_clients, cases, alerts)
    return {
        "clients": normalized_clients,
        "matters": normalized_matters,
        "cases": cases,
        "evidence": evidence,
        "approvals": approvals,
        "alerts": alerts,
        "stats": stats,
        "demo_mode": demo_mode,
    }
