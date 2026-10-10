"""
Single FHIR Bundle ingestion pipeline shared by POST /Bundle and POST /fhir/Bundle.

Steps (all before the one commit; any failure rolls everything back):
  1. structural FHIR validation
  2. consent check (when REQUIRE_CONSENT_FOR_WRITES is enabled)
  3. ICD-11 rule validation of EVERY coding of every Condition
  4. NHCX claim-readiness evaluation
  5. optional correction logging
  6. persist the Bundle and its Conditions
  7. audit entry (same transaction; if it cannot be recorded the whole write is refused)
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.correction_logger import CorrectionLogger, CorrectionPayload
from api.services.access import require_patient_write_access
from api.services.consent import require_consent_if_enabled
from api.validators.icd11_rule_validator import ICD11RuleValidator, ValidationResult
from api.validators.nhcx_claim_checker import ClaimCheckResult, CodingInput, NHCXClaimChecker
from db.models import ClinicalCondition
from db.models import FHIRBundle as FHIRBundleModel
from fhir_tools.condition import BIO_SYSTEM, NAMASTE_SYSTEM, TM2_SYSTEM
from fhir_tools.validation import BundleValidationResult, validate_bundle
from security.audit_logger import AuditEvent, AuditLogger
from security.auth import Principal
from security.deps import audit_or_refuse


@dataclass
class CorrectionInput:
    input_symptoms: str
    suggested_code: Optional[str]
    corrected_code: str
    session_id: Optional[str] = None


@dataclass
class IngestResult:
    bundle_id: str
    entry_count: int
    condition_count: int
    validation: BundleValidationResult
    icd: ValidationResult
    claim: ClaimCheckResult
    correction_logged: bool = False
    patient_ids: List[str] = field(default_factory=list)
    audit_id: Optional[str] = None


def _outcome_detail(error: str, message: str, **extra: Any) -> Dict[str, Any]:
    """Detail usable by both route families: a FHIR OperationOutcome plus machine-readable fields."""
    return {
        "resourceType": "OperationOutcome",
        "issue": [{"severity": "error", "code": "invalid", "diagnostics": message}],
        "error": error,
        "message": message,
        **extra,
    }


def _status_code(codeable: Optional[Dict[str, Any]]) -> str:
    """Use the status the sender supplied; never assume 'active'/'confirmed'."""
    codings = (codeable or {}).get("coding") or []
    return (codings[0].get("code") if codings else None) or "unknown"


def _patient_of(cond: Dict[str, Any], bundle_patient: Optional[str]) -> str:
    if bundle_patient:
        return bundle_patient
    ref = (cond.get("subject") or {}).get("reference", "")
    return ref.split("/")[-1] if ref else "unknown"


def ingest_bundle(
    *,
    bundle: Dict[str, Any],
    principal: Principal,
    client_ip: str,
    db: Session,
    icd11_validator: ICD11RuleValidator,
    nhcx_checker: NHCXClaimChecker,
    audit_logger: AuditLogger,
    correction_logger: Optional[CorrectionLogger] = None,
    correction: Optional[CorrectionInput] = None,
    require_condition: bool = False,
) -> IngestResult:
    # 1 ── structure
    validation = validate_bundle(bundle)
    if not validation.valid:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=validation.to_fhir_operation_outcome())

    entries = bundle.get("entry", [])
    patient_id: Optional[str] = None
    encounter_id: Optional[str] = None
    conditions: List[Dict[str, Any]] = []
    for entry in entries:
        res = entry.get("resource", {})
        rt = res.get("resourceType")
        if rt == "Patient":
            patient_id = patient_id or res.get("id")
        elif rt == "Encounter":
            encounter_id = encounter_id or res.get("id")
        elif rt == "Condition":
            conditions.append(res)

    all_codings = [c for cond in conditions for c in (cond.get("code") or {}).get("coding", [])]
    if require_condition and not all_codings:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=_outcome_detail("no_condition_coding", "Bundle must contain at least one Condition with a coding."),
        )

    bundle_id = bundle.get("id") or str(uuid.uuid4())
    if bundle.get("id") and db.query(FHIRBundleModel).filter(FHIRBundleModel.bundle_id == bundle_id).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_outcome_detail("bundle_already_ingested", f"A Bundle with id '{bundle_id}' was already ingested."),
        )

    # 2 ── consent
    patient_ids = sorted({_patient_of(c, patient_id) for c in conditions} | ({patient_id} if patient_id else set()))
    if principal.user_id:
        # Browser clinical ingestion is deliberately one patient per bundle. Validate every
        # resource, including observations/encounters, before retaining the raw bundle.
        referenced = set()
        for entry in entries:
            resource = entry.get("resource", {})
            kind = resource.get("resourceType")
            if kind not in {"Patient", "Condition", "Encounter", "Observation"} or resource.get("contained"):
                raise HTTPException(422, detail={"message": "Unsupported clinical resource in this patient bundle."})
            if kind == "Patient":
                referenced.add(resource.get("id"))
            else:
                reference = (resource.get("subject") or {}).get("reference", "")
                if not reference.startswith("Patient/") or reference.count("/") != 1:
                    raise HTTPException(422, detail={"message": "Every clinical resource must reference Patient/<id>."})
                referenced.add(reference.removeprefix("Patient/"))
        if not referenced or None in referenced or "" in referenced or len(referenced) != 1:
            raise HTTPException(422, detail={"message": "Submit one assigned patient per bundle using Patient/<id> references."})
        for pid in referenced:
            require_patient_write_access(db, principal, pid)
    for pid in patient_ids:
        require_consent_if_enabled(db, pid)

    # 3 ── ICD-11 rules over every coding
    icd = icd11_validator.evaluate_all(all_codings)
    if not icd.valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=_outcome_detail(
                "icd11_rule_violation", icd.message, rule_id=icd.rule_id, corrected_suggestion=icd.corrected_suggestion
            ),
        )

    # 4 ── NHCX
    claim = nhcx_checker.check(
        [CodingInput(system=c.get("system"), code=c.get("code"), display=c.get("display")) for c in all_codings]
    )

    # 5 ── correction (same transaction)
    correction_logged = False
    if correction and correction.corrected_code and correction_logger is not None:
        correction_logger.log_correction(
            db,
            CorrectionPayload(
                input_symptoms=correction.input_symptoms or "",
                suggested_code=correction.suggested_code,
                corrected_code=correction.corrected_code,
                practitioner_id=principal.practitioner_id or principal.sub,
                session_id=correction.session_id,
            ),
            commit=False,
        )
        correction_logged = True

    # 6 ── persist
    db.add(
        FHIRBundleModel(
            bundle_id=bundle_id, patient_id=patient_id, encounter_id=encounter_id,
            raw_payload=bundle, transformed_payload=None, status="processed",
        )
    )
    for cond in conditions:
        by_system = {c.get("system"): c for c in (cond.get("code") or {}).get("coding", [])}
        namaste, tm2, bio = by_system.get(NAMASTE_SYSTEM), by_system.get(TM2_SYSTEM), by_system.get(BIO_SYSTEM)
        first = ((cond.get("code") or {}).get("coding") or [{}])[0]
        source_term = (namaste or first).get("code") or "unknown"
        db.add(
            ClinicalCondition(
                condition_id=cond.get("id") or str(uuid.uuid4()),
                patient_id=_patient_of(cond, patient_id),
                encounter_id=encounter_id,
                bundle_id=bundle_id,
                source_term=source_term,
                display=(namaste or {}).get("display") or (cond.get("code") or {}).get("text") or source_term,
                namaste_system=NAMASTE_SYSTEM,
                namaste_version=(namaste or {}).get("version"),
                tm2_code=(tm2 or {}).get("code"),
                tm2_display=(tm2 or {}).get("display"),
                tm2_version=(tm2 or {}).get("version"),
                biomedicine_code=(bio or {}).get("code"),
                biomedicine_display=(bio or {}).get("display"),
                biomedicine_version=(bio or {}).get("version"),
                clinical_status=_status_code(cond.get("clinicalStatus")),
                verification_status=_status_code(cond.get("verificationStatus")),
                onset_datetime=cond.get("onsetDateTime"),
                fhir_payload=cond,
                recorded_by=principal.sub,
            )
        )

    # 7 ── audit, then the single commit (ids and counts only: no patient content)
    audit_row = audit_or_refuse(
        audit_logger, db,
        AuditEvent(
            event_type="FHIR_BUNDLE_INGEST",
            actor_id=principal.sub,
            practitioner_id=principal.practitioner_id,
            action="write",
            client_ip=client_ip,
            details={
                "bundle_id": bundle_id,
                "entry_count": len(entries),
                "condition_count": len(conditions),
                "claim_ready": claim.claimReadiness,
                "correction_logged": correction_logged,
            },
        ),
    )
    db.commit()

    return IngestResult(
        bundle_id=bundle_id, entry_count=len(entries), condition_count=len(conditions),
        validation=validation, icd=icd, claim=claim, correction_logged=correction_logged, patient_ids=patient_ids,
        audit_id=audit_row.id,
    )
