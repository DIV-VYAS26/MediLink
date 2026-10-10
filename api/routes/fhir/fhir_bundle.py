"""
api/routes/fhir/fhir_bundle.py
===============================
FHIR R4 Bundle and Condition Ingestion & Problem List Routes:
  POST /fhir/Bundle                   Accept & validate a FHIR R4 Bundle (shared pipeline)
  POST /fhir/Condition                Create a double-coded FHIR Condition
  POST /fhir/problem-list/double-code Clinician double-coding workflow
  GET  /fhir/problem-list/{patient_id} Retrieve a patient's problem list (access-controlled, audited)

Every route requires an authenticated principal with the matching permission.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from api.services.access import require_patient_access, require_patient_write_access
from api.services.bundle_ingest import ingest_bundle
from api.services.consent import require_consent_if_enabled
from api.validators.icd11_rule_validator import ICD11RuleValidator, get_icd11_validator
from api.validators.nhcx_claim_checker import NHCXClaimChecker, get_nhcx_checker
from db.session import get_db
from fhir_tools.problem_list import DoubleCodingRequest, ProblemListService, get_problem_list_service
from security.audit_logger import AuditEvent, AuditLogger, get_audit_logger
from security.auth import Principal
from security.deps import audit_or_refuse, client_ip_of, require_permission

logger = logging.getLogger("ayush_emr.api.fhir.bundle")

router = APIRouter(prefix="/fhir", tags=["FHIR Clinical"])


def _persist_with_audit(service, result, db, audit_logger, payload, client_ip, event_type, principal):
    """Persist and audit in ONE transaction; refuse the write if the audit cannot be recorded."""
    pid = payload.patient_id.split("/")[-1]
    eid = payload.encounter_id.split("/")[-1] if payload.encounter_id else None
    require_patient_write_access(db, principal, pid)
    require_consent_if_enabled(db, pid)
    db_b, db_c = service.persist_double_coding(
        result, db, patient_id=pid, encounter_id=eid, commit=False, recorded_by=principal.sub
    )
    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type=event_type,
            actor_id=principal.sub,
            practitioner_id=principal.practitioner_id,
            action="write",
            client_ip=client_ip,
            details={
                "bundle_id": db_b.bundle_id,
                "condition_id": db_c.condition_id,
                "concept_found": result.concept_found,
            },
        ),
    )
    db.commit()
    return db_b, db_c


# ──────────────────────────────────────────────────────────────────────────────
# Schemas
# ──────────────────────────────────────────────────────────────────────────────

class DoubleCodePayload(BaseModel):
    """Payload to trigger clinician double-coding workflow."""
    patient_id: str = Field(..., description="Patient ID e.g. '12345' or 'Patient/12345'")
    source_term: str = Field(..., description="Traditional terminology term or code (e.g. 'udAnavAtakopaH')")
    encounter_id: Optional[str] = Field(None, description="Optional Encounter ID")
    onset_datetime: Optional[str] = Field(None, description="ISO-8601 onset timestamp")
    namaste_version: Optional[str] = None
    tm2_version: Optional[str] = None
    biomedicine_version: Optional[str] = None
    mapping_version: Optional[str] = None
    persist: bool = Field(True, description="Whether to persist the Condition and Bundle in the DB")


class DoubleCodeResponse(BaseModel):
    """Response containing double-coded condition, bundle, and metadata."""
    condition: Dict[str, Any]
    bundle: Dict[str, Any]
    valid: bool
    concept_found: bool
    tm2_mapped: bool
    biomedicine_mapped: bool
    missing_biomedical_mapping: bool
    warnings: List[Dict[str, Any]] = Field(default_factory=list)
    persisted: bool = False
    bundle_id: Optional[str] = None
    condition_id: Optional[str] = None


class ProblemListItem(BaseModel):
    id: str
    condition_id: str
    patient_id: str
    encounter_id: Optional[str] = None
    source_term: str
    display: str
    namaste_system: str
    namaste_version: Optional[str] = None
    tm2_code: Optional[str] = None
    tm2_display: Optional[str] = None
    tm2_version: Optional[str] = None
    biomedicine_code: Optional[str] = None
    biomedicine_display: Optional[str] = None
    biomedicine_version: Optional[str] = None
    mapping_source: Optional[str] = None
    mapping_version: Optional[str] = None
    clinical_status: str
    verification_status: str
    fhir_payload: Dict[str, Any]


def _build(payload: DoubleCodePayload, db: Session, service: ProblemListService):
    patient_ref = payload.patient_id if payload.patient_id.startswith("Patient/") else f"Patient/{payload.patient_id}"
    enc_ref = (
        payload.encounter_id
        if (not payload.encounter_id or payload.encounter_id.startswith("Encounter/"))
        else f"Encounter/{payload.encounter_id}"
    )
    req = DoubleCodingRequest(
        patient_reference=patient_ref,
        source_term=payload.source_term,
        encounter_reference=enc_ref,
        onset_datetime=payload.onset_datetime,
    )
    return service.resolve_and_build(
        request=req,
        db=db,
        namaste_version=payload.namaste_version,
        tm2_version=payload.tm2_version,
        biomedicine_version=payload.biomedicine_version,
        mapping_version=payload.mapping_version,
    )


# ──────────────────────────────────────────────────────────────────────────────
# Routes
# ──────────────────────────────────────────────────────────────────────────────

@router.post(
    "/Bundle",
    status_code=status.HTTP_201_CREATED,
    summary="Accept and ingest a FHIR R4 Bundle (Patient, Encounter, Condition)",
)
def post_fhir_bundle(
    payload: Dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Condition", "write")),
    icd11_validator: ICD11RuleValidator = Depends(get_icd11_validator),
    nhcx_checker: NHCXClaimChecker = Depends(get_nhcx_checker),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Accepts a standard FHIR R4 Bundle (or a {"bundle": {...}} wrapper) and runs the shared pipeline."""
    result = ingest_bundle(
        bundle=payload.get("bundle", payload),
        principal=principal,
        client_ip=client_ip_of(request),
        db=db,
        icd11_validator=icd11_validator,
        nhcx_checker=nhcx_checker,
        audit_logger=audit_logger,
    )
    return {
        "resourceType": "Bundle",
        "id": result.bundle_id,
        "status": "processed",
        "entry_count": result.entry_count,
        "validation": {"valid": True, "warnings": [w.message for w in result.validation.warnings]},
        "claimReadiness": {
            "claimReadiness": result.claim.claimReadiness,
            "claimReadinessScore": result.claim.claimReadinessScore,
            "failureReason": result.claim.failureReason,
            "suggestedFix": result.claim.suggestedFix,
        },
        "audit_id": result.audit_id,
    }


@router.post(
    "/problem-list/double-code",
    response_model=DoubleCodeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Clinician double-coding workflow: resolves concept, generates FHIR Condition & Bundle",
)
def double_code_diagnosis(
    payload: DoubleCodePayload,
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Condition", "write")),
    service: ProblemListService = Depends(get_problem_list_service),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """
    1. Resolve the traditional term (never guessing when ambiguous)
    2. Take TM2 / biomedicine mappings from the database (biomedicine is never fabricated)
    3. Build a FHIR Condition and a Bundle around it
    4. Persist both, with an audit entry in the same transaction, if persist=True
    """
    result = _build(payload, db, service)
    bundle_id = None
    condition_id = result.condition.id
    if payload.persist:
        db_b, db_c = _persist_with_audit(
            service, result, db, audit_logger, payload, client_ip_of(request), "FHIR_DOUBLE_CODE", principal
        )
        bundle_id = db_b.bundle_id
        condition_id = db_c.condition_id

    return DoubleCodeResponse(
        condition=result.condition.model_dump(exclude_none=True),
        bundle=result.bundle,
        valid=result.validation.valid,
        concept_found=result.concept_found,
        tm2_mapped=result.tm2_mapped,
        biomedicine_mapped=result.biomedicine_mapped,
        missing_biomedical_mapping=result.missing_biomedical_mapping,
        warnings=[{"path": w.path, "message": w.message} for w in result.validation.warnings],
        persisted=payload.persist,
        bundle_id=bundle_id,
        condition_id=condition_id,
    )


@router.post(
    "/Condition",
    status_code=status.HTTP_201_CREATED,
    summary="Construct a FHIR Condition with double-coding from authoritative DB mappings",
)
def create_fhir_condition(
    payload: DoubleCodePayload,
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Condition", "write")),
    service: ProblemListService = Depends(get_problem_list_service),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Constructs (and, if persist=True, stores) a FHIR R4 Condition with double-coding."""
    result = _build(payload, db, service)
    if payload.persist:
        _persist_with_audit(
            service, result, db, audit_logger, payload, client_ip_of(request), "FHIR_CONDITION_CREATE", principal
        )
    return result.condition.model_dump(exclude_none=True)


@router.get(
    "/problem-list/{patient_id}",
    response_model=List[ProblemListItem],
    summary="Get double-coded problem list for a patient",
)
def get_patient_problem_list(
    patient_id: str,
    request: Request,
    response: Response,
    limit: int = Query(50, ge=1, le=200, description="Page size"),
    offset: int = Query(0, ge=0, description="Items to skip"),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Condition", "read")),
    service: ProblemListService = Depends(get_problem_list_service),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Stored problem list for a patient the caller may access. Every read is audited."""
    pid = patient_id.split("/")[-1]
    require_patient_access(db, principal, pid)
    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="PATIENT_DATA_READ",
            actor_id=principal.sub,
            practitioner_id=principal.practitioner_id,
            action="read",
            client_ip=client_ip_of(request),
            details={"resource": "problem-list", "patient_id": pid},
        ),
    )
    conditions, total = service.get_patient_problem_list(pid, db, limit=limit, offset=offset)
    db.commit()
    response.headers["X-Total-Count"] = str(total)
    return [
        ProblemListItem(
            id=c.id,
            condition_id=c.condition_id,
            patient_id=c.patient_id,
            encounter_id=c.encounter_id,
            source_term=c.source_term,
            display=c.display,
            namaste_system=c.namaste_system,
            namaste_version=c.namaste_version,
            tm2_code=c.tm2_code,
            tm2_display=c.tm2_display,
            tm2_version=c.tm2_version,
            biomedicine_code=c.biomedicine_code,
            biomedicine_display=c.biomedicine_display,
            biomedicine_version=c.biomedicine_version,
            mapping_source=c.mapping_source,
            mapping_version=c.mapping_version,
            clinical_status=c.clinical_status,
            verification_status=c.verification_status,
            fhir_payload=c.fhir_payload,
        )
        for c in conditions
    ]
