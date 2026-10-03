"""ETL: ingestor, FHIR generator, WHO client and scheduler. Isolated databases, no network."""
import json

import httpx
import pytest
from fhir.resources.R4B.codesystem import CodeSystem
from fhir.resources.R4B.conceptmap import ConceptMap
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from db.base import Base
from db.models import CodeSystemVersion, TerminologyConcept, TerminologyMapping
from etl.fhir_generator import FHIRGenerator
from etl.namaste_ingestor import NamasteIngestor
from etl.scheduler import WHOSyncScheduler
from etl.who_sync import WHOAPIError, WHOICDClient

CSV = (
    "term,english,tm2_code,system\n"
    "  kAsaH ,  cough   disorder ,SL41\xa0(EA-3),Ayurveda\n"        # padded + NBSP + compound code
    "jvaraH,fever,EA-4,Ayurveda\n"                                    # NAMASTE-only code
    "jvaraH,fever,EA-4,Ayurveda\n"                                    # exact duplicate row
    "pitta,,EA-5,Ayurveda\n"                                          # no english
    ",,,\n"                                                           # blank row
    "vatha noi,deranged vata,AAA3.1,Siddha\n"
)


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as s:
        yield s


@pytest.fixture()
def csv_file(tmp_path):
    f = tmp_path / "raw.csv"
    f.write_text(CSV, encoding="utf-8")
    return str(f)


# ── ingestor ─────────────────────────────────────────────────────────────────

def test_read_csv_cleans_dedupes_and_drops_blank_rows(csv_file):
    df = NamasteIngestor().read_csv(csv_file)
    assert len(df) == 4  # blank row and exact duplicate removed
    row = df[df["source_term"] == "kAsaH"].iloc[0]
    assert row["display_name"] == "cough disorder"  # internal whitespace collapsed
    assert row["tm2_code"] == "SL41 (EA-3)"          # NBSP normalised


def test_read_csv_missing_file_and_latin1_fallback(tmp_path):
    with pytest.raises(FileNotFoundError):
        NamasteIngestor().read_csv(str(tmp_path / "nope.csv"))
    latin = tmp_path / "latin.csv"
    latin.write_bytes("term,english,tm2_code,system\ncaf\xe9,coffee,X-1,Ayurveda\n".encode("latin-1"))
    assert NamasteIngestor().read_csv(str(latin)).iloc[0]["source_term"] == "caf\xe9"


def test_missing_columns_get_defaults(tmp_path):
    f = tmp_path / "min.csv"
    f.write_text("term,english\nx,y\n", encoding="utf-8")
    row = NamasteIngestor().read_csv(str(f)).iloc[0]
    assert row["system"] == "Ayurveda" and row["tm2_code"] is None


def test_only_compound_codes_are_labelled_verified_mappings(csv_file):
    ing = NamasteIngestor()
    recs = {r["source_term"]: r for r in ing.parse_records(ing.read_csv(csv_file), source_version="v-test")}
    assert recs["kAsaH"]["mapping_status"] == "verified" and recs["kAsaH"]["mapping_relationship"] == "equivalent"
    assert recs["jvaraH"]["mapping_status"] == "unmapped" and recs["jvaraH"]["mapping_relationship"] == "not-mapped"
    assert all(r["biomedicine_code"] is None for r in recs.values())  # never fabricated
    assert recs["kAsaH"]["mapping_version"] == "v-test"


def test_validate_record_rules():
    ing = NamasteIngestor()
    assert ing.validate_record({"source_term": "a", "system": "Ayurveda"}) == []
    assert ing.validate_record({"system": "Ayurveda"})  # nothing to name the concept
    assert ing.validate_record({"source_term": "a"})  # no system
    assert any("biomedicine_code MUST be null" in e for e in
               ing.validate_record({"source_term": "a", "system": "x", "biomedicine_code": "MD12"}))


def test_persist_is_idempotent_and_builds_mappings_only_for_genuine_tm2(session, csv_file):
    ing = NamasteIngestor()
    records = ing.parse_records(ing.read_csv(csv_file))
    first = ing.persist_to_db(records, session)
    assert first["created_concepts"] == 4      # the four NAMASTE concepts
    assert first["created_mappings"] == 1      # only kAsaH has a genuine TM2 code
    tm2 = session.query(TerminologyConcept).filter_by(system_category="ICD-11-TM2").one()
    assert tm2.code == "SL41" and tm2.display == "SL41"  # no invented title
    assert session.query(TerminologyMapping).count() == 1

    second = ing.persist_to_db(records, session)
    assert second["created_concepts"] == 0 and second["created_mappings"] == 0
    assert session.query(TerminologyConcept).count() == 5  # 4 NAMASTE + 1 TM2 target, no duplicates


def test_persist_updates_changed_fields(session, csv_file):
    ing = NamasteIngestor()
    ing.persist_to_db(ing.parse_records(ing.read_csv(csv_file)), session)
    changed = ing.parse_records(ing.read_csv(csv_file), source_version="v2")
    stats = ing.persist_to_db(changed, session)
    assert stats["updated_concepts"] >= 1
    assert session.query(TerminologyConcept).filter_by(source_term="kAsaH").one().source_version == "v2"


def test_process_file_exports_json_and_optionally_persists(session, csv_file, tmp_path):
    out = tmp_path / "out" / "unified.json"
    result = NamasteIngestor().process_file(csv_file, str(out), db=session, source_version="v1")
    assert result["total_records"] == 4 and result["db_stats"]["created_concepts"] == 4
    data = json.loads(out.read_text(encoding="utf-8"))
    assert len(data) == 4 and "retrieved_at" in data[0]
    only_json = NamasteIngestor().process_file(csv_file, str(tmp_path / "j.json"))
    assert only_json["db_stats"] == {}


# ── FHIR generator ───────────────────────────────────────────────────────────

RECORDS = [
    {"term": "kAsaH", "english": "cough", "tm2_code": "SL41 (EA-3)", "system": "Ayurveda"},
    {"term": "jvaraH", "english": "fever", "tm2_code": "EA-4", "system": "Ayurveda"},
    {"term": "aiyam", "english": "humour a", "tm2_code": "AAC", "system": "Siddha"},
    {"term": "aiyam", "english": "humour b", "tm2_code": "ABC", "system": "Siddha"},   # shared code
    {"term": "-", "english": "placeholder", "tm2_code": "X-1", "system": "Unani"},     # unusable code
    {"term": "Cholelithiasis", "english": "gallstones", "tm2_code": "K80", "system": "ICD-10"},  # not AYUSH
]


def test_generator_follows_the_same_rules_as_the_api():
    gen = FHIRGenerator()
    cs = gen.generate_namaste_codesystem(RECORDS)
    codes = [c["code"] for c in cs["concept"]]
    assert codes == ["kAsaH", "jvaraH"]  # shared, placeholder and non-AYUSH rows are not listed
    assert cs["content"] == "fragment" and cs["status"] == "draft" and "version" not in cs
    assert "unofficial" in cs["publisher"] and "not listed" in cs["description"]
    CodeSystem.parse_obj(cs)


def test_generator_tm2_codesystem_and_conceptmap_use_only_genuine_codes():
    gen = FHIRGenerator()
    tm2 = gen.generate_icd11_tm2_codesystem(RECORDS)
    assert tm2["concept"] == [{"code": "SL41"}] and "copyright" in tm2
    CodeSystem.parse_obj(tm2)
    cm = gen.generate_namaste_tm2_conceptmap(RECORDS)
    elements = cm["group"][0]["element"]
    assert [(e["code"], e["target"][0]["code"]) for e in elements] == [("kAsaH", "SL41")]
    ConceptMap.parse_obj(cm)


def test_generator_version_only_when_supplied_and_empty_map_has_no_group():
    gen = FHIRGenerator({"version": "2025-02"})
    assert gen.generate_namaste_codesystem(RECORDS)["version"] == "2025-02"
    assert FHIRGenerator().generate_namaste_tm2_conceptmap([RECORDS[1]])["group"] == []


def test_generator_exports_three_files(tmp_path):
    paths = FHIRGenerator().export_fhir_resources(RECORDS, str(tmp_path / "fhir"))
    assert set(paths) == {"codesystem_namaste", "codesystem_icd11_tm2", "conceptmap_namaste_tm2"}
    for p in paths.values():
        assert json.loads(open(p, encoding="utf-8").read())["resourceType"] in ("CodeSystem", "ConceptMap")


# ── WHO client ───────────────────────────────────────────────────────────────

_REAL_HTTPX_CLIENT = httpx.Client  # captured once: patching twice must not wrap an earlier patch


def _patch_httpx(monkeypatch, handler):
    monkeypatch.setattr(
        "etl.who_sync.httpx.Client",
        lambda *a, **k: _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), timeout=k.get("timeout")),
    )


def _client(**kw):
    return WHOICDClient(base_url="https://who.test/mms", token_url="https://who.test/token", client_id="id",
                        client_secret="secret", use_mock=False, max_retries=3, **kw)


def test_mock_client_returns_sample_data_without_network():
    c = WHOICDClient(use_mock=True)
    assert c.authenticate() and c.fetch_tm2_chapter()["concepts"] and c.fetch_delta_sync("x")["has_changes"]


def test_real_client_authenticates_and_fetches(monkeypatch):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        assert request.headers["authorization"] == "Bearer tok"
        return httpx.Response(200, json={"concepts": [{"code": "SL41", "title": "Cough"}], "version": "r1"})

    _patch_httpx(monkeypatch, handler)
    c = _client()
    assert c.fetch_tm2_chapter("2024-01")["concepts"][0]["code"] == "SL41"
    c.fetch_delta_sync("2024-01")
    assert sum(u.endswith("/token") for u in seen) == 1  # the token was cached


def test_real_client_requires_credentials_and_reports_auth_failure(monkeypatch):
    with pytest.raises(WHOAPIError, match="Client ID"):
        WHOICDClient(use_mock=False, client_id="", client_secret="").authenticate()
    _patch_httpx(monkeypatch, lambda r: httpx.Response(401, text="nope"))
    with pytest.raises(WHOAPIError) as exc:
        _client().authenticate()
    assert exc.value.status_code == 401


def test_real_client_retries_on_429_and_gives_up_on_errors(monkeypatch):
    monkeypatch.setattr("etl.who_sync.time.sleep", lambda s: None)
    calls = {"n": 0}

    def rate_limited_once(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "t"})
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"ok": True})

    _patch_httpx(monkeypatch, rate_limited_once)
    assert _client()._send_request("GET", "/x") == {"ok": True} and calls["n"] == 2

    def always_500(request):
        return httpx.Response(200, json={"access_token": "t"}) if request.url.path == "/token" else httpx.Response(500, text="boom")

    _patch_httpx(monkeypatch, always_500)
    with pytest.raises(WHOAPIError) as exc:
        _client()._send_request("GET", "/x")
    assert exc.value.status_code == 500


def test_real_client_network_errors_become_who_errors(monkeypatch):
    monkeypatch.setattr("etl.who_sync.time.sleep", lambda s: None)

    def down(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "t"})
        raise httpx.ConnectError("unreachable")

    _patch_httpx(monkeypatch, down)
    with pytest.raises(WHOAPIError, match="after 3 attempts"):
        _client()._send_request("GET", "/x")


# ── scheduler (real, non-mock path) ──────────────────────────────────────────

class _FakeSettings:
    WHO_USE_MOCK = False


def test_scheduler_records_a_genuine_sync(monkeypatch, session):
    monkeypatch.setattr("api.config.get_settings", lambda: _FakeSettings())

    class FakeWHO:
        def fetch_delta_sync(self, since):
            return {"current_version": "2025-01", "updated_concepts": [{"code": "a"}, {"code": "b"}]}

    sched = WHOSyncScheduler(who_client=FakeWHO())
    out = sched.run_sync_job(db=session)
    assert out["status"] == "success" and out["concepts_synced"] == 2
    row = session.query(CodeSystemVersion).one()
    assert row.version == "2025-01" and row.concept_count == 2
    sched.run_sync_job(db=session)  # same version again updates, not duplicates
    assert session.query(CodeSystemVersion).count() == 1


def test_scheduler_reports_errors_instead_of_raising(monkeypatch, session):
    monkeypatch.setattr("api.config.get_settings", lambda: _FakeSettings())

    class Broken:
        def fetch_delta_sync(self, since):
            raise WHOAPIError("down")

    assert WHOSyncScheduler(who_client=Broken()).run_sync_job(db=session)["status"] == "error"


def test_scheduler_start_stop_is_safe():
    sched = WHOSyncScheduler(interval_seconds=3600)
    sched.start()
    sched.start()  # second start is a no-op
    sched.stop()
    assert sched._running is False
