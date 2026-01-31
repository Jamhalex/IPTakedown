"""Discovery engine for candidate intake (no legal determinations)."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import uuid

from engine import audit_logger, rights_registry, techlaw


ALLOWED_STATUSES = {"discovered", "in_review", "discarded", "linked"}
STATUS_TO_DETECTION_STATE = {
    "discovered": "new",
    "in_review": "triaged",
    "linked": "confirmed",
    "discarded": "false_positive",
}

logger = logging.getLogger(__name__)


@dataclass
class DiscoveryItem:
    item_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    client_id: Optional[str] = None
    matter_id: Optional[str] = None
    source: str = ""
    url: str = ""
    domain: str = ""
    discovered_at: str = ""
    metadata: Optional[Dict[str, Any]] = None
    status: str = "discovered"
    reviewed_at: Optional[str] = None
    reviewer_actor_id: Optional[str] = None
    notes: Optional[str] = None
    discovered_by: Optional[str] = None
    detection_event_id: Optional[str] = None


def _discovery_dir(base_dir: str) -> Path:
    path = Path(base_dir) / "discovery"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _items_path(base_dir: str) -> Path:
    return _discovery_dir(base_dir) / "items.jsonl"


def _index_path(base_dir: str) -> Path:
    return _discovery_dir(base_dir) / "index.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_iso8601(value: str, field_name: str) -> str:
    if not value:
        raise ValueError(f"{field_name} is required.")
    candidate = value
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be iso8601.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _split_authority(authority: str) -> Tuple[str, str]:
    userinfo = ""
    hostport = authority
    if "@" in authority:
        userinfo, hostport = authority.rsplit("@", 1)
    return userinfo, hostport


def _split_host_port(hostport: str) -> Tuple[str, str]:
    if hostport.startswith("["):
        end = hostport.find("]")
        if end == -1:
            raise ValueError("Invalid IPv6 host.")
        host = hostport[1:end]
        remainder = hostport[end + 1 :]
        if remainder:
            if not remainder.startswith(":"):
                raise ValueError("Invalid IPv6 host.")
            return host, remainder[1:]
        return host, ""
    if ":" in hostport:
        host, port = hostport.split(":", 1)
        return host, port
    return hostport, ""


def _normalize_url(url: str) -> Tuple[str, str]:
    if not str(url or "").strip():
        raise ValueError("url is required.")
    candidate = str(url).strip()
    if any(ch.isspace() for ch in candidate):
        raise ValueError("url is invalid.")
    match = re.match(r"^(https?)://", candidate, re.IGNORECASE)
    if not match:
        raise ValueError("url must include http or https scheme.")
    scheme = match.group(1).lower()
    rest = candidate[len(match.group(0)) :]
    rest_no_frag = rest.split("#", 1)[0]

    authority_end = len(rest_no_frag)
    for sep in ("/", "?"):
        idx = rest_no_frag.find(sep)
        if idx != -1 and idx < authority_end:
            authority_end = idx
    authority = rest_no_frag[:authority_end]
    suffix = rest_no_frag[authority_end:]
    if not authority:
        raise ValueError("url is invalid.")

    userinfo, hostport = _split_authority(authority)
    host, port = _split_host_port(hostport)
    if not host or any(ch.isspace() for ch in host):
        raise ValueError("url host is invalid.")
    if port and not port.isdigit():
        raise ValueError("url port is invalid.")

    host_lower = host.lower()
    host_fmt = f"[{host_lower}]" if hostport.startswith("[") else host_lower
    if port:
        host_fmt = f"{host_fmt}:{port}"
    authority_norm = f"{userinfo}@{host_fmt}" if userinfo else host_fmt
    normalized_url = f"{scheme}://{authority_norm}{suffix}"
    return normalized_url, host_lower


def _normalize_domain(value: str) -> str:
    if not str(value or "").strip():
        raise ValueError("domain is required.")
    candidate = str(value).strip()
    if "://" in candidate:
        _, domain = _normalize_url(candidate)
        return domain
    for sep in ("/", "?", "#"):
        if sep in candidate:
            raise ValueError("domain is invalid.")
    _, hostport = _split_authority(candidate)
    host, _ = _split_host_port(hostport)
    if not host or any(ch.isspace() for ch in host):
        raise ValueError("domain is invalid.")
    return host.lower()


def _append_record(record: Dict[str, Any], base_dir: str) -> None:
    path = _items_path(base_dir)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=True))
        handle.write("\n")


def _load_index(base_dir: str) -> Optional[Dict[str, Dict[str, Any]]]:
    path = _index_path(base_dir)
    if not path.exists():
        return None
    items_path = _items_path(base_dir)
    if items_path.exists():
        try:
            if path.stat().st_mtime < items_path.stat().st_mtime:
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
    path = _items_path(base_dir)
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
            item_id = payload.get("item_id")
            if not item_id:
                continue
            records[str(item_id)] = payload
    return records


def add_discovery_item(item: DiscoveryItem, base_dir: str = "data") -> DiscoveryItem:
    if not isinstance(item, DiscoveryItem):
        raise ValueError("item must be a DiscoveryItem.")
    if not str(item.source or "").strip():
        raise ValueError("source is required.")
    normalized_url, domain = _normalize_url(item.url)

    if item.client_id and not rights_registry.client_exists(item.client_id, base_dir=base_dir):
        raise ValueError("client_id not found.")
    if item.matter_id and not rights_registry.matter_exists(item.matter_id, base_dir=base_dir):
        raise ValueError("matter_id not found.")
    if item.status not in ALLOWED_STATUSES:
        raise ValueError("status is invalid.")
    if item.metadata is not None and not isinstance(item.metadata, dict):
        raise ValueError("metadata must be an object.")

    discovered_at = item.discovered_at or _now_iso()
    if item.discovered_at:
        discovered_at = _normalize_iso8601(item.discovered_at, "discovered_at")

    record = DiscoveryItem(
        item_id=item.item_id or str(uuid.uuid4()),
        client_id=item.client_id,
        matter_id=item.matter_id,
        source=str(item.source),
        url=normalized_url,
        domain=domain,
        discovered_at=discovered_at,
        metadata=dict(item.metadata) if item.metadata else None,
        status=item.status or "discovered",
        reviewed_at=item.reviewed_at,
        reviewer_actor_id=item.reviewer_actor_id,
        notes=item.notes,
        discovered_by=item.discovered_by,
    )

    context = techlaw.build_context(actor_id=record.discovered_by)
    if context:
        try:
            detection = techlaw.create_detection_event(
                context,
                source_type=record.source,
                source_locator=record.url,
                matter_id=record.matter_id,
                notes=record.notes,
                detected_at=record.discovered_at,
            )
            if detection:
                record.detection_event_id = detection["id"]
                try:
                    techlaw.add_detection_artifact(
                        context,
                        detection_event_id=detection["id"],
                        artifact_type="discovery_url",
                        uri=record.url,
                        metadata={"domain": record.domain, "resolved_source": record.source},
                    )
                except techlaw.TechLawError as exc:
                    logger.debug("artifact registration failed: %s", exc)
        except techlaw.TechLawError as exc:
            logger.debug("techlaw discovery normalization skipped: %s", exc)

    _append_record(asdict(record), base_dir)

    actor_id = record.discovered_by or "system"
    audit_logger.append_event(
        actor_id=actor_id,
        action="DISCOVERY_ADDED",
        before={},
        after={"item_id": record.item_id, "status": record.status},
        meta={
            "item_id": record.item_id,
            "source": record.source,
            "url": record.url,
            "domain": record.domain,
            "client_id": record.client_id,
            "matter_id": record.matter_id,
        },
    )
    return record


def get_discovery_item(item_id: str, base_dir: str = "data") -> Optional[Dict[str, Any]]:
    if not str(item_id or "").strip():
        return None
    records = _load_latest_records(base_dir)
    item = records.get(item_id)
    if isinstance(item, dict):
        return item
    return None


def list_discovery_items(
    status: Optional[str] = None,
    domain: Optional[str] = None,
    client_id: Optional[str] = None,
    matter_id: Optional[str] = None,
    limit: Optional[int] = None,
    base_dir: str = "data",
) -> List[Dict[str, Any]]:
    if status and status not in ALLOWED_STATUSES:
        raise ValueError("status is invalid.")
    if limit is not None and (not isinstance(limit, int) or limit <= 0):
        raise ValueError("limit must be a positive integer.")
    domain_filter = _normalize_domain(domain) if domain else None

    records = _load_index(base_dir) or _load_latest_records(base_dir)
    items: List[Dict[str, Any]] = []
    for record in records.values():
        if status and record.get("status") != status:
            continue
        if domain_filter and str(record.get("domain") or "").lower() != domain_filter:
            continue
        if client_id and record.get("client_id") != client_id:
            continue
        if matter_id and record.get("matter_id") != matter_id:
            continue
        items.append(record)

    items.sort(key=lambda entry: (entry.get("discovered_at") or "", entry.get("item_id") or ""))
    if limit is not None:
        return items[:limit]
    return items


def mark_discovery_status(
    item_id: str,
    new_status: str,
    actor_id: str,
    reason: Optional[str] = None,
    base_dir: str = "data",
) -> DiscoveryItem:
    if not str(item_id or "").strip():
        raise ValueError("item_id is required.")
    if new_status not in ALLOWED_STATUSES:
        raise ValueError("status is invalid.")
    if not str(actor_id or "").strip():
        raise ValueError("actor_id is required.")

    latest_records = _load_latest_records(base_dir)
    current = latest_records.get(item_id)
    if not current:
        raise ValueError("item_id not found.")

    from_status = current.get("status")
    updated = dict(current)
    updated["status"] = new_status
    updated["reviewed_at"] = _now_iso()
    updated["reviewer_actor_id"] = actor_id
    if reason:
        metadata = dict(updated.get("metadata") or {})
        metadata["status_reason"] = reason
        updated["metadata"] = metadata

    _append_record(updated, base_dir)

    audit_logger.append_event(
        actor_id=actor_id,
        action="DISCOVERY_STATUS_CHANGED",
        before={"item_id": item_id, "status": from_status},
        after={"item_id": item_id, "status": new_status},
        meta={
            "item_id": item_id,
            "from_status": from_status,
            "to_status": new_status,
            "actor_id": actor_id,
            "reason": reason,
        },
    )

    context = techlaw.build_context(actor_id=actor_id)
    detection_event_id = updated.get("detection_event_id")
    if context and detection_event_id:
        desired_state = STATUS_TO_DETECTION_STATE.get(new_status, "new")
        try:
            techlaw.change_detection_state(
                context,
                detection_event_id,
                desired_state,
                reason=reason,
            )
        except techlaw.TechLawError as exc:
            logger.debug("techlaw state change skipped: %s", exc)
    return DiscoveryItem(**updated)


def rebuild_discovery_index(base_dir: str = "data") -> Dict[str, Any]:
    records = _load_latest_records(base_dir)
    path = _index_path(base_dir)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(records, handle, sort_keys=True, ensure_ascii=True, indent=2)

    audit_logger.append_event(
        actor_id="system",
        action="DISCOVERY_INDEX_REBUILT",
        before={},
        after={"total_items": len(records)},
        meta={"total_items": len(records), "output_path": str(path)},
    )
    return {"total_items": len(records), "index_path": str(path)}
