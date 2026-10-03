"""
Append-only, hash-chained audit log.

Every entry stores ``seq`` (1, 2, 3, ...), the hash of the previous entry (``prev_hash``) and its own
hash (``entry_hash``) over its content plus ``prev_hash``. Editing or deleting any past entry breaks
the chain, which ``verify_chain`` detects. This makes tampering evident; it does not prevent it. In
production also revoke UPDATE/DELETE on ``audit_logs`` for the application's database role (see
docs/runbooks/security.md).

Entries must not contain patient names or other direct identifiers: record ids, not content.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from db.models import AuditLog

logger = logging.getLogger("ayush_emr.security.audit_logger")

GENESIS_HASH = "0" * 64
_PG_ADVISORY_LOCK_KEY = 7269001  # serialises chain appends across Postgres sessions


class AuditEvent:
    def __init__(
        self,
        event_type: str,
        user_id: Optional[str] = None,
        actor_id: Optional[str] = None,
        practitioner_id: Optional[str] = None,
        patient_consent_id: Optional[str] = None,
        action: Optional[str] = None,
        client_ip: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        timestamp: Optional[datetime] = None,
    ):
        self.event_type = event_type
        self.user_id = user_id or actor_id or practitioner_id
        self.actor_id = actor_id
        self.practitioner_id = practitioner_id
        self.patient_consent_id = patient_consent_id
        self.action = action
        self.client_ip = client_ip
        self.details = details or {}
        self.timestamp = timestamp or datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def compute_entry_hash(
    *, entry_id: str, seq: int, prev_hash: str, event_type: str, actor_id: Optional[str],
    details: Optional[Dict[str, Any]], ip_address: Optional[str], created_at: datetime,
) -> str:
    canonical = json.dumps(
        {
            "id": entry_id, "seq": seq, "prev": prev_hash, "event": event_type, "actor": actor_id,
            "details": details or {}, "ip": ip_address, "at": _iso(created_at),
        },
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _json_native(value: Dict[str, Any]) -> Dict[str, Any]:
    """Round-trip through JSON so the hashed form equals the stored form."""
    return json.loads(json.dumps(value, default=str, ensure_ascii=False))


def _chain_head(db: Session) -> Tuple[int, str]:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _PG_ADVISORY_LOCK_KEY})
    row = (
        db.query(AuditLog.seq, AuditLog.entry_hash)
        .filter(AuditLog.seq.isnot(None))
        .order_by(AuditLog.seq.desc())
        .first()
    )
    if row is None:
        return 0, GENESIS_HASH
    return int(row[0]), row[1]


class AuditLogger:
    def __init__(self, db: Optional[Session] = None):
        self.db = db

    def log(self, db: Optional[Session] = None, event: Optional[AuditEvent] = None) -> Optional[AuditLog]:
        """
        Append an entry in the caller's transaction (flush, no commit). Returns None on failure;
        callers that write patient data MUST treat None as "refuse the operation".
        """
        target_db = db or self.db
        if not target_db or not event:
            return None
        try:
            details = dict(event.details)
            for key, value in (
                ("action", event.action),
                ("practitioner_id", event.practitioner_id),
                ("patient_consent_id", event.patient_consent_id),
            ):
                if value is not None:
                    details.setdefault(key, value)
            details = _json_native(details)

            last_seq, prev_hash = _chain_head(target_db)
            seq = last_seq + 1
            entry_id = str(uuid.uuid4())
            created_at = event.timestamp
            actor = event.user_id

            entry = AuditLog(
                id=entry_id, event_type=event.event_type, actor_id=actor, details=details,
                ip_address=event.client_ip, created_at=created_at, seq=seq, prev_hash=prev_hash,
                entry_hash=compute_entry_hash(
                    entry_id=entry_id, seq=seq, prev_hash=prev_hash, event_type=event.event_type,
                    actor_id=actor, details=details, ip_address=event.client_ip, created_at=created_at,
                ),
            )
            target_db.add(entry)
            target_db.flush()
            return entry
        except Exception as exc:
            logger.error("Failed to record audit log: %s", type(exc).__name__)
            return None

    def log_event(
        self,
        event_type: str,
        user_id: Optional[str] = None,
        resource: Optional[str] = None,
        action: Optional[str] = None,
        status: Optional[str] = "SUCCESS",
        details: Optional[Dict[str, Any]] = None,
        db: Optional[Session] = None,
    ) -> Optional[AuditLog]:
        merged = dict(details or {})
        if resource:
            merged["resource"] = resource
        if status:
            merged["status"] = status
        return self.log(db, AuditEvent(event_type=event_type, user_id=user_id, action=action, details=merged))


@dataclass
class ChainReport:
    ok: bool
    checked: int
    first_bad_seq: Optional[int] = None
    problem: Optional[str] = None


def verify_chain(db: Session) -> ChainReport:
    """Recompute the whole chain. Detects edited, deleted, reordered or forged entries."""
    prev_hash = GENESIS_HASH
    expected_seq = 1
    checked = 0
    rows = db.query(AuditLog).filter(AuditLog.seq.isnot(None)).order_by(AuditLog.seq).yield_per(500)
    for row in rows:
        if row.seq != expected_seq:
            return ChainReport(False, checked, row.seq, f"sequence gap: expected {expected_seq}, found {row.seq}")
        if row.prev_hash != prev_hash:
            return ChainReport(False, checked, row.seq, "prev_hash does not match the previous entry")
        recomputed = compute_entry_hash(
            entry_id=row.id, seq=row.seq, prev_hash=row.prev_hash, event_type=row.event_type,
            actor_id=row.actor_id, details=row.details, ip_address=row.ip_address, created_at=row.created_at,
        )
        if recomputed != row.entry_hash:
            return ChainReport(False, checked, row.seq, "entry content does not match its hash")
        prev_hash = row.entry_hash
        expected_seq += 1
        checked += 1
    return ChainReport(True, checked)


def get_audit_logger() -> AuditLogger:
    return AuditLogger()
