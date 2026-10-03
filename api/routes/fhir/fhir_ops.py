"""
CodeSystem operations.

  GET|POST /fhir/CodeSystem/$lookup         details of one code
  GET|POST /fhir/CodeSystem/$validate-code  is this code (and display) valid in the CodeSystem?

Supported systems: the NAMASTE CodeSystem (full) and the ICD-11 TM2 fragment (membership only: WHO
titles are not loaded, so no display is ever returned for a TM2 code).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from api.services.fhir_params import params_to_dict, parameters, present
from api.services.terminology_view import (
    NAMASTE_SYSTEM_URI,
    TM2_SYSTEM_URI,
    dataset_version,
    genuine_tm2_codes,
    publishable_namaste,
    who_release,
)
from db.session import get_db

router = APIRouter(prefix="/fhir/CodeSystem", tags=["FHIR Terminology"])


def _bad(message: str, code: str = "invalid") -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": code, "message": message})


def _lookup(db: Session, system: Optional[str], code: Optional[str]) -> Dict[str, Any]:
    if not code:
        raise _bad("code is required", "code_required")
    system = system or NAMASTE_SYSTEM_URI
    if system == TM2_SYSTEM_URI:
        raise _bad("Lookup is not available for ICD-11 TM2: WHO titles are not loaded in this server.",
                   "lookup_unavailable")
    if system != NAMASTE_SYSTEM_URI:
        raise _bad(f"Unsupported system '{system}'.", "unsupported_system")

    concept = publishable_namaste(db).by_code(code)
    if concept is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "code_not_found", "message": f"Code '{code}' is not a published NAMASTE code."},
        )

    def prop(name: str, value: Optional[str]):
        if value is None:
            return None
        return {"name": "property", "part": [{"name": "code", "valueCode": name}, {"name": "value", "valueString": value}]}

    parts = present(name="NAMASTEAYUSHTerminology", version=dataset_version(), display=concept.display)
    for item in (
        prop("system_category", concept.system_category),
        prop("namaste_code", concept.namaste_code),
        prop("tm2_code", concept.tm2_code),
        prop("mapping_status", concept.mapping_status),
    ):
        if item:
            parts.append(item)
    return parameters(parts)


def _validate(db: Session, system: Optional[str], code: Optional[str], display: Optional[str]) -> Dict[str, Any]:
    if not code:
        raise _bad("code is required", "code_required")
    system = system or NAMASTE_SYSTEM_URI
    if system == TM2_SYSTEM_URI:
        known = code in set(genuine_tm2_codes(db))
        msg = None if known else f"Code '{code}' does not occur in the TM2 codes of the loaded data (fragment only)."
        return parameters(present(result=known, message=msg, version=who_release()))
    if system != NAMASTE_SYSTEM_URI:
        return parameters(present(result=False, message=f"Unsupported system '{system}'."))
    concept = publishable_namaste(db).by_code(code)
    if concept is None:
        return parameters(present(result=False, message=f"Code '{code}' is not a published NAMASTE code."))
    if display and " ".join(display.split()).lower() != concept.display.lower():
        return parameters(present(result=False, display=concept.display,
                                  message=f"Display '{display}' does not match the code."))
    return parameters(present(result=True, display=concept.display, version=dataset_version()))


@router.get("/$lookup", summary="CodeSystem $lookup")
def lookup_get(
    system: Optional[str] = Query(None), code: Optional[str] = Query(None), db: Session = Depends(get_db)
):
    return _lookup(db, system, code)


@router.post("/$lookup", summary="CodeSystem $lookup (Parameters body)")
async def lookup_post(request: Request, db: Session = Depends(get_db)):
    p = params_to_dict(await request.json())
    coding = p.get("coding") if isinstance(p.get("coding"), dict) else {}
    return _lookup(db, p.get("system") or coding.get("system"), p.get("code") or coding.get("code"))


@router.get("/$validate-code", summary="CodeSystem $validate-code")
def validate_get(
    url: Optional[str] = Query(None), system: Optional[str] = Query(None), code: Optional[str] = Query(None),
    display: Optional[str] = Query(None), db: Session = Depends(get_db),
):
    return _validate(db, url or system, code, display)


@router.post("/$validate-code", summary="CodeSystem $validate-code (Parameters body)")
async def validate_post(request: Request, db: Session = Depends(get_db)):
    p = params_to_dict(await request.json())
    coding = p.get("coding") if isinstance(p.get("coding"), dict) else {}
    return _validate(
        db, p.get("url") or p.get("system") or coding.get("system"), p.get("code") or coding.get("code"),
        p.get("display") or coding.get("display"),
    )
