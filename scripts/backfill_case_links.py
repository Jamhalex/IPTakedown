#!/usr/bin/env python3
"""Backfill cases/targets/works from existing notice JSON records."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
import uuid

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None  # type: ignore[assignment]


CASE_NAMESPACE = uuid.UUID("6fbf7a9b-8b22-4a52-b1cc-6a9c7c9f07e9")
WORK_NAMESPACE = uuid.UUID("5b7b7458-6dbb-4c2c-8a4c-2f2cb0f3f2c2")
TARGET_NAMESPACE = uuid.UUID("3e5338ef-6f5b-4ae4-9e9a-2d7d5a2ec3d2")
CLIENT_NAMESPACE = uuid.UUID("b74a7ee1-72c8-4b5b-bc0c-4f8b7b5c2d3e")
MATTER_NAMESPACE = uuid.UUID("2d0e1b26-3c49-4d4c-9b7a-86f4f1e1d4bf")
ORG_NAMESPACE = uuid.UUID("a48e03d1-4306-4afc-85d7-9e0321f8b629")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-dir", default="data", help="Base data dir containing notices/rights.")
    parser.add_argument("--org-id", required=True, help="Org UUID to assign to backfilled data.")
    parser.add_argument("--actor-id", default=None, help="Actor UUID for created_by.")
    parser.add_argument("--dry-run", action="store_true", help="Print actions without writing.")
    parser.add_argument("--limit", type=int, default=None, help="Limit notices processed.")
    return parser.parse_args()


def _coerce_uuid(value: str, namespace: uuid.UUID) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        return uuid.uuid5(namespace, value)


def _maybe_uuid(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def _load_json_list(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, list):
        return []
    return [entry for entry in payload if isinstance(entry, dict)]


def _load_notices(notices_dir: Path) -> List[Dict[str, Any]]:
    records: Dict[str, Dict[str, Any]] = {}
    for path in sorted(notices_dir.glob("*.json")):
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict):
            continue
        notice_id = payload.get("notice_id") or path.stem.split("__")[0]
        if not notice_id:
            continue
        is_official = "__official" in path.stem
        existing = records.get(str(notice_id))
        if existing and existing.get("_official") and not is_official:
            continue
        payload["_official"] = is_official
        records[str(notice_id)] = payload
    return list(records.values())


def _connect():
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for backfill.")
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL must be set for backfill.")
    return psycopg2.connect(dsn)


def _ensure_client(cur, org_id: str, client_id: str, name: str, status: str, dry_run: bool) -> None:
    cur.execute("SELECT 1 FROM clients WHERE id = %s", (client_id,))
    if cur.fetchone():
        return
    if dry_run:
        print(f"[dry-run] insert client {client_id} ({name})")
        return
    cur.execute(
        """
        INSERT INTO clients (id, org_id, name, status)
        VALUES (%s, %s, %s, %s)
        """,
        (client_id, org_id, name, status),
    )


def _ensure_matter(
    cur, org_id: str, matter_id: str, client_id: str, title: str, status: str, dry_run: bool
) -> None:
    cur.execute("SELECT 1 FROM matters WHERE id = %s", (matter_id,))
    if cur.fetchone():
        return
    if dry_run:
        print(f"[dry-run] insert matter {matter_id} ({title})")
        return
    cur.execute(
        """
        INSERT INTO matters (id, org_id, client_id, title, status)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (matter_id, org_id, client_id, title, status),
    )


def _ensure_work(
    cur,
    org_id: str,
    work_id: str,
    matter_id: str,
    title: str,
    work_type: str,
    reference_url: Optional[str],
    dry_run: bool,
) -> None:
    cur.execute("SELECT 1 FROM works WHERE id = %s", (work_id,))
    if cur.fetchone():
        return
    if dry_run:
        print(f"[dry-run] insert work {work_id} ({title})")
        return
    cur.execute(
        """
        INSERT INTO works (id, org_id, matter_id, title, work_type, reference_url)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (work_id, org_id, matter_id, title, work_type, reference_url),
    )


def _ensure_case(
    cur,
    org_id: str,
    case_id: str,
    matter_id: Optional[str],
    external_ref: str,
    created_by: Optional[str],
    dry_run: bool,
) -> None:
    cur.execute(
        "SELECT id FROM cases WHERE org_id = %s AND external_ref = %s",
        (org_id, external_ref),
    )
    if cur.fetchone():
        return
    if dry_run:
        print(f"[dry-run] insert case {case_id} (external_ref={external_ref})")
        return
    cur.execute(
        """
        INSERT INTO cases (id, org_id, matter_id, external_ref, title, status, created_by)
        VALUES (%s, %s, %s, %s, %s, 'open', %s)
        """,
        (case_id, org_id, matter_id, external_ref, f"Case {external_ref}", created_by),
    )


def _ensure_target(
    cur,
    org_id: str,
    target_id: str,
    target_type: str,
    locator: str,
    created_by: Optional[str],
    dry_run: bool,
) -> None:
    cur.execute(
        "SELECT id FROM infringement_targets WHERE org_id = %s AND target_type = %s AND locator = %s",
        (org_id, target_type, locator),
    )
    if cur.fetchone():
        return
    if dry_run:
        print(f"[dry-run] insert target {target_id} ({locator})")
        return
    cur.execute(
        """
        INSERT INTO infringement_targets (id, org_id, target_type, locator, created_by)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (target_id, org_id, target_type, locator, created_by),
    )


def _link_case_target(
    cur, org_id: str, case_id: str, target_id: str, created_by: Optional[str], dry_run: bool
) -> None:
    if dry_run:
        print(f"[dry-run] link case_target case={case_id} target={target_id}")
        return
    cur.execute(
        """
        INSERT INTO case_targets (id, org_id, case_id, target_id, created_by)
        VALUES (gen_random_uuid(), %s, %s, %s, %s)
        ON CONFLICT (case_id, target_id) DO NOTHING
        """,
        (org_id, case_id, target_id, created_by),
    )


def _link_case_work(
    cur,
    org_id: str,
    case_id: str,
    work_id: str,
    evidence_id: Optional[str],
    created_by: Optional[str],
    dry_run: bool,
) -> None:
    if dry_run:
        print(f"[dry-run] link case_work case={case_id} work={work_id} evidence={evidence_id}")
        return
    if evidence_id is None:
        cur.execute(
            """
            SELECT 1 FROM case_works
            WHERE case_id = %s AND work_id = %s AND evidence_id IS NULL
            """,
            (case_id, work_id),
        )
        if cur.fetchone():
            return
    cur.execute(
        """
        INSERT INTO case_works (id, org_id, case_id, work_id, evidence_id, created_by)
        VALUES (gen_random_uuid(), %s, %s, %s, %s, %s)
        ON CONFLICT (case_id, work_id, evidence_id) DO NOTHING
        """,
        (org_id, case_id, work_id, evidence_id, created_by),
    )


def _work_type(value: Optional[str]) -> str:
    if value in {"image", "video", "audio", "text", "software"}:
        return value
    return "other"


def main() -> int:
    args = _parse_args()
    base_dir = Path(args.base_dir)
    notices_dir = base_dir / "notices"
    rights_dir = base_dir / "rights"
    org_id = str(_coerce_uuid(args.org_id, ORG_NAMESPACE))
    actor_id = _maybe_uuid(args.actor_id)

    notices = _load_notices(notices_dir)
    if args.limit:
        notices = notices[: args.limit]

    clients = {item.get("client_id"): item for item in _load_json_list(rights_dir / "clients.json")}
    matters = {item.get("matter_id"): item for item in _load_json_list(rights_dir / "matters.json")}
    works = {item.get("work_id"): item for item in _load_json_list(rights_dir / "works.json")}

    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for backfill.")

    with _connect() as conn:
        with conn.cursor() as cur:
            for notice in notices:
                notice_id = str(notice.get("notice_id") or "")
                if not notice_id:
                    continue
                case_uuid = _coerce_uuid(notice_id, CASE_NAMESPACE)
                matter_id = notice.get("matter_id")
                matter_uuid = _coerce_uuid(matter_id, MATTER_NAMESPACE) if matter_id else None

                client_id = notice.get("client_id")
                if client_id and client_id in clients:
                    client = clients[client_id]
                    client_uuid = _coerce_uuid(client_id, CLIENT_NAMESPACE)
                    _ensure_client(
                        cur,
                        org_id,
                        str(client_uuid),
                        str(client.get("name") or client_id),
                        str(client.get("status") or "active"),
                        args.dry_run,
                    )

                if matter_id and matter_id in matters and client_id:
                    matter = matters[matter_id]
                    client_uuid = _coerce_uuid(client_id, CLIENT_NAMESPACE)
                    _ensure_matter(
                        cur,
                        org_id,
                        str(matter_uuid),
                        str(client_uuid),
                        str(matter.get("description") or matter_id),
                        str(matter.get("status") or "open"),
                        args.dry_run,
                    )

                _ensure_case(
                    cur,
                    org_id,
                    str(case_uuid),
                    str(matter_uuid) if matter_uuid else None,
                    notice_id,
                    actor_id,
                    args.dry_run,
                )

                work_id = notice.get("work_id")
                if work_id and work_id in works and matter_uuid:
                    work = works[work_id]
                    work_uuid = _coerce_uuid(work_id, WORK_NAMESPACE)
                    _ensure_work(
                        cur,
                        org_id,
                        str(work_uuid),
                        str(matter_uuid),
                        str(work.get("title") or work_id),
                        _work_type(work.get("type")),
                        None,
                        args.dry_run,
                    )
                    evidence_ids = (notice.get("evidence_package") or {}).get("evidence_ids") or []
                    if not isinstance(evidence_ids, list):
                        evidence_ids = [evidence_ids]
                    if not evidence_ids:
                        _link_case_work(
                            cur,
                            org_id,
                            str(case_uuid),
                            str(work_uuid),
                            None,
                            actor_id,
                            args.dry_run,
                        )
                    else:
                        for evidence_id in evidence_ids:
                            if not evidence_id:
                                continue
                            try:
                                evidence_uuid = uuid.UUID(str(evidence_id))
                            except ValueError:
                                continue
                            _link_case_work(
                                cur,
                                org_id,
                                str(case_uuid),
                                str(work_uuid),
                                str(evidence_uuid),
                                actor_id,
                                args.dry_run,
                            )

                for location in notice.get("infringing_locations") or []:
                    locator = str(location or "").strip()
                    if not locator:
                        continue
                    target_uuid = _coerce_uuid(locator, TARGET_NAMESPACE)
                    _ensure_target(
                        cur,
                        org_id,
                        str(target_uuid),
                        "url",
                        locator,
                        actor_id,
                        args.dry_run,
                    )
                    _link_case_target(
                        cur,
                        org_id,
                        str(case_uuid),
                        str(target_uuid),
                        actor_id,
                        args.dry_run,
                    )

        if args.dry_run:
            conn.rollback()
        else:
            conn.commit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
