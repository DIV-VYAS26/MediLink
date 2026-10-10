"""Authentication, authorisation, patient-level access, audit chain and privacy endpoints."""
import datetime

import pytest

from api.main import app
from db.models import AuditLog
from db.session import SessionLocal
from security.audit_logger import verify_chain
from security.auth import authenticate_request, create_api_key, generate_key, parse_key, revoke_api_key
from tests.conftest import valid_bundle

# Routes that are intentionally reachable without credentials.
PUBLIC = {
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/signup"),
    ("GET", "/"),
    ("GET", "/health"),
    ("GET", "/metadata"),
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/redoc"),
    ("GET", "/openapi.json"),
}


def _concrete(path):
    return path.replace("{patient_id}", "p1").replace("{consent_id}", "c1").replace("{full_path:path}", "x")


def _all_routes():
    for route in app.routes:
        methods = getattr(route, "methods", None)
        if not methods:
            continue
        for m in sorted(methods - {"HEAD", "OPTIONS"}):
            yield m, route.path


# ── nothing is exposed by omission ───────────────────────────────────────────

@pytest.mark.parametrize("method,path", sorted(set(_all_routes())))
def test_every_route_requires_credentials_unless_listed_public(anon, method, path):
    if (method, path) in PUBLIC:
        return
    r = anon.request(method, _concrete(path), json={} if method in ("POST", "PUT") else None)
    assert r.status_code == 401, f"{method} {path} answered {r.status_code} without credentials"


def test_public_routes_are_really_public(anon):
    assert anon.get("/health").status_code == 200
    assert anon.get("/metadata").status_code == 200
    assert anon.get("/").status_code == 200


# ── authentication ───────────────────────────────────────────────────────────

def test_invalid_key_is_rejected(anon):
    r = anon.get("/$expand", params={"q": "kasa"}, headers={"Authorization": "Bearer ayk_deadbeef_notarealsecret"})
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_authenticated_identity_endpoint(client_as):
    response = client_as("doctor").get("/api/auth/me")
    assert response.status_code == 200
    assert response.json()["role"] == "doctor"
    assert response.json()["practitioner_id"] == "AYU-TEST-1"


def test_x_api_key_header_works(anon, keys):
    r = anon.get("/$expand", params={"q": "kasa"}, headers={"X-API-Key": keys["doctor"]})
    assert r.status_code == 200


def test_key_lifecycle_expiry_and_revocation():
    with SessionLocal() as db:
        key, row = create_api_key(db, "temp", "doctor", "AYU-X")
        assert authenticate_request(key, db) is not None
        assert revoke_api_key(db, row.id)
        assert authenticate_request(key, db) is None

        expired, _ = create_api_key(
            db, "old", "doctor", "AYU-X", datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
        )
        assert authenticate_request(expired, db) is None


def test_secret_is_never_stored_in_plaintext():
    with SessionLocal() as db:
        key, row = create_api_key(db, "hash-check", "doctor", "AYU-H")
        secret = parse_key(key)[1]
        assert secret not in row.key_hash and secret not in row.name
        assert len(row.key_hash) == 64


def test_malformed_keys_do_not_authenticate():
    with SessionLocal() as db:
        for bad in ["", "ayk_", "ayk_12345678", "notakey", "ayk_1234567_x_y_z", "Bearer"]:
            assert authenticate_request(bad, db) is None


def test_generated_keys_are_unique_and_parseable():
    a, _, _ = generate_key()
    b, _, _ = generate_key()
    assert a != b and parse_key(a) is not None


def test_dev_token_refused_unless_explicitly_enabled(anon):
    # ABHA_MOCK_TOKEN default is "test-mock-token"; ALLOW_DEV_TOKEN is off
    r = anon.get("/$expand", params={"q": "kasa"}, headers={"Authorization": "Bearer test-mock-token"})
    assert r.status_code == 401


def test_local_demo_tokens_have_separate_roles(monkeypatch):
    from types import SimpleNamespace

    import security.auth as auth_module

    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: SimpleNamespace(
            ALLOW_DEV_TOKEN=True,
            is_production=False,
            ABHA_MOCK_TOKEN="legacy-doctor",
            DEMO_DOCTOR_TOKEN="demo-doctor",
            DEMO_PATIENT_TOKEN="demo-patient",
            DEMO_ADMIN_TOKEN="demo-admin",
        ),
    )
    with SessionLocal() as db:
        assert auth_module.authenticate_request("demo-doctor", db).role == "doctor"
        patient = auth_module.authenticate_request("demo-patient", db)
        assert patient.role == "patient"
        assert patient.abha_id == "DEMO-PATIENT-001"
        assert auth_module.authenticate_request("demo-admin", db).role == "admin"


# ── role-based access ────────────────────────────────────────────────────────

def test_researcher_can_read_analytics_but_not_clinical_data(client_as):
    r = client_as("researcher")
    assert r.get("/analytics/morbidity-frequency").status_code == 200
    assert r.get("/api/history").status_code == 403
    assert r.post("/fhir/Bundle", json=valid_bundle()).status_code == 403


def test_doctor_cannot_read_analytics(client_as):
    assert client_as("doctor").get("/analytics/morbidity-frequency").status_code == 403


def test_insurance_clerk_sees_claims_but_cannot_write_clinical_data(client_as):
    c = client_as("clerk")
    assert c.get("/claims/dashboard").status_code == 200
    assert c.post("/fhir/Bundle", json=valid_bundle()).status_code == 403
    assert c.get("/api/history").status_code == 403


def test_non_admin_cannot_use_admin_endpoints(client_as):
    for label in ("doctor", "researcher", "clerk"):
        c = client_as(label)
        assert c.get("/api/admin/audit/verify").status_code == 403
        assert c.get("/api/admin/patients/p1/export").status_code == 403
        assert c.delete("/api/admin/patients/p1?confirm=true&reason=x").status_code == 403


def test_denied_requests_are_audited(client_as):
    client_as("researcher").get("/api/history")
    with SessionLocal() as db:
        assert db.query(AuditLog).filter_by(event_type="PBAC_DENY").count() >= 1


# ── patient-level access ─────────────────────────────────────────────────────

def _bundle_for(patient, bundle_id=None):
    b = valid_bundle()
    b["entry"][0]["resource"]["id"] = patient
    b["entry"][0]["fullUrl"] = f"Patient/{patient}"
    b["entry"][1]["resource"]["subject"] = {"reference": f"Patient/{patient}"}
    if bundle_id:
        b["id"] = bundle_id
    return b


def test_doctor_cannot_read_another_doctors_patient(client_as):
    assert client_as("doctor").post("/fhir/Bundle", json=_bundle_for("p-private")).status_code == 201
    assert client_as("doctor").get("/fhir/problem-list/p-private").status_code == 200
    # a different doctor gets 404 (does not reveal the patient exists), admin can read
    assert client_as("doctor2").get("/fhir/problem-list/p-private").status_code == 404
    assert client_as("admin").get("/fhir/problem-list/p-private").status_code == 200


def test_history_is_scoped_to_the_callers_patients(client_as):
    item = {"patientId": "hp-1", "term": "kasa", "system": "Ayurveda"}
    created = client_as("doctor").post("/api/history", json=item)
    assert created.status_code == 201
    mine = client_as("doctor").get("/api/history").json()
    assert any(i["patientId"] == "hp-1" for i in mine)
    theirs = client_as("doctor2").get("/api/history").json()
    assert all(i["patientId"] != "hp-1" for i in theirs)
    assert client_as("doctor2").get("/api/history", params={"patient_id": "hp-1"}).status_code == 404
    assert any(i["patientId"] == "hp-1" for i in client_as("admin").get("/api/history").json())


def test_history_ids_are_server_assigned_uuids(client_as):
    r = client_as("doctor").post("/api/history", json={"id": "evil-id", "patientId": "hp-2", "term": "t", "system": "s"})
    assert r.json()["id"] != "evil-id" and len(r.json()["id"]) == 36


def test_connection_cannot_be_taken_over_or_forged(client_as):
    # Assignments now require an administrator; approved doctors cannot self-assign or steal patients.
    for label in ("doctor", "doctor2"):
        assert client_as(label).post("/api/connections", json={"patientId": "cp-1"}).status_code == 403
        assert client_as(label).post("/api/connections", json={"patientId": "cp-2", "doctorId": "SOMEONE-ELSE"}).status_code == 403
    assert client_as("admin").post("/api/connections", json={"patientId": "unregistered", "doctorId": "missing"}).status_code == 422


def test_connection_grants_read_access_to_existing_records(client_as):
    client_as("doctor").post("/fhir/Bundle", json=_bundle_for("p-linked"))
    assert client_as("practitioner").get("/fhir/problem-list/p-linked").status_code == 404
    from db.models import UserAccount
    from security.accounts import DUMMY_HASH
    with SessionLocal() as db:
        db.add_all([
            UserAccount(id="p-linked", name="Patient", email="linked-p@example.test", role="patient", status="active", password_hash=DUMMY_HASH),
            UserAccount(id="AYU-TEST-3", name="Doctor", email="linked-d@example.test", role="doctor", status="active", password_hash=DUMMY_HASH),
        ])
        db.commit()
    assert client_as("admin").post(
        "/api/connections", json={"patientId": "p-linked", "doctorId": "AYU-TEST-3", "doctorName": "P"}
    ).status_code == 200
    assert client_as("practitioner").get("/fhir/problem-list/p-linked").status_code == 200


def test_duplicate_bundle_id_is_rejected(client_as):
    b = _bundle_for("p-dup", bundle_id="bundle-dup-1")
    assert client_as("doctor").post("/fhir/Bundle", json=b).status_code == 201
    r = client_as("doctor").post("/fhir/Bundle", json=b)
    assert r.status_code == 409


# ── audit chain ──────────────────────────────────────────────────────────────

def test_audit_chain_verifies_and_detects_tampering(client_as):
    client_as("doctor").get("/api/history")
    assert client_as("admin").get("/api/admin/audit/verify").json()["ok"] is True

    with SessionLocal() as db:
        target = db.query(AuditLog).filter(AuditLog.seq.isnot(None)).order_by(AuditLog.seq.desc()).first()
        original = dict(target.details or {})
        target.details = {**original, "tampered": True}
        db.commit()
        report = verify_chain(db)
        assert report.ok is False and report.first_bad_seq == target.seq
        target.details = original  # restore so later tests see a valid chain
        db.commit()
        assert verify_chain(db).ok is True


def test_audit_chain_detects_deleted_entry():
    with SessionLocal() as db:
        rows = db.query(AuditLog).filter(AuditLog.seq.isnot(None)).order_by(AuditLog.seq).all()
        assert len(rows) >= 3
        middle = rows[len(rows) // 2]
        saved = dict(
            id=middle.id, event_type=middle.event_type, actor_id=middle.actor_id, details=middle.details,
            ip_address=middle.ip_address, created_at=middle.created_at, seq=middle.seq,
            prev_hash=middle.prev_hash, entry_hash=middle.entry_hash,
        )
        db.delete(middle)
        db.commit()
        report = verify_chain(db)
        assert report.ok is False and "gap" in (report.problem or "")
        db.add(AuditLog(**saved))
        db.commit()
        assert verify_chain(db).ok is True


def test_audit_entries_hold_ids_not_patient_content(client_as):
    client_as("doctor").post(
        "/api/history",
        json={"patientId": "audit-p", "patientName": "Secret Name", "patientAbha": "99-9999", "term": "t", "system": "s"},
    )
    with SessionLocal() as db:
        blob = " ".join(str(r.details) for r in db.query(AuditLog).all())
    assert "Secret Name" not in blob and "99-9999" not in blob


def test_correction_audit_stores_digest_not_free_text(client_as):
    payload = {
        "bundle": {k: v for k, v in _bundle_for("p-corr").items()},
        "input_symptoms": "patient reports chest pain and fear",
        "suggested_code": "A", "corrected_code": "B",
    }
    assert client_as("doctor").post("/Bundle", json=payload).status_code == 201
    with SessionLocal() as db:
        blob = " ".join(str(r.details) for r in db.query(AuditLog).filter_by(event_type="CORRECTION_SUBMITTED"))
    assert "chest pain" not in blob and "input_symptoms_sha256" in blob


# ── consent and data-subject rights ──────────────────────────────────────────

def test_consent_lifecycle(client_as):
    d = client_as("admin")
    c = d.post("/api/consents", json={"patientId": "cons-1", "purpose": "treatment", "noticeVersion": "v1"})
    assert c.status_code == 201 and c.json()["revokedAt"] is None
    assert d.post("/api/consents", json={"patientId": "cons-1", "purpose": "nonsense"}).status_code == 422
    revoked = d.post(f"/api/consents/{c.json()['id']}/revoke")
    assert revoked.status_code == 200 and revoked.json()["revokedAt"] is not None
    assert client_as("doctor2").post(f"/api/consents/{c.json()['id']}/revoke").status_code == 403


def test_consent_required_when_enabled(client_as, monkeypatch):
    from api.config import get_settings

    cfg = get_settings()
    monkeypatch.setattr(type(cfg), "REQUIRE_CONSENT_FOR_WRITES", True, raising=False)
    monkeypatch.setattr(cfg, "REQUIRE_CONSENT_FOR_WRITES", True, raising=False)
    d = client_as("doctor")
    r = d.post("/fhir/Bundle", json=_bundle_for("needs-consent"))
    assert r.status_code == 403 and r.json()["issue"][0]["code"] == "forbidden"
    client_as("admin").post("/api/consents", json={"patientId": "needs-consent", "purpose": "treatment"})
    assert d.post("/fhir/Bundle", json=_bundle_for("needs-consent")).status_code == 201


def test_export_and_erasure(client_as):
    d, admin = client_as("doctor"), client_as("admin")
    assert d.post("/fhir/Bundle", json=_bundle_for("erase-me")).status_code == 201
    d.post("/api/history", json={"patientId": "erase-me", "term": "t", "system": "s"})
    exported = admin.get("/api/admin/patients/erase-me/export").json()
    assert len(exported["conditions"]) == 1 and len(exported["history"]) == 1 and len(exported["bundles"]) == 1

    # refuses without explicit confirmation and a reason
    assert admin.delete("/api/admin/patients/erase-me").status_code == 400
    assert admin.delete("/api/admin/patients/erase-me?confirm=true").status_code == 400
    done = admin.delete("/api/admin/patients/erase-me?confirm=true&reason=patient request")
    assert done.status_code == 200 and done.json()["erased"]["conditions"] == 1
    assert admin.get("/api/admin/patients/erase-me/export").json()["conditions"] == []
    with SessionLocal() as db:
        assert db.query(AuditLog).filter_by(event_type="PATIENT_DATA_ERASE").count() >= 1
        assert verify_chain(db).ok is True


# ── analytics ────────────────────────────────────────────────────────────────

def test_analytics_never_fabricates_when_demo_disabled(client_as, monkeypatch):
    import api.routes.analytics as analytics

    class _NoDemo:
        demo_data_enabled = False
        MIN_CELL_SIZE = 5

    monkeypatch.setattr(analytics, "get_settings", lambda: _NoDemo())
    body = client_as("researcher").get("/analytics/district-aggregates").json()
    assert body["is_demo"] is False and body["aggregates"] == []
    for path in ("/analytics/probability-table", "/analytics/encounter-trends"):
        assert client_as("researcher").get(path).json()["is_demo"] is False


def test_analytics_suppresses_small_groups(client_as):
    r = client_as("researcher").get("/analytics/morbidity-frequency").json()
    assert r["is_demo"] is False  # real conditions exist from earlier tests
    assert all(i["count"] >= r["min_cell_size"] for i in r["top_conditions"])
    assert r["suppressed_groups"] >= 0 and r["total_records"] > 0


# ── response hardening ───────────────────────────────────────────────────────

def test_security_headers_present(anon):
    r = anon.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in r.headers["content-security-policy"]


def test_cors_does_not_allow_arbitrary_origins(anon):
    r = anon.options(
        "/health",
        headers={"Origin": "https://evil.example.vercel.app", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in r.headers


def test_health_does_not_leak_internal_error_text(anon):
    body = anon.get("/health").json()
    assert "Traceback" not in str(body) and "password" not in str(body).lower()
