"""
Manage API keys.

    python -m security.manage_keys create --name "Clinic A EMR" --role doctor --practitioner-id AYU-1
    python -m security.manage_keys list
    python -m security.manage_keys revoke <key-id>
    python -m security.manage_keys verify-audit

The full key is printed ONCE at creation. Only its hash is stored; it cannot be recovered.
"""
from __future__ import annotations

import argparse
import datetime
import sys

from db.models import ApiKey
from db.session import SessionLocal
from security.audit_logger import verify_chain
from security.auth import ROLES, create_api_key, revoke_api_key


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="manage_keys", description=__doc__.strip().splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("create")
    c.add_argument("--name", required=True)
    c.add_argument("--role", required=True, choices=ROLES)
    c.add_argument("--practitioner-id")
    c.add_argument("--expires-in-days", type=int, help="omit for a non-expiring key")

    sub.add_parser("list")
    r = sub.add_parser("revoke")
    r.add_argument("key_id")
    sub.add_parser("verify-audit")

    args = parser.parse_args(argv)
    with SessionLocal() as db:
        if args.cmd == "create":
            expires = None
            if args.expires_in_days:
                expires = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=args.expires_in_days)
            key, row = create_api_key(db, args.name, args.role, args.practitioner_id, expires)
            print(f"key id : {row.id}\nrole   : {row.role}\nkey    : {key}\n(store it now; it is not shown again)")
        elif args.cmd == "list":
            for k in db.query(ApiKey).order_by(ApiKey.created_at):
                state = "revoked" if k.revoked_at else ("active" if k.is_active else "inactive")
                print(f"{k.id}  {k.key_prefix}  {k.role:<14} {state:<8} {k.name}")
        elif args.cmd == "revoke":
            ok = revoke_api_key(db, args.key_id)
            print("revoked" if ok else "no such key")
            return 0 if ok else 1
        elif args.cmd == "verify-audit":
            report = verify_chain(db)
            print(f"ok={report.ok} checked={report.checked} first_bad_seq={report.first_bad_seq} {report.problem or ''}")
            return 0 if report.ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
