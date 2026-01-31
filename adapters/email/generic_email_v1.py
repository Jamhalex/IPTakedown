"""Generic email adapter for DMCA notices (transform-only)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from adapters.base.adapter_interface import (
    AdapterResult,
    DMCANotice,
    INoticeAdapter,
    ServiceProvider,
    ValidationReport,
)


def _get_value(obj: Any, field: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(field, default)
    return getattr(obj, field, default)


def _ensure_list(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    return [value]


def _chunk_list(items: List[str], size: Optional[int]) -> List[List[str]]:
    if not size or size <= 0:
        return [items]
    return [items[idx : idx + size] for idx in range(0, len(items), size)]


def _build_body(
    notice: Any,
    urls: List[str],
    warnings: List[str],
    log: List[str],
    max_text_length: Optional[int],
) -> str:
    notice_id = str(_get_value(notice, "notice_id", ""))
    matter_id = _get_value(notice, "matter_id")
    claim_type = str(_get_value(notice, "claim_type", ""))
    works = _ensure_list(_get_value(notice, "copyrighted_works", []))
    statements = _get_value(notice, "statements", {}) or {}
    signature = _get_value(notice, "signature")

    header_lines = ["DMCA Takedown Notice", f"Notice ID: {notice_id}"]
    if matter_id:
        header_lines.append(f"Matter ID: {matter_id}")
    if claim_type:
        header_lines.append(f"Claim Type: {claim_type}")

    works_lines = ["Copyrighted Works:"] + [f"- {work}" for work in works]
    urls_lines = ["Infringing URLs:"] + [f"- {url}" for url in urls]
    statement_lines = [
        "Statements:",
        f"- good_faith_belief: {statements.get('good_faith_belief')}",
        "- accuracy_and_authority_under_penalty_of_perjury: "
        f"{statements.get('accuracy_and_authority_under_penalty_of_perjury')}",
    ]
    signature_lines: List[str] = []
    if signature:
        signature_lines.append("Signature:")
        signature_lines.append(f"- type: {signature.get('type')}")
        signature_lines.append(f"- signed_by: {signature.get('signed_by')}")
        signature_lines.append(f"- signed_at: {signature.get('signed_at')}")

    def _join(lines: List[str]) -> str:
        return "\n".join(lines)

    body_lines = header_lines + works_lines + urls_lines + statement_lines + signature_lines
    body_text = _join(body_lines)

    if max_text_length and len(body_text) > max_text_length:
        trimmed_urls = list(urls)
        base_lines = header_lines + works_lines + ["Infringing URLs:"] + statement_lines + signature_lines
        while trimmed_urls:
            candidate_lines = base_lines + [f"- {url}" for url in trimmed_urls]
            candidate_text = _join(candidate_lines)
            if len(candidate_text) <= max_text_length:
                body_text = candidate_text
                break
            trimmed_urls.pop()
        if not trimmed_urls:
            body_text = _join(base_lines)
        if len(trimmed_urls) < len(urls):
            warnings.append("max_text_length exceeded; truncated infringing URL list")
            log.append("Truncated infringing URLs to satisfy max_text_length")
        if len(body_text) > max_text_length:
            body_text = body_text[:max_text_length]
            warnings.append("max_text_length exceeded; body truncated")
            log.append("Truncated email body to max_text_length")

    return body_text


class GenericEmailAdapter(INoticeAdapter):
    adapter_id = "generic_email_v1"
    adapter_version = "1.0.0"
    method = "email"

    def can_handle(self, provider: ServiceProvider, method: str) -> bool:
        return method == self.method

    def validate(self, notice: DMCANotice, provider: ServiceProvider) -> ValidationReport:
        errors: List[str] = []
        if self.method not in _ensure_list(_get_value(provider, "submission_methods", [])):
            errors.append("Provider does not accept email submissions.")
        if not _ensure_list(_get_value(notice, "copyrighted_works", [])):
            errors.append("At least one copyrighted work is required.")
        if not _ensure_list(_get_value(notice, "infringing_locations", [])):
            errors.append("At least one infringing location is required.")
        return ValidationReport(ok=not errors, errors=errors)

    def transform(self, notice: DMCANotice, provider: ServiceProvider) -> AdapterResult:
        warnings: List[str] = []
        redactions: List[str] = []
        log: List[str] = []

        constraints = _get_value(provider, "constraints", {}) or {}
        max_urls = constraints.get("max_urls_per_notice")
        max_text_length = constraints.get("max_text_length")
        forbids_attachments = bool(constraints.get("forbids_attachments"))

        urls = _ensure_list(_get_value(notice, "infringing_locations", []))
        attachments = _ensure_list(_get_value(notice, "attachments", []))

        if forbids_attachments and attachments:
            redactions.extend([str(item) for item in attachments])
            warnings.append("Attachments redacted due to provider constraints.")
            log.append("Redacted attachments per provider forbids_attachments constraint")
            attachments = []

        url_batches = _chunk_list([str(url) for url in urls], max_urls)
        if max_urls and len(urls) > max_urls:
            warnings.append("max_urls_per_notice exceeded; payload batched")
            log.append("Split infringing URLs into multiple payload parts")

        payload_parts: List[Dict[str, Any]] = []
        for idx, batch in enumerate(url_batches, start=1):
            subject = f"DMCA Takedown Notice - {_get_value(notice, 'notice_id', '')}"
            if len(url_batches) > 1:
                subject = f"{subject} (Part {idx} of {len(url_batches)})"
            body = _build_body(notice, batch, warnings, log, max_text_length)
            payload_parts.append(
                {
                    "to": _get_value(provider, "contact_email"),
                    "subject": subject,
                    "body": body,
                    "attachments": attachments,
                }
            )

        payload: Dict[str, Any]
        if len(payload_parts) == 1:
            payload = payload_parts[0]
        else:
            payload = {
                "parts": payload_parts,
                "batching": {
                    "total_parts": len(payload_parts),
                    "max_urls_per_notice": max_urls,
                },
            }

        if not log:
            log.append("Mapped notice fields to email payload")

        return AdapterResult(
            adapter_id=self.adapter_id,
            adapter_version=self.adapter_version,
            payload=payload,
            status="transformed",
            transformation_log=log,
            warnings=warnings,
            redactions=redactions,
        )

    def submit(self, payload: AdapterResult) -> AdapterResult:
        payload.status = "requires_manual_submission"
        payload.transformation_log.append("Submission blocked; manual submission required")
        return payload
