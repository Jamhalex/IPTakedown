"""Generic web form adapter for DMCA notices (transform-only)."""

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


def _truncate_urls_for_length(
    urls: List[str],
    max_text_length: Optional[int],
    warnings: List[str],
    log: List[str],
) -> List[str]:
    if not max_text_length:
        return urls
    urls_text = "\n".join(urls)
    if len(urls_text) <= max_text_length:
        return urls
    trimmed = list(urls)
    while trimmed and len("\n".join(trimmed)) > max_text_length:
        trimmed.pop()
    if len(trimmed) < len(urls):
        warnings.append("max_text_length exceeded; truncated infringing URL list")
        log.append("Truncated infringing URLs to satisfy max_text_length")
    return trimmed


class GenericWebFormAdapter(INoticeAdapter):
    adapter_id = "generic_web_form_v1"
    adapter_version = "1.0.0"
    method = "web_form"

    def can_handle(self, provider: ServiceProvider, method: str) -> bool:
        return method == self.method

    def validate(self, notice: DMCANotice, provider: ServiceProvider) -> ValidationReport:
        errors: List[str] = []
        if self.method not in _ensure_list(_get_value(provider, "submission_methods", [])):
            errors.append("Provider does not accept web form submissions.")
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
        for batch in url_batches:
            trimmed_batch = _truncate_urls_for_length(batch, max_text_length, warnings, log)
            payload_parts.append(
                {
                    "notice_id": _get_value(notice, "notice_id"),
                    "matter_id": _get_value(notice, "matter_id"),
                    "claim_type": _get_value(notice, "claim_type"),
                    "copyrighted_works": _ensure_list(
                        _get_value(notice, "copyrighted_works", [])
                    ),
                    "infringing_locations": trimmed_batch,
                    "statements": _get_value(notice, "statements", {}) or {},
                    "signature": _get_value(notice, "signature"),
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
            log.append("Mapped notice fields to web form payload")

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
