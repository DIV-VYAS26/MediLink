def test_codesystem_search_bundle(client):
    r = client.get("/fhir/CodeSystem")
    assert r.status_code == 200
    assert r.json()["resourceType"] == "Bundle"
    assert r.json()["total"] >= 1


def test_conceptmap_namaste_to_tm2(client):
    r = client.get("/fhir/ConceptMap/namaste-to-icd11-tm2")
    assert r.status_code == 200
    assert r.json()["resourceType"] == "ConceptMap"


def test_capability_statement_published(client):
    r = client.get("/metadata")
    assert r.status_code == 200
    assert r.json()["resourceType"] == "CapabilityStatement"


def test_codesystem_lookup_operation(client):
    code = client.get("/fhir/ValueSet/$expand", params={"count": 1}).json()["expansion"]["contains"][0]["code"]
    r = client.get("/fhir/CodeSystem/$lookup", params={"system": "http://namaste.ayush.gov.in", "code": code})
    assert r.status_code == 200
