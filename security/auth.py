"""
Authentication: API keys with roles.

Clients send ``Authorization: Bearer <key>`` (or ``X-API-Key: <key>``). Keys look like
``ayk_<8 hex prefix>_<secret>``. Only a SHA-256 hash of the secret is stored; verification is
constant-time. Everything callers need is exposed through ``get_current_user`` returning a
``Principal``, so another identity provider (e.g. ABHA/ABDM tokens) can later replace
``authenticate_request`` without touching any route.
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import logging
import secrets
from typing import Optional, Tuple

from fastapi import Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.config import get_settings
from db.models import ApiKey
from db.session import get_db

logger = logging.getLogger("ayush_emr.security.auth")

KEY_PREFIX_TAG = "ayk"
ROLES = ("admin", "doctor", "patient", "practitioner", "researcher", "insurance_clerk")
_LAST_USED_REFRESH = datetime.timedelta(minutes=5)


class Principal(BaseModel):
    """The authenticated caller."""
    sub: str                              # stable id of the credential
    name: str = ""
    role: str
    practitioner_id: Optional[str] = None
    abha_id: Optional[str] = None
    patient_consent_id: Optional[str] = None
    patient_id: Optional[str] = None
    user_id: Optional[str] = None
    email: Optional[str] = None
    account_status: str = "active"


# ── key material ────────────────────────────────────────────────────────────

def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def generate_key() -> Tuple[str, str, str]:
    """Return (full_key, prefix, key_hash). The full key must be shown to the user once and never stored."""
    prefix = secrets.token_hex(4)
    secret = secrets.token_urlsafe(32)
    return f"{KEY_PREFIX_TAG}_{prefix}_{secret}", prefix, hash_secret(secret)


def parse_key(token: str) -> Optional[Tuple[str, str]]:
    """Split ``ayk_<prefix>_<secret>`` into (prefix, secret); None if malformed."""
    parts = token.split("_", 2)
    if len(parts) != 3 or parts[0] != KEY_PREFIX_TAG or len(parts[1]) != 8 or not parts[2]:
        return None
    return parts[1], parts[2]


def create_api_key(
    db: Session,
    name: str,
    role: str,
    practitioner_id: Optional[str] = None,
    expires_at: Optional[datetime.datetime] = None,
) -> Tuple[str, ApiKey]:
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    full_key, prefix, key_hash = generate_key()
    row = ApiKey(
        name=name, key_prefix=prefix, key_hash=key_hash, role=role,
        practitioner_id=practitioner_id, expires_at=expires_at,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return full_key, row


def revoke_api_key(db: Session, key_id: str) -> bool:
    row = db.query(ApiKey).filter(ApiKey.id == key_id).first()
    if row is None:
        return False
    row.is_active = False
    row.revoked_at = datetime.datetime.now(datetime.timezone.utc)
    db.commit()
    return True


# ── request authentication ──────────────────────────────────────────────────

def _as_utc(dt: datetime.datetime) -> datetime.datetime:
    return dt.replace(tzinfo=datetime.timezone.utc) if dt.tzinfo is None else dt.astimezone(datetime.timezone.utc)


def _token_from_headers(authorization: Optional[str], x_api_key: Optional[str]) -> Optional[str]:
    if authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip()
    if x_api_key and x_api_key.strip():
        return x_api_key.strip()
    return None


def authenticate_request(token: Optional[str], db: Session) -> Optional[Principal]:
    """Validate a presented credential. Returns None for any failure (no detail is leaked)."""
    if not token:
        return None
    cfg = get_settings()

    if cfg.ALLOW_DEV_TOKEN and not cfg.is_production:
        demo_principals = {
            cfg.ABHA_MOCK_TOKEN: Principal(
                sub="dev-token", name="Development doctor", role="doctor", practitioner_id="DEV-0001"
            ),
            cfg.DEMO_DOCTOR_TOKEN: Principal(
                sub="demo-doctor", name="Dr. Asha Sharma", role="doctor", practitioner_id="DEMO-DR-001"
            ),
            cfg.DEMO_PATIENT_TOKEN: Principal(
                sub="demo-patient", name="Arjun Mehta", role="patient", abha_id="DEMO-PATIENT-001"
            ),
            cfg.DEMO_ADMIN_TOKEN: Principal(
                sub="demo-admin", name="MediLink Administrator", role="admin"
            ),
        }
        if token in demo_principals:
            logger.warning("Development token accepted (ALLOW_DEV_TOKEN). Never enable this in production.")
            return demo_principals[token]

    parsed = parse_key(token)
    if parsed is None:
        return None
    prefix, secret = parsed

    row = db.query(ApiKey).filter(ApiKey.key_prefix == prefix).first()
    expected = row.key_hash if row else hash_secret("")  # keep timing similar for unknown prefixes
    ok = hmac.compare_digest(hash_secret(secret), expected)
    if row is None or not ok or not row.is_active or row.revoked_at is not None:
        return None
    now = datetime.datetime.now(datetime.timezone.utc)
    if row.expires_at is not None and _as_utc(row.expires_at) <= now:
        return None

    if row.last_used_at is None or now - _as_utc(row.last_used_at) > _LAST_USED_REFRESH:
        row.last_used_at = now
        db.commit()

    return Principal(sub=row.id, name=row.name, role=row.role, practitioner_id=row.practitioner_id)


def get_current_user(
    request: Request,
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> Principal:
    """FastAPI dependency: 401 unless a valid credential is presented."""
    from security.accounts import authenticate_session

    token = _token_from_headers(authorization, x_api_key)
    principal = authenticate_request(token, db) if token else authenticate_session(request, db)
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "unauthenticated", "message": "A valid API key is required."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    request.state.principal = principal
    return principal
