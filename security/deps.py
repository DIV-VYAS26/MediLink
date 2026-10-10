"""Reusable route dependencies: authenticate, authorise, and audit denials."""
from __future__ import annotations

from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from db.models import AuditLog
from db.session import get_db
from security.audit_logger import AuditEvent, AuditLogger, get_audit_logger
from security.auth import Principal, get_current_user
from security.netutil import get_client_ip
from security.pbac_engine import PBACEngine, get_pbac_engine


def client_ip_of(request: Request) -> str:
    return get_client_ip(request)


def require_permission(resource: str, action: str) -> Callable[..., Principal]:
    """Dependency factory: 401 if unauthenticated, 403 (audited) if the role lacks the permission."""

    def _dependency(
        request: Request,
        principal: Principal = Depends(get_current_user),
        db: Session = Depends(get_db),
        pbac: PBACEngine = Depends(get_pbac_engine),
        audit: AuditLogger = Depends(get_audit_logger),
    ) -> Principal:
        if principal.account_status != "active":
            raise HTTPException(403, detail={"message": "Your doctor account is awaiting administrator approval."})
        decision = pbac.evaluate(principal.role, resource, action)
        if not decision.allowed:
            # Best effort: a denied request must not become an error just because auditing failed.
            audit.log(
                db,
                AuditEvent(
                    event_type="PBAC_DENY",
                    actor_id=principal.sub,
                    practitioner_id=principal.practitioner_id,
                    action=action,
                    client_ip=client_ip_of(request),
                    details={"resource": resource, "role": principal.role, "path": request.url.path},
                ),
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "pbac_denied", "reason": decision.reason},
            )
        return principal

    return _dependency


def audit_or_refuse(
    audit: AuditLogger, db: Session, event: AuditEvent, *, rollback: bool = True
) -> AuditLog:
    """Record an audit entry in the current transaction; refuse the operation (503) if that fails."""
    row = audit.log(db, event)
    if row is None:
        if rollback:
            db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "audit_unavailable", "message": "Refused: the audit log could not be recorded."},
        )
    return row


def actor_of(principal: Optional[Principal]) -> Optional[str]:
    return principal.sub if principal else None
