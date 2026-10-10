"""
Ministry Analytics Backend API
===============================
De-identified, aggregated morbidity analytics computed from stored clinical conditions.

Endpoints:
  GET /analytics/morbidity-frequency
  GET /analytics/district-aggregates
  GET /analytics/probability-table   P(biomedical | traditional)
  GET /analytics/encounter-trends

Rules:
  * roles admin or researcher only (AggregateData/read); every call is audited
  * aggregates only; groups smaller than MIN_CELL_SIZE are suppressed so small counts cannot
    single out a patient (the response reports how many groups were suppressed)
  * numbers come from the database. Synthetic demonstration data is returned ONLY when the
    deployment has demo data enabled AND there is nothing real to aggregate, and is always
    labelled is_demo=true / data_provenance="DEMO/SYNTHETIC".
"""
from __future__ import annotations

import datetime
import logging
from collections import defaultdict
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.config import get_settings
from db.lookup import AYUSH_CATEGORIES
from db.models import ClinicalCondition, TerminologyConcept
from db.session import get_db
from security.audit_logger import AuditEvent, AuditLogger, get_audit_logger
from security.auth import Principal
from security.deps import audit_or_refuse, client_ip_of, require_permission

logger = logging.getLogger("ayush_emr.api.routes.analytics")

router = APIRouter(prefix="/analytics", tags=["Ministry Analytics"])

PROVENANCE_REAL = "AGGREGATE_FROM_STORED_CONDITIONS"
PROVENANCE_DEMO = "DEMO/SYNTHETIC"
PROVENANCE_EMPTY = "NO_DATA"


# ── response models ──────────────────────────────────────────────────────────

class MorbidityItem(BaseModel):
    system: str
    term: str
    tm2_code: Optional[str]
    count: int
    percentage: float


class MorbidityFrequencyResponse(BaseModel):
    total_records: int
    systems: Dict[str, int]
    top_conditions: List[MorbidityItem]
    is_demo: bool
    data_provenance: str
    min_cell_size: int = 0
    suppressed_groups: int = 0


class DistrictAggregateItem(BaseModel):
    state: str
    district: str
    total_encounters: int
    top_system: str
    top_condition: str


class DistrictAggregateResponse(BaseModel):
    total_districts: int
    aggregates: List[DistrictAggregateItem]
    is_demo: bool
    data_provenance: str
    note: Optional[str] = None


class ProbabilityRow(BaseModel):
    traditional_pattern: str
    traditional_system: str
    biomedical_diagnosis: str
    joint_count: int
    pattern_total_count: int
    conditional_probability: float  # P(biomedical | traditional)


class ProbabilityTableResponse(BaseModel):
    formula: str = (
        "P(biomedical | traditional) = Count(term with this biomedicine code) / "
        "Count(term with any biomedicine code)"
    )
    rows: List[ProbabilityRow]
    is_demo: bool
    data_provenance: str
    min_cell_size: int = 0
    suppressed_groups: int = 0


class TrendDay(BaseModel):
    date: str
    total_encounters: int
    ayurveda_count: int
    siddha_count: int
    unani_count: int
    other_count: int


class EncounterTrendsResponse(BaseModel):
    days_tracked: int
    trends: List[TrendDay]
    is_demo: bool
    data_provenance: str
    min_cell_size: int = 0
    suppressed_days: int = 0


# ── helpers ──────────────────────────────────────────────────────────────────

def _audited(request: Request, db: Session, principal: Principal, audit: AuditLogger, what: str) -> None:
    audit_or_refuse(
        audit, db,
        AuditEvent(
            event_type="AGGREGATE_READ", actor_id=principal.sub, practitioner_id=principal.practitioner_id,
            action="read", client_ip=client_ip_of(request), details={"resource": what},
        ),
    )
    db.commit()


def _systems_for(db: Session, terms: List[str]) -> Dict[str, str]:
    """Map NAMASTE source terms to their system category (Ayurveda/Siddha/Unani)."""
    if not terms:
        return {}
    rows = (
        db.query(TerminologyConcept.source_term, TerminologyConcept.system_category)
        .filter(TerminologyConcept.source_term.in_(terms), TerminologyConcept.system_category.in_(AYUSH_CATEGORIES))
        .order_by(TerminologyConcept.id)
        .all()
    )
    mapping: Dict[str, str] = {}
    for term, system in rows:
        mapping.setdefault(term, system)
    return mapping


def _stored_provenance(db: Session) -> tuple[bool, str]:
    synthetic = db.query(ClinicalCondition.id).filter(ClinicalCondition.mapping_source == "synthetic-presentation-v1").first() is not None
    return synthetic, "STORED_AGGREGATE_INCLUDES_SYNTHETIC_PRESENTATION_DATA" if synthetic else PROVENANCE_REAL


def _demo_allowed() -> bool:
    return get_settings().demo_data_enabled


# ── routes ───────────────────────────────────────────────────────────────────

@router.get("/morbidity-frequency", response_model=MorbidityFrequencyResponse)
def get_morbidity_frequency(
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("AggregateData", "read")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Frequency of recorded conditions by traditional term, with small groups suppressed."""
    _audited(request, db, principal, audit_logger, "morbidity-frequency")
    k = get_settings().MIN_CELL_SIZE

    total = db.query(func.count(ClinicalCondition.id)).scalar() or 0
    if total == 0:
        if _demo_allowed():
            return MorbidityFrequencyResponse(
                total_records=1200,
                systems={"Ayurveda": 910, "Siddha": 150, "Unani": 140},
                top_conditions=[
                    MorbidityItem(system="Ayurveda", term="jwara", tm2_code="TM2-001", count=420, percentage=35.0),
                    MorbidityItem(system="Ayurveda", term="kasa", tm2_code="TM2-002", count=310, percentage=25.8),
                ],
                is_demo=True, data_provenance=PROVENANCE_DEMO,
            )
        return MorbidityFrequencyResponse(
            total_records=0, systems={}, top_conditions=[], is_demo=False,
            data_provenance=PROVENANCE_EMPTY, min_cell_size=k,
        )

    groups = (
        db.query(ClinicalCondition.source_term, ClinicalCondition.tm2_code, func.count(ClinicalCondition.id))
        .group_by(ClinicalCondition.source_term, ClinicalCondition.tm2_code)
        .all()
    )
    system_of = _systems_for(db, [g[0] for g in groups])
    systems: Dict[str, int] = defaultdict(int)
    shown: List[MorbidityItem] = []
    suppressed = 0
    for term, tm2, count in groups:
        system = system_of.get(term, "Other")
        if count < k:
            suppressed += 1
            continue
        systems[system] += count
        shown.append(MorbidityItem(system=system, term=term, tm2_code=tm2, count=count,
                                   percentage=round(count * 100.0 / total, 1)))
    shown.sort(key=lambda i: (-i.count, i.term))
    return MorbidityFrequencyResponse(
        total_records=total, systems=dict(systems), top_conditions=shown[:20], is_demo=_stored_provenance(db)[0],
        data_provenance=_stored_provenance(db)[1], min_cell_size=k, suppressed_groups=suppressed,
    )


@router.get("/district-aggregates", response_model=DistrictAggregateResponse)
def get_district_aggregates(
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("AggregateData", "read")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """District-level counts. Location is not captured by the data model, so none can be reported."""
    _audited(request, db, principal, audit_logger, "district-aggregates")
    if _demo_allowed():
        demo = [
            DistrictAggregateItem(state="Kerala", district="Thiruvananthapuram", total_encounters=520,
                                  top_system="Ayurveda", top_condition="vAtavyAdhi"),
            DistrictAggregateItem(state="Tamil Nadu", district="Chennai", total_encounters=310,
                                  top_system="Siddha", top_condition="kaphakshaya"),
        ]
        return DistrictAggregateResponse(total_districts=len(demo), aggregates=demo, is_demo=True,
                                         data_provenance=PROVENANCE_DEMO)
    return DistrictAggregateResponse(
        total_districts=0, aggregates=[], is_demo=False, data_provenance=PROVENANCE_EMPTY,
        note="District/state is not captured in stored conditions, so district aggregates are unavailable.",
    )


@router.get("/probability-table", response_model=ProbabilityTableResponse)
def get_probability_table(
    request: Request,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("AggregateData", "read")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """P(biomedical | traditional) from conditions that carry both codings."""
    _audited(request, db, principal, audit_logger, "probability-table")
    k = get_settings().MIN_CELL_SIZE

    joint = (
        db.query(
            ClinicalCondition.source_term, ClinicalCondition.biomedicine_code,
            func.max(ClinicalCondition.biomedicine_display), func.count(ClinicalCondition.id),
        )
        .filter(ClinicalCondition.biomedicine_code.isnot(None))
        .group_by(ClinicalCondition.source_term, ClinicalCondition.biomedicine_code)
        .all()
    )
    if not joint:
        if _demo_allowed():
            return ProbabilityTableResponse(
                rows=[ProbabilityRow(
                    traditional_pattern="jwara (fever pattern)", traditional_system="Ayurveda",
                    biomedical_diagnosis="Fever (demo)", joint_count=350, pattern_total_count=420,
                    conditional_probability=round(350 / 420, 4),
                )],
                is_demo=True, data_provenance=PROVENANCE_DEMO,
            )
        return ProbabilityTableResponse(rows=[], is_demo=False, data_provenance=PROVENANCE_EMPTY, min_cell_size=k)

    totals: Dict[str, int] = defaultdict(int)
    for term, _code, _disp, count in joint:
        totals[term] += count
    system_of = _systems_for(db, list(totals))
    rows: List[ProbabilityRow] = []
    suppressed = 0
    for term, code, display, count in joint:
        if count < k or totals[term] < k:
            suppressed += 1
            continue
        rows.append(ProbabilityRow(
            traditional_pattern=term, traditional_system=system_of.get(term, "Other"),
            biomedical_diagnosis=f"{display or ''} ({code})".strip(), joint_count=count,
            pattern_total_count=totals[term], conditional_probability=round(count / totals[term], 4),
        ))
    rows.sort(key=lambda r: (r.traditional_pattern, -r.conditional_probability))
    return ProbabilityTableResponse(rows=rows, is_demo=_stored_provenance(db)[0], data_provenance=_stored_provenance(db)[1],
                                    min_cell_size=k, suppressed_groups=suppressed)


@router.get("/encounter-trends", response_model=EncounterTrendsResponse)
def get_encounter_trends(
    request: Request,
    days: int = Query(30, ge=1, le=90),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_permission("AggregateData", "read")),
    audit_logger: AuditLogger = Depends(get_audit_logger),
):
    """Recorded conditions per day by system for the last N days. Days below the cell size are zeroed."""
    _audited(request, db, principal, audit_logger, "encounter-trends")
    k = get_settings().MIN_CELL_SIZE
    today = datetime.date.today()
    start = today - datetime.timedelta(days=days - 1)

    rows = (
        db.query(func.date(ClinicalCondition.created_at), ClinicalCondition.source_term, func.count(ClinicalCondition.id))
        .filter(func.date(ClinicalCondition.created_at) >= start.isoformat())
        .group_by(func.date(ClinicalCondition.created_at), ClinicalCondition.source_term)
        .all()
    )
    if not rows and _demo_allowed():
        demo = [
            TrendDay(date=(today - datetime.timedelta(days=i)).isoformat(), total_encounters=40,
                     ayurveda_count=25, siddha_count=8, unani_count=5, other_count=2)
            for i in range(days - 1, -1, -1)
        ]
        return EncounterTrendsResponse(days_tracked=days, trends=demo, is_demo=True, data_provenance=PROVENANCE_DEMO)

    system_of = _systems_for(db, sorted({r[1] for r in rows}))
    per_day: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for day, term, count in rows:
        per_day[str(day)][system_of.get(term, "Other")] += count

    trends: List[TrendDay] = []
    suppressed_days = 0
    for i in range(days - 1, -1, -1):
        d = (today - datetime.timedelta(days=i)).isoformat()
        counts = per_day.get(d, {})
        total = sum(counts.values())
        if 0 < total < k:
            suppressed_days += 1
            trends.append(TrendDay(date=d, total_encounters=0, ayurveda_count=0, siddha_count=0,
                                   unani_count=0, other_count=0))
            continue
        def shown(n: int) -> int:
            return n if n >= k else 0
        trends.append(TrendDay(
            date=d, total_encounters=total, ayurveda_count=shown(counts.get("Ayurveda", 0)),
            siddha_count=shown(counts.get("Siddha", 0)), unani_count=shown(counts.get("Unani", 0)),
            other_count=shown(counts.get("Other", 0)),
        ))
    return EncounterTrendsResponse(
        days_tracked=days, trends=trends, is_demo=_stored_provenance(db)[0] if rows else False,
        data_provenance=_stored_provenance(db)[1] if rows else PROVENANCE_EMPTY, min_cell_size=k, suppressed_days=suppressed_days,
    )
