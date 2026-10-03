"""Migrations must apply cleanly, match the models, and satisfy the production startup check."""
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from db import session as dbsession

ROOT = Path(__file__).resolve().parent.parent


def _alembic(url, *args):
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-x", f"url={url}", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )


@pytest.fixture()
def blank_db(tmp_path):
    return f"sqlite:///{(tmp_path / 'm.db').as_posix()}"


def test_upgrade_creates_schema_and_matches_models(blank_db):
    up = _alembic(blank_db, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    check = _alembic(blank_db, "check")
    assert check.returncode == 0, check.stdout + check.stderr
    tables = set(inspect(create_engine(blank_db)).get_table_names())
    assert {"concepts", "fhir_bundles", "audit_logs", "alembic_version"} <= tables


def test_downgrade_and_reupgrade(blank_db):
    assert _alembic(blank_db, "upgrade", "head").returncode == 0
    assert _alembic(blank_db, "downgrade", "base").returncode == 0
    assert _alembic(blank_db, "upgrade", "head").returncode == 0


def test_there_is_a_single_migration_head():
    out = subprocess.run(
        [sys.executable, "-m", "alembic", "heads"], cwd=ROOT, capture_output=True, text=True, timeout=60
    )
    assert out.stdout.count("(head)") == 1, out.stdout


def test_production_startup_accepts_a_migrated_database(blank_db, monkeypatch):
    assert _alembic(blank_db, "upgrade", "head").returncode == 0
    monkeypatch.setattr(dbsession, "engine", create_engine(blank_db))
    monkeypatch.setattr(dbsession.settings, "APP_ENV", "production")
    dbsession.init_db()  # must not raise
