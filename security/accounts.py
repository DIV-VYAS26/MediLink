"""Passwords and opaque cookie sessions for application accounts."""
import datetime
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request, Response
from sqlalchemy.orm import Session

from api.config import get_settings
from db.models import UserAccount, UserSession
from security.auth import Principal, _as_utc, hash_secret

COOKIE_NAME = "medilink_session"
PASSWORDS = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))


def verify_password(encoded: str, password: str) -> bool:
    try:
        return PASSWORDS.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def principal_for(user: UserAccount) -> Principal:
    return Principal(
        sub=user.id, user_id=user.id, name=user.name, email=user.email,
        role=user.role, account_status=user.status,
        practitioner_id=user.id if user.role == "doctor" else None,
        patient_id=user.id if user.role == "patient" else None,
    )


def check_browser_request(request: Request) -> None:
    """Require a non-simple browser request and reject untrusted origins, including login CSRF."""
    if request.headers.get("x-medilink-request") != "1":
        raise HTTPException(403, detail={"message": "Missing browser request header."})
    origin = request.headers.get("origin")
    if origin and origin not in get_settings().ALLOWED_ORIGINS:
        raise HTTPException(403, detail={"message": "Untrusted request origin."})


def find_session(request: Request, db: Session) -> UserSession | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    session = db.query(UserSession).filter(UserSession.token_hash == hash_secret(token)).first()
    if not session or _as_utc(session.expires_at) <= datetime.datetime.now(datetime.timezone.utc):
        return None
    return session


def authenticate_session(request: Request, db: Session) -> Principal | None:
    session = find_session(request, db)
    if not session:
        return None
    user = db.get(UserAccount, session.user_id)
    if not user or user.status == "disabled":
        return None
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_browser_request(request)
        if not hmac.compare_digest(request.headers.get("x-csrf-token", ""), session.csrf_token):
            raise HTTPException(403, detail={"message": "Invalid CSRF token. Refresh and try again."})
    return principal_for(user)


def start_session(request: Request, response: Response, db: Session, user: UserAccount) -> str:
    # Rotate an existing session at every login; never reuse an anonymous/client-supplied token.
    old = find_session(request, db)
    if old:
        db.delete(old)
    now = datetime.datetime.now(datetime.timezone.utc)
    db.query(UserSession).filter(UserSession.expires_at <= now).delete(synchronize_session=False)
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    lifetime = get_settings().SESSION_HOURS * 3600
    db.add(UserSession(user_id=user.id, token_hash=hash_secret(token), csrf_token=csrf,
                       created_at=now, expires_at=now + datetime.timedelta(seconds=lifetime)))
    response.set_cookie(COOKIE_NAME, token, max_age=lifetime, httponly=True,
                        secure=get_settings().is_production, samesite="lax", path="/")
    return csrf
