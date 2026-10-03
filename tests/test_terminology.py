"""Behaviour tests for search and translation. xfail(strict) marks known bugs from docs/BASELINE.md:
when a bug is fixed the test starts passing, strict mode fails the run, and the marker must be removed."""


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "healthy"


def test_expand_finds_known_term(client):
    r = client.get("/$expand", params={"q": "kasa"})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] > 0
    assert all(item["match_method"] in ("exact", "substring") for item in body["results"])


def test_expand_is_case_insensitive(client):
    lower = client.get("/$expand", params={"q": "kasa"}).json()["total"]
    upper = client.get("/$expand", params={"q": "KASA"}).json()["total"]
    assert lower == upper > 0


def test_expand_no_match_returns_empty_not_garbage(client):
    r = client.get("/$expand", params={"q": "zzzqqq"})
    assert r.status_code == 200
    assert r.json()["total"] == 0


def test_expand_limit_enforced(client):
    r = client.get("/$expand", params={"q": "a", "limit": 3})
    assert len(r.json()["results"]) <= 3


def test_expand_rejects_empty_query(client):
    assert client.get("/$expand", params={"q": ""}).status_code == 422


def test_translate_known_term(client):
    r = client.post("/$translate", json={"source_code": "kasa"})
    assert r.status_code == 200
    assert r.json()["tm2_code"]


def test_translate_unknown_is_404_and_invents_nothing(client):
    r = client.post("/$translate", json={"source_code": "zzzqqq"})
    assert r.status_code == 404


def test_translate_flags_sample_biomedicine_codes_as_demo(client):
    body = client.post("/$translate", json={"source_code": "kasa"}).json()
    assert body["biomedicine_code"] == "MD12"
    assert body["demo_data"] is True
    assert body["biomedicine_source"] == "demo-sample-unverified"


def test_translate_demo_codes_disabled_returns_null(client, monkeypatch):
    class _NoDemo:
        demo_data_enabled = False

    monkeypatch.setattr("api.routes.translate.get_settings", lambda: _NoDemo())
    body = client.post("/$translate", json={"source_code": "kasa"}).json()
    assert body["biomedicine_code"] is None
    assert body["demo_data"] is False
    assert body["tm2_code"]  # the DB mapping itself is unaffected


def test_translate_does_not_label_other_diseases_with_sample_codes(client):
    body = client.post("/$translate", json={"source_code": "vAtajakAsaH"}).json()
    assert body["biomedicine_code"] is None  # substring "kasa" must not imply Cough


def test_translate_sample_only_answer_is_marked_unverified(client):
    body = client.post("/$translate", json={"source_code": "amlapitta"}).json()
    if body["demo_data"]:
        assert body["mapping_status"] == "candidate" and body["confidence"] == 0.0


def test_expand_wildcards_are_literal(client):
    # unescaped, "ka_a" would match "kasa" and "k%s" would match "kasa"/"kaasa"; literally they match nothing
    assert client.get("/$expand", params={"q": "ka_a"}).json()["total"] == 0
    assert client.get("/$expand", params={"q": "k%s"}).json()["total"] == 0


def test_expand_system_filter(client):
    body = client.get("/$expand", params={"q": "a", "system": "Unani", "limit": 20}).json()
    assert body["total"] > 0
    assert all(r["system"] == "Unani" for r in body["results"])
