from functools import lru_cache
from typing import List, Optional, Union
from pydantic import Field, field_validator
try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
except ImportError:
    try:
        from pydantic import BaseSettings
        SettingsConfigDict = None
    except ImportError:
        # Minimal BaseSettings fallback using pydantic BaseModel
        from pydantic import BaseModel
        class BaseSettings(BaseModel):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
        SettingsConfigDict = None

class Settings(BaseSettings):
    APP_NAME: str = "AYUSH EMR Terminology Microservice"
    APP_ENV: str = "development"
    VERSION: str = "1.0.0"
    LOG_LEVEL: str = "INFO"
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    
    SECRET_KEY: str = "default_secret_key_change_in_production"

    # Demo/sample data (hardcoded sample mappings, seeded demo patients, fake analytics).
    # Unset => enabled everywhere except APP_ENV=production. Never enable in production.
    ALLOW_DEMO_DATA: Optional[bool] = None

    # API docs (/docs, /redoc, /openapi.json). Unset => enabled except in production.
    DOCS_ENABLED: Optional[bool] = None

    # ── Request protection ──────────────────────────────────────────────────
    RATE_LIMIT_PER_MINUTE: int = 120          # per authenticated principal (or client IP if anonymous)
    AUTH_FAIL_LIMIT_PER_MINUTE: int = 10      # failed authentications per client IP
    MAX_REQUEST_BYTES: int = 5_000_000        # request body cap (FHIR Bundles included)
    TRUST_PROXY_HEADERS: bool = False         # honour X-Forwarded-For (only behind a trusted proxy)
    ALLOWED_ORIGIN_REGEX: Optional[str] = None  # extra CORS origins as a regex; unset in production unless needed

    # ── Terminology provenance (published in FHIR metadata) ─────────────────
    # Who is named as publisher of the FHIR resources this server produces. This server is NOT an
    # official publication of the Ministry of AYUSH or WHO unless the owner arranges that.
    PUBLISHER_NAME: str = "AYUSH EMR Terminology Microservice (unofficial; not issued by the Ministry of AYUSH or WHO)"
    # Release identifier of the loaded NAMASTE dataset. Unset => "unversioned+<content hash>".
    DATASET_VERSION: Optional[str] = None
    # WHO ICD-11 release the TM2 codes belong to. Unset => no version is claimed.
    WHO_RELEASE_VERSION: Optional[str] = None
    # FHIR status of the published CodeSystem/ConceptMap until the content is clinically approved.
    TERMINOLOGY_STATUS: str = "draft"

    # ── Privacy / DPDP ──────────────────────────────────────────────────────
    REQUIRE_CONSENT_FOR_WRITES: bool = False  # when true, patient-data writes need an active consent record
    MIN_CELL_SIZE: int = 5                    # analytics: suppress groups smaller than this

    # Development convenience only: accept ABHA_MOCK_TOKEN as a "doctor". Refused in production.
    ALLOW_DEV_TOKEN: bool = False
    DEMO_DOCTOR_TOKEN: str = "medilink-demo-doctor"
    DEMO_PATIENT_TOKEN: str = "medilink-demo-patient"
    DEMO_ADMIN_TOKEN: str = "medilink-demo-admin"
    
    SESSION_HOURS: int = Field(12, ge=1, le=168)

    # CORS
    ALLOWED_ORIGINS: Union[str, List[str]] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    ]

    # Database
    POSTGRES_USER: str = "ayush_user"
    POSTGRES_PASSWORD: str = "ayush_password"
    POSTGRES_DB: str = "ayush_terminology_db"
    POSTGRES_HOST: str = "db"
    POSTGRES_PORT: int = 5432
    DATABASE_URL: str = "postgresql://ayush_user:ayush_password@db:5432/ayush_terminology_db"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_RECYCLE_SECONDS: int = 1800

    # ABHA OAuth 2.0 Configuration
    # Set ABHA_INTROSPECT_URL to an empty string to use the Mock provider (test/dev mode).
    ABHA_INTROSPECT_URL: str = ""
    ABHA_CLIENT_ID: str = ""
    ABHA_CLIENT_SECRET: str = ""
    # Mock token accepted by MockABHAProvider (non-production use only)
    ABHA_MOCK_TOKEN: str = "test-mock-token"

    # WHO ICD-11 MMS API Configuration
    WHO_USE_MOCK: bool = True
    WHO_API_URL: str = "https://id.who.int/icd/release/11/mms"
    WHO_TOKEN_URL: str = "https://icdaccessmanagement.who.int/connect/token"
    WHO_CLIENT_ID: str = ""
    WHO_CLIENT_SECRET: str = ""

    if SettingsConfigDict is not None:
        model_config = SettingsConfigDict(
            env_file=".env",
            env_file_encoding="utf-8",
            extra="ignore"
        )

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.lower() == "production"

    @property
    def docs_enabled(self) -> bool:
        if self.DOCS_ENABLED is not None:
            return self.DOCS_ENABLED
        return not self.is_production

    @property
    def demo_data_enabled(self) -> bool:
        if self.ALLOW_DEMO_DATA is not None:
            return self.ALLOW_DEMO_DATA
        return self.APP_ENV.lower() != "production"

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        return normalize_db_url(v)


def normalize_db_url(url: str) -> str:
    """
    Make a Postgres URL explicit about its driver. Cloud providers supply 'postgres://' and plain
    'postgresql://' is ambiguous: SQLAlchemy 2.1 maps it to psycopg (v3) but this project installs
    psycopg2, so an unqualified URL would fail to connect at runtime.
    """
    if not isinstance(url, str):
        return url
    for scheme in ("postgres://", "postgresql://"):
        if url.startswith(scheme):
            return "postgresql+psycopg2://" + url[len(scheme):]
    return url


_DEFAULT_SECRET = "default_secret_key_change_in_production"
_DEFAULT_DB_PASSWORD = "ayush_password"  # noqa: S105 - compared against, not used as a credential


def production_problems(cfg: "Settings") -> List[str]:
    """Return everything that makes this configuration unsafe for production (empty list = OK)."""
    problems: List[str] = []
    if cfg.SECRET_KEY == _DEFAULT_SECRET or cfg.SECRET_KEY.startswith("change_this") or len(cfg.SECRET_KEY) < 32:
        problems.append("SECRET_KEY must be set to a random value of at least 32 characters")
    if _DEFAULT_DB_PASSWORD in cfg.DATABASE_URL or _DEFAULT_DB_PASSWORD == cfg.POSTGRES_PASSWORD:
        problems.append("DATABASE_URL / POSTGRES_PASSWORD still use the default development password")
    origins = cfg.ALLOWED_ORIGINS if isinstance(cfg.ALLOWED_ORIGINS, list) else [cfg.ALLOWED_ORIGINS]
    if any(o.strip() == "*" for o in origins):
        problems.append("ALLOWED_ORIGINS must not contain '*'")
    if any("localhost" in o or "127.0.0.1" in o for o in origins):
        problems.append("ALLOWED_ORIGINS must not contain localhost origins")
    if cfg.ALLOW_DEMO_DATA:
        problems.append("ALLOW_DEMO_DATA must not be enabled")
    if cfg.ALLOW_DEV_TOKEN:
        problems.append("ALLOW_DEV_TOKEN must not be enabled")
    return problems


@lru_cache()
def get_settings() -> Settings:
    cfg = Settings()
    if cfg.is_production:
        problems = production_problems(cfg)
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))
    return cfg
