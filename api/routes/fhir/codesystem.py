"""
FHIR R4 CodeSystem read endpoints.

  GET /fhir/CodeSystem                  search bundle of the available CodeSystems
  GET /fhir/CodeSystem/namaste-ayush    NAMASTE AYUSH CodeSystem (see terminology_view for what is listed)
  GET /fhir/CodeSystem/icd11-tm2        ICD-11 TM2 fragment: only TM2 codes that occur in the data

Everything is built from the database. Nothing is invented: unknown displays and versions are left
out instead of being filled with placeholder text.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api.services.terminology_view import (
    BASE_URI,
    NAMASTE_NOTICE,
    NAMASTE_SYSTEM_URI,
    TM2_SYSTEM_URI,
    WHO_COPYRIGHT,
    dataset_version,
    genuine_tm2_codes,
    publishable_namaste,
    publisher,
    terminology_status,
    utc_now,
    who_release,
)
from db.session import get_db

logger = logging.getLogger("ayush_emr.api.fhir.codesystem")

router = APIRouter(prefix="/fhir/CodeSystem", tags=["FHIR Terminology"])

NAMASTE_CS_ID = "namaste-ayush"
TM2_CS_ID = "icd11-tm2"

NAMASTE_PROPERTIES = [
    {"code": "system_category", "type": "string", "description": "Tradition: Ayurveda, Siddha or Unani"},
    {"code": "namaste_code", "type": "string", "description": "The concept's own NAMASTE hierarchical code"},
    {"code": "tm2_code", "type": "string", "description": "ICD-11 TM2 code, only where the source supplies one"},
    {"code": "mapping_status", "type": "string", "description": "verified | candidate | unmapped | rejected"},
]


def _build_namaste_codesystem(db: Session, system_filter: Optional[str] = None) -> Dict[str, Any]:
    pub = publishable_namaste(db, system_filter)
    concepts: List[Dict[str, Any]] = []
    for c in pub.items:
        concept: Dict[str, Any] = {"code": c.code, "display": c.display}
        if c.definition:
            concept["definition"] = c.definition
        props: List[Dict[str, Any]] = [{"code": "system_category", "valueString": c.system_category}]
        if c.namaste_code:
            props.append({"code": "namaste_code", "valueString": c.namaste_code})
        if c.tm2_code:
            props.append({"code": "tm2_code", "valueString": c.tm2_code})
        props.append({"code": "mapping_status", "valueString": c.mapping_status})
        concept["property"] = props
        concepts.append(concept)

    resource: Dict[str, Any] = {
        "resourceType": "CodeSystem",
        "id": NAMASTE_CS_ID,
        "url": NAMASTE_SYSTEM_URI,
        "version": dataset_version(),
        "name": "NAMASTEAYUSHTerminology",
        "title": "NAMASTE AYUSH Terminology",
        "status": terminology_status(),
        "experimental": False,
        "date": utc_now(),
        "publisher": publisher(),
        "description": (
            "Traditional-medicine terminology for Ayurveda, Siddha and Unani. "
            + NAMASTE_NOTICE + pub.stats.note()
        ),
        "caseSensitive": True,
        "content": "complete" if pub.stats.complete else "fragment",
        "count": len(concepts),
        "property": NAMASTE_PROPERTIES,
        "concept": concepts,
    }
    if system_filter:  # a single-tradition view is by definition not the whole system
        resource["content"] = "fragment"
    return resource


def _build_tm2_codesystem(db: Session) -> Dict[str, Any]:
    concepts = [{"code": code} for code in genuine_tm2_codes(db)]  # no display: WHO titles are not loaded
    resource: Dict[str, Any] = {
        "resourceType": "CodeSystem",
        "id": TM2_CS_ID,
        "url": TM2_SYSTEM_URI,
        "name": "ICD11TM2Fragment",
        "title": "ICD-11 Traditional Medicine Module 2: codes referenced by the NAMASTE mapping (fragment)",
        "status": terminology_status(),
        "experimental": False,
        "date": utc_now(),
        "publisher": publisher(),
        "description": (
            "Only the ICD-11 TM2 codes that occur in the NAMASTE mapping data. This is NOT the WHO "
            "CodeSystem: titles are not included and the full code list is not reproduced."
        ),
        "copyright": WHO_COPYRIGHT,
        "caseSensitive": True,
        "content": "fragment",
        "count": len(concepts),
        "concept": concepts,
    }
    if who_release():
        resource["version"] = who_release()
    return resource


@router.get("", summary="List available FHIR CodeSystems")
def list_codesystems(db: Session = Depends(get_db)):
    namaste = _build_namaste_codesystem(db)
    tm2 = _build_tm2_codesystem(db)
    entries = []
    for cs in (namaste, tm2):
        summary = {k: v for k, v in cs.items() if k not in ("concept", "property")}
        entries.append({"fullUrl": f"{BASE_URI}/CodeSystem/{cs['id']}", "resource": summary})
    return {"resourceType": "Bundle", "type": "searchset", "total": len(entries), "entry": entries}


@router.get("/namaste-ayush", summary="NAMASTE AYUSH CodeSystem")
def get_namaste_codesystem(
    system: Optional[str] = Query(None, description="Only one tradition: Ayurveda, Siddha or Unani"),
    db: Session = Depends(get_db),
):
    return _build_namaste_codesystem(db, system_filter=system)


@router.get("/icd11-tm2", summary="ICD-11 TM2 CodeSystem fragment")
def get_tm2_codesystem(db: Session = Depends(get_db)):
    return _build_tm2_codesystem(db)
