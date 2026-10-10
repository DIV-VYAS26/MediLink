"""
Database engine, sessions and startup initialisation.

Environment rules (APP_ENV):
  production   Postgres is mandatory and must be reachable: the process refuses to start
               otherwise. Tables are NOT created here; the schema must already be migrated
               (``alembic upgrade head``) and this is verified at startup. No demo seeding.
  development, test, anything else
               If Postgres is unreachable a local SQLite file is used (with a loud warning).
               Tables are created automatically. Demo seeding follows ``demo_data_enabled``.
"""
from __future__ import annotations

import logging
import os
from typing import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from api.config import Settings, get_settings, normalize_db_url

logger = logging.getLogger("ayush_emr.db.session")

settings = get_settings()

# Local SQLite file used only by the development fallback.
sqlite_file = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ayush_local.db"))


class DatabaseConfigError(RuntimeError):
    """Raised when the database is unusable for the current environment."""


def _sqlite_engine(url: str) -> Engine:
    return create_engine(url, connect_args={"check_same_thread": False})


def build_engine(cfg: Settings) -> Engine:
    """Create the engine for the given settings, applying the environment rules above."""
    url = normalize_db_url(cfg.DATABASE_URL)
    production = cfg.APP_ENV.lower() == "production"

    if url.startswith("sqlite"):
        if production:
            raise DatabaseConfigError("SQLite is not allowed when APP_ENV=production; set DATABASE_URL to Postgres.")
        return _sqlite_engine(url)

    if not url.startswith("postgresql"):
        raise DatabaseConfigError(f"Unsupported DATABASE_URL scheme: {url.split(':', 1)[0]}")

    try:
        engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_size=cfg.DB_POOL_SIZE,
            max_overflow=cfg.DB_MAX_OVERFLOW,
            pool_recycle=cfg.DB_POOL_RECYCLE_SECONDS,
            echo=False,
        )
        with engine.connect():
            pass
        return engine
    except Exception as exc:
        if production:
            raise DatabaseConfigError(f"Cannot connect to Postgres in production: {type(exc).__name__}") from exc
        logger.warning(
            "Postgres unreachable (%s); falling back to local SQLite at %s. DEVELOPMENT ONLY.",
            type(exc).__name__, sqlite_file,
        )
        return _sqlite_engine(f"sqlite:///{sqlite_file}")


engine = build_engine(settings)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _verify_schema_is_migrated(bind: Engine) -> None:
    names = set(inspect(bind).get_table_names())
    if not {"alembic_version", "concepts", "user_accounts", "user_sessions"} <= names:
        raise DatabaseConfigError(
            "Database schema is not migrated. Run 'alembic upgrade head' before starting in production."
        )
    from pathlib import Path
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parent.parent
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    expected = set(ScriptDirectory.from_config(config).get_heads())
    with bind.connect() as conn:
        applied = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
    if applied != expected:
        raise DatabaseConfigError("Database migrations are out of date. Run 'alembic upgrade head'.")


def init_db() -> None:
    """Prepare the database for serving requests according to the environment rules."""
    production = settings.APP_ENV.lower() == "production"

    if production:
        _verify_schema_is_migrated(engine)
        return

    if engine.url.drivername.startswith("postgresql"):
        try:
            with engine.begin() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
        except Exception as exc:
            logger.warning("Could not enable pgvector extension: %s", type(exc).__name__)

    from db.base import Base
    from db import models  # noqa: F401  (register all tables on Base.metadata)

    Base.metadata.create_all(bind=engine)

    from db.seed import seed_demo_data, seed_terminology

    with SessionLocal() as db:
        seed_terminology(db)
        if settings.demo_data_enabled:
            seed_demo_data(db)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency for obtaining a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
