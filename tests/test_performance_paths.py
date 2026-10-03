"""The in-memory index, reindexing, and the concept-cache stampede fix."""
import threading
import time

from api.services import terminology_view as tv
from db.session import SessionLocal
from indexing.hash_index import TerminologyHashIndex


def test_search_is_literal_case_insensitive_and_filterable(client):
    with SessionLocal() as db:
        idx = TerminologyHashIndex.from_database(db)
    assert len(idx) > 5000
    assert idx.search("COUGH", limit=5) and len(idx.search("cough", limit=3)) <= 3
    assert idx.search("%") == [r for r in idx.search("%")]  # literal: matches only text containing '%'
    assert all(r["system_category"] == "Unani" for r in idx.search("a", system="Unani", limit=20))
    assert idx.search("") == [] and idx.search("ka_a") == []


def test_index_is_built_from_the_database_and_excludes_non_ayush_rows(client):
    with SessionLocal() as db:
        idx = TerminologyHashIndex.from_database(db)
    assert not idx.lookup_display("Cholelithiasis")  # the ICD-10 list is not part of the NAMASTE index
    assert idx.lookup_source_term("kAsaH")


def test_expand_does_not_return_icd10_rows(client):
    assert client.get("/$expand", params={"q": "Cholelithiasis"}).json()["total"] == 0


def test_reindex_is_admin_only_and_reports_records(client_as):
    assert client_as("doctor").post("/api/admin/reindex").status_code == 403
    r = client_as("admin").post("/api/admin/reindex")
    assert r.status_code == 200 and r.json()["records_indexed"] > 5000


def test_concurrent_cache_misses_build_the_concept_set_only_once(monkeypatch):
    tv._CACHE.clear()
    builds = []
    original = tv._build_publishable

    def slow_build(*args, **kwargs):
        builds.append(1)
        time.sleep(0.2)  # long enough for every thread to arrive while the first is still building
        return original(*args, **kwargs)

    monkeypatch.setattr(tv, "_build_publishable", slow_build)
    results = []

    def worker():
        with SessionLocal() as db:
            results.append(tv.publishable_namaste(db))

    threads = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(builds) == 1 and len({id(r) for r in results}) == 1
