
from tests.conftest import valid_bundle


def test_bundle_valid_is_accepted(client):
    r = client.post("/fhir/Bundle", json=valid_bundle())
    assert r.status_code == 201, r.text


def test_bundle_wrong_resource_type_rejected(client):
    b = valid_bundle()
    b["resourceType"] = "NotABundle"
    assert client.post("/fhir/Bundle", json=b).status_code == 422


def test_bundle_without_entries_rejected(client):
    b = valid_bundle()
    b["entry"] = []
    assert client.post("/fhir/Bundle", json=b).status_code == 422


def test_bundle_coding_without_code_rejected(client):
    b = valid_bundle()
    b["entry"][1]["resource"]["code"]["coding"][0].pop("code")
    assert client.post("/fhir/Bundle", json=b).status_code == 422


def test_double_code_without_persist_returns_valid_bundle(client):
    r = client.post(
        "/fhir/problem-list/double-code",
        json={"patient_id": "p1", "source_term": "kasa", "persist": False},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["valid"] is True
    assert body["persisted"] is False
    assert body["bundle"]["resourceType"] == "Bundle"


def test_fhir_errors_are_operation_outcomes(client):
    b = valid_bundle()
    b["entry"] = []
    r = client.post("/fhir/Bundle", json=b)
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/fhir+json")
    body = r.json()
    assert body["resourceType"] == "OperationOutcome"
    assert body["issue"][0]["severity"] == "error"


def test_fhir_request_validation_error_is_operation_outcome(client):
    r = client.post("/fhir/problem-list/double-code", json={"source_term": "kasa"})  # patient_id missing
    assert r.status_code == 422
    assert r.json()["resourceType"] == "OperationOutcome"
    assert r.json()["issue"][0]["expression"]


def test_fhir_not_found_is_operation_outcome(client):
    r = client.get("/fhir/does-not-exist")
    assert r.status_code == 404
    assert r.json()["resourceType"] == "OperationOutcome"


def test_non_fhir_errors_keep_default_shape(client):
    r = client.post("/$translate", json={"source_code": "zzzqqq"})
    assert r.status_code == 404 and "detail" in r.json()
