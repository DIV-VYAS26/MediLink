"""
api/routes/history.py
=====================
Patient clinical history and doctor-patient connections.

Access rules (see api/services/access.py):
  * every route needs an authenticated principal with the matching permission
  * admins see everything; doctors/practitioners only patients they recorded data for or are
    connected to
  * every read and write of patient data is audited (ids only, no content), and the write is
    refused if the audit entry cannot be recorded
"""
import datetime
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.services.access import accessible_patient_ids, require_patient_access
from api.services.consent import require_consent_if_enabled
from db.models import ClinicalHistoryItem, DoctorPatientConnection
from db.session import get_db
from security.audit_logger import AuditEvent, AuditLogger, get_audit_logger
from security.auth import Principal
from security.deps import audit_or_refuse, client_ip_of, require_permission

router = APIRouter(prefix="", tags=["Clinical History & Connections"])


# ── Schemas ──────────────────────────────────────────────────────────────────

class ClinicalHistoryItemSchema(BaseModel):
    id: Optional[str] = None
    patientId: str
    patientName: Optional[str] = None
    patientAbha: Optional[str] = None
    submittedBy: Optional[str] = None
    term: str
    system: str
    tm2Code: Optional[str] = None
    icdCode: Optional[str] = None
    icdDisplay: Optional[str] = None
    addedDate: Optional[str] = None


class ConnectionSchema(BaseModel):
    patientId: str
    patientName: Optional[str] = None
    patientAbha: Optional[str] = None
    doctorId: Optional[str] = None
    doctorName: Optional[str] = None
    system: Optional[str] = None


def _history_out(item: ClinicalHistoryItem) -> ClinicalHistoryItemSchema:
    return ClinicalHistoryItemSchema(
        id=item.id,
        patientId=item.patient_id,
        patientName=item.patient_name,
        patientAbha=item.patient_abha,
        submittedBy=item.submitted_by,
        term=item.term,
        system=item.system,
        tm2Code=item.tm2_code,
        icdCode=item.icd_code,
        icdDisplay=item.icd_display,
        addedDate=item.added_date,
    )


def _conn_out(c: DoctorPatientConnection) -> ConnectionSchema:
    return ConnectionSchema(
        patientId=c.patient_id,
        patientName=c.patient_name,
        patientAbha=c.patient_abha,
        doctorId=c.doctor_id,
        doctorName=c.doctor_name,
        system=c.system,
    )


# ── Routes ───────────────────────────────────────────────────────────────────

@router.get("/history", response_model=List[ClinicalHistoryItemSchema])
def get_all_history(
    request: Request,
    response: Response,
    patient_id: Optional[str] = Query(None, description="Restrict to one patient"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Condition", "read")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Clinical history visible to the caller, newest first."""
    query = db.query(ClinicalHistoryItem)
    if patient_id:
        require_patient_access(db, principal, patient_id)
        query = query.filter(ClinicalHistoryItem.patient_id == patient_id)
    else:
        visible = accessible_patient_ids(db, principal)
        if visible is not None:
            query = query.filter(ClinicalHistoryItem.patient_id.in_(visible or {""}))

    total = query.count()
    items = (
        query.order_by(ClinicalHistoryItem.created_at.desc(), ClinicalHistoryItem.id)
        .limit(limit).offset(offset).all()
    )
    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="PATIENT_DATA_READ", actor_id=principal.sub, practitioner_id=principal.practitioner_id,
            action="read", client_ip=client_ip_of(request),
            details={"resource": "history", "patient_ids": sorted({i.patient_id for i in items})[:50],
                     "returned": len(items)},
        ),
    )
    db.commit()
    response.headers["X-Total-Count"] = str(total)
    return [_history_out(i) for i in items]


@router.post("/history", response_model=ClinicalHistoryItemSchema, status_code=status.HTTP_201_CREATED)
def add_history_item(
    payload: ClinicalHistoryItemSchema,
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Condition", "write")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Persist a new clinical history item."""
    require_consent_if_enabled(db, payload.patientId)
    db_item = ClinicalHistoryItem(
        id=str(uuid.uuid4()),  # server-assigned; client-supplied ids are ignored
        patient_id=payload.patientId,
        patient_name=payload.patientName,
        patient_abha=payload.patientAbha,
        submitted_by=payload.submittedBy or principal.name or principal.sub,
        term=payload.term,
        system=payload.system,
        tm2_code=payload.tm2Code,
        icd_code=payload.icdCode,
        icd_display=payload.icdDisplay,
        added_date=payload.addedDate or datetime.date.today().isoformat(),
        recorded_by=principal.sub,
    )
    db.add(db_item)
    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="HISTORY_ITEM_CREATE", actor_id=principal.sub, practitioner_id=principal.practitioner_id,
            action="write", client_ip=client_ip_of(request),
            details={"history_id": db_item.id, "patient_id": db_item.patient_id},
        ),
    )
    db.commit()
    db.refresh(db_item)
    return _history_out(db_item)


@router.get("/connections", response_model=List[ConnectionSchema])
def get_all_connections(
    request: Request,
    response: Response,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Connection", "read")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Doctor-patient connections visible to the caller."""
    query = db.query(DoctorPatientConnection)
    if principal.role == "patient":
        query = query.filter(DoctorPatientConnection.patient_id == (principal.abha_id or ""))
    elif principal.role != "admin":
        query = query.filter(DoctorPatientConnection.doctor_id == (principal.practitioner_id or ""))
    total = query.count()
    conns = (
        query.order_by(DoctorPatientConnection.created_at.desc(), DoctorPatientConnection.id)
        .limit(limit).offset(offset).all()
    )
    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="PATIENT_DATA_READ", actor_id=principal.sub, practitioner_id=principal.practitioner_id,
            action="read", client_ip=client_ip_of(request),
            details={"resource": "connections", "returned": len(conns)},
        ),
    )
    db.commit()
    response.headers["X-Total-Count"] = str(total)
    return [_conn_out(c) for c in conns]


@router.post("/connections", response_model=ConnectionSchema)
def save_connection(
    payload: ConnectionSchema,
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Connection", "write")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """
    Create a doctor-patient connection. A clinician may only connect patients to THEMSELVES and may
    not take over a patient already connected to another doctor; admins may do either.
    """
    is_admin = principal.role == "admin"
    doctor_id = payload.doctorId if is_admin else principal.practitioner_id
    if not is_admin:
        if not principal.practitioner_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "no_practitioner_id", "message": "This credential has no practitioner id."},
            )
        if payload.doctorId and payload.doctorId != principal.practitioner_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "not_your_patient_link", "message": "You may only create connections for yourself."},
            )

    conn = db.query(DoctorPatientConnection).filter(DoctorPatientConnection.patient_id == payload.patientId).first()
    if conn is not None and conn.doctor_id and conn.doctor_id != doctor_id and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "already_connected", "message": "This patient is already connected to another doctor."},
        )

    if conn is None:
        conn = DoctorPatientConnection(
            patient_id=payload.patientId, patient_name=payload.patientName, patient_abha=payload.patientAbha,
            doctor_id=doctor_id, doctor_name=payload.doctorName or principal.name, system=payload.system,
        )
        db.add(conn)
    else:
        conn.doctor_id = doctor_id
        if payload.doctorName:
            conn.doctor_name = payload.doctorName
        if payload.patientName:
            conn.patient_name = payload.patientName
        if payload.patientAbha:
            conn.patient_abha = payload.patientAbha
        if payload.system:
            conn.system = payload.system

    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="CONNECTION_UPSERT", actor_id=principal.sub, practitioner_id=principal.practitioner_id,
            action="write", client_ip=client_ip_of(request),
            details={"patient_id": payload.patientId, "doctor_id": doctor_id},
        ),
    )
    db.commit()
    db.refresh(conn)
    return _conn_out(conn)
