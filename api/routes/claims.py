"""
NHCX Claim Portal Backend API
=============================
Claim-readiness dashboard and re-validation.

  GET  /claims/dashboard    claim readiness for stored bundles (Claim/read; paginated)
  POST /claims/revalidate   re-check a corrected set of codings (Claim/validate)

Roles: admin, insurance_clerk, doctor. Insurance clerks and admins see all claims; a doctor sees
only claims for patients they may access. Readiness comes from the configured rule files
(development rules unless NHCX_RULES_PATH is set; see nhcx_payer_rules.json).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.config import get_settings
from api.services.access import accessible_patient_ids
from api.validators.icd11_rule_validator import ICD11RuleValidator, get_icd11_validator
from api.validators.nhcx_claim_checker import CodingInput, NHCXClaimChecker, get_nhcx_checker
from db.models import FHIRBundle
from db.session import get_db
from security.audit_logger import AuditEvent, AuditLogger, get_audit_logger
from security.auth import Principal
from security.deps import audit_or_refuse, client_ip_of, require_permission

logger = logging.getLogger("ayush_emr.api.routes.claims")

router = APIRouter(prefix="/claims", tags=["NHCX Claim Portal"])


class ClaimItem(BaseModel):
    claim_id: str
    bundle_id: str
    encounter_id: Optional[str]
    submitted_at: str
    status: str
    claimReadiness: bool
    claimReadinessScore: float
    validation_status: str
    failed_rule_id: Optional[str]
    failure_reason: Optional[str]
    suggested_fix: Optional[str]
    codings: List[Dict[str, Any]]
    is_demo: bool = False


class ClaimDashboardResponse(BaseModel):
    total_claims: int
    ready_claims: int
    pending_claims: int
    claims: List[ClaimItem]
    rule_source: str = "development"


class RevalidateClaimRequest(BaseModel):
    claim_id: str
    codings: List[Dict[str, Any]]  # List of { system, code, display }


class RevalidateClaimResponse(BaseModel):
    claim_id: str
    claimReadiness: bool
    claimReadinessScore: float
    validation_valid: bool
    failed_rule_id: Optional[str]
    message: str
    corrected_suggestion: Optional[str]
    suggested_fix: Optional[str]


def _coding_inputs(codings: List[Dict[str, Any]]) -> List[CodingInput]:
    return [CodingInput(system=c.get("system"), code=c.get("code"), display=c.get("display")) for c in codings]


@router.get("/dashboard", response_model=ClaimDashboardResponse)
def get_claim_dashboard(
    request: Request,
    response: Response,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("Claim", "read")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
    icd11_validator: ICD11RuleValidator = Depends(get_icd11_validator),
    nhcx_checker: NHCXClaimChecker = Depends(get_nhcx_checker),
):
    """Readiness of stored bundles, newest first."""
    query = db.query(FHIRBundle)
    if principal.role not in ("admin", "insurance_clerk"):
        visible = accessible_patient_ids(db, principal)
        if visible is not None:
            query = query.filter(FHIRBundle.patient_id.in_(visible or {""}))

    total = query.count()
    bundles = query.order_by(FHIRBundle.created_at.desc(), FHIRBundle.id).limit(limit).offset(offset).all()

    items: List[ClaimItem] = []
    rule_source = "development"
    for b in bundles:
        raw = b.raw_payload or {}
        codings: List[Dict[str, Any]] = []
        for entry in raw.get("entry", []):
            res = entry.get("resource", {})
            if res.get("resourceType") == "Condition" and res.get("code"):
                codings.extend(res["code"].get("coding", []))

        nhcx_res = nhcx_checker.check(_coding_inputs(codings))
        rule_source = nhcx_res.rule_source
        icd_res = icd11_validator.evaluate_all(codings)
        items.append(
            ClaimItem(
                claim_id=f"CLM-{b.id[:8]}",
                bundle_id=b.bundle_id,
                encounter_id=b.encounter_id,
                submitted_at=b.created_at.isoformat() if b.created_at else "",
                status=b.status,
                claimReadiness=nhcx_res.claimReadiness and icd_res.valid,
                claimReadinessScore=nhcx_res.claimReadinessScore,
                validation_status="PASSED" if icd_res.valid else "FAILED",
                failed_rule_id=None if icd_res.valid else icd_res.rule_id,
                failure_reason=(None if icd_res.valid else icd_res.message) or nhcx_res.failureReason,
                suggested_fix=nhcx_res.suggestedFix,
                codings=codings,
                is_demo=any(t.get("system") == "urn:medilink:data-provenance" and t.get("code") == "synthetic-presentation-v1"
                            for t in raw.get("meta", {}).get("tag", [])),
            )
        )

    if not items and total == 0 and get_settings().demo_data_enabled:
        items = [
            ClaimItem(
                claim_id="CLM-DEMO-1", bundle_id="bundle-demo-1", encounter_id="ENC-DEMO", submitted_at="",
                status="processed", claimReadiness=True, claimReadinessScore=1.0, validation_status="PASSED",
                failed_rule_id=None, failure_reason=None, suggested_fix=None, is_demo=True,
                codings=[{"system": "http://namaste.ayush.gov.in", "code": "demo", "display": "demo claim"}],
            )
        ]

    audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="PATIENT_DATA_READ", actor_id=principal.sub, practitioner_id=principal.practitioner_id,
            action="read", client_ip=client_ip_of(request),
            details={"resource": "claims-dashboard", "returned": len(items)},
        ),
    )
    db.commit()
    response.headers["X-Total-Count"] = str(total)
    ready = sum(1 for i in items if i.claimReadiness)
    return ClaimDashboardResponse(
        total_claims=len(items), ready_claims=ready, pending_claims=len(items) - ready, claims=items,
        rule_source=rule_source,
    )


@router.post("/revalidate", response_model=RevalidateClaimResponse)
def revalidate_claim(
    payload: RevalidateClaimRequest,
    principal: Principal = Depends(require_permission("Claim", "validate")),
    icd11_validator: ICD11RuleValidator = Depends(get_icd11_validator),
    nhcx_checker: NHCXClaimChecker = Depends(get_nhcx_checker),
):
    """Re-validate a corrected claim payload against the ICD-11 structure rules and NHCX rules."""
    nhcx_res = nhcx_checker.check(_coding_inputs(payload.codings))
    icd_res = icd11_validator.evaluate_all(payload.codings)
    return RevalidateClaimResponse(
        claim_id=payload.claim_id,
        claimReadiness=nhcx_res.claimReadiness and icd_res.valid,
        claimReadinessScore=nhcx_res.claimReadinessScore,
        validation_valid=icd_res.valid,
        failed_rule_id=icd_res.rule_id,
        message=icd_res.message,
        corrected_suggestion=icd_res.corrected_suggestion,
        suggested_fix=nhcx_res.suggestedFix,
    )
