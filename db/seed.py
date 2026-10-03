"""
Seed data loaders.

Terminology load and demo-data seeding are separate on purpose:
  * ``seed_terminology``  loads concepts from the processed JSON. In production this is run
    explicitly (``python -m db.seed terminology``), never implicitly at web-server startup.
  * ``seed_demo_data``    inserts invented demo patients/history. It must never run in
    production (guarded by ``Settings.demo_data_enabled``).
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from db.codes import clean_text, parse_source_code
from db.models import ClinicalHistoryItem, DoctorPatientConnection, TerminologyConcept

logger = logging.getLogger("ayush_emr.db.seed")

PROCESSED_JSON = Path(__file__).parent.parent / "etl" / "data" / "processed" / "namaste_data_0440.json"

DEMO_CONNECTIONS = [
    {"patient_id": "14-8829-1029-3381", "patient_name": "Rahul Verma", "patient_abha": "14-8829-1029-3381",
     "doctor_id": "AYU-10492", "doctor_name": "Dr. Rajesh Sharma", "system": "Ayurveda"},
    {"patient_id": "14-7731-2048-9921", "patient_name": "Ananya Iyer", "patient_abha": "14-7731-2048-9921",
     "doctor_id": "UNA-20183", "doctor_name": "Dr. Fatima Khan", "system": "Unani"},
    {"patient_id": "14-9082-3310-4417", "patient_name": "Mohan Das", "patient_abha": "14-9082-3310-4417",
     "doctor_id": "AYU-10492", "doctor_name": "Dr. Rajesh Sharma", "system": "Ayurveda"},
    {"patient_id": "14-5534-7790-2281", "patient_name": "Sunita Reddy", "patient_abha": "14-5534-7790-2281",
     "doctor_id": "SID-30741", "doctor_name": "Dr. Santhosh Kumar", "system": "Siddha"},
]

DEMO_HISTORY = [
    {"id": "h-001", "patient_id": "14-8829-1029-3381", "patient_name": "Rahul Verma",
     "patient_abha": "14-8829-1029-3381", "submitted_by": "Dr. Rajesh Sharma", "term": "hikkA (hidhmA)",
     "system": "Ayurveda", "tm2_code": "SM74(EA-2)", "icd_code": "MD12", "icd_display": "Cough",
     "added_date": "2026-08-10"},
    {"id": "h-002", "patient_id": "14-8829-1029-3381", "patient_name": "Rahul Verma",
     "patient_abha": "14-8829-1029-3381", "submitted_by": "Dr. Rajesh Sharma", "term": "jvaraH",
     "system": "Ayurveda", "tm2_code": "SP51(EC-3)", "icd_code": "MG26",
     "icd_display": "Fever of unknown origin", "added_date": "2026-08-12"},
    {"id": "h-003", "patient_id": "14-7731-2048-9921", "patient_name": "Ananya Iyer",
     "patient_abha": "14-7731-2048-9921", "submitted_by": "Dr. Fatima Khan", "term": "su-al",
     "system": "Unani", "tm2_code": "UE-01", "icd_code": "MD12", "icd_display": "Cough",
     "added_date": "2026-08-11"},
]


def seed_terminology(db: Session, json_path: Optional[Path] = None) -> int:
    """Load concepts from the processed JSON if the concepts table is empty. Returns rows added."""
    if db.query(TerminologyConcept).count() > 0:
        return 0
    path = Path(json_path) if json_path else PROCESSED_JSON
    if not path.exists():
        logger.warning("Terminology file not found: %s", path)
        return 0
    with open(path, "r", encoding="utf-8") as f:
        records = json.load(f)
    added = 0
    for r in records:
        source_term = clean_text(r.get("source_term") or r.get("term")) or ""
        display_name = clean_text(r.get("display_name") or r.get("english")) or source_term
        sys_cat = r.get("system", "Ayurveda")
        raw_code = r.get("tm2_code")
        genuine_tm2 = parse_source_code(raw_code).icd11_tm2_code  # only compound values hold a TM2 code
        db.add(
            TerminologyConcept(
                source_term=source_term,
                term=source_term,
                display=display_name,
                english=display_name,
                system=sys_cat,
                system_category=sys_cat,
                source_version=r.get("source_version"),
                tm2_code=clean_text(raw_code),  # source value kept as supplied (see db/codes.py)
                tm2_display=r.get("tm2_display"),
                language=r.get("language"),
                code=r.get("code"),
                mapping_status=r.get("mapping_status", "verified" if genuine_tm2 else "unmapped"),
                mapping_relationship=r.get("mapping_relationship", "equivalent" if genuine_tm2 else "not-mapped"),
                mapping_source="namaste_ingestor-v2",
            )
        )
        added += 1
    db.commit()
    logger.info("Seeded %d terminology concepts", added)
    return added


def seed_demo_data(db: Session) -> None:
    """Insert invented demo patients and history (development/test only)."""
    if db.query(DoctorPatientConnection).count() == 0:
        for row in DEMO_CONNECTIONS:
            db.add(DoctorPatientConnection(**row))
        db.commit()
    if db.query(ClinicalHistoryItem).count() == 0:
        for row in DEMO_HISTORY:
            db.add(ClinicalHistoryItem(**row))
        db.commit()


def _main(argv: list[str]) -> int:
    from db.session import SessionLocal

    if len(argv) < 2 or argv[1] not in {"terminology"}:
        print("usage: python -m db.seed terminology")
        return 2
    with SessionLocal() as db:
        added = seed_terminology(db)
    print(f"terminology rows added: {added}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
