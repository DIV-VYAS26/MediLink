"""
Metadata endpoints.

  GET /metadata               FHIR CapabilityStatement (public, as FHIR requires)
  GET /terminology/versions   what is loaded and which versions are KNOWN (protected)

Versions are reported only when known. The dataset version is the owner-supplied release id or a
hash of the loaded file; WHO release versions are reported only if configured. Nothing is guessed.
"""
from __future__ import annotations

import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.config import get_settings
from api.services.terminology_view import (
    BASE_URI,
    NAMASTE_SYSTEM_URI,
    TM2_SYSTEM_URI,
    dataset_version,
    genuine_tm2_codes,
    publishable_namaste,
    publisher,
    terminology_status,
    who_release,
)
from db.models import TerminologyConcept
from db.session import get_db
from security.deps import require_permission

router = APIRouter(tags=["Metadata"])
settings = get_settings()

FHIR_SPEC_VERSION = "4.0.1"
EXT = f"{BASE_URI}/StructureDefinition"
_OPDEF = "http://hl7.org/fhir/OperationDefinition"


class TerminologySystemVersion(BaseModel):
    name: str
    system_uri: str
    version: Optional[str] = None
    concept_count: int = 0
    note: Optional[str] = None


class TerminologyVersionsResponse(BaseModel):
    fhir_version: str = Field(FHIR_SPEC_VERSION, description="FHIR specification version served")
    namaste_dataset_version: str = Field(description="Owner-supplied release id, or 'unversioned+<file hash>'")
    who_icd11_release: Optional[str] = Field(None, description="WHO ICD-11 release, only if configured")
    data_loaded_at: Optional[str] = Field(None, description="When the newest concept row was loaded")
    systems: List[TerminologySystemVersion] = Field(default_factory=list)


def _version_data(db: Session) -> TerminologyVersionsResponse:
    pub = publishable_namaste(db)
    loaded = db.query(func.max(TerminologyConcept.created_at)).scalar()
    return TerminologyVersionsResponse(
        namaste_dataset_version=dataset_version(),
        who_icd11_release=who_release(),
        data_loaded_at=loaded.isoformat() if loaded else None,
        systems=[
            TerminologySystemVersion(
                name="NAMASTE AYUSH terminology", system_uri=NAMASTE_SYSTEM_URI, version=dataset_version(),
                concept_count=pub.stats.published,
                note=(
                    None if pub.stats.complete else
                    f"{pub.stats.excluded_ambiguous_rows} concepts with non-unique codes and "
                    f"{pub.stats.excluded_invalid_code} without a usable code are not published."
                ),
            ),
            TerminologySystemVersion(
                name="ICD-11 TM2 (codes referenced by the mapping)", system_uri=TM2_SYSTEM_URI,
                version=who_release(), concept_count=len(genuine_tm2_codes(db)),
                note="Fragment: only TM2 codes that occur in the data.",
            ),
        ],
    )


@router.get(
    "/terminology/versions",
    response_model=TerminologyVersionsResponse,
    summary="Report loaded terminology and the versions that are known",
    dependencies=[Depends(require_permission("Terminology", "read"))],
)
def get_terminology_versions(db: Session = Depends(get_db)):
    return _version_data(db)


def _resource(type_: str, interactions: List[str], operations: List[str]) -> dict:
    entry: dict = {"type": type_, "interaction": [{"code": c} for c in interactions]}
    if operations:
        entry["operation"] = [{"name": n, "definition": f"{_OPDEF}/{d}"} for n, d in operations]
    return entry


@router.get("/metadata", summary="FHIR CapabilityStatement")
def get_metadata(db: Session = Depends(get_db)):
    """Public. Describes what this server supports; does not expose patient or credential data."""
    return {
        "resourceType": "CapabilityStatement",
        "status": terminology_status(),
        "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "publisher": publisher(),
        "kind": "instance",
        "software": {"name": settings.APP_NAME, "version": settings.VERSION},
        "implementation": {"description": "AYUSH EMR terminology service (NAMASTE and ICD-11 TM2)"},
        "fhirVersion": FHIR_SPEC_VERSION,
        "format": ["json"],
        "extension": [{
            "url": f"{EXT}/terminology-versions",
            "extension": [
                {"url": "namaste-dataset-version", "valueString": dataset_version()},
                *([{"url": "who-icd11-release", "valueString": who_release()}] if who_release() else []),
            ],
        }],
        "rest": [{
            "mode": "server",
            "security": {
                "cors": False,
                "service": [{"text": "API key (Authorization: Bearer <key> or X-API-Key)"}],
                "description": (
                    "All endpoints except /health and /metadata require an API key. Roles limit what a "
                    "key may do; clinical reads are restricted to the patients the caller may access."
                ),
            },
            "resource": [
                _resource("CodeSystem", ["read", "search-type"],
                          [("lookup", "CodeSystem-lookup"), ("validate-code", "CodeSystem-validate-code")]),
                _resource("ConceptMap", ["read", "search-type"], [("translate", "ConceptMap-translate")]),
                _resource("ValueSet", ["read", "search-type"],
                          [("expand", "ValueSet-expand"), ("validate-code", "ValueSet-validate-code")]),
                _resource("Condition", ["create"], []),
                _resource("Bundle", ["create"], []),
            ],
        }],
    }
