"""Regression tests for the Phase 3 Bundle / resolver fixes."""

from api.main import app
from api.validators.icd11_rule_validator import ICD11RuleValidator
from db.lookup import resolve_concept, transliteration_variants
from db.session import SessionLocal
from security.audit_logger import get_audit_logger
from tests.conftest import valid_bundle

NAMASTE = "http://namaste.ayush.gov.in"


def _double_code(client, term):
    return client.post(
        "/fhir/problem-list/double-code",
        json={"patient_id": "p-fix", "source_term": term, "persist": False},
    )


# ── resolver ──────────────────────────────────────────────────────────────
def test_resolver_finds_transliteration_variant():
    with SessionLocal() as db:
        res = resolve_concept(db, "kasa")
    assert res.concept is not None and res.concept.source_term == "kAsaH"
    assert res.matched_by == "transliteration" and not res.ambiguous


def test_resolver_exact_is_case_insensitive():
    with SessionLocal() as db:
        assert resolve_concept(db, "KASAH").concept is not None


def test_resolver_refuses_to_guess_on_ambiguity():
    with SessionLocal() as db:
        res = resolve_concept(db, "aiyam")
    assert res.ambiguous and res.concept is None and len(res.candidates) > 1


def test_resolver_ignores_icd10_rows_and_unknowns():
    with SessionLocal() as db:
        assert resolve_concept(db, "K80").concept is None  # ICD-10 list, not NAMASTE
        assert resolve_concept(db, "zzzqqq").concept is None
        assert resolve_concept(db, "").concept is None


def test_transliteration_variants():
    assert "kasah" in transliteration_variants("kasa")
    assert "kasa" in transliteration_variants("kāsah")


# ── double-coding output ─────────────────────────────────────────────────
def test_double_code_uses_system_uri_not_category(client):
    body = _double_code(client, "kasa").json()
    assert body["concept_found"] is True
    first = body["condition"]["code"]["coding"][0]
    assert first["system"] == NAMASTE  # was "Ayurveda" before the fix


def test_double_code_does_not_invent_versions(client):
    body = _double_code(client, "kasa").json()
    tags = {t["system"] for t in body["condition"]["meta"]["tag"]}
    assert "http://id.who.int/icd/release/11/mms/meta/version" not in tags  # tm2 version was invented as 2024-01
    # nothing is defaulted: the caller supplied no mapping version and the stored concept has none
    mapping_version_tag = "http://namaste.ayush.gov.in/meta/mapping-version"
    assert mapping_version_tag not in tags


def test_double_code_ambiguous_term_is_not_mapped_and_warns(client):
    body = _double_code(client, "aiyam").json()
    assert body["concept_found"] is False
    assert body["tm2_mapped"] is False
    assert any("matches" in w["message"] for w in body["warnings"])


def test_translate_ambiguous_term_is_409_with_candidates(client):
    r = client.post("/$translate", json={"source_code": "aiyam"})
    assert r.status_code == 409
    assert len(r.json()["detail"]["candidates"]) > 1


# ── ICD-11 validator ─────────────────────────────────────────────────────
def test_warning_rule_does_not_mask_later_error_rule():
    v = ICD11RuleValidator()
    # bad prefix (warning rule) AND empty display (error rule): must be invalid
    res = v.evaluate(code="ZZZ-9", display="", system=NAMASTE)
    assert res.valid is False and res.rule_id == "DEV-ICD11-002"


def test_all_codings_are_validated_not_just_first(client):
    b = valid_bundle()
    b["entry"][1]["resource"]["code"]["coding"].append({"system": NAMASTE, "code": "x", "display": ""})
    assert client.post("/fhir/Bundle", json=b).status_code == 422


# ── ingest status handling ───────────────────────────────────────────────
def test_condition_status_comes_from_sender(client):
    b = valid_bundle()
    b["entry"][0]["resource"]["id"] = "p-status"
    cond = b["entry"][1]["resource"]
    cond["subject"] = {"reference": "Patient/p-status"}
    cond["clinicalStatus"] = {"coding": [{"code": "resolved"}]}
    assert client.post("/fhir/Bundle", json=b).status_code == 201
    items = client.get("/fhir/problem-list/p-status").json()
    assert items[0]["clinical_status"] == "resolved"
    assert items[0]["verification_status"] == "unknown"  # not supplied -> not assumed "confirmed"


# ── reference check ──────────────────────────────────────────────────────
def test_patient_reference_must_match_exactly(client):
    b = valid_bundle()
    b["entry"][0]["resource"]["id"] = "15"
    b["entry"][0]["fullUrl"] = "Patient/15"
    b["entry"][1]["resource"]["subject"] = {"reference": "Patient/5"}  # endswith("15")-style false match
    r = client.post("/fhir/Bundle", json=b)
    assert r.status_code == 201
    assert any("not found among Patient" in w for w in r.json()["validation"]["warnings"])


# ── audit fail-closed ────────────────────────────────────────────────────
class _BrokenAudit:
    def log(self, *a, **k):
        return None


def test_write_is_refused_when_audit_cannot_be_recorded(client):
    app.dependency_overrides[get_audit_logger] = lambda: _BrokenAudit()
    try:
        b = valid_bundle()
        b["id"] = "bundle-audit-fail"
        r = client.post("/fhir/Bundle", json=b)
    finally:
        app.dependency_overrides.pop(get_audit_logger, None)
    assert r.status_code == 503
    # and nothing was stored under that id
    from db.models import FHIRBundle
    with SessionLocal() as db:
        assert db.query(FHIRBundle).filter_by(bundle_id="bundle-audit-fail").count() == 0


def test_simple_bundle_route_rejects_bundle_without_conditions(client):
    b = {"resourceType": "Bundle", "type": "collection",
         "entry": [{"resource": {"resourceType": "Patient", "id": "p9"}}]}
    r = client.post("/Bundle", json={"bundle": b})
    assert r.status_code == 422
