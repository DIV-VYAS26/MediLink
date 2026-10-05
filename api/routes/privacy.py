"""
api/routes/privacy.py
=====================
DPDP Act support: consent records, data-subject export and erasure, audit-chain verification.

  POST /api/consents                         record a patient's consent for a purpose
  GET  /api/consents/{patient_id}            list consents
  POST /api/consents/{consent_id}/revoke     revoke (as easy as granting)
  GET  /api/admin/patients/{patient_id}/export   all stored data for one patient (admin)
  DELETE /api/admin/patients/{patient_id}        erase one patient's data (admin, irreversible)
  GET  /api/admin/audit/verify               verify the audit hash chain (admin)
  POST /api/admin/reindex                    rebuild the in-memory search index (admin)

Erasure removes clinical rows for the patient. It does NOT touch the audit log: audit entries hold
ids and counts only (no content) precisely so they can stay. Whether medical-record retention rules
oblige you to keep some data is a legal decision for the data protection officer; erasure therefore
needs an explicit confirm flag and a stated reason, both recorded in the audit log.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from api.services.access import can_access_patient, require_patient_access
from db.models import (
    ClinicalCondition,
    ClinicalHistoryItem,
    ConsentRecord,
    DoctorPatientConnection,
    FHIRBundle,
)
from db.session import get_db
from security.audit_logger import AuditEvent, AuditLogger, get_audit_logger, verify_chain
from security.auth import Principal
from security.deps import audit_or_refuse, client_ip_of, require_permission

router = APIRouter(tags=["Privacy & Data Rights"])

VALID_PURPOSES = {"treatment", "claims", "research", "analytics"}


class ConsentCreate(BaseModel):
    patientId: str = Field(..., min_length=1)
    purpose: str
    expiresAt: Optional[datetime.datetime] = None
    noticeVersion: Optional[str] = None


class ConsentOut(BaseModel):
    id: str
    patientId: str
    purpose: str
    grantedAt: datetime.datetime
    expiresAt: Optional[datetime.datetime] = None
    revokedAt: Optional[datetime.datetime] = None
    noticeVersion: Optional[str] = None
    recordedBy: str


def _consent_out(c: ConsentRecord) -> ConsentOut:
    return ConsentOut(
        id=c.id, patientId=c.patient_id, purpose=c.purpose, grantedAt=c.granted_at, expiresAt=c.expires_at,
        revokedAt=c.revoked_at, noticeVersion=c.notice_version, recordedBy=c.recorded_by,
    )


def _may_see_consent(db: Session, principal: Principal, consent: ConsentRecord) -> bool:
    return (
        principal.role == "admin"
        or consent.recorded_by == principal.sub
        or can_access_patient(db, principal, consent.patient_id)
    )


# ── consent ──────────────────────────────────────────────────────────────────

@router.post("/consents", response_model=ConsentOut, status_code=status.HTTP_201_CREATED)
def record_consent(
    payload: ConsentCreate,
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Consent", "write")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    if principal.role == "patient":
        require_patient_access(db, principal, payload.patientId)
    if payload.purpose not in VALID_PURPOSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "invalid_purpose", "allowed": sorted(VALID_PURPOSES)},
        )
    row = ConsentRecord(
        patient_id=payload.patientId, purpose=payload.purpose, recorded_by=principal.sub,
        expires_at=payload.expiresAt, notice_version=payload.noticeVersion,
    )
    db.add(row)
    db.flush()
    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="CONSENT_RECORDED", actor_id=principal.sub, practitioner_id=principal.practitioner_id,
            action="write", client_ip=client_ip_of(request),
            details={"consent_id": row.id, "patient_id": row.patient_id, "purpose": row.purpose},
        ),
    )
    db.commit()
    db.refresh(row)
    return _consent_out(row)


@router.get("/consents/{patient_id}", response_model=List[ConsentOut])
def list_consents(
    patient_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Consent", "read")),
):
    rows = db.query(ConsentRecord).filter(ConsentRecord.patient_id == patient_id) \
        .order_by(ConsentRecord.granted_at.desc()).all()
    return [_consent_out(r) for r in rows if _may_see_consent(db, principal, r)]


@router.post("/consents/{consent_id}/revoke", response_model=ConsentOut)
def revoke_consent(
    consent_id: str,
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Consent", "write")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    row = db.query(ConsentRecord).filter(ConsentRecord.id == consent_id).first()
    if row is None or not _may_see_consent(db, principal, row):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "consent_not_found"})
    if row.revoked_at is None:
        row.revoked_at = datetime.datetime.now(datetime.timezone.utc)
        audit_or_refuse(
            audit_logger, db,
            AuditEvent(
                event_type="CONSENT_REVOKED", actor_id=principal.sub, practitioner_id=principal.practitioner_id,
                action="write", client_ip=client_ip_of(request),
                details={"consent_id": row.id, "patient_id": row.patient_id, "purpose": row.purpose},
            ),
        )
        db.commit()
        db.refresh(row)
    return _consent_out(row)


# ── data-subject rights (admin) ──────────────────────────────────────────────

def _rows_for_patient(db: Session, patient_id: str) -> Dict[str, Any]:
    conditions = db.query(ClinicalCondition).filter(ClinicalCondition.patient_id == patient_id).all()
    bundle_ids = {c.bundle_id for c in conditions if c.bundle_id}
    bundles = db.query(FHIRBundle).filter(
        (FHIRBundle.patient_id == patient_id) | (FHIRBundle.bundle_id.in_(bundle_ids or {""}))
    ).all()
    return {
        "history": db.query(ClinicalHistoryItem).filter(ClinicalHistoryItem.patient_id == patient_id).all(),
        "conditions": conditions,
        "bundles": bundles,
        "connections": db.query(DoctorPatientConnection).filter(DoctorPatientConnection.patient_id == patient_id).all(),
        "consents": db.query(ConsentRecord).filter(ConsentRecord.patient_id == patient_id).all(),
    }


@router.get("/admin/patients/{patient_id}/export")
def export_patient_data(
    patient_id: str,
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("PatientData", "export")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    data = _rows_for_patient(db, patient_id)
    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="PATIENT_DATA_EXPORT", actor_id=principal.sub, action="read",
            client_ip=client_ip_of(request),
            details={"patient_id": patient_id, **{k: len(v) for k, v in data.items()}},
        ),
    )
    db.commit()
    return {
        "patient_id": patient_id,
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "history": [
            {c.name: getattr(r, c.name) for c in r.__table__.columns} for r in data["history"]
        ],
        "conditions": [{"condition_id": r.condition_id, "fhir": r.fhir_payload, "recorded_by": r.recorded_by}
                       for r in data["conditions"]],
        "bundles": [{"bundle_id": r.bundle_id, "payload": r.raw_payload} for r in data["bundles"]],
        "connections": [{c.name: getattr(r, c.name) for c in r.__table__.columns} for r in data["connections"]],
        "consents": [_consent_out(r).model_dump(mode="json") for r in data["consents"]],
    }


@router.delete("/admin/patients/{patient_id}")
def erase_patient_data(
    patient_id: str,
    request: Request,
    confirm: bool = Query(False, description="Must be true: erasure is irreversible"),
    reason: str = Query("", description="Why the data is being erased (recorded in the audit log)"),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("PatientData", "erase")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    if not confirm or not reason.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "confirmation_required",
                    "message": "Pass confirm=true and a non-empty reason. Erasure cannot be undone."},
        )
    data = _rows_for_patient(db, patient_id)
    patient_condition_ids = {c.id for c in data["conditions"]}

    deleted_bundles = kept_shared = 0
    for bundle in data["bundles"]:
        others = db.query(ClinicalCondition).filter(
            ClinicalCondition.bundle_id == bundle.bundle_id, ClinicalCondition.patient_id != patient_id
        ).count()
        if others:
            kept_shared += 1  # holds another patient's data: must not be deleted wholesale
        else:
            db.delete(bundle)
            deleted_bundles += 1
    for group in ("history", "conditions", "connections"):
        for row in data[group]:
            db.delete(row)

    counts = {
        "history": len(data["history"]), "conditions": len(patient_condition_ids),
        "connections": len(data["connections"]), "bundles_deleted": deleted_bundles,
        "bundles_kept_shared": kept_shared,
    }
    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="PATIENT_DATA_ERASE", actor_id=principal.sub, action="delete",
            client_ip=client_ip_of(request),
            details={"patient_id": patient_id, "reason": reason.strip()[:500], **counts},
        ),
    )
    db.commit()
    return {"patient_id": patient_id, "erased": counts, "consent_records_retained": len(data["consents"])}


@router.get("/admin/audit/verify")
def verify_audit_chain(
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Audit", "verify")),
):
    report = verify_chain(db)
    return {"ok": report.ok, "entries_checked": report.checked,
            "first_bad_seq": report.first_bad_seq, "problem": report.problem}


@router.post("/admin/reindex")
def reindex_terminology(
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Terminology", "reindex")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Rebuild the in-memory search index from the database (run after loading terminology data)."""
    from api.dependencies import get_app_state

    index = get_app_state().init_hash_index()
    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="TERMINOLOGY_REINDEX", actor_id=principal.sub, action="write",
            client_ip=client_ip_of(request), details={"records": len(index)},
        ),
    )
    db.commit()
    return {"records_indexed": len(index)}
