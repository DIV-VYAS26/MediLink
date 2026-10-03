"""
FHIR ValueSet endpoints for the NAMASTE ValueSet.

  GET  /fhir/ValueSet                          search bundle
  GET  /fhir/ValueSet/namaste-ayush            the ValueSet definition
  GET  /fhir/ValueSet/$expand                  standard $expand (url, filter, count, offset)
  GET  /fhir/$expand                           convenience alias taking q / limit / exact
  GET|POST /fhir/ValueSet/$validate-code       is this code in the ValueSet?

Entries come from the published concept set (see api/services/terminology_view.py) and carry the
mapping details as extensions with proper urls. Unknown values are omitted, never filled with
placeholders.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from api.services.fhir_params import params_to_dict, parameters, present
from api.services.terminology_view import (
    BASE_URI,
    NAMASTE_NOTICE,
    NAMASTE_SYSTEM_URI,
    PubConcept,
    dataset_version,
    publishable_namaste,
    publisher,
    terminology_status,
    utc_now,
)
from db.session import get_db

router = APIRouter(prefix="/fhir", tags=["FHIR Terminology"])

VS_ID = "namaste-ayush"
VS_URL = f"{BASE_URI}/ValueSet/{VS_ID}"
EXT = f"{BASE_URI}/StructureDefinition"
MAX_COUNT = 200


def _valueset(expansion: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    vs: Dict[str, Any] = {
        "resourceType": "ValueSet",
        "id": VS_ID,
        "url": VS_URL,
        "version": dataset_version(),
        "name": "NAMASTEAYUSHValueSet",
        "title": "NAMASTE AYUSH concepts",
        "status": terminology_status(),
        "experimental": False,
        "date": utc_now(),
        "publisher": publisher(),
        "description": "All published concepts of the NAMASTE CodeSystem. " + NAMASTE_NOTICE,
        "compose": {"include": [{"system": NAMASTE_SYSTEM_URI}]},
    }
    if expansion is not None:
        vs["expansion"] = expansion
    return vs


def _contains(c: PubConcept) -> Dict[str, Any]:
    ext: List[Dict[str, Any]] = [
        {"url": f"{EXT}/system-category", "valueString": c.system_category},
        {"url": f"{EXT}/mapping-status", "valueString": c.mapping_status},
    ]
    if c.namaste_code:
        ext.append({"url": f"{EXT}/namaste-code", "valueString": c.namaste_code})
    if c.tm2_code:
        ext.append({"url": f"{EXT}/tm2-code", "valueString": c.tm2_code})
    return {"system": NAMASTE_SYSTEM_URI, "code": c.code, "display": c.display, "extension": ext}


def run_expand(
    db: Session, *, filter_text: Optional[str], system: Optional[str], exact: bool, count: int, offset: int
) -> Dict[str, Any]:
    pub = publishable_namaste(db, system)
    items = pub.items
    if filter_text:
        if exact:
            items = [c for c in items if c.code.lower() == filter_text.lower()]
        else:
            items = pub.search(filter_text)
    page = items[offset: offset + count]
    parameter: List[Dict[str, Any]] = [
        {"name": "count", "valueInteger": count},
        {"name": "offset", "valueInteger": offset},
    ]
    if filter_text:
        parameter.append({"name": "filter", "valueString": filter_text})
    if system:
        parameter.append({"name": "system", "valueString": system})
    return {
        "timestamp": utc_now(),
        "total": len(items),
        "offset": offset,
        "parameter": parameter,
        "contains": [_contains(c) for c in page],
    }


def _require_known_valueset(url: Optional[str]) -> None:
    if url is not None and url != VS_URL:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "unknown_valueset", "message": f"Unknown ValueSet '{url}'. Known: {VS_URL}"},
        )


# ── routes (literal paths before any parameterised one) ─────────────────────

@router.get("/ValueSet/$expand", summary="ValueSet $expand")
def valueset_expand(
    url: Optional[str] = Query(None, description="Canonical URL of the ValueSet"),
    filter: Optional[str] = Query(None, description="Text filter"),  # noqa: A002 - FHIR parameter name
    count: int = Query(20, ge=1, le=MAX_COUNT),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    _require_known_valueset(url)
    return _valueset(run_expand(db, filter_text=filter, system=None, exact=False, count=count, offset=offset))


@router.get("/$expand", summary="Convenience search over the NAMASTE ValueSet")
def fhir_expand(
    q: str = Query(..., min_length=1, description="Search text (code, term or English display)"),
    system: Optional[str] = Query(None, description="Only one tradition: Ayurveda, Siddha or Unani"),
    exact: bool = Query(False, description="Exact code match only"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return _valueset(run_expand(db, filter_text=q, system=system, exact=exact, count=limit, offset=0))


def _validate_code(db: Session, system: Optional[str], code: Optional[str], display: Optional[str]) -> Dict[str, Any]:
    if not code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "code_required", "message": "code is required"}
        )
    if system not in (None, NAMASTE_SYSTEM_URI):
        return parameters(present(result=False, message=f"System '{system}' is not part of this ValueSet."))
    concept = publishable_namaste(db).by_code(code)
    if concept is None:
        return parameters(present(result=False, message=f"Code '{code}' is not a published code of this ValueSet."))
    if display and " ".join(display.split()).lower() != concept.display.lower():
        return parameters(
            present(result=False, display=concept.display, message=f"Display '{display}' does not match the code.")
        )
    return parameters(present(result=True, display=concept.display))


@router.get("/ValueSet/$validate-code", summary="ValueSet $validate-code")
def valueset_validate_get(
    url: Optional[str] = Query(None),
    code: Optional[str] = Query(None),
    system: Optional[str] = Query(None),
    display: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    _require_known_valueset(url)
    return _validate_code(db, system, code, display)


@router.post("/ValueSet/$validate-code", summary="ValueSet $validate-code (Parameters body)")
async def valueset_validate_post(request: Request, db: Session = Depends(get_db)):
    p = params_to_dict(await request.json())
    _require_known_valueset(p.get("url"))
    coding = p.get("coding") if isinstance(p.get("coding"), dict) else {}
    return _validate_code(
        db, p.get("system") or coding.get("system"), p.get("code") or coding.get("code"),
        p.get("display") or coding.get("display"),
    )


@router.get("/ValueSet", summary="List available ValueSets")
def list_valuesets():
    vs = _valueset()
    return {
        "resourceType": "Bundle", "type": "searchset", "total": 1,
        "entry": [{"fullUrl": VS_URL, "resource": vs}],
    }


@router.get(f"/ValueSet/{VS_ID}", summary="NAMASTE ValueSet definition")
def get_valueset():
    return _valueset()
