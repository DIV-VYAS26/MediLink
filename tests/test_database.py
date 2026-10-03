import pytest
from sqlalchemy import create_engine

from api.config import Settings
from db import session as dbsession
from api.config import normalize_db_url
from db.session import DatabaseConfigError, build_engine


def _cfg(**kw):
    return Settings(**kw)


def test_production_refuses_unreachable_postgres():
    cfg = _cfg(APP_ENV="production", DATABASE_URL="postgresql://u:p@127.0.0.1:1/none")
    with pytest.raises(DatabaseConfigError):
        build_engine(cfg)


def test_production_refuses_sqlite():
    with pytest.raises(DatabaseConfigError):
        build_engine(_cfg(APP_ENV="production", DATABASE_URL="sqlite:///x.db"))


def test_unsupported_scheme_rejected():
    with pytest.raises(DatabaseConfigError):
        build_engine(_cfg(APP_ENV="development", DATABASE_URL="mysql://u:p@h/db"))


def test_development_falls_back_to_sqlite_when_postgres_down():
    engine = build_engine(_cfg(APP_ENV="development", DATABASE_URL="postgresql://u:p@127.0.0.1:1/none"))
    assert engine.dialect.name == "sqlite"


def test_error_message_does_not_leak_credentials():
    cfg = _cfg(APP_ENV="production", DATABASE_URL="postgresql://admin:S3cretPw@127.0.0.1:1/none")
    with pytest.raises(DatabaseConfigError) as exc:
        build_engine(cfg)
    assert "S3cretPw" not in str(exc.value)


@pytest.mark.parametrize("raw", ["postgres://a:b@h/db", "postgresql://a:b@h/db"])
def test_postgres_scheme_pins_the_installed_driver(raw):
    # unqualified URLs would select psycopg (v3) on SQLAlchemy 2.1, which is not installed
    assert normalize_db_url(raw) == "postgresql+psycopg2://a:b@h/db"


def test_already_qualified_driver_is_untouched():
    assert normalize_db_url("postgresql+psycopg://a:b@h/db") == "postgresql+psycopg://a:b@h/db"


def test_settings_normalise_database_url():
    assert _cfg(DATABASE_URL="postgres://a:b@h/db").DATABASE_URL.startswith("postgresql+psycopg2://")


def test_postgres_driver_is_importable():
    import psycopg2  # noqa: F401  (the driver the normalised URL selects)


def test_production_startup_requires_migrated_schema(monkeypatch):
    blank = create_engine("sqlite://")
    monkeypatch.setattr(dbsession, "engine", blank)
    monkeypatch.setattr(dbsession.settings, "APP_ENV", "production")
    with pytest.raises(DatabaseConfigError):
        dbsession.init_db()


def test_demo_data_flag_defaults():
    assert _cfg(APP_ENV="production").demo_data_enabled is False
    assert _cfg(APP_ENV="development").demo_data_enabled is True
    assert _cfg(APP_ENV="production", ALLOW_DEMO_DATA=True).demo_data_enabled is True
