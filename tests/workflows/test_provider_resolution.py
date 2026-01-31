"""Provider resolution tests."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional
import unittest
from unittest.mock import patch

from engine import provider_resolution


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


def _write_index(base_dir: Path, providers: List[Dict[str, Any]]) -> None:
    providers_dir = base_dir / "providers"
    providers_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "1.0.0",
        "generated_at": "2026-01-20T00:00:00Z",
        "providers": providers,
    }
    with (providers_dir / "index.json").open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)


class TestProviderResolution(unittest.TestCase):
    def test_confirmed_provider_resolution(self) -> None:
        providers = [
            {
                "provider_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "legal_name": "Example Provider",
                "domain_suffixes": ["example.com"],
                "submission_methods": ["email"],
                "constraints": {},
                "status": "active",
            }
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            _write_index(base_dir, providers)
            with patch("engine.provider_resolution._registry_dir", return_value=base_dir / "providers"):
                result = provider_resolution.resolve_provider("https://example.com/path")
        self.assertEqual(result["resolution_status"], "provider_confirmed")
        self.assertEqual(result["provider_id"], "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        self.assertEqual(result["matched_rule"], "example.com")

    def test_ambiguous_provider_resolution(self) -> None:
        providers = [
            {
                "provider_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                "legal_name": "Alpha Media",
                "domain_suffixes": ["example.com"],
                "submission_methods": ["email"],
                "constraints": {},
                "status": "active",
            },
            {
                "provider_id": "cccccccc-cccc-cccc-cccc-cccccccccccc",
                "legal_name": "Beta Media",
                "domain_suffixes": ["sub.example.com"],
                "submission_methods": ["web_form"],
                "constraints": {},
                "status": "active",
            },
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            _write_index(base_dir, providers)
            with patch("engine.provider_resolution._registry_dir", return_value=base_dir / "providers"):
                result = provider_resolution.resolve_provider("sub.example.com/path")
        self.assertEqual(result["resolution_status"], "provider_ambiguous")
        candidates = result["candidates"]
        self.assertEqual(candidates[0]["provider_id"], "cccccccc-cccc-cccc-cccc-cccccccccccc")
        self.assertEqual(candidates[1]["provider_id"], "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")

    def test_unknown_provider_resolution(self) -> None:
        providers = [
            {
                "provider_id": "dddddddd-dddd-dddd-dddd-dddddddddddd",
                "legal_name": "Known Provider",
                "domain_suffixes": ["known.com"],
                "submission_methods": ["email"],
                "constraints": {},
                "status": "active",
            }
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            _write_index(base_dir, providers)
            with patch("engine.provider_resolution._registry_dir", return_value=base_dir / "providers"):
                result = provider_resolution.resolve_provider("unknown.test")
        self.assertEqual(result["resolution_status"], "provider_unknown")
        self.assertIsNone(result["provider_id"])


if __name__ == "__main__":
    unittest.main()
