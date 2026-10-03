"""
FHIR $translate.

  POST /fhir/ConceptMap/$translate   standard location
  POST /fhir/$translate              same operation (kept for existing callers)
  GET  /fhir/ConceptMap/$translate   query-string form

Input: a FHIR Parameters resource (code | coding, system, targetsystem, reverse) or the older plain
JSON {"code", "system", "target", "reverse"}.
Output: a FHIR Parameters resource with only the standard outputs: result, message, match[]
(equivalence, concept, source). Mapping status and relationship travel as extensions on each match.

Rules (unchanged): nothing is inferred. A NAMASTE concept maps to ICD-11 TM2 only when its source
data carries a TM2 code; most concepts carry only their own NAMASTE code and are reported as
unmapped. Biomedicine codes are returned only if the database holds one.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from api.routes.fhir.conceptmap import FORWARD_ID, REVERSE_ID, fhir_equivalence
from api.services.fhir_params import first_coding, params_to_dict, parameters, present
from api.services.terminology_view import (
    BASE_URI,
    BIOMEDICINE_SYSTEM_URI,
    NAMASTE_SYSTEM_URI,
    TM2_SYSTEM_URI,
    effective_mapping,
    publishable_namaste,
)
from db.lookup import resolve_concept
from db.session import get_db

logger = logging.getLogger("ayush_emr.api.fhir.translate")

router = APIRouter(prefix="/fhir", tags=["FHIR Terminology"])

SUPPORTED = {NAMASTE_SYSTEM_URI, TM2_SYSTEM_URI, BIOMEDICINE_SYSTEM_URI}
EXT = f"{BASE_URI}/StructureDefinition"


def _normalise_input(body: Dict[str, Any]) -> Dict[str, Any]:
    """Accept a Parameters resource or the legacy JSON shape."""
    if body.get("resourceType") == "Parameters":
        p = params_to_dict(body)
        coding = first_coding(p.get("coding")) or first_coding(p.get("codeableConcept")) or {}
        return {
            "code": p.get("code") or coding.get("code"),
            "system": p.get("system") or coding.get("system"),
            "target": p.get("targetsystem") or p.get("target"),
            "reverse": bool(p.get("reverse", False)),
        }
    return {
        "code": body.get("code"),
        "system": body.get("system"),
        "target": body.get("targetsystem") or body.get("target"),
        "reverse": bool(body.get("reverse", False)),
    }


def _no_match(message: str) -> Dict[str, Any]:
    return parameters(present(result=False, message=message))


def _match(concept_system: str, code: str, display: Optional[str], equivalence: str, source_map: str,
           status_text: str, relationship: str) -> Dict[str, Any]:
    coding: Dict[str, Any] = {"system": concept_system, "code": code}
    if display:
        coding["display"] = display
    return {
        "name": "match",
        "extension": [
            {"url": f"{EXT}/mapping-status", "valueString": status_text},
            {"url": f"{EXT}/mapping-relationship", "valueString": relationship},
        ],
        "part": [
            {"name": "equivalence", "valueCode": equivalence},
            {"name": "concept", "valueCoding": coding},
            {"name": "source", "valueUri": f"{BASE_URI}/ConceptMap/{source_map}"},
        ],
    }


def translate(db: Session, req: Dict[str, Any]) -> Dict[str, Any]:
    code = (req.get("code") or "").strip()
    if not code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "code_required", "message": "A code (or coding) is required."},
        )

    source = req.get("system")
    target = req.get("target")
    if req.get("reverse"):  # reverse=true: the supplied code is in the map's TARGET system
        source, target = target, source
    # Defaults: a bare code is a NAMASTE code going to TM2; a TM2 source goes to NAMASTE.
    source = source or (NAMASTE_SYSTEM_URI if target != NAMASTE_SYSTEM_URI else TM2_SYSTEM_URI)
    target = target or (NAMASTE_SYSTEM_URI if source == TM2_SYSTEM_URI else TM2_SYSTEM_URI)

    for label, uri in (("source", source), ("target", target)):
        if uri not in SUPPORTED:
            return _no_match(f"The {label} system '{uri}' is not supported. Supported: {', '.join(sorted(SUPPORTED))}.")
    if source == target:
        return _no_match("Source and target systems are the same; nothing to translate.")

    # ── NAMASTE source ─────────────────────────────────────────────────────
    if source == NAMASTE_SYSTEM_URI:
        res = resolve_concept(db, code)
        if res.ambiguous:
            return _no_match(
                f"'{code}' matches {len(res.candidates)} different NAMASTE concepts; no mapping was chosen. "
                "Supply a unique code."
            )
        if res.concept is None:
            return _no_match(f"Code '{code}' was not found in the NAMASTE data. Use $expand to search.")
        m = effective_mapping(res.concept)

        if target == BIOMEDICINE_SYSTEM_URI:
            if not res.concept.biomedicine_code:
                return _no_match("No authoritative ICD-11 biomedicine code is stored for this concept; none is inferred.")
            return parameters(present(result=True) + [_match(
                BIOMEDICINE_SYSTEM_URI, res.concept.biomedicine_code, res.concept.biomedicine_display, "equivalent",
                FORWARD_ID, "verified", "equivalent")])

        # target is TM2
        if not m.tm2_code:
            return _no_match(
                f"'{code}' has no ICD-11 TM2 mapping: the source data gives it only its own NAMASTE code "
                f"({res.concept.namaste_code or 'n/a'}). No mapping was invented."
            )
        return parameters(present(result=True) + [_match(
            TM2_SYSTEM_URI, m.tm2_code, None, fhir_equivalence(m.relationship), FORWARD_ID, m.status, m.relationship)])

    # ── TM2 source (reverse direction) ─────────────────────────────────────
    if source == TM2_SYSTEM_URI and target == NAMASTE_SYSTEM_URI:
        hits = [c for c in publishable_namaste(db).items if c.tm2_code == code]
        if not hits:
            return _no_match(f"TM2 code '{code}' does not map to any published NAMASTE concept.")
        return parameters(
            present(result=True)
            + [_match(NAMASTE_SYSTEM_URI, c.code, c.display, fhir_equivalence(c.mapping_relationship), REVERSE_ID,
                      c.mapping_status, c.mapping_relationship) for c in hits]
        )

    return _no_match(f"Translation from '{source}' to '{target}' is not available.")


@router.post("/ConceptMap/$translate", summary="ConceptMap $translate")
@router.post("/$translate", summary="$translate (alias)", include_in_schema=False)
async def translate_post(request: Request, db: Session = Depends(get_db)):
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "invalid_json", "message": "Body is not JSON."}
        ) from None
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "invalid_body", "message": "Expected an object."}
        )
    return translate(db, _normalise_input(body))


@router.get("/ConceptMap/$translate", summary="ConceptMap $translate (query string)")
def translate_get(
    code: str = Query(...),
    system: Optional[str] = Query(None),
    targetsystem: Optional[str] = Query(None),
    reverse: bool = Query(False),
    db: Session = Depends(get_db),
):
    return translate(db, {"code": code, "system": system, "target": targetsystem, "reverse": reverse})

