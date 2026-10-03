"""
In-memory index over the AYUSH concepts for fast exact AND substring lookups.

Built from the DATABASE at startup (the single source of truth), so it can never drift from what the
rest of the API serves. For tests and tooling it can still be built from a processed JSON file.
Rebuild after a data load with ``POST /api/admin/reindex``.

Records expose both codes separately (see db/codes.py): ``namaste_code`` (the concept's own code) and
``tm2_code`` (a genuine ICD-11 TM2 code only; None for unmapped concepts).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from db.codes import clean_text, parse_source_code

logger = logging.getLogger("ayush_emr.indexing.hash_index")

AYUSH_SYSTEMS = ("Ayurveda", "Siddha", "Unani")
DEFAULT_PROCESSED_PATH = (
    Path(__file__).parent.parent / "etl" / "data" / "processed" / "namaste_data_0440.json"
)


def _record(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise one source row (JSON record or database row as dict) into an index record."""
    source_term = clean_text(raw.get("source_term") or raw.get("term"))
    display = clean_text(raw.get("display_name") or raw.get("display") or raw.get("english")) or source_term
    parsed = parse_source_code(raw.get("tm2_code"))
    tm2 = parsed.icd11_tm2_code
    system = raw.get("system_category") or raw.get("system") or "Ayurveda"
    return {
        "source_term": source_term,
        "display_name": display,
        "term": source_term,
        "english": display,
        "namaste_code": parsed.namaste_code,
        "tm2_code": tm2,
        "tm2_display": raw.get("tm2_display"),
        "system": system,
        "system_category": system,
        "language": raw.get("language"),
        "code": raw.get("code"),
        "source_system": raw.get("source_system"),
        "source_version": raw.get("source_version"),
        "who_term_code": raw.get("who_term_code"),
        "who_term_display": raw.get("who_term_display"),
        "mapping_relationship": (raw.get("mapping_relationship") or "equivalent") if tm2 else "not-mapped",
        "mapping_status": (raw.get("mapping_status") or "verified") if tm2 else "unmapped",
        "mapping_source": raw.get("mapping_source") or "namaste_ingestor-v2",
    }


class TerminologyHashIndex:
    """Exact (hash) and substring lookups over normalised concept records."""

    def __init__(self, data_path: Optional[Path] = None, records: Optional[Iterable[Dict[str, Any]]] = None):
        self.data_path = Path(data_path) if data_path else DEFAULT_PROCESSED_PATH
        self._source_term_index: Dict[str, List[Dict[str, Any]]] = {}
        self._display_index: Dict[str, List[Dict[str, Any]]] = {}
        self._tm2_index: Dict[str, List[Dict[str, Any]]] = {}
        self._records: List[Dict[str, Any]] = []
        self._haystacks: List[str] = []
        if records is not None:
            self._build(records)
        else:
            self.load_index()

    # ── construction ────────────────────────────────────────────────────────
    @classmethod
    def from_database(cls, db) -> "TerminologyHashIndex":
        from db.models import TerminologyConcept

        rows = (
            db.query(TerminologyConcept)
            .filter(TerminologyConcept.system_category.in_(AYUSH_SYSTEMS))
            .order_by(TerminologyConcept.system_category, TerminologyConcept.source_term, TerminologyConcept.id)
            .all()
        )
        return cls(records=[
            {
                "source_term": r.source_term, "display": r.display, "english": r.english, "tm2_code": r.tm2_code,
                "tm2_display": r.tm2_display, "system_category": r.system_category, "language": r.language,
                "code": r.code, "source_system": r.source_system, "source_version": r.source_version,
                "who_term_code": r.who_term_code, "who_term_display": r.who_term_display,
                "mapping_relationship": r.mapping_relationship, "mapping_status": r.mapping_status,
                "mapping_source": r.mapping_source,
            }
            for r in rows
        ])

    def load_index(self) -> None:
        if not self.data_path.exists():
            logger.warning("Data file not found at %s", self.data_path)
            self._build([])
            return
        with open(self.data_path, "r", encoding="utf-8") as f:
            raw_records = json.load(f)
        self._build(r for r in raw_records if (r.get("system") or "Ayurveda") in AYUSH_SYSTEMS)

    def _build(self, raw_records: Iterable[Dict[str, Any]]) -> None:
        self._source_term_index, self._display_index, self._tm2_index = {}, {}, {}
        self._records, self._haystacks = [], []
        for raw in raw_records:
            rec = _record(raw)
            self._records.append(rec)
            self._haystacks.append(f"{rec['source_term'] or ''}\x00{rec['display_name'] or ''}".lower())
            if rec["source_term"]:
                self._source_term_index.setdefault(rec["source_term"].lower(), []).append(rec)
            if rec["display_name"]:
                self._display_index.setdefault(rec["display_name"].lower(), []).append(rec)
            for code in {rec["tm2_code"], rec["namaste_code"]} - {None}:
                self._tm2_index.setdefault(str(code).lower(), []).append(rec)
        logger.info("Loaded %d records into TerminologyHashIndex.", len(self._records))

    # ── exact lookups ───────────────────────────────────────────────────────
    def lookup_source_term(self, term: str) -> List[Dict[str, Any]]:
        return self._source_term_index.get((clean_text(term) or "").lower(), []) if term else []

    def lookup_display(self, display: str) -> List[Dict[str, Any]]:
        return self._display_index.get((clean_text(display) or "").lower(), []) if display else []

    def lookup_tm2(self, code: str) -> List[Dict[str, Any]]:
        return self._tm2_index.get((clean_text(code) or "").lower(), []) if code else []

    def get(self, query: str) -> Optional[Dict[str, Any]]:
        if not query:
            return None
        res = self.lookup_source_term(query) or self.lookup_display(query) or self.lookup_tm2(query)
        return res[0] if res else None

    # ── substring search (literal, case-insensitive) ────────────────────────
    def search(
        self, text: str, system: Optional[str] = None, lang: Optional[str] = None, limit: int = 10
    ) -> List[Dict[str, Any]]:
        needle = (clean_text(text) or "").lower()
        if not needle:
            return []
        hits: List[Dict[str, Any]] = []
        for rec, haystack in zip(self._records, self._haystacks, strict=True):
            if needle not in haystack:
                continue
            if system and rec["system_category"] != system:
                continue
            if lang and rec.get("language") and rec["language"] != lang:
                continue
            hits.append(rec)
            if len(hits) >= limit:
                break
        return hits

    def __len__(self) -> int:
        return len(self._records)
