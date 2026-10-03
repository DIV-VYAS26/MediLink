"""
Conformance of everything the service publishes, checked against the official FHIR R4B models
(fhir.resources.R4B) plus rules those models cannot express (unique codes, honest provenance).

Not covered here, and still open (see docs/PRODUCTION_CHECKLIST.md Phase 6): validation against the
NRCeS/ABDM implementation-guide profiles, which needs the HL7 validator and the IG package.
"""
import re

import pytest
from fhir.resources.R4B.bundle import Bundle
from fhir.resources.R4B.capabilitystatement import CapabilityStatement
from fhir.resources.R4B.codesystem import CodeSystem
from fhir.resources.R4B.conceptmap import ConceptMap
from fhir.resources.R4B.condition import Condition
from fhir.resources.R4B.operationoutcome import OperationOutcome
from fhir.resources.R4B.parameters import Parameters
from fhir.resources.R4B.valueset import ValueSet

from api.services.terminology_view import NAMASTE_SYSTEM_URI, TM2_SYSTEM_URI, publishable_namaste
from db.codes import clean_text, parse_source_code
from db.session import SessionLocal
from tests.conftest import valid_bundle

CODE_PATTERN = re.compile(r"^[^\s]+(\s[^\s]+)*$")  # FHIR "code" datatype


@pytest.fixture(scope="module")
def sample():
    """A published concept WITH a genuine TM2 code and one with only a NAMASTE code."""
    with SessionLocal() as db:
        items = publishable_namaste(db).items
    mapped = next(c for c in items if c.tm2_code)
    unmapped = next(c for c in items if not c.tm2_code)
    return {"mapped": mapped, "unmapped": unmapped}


def _ok(model, data):
    return model.parse_obj(data)


# ── resources validate against R4B ───────────────────────────────────────────

def test_condition_and_bundle_from_double_coding_validate(client):
    body = client.post(
        "/fhir/problem-list/double-code", json={"patient_id": "pc", "source_term": "kasa", "persist": False}
    ).json()
    _ok(Condition, body["condition"])
    _ok(Bundle, body["bundle"])


def test_codesystems_validate(client):
    _ok(CodeSystem, client.get("/fhir/CodeSystem/namaste-ayush").json())
    _ok(CodeSystem, client.get("/fhir/CodeSystem/icd11-tm2").json())
    _ok(Bundle, client.get("/fhir/CodeSystem").json())


def test_conceptmaps_validate(client):
    _ok(ConceptMap, client.get("/fhir/ConceptMap/namaste-to-icd11-tm2").json())
    _ok(ConceptMap, client.get("/fhir/ConceptMap/icd11-tm2-to-namaste").json())
    _ok(Bundle, client.get("/fhir/ConceptMap").json())


def test_valuesets_validate(client):
    _ok(ValueSet, client.get("/fhir/ValueSet/namaste-ayush").json())
    _ok(ValueSet, client.get("/fhir/ValueSet/$expand", params={"filter": "kasa"}).json())
    _ok(ValueSet, client.get("/fhir/$expand", params={"q": "kasa"}).json())
    _ok(Bundle, client.get("/fhir/ValueSet").json())


def test_capability_statement_validates(client):
    _ok(CapabilityStatement, client.get("/metadata").json())


def test_error_bodies_validate_as_operation_outcome(client):
    for resp in (
        client.post("/fhir/Bundle", json={"resourceType": "Bundle", "type": "transaction", "entry": []}),
        client.get("/fhir/CodeSystem/$lookup", params={"code": "no-such-code"}),
        client.get("/fhir/does-not-exist"),
        client.post("/fhir/ConceptMap/$translate", json={"resourceType": "Parameters", "parameter": []}),
    ):
        assert resp.status_code >= 400
        _ok(OperationOutcome, resp.json())


def test_operation_outputs_validate_as_parameters(client, sample):
    code = sample["mapped"].code
    for resp in (
        client.get("/fhir/CodeSystem/$lookup", params={"code": code}),
        client.get("/fhir/CodeSystem/$validate-code", params={"code": code}),
        client.get("/fhir/ValueSet/$validate-code", params={"code": code}),
        client.get("/fhir/ConceptMap/$translate", params={"code": code}),
    ):
        assert resp.status_code == 200, resp.text
        _ok(Parameters, resp.json())


# ── CodeSystem content rules ─────────────────────────────────────────────────

def test_namaste_codesystem_codes_are_unique_valid_and_ayush_only(client):
    cs = client.get("/fhir/CodeSystem/namaste-ayush").json()
    codes = [c["code"] for c in cs["concept"]]
    assert len(codes) == len(set(codes)) == cs["count"] > 1000
    assert all(CODE_PATTERN.match(c) and c != "-" for c in codes)
    systems = {p["valueString"] for c in cs["concept"] for p in c["property"] if p["code"] == "system_category"}
    assert systems <= {"Ayurveda", "Siddha", "Unani"}  # no ICD-10 rows


def test_codesystem_is_marked_fragment_and_says_what_was_left_out(client):
    cs = client.get("/fhir/CodeSystem/namaste-ayush").json()
    assert cs["content"] == "fragment"
    assert "not listed" in cs["description"] and "not unique" in cs["description"]


def test_single_tradition_view_is_a_fragment(client):
    cs = client.get("/fhir/CodeSystem/namaste-ayush", params={"system": "Unani"}).json()
    assert cs["content"] == "fragment" and cs["count"] > 0
    assert all(
        p["valueString"] == "Unani" for c in cs["concept"] for p in c["property"] if p["code"] == "system_category"
    )


def test_tm2_codesystem_has_no_invented_titles_and_credits_who(client):
    cs = client.get("/fhir/CodeSystem/icd11-tm2").json()
    assert cs["content"] == "fragment" and cs["count"] > 100
    assert all(set(c) == {"code"} for c in cs["concept"])  # no display: WHO titles are not loaded
    assert "World Health Organization" in cs["copyright"] and "CC" not in cs["copyright"][:0]
    assert "Creative Commons" in cs["copyright"] and "do not originate from WHO" in cs["copyright"]
    assert "ICD-11 TM2 Code" not in str(cs)  # the old placeholder text


# ── honest provenance ────────────────────────────────────────────────────────

def test_publisher_is_not_attributed_to_the_ministry_or_who(client):
    for path in ("/fhir/CodeSystem/namaste-ayush", "/fhir/CodeSystem/icd11-tm2",
                 "/fhir/ConceptMap/namaste-to-icd11-tm2", "/fhir/ValueSet/namaste-ayush", "/metadata"):
        publisher = client.get(path).json()["publisher"]
        assert "unofficial" in publisher.lower(), path


def test_no_invented_versions(client):
    cs = client.get("/fhir/CodeSystem/namaste-ayush").json()
    assert cs["version"].startswith("unversioned+")  # no release id supplied: hash of the loaded data
    tm2 = client.get("/fhir/CodeSystem/icd11-tm2").json()
    assert "version" not in tm2  # WHO release unknown: not claimed
    assert "2024" not in str(client.get("/metadata").json())
    versions = client.get("/terminology/versions").json()
    assert versions["who_icd11_release"] is None and versions["namaste_dataset_version"].startswith("unversioned+")


def test_resources_are_draft_until_approved(client):
    assert client.get("/fhir/CodeSystem/namaste-ayush").json()["status"] == "draft"


# ── ConceptMap content rules ─────────────────────────────────────────────────

def test_conceptmap_lists_only_genuinely_mapped_concepts(client, sample):
    cm = client.get("/fhir/ConceptMap/namaste-to-icd11-tm2").json()
    elements = cm["group"][0]["element"]
    assert 100 < len(elements) < 1500  # about 11% of the data carries a TM2 code, not all of it
    codes = {e["code"] for e in elements}
    assert sample["mapped"].code in codes and sample["unmapped"].code not in codes
    assert all(t["equivalence"] != "unmatched" for e in elements for t in e["target"])
    assert "unmapped" not in cm["group"][0]


def test_reverse_conceptmap_has_unique_source_codes(client):
    elements = client.get("/fhir/ConceptMap/icd11-tm2-to-namaste").json()["group"][0]["element"]
    assert len({e["code"] for e in elements}) == len(elements) > 100


def test_reverse_conceptmap_groups_several_namaste_concepts_under_one_tm2_code(monkeypatch):
    """Synthetic data: two published concepts sharing a TM2 code become one element with two targets."""
    import api.routes.fhir.conceptmap as cmap
    from api.services.terminology_view import Publishable, PubConcept

    def concept(code, tm2):
        return PubConcept(code=code, display=code, definition=None, system_category="Ayurveda", source_term=code,
                          english=code, namaste_code=code, tm2_code=tm2, mapping_status="verified",
                          mapping_relationship="equivalent", biomedicine_code=None, biomedicine_display=None,
                          source_version=None)

    fake = Publishable(items=[concept("a1", "SX1"), concept("a2", "SX1"), concept("b1", "SX2")])
    monkeypatch.setattr(cmap, "publishable_namaste", lambda db, system_filter=None: fake)
    elements = cmap._build_reverse(db=None)["group"][0]["element"]
    by_code = {e["code"]: [t["code"] for t in e["target"]] for e in elements}
    assert by_code == {"SX1": ["a1", "a2"], "SX2": ["b1"]}


def test_error_detail_is_machine_readable_and_schema_valid(client):
    r = client.get("/fhir/CodeSystem/$lookup", params={"code": "no-such-code"})
    body = r.json()
    assert body["issue"][0]["details"]["coding"][0]["code"] == "code_not_found"
    _ok(OperationOutcome, body)


# ── $lookup / $validate-code ─────────────────────────────────────────────────

def test_lookup_returns_display_and_properties(client, sample):
    body = client.get("/fhir/CodeSystem/$lookup", params={"code": sample["mapped"].code}).json()
    names = {p["name"] for p in body["parameter"]}
    assert {"name", "display", "property"} <= names
    props = {pt["part"][0]["valueCode"]: pt["part"][1]["valueString"] for pt in body["parameter"] if pt["name"] == "property"}
    assert props["tm2_code"] == sample["mapped"].tm2_code and props["mapping_status"]


def test_lookup_is_exact_and_case_sensitive(client, sample):
    c = sample["mapped"].code
    assert client.get("/fhir/CodeSystem/$lookup", params={"code": c.swapcase()}).status_code == 404 or c.swapcase() == c
    assert client.get("/fhir/CodeSystem/$lookup", params={"code": "definitely-not-a-code"}).status_code == 404
    assert client.get("/fhir/CodeSystem/$lookup", params={"system": "urn:other", "code": c}).status_code == 400
    assert client.get("/fhir/CodeSystem/$lookup", params={"system": TM2_SYSTEM_URI, "code": "SL41"}).status_code == 400


def test_lookup_post_with_parameters_body(client, sample):
    body = {"resourceType": "Parameters", "parameter": [
        {"name": "system", "valueUri": NAMASTE_SYSTEM_URI}, {"name": "code", "valueCode": sample["mapped"].code}]}
    assert client.post("/fhir/CodeSystem/$lookup", json=body).status_code == 200


def _result(resp):
    return next(p["valueBoolean"] for p in resp.json()["parameter"] if p["name"] == "result")


def test_validate_code_cases(client, sample):
    c = sample["mapped"]
    assert _result(client.get("/fhir/CodeSystem/$validate-code", params={"code": c.code})) is True
    assert _result(client.get("/fhir/CodeSystem/$validate-code", params={"code": c.code, "display": c.display})) is True
    bad = client.get("/fhir/CodeSystem/$validate-code", params={"code": c.code, "display": "something else"})
    assert _result(bad) is False
    assert _result(client.get("/fhir/CodeSystem/$validate-code", params={"code": "nope"})) is False
    assert _result(client.get("/fhir/CodeSystem/$validate-code", params={"system": "urn:x", "code": c.code})) is False
    assert client.get("/fhir/CodeSystem/$validate-code").status_code in (400, 422)


def test_validate_code_tm2_membership(client, sample):
    assert _result(client.get("/fhir/CodeSystem/$validate-code",
                              params={"system": TM2_SYSTEM_URI, "code": sample["mapped"].tm2_code})) is True
    assert _result(client.get("/fhir/CodeSystem/$validate-code",
                              params={"system": TM2_SYSTEM_URI, "code": "ZZ99"})) is False


def test_valueset_validate_code_and_unknown_valueset(client, sample):
    assert _result(client.get("/fhir/ValueSet/$validate-code", params={"code": sample["mapped"].code})) is True
    assert client.get("/fhir/ValueSet/$validate-code", params={"url": "urn:unknown", "code": "x"}).status_code == 404
    assert client.get("/fhir/ValueSet/$expand", params={"url": "urn:unknown"}).status_code == 404


# ── ValueSet $expand ─────────────────────────────────────────────────────────

def test_expand_paging_and_filter(client):
    first = client.get("/fhir/ValueSet/$expand", params={"count": 5, "offset": 0}).json()["expansion"]
    second = client.get("/fhir/ValueSet/$expand", params={"count": 5, "offset": 5}).json()["expansion"]
    assert len(first["contains"]) == 5 and first["total"] == second["total"] > 1000
    assert not {c["code"] for c in first["contains"]} & {c["code"] for c in second["contains"]}
    filtered = client.get("/fhir/ValueSet/$expand", params={"filter": "cough", "count": 50}).json()["expansion"]
    assert 0 < filtered["total"] < first["total"]
    assert client.get("/fhir/ValueSet/$expand", params={"count": 0}).status_code == 422


def test_expand_entries_use_proper_extensions_and_no_placeholders(client):
    contains = client.get("/fhir/ValueSet/$expand", params={"count": 50}).json()["expansion"]["contains"]
    assert all("url" in e and "valueString" in e for c in contains for e in c["extension"])
    assert "__unmapped__" not in str(contains)


# ── $translate ───────────────────────────────────────────────────────────────

def _translate(client, **params):
    return client.get("/fhir/ConceptMap/$translate", params=params)


def test_translate_mapped_concept_returns_genuine_tm2_code(client, sample):
    body = _translate(client, code=sample["mapped"].code).json()
    assert _result(_translate(client, code=sample["mapped"].code)) is True
    match = next(p for p in body["parameter"] if p["name"] == "match")
    concept = next(pt["valueCoding"] for pt in match["part"] if pt["name"] == "concept")
    assert concept == {"system": TM2_SYSTEM_URI, "code": sample["mapped"].tm2_code}  # no invented display
    assert {e["url"].rsplit("/", 1)[1] for e in match["extension"]} == {"mapping-status", "mapping-relationship"}


def test_translate_namaste_only_concept_is_reported_unmapped(client, sample):
    r = _translate(client, code=sample["unmapped"].code)
    assert _result(r) is False
    message = next(p["valueString"] for p in r.json()["parameter"] if p["name"] == "message")
    assert "no ICD-11 TM2 mapping" in message and "No mapping was invented" in message


def test_translate_reverse_direction(client, sample):
    r = _translate(client, code=sample["mapped"].tm2_code, system=TM2_SYSTEM_URI, targetsystem=NAMASTE_SYSTEM_URI)
    assert _result(r) is True
    codes = [
        pt["valueCoding"]["code"] for p in r.json()["parameter"] if p["name"] == "match"
        for pt in p["part"] if pt["name"] == "concept"
    ]
    assert sample["mapped"].code in codes
    rev = _translate(client, code=sample["mapped"].tm2_code, system=NAMASTE_SYSTEM_URI, reverse="true")
    assert _result(rev) is True  # reverse=true flips the direction


def test_translate_accepts_parameters_and_legacy_bodies(client, sample):
    params = {"resourceType": "Parameters", "parameter": [
        {"name": "coding", "valueCoding": {"system": NAMASTE_SYSTEM_URI, "code": sample["mapped"].code}},
        {"name": "targetsystem", "valueUri": TM2_SYSTEM_URI}]}
    assert _result(client.post("/fhir/ConceptMap/$translate", json=params)) is True
    assert _result(client.post("/fhir/$translate", json={"code": sample["mapped"].code, "target": TM2_SYSTEM_URI})) is True


def test_translate_outputs_only_standard_parameter_names(client, sample):
    names = {p["name"] for p in _translate(client, code=sample["mapped"].code).json()["parameter"]}
    assert names <= {"result", "message", "match"}
    for resp in (_translate(client, code=sample["unmapped"].code), _translate(client, code="aiyam")):
        assert {p["name"] for p in resp.json()["parameter"]} <= {"result", "message", "match"}


def test_translate_refuses_ambiguous_and_unknown_input(client):
    amb = _translate(client, code="aiyam")
    assert _result(amb) is False
    assert "different NAMASTE concepts" in next(p["valueString"] for p in amb.json()["parameter"] if p["name"] == "message")
    assert _result(_translate(client, code="zzzqqq")) is False
    assert _result(_translate(client, code="x", system="urn:other")) is False
    assert _translate(client).status_code == 422
    assert client.post("/fhir/ConceptMap/$translate", json={"code": ""}).status_code == 400
    assert client.post("/fhir/ConceptMap/$translate", content=b"not json").status_code == 400


def test_translate_never_infers_biomedicine_codes(client, sample):
    r = _translate(client, code=sample["mapped"].code, targetsystem="http://id.who.int/icd/release/11/mms/biomedical")
    assert _result(r) is False  # the data holds no authoritative biomedicine code


# ── other paths no longer overstate mappings ─────────────────────────────────

def test_expand_distinguishes_namaste_code_from_tm2_code(client, sample):
    results = client.get("/$expand", params={"q": sample["unmapped"].display, "limit": 50}).json()["results"]
    hit = next(r for r in results if r["source_term"] == (sample["unmapped"].source_term or sample["unmapped"].code))
    assert hit["namaste_code"] and hit["tm2_code"] is None and hit["mapping_status"] == "unmapped"


def test_translate_reports_namaste_only_concepts_as_unmapped(client, sample):
    body = client.post("/$translate", json={"source_code": sample["unmapped"].code}).json()
    assert body["tm2_code"] is None and body["mapping_status"] == "unmapped" and body["confidence"] == 0.0
    assert body["namaste_code"]


def test_double_coding_adds_tm2_coding_only_when_genuine(client, sample):
    mapped = client.post("/fhir/problem-list/double-code", json={
        "patient_id": "pm", "source_term": sample["mapped"].code, "persist": False}).json()
    unmapped = client.post("/fhir/problem-list/double-code", json={
        "patient_id": "pu", "source_term": sample["unmapped"].code, "persist": False}).json()
    assert mapped["tm2_mapped"] is True and unmapped["tm2_mapped"] is False
    assert len(unmapped["condition"]["code"]["coding"]) == 1  # NAMASTE only


# ── building blocks ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,namaste,tm2", [
    ("SL41(EA-3)", "EA-3", "SL41"),
    ("SR10\xa0 (AAA-2.1)", "AAA-2.1", "SR10"),
    ("AA-1.2", "AA-1.2", None),
    ("  A ", "A", None),
    ("", None, None),
    (None, None, None),
])
def test_parse_source_code(raw, namaste, tm2):
    parsed = parse_source_code(raw)
    assert (parsed.namaste_code, parsed.icd11_tm2_code) == (namaste, tm2)


def test_clean_text():
    assert clean_text("  a \xa0 b\n c ") == "a b c"
    assert clean_text("   ") is None and clean_text(None) is None


def test_who_sync_never_records_mock_data():
    from etl.scheduler import WHOSyncScheduler

    result = WHOSyncScheduler().run_sync_job()
    assert result["status"] == "skipped_mock"
    with SessionLocal() as db:
        from db.models import CodeSystemVersion

        assert db.query(CodeSystemVersion).count() == 0


def test_valid_bundle_still_ingests_after_semantic_changes(client):
    b = valid_bundle()
    b["id"] = "conformance-ingest-1"
    assert client.post("/fhir/Bundle", json=b).status_code == 201
