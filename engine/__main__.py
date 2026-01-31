"""Engine CLI entrypoint."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from engine import (
    audit_defense,
    assisted_search,
    constitution_guard,
    counter_notice,
    counter_notice_store,
    deadlines,
    discovery,
    evidence_engine,
    matching,
    escalation,
    export_bundle,
    insights,
    kpi,
    notice_builder,
    notice_store,
    outbox,
    ops_index,
    payload_builder,
    readiness_check,
    risk_review,
    send_button,
    send_flow,
    rights_registry,
    reporting,
    post_send,
    provider_resolution,
    transmission,
    work_queues,
    web_hunter,
    sergio_mode,
)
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
    item_hashes: List[str] = field(default_factory=list)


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
    client_id: Optional[str] = None
    work_id: Optional[str] = None
    authority_id: Optional[str] = None
    matter_id: Optional[str] = None
    signature: Optional[Dict[str, Any]] = None
    official_at: Optional[str] = None
    parent_notice_id: Optional[str] = None
    supersedes_notice_id: Optional[str] = None
    rejection_context: Optional[Dict[str, Any]] = None
    rejection_history: List[Dict[str, Any]] = field(default_factory=list)
    approved_by: Optional[str] = None


@dataclass
class DMCACounterNotice:
    counter_notice_id: str
    original_notice_id: str
    matter_id: str
    provider_id: str
    received_at: str
    source_channel: str = "unknown"
    source_evidence_refs: List[str] = field(default_factory=list)
    alleged_infringer: Dict[str, Any] = field(default_factory=dict)
    signature: Dict[str, Any] = field(default_factory=dict)
    statements: Dict[str, Any] = field(default_factory=dict)
    removed_or_disabled_material_location: List[str] = field(default_factory=list)
    completeness_status: str = "incomplete"
    missing_fields: List[str] = field(default_factory=list)
    notes: Optional[str] = None
    state: str = "incomplete"
    forwarded_to_rightsholder_at: Optional[str] = None
    deadline_policy_applied: Optional[Dict[str, Any]] = None
    restoration_window: Optional[Dict[str, Any]] = None
    created_at: Optional[str] = None
    created_by: Optional[str] = None
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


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


# TODO: Extend CLI with additional lifecycle exports.

def _print_json(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, sort_keys=True, ensure_ascii=True))


def _load_input(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _load_json_object(path: str, label: str) -> Dict[str, Any]:
    payload = _load_input(path)
    if not isinstance(payload, dict):
        raise ValueError(f"{label} must be a JSON object.")
    return payload


def _load_notice(path: str) -> notice_builder.DMCANotice:
    payload = _load_json_object(path, "notice")
    return notice_builder.notice_from_dict(payload)


def _save_notice(notice: notice_builder.DMCANotice) -> str:
    return str(notice_store.save_notice(notice))


def _load_counter_notice(counter_id: str) -> counter_notice.DMCACounterNotice:
    payload = counter_notice_store.load_counter_notice(counter_id)
    return counter_notice.counter_notice_from_dict(payload)


def _save_counter_notice(counter: counter_notice.DMCACounterNotice) -> str:
    return str(counter_notice_store.save_counter_notice(counter))



def _parse_new_draft_args(argv: List[str]) -> Dict[str, Any]:
    args = {"from_id": None, "input_path": None, "reason": None, "supersede": False}
    idx = 2
    while idx < len(argv):
        token = argv[idx]
        if token == "--from" and idx + 1 < len(argv):
            args["from_id"] = argv[idx + 1]
            idx += 2
            continue
        if token == "--input" and idx + 1 < len(argv):
            args["input_path"] = argv[idx + 1]
            idx += 2
            continue
        if token == "--reason" and idx + 1 < len(argv):
            args["reason"] = argv[idx + 1]
            idx += 2
            continue
        if token == "--supersede":
            args["supersede"] = True
            idx += 1
            continue
        raise ValueError(
            "Usage: python3 -m engine new-draft --from <notice_id> --input <input.json> --reason <text> [--supersede]"
        )
    if not args["from_id"] or not args["input_path"] or not args["reason"]:
        raise ValueError(
            "Usage: python3 -m engine new-draft --from <notice_id> --input <input.json> --reason <text> [--supersede]"
        )
    return args


def _get_flag_value(argv: List[str], flag: str) -> str:
    if flag not in argv:
        raise ValueError(f"Missing {flag}.")
    idx = argv.index(flag)
    if idx + 1 >= len(argv):
        raise ValueError(f"{flag} requires a value.")
    return argv[idx + 1]


def _collect_flag_values(argv: List[str], flag: str) -> List[str]:
    values: List[str] = []
    for idx, token in enumerate(argv):
        if token != flag:
            continue
        if idx + 1 < len(argv):
            values.append(argv[idx + 1])
    return values


def _parse_soon_days(value: Optional[str]) -> List[int]:
    if not value:
        return [1, 3, 7]
    parts = [part.strip() for part in value.split(",") if part.strip()]
    if not parts:
        return [1, 3, 7]
    days: List[int] = []
    for part in parts:
        if not part.isdigit():
            raise ValueError("soon-days must be a comma-separated list of integers.")
        days.append(int(part))
    return days


def main(argv: List[str]) -> int:
    if len(argv) < 2:
        _print_json({"ok": False, "error": "No command provided."})
        return 1

    command = argv[1]
    try:
        if command == "resolve":
            if len(argv) < 3:
                raise ValueError(
                    "Usage: python3 -m engine resolve <url> [--override override.json]"
                )
            url = argv[2]
            override_path = None
            if len(argv) == 5 and argv[3] == "--override":
                override_path = argv[4]
            elif len(argv) != 3:
                raise ValueError(
                    "Usage: python3 -m engine resolve <url> [--override override.json]"
                )
            result = provider_resolution.resolve_provider(url)
            if override_path:
                override = _load_json_object(override_path, "override")
                result = provider_resolution.apply_manual_override(result, override)
            _print_json({"ok": True, "result": result})
            return 0
        if command == "build-notice":
            if len(argv) != 3:
                raise ValueError("Usage: python3 -m engine build-notice <input_json>")
            input_payload = _load_input(argv[2])
            notice = notice_builder.build_canonical_notice(input_payload)
            report = ValidationReport(ok=True)
            _print_json({"ok": True, "notice": asdict(notice), "validation": asdict(report)})
            return 0
        if command == "submit-review":
            if len(argv) != 3:
                raise ValueError("Usage: python3 -m engine submit-review <notice.json>")
            notice = _load_notice(argv[2])
            updated = notice_builder.submit_for_review(notice, actor_id="system")
            saved_path = _save_notice(updated)
            _print_json({"ok": True, "notice": asdict(updated), "saved_path": saved_path})
            return 0
        if command == "reject":
            if len(argv) != 5 or argv[3] != "--context":
                raise ValueError("Usage: python3 -m engine reject <notice.json> --context rejection.json")
            notice = _load_notice(argv[2])
            context = _load_json_object(argv[4], "rejection_context")
            updated = notice_builder.reject_notice(notice, context)
            saved_path = _save_notice(updated)
            _print_json({"ok": True, "notice": asdict(updated), "saved_path": saved_path})
            return 0
        if command == "sign":
            if len(argv) != 5 or argv[3] != "--sig":
                raise ValueError("Usage: python3 -m engine sign <notice.json> --sig signature.json")
            notice = _load_notice(argv[2])
            signature = _load_json_object(argv[4], "signature")
            actor_id = signature.get("signed_by")
            if not actor_id:
                raise ValueError("signature.signed_by is required.")
            updated = notice_builder.sign_notice(notice, actor_id, signature)
            saved_path = _save_notice(updated)
            _print_json({"ok": True, "notice": asdict(updated), "saved_path": saved_path})
            return 0
        if command == "promote":
            if len(argv) != 3:
                raise ValueError("Usage: python3 -m engine promote <notice.json>")
            notice = _load_notice(argv[2])
            updated = notice_builder.promote_to_official(notice, actor_id="system")
            saved_path = _save_notice(updated)
            _print_json({"ok": True, "notice": asdict(updated), "saved_path": saved_path})
            return 0
        if command == "approve":
            if len(argv) != 5 or argv[3] != "--attorney-id":
                raise ValueError("Usage: python3 -m engine approve <notice.json> --attorney-id <uuid>")
            notice = _load_notice(argv[2])
            attorney_id = argv[4]
            updated = notice_builder.approve_notice(notice, attorney_id)
            saved_path = _save_notice(updated)
            _print_json({"ok": True, "notice": asdict(updated), "saved_path": saved_path})
            return 0
        if command == "new-draft":
            args = _parse_new_draft_args(argv)
            input_payload = _load_json_object(args["input_path"], "attorney_input")
            notice = notice_builder.create_new_draft(
                from_notice_id=args["from_id"],
                actor_id="system",
                attorney_input_json=input_payload,
                generation_reason=args["reason"],
                supersede=args["supersede"],
            )
            saved_path = _save_notice(notice)
            _print_json({"ok": True, "notice": asdict(notice), "saved_path": saved_path})
            return 0
        if command == "sergio-ui":
            from ui import sergio_launcher

            return sergio_launcher.main()
        if command == "add-counter":
            notice_id = _get_flag_value(argv, "--notice-id")
            input_path = _get_flag_value(argv, "--input")
            actor_id = _get_flag_value(argv, "--actor-id")
            input_payload = _load_json_object(input_path, "counter_notice")
            counter = counter_notice.create_counter_notice(notice_id, actor_id, input_payload)
            saved_path = _save_counter_notice(counter)
            _print_json({"ok": True, "counter_notice": asdict(counter), "saved_path": saved_path})
            return 0
        if command == "forward-counter":
            counter_id = _get_flag_value(argv, "--counter-id")
            forwarded_at = _get_flag_value(argv, "--at")
            actor_id = _get_flag_value(argv, "--actor-id")
            counter = _load_counter_notice(counter_id)
            updated = escalation.forward_to_rightsholder(counter, forwarded_at, actor_id)
            saved_path = _save_counter_notice(updated)
            _print_json({"ok": True, "counter_notice": asdict(updated), "saved_path": saved_path})
            return 0
        if command == "compute-deadlines":
            counter_id = _get_flag_value(argv, "--counter-id")
            actor_id = _get_flag_value(argv, "--actor-id")
            counter = _load_counter_notice(counter_id)
            policy = deadlines.get_policy_for_provider(counter.provider_id)
            window = deadlines.compute_restoration_window(
                counter.received_at,
                counter.forwarded_to_rightsholder_at,
                policy,
            )
            updated = counter_notice.update_deadlines(counter, actor_id, policy, window)
            saved_path = _save_counter_notice(updated)
            _print_json({"ok": True, "counter_notice": asdict(updated), "saved_path": saved_path})
            return 0
        if command == "set-escalation":
            counter_id = _get_flag_value(argv, "--counter-id")
            action = _get_flag_value(argv, "--action")
            actor_id = _get_flag_value(argv, "--actor-id")
            summary = None
            if "--summary" in argv:
                summary = _get_flag_value(argv, "--summary")
            counter = _load_counter_notice(counter_id)
            if action == "litigation_hold":
                updated = escalation.set_litigation_hold(counter, actor_id)
            elif action == "allow_restoration":
                updated = escalation.allow_restoration(counter, actor_id)
            elif action == "request_more_info":
                updated = escalation.request_more_info(counter, actor_id, summary or "")
            elif action == "close":
                updated = escalation.close_counter_notice(counter, actor_id, summary or "")
            else:
                raise ValueError("Unknown escalation action.")
            saved_path = _save_counter_notice(updated)
            _print_json({"ok": True, "counter_notice": asdict(updated), "saved_path": saved_path})
            return 0
        if command == "build-payload":
            notice_id = _get_flag_value(argv, "--notice-id")
            method = _get_flag_value(argv, "--method")
            actor_id = _get_flag_value(argv, "--actor-id")
            preview = "--preview" in argv
            if method not in {"email", "web_form"}:
                raise ValueError("method must be email or web_form.")
            context = payload_builder.build_payload_context(notice_id, method, preview)
            adapter_result = context["adapter_result"]
            action = "PAYLOAD_PREVIEWED" if preview else "PAYLOAD_BUILT"
            audit_logger.append_event(
                actor_id=actor_id,
                action=action,
                before={},
                after={"notice_id": notice_id, "adapter_id": adapter_result.adapter_id},
                meta={
                    "notice_id": notice_id,
                    "adapter_id": adapter_result.adapter_id,
                    "method": method,
                },
            )
            _print_json(
                {
                    "ok": True,
                    "payload": adapter_result.payload,
                    "review_packet": context["review_packet"],
                }
            )
            return 0
        if command == "export-bundle":
            notice_id = _get_flag_value(argv, "--notice-id")
            method = _get_flag_value(argv, "--method")
            actor_id = _get_flag_value(argv, "--actor-id")
            preview = "--preview" in argv
            if method not in {"email", "web_form"}:
                raise ValueError("method must be email or web_form.")
            output_dir = export_bundle.export_notice_bundle(
                notice_id=notice_id, method=method, actor_id=actor_id, preview=preview
            )
            _print_json({"ok": True, "output_dir": output_dir})
            return 0
        if command == "queue-send":
            notice_id = _get_flag_value(argv, "--notice-id")
            method = _get_flag_value(argv, "--method")
            actor_id = _get_flag_value(argv, "--actor-id")
            job_id, outbox_path = outbox.queue_transmission(notice_id, method, actor_id)
            _print_json({"ok": True, "job_id": job_id, "outbox_path": outbox_path})
            return 0
        if command == "preview-send":
            notice_id = _get_flag_value(argv, "--notice-id")
            method = _get_flag_value(argv, "--method")
            actor_id = _get_flag_value(argv, "--actor-id")
            outbox_path = outbox.preview_outbox(notice_id, method, actor_id)
            _print_json({"ok": True, "outbox_path": outbox_path})
            return 0
        if command == "attach-receipt":
            job_id = _get_flag_value(argv, "--job-id")
            receipt_path = _get_flag_value(argv, "--receipt")
            actor_id = _get_flag_value(argv, "--actor-id")
            receipt = _load_json_object(receipt_path, "receipt")
            job = transmission.attach_receipt(job_id, receipt, actor_id)
            _print_json({"ok": True, "job": job})
            return 0
        if command == "cancel-send":
            job_id = _get_flag_value(argv, "--job-id")
            reason = _get_flag_value(argv, "--reason")
            actor_id = _get_flag_value(argv, "--actor-id")
            job = transmission.cancel_job(job_id, reason, actor_id)
            _print_json({"ok": True, "job": job})
            return 0
        if command == "retry-send":
            job_id = _get_flag_value(argv, "--job-id")
            reason = _get_flag_value(argv, "--reason")
            actor_id = _get_flag_value(argv, "--actor-id")
            job = transmission.request_retry(job_id, reason, actor_id)
            _print_json({"ok": True, "job": job})
            return 0
        if command == "record-observation":
            notice_id = _get_flag_value(argv, "--notice-id")
            url = _get_flag_value(argv, "--url")
            status = _get_flag_value(argv, "--status")
            observed_at = _get_flag_value(argv, "--at")
            actor_id = _get_flag_value(argv, "--actor-id")
            evidence_ref = None
            if "--evidence-ref" in argv:
                evidence_ref = _get_flag_value(argv, "--evidence-ref")
            record = post_send.record_observation(
                notice_id, url, status, observed_at, actor_id, evidence_ref=evidence_ref
            )
            _print_json({"ok": True, "record": record})
            return 0
        if command == "send-intent":
            notice_id = _get_flag_value(argv, "--notice-id")
            method = _get_flag_value(argv, "--method")
            actor_id = _get_flag_value(argv, "--actor-id")
            output_format = "json"
            if "--format" in argv:
                output_format = _get_flag_value(argv, "--format")
            if output_format != "json":
                raise ValueError("format must be json.")
            payload = send_flow.queue_or_resume_send(notice_id, method, actor_id)
            _print_json(payload)
            return 0
        if command == "send-confirm":
            job_id = _get_flag_value(argv, "--job-id")
            receipt_path = _get_flag_value(argv, "--receipt")
            actor_id = _get_flag_value(argv, "--actor-id")
            output_format = "json"
            if "--format" in argv:
                output_format = _get_flag_value(argv, "--format")
            if output_format != "json":
                raise ValueError("format must be json.")
            payload = send_flow.attach_receipt_and_confirm(job_id, receipt_path, actor_id)
            _print_json(payload)
            return 0
        if command == "press-send":
            notice_id = _get_flag_value(argv, "--notice-id")
            actor_id = _get_flag_value(argv, "--actor-id")
            base_dir = None
            if "--base-dir" in argv:
                base_dir = _get_flag_value(argv, "--base-dir")
            payload = send_button.press_send(notice_id, actor_id, base_dir=base_dir)
            _print_json(payload)
            return 0
        if command == "confirm-send":
            send_id = _get_flag_value(argv, "--send-id")
            actor_id = _get_flag_value(argv, "--actor-id")
            receipt_raw = _get_flag_value(argv, "--receipt-json")
            base_dir = None
            if "--base-dir" in argv:
                base_dir = _get_flag_value(argv, "--base-dir")
            try:
                receipt_payload = json.loads(receipt_raw)
            except json.JSONDecodeError as exc:
                raise ValueError("receipt-json must be a JSON object.") from exc
            if not isinstance(receipt_payload, dict):
                raise ValueError("receipt-json must be a JSON object.")
            payload = send_button.confirm_sent(
                send_id, actor_id, receipt_payload, base_dir=base_dir
            )
            _print_json(payload)
            return 0
        if command == "defense-pack":
            notice_id = _get_flag_value(argv, "--notice-id")
            output_format = _get_flag_value(argv, "--format")
            pack = audit_defense.generate_defense_pack(
                notice_id, target_type="notice", format=output_format
            )
            if output_format == "json":
                _print_json(pack)
            else:
                print(pack)
            return 0
        if command == "risk-review":
            index = ops_index.load_ops_index()
            review = risk_review.analyze_risks(index)
            _print_json(review)
            return 0
        if command == "readiness-check":
            result = readiness_check.run_readiness_check()
            _print_json(result)
            return 0
        if command == "list-insights":
            _print_json({"ok": True, "insights": insights.list_insights()})
            return 0
        if command == "record-insight":
            insight_path = _get_flag_value(argv, "--file")
            actor_id = _get_flag_value(argv, "--actor-id")
            insight_payload = _load_json_object(insight_path, "insight")
            record = insights.record_insight(insight_payload, actor_id)
            _print_json({"ok": True, "insight": record})
            return 0
        if command == "add-discovery":
            url = _get_flag_value(argv, "--url")
            source = _get_flag_value(argv, "--source")
            actor_id = _get_flag_value(argv, "--actor-id")
            client_id = None
            matter_id = None
            metadata = None
            notes = None
            if "--client-id" in argv:
                client_id = _get_flag_value(argv, "--client-id")
            if "--matter-id" in argv:
                matter_id = _get_flag_value(argv, "--matter-id")
            if "--meta-json" in argv:
                metadata_raw = _get_flag_value(argv, "--meta-json")
                metadata = json.loads(metadata_raw)
                if not isinstance(metadata, dict):
                    raise ValueError("meta-json must be a JSON object.")
            if "--notes" in argv:
                notes = _get_flag_value(argv, "--notes")
            item = discovery.DiscoveryItem(
                client_id=client_id,
                matter_id=matter_id,
                source=source,
                url=url,
                metadata=metadata,
                notes=notes,
                discovered_by=actor_id,
            )
            created = discovery.add_discovery_item(item)
            _print_json(asdict(created))
            return 0
        if command == "list-discovery":
            status = None
            domain = None
            client_id = None
            limit = None
            if "--status" in argv:
                status = _get_flag_value(argv, "--status")
            if "--domain" in argv:
                domain = _get_flag_value(argv, "--domain")
            if "--client-id" in argv:
                client_id = _get_flag_value(argv, "--client-id")
            if "--limit" in argv:
                limit_value = _get_flag_value(argv, "--limit")
                if not limit_value.isdigit():
                    raise ValueError("limit must be a positive integer.")
                limit = int(limit_value)
            records = discovery.list_discovery_items(
                status=status,
                domain=domain,
                client_id=client_id,
                limit=limit,
            )
            print(json.dumps(records, sort_keys=True, ensure_ascii=True))
            return 0
        if command == "set-discovery-status":
            item_id = _get_flag_value(argv, "--item-id")
            status = _get_flag_value(argv, "--status")
            actor_id = _get_flag_value(argv, "--actor-id")
            reason = None
            if status not in {"in_review", "discarded", "linked"}:
                raise ValueError("status must be in_review, discarded, or linked.")
            if "--reason" in argv:
                reason = _get_flag_value(argv, "--reason")
            updated = discovery.mark_discovery_status(
                item_id, status, actor_id, reason=reason
            )
            _print_json(asdict(updated))
            return 0
        if command == "rebuild-discovery-index":
            summary = discovery.rebuild_discovery_index()
            _print_json(summary)
            return 0
        if command == "assisted-search":
            query = _get_flag_value(argv, "--query")
            results_raw = _get_flag_value(argv, "--results-json")
            actor_id = _get_flag_value(argv, "--actor-id")
            base_dir = "data"
            if "--base-dir" in argv:
                base_dir = _get_flag_value(argv, "--base-dir")
            try:
                results = json.loads(results_raw)
            except json.JSONDecodeError as exc:
                _print_json({"error": "results-json must be valid JSON.", "code": "VALIDATION_ERROR"})
                return 2
            try:
                payload = assisted_search.import_search_results(
                    query, results, actor_id, base_dir
                )
            except ValueError as exc:
                _print_json({"error": str(exc), "code": "VALIDATION_ERROR"})
                return 2
            _print_json(payload)
            return 0
        if command == "web-hunt":
            try:
                query = _get_flag_value(argv, "--query")
                paste_path = _get_flag_value(argv, "--paste-file")
                actor_id = _get_flag_value(argv, "--actor-id")
            except ValueError as exc:
                _print_json({"error": str(exc), "code": "VALIDATION_ERROR"})
                return 2
            base_dir = "data"
            if "--base-dir" in argv:
                try:
                    base_dir = _get_flag_value(argv, "--base-dir")
                except ValueError as exc:
                    _print_json({"error": str(exc), "code": "VALIDATION_ERROR"})
                    return 2
            try:
                pasted_text = Path(paste_path).read_text(encoding="utf-8")
            except FileNotFoundError:
                _print_json(
                    {"error": "paste-file not found.", "code": "VALIDATION_ERROR"}
                )
                return 2
            except OSError as exc:
                _print_json({"error": str(exc), "code": "VALIDATION_ERROR"})
                return 2
            try:
                payload = web_hunter.hunt_from_paste(
                    query, pasted_text, actor_id, base_dir
                )
            except ValueError as exc:
                _print_json({"error": str(exc), "code": "VALIDATION_ERROR"})
                return 2
            _print_json(payload)
            return 0
        if command == "web-hunt-run":
            try:
                work_id = _get_flag_value(argv, "--work-id")
                matter_id = _get_flag_value(argv, "--matter-id")
                client_id = _get_flag_value(argv, "--client-id")
                actor_id = _get_flag_value(argv, "--actor-id")
            except ValueError as exc:
                _print_json({"error": str(exc), "code": "VALIDATION_ERROR"})
                return 2
            base_dir = "data"
            if "--base-dir" in argv:
                base_dir = _get_flag_value(argv, "--base-dir")
            seed_urls = _collect_flag_values(argv, "--seed-url")
            query_terms = _collect_flag_values(argv, "--query-term")
            domain_allowlist = _collect_flag_values(argv, "--domain-allowlist")
            max_results = None
            if "--max-results" in argv:
                try:
                    max_results = int(_get_flag_value(argv, "--max-results"))
                except ValueError:
                    _print_json(
                        {"error": "max-results must be a positive integer.", "code": "VALIDATION_ERROR"}
                    )
                    return 2
            time_budget = None
            if "--time-budget-sec" in argv:
                try:
                    time_budget = int(_get_flag_value(argv, "--time-budget-sec"))
                except ValueError:
                    _print_json(
                        {"error": "time-budget-sec must be a positive integer.", "code": "VALIDATION_ERROR"}
                    )
                    return 2
            auto_lock = "--auto-lock-evidence" in argv
            try:
                payload = web_hunter.run_hunter_job(
                    work_id=work_id,
                    matter_id=matter_id,
                    client_id=client_id,
                    actor_id=actor_id,
                    seed_urls=seed_urls,
                    query_terms=query_terms,
                    base_dir=base_dir,
                    domains_allowlist=domain_allowlist,
                    max_results=max_results,
                    time_budget_sec=time_budget,
                    auto_lock_evidence=auto_lock,
                )
            except ValueError as exc:
                _print_json({"error": str(exc), "code": "VALIDATION_ERROR"})
                return 2
            _print_json(payload)
            return 0
        if command == "web-hunt-list":
            base_dir = "data"
            if "--base-dir" in argv:
                base_dir = _get_flag_value(argv, "--base-dir")
            job_id = None
            if "--job-id" in argv:
                job_id = _get_flag_value(argv, "--job-id")
            records = web_hunter.list_jobs(base_dir=base_dir, job_id=job_id)
            _print_json({"jobs": records})
            return 0
        if command == "web-hunt-export":
            job_id = _get_flag_value(argv, "--job-id")
            base_dir = "data"
            if "--base-dir" in argv:
                base_dir = _get_flag_value(argv, "--base-dir")
            try:
                payload = web_hunter.export_job(base_dir=base_dir, job_id=job_id)
            except ValueError as exc:
                _print_json({"error": str(exc), "code": "VALIDATION_ERROR"})
                return 2
            _print_json(payload)
            return 0
        if command == "sergio-status":
            notice_id = _get_flag_value(argv, "--notice-id")
            actor_id = _get_flag_value(argv, "--actor-id")
            base_dir = "data"
            if "--base-dir" in argv:
                base_dir = _get_flag_value(argv, "--base-dir")
            try:
                summary = sergio_mode.build_case_summary(
                    notice_id=notice_id, actor_id=actor_id, base_dir=base_dir
                )
            except FileNotFoundError as exc:
                _print_json({"error": str(exc), "code": "NOTICE_NOT_FOUND"})
                return 2
            except ValueError as exc:
                _print_json({"error": str(exc), "code": "VALIDATION_ERROR"})
                return 2
            _print_json(summary)
            return 0
        if command == "compute-match":
            work_id = _get_flag_value(argv, "--work-id")
            item_id = _get_flag_value(argv, "--item-id")
            actor_id = _get_flag_value(argv, "--actor-id")
            result = matching.compute_match(
                work_id=work_id,
                item_id=item_id,
                actor_id=actor_id,
            )
            _print_json(asdict(result))
            return 0
        if command == "list-matches":
            status = None
            client_id = None
            min_score = None
            limit = None
            if "--status" in argv:
                status = _get_flag_value(argv, "--status")
            if "--client-id" in argv:
                client_id = _get_flag_value(argv, "--client-id")
            if "--min-score" in argv:
                min_score = float(_get_flag_value(argv, "--min-score"))
            if "--limit" in argv:
                limit_value = _get_flag_value(argv, "--limit")
                if not limit_value.isdigit():
                    raise ValueError("limit must be a positive integer.")
                limit = int(limit_value)
            records = matching.list_matches(
                min_score=min_score,
                status=status,
                client_id=client_id,
                limit=limit,
            )
            payload = [asdict(record) for record in records]
            print(json.dumps(payload, sort_keys=True, ensure_ascii=True))
            return 0
        if command == "set-match-status":
            pair_id = _get_flag_value(argv, "--pair-id")
            status = _get_flag_value(argv, "--status")
            actor_id = _get_flag_value(argv, "--actor-id")
            reason = None
            if status not in {"reviewed", "discarded"}:
                raise ValueError("status must be reviewed or discarded.")
            if "--reason" in argv:
                reason = _get_flag_value(argv, "--reason")
            updated = matching.mark_match_status(
                pair_id=pair_id,
                new_status=status,
                actor_id=actor_id,
                reason=reason,
            )
            _print_json(asdict(updated))
            return 0
        if command == "rebuild-match-index":
            summary = matching.rebuild_match_index()
            _print_json(summary)
            return 0
        if command == "add-evidence":
            kind = _get_flag_value(argv, "--kind")
            source_type = _get_flag_value(argv, "--source-type")
            source_ref = _get_flag_value(argv, "--source-ref")
            actor_id = _get_flag_value(argv, "--actor-id")
            client_id = None
            matter_id = None
            item_id = None
            work_id = None
            match_pair_id = None
            notes = None
            if "--client-id" in argv:
                client_id = _get_flag_value(argv, "--client-id")
            if "--matter-id" in argv:
                matter_id = _get_flag_value(argv, "--matter-id")
            if "--item-id" in argv:
                item_id = _get_flag_value(argv, "--item-id")
            if "--work-id" in argv:
                work_id = _get_flag_value(argv, "--work-id")
            if "--match-pair-id" in argv:
                match_pair_id = _get_flag_value(argv, "--match-pair-id")
            if "--notes" in argv:
                notes = _get_flag_value(argv, "--notes")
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
            )
            _print_json(asdict(record))
            return 0
        if command == "lock-evidence":
            evidence_id = _get_flag_value(argv, "--evidence-id")
            actor_id = _get_flag_value(argv, "--actor-id")
            reason = None
            if "--reason" in argv:
                reason = _get_flag_value(argv, "--reason")
            record = evidence_engine.lock_evidence(
                evidence_id=evidence_id,
                actor_id=actor_id,
                reason=reason,
            )
            _print_json(asdict(record))
            return 0
        if command == "verify-evidence":
            evidence_id = _get_flag_value(argv, "--evidence-id")
            actor_id = _get_flag_value(argv, "--actor-id")
            result = evidence_engine.verify_evidence_integrity(
                evidence_id=evidence_id,
                actor_id=actor_id,
            )
            _print_json(result)
            return 0
        if command == "list-evidence":
            locked = None
            client_id = None
            item_id = None
            limit = None
            if "--locked" in argv:
                locked_value = _get_flag_value(argv, "--locked")
                if locked_value not in {"true", "false"}:
                    raise ValueError("locked must be true or false.")
                locked = locked_value == "true"
            if "--client-id" in argv:
                client_id = _get_flag_value(argv, "--client-id")
            if "--item-id" in argv:
                item_id = _get_flag_value(argv, "--item-id")
            if "--limit" in argv:
                limit_value = _get_flag_value(argv, "--limit")
                if not limit_value.isdigit():
                    raise ValueError("limit must be a positive integer.")
                limit = int(limit_value)
            records = evidence_engine.list_evidence(
                locked=locked,
                client_id=client_id,
                item_id=item_id,
                limit=limit,
            )
            payload = [asdict(record) for record in records]
            print(json.dumps(payload, sort_keys=True, ensure_ascii=True))
            return 0
        if command == "rebuild-evidence-index":
            summary = evidence_engine.rebuild_evidence_index()
            _print_json(summary)
            return 0
        if command == "register-client":
            input_path = _get_flag_value(argv, "--input")
            payload = _load_json_object(input_path, "client")
            record = rights_registry.register_client(payload)
            _print_json({"ok": True, "client": record})
            return 0
        if command == "register-work":
            input_path = _get_flag_value(argv, "--input")
            payload = _load_json_object(input_path, "work")
            record = rights_registry.register_work(payload)
            _print_json({"ok": True, "work": record})
            return 0
        if command == "register-authority":
            input_path = _get_flag_value(argv, "--input")
            payload = _load_json_object(input_path, "authority")
            record = rights_registry.register_authority(payload)
            _print_json({"ok": True, "authority": record})
            return 0
        if command == "list-authorities":
            client_id = None
            if "--client-id" in argv:
                client_id = _get_flag_value(argv, "--client-id")
            records = rights_registry.list_authorities(client_id)
            _print_json({"ok": True, "authorities": records})
            return 0
        if command == "dashboard":
            now_value = None
            soon_value = None
            output_format = "text"
            if "--now" in argv:
                now_value = _get_flag_value(argv, "--now")
            if "--soon-days" in argv:
                soon_value = _get_flag_value(argv, "--soon-days")
            if "--format" in argv:
                output_format = _get_flag_value(argv, "--format")
            if output_format not in {"text", "json"}:
                raise ValueError("format must be text or json.")

            now_iso = now_value or datetime.now(timezone.utc).isoformat()
            soon_days = _parse_soon_days(soon_value)
            index = ops_index.load_ops_index()
            queues = work_queues.build_work_queues(index, now_iso, soon_days=soon_days)
            kpis = kpi.compute_kpis(index)
            if output_format == "json":
                _print_json(reporting.render_json_report(queues, kpis))
            else:
                print(reporting.render_text_report(queues, kpis))
            return 0
        if command == "export-reports":
            now_value = None
            soon_value = None
            output_format = "text"
            outdir = "reports"
            if "--now" in argv:
                now_value = _get_flag_value(argv, "--now")
            if "--soon-days" in argv:
                soon_value = _get_flag_value(argv, "--soon-days")
            if "--format" in argv:
                output_format = _get_flag_value(argv, "--format")
            if "--outdir" in argv:
                outdir = _get_flag_value(argv, "--outdir")
            if output_format not in {"text", "json", "csv"}:
                raise ValueError("format must be text, json, or csv.")

            now_iso = now_value or datetime.now(timezone.utc).isoformat()
            soon_days = _parse_soon_days(soon_value)
            index = ops_index.load_ops_index()
            queues = work_queues.build_work_queues(index, now_iso, soon_days=soon_days)
            kpis = kpi.compute_kpis(index)

            report_dir = reporting.prepare_report_dir(outdir)
            include_csv = output_format == "csv"
            reporting.write_report_files(queues, kpis, report_dir, include_csv=include_csv)

            audit_logger.append_event(
                actor_id="system",
                action="REPORT_EXPORTED",
                before={},
                after={
                    "queue_counts": {name: len(items) for name, items in queues.items()},
                    "format": output_format,
                },
                meta={"outdir": str(report_dir)},
            )

            _print_json({"ok": True, "report_dir": str(report_dir)})
            return 0
        raise ValueError(f"Unknown command: {command}")
    except Exception as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
