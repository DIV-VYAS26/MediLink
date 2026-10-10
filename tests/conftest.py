"""
Test fixtures. Uses an isolated SQLite database so tests never touch local dev data.

Fixtures
  anon             client with no credentials
  client           client authenticated as a doctor (practitioner id AYU-TEST-1)
  client_as(role)  factory for a client authenticated with a key of that role
  keys             {role: full key} created for the session
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp(prefix="ayush_test_")
# CI sets TEST_DATABASE_URL to run the whole suite against real Postgres + pgvector.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{Path(_tmp, 'test.db').as_posix()}"
os.environ["APP_ENV"] = "test"
# Tests never use credentials or call WHO from a developer's .env.
os.environ["WHO_USE_MOCK"] = "true"
# The shared suite fires many requests from one address; dedicated tests exercise the limiters.
os.environ["RATE_LIMIT_PER_MINUTE"] = "1000000"
os.environ["AUTH_FAIL_LIMIT_PER_MINUTE"] = "1000000"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402
from db.session import SessionLocal  # noqa: E402
from security.auth import create_api_key  # noqa: E402

DOCTOR_PRACTITIONER = "AYU-TEST-1"


@pytest.fixture(scope="session")
def _lifespan_client():
    with TestClient(app) as c:  # runs startup once (schema, seed)
        yield c


@pytest.fixture(scope="session")
def keys(_lifespan_client):
    created = {}
    with SessionLocal() as db:
        specs = [
            ("admin", "admin", None),
            ("doctor", "doctor", DOCTOR_PRACTITIONER),
            ("doctor2", "doctor", "AYU-TEST-2"),
            ("practitioner", "practitioner", "AYU-TEST-3"),
            ("researcher", "researcher", None),
            ("clerk", "insurance_clerk", None),
        ]
        for label, role, practitioner in specs:
            key, _row = create_api_key(db, f"test-{label}", role, practitioner)
            created[label] = key
    return created


def _client(key=None):
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return TestClient(app, headers=headers)  # no `with`: startup already ran in _lifespan_client


@pytest.fixture(scope="session")
def anon(_lifespan_client):
    return _client()


@pytest.fixture(scope="session")
def client(keys):
    return _client(keys["doctor"])


@pytest.fixture(scope="session")
def client_as(keys):
    cache = {}

    def make(label):
        if label not in cache:
            cache[label] = _client(keys[label])
        return cache[label]

    return make


@pytest.fixture(scope="session", autouse=True)
def _app_started(_lifespan_client):
    """Ensure startup (schema + seed) has run before any test, including direct-DB tests."""
    return _lifespan_client


def valid_bundle(code="kasa", system="http://namaste.ayush.gov.in"):
    return {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [
            {"fullUrl": "Patient/p1", "resource": {"resourceType": "Patient", "id": "p1"}},
            {
                "fullUrl": "Condition/c1",
                "resource": {
                    "resourceType": "Condition",
                    "id": "c1",
                    "subject": {"reference": "Patient/p1"},
                    "code": {"coding": [{"system": system, "code": code, "display": code}]},
                },
            },
        ],
    }
