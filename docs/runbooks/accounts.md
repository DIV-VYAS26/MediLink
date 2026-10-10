# Account setup and validation

## Start locally

Use `docker-compose up -d --build` (or `docker compose` if the Compose plugin is installed).
The entrypoint applies migrations before serving. PostgreSQL is stored in the existing `pgdata` volume.
The default frontend is http://localhost:3002. Demo credentials and fake patient seeding are disabled
in this profile; existing demo records are retained for compatibility but are not connected to new accounts.

Create the first administrator:

```bash
docker-compose exec backend python -m security.manage_users
```

Enter the name, email and a password of 12–128 characters when prompted. No fixed admin password is
shipped. CLI access is privileged server access. Further administrators can be created in Accounts.

For Python development without Docker, use the same `DATABASE_URL` for the API, migrations and CLI.
Development can fall back to SQLite if PostgreSQL is unavailable. Run `alembic upgrade head` against
an existing migrated database; new development tables also initialize on API startup. Keep
`ALLOW_DEV_TOKEN=false`, `ALLOW_DEMO_DATA=false`, and `REQUIRE_CONSENT_FOR_WRITES=true` for real-account testing.

## Walk through the application

1. Register a patient; record the account ID from Profile.
2. Register a doctor. The saved account starts pending and cannot access clinical data.
3. Log in as Administrator, approve the doctor in Accounts, and copy both account IDs.
4. In Patient assignments, assign the patient to the doctor.
5. Log in as Patient and grant treatment consent in Profile.
6. Log in as Doctor and add clinical history using that patient's ID. The patient sees it in History.
7. Log out, restart containers, and sign in again. Accounts and existing records remain.
8. Try duplicate signup with the same email (including different case): it is refused.
9. Direct patient requests to clinical write/admin endpoints are refused; changing browser storage
   does not change the server-owned role or patient ID.

Doctor approval is a deliberate administrative decision; it does not itself verify medical qualifications.
The administrator must verify these before approving a clinical account.

## Sessions

Cookies are HttpOnly, SameSite=Lax, host-only, and Secure in production. PostgreSQL stores only the
session token's SHA-256 hash. Sessions expire after `SESSION_HOURS` (default 12), rotate at login,
and are deleted at logout or account disable. Expired sessions are purged when new sessions are issued.
Passwords are stored as salted Argon2id hashes, never browser hashes or plaintext. Validation responses
for auth endpoints omit rejected input so passwords are not reflected in errors.

The frontend uses the same-origin `/backend` proxy. API responses are not cached. Mutation requests
include X-MediLink-Request and a session-bound CSRF token obtained from `/api/auth/csrf`.
Login/signup reject untrusted origins and require a non-simple request header. CORS allows explicit
configured origins and credentials. Keep the public frontend origin in `ALLOWED_ORIGINS`.

Existing API keys remain an independent machine integration mechanism, with separate privileges and
revocation. Never issue a shared integration key to browser users. Dev tokens are disabled in Compose
and refused by the application in production.

## Public deployment work still required

The Compose file is explicitly a local development profile. Production needs HTTPS, production
settings, real database secrets, validated backups, and accurate proxy/IP configuration. Use
`APP_ENV=production` for Secure cookies and startup checks. Apply migrations before startup.

Email verification and forgotten-password email delivery are not implemented in this change.
Connect a mail provider and add verified-email/token flows before opening public registration.
Rate-limit counters are currently per process; use gateway/shared limits when scaling. Account
lockout recovery and MFA should be designed before broader clinical deployment. No ABHA credentials
are required for local account signup or login.

Never run `docker-compose down -v` to restart the project: it destroys the database volume.
Use `docker-compose restart`, or `docker-compose up -d --build` after code changes.
