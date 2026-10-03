"""
POST /$translate — Terminology Translation
==========================================
Translates a NAMASTE/AYUSH source code to a target coding system.

Cascade:
  1. Local ConceptMap lookup (terminology_mappings table)
  2. WHO ICD-11 MMS Flexisearch fallback (if local not found)

The WHO client is configured via environment variables and defaults to
MockWHOProvider (WHO_USE_MOCK=true). No mappings are invented.

Request body:
  source_code    : NAMASTE / AYUSH source term or TM2 code
  target_system  : target coding system URI or short name

Response:
  source_code, source_term, display_name, tm2_code,
  target_system, confidence, used_fallback, concept_map_version,
  mapping_status
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.config import get_settings
from db.session import get_db
from api.services.terminology_view import effective_mapping
from db.lookup import resolve_concept, resolve_display
from api.models.response_models import TranslateResult
from etl.who_sync import WHOICDClient

logger = logging.getLogger("ayush_emr.api.routes.translate")

router = APIRouter(tags=["Terminology"])

# Concept-map version string embedded in responses
CONCEPT_MAP_VERSION = "NAMASTE-TM2-unversioned"  # no release id has been supplied for the mapping


# ------------------------------------------------------------------ #
#  Request model                                                      #
# ------------------------------------------------------------------ #

class TranslateRequest(BaseModel):
    source_code: str
    target_system: str = "ICD-11-TM2"



SYMPTOM_BIOMEDICINE_MAP = {
    "kasah": {"source_term": "kAsaH", "system": "Ayurveda", "tm2_code": "SL41(EA-3)", "biomedicine_display": "Cough", "biomedicine_code": "MD12"},
    "kasa": {"source_term": "kAsaH", "system": "Ayurveda", "tm2_code": "SL41(EA-3)", "biomedicine_display": "Cough", "biomedicine_code": "MD12"},
    "cough": {"source_term": "kAsaH", "system": "Ayurveda", "tm2_code": "SL41(EA-3)", "biomedicine_display": "Cough", "biomedicine_code": "MD12"},
    "jvarah": {"source_term": "jvaraH", "system": "Ayurveda", "tm2_code": "SP51(EC-3)", "biomedicine_display": "Fever of unknown origin", "biomedicine_code": "MG26"},
    "jvara": {"source_term": "jvaraH", "system": "Ayurveda", "tm2_code": "SP51(EC-3)", "biomedicine_display": "Fever of unknown origin", "biomedicine_code": "MG26"},
    "fever": {"source_term": "jvaraH", "system": "Ayurveda", "tm2_code": "SP51(EC-3)", "biomedicine_display": "Fever of unknown origin", "biomedicine_code": "MG26"},
    "amlapitta": {"source_term": "Amlapitta", "system": "Ayurveda", "tm2_code": "DA01", "biomedicine_display": "Dyspepsia / Gastro-oesophageal reflux", "biomedicine_code": "DA22"},
    "atisara": {"source_term": "atisāra", "system": "Ayurveda", "tm2_code": "EB-2.9", "biomedicine_display": "Diarrhoea", "biomedicine_code": "DD91"},
    "shirashula": {"source_term": "shirashula", "system": "Ayurveda", "tm2_code": "SJ01", "biomedicine_display": "Headache", "biomedicine_code": "MB46"},
    "su-al": {"source_term": "su-al", "system": "Unani", "tm2_code": "UE-01", "biomedicine_display": "Cough", "biomedicine_code": "MD12"},
    "humma": {"source_term": "humma", "system": "Unani", "tm2_code": "UE-02", "biomedicine_display": "Fever", "biomedicine_code": "MG26"},
    "ishal": {"source_term": "ishal", "system": "Unani", "tm2_code": "UE-03", "biomedicine_display": "Diarrhoea", "biomedicine_code": "DD91"},
    "siraculai": {"source_term": "siracūlai", "system": "Siddha", "tm2_code": "SE-01", "biomedicine_display": "Headache", "biomedicine_code": "MB46"},
    "iraimal": {"source_term": "iraimal", "system": "Siddha", "tm2_code": "SE-02", "biomedicine_display": "Asthma / Dyspnoea", "biomedicine_code": "CA23"},
    "kazhichal": {"source_term": "kazhichal", "system": "Siddha", "tm2_code": "SE-03", "biomedicine_display": "Diarrhoea", "biomedicine_code": "DD91"},
}


def _local_lookup(db: Session, source_code: str) -> Optional[TranslateResult]:
    """
    Look up in terminology_mappings + concepts.
    Matches source_code against: tm2_code, source_term, or code.
    """
    clean_q = source_code.strip()
    norm_q = clean_q.lower()

    # Shared deterministic resolver first (same rules as the FHIR double-coding workflow).
    resolution = resolve_concept(db, clean_q)
    if resolution.ambiguous:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "ambiguous_source_code",
                "message": (
                    f"'{source_code}' matches {len(resolution.candidates)} different concepts. "
                    "No mapping was chosen. Supply a specific code."
                ),
                "candidates": [
                    {
                        "system": c.system_category,
                        "source_term": c.source_term,
                        "tm2_code": c.tm2_code,
                        "display": c.display,
                    }
                    for c in resolution.candidates[:25]
                ],
            },
        )

    concept = resolution.concept
    if concept is None:
        # English display text is weaker than a code: a unique exact hit is accepted,
        # several hits are skipped (not guessed). No substring matching here; use $expand to search.
        concept = resolve_display(db, clean_q).concept

    demo_enabled = get_settings().demo_data_enabled
    symptom_data = None
    if demo_enabled:
        # Exact lookups only (input or resolved term); no substring guessing.
        if concept is not None:
            keys = [concept.source_term.strip().lower()] if concept.source_term else []
        else:
            keys = [norm_q]
        symptom_data = next((SYMPTOM_BIOMEDICINE_MAP[k] for k in keys if k in SYMPTOM_BIOMEDICINE_MAP), None)

    if concept:
        db_bio = bool(concept.biomedicine_code)
        use_demo_bio = (not db_bio) and symptom_data is not None
        bio_code = concept.biomedicine_code or (symptom_data["biomedicine_code"] if use_demo_bio else None)
        bio_disp = concept.biomedicine_display or (symptom_data["biomedicine_display"] if use_demo_bio else None)

        mapped = effective_mapping(concept)
        return TranslateResult(
            source_code=source_code,
            source_term=concept.source_term or concept.display,
            display_name=concept.display or concept.source_term,
            system=concept.system_category or concept.system,
            namaste_code=concept.namaste_code,
            tm2_code=mapped.tm2_code,
            tm2_display=concept.tm2_display,
            biomedicine_code=bio_code,
            biomedicine_display=bio_disp,
            mapping_relationship=mapped.relationship,
            target_system="ICD-11-TM2",
            confidence=1.0 if mapped.tm2_code else 0.0,  # 0.0: this concept has no TM2 mapping
            used_fallback=False,
            concept_map_version=CONCEPT_MAP_VERSION,
            mapping_status=mapped.status,
            mapping_source=concept.mapping_source,
            mapping_version=concept.mapping_version,
            demo_data=use_demo_bio,
            biomedicine_source=(
                "terminology-db" if db_bio else ("demo-sample-unverified" if use_demo_bio else None)
            ),
        )

    # No concept in the terminology DB: a built-in sample row may answer, but it is unverified.
    if symptom_data:
        return TranslateResult(
            source_code=source_code,
            source_term=symptom_data["source_term"],
            display_name=symptom_data["source_term"],
            system=symptom_data["system"],
            tm2_code=symptom_data["tm2_code"],
            tm2_display=symptom_data["biomedicine_display"],
            biomedicine_code=symptom_data["biomedicine_code"],
            biomedicine_display=symptom_data["biomedicine_display"],
            mapping_relationship="related",
            target_system="ICD-11-TM2",
            confidence=0.0,  # 0.0 = no verified confidence (sample data)
            used_fallback=True,
            concept_map_version=CONCEPT_MAP_VERSION,
            mapping_status="candidate",
            mapping_source="demo-sample-unverified",
            demo_data=True,
            biomedicine_source="demo-sample-unverified",
        )

    return None


# ------------------------------------------------------------------ #
#  WHO ICD-11 MMS Flexisearch fallback                               #
# ------------------------------------------------------------------ #

def _who_flexisearch(source_code: str, target_system: str) -> Optional[TranslateResult]:
    """
    Fallback to the WHO ICD-11 client.

    With WHO_USE_MOCK the client returns INVENTED sample concepts, so that path is available only
    when demo data is enabled and every answer from it is labelled demo_data. A real WHO client is
    consulted otherwise. Only exact matches on the code or the title are accepted (no substring
    guessing).
    """
    cfg = get_settings()
    if cfg.WHO_USE_MOCK and not cfg.demo_data_enabled:
        return None
    client = WHOICDClient()
    try:
        catalog = client.fetch_tm2_chapter()
        q = source_code.strip().lower()
        for concept in catalog.get("concepts", []):
            if concept.get("code", "").lower() == q or concept.get("title", "").strip().lower() == q:
                is_demo = bool(cfg.WHO_USE_MOCK)
                return TranslateResult(
                    source_code=source_code,
                    source_term=concept.get("title"),
                    display_name=concept.get("title"),
                    tm2_code=concept.get("code"),
                    target_system=target_system,
                    confidence=0.0 if is_demo else 0.7,  # 0.0: sample data, no verified confidence
                    used_fallback=True,
                    concept_map_version=catalog.get("version"),
                    mapping_status="candidate",
                    mapping_source="demo-sample-unverified" if is_demo else "who-icd-api",
                    demo_data=is_demo,
                )
    except Exception as exc:
        logger.warning("WHO lookup failed: %s", type(exc).__name__)
    return None


# ------------------------------------------------------------------ #
#  Route                                                              #
# ------------------------------------------------------------------ #

@router.post("/$translate", response_model=TranslateResult)
def translate(
    body: TranslateRequest,
    db: Session = Depends(get_db),
):
    """
    Translate a NAMASTE/AYUSH code to a target system.
    Cascade: local ConceptMap → WHO ICD-11 MMS Flexisearch.
    """
    # Tier 1: local
    result = _local_lookup(db, body.source_code)
    if result:
        return result

    # Tier 2: WHO Flexisearch
    result = _who_flexisearch(body.source_code, body.target_system)
    if result:
        return result

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={
            "error": "translation_not_found",
            "message": (
                f"No mapping found for source_code='{body.source_code}' "
                f"to target_system='{body.target_system}'. "
                "No mapping was invented. Try the $expand endpoint to search for the term."
            ),
        },
    )
