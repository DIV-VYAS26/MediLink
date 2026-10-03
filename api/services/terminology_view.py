"""
Shared building blocks for the FHIR terminology resources (CodeSystem, ConceptMap, ValueSet, ...).

What gets published, and why:
  * Only AYUSH concepts (Ayurveda, Siddha, Unani). Rows loaded as 'ICD-10' are a plain ICD-10 list.
  * A FHIR CodeSystem may not contain the same code twice, and a code may not be empty or contain
    irregular whitespace. Concepts whose transliterated term is shared by several different
    concepts (e.g. one Siddha humour name used by 72 diseases) cannot be published under that
    code without making it ambiguous, so they are left out and COUNTED. The CodeSystem is then
    marked content="fragment" and says how many were excluded. They return once the official
    NAMASTE export supplies unique codes (see docs/PRODUCTION_CHECKLIST.md, Phase 2).
  * Versions are never invented: the dataset version is the owner-supplied release id, or a hash of
    the loaded file ("unversioned+1a2b3c4d") so it changes whenever the data changes.
"""
from __future__ import annotations

import hashlib
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.config import get_settings
from db.codes import clean_text
from db.lookup import AYUSH_CATEGORIES
from db.models import TerminologyConcept
from db.seed import PROCESSED_JSON

NAMASTE_SYSTEM_URI = "http://namaste.ayush.gov.in"
TM2_SYSTEM_URI = "http://id.who.int/icd/release/11/mms"
BIOMEDICINE_SYSTEM_URI = "http://id.who.int/icd/release/11/mms/biomedical"
BASE_URI = "http://namaste.ayush.gov.in/fhir"  # canonical base used for ids/URLs of the resources

WHO_COPYRIGHT = (
    "ICD-11 codes are (c) World Health Organization, used under the Creative Commons "
    "Attribution-NoDerivs 3.0 IGO licence. Codes and URIs are reproduced unchanged. Displays, "
    "properties and mappings supplied here are additions that do not originate from WHO."
)
NAMASTE_NOTICE = (
    "Derived from the NAMASTE (National AYUSH Morbidity and Standardized Terminologies Electronic) "
    "portal terminology of the Ministry of AYUSH, loaded from a local copy of the dataset. This is "
    "not an official publication of the Ministry of AYUSH."
)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def publisher() -> str:
    return get_settings().PUBLISHER_NAME


def terminology_status() -> str:
    return get_settings().TERMINOLOGY_STATUS


@lru_cache(maxsize=1)
def _dataset_hash() -> str:
    try:
        return hashlib.sha256(PROCESSED_JSON.read_bytes()).hexdigest()[:8]
    except OSError:
        return "nodata"


def dataset_version() -> str:
    return get_settings().DATASET_VERSION or f"unversioned+{_dataset_hash()}"


def who_release() -> Optional[str]:
    return get_settings().WHO_RELEASE_VERSION


def valid_code(value: Optional[str]) -> Optional[str]:
    """A usable FHIR code (whitespace-normalised, not empty, not a '-' placeholder) or None."""
    code = clean_text(value)
    return code if code and code != "-" else None


@dataclass
class PublishStats:
    total_rows: int = 0
    published: int = 0
    excluded_invalid_code: int = 0
    excluded_ambiguous_rows: int = 0
    excluded_ambiguous_codes: int = 0

    @property
    def complete(self) -> bool:
        return self.excluded_invalid_code == 0 and self.excluded_ambiguous_rows == 0

    def note(self) -> str:
        if self.complete:
            return ""
        return (
            f" {self.excluded_ambiguous_rows} concepts ({self.excluded_ambiguous_codes} shared codes) and "
            f"{self.excluded_invalid_code} concepts with no usable code are not listed because their "
            "code is not unique or not valid; this CodeSystem is therefore a fragment."
        )


@dataclass(frozen=True)
class PubConcept:
    """Detached, lightweight view of a published concept (safe to cache across requests)."""
    code: str                      # the FHIR code (the transliterated term; unique among published concepts)
    display: str
    definition: Optional[str]
    system_category: str
    source_term: Optional[str]
    english: Optional[str]
    namaste_code: Optional[str]
    tm2_code: Optional[str]        # genuine ICD-11 TM2 code only
    mapping_status: str
    mapping_relationship: str
    biomedicine_code: Optional[str]
    biomedicine_display: Optional[str]
    source_version: Optional[str]


@dataclass
class Publishable:
    items: List[PubConcept] = field(default_factory=list)
    stats: PublishStats = field(default_factory=PublishStats)

    def by_code(self, code: str) -> Optional[PubConcept]:
        return self._index().get(code)

    def search(self, needle: str) -> List[PubConcept]:
        """Concepts whose code, display, English or term contains ``needle`` (literal, case-insensitive)."""
        if not hasattr(self, "_hay"):  # lowercase once per cached set, not once per request
            self._hay = [  # type: ignore[attr-defined]
                "|".join((c.code, c.display, c.english or "", c.source_term or "")).lower() for c in self.items
            ]
        n = needle.lower()
        return [c for c, hay in zip(self.items, self._hay, strict=True) if n in hay]  # type: ignore[attr-defined]

    def _index(self) -> Dict[str, PubConcept]:
        if not hasattr(self, "_idx"):
            self._idx = {c.code: c for c in self.items}  # type: ignore[attr-defined]
        return self._idx  # type: ignore[attr-defined]


def _to_pub(code: str, row: TerminologyConcept) -> PubConcept:
    m = effective_mapping(row)
    return PubConcept(
        code=code,
        display=clean_text(row.display) or code,
        definition=clean_text(row.definition),
        system_category=row.system_category,
        source_term=clean_text(row.source_term),
        english=clean_text(row.english),
        namaste_code=row.namaste_code,
        tm2_code=m.tm2_code,
        mapping_status=m.status,
        mapping_relationship=m.relationship,
        biomedicine_code=row.biomedicine_code,
        biomedicine_display=row.biomedicine_display,
        source_version=row.source_version,
    )


_CACHE: Dict[Tuple[Optional[str], int, str], Publishable] = {}
_BUILD_LOCK = threading.Lock()  # one rebuild at a time: concurrent misses must not all rebuild (stampede)


def publishable_namaste(db: Session, system_filter: Optional[str] = None) -> Publishable:
    """
    Published concepts, cached until the data changes (keyed on row count + newest update time).
    """
    base = db.query(TerminologyConcept).filter(TerminologyConcept.system_category.in_(AYUSH_CATEGORIES))
    if system_filter:
        base = base.filter(TerminologyConcept.system_category == system_filter)
    count, newest = db.query(func.count(TerminologyConcept.id), func.max(TerminologyConcept.updated_at)).filter(
        TerminologyConcept.system_category.in_(AYUSH_CATEGORIES),
        *( [TerminologyConcept.system_category == system_filter] if system_filter else [] ),
    ).one()
    key = (system_filter, int(count or 0), str(newest))
    cached = _CACHE.get(key)
    if cached is not None:
        return cached

    with _BUILD_LOCK:
        cached = _CACHE.get(key)  # another request may have built it while we waited
        if cached is not None:
            return cached
        return _build_publishable(db, base, system_filter, key)


def _build_publishable(db: Session, base, system_filter: Optional[str], key) -> Publishable:
    rows = base.order_by(TerminologyConcept.source_term, TerminologyConcept.id).all()
    stats = PublishStats(total_rows=len(rows))
    coded: List[Tuple[str, TerminologyConcept]] = []
    for row in rows:
        code = valid_code(row.source_term) or valid_code(row.code)
        if code is None:
            stats.excluded_invalid_code += 1
            continue
        coded.append((code, row))

    counts = Counter(code for code, _ in coded)
    items: List[PubConcept] = []
    for code, row in coded:
        if counts[code] > 1:
            stats.excluded_ambiguous_rows += 1
        else:
            items.append(_to_pub(code, row))
    stats.excluded_ambiguous_codes = sum(1 for n in counts.values() if n > 1)
    stats.published = len(items)

    result = Publishable(items=items, stats=stats)
    if len(_CACHE) > 16:
        _CACHE.clear()
    _CACHE[key] = result
    return result


def genuine_tm2_codes(db: Session) -> List[str]:
    """Distinct ICD-11 TM2 codes that actually appear in the data (compound source values only)."""
    codes = set()
    for (raw,) in db.query(TerminologyConcept.tm2_code).filter(
        TerminologyConcept.system_category.in_(AYUSH_CATEGORIES), TerminologyConcept.tm2_code.isnot(None)
    ):
        from db.codes import parse_source_code

        parsed = parse_source_code(raw).icd11_tm2_code
        if parsed:
            codes.add(parsed)
    return sorted(codes)


@dataclass(frozen=True)
class EffectiveMapping:
    tm2_code: Optional[str]
    status: str          # verified | candidate | unmapped | rejected
    relationship: str    # exact | equivalent | ... | not-mapped


def effective_mapping(row: TerminologyConcept) -> EffectiveMapping:
    """
    What this concept is really mapped to. Without a genuine ICD-11 TM2 code the concept is UNMAPPED,
    whatever the stored mapping_status says (older ingestion labelled every row 'verified').
    """
    tm2 = row.icd11_tm2_code
    if not tm2:
        return EffectiveMapping(None, "unmapped", "not-mapped")
    return EffectiveMapping(tm2, row.mapping_status or "candidate", row.mapping_relationship or "equivalent")
