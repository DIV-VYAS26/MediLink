"""Real account sessions, persistence, privilege boundaries, and patient isolation."""
import datetime
import uuid

import pytest
from fastapi.testclient import TestClient

from api.main import app
from db.models import UserAccount, UserSession
from db.session import SessionLocal
from security.accounts import COOKIE_NAME, PASSWORDS
from security.auth import hash_secret

PASSWORD = "Correct-Horse-937!"
BROWSER = {"X-MediLink-Request": "1"}


def account(role="patient"):
    c = TestClient(app, headers=BROWSER)
    email = f"{uuid.uuid4().hex}@example.com"
    r = c.post("/api/auth/signup", json={"name": f"Test {role}", "email": email, "password": PASSWORD, "role": role})
    assert r.status_code == 201, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c, r.json(), email


def admin():
    email = f"{uuid.uuid4().hex}@example.com"
    with SessionLocal() as db:
        row = UserAccount(name="Admin", email=email, password_hash=PASSWORDS.hash(PASSWORD), role="admin", status="active")
        db.add(row); db.commit()
    c = TestClient(app, headers=BROWSER)
    r = c.post("/api/auth/login", json={"email": email, "password": PASSWORD, "role": "admin"})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c, r.json()


def approve(c, user):
    r = c.patch(f"/api/auth/users/{user['sub']}", json={"status": "active"})
    assert r.status_code == 200, r.text


def assign(c, patient, doctor):
    r = c.post("/api/connections", json={"patientId": patient["sub"], "doctorId": doctor["sub"]})
    assert r.status_code == 200, r.text


def history(patient):
    return {"patientId": patient["sub"], "term": "Clinical observation", "system": "Ayurveda"}


def test_signup_persists_normalized_email_and_argon_password_across_clients():
    c, user, email = account()
    with SessionLocal() as db:
        row = db.get(UserAccount, user["sub"])
        assert row.email == email and row.password_hash.startswith("$argon2id$")
        assert PASSWORD not in row.password_hash
        token = c.cookies.get(COOKIE_NAME)
        session = db.query(UserSession).filter_by(token_hash=hash_secret(token)).one()
        assert session.token_hash != token
    duplicate = TestClient(app, headers=BROWSER).post("/api/auth/signup", json={
        "name": "Duplicate", "email": "  " + email.upper() + "  ", "password": PASSWORD, "role": "doctor",
    })
    assert duplicate.status_code == 409
    other = TestClient(app, headers=BROWSER)
    login = other.post("/api/auth/login", json={"email": email.upper(), "password": PASSWORD, "role": "patient"})
    assert login.status_code == 200 and login.json()["sub"] == user["sub"]
    assert other.get("/api/auth/me").json()["patient_id"] == user["sub"]
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "max-age=" in cookie
    assert "password" not in login.text


def test_generic_login_failure_and_role_cannot_be_changed():
    c, user, email = account()
    responses = [c.post("/api/auth/login", json={"email": e, "password": p, "role": role}) for e,p,role in [
        (email, "wrong", "patient"), ("missing@example.com", PASSWORD, "patient"), (email, PASSWORD, "admin"),
    ]]
    assert all(r.status_code == 401 for r in responses)
    assert len({r.text for r in responses}) == 1
    assert c.get("/api/auth/me").json()["role"] == "patient"


def test_public_signup_rejects_admin_and_extra_privileges_without_echoing_password():
    c = TestClient(app, headers=BROWSER)
    base = {"name": "Attacker", "email": "attacker@example.com", "password": PASSWORD}
    for data in [{**base, "role": "admin"}, {**base, "role": "patient", "status": "active"},
                 {**base, "role": "patient", "password": "short"}]:
        response = c.post("/api/auth/signup", json=data)
        assert response.status_code == 422
        assert data["password"] not in response.text


def test_login_and_signup_reject_cross_origin_and_simple_requests():
    data = {"email": "test@example.com", "password": PASSWORD, "role": "patient"}
    c = TestClient(app)
    assert c.post("/api/auth/login", json=data).status_code == 403
    assert c.post("/api/auth/login", json=data, headers={**BROWSER, "Origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/auth/signup", json={**data, "name": "User"}, headers={**BROWSER, "Origin": "null"}).status_code == 403


def test_csrf_logout_revocation_and_expiry():
    c, user, _ = account()
    token = c.cookies.get(COOKIE_NAME)
    assert c.get("/api/auth/csrf").json()["csrf_token"] == user["csrf_token"]
    assert c.post("/api/auth/logout", headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert c.get("/api/auth/me").status_code == 200
    assert c.post("/api/auth/logout").status_code == 204
    replay = TestClient(app); replay.cookies.set(COOKIE_NAME, token)
    assert replay.get("/api/auth/me").status_code == 401
    c, _, _ = account()
    with SessionLocal() as db:
        db.query(UserSession).filter_by(token_hash=hash_secret(c.cookies.get(COOKIE_NAME))).update({
            "expires_at": datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=1),
        }); db.commit()
    assert c.get("/api/auth/me").status_code == 401


def test_pending_doctor_approval_and_disabling_invalidate_access():
    doctor, user, _ = account("doctor")
    assert user["account_status"] == "pending"
    for path in ["/api/history", "/$expand?q=kasa", "/api/auth/users"]:
        assert doctor.get(path).status_code == 403
    a, _ = admin(); approve(a, user)
    assert doctor.get("/api/auth/me").json()["account_status"] == "active"
    assert doctor.get("/api/history").status_code == 200
    assert a.patch(f"/api/auth/users/{user['sub']}", json={"status": "disabled"}).status_code == 200
    assert doctor.get("/api/auth/me").status_code == 401


def test_patient_cannot_edit_diagnoses_assign_doctors_or_manage_accounts():
    c, user, _ = account()
    for path, data in [("/api/history", history(user)), ("/api/connections", {"patientId": user["sub"]}),
                       ("/api/auth/users", {"name": "Admin", "email": "admin@example.com", "role": "admin", "password": PASSWORD}),
                       ("/fhir/problem-list/double-code", {"patient_id": user["sub"], "source_term": "kasa"})]:
        assert c.post(path, json=data).status_code == 403, path
    for path in ["/$expand?q=kasa", "/analytics/summary", "/api/auth/users"]:
        response = c.get(path)
        assert response.status_code in (403, 404)


def test_assigned_doctor_writes_patient_reads_and_reassignment_removes_access(monkeypatch):
    from api.config import get_settings
    monkeypatch.setattr(get_settings(), "REQUIRE_CONSENT_FOR_WRITES", True)
    p, patient, _ = account(); p2, patient2, _ = account()
    d, doctor, _ = account("doctor"); d2, doctor2, _ = account("doctor")
    a, _ = admin(); approve(a, doctor); approve(a, doctor2)
    assert d.post("/api/history", json=history(patient)).status_code == 404
    # A doctor cannot self-assign a patient, even when approved.
    assert d.post("/api/connections", json={"patientId": patient["sub"], "doctorId": doctor["sub"]}).status_code == 403
    assign(a, patient, doctor)
    assert d.post("/api/history", json=history(patient)).status_code == 403  # no consent yet
    consent = p.post("/api/consents", json={"patientId": patient["sub"], "purpose": "treatment"})
    assert consent.status_code == 201, consent.text
    assert d.post("/api/history", json=history(patient)).status_code == 201
    assert p.get("/api/history").json()[0]["patientId"] == patient["sub"]
    assert p2.get("/api/history").json() == []
    assert p2.get(f"/api/history?patient_id={patient['sub']}").status_code == 404
    assert p.get("/api/connections").json()[0]["doctorId"] == doctor["sub"]
    assert d2.post("/api/history", json=history(patient)).status_code == 404
    assert p.post(f"/api/consents/{consent.json()['id']}/revoke").status_code == 200
    assert d.post("/api/history", json=history(patient)).status_code == 403
    assign(a, patient, doctor2)
    assert d.get("/api/history").json() == []  # having recorded data cannot bypass reassignment
    assert d.get(f"/fhir/problem-list/{patient['sub']}").status_code == 404
    assert p2.post("/api/consents", json={"patientId": patient["sub"], "purpose": "treatment"}).status_code == 404
    assert patient2["patient_id"] != patient["patient_id"]


def test_admin_account_management_and_clinical_separation():
    a, identity = admin()
    assert a.get("/api/auth/users").status_code == 200
    assert a.patch(f"/api/auth/users/{identity['sub']}", json={"status": "disabled"}).status_code == 409
    assert a.post("/api/history", json={"patientId": "p", "term": "x", "system": "Ayurveda"}).status_code == 403
    response = a.post("/api/auth/users", json={"name": "Second admin", "email": f"{uuid.uuid4().hex}@example.com", "password": PASSWORD, "role": "admin"})
    assert response.status_code == 201 and "password_hash" not in response.text


@pytest.mark.parametrize("path", ["/fhir/problem-list/double-code", "/fhir/Condition"])
def test_doctor_cannot_persist_conditions_for_unassigned_patient(path):
    d, doctor, _ = account("doctor"); a, _ = admin(); approve(a, doctor)
    response = d.post(path, json={"patient_id": "unassigned", "source_term": "kasa", "persist": True})
    assert response.status_code == 404, response.text


def test_fhir_ingest_checks_every_patient_reference():
    from tests.conftest import valid_bundle
    d, doctor, _ = account("doctor"); a, _ = admin(); approve(a, doctor)
    bundle = valid_bundle()
    assert d.post("/Bundle", json={"bundle": bundle}).status_code == 404
    bundle["entry"].append({"fullUrl": "Patient/p2", "resource": {"resourceType": "Patient", "id": "p2"}})
    assert d.post("/Bundle", json={"bundle": bundle}).status_code == 422


def test_admin_bootstrap_cli_hashes_password_and_prevents_duplicate_email(monkeypatch, capsys):
    from security import manage_users
    email = f"bootstrap-{uuid.uuid4().hex}@example.com"
    def prompts():
        inputs = iter(["Bootstrap Admin", email.upper()])
        monkeypatch.setattr("builtins.input", lambda _: next(inputs))
        monkeypatch.setattr(manage_users.getpass, "getpass", lambda _: PASSWORD)
    prompts(); manage_users.main()
    with SessionLocal() as db:
        user = db.query(UserAccount).filter_by(email=email).one()
        assert user.role == "admin" and user.status == "active"
        assert PASSWORDS.verify(user.password_hash, PASSWORD)
    assert PASSWORD not in capsys.readouterr().out
    prompts()
    with pytest.raises(SystemExit, match="already exists"):
        manage_users.main()


def test_signup_fails_closed_when_audit_is_unavailable():
    from security.audit_logger import get_audit_logger
    class BrokenAudit:
        def log(self, *args, **kwargs):
            return None
    email = f"audit-{uuid.uuid4().hex}@example.com"
    app.dependency_overrides[get_audit_logger] = lambda: BrokenAudit()
    try:
        response = TestClient(app, headers=BROWSER).post("/api/auth/signup", json={
            "name": "Audit test", "email": email, "password": PASSWORD, "role": "patient",
        })
        assert response.status_code == 503
    finally:
        app.dependency_overrides.pop(get_audit_logger, None)
    with SessionLocal() as db:
        assert db.query(UserAccount).filter_by(email=email).first() is None


def test_sessions_cannot_use_another_users_csrf_token_and_rotate_on_login():
    p, patient, email = account(); _, other, _ = account()
    assert p.post("/api/auth/logout", headers={"X-CSRF-Token": other["csrf_token"]}).status_code == 403
    old = p.cookies.get(COOKIE_NAME)
    login = p.post("/api/auth/login", json={"email": email, "password": PASSWORD, "role": "patient"})
    assert login.status_code == 200 and p.cookies.get(COOKIE_NAME) != old
    replay = TestClient(app); replay.cookies.set(COOKIE_NAME, old)
    assert replay.get("/api/auth/me").status_code == 401
    assert patient["sub"] == login.json()["sub"]


def test_database_uniqueness_handles_simultaneous_signup():
    from concurrent.futures import ThreadPoolExecutor
    email = f"concurrent-{uuid.uuid4().hex}@example.com"
    def signup_once(_):
        return TestClient(app, headers=BROWSER).post("/api/auth/signup", json={
            "name": "Concurrent registration", "email": email, "password": PASSWORD, "role": "patient",
        }).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(signup_once, range(2))) == [201, 409]
    with SessionLocal() as db:
        assert db.query(UserAccount).filter_by(email=email).count() == 1


def test_production_session_cookie_is_secure(monkeypatch):
    from api.config import get_settings
    monkeypatch.setattr(get_settings(), "APP_ENV", "production")
    c, _, _ = account()
    # Secure cookies are intentionally not sent by this HTTP client.
    assert c.cookies.get(COOKIE_NAME)
    assert next(cookie for cookie in c.cookies.jar if cookie.name == COOKIE_NAME).secure
    assert c.get("/api/auth/me").status_code == 401
    with SessionLocal() as db:
        assert db.query(UserSession).filter_by(token_hash=hash_secret(c.cookies.get(COOKIE_NAME))).first()


def test_mixed_patient_observations_cannot_bypass_bundle_assignment():
    from tests.conftest import valid_bundle
    d, doctor, _ = account("doctor"); a, _ = admin(); approve(a, doctor)
    _, patient, _ = account(); assign(a, patient, doctor)
    bundle = valid_bundle()
    bundle["entry"][0]["resource"]["id"] = patient["sub"]
    bundle["entry"][0]["fullUrl"] = f"Patient/{patient['sub']}"
    bundle["entry"][1]["resource"]["subject"]["reference"] = f"Patient/{patient['sub']}"
    bundle["entry"].append({"resource": {"resourceType": "Observation", "id": "obs", "status": "final",
        "code": {"coding": [{"system": "urn:test", "code": "test"}]}, "subject": {"reference": "Patient/someone-else"}}})
    assert d.post("/Bundle", json={"bundle": bundle}).status_code == 422
