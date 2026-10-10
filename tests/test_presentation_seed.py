"""Presentation seeding must be isolated, repeatable and keep real authorization rules."""
import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.config import get_settings
from api.main import app
from db.base import Base
from db.models import ClinicalCondition, ClinicalHistoryItem, UserAccount
from db.presentation_seed import ACCOUNTS, identifier, seed_presentation
from db.session import get_db
from security.accounts import verify_password

PASSWORD = "Synthetic-Presentation-48!"


@pytest.fixture
def presentation_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        yield db, factory
    engine.dispose()


def test_presentation_accounts_histories_permissions_and_labels(presentation_db):
    db, factory = presentation_db
    counts = seed_presentation(db, PASSWORD, datetime.date(2026, 10, 10))
    assert counts == {"accounts": 10, "assignments": 6, "consents": 6, "history": 18, "conditions": 18, "bundles": 18}
    assert all(c.tm2_code is None and c.biomedicine_code is None for c in db.query(ClinicalCondition))
    assert all("Synthetic demo" in r.term for r in db.query(ClinicalHistoryItem))

    def override():
        with factory() as session:
            yield session
    app.dependency_overrides[get_db] = override
    try:
        def login(index):
            role, _, email = ACCOUNTS[index]
            client = TestClient(app, headers={"X-MediLink-Request": "1"})
            response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD, "role": role})
            assert response.status_code == 200, response.text
            client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
            return client
        patient, doctor, admin = login(4), login(1), login(0)
        assert len(patient.get("/api/history").json()) == 3
        assert len(patient.get("/api/connections").json()) == 1
        assert patient.get("/api/history", params={"patient_id": identifier(ACCOUNTS[6][2])}).status_code == 404
        assert patient.post("/api/history", json={"patientId": identifier(ACCOUNTS[4][2]), "term": "No", "system": "Ayurveda"}).status_code == 403
        assert len(doctor.get("/api/history").json()) == 6
        assert len(doctor.get("/api/connections").json()) == 2
        claims = doctor.get("/claims/dashboard").json()["claims"]
        assert len(claims) == 6 and all(c["is_demo"] for c in claims)
        assert len(admin.get("/api/history").json()) == 18
        analytics = admin.get("/analytics/morbidity-frequency").json()
        assert analytics["total_records"] == 18 and analytics["is_demo"]
        assert len(analytics["top_conditions"]) == 3
        assert "SYNTHETIC" in analytics["data_provenance"]
    finally:
        app.dependency_overrides.pop(get_db, None)
    # Rerunning cannot reset accounts, their passwords, or duplicate records.
    account = db.get(UserAccount, identifier(ACCOUNTS[4][2])); account.status = "disabled"; db.commit()
    assert not any(seed_presentation(db, "Another-Demo-Password-93!", datetime.date(2026, 10, 10)).values())
    db.refresh(account)
    assert account.status == "disabled" and verify_password(account.password_hash, PASSWORD)
    assert db.query(ClinicalHistoryItem).count() == 18


def test_presentation_seed_refuses_conflicting_account_and_production(presentation_db, monkeypatch):
    db, _ = presentation_db
    db.add(UserAccount(id="existing-user", name="Existing account", email=ACCOUNTS[0][2],
                       role="patient", status="active", password_hash="untouched")); db.commit()
    with pytest.raises(ValueError, match="conflicts"):
        seed_presentation(db, PASSWORD)
    assert db.query(UserAccount).count() == 1
    monkeypatch.setattr(get_settings(), "APP_ENV", "production")
    with pytest.raises(ValueError, match="disabled in production"):
        seed_presentation(db, PASSWORD)
