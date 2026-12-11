"""Immutable evidence store with tenant/subject isolation and provenance."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional


class TenantIsolationError(PermissionError):
    """Raised when a cross-tenant or cross-subject access is attempted."""


@dataclass(frozen=True)
class EvidenceSpan:
    """Exact locator inside an immutable source record version."""
    record_id: str
    version: str
    locator: str
    excerpt: str
    content_hash: str
    effective_at: str
    recorded_at: str
    ingested_at: str


@dataclass(frozen=True)
class SourceRecord:
    """Versioned, tenant-scoped source artifact treated as untrusted data."""
    tenant_id: str
    subject_id: str
    record_id: str
    record_type: str
    version: str
    effective_at: str
    recorded_at: str
    payload: Dict[str, Any]
    ingested_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def content_hash(self) -> str:
        canonical = json.dumps(self.payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class EvidenceStore:
    """Append-only, tenant-isolated evidence store."""

    def __init__(self, tenant_id: str) -> None:
        if not tenant_id:
            raise ValueError("tenant_id must be non-empty")
        self.tenant_id = tenant_id
        self._records: Dict[str, SourceRecord] = {}
        self._seen_idempotency_keys: Dict[str, str] = {}

    def add_record(
        self,
        record: SourceRecord,
        idempotency_key: Optional[str] = None,
    ) -> str:
        if record.tenant_id != self.tenant_id:
            raise TenantIsolationError(
                f"Tenant mismatch: store={self.tenant_id}, record={record.tenant_id}"
            )
        key = idempotency_key or f"{record.record_id}:{record.version}"
        rec_hash = record.content_hash
        if key in self._seen_idempotency_keys:
            if self._seen_idempotency_keys[key] != rec_hash:
                return "conflict_replay"
            return "idempotent_replay"
        self._seen_idempotency_keys[key] = rec_hash
        self._records[f"{record.record_id}@{record.version}"] = record
        return "stored"

    def get_for_subject(self, subject_id: str) -> List[SourceRecord]:
        return [r for r in self._records.values() if r.subject_id == subject_id]

    def all_records(self) -> List[SourceRecord]:
        return list(self._records.values())

    def make_span(self, record: SourceRecord, locator: str, excerpt: str) -> EvidenceSpan:
        if record.tenant_id != self.tenant_id:
            raise TenantIsolationError("Cannot create span across tenants")
        sanitized = excerpt.replace("\r", " ").strip()[:280]
        return EvidenceSpan(
            record_id=record.record_id,
            version=record.version,
            locator=locator,
            excerpt=sanitized,
            content_hash=record.content_hash,
            effective_at=record.effective_at,
            recorded_at=record.recorded_at,
            ingested_at=record.ingested_at,
        )

    @staticmethod
    def verify_isolation(records: Iterable[SourceRecord], expected_tenant: str) -> bool:
        return all(r.tenant_id == expected_tenant for r in records)
