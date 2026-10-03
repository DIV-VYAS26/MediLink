"""
POST /Bundle: authenticated FHIR R4 Bundle ingestion with optional practitioner-correction metadata.

All processing is done by the shared pipeline in api/services/bundle_ingest.py (the same one used by
POST /fhir/Bundle); this module only adapts the request and response shapes.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.correction_logger import CorrectionLogger, get_correction_logger
from api.models.fhir_models import FHIRBundle
from api.models.response_models import BundlePostResponse, ClaimCheck, ValidationDetail
from api.services.bundle_ingest import CorrectionInput, ingest_bundle
from api.validators.icd11_rule_validator import ICD11RuleValidator, get_icd11_validator
from api.validators.nhcx_claim_checker import NHCXClaimChecker, get_nhcx_checker
from db.session import get_db
from security.audit_logger import AuditLogger, get_audit_logger
from security.auth import Principal
from security.deps import client_ip_of, require_permission

router = APIRouter(tags=["FHIR"])


class BundlePostRequest(BaseModel):
    """Wraps the FHIR Bundle payload with optional correction metadata."""
    bundle: FHIRBundle
    # Optional: if a practitioner corrects an AI-suggested code
    input_symptoms: Optional[str] = None
    suggested_code: Optional[str] = None
    corrected_code: Optional[str] = None
    session_id: Optional[str] = None


@router.post("/Bundle", response_model=BundlePostResponse, status_code=status.HTTP_201_CREATED)
def post_bundle(
    payload: BundlePostRequest,
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Condition", "write")),
    icd11_validator: ICD11RuleValidator = Depends(get_icd11_validator),
    nhcx_checker: NHCXClaimChecker = Depends(get_nhcx_checker),
    correction_logger: CorrectionLogger = Depends(get_correction_logger),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Ingest a FHIR R4 Bundle. Requires an API key whose role may write clinical data."""
    result = ingest_bundle(
        bundle=payload.bundle.model_dump(exclude_none=True),
        principal=principal,
        client_ip=client_ip_of(request),
        db=db,
        icd11_validator=icd11_validator,
        nhcx_checker=nhcx_checker,
        audit_logger=audit_logger,
        correction_logger=correction_logger,
        correction=(
            CorrectionInput(
                input_symptoms=payload.input_symptoms or "",
                suggested_code=payload.suggested_code,
                corrected_code=payload.corrected_code,
                session_id=payload.session_id,
            )
            if payload.corrected_code
            else None
        ),
        require_condition=True,
    )
    return BundlePostResponse(
        bundle_id=result.bundle_id,
        status="processed",
        validation=ValidationDetail(
            valid=result.icd.valid,
            rule_id=result.icd.rule_id,
            message=result.icd.message,
            corrected_suggestion=result.icd.corrected_suggestion,
        ),
        claimReadiness=ClaimCheck(
            claimReadiness=result.claim.claimReadiness,
            claimReadinessScore=result.claim.claimReadinessScore,
            failureReason=result.claim.failureReason,
            suggestedFix=result.claim.suggestedFix,
        ),
        correction_logged=result.correction_logged,
        audit_id=result.audit_id,
    )
