"""
FHIR R4 ConceptMap read endpoints.

  GET /fhir/ConceptMap                          search bundle
  GET /fhir/ConceptMap/namaste-to-icd11-tm2     NAMASTE -> ICD-11 TM2
  GET /fhir/ConceptMap/icd11-tm2-to-namaste     ICD-11 TM2 -> NAMASTE (reverse)

Only concepts that carry a genuine ICD-11 TM2 code appear (about 11% of the data: the rest have only
their own NAMASTE code and are unmapped, which is not listed element by element). Built in a single
pass over the data: there is no per-concept query.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.services.terminology_view import (
    BASE_URI,
    NAMASTE_NOTICE,
    NAMASTE_SYSTEM_URI,
    TM2_SYSTEM_URI,
    WHO_COPYRIGHT,
    dataset_version,
    publishable_namaste,
    publisher,
    terminology_status,
    utc_now,
)
from db.session import get_db

logger = logging.getLogger("ayush_emr.api.fhir.conceptmap")

router = APIRouter(prefix="/fhir/ConceptMap", tags=["FHIR Terminology"])

CM_BASE_URI = f"{BASE_URI}/ConceptMap"
FORWARD_ID = "namaste-to-icd11-tm2"
REVERSE_ID = "icd11-tm2-to-namaste"

# MappingRelationship -> FHIR R4 concept-map-equivalence
_FHIR_EQUIVALENCE = {
    "exact": "equal",
    "equivalent": "equivalent",
    "broader": "wider",
    "narrower": "narrower",
    "related": "relatedto",
    "not-mapped": "unmatched",
    "not-applicable": "unmatched",
}


def fhir_equivalence(relationship: Optional[str]) -> str:
    return _FHIR_EQUIVALENCE.get(relationship or "", "relatedto")


def _header(cm_id: str, name: str, title: str, source: str, target: str, description: str) -> Dict[str, Any]:
    return {
        "resourceType": "ConceptMap",
        "id": cm_id,
        "url": f"{CM_BASE_URI}/{cm_id}",
        "version": dataset_version(),
        "name": name,
        "title": title,
        "status": terminology_status(),
        "experimental": False,
        "date": utc_now(),
        "publisher": publisher(),
        "description": description,
        "copyright": WHO_COPYRIGHT,
        "sourceUri": source,
        "targetUri": target,
    }


def _mapped_pairs(db: Session):
    """(concept, tm2_code, equivalence) for every published concept that has a genuine TM2 code."""
    for c in publishable_namaste(db).items:
        if c.tm2_code and c.mapping_status != "rejected":
            yield c, c.tm2_code, fhir_equivalence(c.mapping_relationship)


def _build_forward(db: Session) -> Dict[str, Any]:
    elements: List[Dict[str, Any]] = [
        {
            "code": c.code,
            "display": c.display,
            "target": [{"code": tm2, "equivalence": equivalence}],
        }
        for c, tm2, equivalence in _mapped_pairs(db)
    ]
    cm = _header(
        FORWARD_ID, "NAMASTEToICD11TM2Map", "NAMASTE to ICD-11 TM2",
        NAMASTE_SYSTEM_URI, TM2_SYSTEM_URI,
        "Maps NAMASTE concepts that carry an ICD-11 TM2 code to that code. Concepts without one are "
        "unmapped and are not listed. " + NAMASTE_NOTICE,
    )
    cm["group"] = [{"source": NAMASTE_SYSTEM_URI, "target": TM2_SYSTEM_URI, "element": elements}] if elements else []
    return cm


def _build_reverse(db: Session) -> Dict[str, Any]:
    by_tm2: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for c, tm2, equivalence in _mapped_pairs(db):
        by_tm2[tm2].append({"code": c.code, "equivalence": equivalence})
    elements = [{"code": tm2, "target": targets} for tm2, targets in sorted(by_tm2.items())]
    cm = _header(
        REVERSE_ID, "ICD11TM2ToNAMASTEMap", "ICD-11 TM2 to NAMASTE (reverse)",
        TM2_SYSTEM_URI, NAMASTE_SYSTEM_URI,
        "Reverse of the NAMASTE to ICD-11 TM2 map: one TM2 code can correspond to several NAMASTE "
        "concepts. Only TM2 codes present in the data are listed.",
    )
    cm["group"] = [{"source": TM2_SYSTEM_URI, "target": NAMASTE_SYSTEM_URI, "element": elements}] if elements else []
    return cm


@router.get("", summary="List available FHIR ConceptMaps")
def list_conceptmaps(db: Session = Depends(get_db)):
    entries = []
    for cm in (_build_forward(db), _build_reverse(db)):
        summary = {k: v for k, v in cm.items() if k != "group"}
        entries.append({"fullUrl": cm["url"], "resource": summary})
    return {"resourceType": "Bundle", "type": "searchset", "total": len(entries), "entry": entries}


@router.get(f"/{FORWARD_ID}", summary="NAMASTE to ICD-11 TM2 ConceptMap")
def get_namaste_to_tm2_map(db: Session = Depends(get_db)):
    return _build_forward(db)


@router.get(f"/{REVERSE_ID}", summary="ICD-11 TM2 to NAMASTE ConceptMap (reverse)")
def get_tm2_to_namaste_map(db: Session = Depends(get_db)):
    return _build_reverse(db)
