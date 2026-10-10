"""Database-backed account registration, authentication and administration."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.config import get_settings
from db.models import UserAccount, UserSession
from db.session import get_db
from security.accounts import (
    COOKIE_NAME, DUMMY_HASH, PASSWORDS, check_browser_request, find_session,
    principal_for, start_session, verify_password,
)
from security.audit_logger import AuditEvent, AuditLogger, get_audit_logger
from security.auth import Principal, get_current_user
from security.deps import audit_or_refuse, client_ip_of, require_permission

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=1, max_length=128)
    role: Literal["patient", "doctor", "admin"]

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower() if isinstance(value, str) else value


class SignupInput(LoginInput):
    name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=12, max_length=128)
    role: Literal["patient", "doctor"]

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name is required.")
        return value.strip()


class AdminCreateInput(SignupInput):
    role: Literal["patient", "doctor", "admin"]


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    email: str
    role: str
    status: str


class StatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "disabled"]


def account_audit(request, db, audit, event, actor, target):
    audit_or_refuse(audit, db, AuditEvent(
        event_type=event, actor_id=actor, action="write", client_ip=client_ip_of(request),
        details={"user_id": target},
    ))


def insert_user(db, payload, status):
    user = UserAccount(name=payload.name, email=payload.email,
                       password_hash=PASSWORDS.hash(payload.password), role=payload.role, status=status)
    db.add(user)
    try:
        db.flush()  # the unique constraint also handles simultaneous signup requests
    except IntegrityError:
        db.rollback()
        if db.query(UserAccount.id).filter(UserAccount.email == payload.email).first():
            raise HTTPException(409, detail={"message": "An account with this email already exists. Please sign in."}) from None
        raise
    return user


@router.post("/signup", status_code=201)
def signup(payload: SignupInput, request: Request, response: Response, db: Session = Depends(get_db),
           audit: AuditLogger = Depends(get_audit_logger)):
    check_browser_request(request)
    user = insert_user(db, payload, "pending" if payload.role == "doctor" else "active")
    account_audit(request, db, audit, "ACCOUNT_REGISTER", user.id, user.id)
    csrf = start_session(request, response, db, user)
    db.commit()
    return {**principal_for(user).model_dump(), "csrf_token": csrf}


@router.post("/login")
def login(payload: LoginInput, request: Request, response: Response, db: Session = Depends(get_db),
          audit: AuditLogger = Depends(get_audit_logger)):
    check_browser_request(request)
    user = db.query(UserAccount).filter(UserAccount.email == payload.email).with_for_update().first()
    valid = verify_password(user.password_hash if user else DUMMY_HASH, payload.password)
    if not valid or not user or user.role != payload.role or user.status == "disabled":
        account_audit(request, db, audit, "LOGIN_FAILED", user.id if user else None, user.id if user else None)
        db.commit()
        raise HTTPException(401, detail={"message": "Email, password or account type is incorrect, or the account is unavailable."})
    if PASSWORDS.check_needs_rehash(user.password_hash):
        user.password_hash = PASSWORDS.hash(payload.password)
    account_audit(request, db, audit, "LOGIN_SUCCESS", user.id, user.id)
    csrf = start_session(request, response, db, user)
    db.commit()
    return {**principal_for(user).model_dump(), "csrf_token": csrf}


@router.get("/me", response_model=Principal)
def current_identity(principal: Principal = Depends(get_current_user)):
    return principal


@router.get("/csrf")
def csrf_token(request: Request, db: Session = Depends(get_db), principal: Principal = Depends(get_current_user)):
    session = find_session(request, db)
    if not session or session.user_id != principal.sub:
        raise HTTPException(401, detail={"message": "A browser session is required."})
    return {"csrf_token": session.csrf_token}


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db),
           principal: Principal = Depends(get_current_user), audit: AuditLogger = Depends(get_audit_logger)):
    session = find_session(request, db)
    if session and session.user_id == principal.sub:
        db.delete(session)
    account_audit(request, db, audit, "LOGOUT", principal.sub, principal.sub)
    db.commit()
    response.delete_cookie(COOKIE_NAME, path="/", secure=get_settings().is_production,
                           httponly=True, samesite="lax")


@router.get("/users", response_model=list[AccountOut])
def list_users(limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0),
               db: Session = Depends(get_db), principal: Principal = Depends(require_permission("Account", "manage"))):
    return db.query(UserAccount).order_by(UserAccount.created_at.desc(), UserAccount.id).limit(limit).offset(offset).all()


@router.post("/users", response_model=AccountOut, status_code=201)
def create_user(payload: AdminCreateInput, request: Request, db: Session = Depends(get_db),
                principal: Principal = Depends(require_permission("Account", "manage")),
                audit: AuditLogger = Depends(get_audit_logger)):
    user = insert_user(db, payload, "active")
    account_audit(request, db, audit, "ACCOUNT_CREATE", principal.sub, user.id)
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=AccountOut)
def update_status(user_id: str, payload: StatusInput, request: Request, db: Session = Depends(get_db),
                  principal: Principal = Depends(require_permission("Account", "manage")),
                  audit: AuditLogger = Depends(get_audit_logger)):
    # Lock all admin rows in stable order so concurrent changes cannot remove the last active admin.
    admins = db.query(UserAccount).filter(UserAccount.role == "admin").order_by(UserAccount.id).with_for_update().all()
    user = db.query(UserAccount).filter(UserAccount.id == user_id).populate_existing().with_for_update().first()
    if not user:
        raise HTTPException(404, detail={"message": "Account not found."})
    if payload.status == "disabled" and (user.id == principal.sub or (
        user.role == "admin" and user.status == "active" and sum(a.status == "active" for a in admins) <= 1
    )):
        raise HTTPException(409, detail={"message": "You cannot disable yourself or the last active administrator."})
    user.status = payload.status
    if payload.status == "disabled":
        db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    account_audit(request, db, audit, "ACCOUNT_STATUS_CHANGE", principal.sub, user.id)
    db.commit()
    return user


@router.get("/profile")
def profile(principal: Principal = Depends(require_permission("Profile", "read"))):
    return principal
