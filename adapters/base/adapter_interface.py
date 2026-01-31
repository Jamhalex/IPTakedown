"""Base adapter interface for notice transformations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol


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
    adapter_version: str
    payload: Dict[str, Any]
    status: str
    transformation_log: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    redactions: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


@dataclass
class ValidationReport:
    ok: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class INoticeAdapter(Protocol):
    """Adapter interface for provider-specific notice handling."""

    adapter_id: str
    adapter_version: str

    def can_handle(self, provider: ServiceProvider, method: str) -> bool:
        ...

    def validate(self, notice: DMCANotice, provider: ServiceProvider) -> ValidationReport:
        ...

    def transform(self, notice: DMCANotice, provider: ServiceProvider) -> AdapterResult:
        ...

    def submit(self, payload: AdapterResult) -> AdapterResult:
        ...


# TODO: Add base adapter helpers for audit logging and signature checks.
