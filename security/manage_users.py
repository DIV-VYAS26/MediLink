"""Create a real administrator without putting its password in shell history.

Docker: docker-compose exec backend python -m security.manage_users
Local:  .venv/bin/python -m security.manage_users
"""
import getpass

from sqlalchemy.exc import IntegrityError

from api.routes.auth import AdminCreateInput
from db.models import UserAccount
from db.session import SessionLocal
from security.accounts import PASSWORDS
from security.audit_logger import AuditEvent, AuditLogger
from security.deps import audit_or_refuse


def main():
    name = input("Administrator name: ").strip()
    email = input("Administrator email: ").strip()
    password = getpass.getpass("Password (at least 12 characters): ")
    if password != getpass.getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    try:
        payload = AdminCreateInput(name=name, email=email, password=password, role="admin")
    except ValueError:
        raise SystemExit("Enter a name, valid email, and a password of 12–128 characters.") from None
    with SessionLocal() as db:
        user = UserAccount(name=payload.name, email=payload.email, password_hash=PASSWORDS.hash(payload.password),
                           role="admin", status="active")
        db.add(user)
        try:
            db.flush()
            audit_or_refuse(AuditLogger(), db, AuditEvent(event_type="ADMIN_BOOTSTRAP", actor_id=user.id,
                                                         action="write", details={"user_id": user.id}))
            db.commit()
        except IntegrityError:
            db.rollback()
            if db.query(UserAccount.id).filter(UserAccount.email == payload.email).first():
                raise SystemExit("An account with this email already exists.") from None
            raise
    print("Administrator created. Sign in using the Administrator account type.")


if __name__ == "__main__":
    main()
