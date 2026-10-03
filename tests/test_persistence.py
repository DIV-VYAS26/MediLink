"""Persistence paths: audited writes, fail-closed audit, pagination."""
from api.main import app
from db.models import AuditLog
from db.session import SessionLocal
from security.audit_logger import get_audit_logger


class _BrokenAudit:
    def log(self, *a, **k):
        return None


def test_persisted_double_code_is_audited_and_listed(client):
    r = client.post(
        "/fhir/problem-list/double-code",
        json={"patient_id": "p-persist", "source_term": "kasa", "persist": True},
    )
    assert r.status_code == 201 and r.json()["persisted"] is True
    with SessionLocal() as db:
        assert db.query(AuditLog).filter_by(event_type="FHIR_DOUBLE_CODE").count() >= 1
    listing = client.get("/fhir/problem-list/p-persist")
    assert listing.status_code == 200
    assert listing.headers["x-total-count"] == "1"


def test_persisted_double_code_refused_without_audit(client):
    app.dependency_overrides[get_audit_logger] = lambda: _BrokenAudit()
    try:
        r = client.post(
            "/fhir/problem-list/double-code",
            json={"patient_id": "p-noaudit", "source_term": "kasa", "persist": True},
        )
    finally:
        app.dependency_overrides.pop(get_audit_logger, None)
    assert r.status_code == 503
    # nothing was stored, so the patient does not exist for this caller (404, not an empty list)
    assert client.get("/fhir/problem-list/p-noaudit").status_code == 404


def test_problem_list_pagination(client):
    for _ in range(3):
        client.post(
            "/fhir/problem-list/double-code",
            json={"patient_id": "p-page", "source_term": "kasa", "persist": True},
        )
    page = client.get("/fhir/problem-list/p-page", params={"limit": 2, "offset": 0})
    assert len(page.json()) == 2 and page.headers["x-total-count"] == "3"
    rest = client.get("/fhir/problem-list/p-page", params={"limit": 2, "offset": 2})
    assert len(rest.json()) == 1
    assert client.get("/fhir/problem-list/p-page", params={"limit": 0}).status_code == 422
