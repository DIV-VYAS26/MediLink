import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.config import get_settings
from db.session import get_db

logger = logging.getLogger("ayush_emr.api.routes.health")

router = APIRouter(tags=["Health"])
settings = get_settings()


class HealthResponse(BaseModel):
    status: str
    app_name: str
    environment: str
    version: str
    database: Dict[str, Any]


@router.get("/health", response_model=HealthResponse, status_code=status.HTTP_200_OK)
def health_check(db: Session = Depends(get_db)):
    """
    Public health check. Reports only whether the database answers; error details go to the
    server log, never into the response (they can contain hostnames or credentials).
    """
    db_ok = True
    pgvector_installed = False

    try:
        db.execute(text("SELECT 1"))
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            row = db.execute(text("SELECT extname FROM pg_extension WHERE extname = 'vector'")).fetchone()
            pgvector_installed = bool(row)
    except Exception as exc:
        db_ok = False
        logger.error("Health check database probe failed: %s", type(exc).__name__)

    return HealthResponse(
        status="healthy" if db_ok else "degraded",
        app_name=settings.APP_NAME,
        environment=settings.APP_ENV,
        version=settings.VERSION,
        database={
            "status": "connected" if db_ok else "error",
            "message": "Database connection successful" if db_ok else "Database unavailable",
            "pgvector_extension": pgvector_installed,
            "engine": db.bind.dialect.name if db.bind is not None else "unknown",
        },
    )
