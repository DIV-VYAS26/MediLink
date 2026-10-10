# Security runbook

## Authentication
Browser accounts use Argon2id passwords and database-backed HttpOnly cookie sessions. See [accounts](accounts.md).
Machine integrations use API keys with roles (decision D3). Clients send `Authorization: Bearer <key>` or `X-API-Key: <key>`.

```bash
python -m security.manage_keys create --name "Clinic A EMR" --role doctor --practitioner-id AYU-10492 --expires-in-days 365
python -m security.manage_keys list
python -m security.manage_keys revoke <key-id>
python -m security.manage_keys verify-audit
```
- The full key is shown **once**. Only a SHA-256 hash is stored.
- Give every integration its own key; revoke on staff change or suspected leak. Prefer expiring keys.
- Swapping in another identity provider (e.g. ABHA/ABDM) means changing `security.auth.authenticate_request`; no route changes.
- `ALLOW_DEV_TOKEN` exists for local development only and is refused in production.

## Roles and permissions (deny by default, `security/pbac_engine.py`)
| Role | Terminology tools | Clinical data | Assignments / consent | System tools |
|---|---|---|---|---|
| admin | yes | read for administration; no diagnosis writes | manage assignments and consent | account management, analytics, audit, export/erase |
| approved doctor | yes | read/write currently assigned patients | read assignments and consent; cannot self-assign | own patient claims |
| patient | no | own records, read only | own assignment; grant/withdraw own consent | no |

Public routes include `/api/auth/login` and `/api/auth/signup`, plus `/health`, `/`, `/metadata`.
`/docs` is public only outside production. Signup accepts only doctor/patient roles and doctors start pending.
A test walks every route and checks that all other routes require credentials.

## Patient-level access
Application accounts use stable user IDs and internal patient IDs (ABHA is optional). Every browser
request resolves current account status from the database. A pending doctor cannot use clinical tools.
Assigned doctors lose access on reassignment, including to records they wrote earlier. Patients can
only read records matching their internal ID. Only admins can assign registered active patients to
approved doctors. FHIR writes are checked against the assigned patient before persistence.

Legacy machine API keys keep their existing recorded-by/connected-patient access model and can ingest
records for external patient IDs. They are privileged integration credentials, never browser login
credentials. Use narrowly scoped integration credentials and retire unused keys. They do not inherit
browser account disabling or doctor approval, so revoke them separately when retiring an integration.

## Audit log
Append-only and hash-chained (`seq`, `prev_hash`, `entry_hash`). `GET /api/admin/audit/verify` or `python -m security.manage_keys verify-audit` recomputes the chain and reports the first break. Entries hold ids and counts, never patient names, ABHA numbers or free text.
- Writes of patient data are refused (503) if the audit entry cannot be recorded.
- Tamper-evidence is not tamper-prevention. In production also run (as DB owner) so the app role cannot alter history:
  ```sql
  REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM <app_role>;
  ```
  and ship audit rows to write-once storage on a schedule. **Not yet done: deploy-time task (Phase 9).**

## Request protection
- Rate limit: `RATE_LIMIT_PER_MINUTE` per credential (per IP when anonymous); `AUTH_FAIL_LIMIT_PER_MINUTE` failed authentications per IP lock that address out for the window.
- **Counters are per process.** With several instances each enforces its own limit; use a shared store (Redis) or enforce at the gateway before scaling out.
- `MAX_REQUEST_BYTES` caps bodies (also when streamed). Security headers, `no-store` caching and (in production) HSTS on every response.
- `TRUST_PROXY_HEADERS=true` only behind a proxy you control that sets `X-Forwarded-For`; otherwise attackers can spoof their address.
- CORS: explicit origins with credentials mode and CSRF headers. Browser mutation requests must use an exact allowed origin (if supplied) and the non-simple X-MediLink-Request header; authenticated cookie mutations also require a session-bound X-CSRF-Token.

## Startup guard
With `APP_ENV=production` the application refuses to start if `SECRET_KEY` is default/short, the database still uses the development password, CORS contains `*` or localhost, or demo/dev switches are on (`api/config.py: production_problems`).

## Encryption (deploy-time, NOT in application code)
- **In transit:** terminate TLS 1.2+ at the load balancer/proxy; HSTS is already emitted. Use TLS for the Postgres connection (`sslmode=require` in `DATABASE_URL`).
- **At rest:** enable disk/volume encryption for the Postgres volume and for backups (managed-database encryption or LUKS). Application-level column encryption of patient name/ABHA number is a recommended further step.
- Status: **to be configured and verified at deployment; not testable from this repository.**

## Dependency and secret scanning
CI runs `pip-audit`, `npm audit --audit-level=high` and gitleaks. Last local run (2026-10-03): no known vulnerabilities in Python or production npm dependencies; no secret patterns in the tree.

## Known gaps
- No independent security review or penetration test yet (Phase 5 gate requires one).
- Email verification, password-reset email delivery, and MFA remain deployment prerequisites for public onboarding.
- No key-rotation automation; rotation is manual via the CLI.
- Rate limits are per process (see above).
- Analytics suppression protects against small cells only; it is not differential privacy.
