"""
Deterministic concept resolution shared by /$translate and the FHIR double-coding workflow.

Why this exists: the two code paths used different matching rules, so the same
input could resolve in one and not the other. The NAMASTE dataset also contains
many duplicate transliterations (e.g. one Siddha term appears dozens of times),
so silently taking ``.first()`` can pick the wrong concept. This resolver never
guesses: it returns a unique concept, or reports the input as ambiguous.

Tiers (first tier with any match wins):
  1. exact, case-insensitive match on source_term / code / tm2_code
  2. transliteration-tolerant match (diacritics stripped, optional final
     visarga 'h' added/removed, e.g. "kasa" -> "kAsaH")

Only AYUSH concepts (Ayurveda, Siddha, Unani) are considered. Rows loaded under
system_category 'ICD-10' are a plain ICD-10 code list, not NAMASTE terms.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import List, Optional, Set

from sqlalchemy import func
from sqlalchemy.orm import Session

from db.models import TerminologyConcept

AYUSH_CATEGORIES = ("Ayurveda", "Siddha", "Unani")


@dataclass
class ResolveResult:
    concept: Optional[TerminologyConcept] = None
    candidates: List[TerminologyConcept] = field(default_factory=list)
    ambiguous: bool = False
    matched_by: Optional[str] = None  # "exact" | "transliteration"


def strip_diacritics(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def transliteration_variants(term: str) -> Set[str]:
    """Lower-cased spellings the same word may be stored under, excluding the input itself."""
    base = strip_diacritics(term.strip()).lower()
    variants = {base, base + "h"}
    if base.endswith("h"):
        variants.add(base[:-1])
    variants.discard(term.strip().lower())
    return {v for v in variants if v}


def _dedupe(rows: List[TerminologyConcept]) -> List[TerminologyConcept]:
    """Collapse dataset duplicates: same system, term and TM2 code are one concept."""
    seen = {}
    for row in rows:
        key = (row.system_category, (row.source_term or "").lower(), row.tm2_code)
        seen.setdefault(key, row)
    return list(seen.values())


def _finish(rows: List[TerminologyConcept], matched_by: str) -> ResolveResult:
    unique = _dedupe(rows)
    if len(unique) == 1:
        return ResolveResult(concept=unique[0], candidates=unique, matched_by=matched_by)
    return ResolveResult(candidates=unique, ambiguous=True, matched_by=matched_by)


def _by_lower(db: Session, column, values) -> List[TerminologyConcept]:
    """
    Rows whose lower(column) is one of ``values``. Deliberately a single-column query so the
    functional lower() indexes are used (combining columns with OR or adding a category filter
    makes the planner scan every AYUSH row). The AYUSH-only rule is applied afterwards in Python.
    """
    vals = list(values)
    if not vals:
        return []
    rows = db.query(TerminologyConcept).filter(func.lower(column).in_(vals)).all()
    return [r for r in rows if r.system_category in AYUSH_CATEGORIES]


def _sorted_unique(rows: List[TerminologyConcept]) -> List[TerminologyConcept]:
    return sorted({r.id: r for r in rows}.values(), key=lambda r: r.id)


def resolve_concept(db: Session, term: str) -> ResolveResult:
    """Resolve a NAMASTE term / code / TM2 code to a single AYUSH concept, or report why not."""
    q = (term or "").strip().lower()
    if not q:
        return ResolveResult()

    exact = _sorted_unique(
        _by_lower(db, TerminologyConcept.source_term, [q])
        + _by_lower(db, TerminologyConcept.code, [q])
        + _by_lower(db, TerminologyConcept.tm2_code, [q])
    )
    if exact:
        return _finish(exact, "exact")

    tolerant = _sorted_unique(_by_lower(db, TerminologyConcept.source_term, transliteration_variants(term)))
    if tolerant:
        return _finish(tolerant, "transliteration")

    return ResolveResult()


def resolve_display(db: Session, text: str) -> ResolveResult:
    """
    Exact (case-insensitive) match on the English display text, AYUSH concepts only.
    Display text is shared by many concepts, so several distinct hits are reported as
    ambiguous rather than picked from.
    """
    q = (text or "").strip().lower()
    if not q:
        return ResolveResult()
    rows = _sorted_unique(_by_lower(db, TerminologyConcept.display, [q]))
    return _finish(rows, "display") if rows else ResolveResult()
