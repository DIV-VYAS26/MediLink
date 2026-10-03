"""Consent lookups (DPDP Act: consent must be specific to a purpose and revocable)."""
from __future__ import annotations

import datetime
from typing import Optional

from sqlalchemy.orm import Session

from db.models import ConsentRecord

PURPOSE_TREATMENT = "treatment"


def _utc(dt: datetime.datetime) -> datetime.datetime:
    return dt.replace(tzinfo=datetime.timezone.utc) if dt.tzinfo is None else dt.astimezone(datetime.timezone.utc)


def active_consent(
    db: Session, patient_id: str, purpose: str = PURPOSE_TREATMENT, now: Optional[datetime.datetime] = None
) -> Optional[ConsentRecord]:
    """Newest consent for (patient, purpose) that is neither revoked nor expired, else None."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    rows = (
        db.query(ConsentRecord)
        .filter(ConsentRecord.patient_id == patient_id, ConsentRecord.purpose == purpose)
        .order_by(ConsentRecord.granted_at.desc())
        .all()
    )
    for row in rows:
        if row.revoked_at is not None:
            continue
        if row.expires_at is not None and _utc(row.expires_at) <= now:
            continue
        return row
    return None


def require_consent_if_enabled(db: Session, patient_id: str, purpose: str = PURPOSE_TREATMENT) -> None:
    """403 unless an active consent exists, when REQUIRE_CONSENT_FOR_WRITES is switched on."""
    from fastapi import HTTPException, status

    from api.config import get_settings

    if get_settings().REQUIRE_CONSENT_FOR_WRITES and active_consent(db, patient_id, purpose) is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "resourceType": "OperationOutcome",
                "issue": [{"severity": "error", "code": "forbidden",
                           "diagnostics": "No active consent is recorded for this patient."}],
                "error": "consent_required",
                "message": "No active consent is recorded for this patient.",
                "patient_id": patient_id,
            },
        )
