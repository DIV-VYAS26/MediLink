"""
GET /$expand: cascading terminology search over the AYUSH concepts.

  Tier 1: exact match on the term or the English display (hash lookup)
  Tier 2: literal, case-insensitive substring match on term or display

A query with no match returns an empty list. There is no "semantic" tier: it was backed by a random
mock encoder and returned arbitrary concepts as if they matched (docs/DECISIONS.md D7).

Both tiers read the in-memory index, which is built from the database at startup and rebuilt with
POST /api/admin/reindex. A search costs microseconds and never scans the database.

Response contract:
  * namaste_code: the concept's own code; tm2_code: a genuine ICD-11 TM2 code, null when unmapped
  * icd11_code / biomedicine_*: always null here (never inferred)
  * similarity / xai_weights: always null (reserved)
  * match_method: "exact" | "substring"
"""
from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, Query

from api.dependencies import get_hash_index
from api.models.response_models import ExpandResponse, ExpandResult
from indexing.hash_index import TerminologyHashIndex

logger = logging.getLogger("ayush_emr.api.routes.expand")

router = APIRouter(tags=["Terminology"])


def _to_result(rec: dict, match_method: str) -> ExpandResult:
    return ExpandResult(
        source_term=rec.get("source_term") or rec.get("display_name", ""),
        display_name=rec.get("display_name") or rec.get("source_term", ""),
        namaste_code=rec.get("namaste_code"),
        tm2_code=rec.get("tm2_code"),
        tm2_display=rec.get("tm2_display"),
        system=rec.get("system") or rec.get("system_category", ""),
        language=rec.get("language"),
        source_system=rec.get("source_system"),
        source_version=rec.get("source_version"),
        who_term_code=rec.get("who_term_code"),
        who_term_display=rec.get("who_term_display"),
        icd11_code=None,
        biomedicine_code=None,
        biomedicine_display=None,
        mapping_relationship=rec.get("mapping_relationship"),
        mapping_status=rec.get("mapping_status"),
        mapping_source=rec.get("mapping_source"),
        similarity=None,
        match_method=match_method,
        xai_weights=None,
    )


@router.get("/$expand", response_model=ExpandResponse)
def expand(
    q: str = Query(..., min_length=1, description="Search query"),
    lang: Optional[str] = Query(None, description="Language filter (e.g. 'en', 'sa')"),
    system: Optional[str] = Query(None, description="Tradition: Ayurveda, Siddha or Unani"),
    limit: int = Query(10, ge=1, le=50, description="Maximum results"),
    hash_index: TerminologyHashIndex = Depends(get_hash_index),
):
    """Exact match first, then substring. Returns an empty list when nothing matches."""
    results: List[ExpandResult] = []

    exact_hits = hash_index.lookup_source_term(q) or hash_index.lookup_display(q)
    for rec in exact_hits:
        if system and rec.get("system") != system:
            continue
        if lang and rec.get("language") and rec["language"] != lang:
            continue
        results.append(_to_result(rec, "exact"))
        if len(results) >= limit:
            break

    if not results:
        results = [_to_result(rec, "substring") for rec in hash_index.search(q, system, lang, limit)]

    return ExpandResponse(query=q, lang=lang, system_filter=system, total=len(results), results=results)
