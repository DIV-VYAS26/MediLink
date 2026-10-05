from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.config import get_settings
from api.dependencies import get_app_state
from api.errors import install_error_handlers
from api.logging_config import setup_logging
from api.middleware import RequestTimingMiddleware
from api.routes import analytics, auth, bundle, claims, expand, health, history, metadata, privacy, translate
from api.routes.fhir import codesystem as fhir_codesystem
from api.routes.fhir import conceptmap as fhir_conceptmap
from api.routes.fhir import fhir_bundle, fhir_expand, fhir_ops, fhir_translate
from api.security_middleware import RateLimitMiddleware, RequestSizeLimitMiddleware, SecurityHeadersMiddleware
from db.session import DatabaseConfigError, init_db
from security.deps import require_permission

settings = get_settings()
logger = setup_logging()


def _warm_concept_cache() -> None:
    """Build the published-concept set once at startup so the first requests are not slow."""
    from api.services.terminology_view import publishable_namaste
    from db.session import SessionLocal

    with SessionLocal() as db:
        publishable_namaste(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: prepare the database and in-memory indexes."""
    logger.info("Initializing AYUSH EMR Terminology Microservice (env=%s)...", settings.APP_ENV)
    try:
        init_db()
        logger.info("Database initialised.")
    except DatabaseConfigError:
        raise  # never serve with an unusable/unmigrated database
    except Exception as e:
        if settings.is_production:
            raise
        logger.warning("Could not initialise database on startup: %s. Starting degraded (non-production only).", e)

    try:
        state = get_app_state()
        state.init_hash_index()
        _warm_concept_cache()
    except Exception as e:
        if settings.is_production:
            raise
        logger.warning("Could not initialize app state singletons: %s", e)

    yield
    logger.info("Shutting down AYUSH EMR Terminology Microservice...")


docs_on = settings.docs_enabled
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.VERSION,
    description="AYUSH EMR Terminology Microservice (NAMASTE, ICD-11-TM2, FHIR R4, NHCX)",
    lifespan=lifespan,
    docs_url="/docs" if docs_on else None,
    redoc_url="/redoc" if docs_on else None,
    openapi_url="/openapi.json" if docs_on else None,
)

install_error_handlers(app)

# Middleware. add_middleware wraps: the LAST one added is the OUTERMOST layer.
# Order (outer -> inner): security headers, CORS, body-size limit, rate limit, timing.
app.add_middleware(RequestTimingMiddleware)
app.add_middleware(
    RateLimitMiddleware,
    per_minute=settings.RATE_LIMIT_PER_MINUTE,
    auth_fail_per_minute=settings.AUTH_FAIL_LIMIT_PER_MINUTE,
)
app.add_middleware(RequestSizeLimitMiddleware, max_bytes=settings.MAX_REQUEST_BYTES)

origins = settings.ALLOWED_ORIGINS
if isinstance(origins, str):
    origins = [origins]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex=settings.ALLOWED_ORIGIN_REGEX,  # None unless explicitly configured
    allow_credentials=False,  # credentials travel in the Authorization/X-API-Key header, not cookies
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key", "Accept"],
)
app.add_middleware(SecurityHeadersMiddleware, hsts=settings.is_production)

# ── Routes ─────────────────────────────────────────────────────────────────
# Access control is attached HERE, per router, so a new route cannot be exposed by omission.
# Routers that need finer rules (read vs write) declare per-route permissions themselves.
terminology_read = [Depends(require_permission("Terminology", "read"))]

app.include_router(health.router)  # public: liveness / readiness
app.include_router(metadata.router)  # /metadata is public by FHIR convention; versions route is protected inside
app.include_router(auth.router)  # validates credentials and returns the current principal
app.include_router(expand.router, dependencies=terminology_read)
app.include_router(translate.router, dependencies=terminology_read)
app.include_router(bundle.router)  # per-route permission
app.include_router(analytics.router)  # per-route permission
app.include_router(claims.router)  # per-route permission
app.include_router(history.router, prefix="/api")  # per-route permission
app.include_router(privacy.router, prefix="/api")  # per-route permission

app.include_router(fhir_codesystem.router, dependencies=terminology_read)
app.include_router(fhir_conceptmap.router, dependencies=terminology_read)
app.include_router(fhir_expand.router, dependencies=terminology_read)
app.include_router(fhir_ops.router, dependencies=terminology_read)
app.include_router(fhir_translate.router, dependencies=terminology_read)
app.include_router(fhir_bundle.router)  # per-route permission


@app.get("/")
def read_root():
    return {"service": settings.APP_NAME, "version": settings.VERSION, "health": "/health"}
