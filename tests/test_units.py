"""Unit tests for smaller modules: key CLI, hash index, seed loader, client IP, Bundle validation."""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

from db.base import Base
from db.models import ClinicalHistoryItem, DoctorPatientConnection, TerminologyConcept
from db.seed import _main as seed_main
from db.seed import seed_demo_data, seed_terminology
from fhir_tools.validation import validate_bundle
from indexing.hash_index import TerminologyHashIndex
from security import manage_keys
from security.netutil import get_client_ip


# ── key management CLI ───────────────────────────────────────────────────────

def test_cli_create_list_revoke_and_verify(capsys):
    assert manage_keys.main(["create", "--name", "cli-key", "--role", "researcher", "--expires-in-days", "30"]) == 0
    out = capsys.readouterr().out
    key = next(line.split(":", 1)[1].strip() for line in out.splitlines() if line.startswith("key    :"))
    key_id = next(line.split(":", 1)[1].strip() for line in out.splitlines() if line.startswith("key id"))
    assert key.startswith("ayk_") and "not shown again" in out

    assert manage_keys.main(["list"]) == 0
    assert key_id in capsys.readouterr().out
    assert manage_keys.main(["revoke", key_id]) == 0
    assert manage_keys.main(["revoke", "no-such-id"]) == 1
    assert manage_keys.main(["verify-audit"]) == 0
    assert "ok=True" in capsys.readouterr().out


def test_cli_rejects_unknown_role():
    with pytest.raises(SystemExit):
        manage_keys.main(["create", "--name", "x", "--role", "superuser"])


# ── hash index ───────────────────────────────────────────────────────────────

@pytest.fixture()
def index_file(tmp_path):
    f = tmp_path / "data.json"
    f.write_text(json.dumps([
        {"term": "kAsaH", "english": "cough", "tm2_code": "SL41 (EA-3)", "system": "Ayurveda"},
        {"term": "jvaraH", "english": "fever", "tm2_code": "EA-4", "system": "Ayurveda"},
        {"term": "  spaced   term ", "english": "x", "tm2_code": "", "system": "Unani"},
    ]), encoding="utf-8")
    return f


def test_hash_index_exact_lookups_are_case_insensitive(index_file):
    idx = TerminologyHashIndex(index_file)
    assert len(idx) == 3
    assert idx.lookup_source_term("KASAH")[0]["display_name"] == "cough"
    assert idx.lookup_display("Fever")[0]["source_term"] == "jvaraH"
    assert idx.lookup_source_term("") == [] and idx.lookup_display(None) == []
    assert idx.lookup_source_term("spaced term")  # whitespace normalised on load


def test_hash_index_distinguishes_namaste_code_from_tm2_code(index_file):
    idx = TerminologyHashIndex(index_file)
    cough, fever = idx.lookup_source_term("kAsaH")[0], idx.lookup_source_term("jvaraH")[0]
    assert (cough["namaste_code"], cough["tm2_code"], cough["mapping_status"]) == ("EA-3", "SL41", "verified")
    assert (fever["namaste_code"], fever["tm2_code"], fever["mapping_status"]) == ("EA-4", None, "unmapped")
    assert idx.lookup_tm2("sl41") and idx.lookup_tm2("ea-4")  # both are findable by code
    assert idx.get("kasah")["source_term"] == "kAsaH" and idx.get("zzz") is None and idx.get("") is None


def test_hash_index_survives_missing_file(tmp_path):
    assert len(TerminologyHashIndex(tmp_path / "missing.json")) == 0


def test_get_hash_index_builds_on_demand(monkeypatch):
    from api import dependencies

    monkeypatch.setattr(dependencies._app_state, "_hash_index", None)
    assert len(dependencies.get_hash_index()) > 1000


# ── seed loader ──────────────────────────────────────────────────────────────

@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as s:
        yield s


def test_seed_terminology_loads_once_and_marks_status_by_genuine_tm2(session, index_file):
    assert seed_terminology(session, index_file) == 3
    assert seed_terminology(session, index_file) == 0  # only when the table is empty
    rows = {r.source_term: r for r in session.query(TerminologyConcept)}
    assert rows["kAsaH"].mapping_status == "verified" and rows["jvaraH"].mapping_status == "unmapped"
    assert rows["jvaraH"].mapping_relationship == "not-mapped"
    assert rows["kAsaH"].source_version is None  # never invented


def test_seed_terminology_handles_missing_file(session, tmp_path):
    assert seed_terminology(session, tmp_path / "nope.json") == 0


def test_seed_demo_data_is_idempotent(session):
    seed_demo_data(session)
    seed_demo_data(session)
    assert session.query(DoctorPatientConnection).count() == 4
    assert session.query(ClinicalHistoryItem).count() == 3


def test_seed_cli_usage_error(capsys):
    assert seed_main(["db.seed"]) == 2
    assert "usage" in capsys.readouterr().out


# ── client address ───────────────────────────────────────────────────────────

def _request(headers=None, client=("10.0.0.5", 1234)):
    scope = {"type": "http", "method": "GET", "path": "/", "query_string": b"", "client": client,
             "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]}
    return Request(scope)


class _Cfg:
    def __init__(self, trust):
        self.TRUST_PROXY_HEADERS = trust


def test_forwarded_header_is_ignored_unless_trusted(monkeypatch):
    req = _request({"X-Forwarded-For": "203.0.113.9, 10.0.0.1"})
    monkeypatch.setattr("security.netutil.get_settings", lambda: _Cfg(False))
    assert get_client_ip(req) == "10.0.0.5"  # spoofable header not trusted by default
    monkeypatch.setattr("security.netutil.get_settings", lambda: _Cfg(True))
    assert get_client_ip(req) == "203.0.113.9"
    assert get_client_ip(_request()) == "10.0.0.5"
    assert get_client_ip(_request(client=None)) == "unknown"


# ── Bundle validation paths ──────────────────────────────────────────────────

def _bundle(*resources, **top):
    entries = [{"fullUrl": f"{r.get('resourceType')}/{i}", "resource": r} for i, r in enumerate(resources)]
    return {"resourceType": "Bundle", "type": "collection", "entry": entries, **top}


def _errors(bundle):
    return [e.message for e in validate_bundle(bundle).errors]


def _warnings(bundle):
    return [w.message for w in validate_bundle(bundle).warnings]


def test_bundle_level_errors():
    assert any("must be 'Bundle'" in m for m in _errors({"resourceType": "Patient"}))
    assert any("type is required" in m for m in _errors({"resourceType": "Bundle", "entry": [{"resource": {"resourceType": "Patient", "id": "1"}}]}))
    assert any("at least one entry" in m for m in _errors({"resourceType": "Bundle", "type": "collection"}))
    dup = _bundle({"resourceType": "Patient", "id": "1"}, {"resourceType": "Patient", "id": "2"})
    dup["entry"][1]["fullUrl"] = dup["entry"][0]["fullUrl"]
    assert any("Duplicate fullUrl" in m for m in _errors(dup))


def test_entry_level_errors():
    assert any("has no resource" in m for m in _errors({"resourceType": "Bundle", "type": "collection", "entry": [{}]}))
    assert any("missing resourceType" in m for m in _errors(_bundle({"id": "x"})))


def test_resource_specific_rules():
    assert any("Encounter.status" in m for m in _errors(_bundle({"resourceType": "Encounter"})))
    assert any("Observation.status" in m for m in _errors(_bundle({"resourceType": "Observation", "code": {"coding": []}})))
    assert any("Observation.code" in m for m in _errors(_bundle({"resourceType": "Observation", "status": "final"})))
    bad_coding = _bundle({"resourceType": "Observation", "status": "final", "code": {"coding": [{"display": "x"}]}})
    assert any("Coding.system is required" in m for m in _errors(bad_coding))
    assert any("Coding.code is required" in m for m in _errors(bad_coding))
    assert any("Condition.subject" in m for m in _errors(_bundle({"resourceType": "Condition"})))


def test_warnings_do_not_reject():
    b = _bundle({"resourceType": "Patient"}, {"resourceType": "Medication"},
                {"resourceType": "Condition", "subject": {"reference": "Patient/zzz"},
                 "code": {"coding": [{"system": "http://example.org/other", "code": "c"}]}})
    result = validate_bundle(b)
    assert result.valid
    text = " ".join(w.message for w in result.warnings)
    assert "Patient.id is recommended" in text and "not in the supported" in text
    assert "not found among Patient" in text and "not in the standard set" in text
    assert any("strongly recommended" in m for m in _warnings(_bundle({"resourceType": "Condition", "subject": {"reference": "Patient/1"}})))
    assert any("empty" in m for m in _warnings(_bundle({"resourceType": "Condition", "subject": {"reference": "Patient/1"}, "code": {"coding": []}})))


def test_operation_outcome_rendering():
    outcome = validate_bundle({"resourceType": "Bundle", "type": "x", "entry": [{"resource": {"resourceType": "Encounter"}}]}).to_fhir_operation_outcome()
    assert outcome["resourceType"] == "OperationOutcome"
    assert {i["severity"] for i in outcome["issue"]} >= {"error"}


# ── WHO fallback gating ──────────────────────────────────────────────────────

def test_who_mock_fallback_is_flagged_demo_when_enabled(client):
    body = client.post("/$translate", json={"source_code": "TM2.001"}).json()
    assert body["demo_data"] is True and body["confidence"] == 0.0
    assert body["mapping_source"] == "demo-sample-unverified"


def test_who_mock_fallback_is_off_without_demo_data(client, monkeypatch):
    class _NoDemo:
        demo_data_enabled = False
        WHO_USE_MOCK = True

    monkeypatch.setattr("api.routes.translate.get_settings", lambda: _NoDemo())
    assert client.post("/$translate", json={"source_code": "TM2.001"}).status_code == 404


def test_who_fallback_never_matches_on_substrings(client):
    # "cough" is part of a mock title ("Cough in Traditional Medicine") but only exact matches count
    assert client.post("/$translate", json={"source_code": "Traditional Medicine"}).status_code == 404
