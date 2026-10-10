"""
Per-patient access control for clinical data.

  admin                      any patient
  application doctor         only patients currently assigned by an administrator
  legacy API credential      connected patients or records written by that credential
  patient                    only the internal patient id attached to the account

ABHA is optional; application identity and record ownership use internal account IDs.
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from db.models import ClinicalCondition, ClinicalHistoryItem, DoctorPatientConnection
from security.auth import Principal

CLINICAL_ROLES = {"doctor", "practitioner"}


def can_access_patient(db: Session, principal: Principal, patient_id: str) -> bool:
    if principal.role == "admin":
        return True
    if principal.role == "patient":
        return bool((principal.patient_id or principal.abha_id) == patient_id)
    if principal.role not in CLINICAL_ROLES:
        return False
    if principal.practitioner_id and (
        db.query(DoctorPatientConnection.id)
        .filter(
            DoctorPatientConnection.patient_id == patient_id,
            DoctorPatientConnection.doctor_id == principal.practitioner_id,
        )
        .first()
    ):
        return True
    if principal.user_id:
        return False  # application doctors must have a current administrator-assigned connection
    if db.query(ClinicalCondition.id).filter(
        ClinicalCondition.patient_id == patient_id, ClinicalCondition.recorded_by == principal.sub
    ).first():
        return True
    return bool(
        db.query(ClinicalHistoryItem.id)
        .filter(ClinicalHistoryItem.patient_id == patient_id, ClinicalHistoryItem.recorded_by == principal.sub)
        .first()
    )


def require_patient_access(db: Session, principal: Principal, patient_id: str) -> None:
    """404 (not 403) so the response does not reveal whether a patient exists."""
    if not can_access_patient(db, principal, patient_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "patient_not_found", "message": "Patient not found or not accessible."},
        )


def accessible_patient_ids(db: Session, principal: Principal) -> Optional[set]:
    """None means 'all patients' (admin); otherwise the set of patient ids this principal may see."""
    if principal.role == "admin":
        return None
    if principal.role == "patient":
        return {principal.patient_id or principal.abha_id} if (principal.patient_id or principal.abha_id) else set()
    if principal.role not in CLINICAL_ROLES:
        return set()
    ids: set = set()
    if principal.practitioner_id:
        ids |= {
            r[0] for r in db.query(DoctorPatientConnection.patient_id).filter(
                DoctorPatientConnection.doctor_id == principal.practitioner_id
            )
        }
    if principal.user_id:
        return ids
    ids |= {r[0] for r in db.query(ClinicalCondition.patient_id).filter(ClinicalCondition.recorded_by == principal.sub)}
    ids |= {r[0] for r in db.query(ClinicalHistoryItem.patient_id).filter(ClinicalHistoryItem.recorded_by == principal.sub)}
    return ids


def require_patient_write_access(db: Session, principal: Principal, patient_id: str) -> None:
    """Application users cannot bootstrap access by writing a record for an arbitrary patient."""
    if principal.user_id:
        require_patient_access(db, principal, patient_id)
