# Security runbook

## Authentication
API keys with roles (decision D3). Clients send `Authorization: Bearer <key>` or `X-API-Key: <key>`.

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
| Role | Terminology read | Clinical read/write | Connections / consent | Claims | Analytics | Admin (export/erase/audit verify) |
|---|---|---|---|---|---|---|
| admin | yes | all patients | yes | yes | yes | yes |
| doctor, practitioner | yes | own/connected patients | yes | doctor: yes | no | no |
| insurance_clerk | yes | no | no | yes | no | no |
| researcher | yes | no | no | no | yes | no |

Public routes: `/health`, `/`, `/metadata` (FHIR CapabilityStatement). `/docs` is public only outside production.
A test (`tests/test_security.py`) walks every route and fails if one answers without credentials unless it is on the public list.

## Patient-level access
Doctors/practitioners can read a patient only if they recorded data for that patient or a doctor-patient connection carries their practitioner id; unauthorised lookups return 404 so existence is not revealed. **Limitation:** connections are created by the clinician (self-asserted). Patient consent (below) is the control that backs them; linking to ABDM consent artefacts is future work.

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
- CORS: explicit origins only, no credentials mode, no wildcard regex.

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
- No MFA or key-rotation automation; rotation is manual via the CLI.
- Rate limits are per process (see above).
- Analytics suppression protects against small cells only; it is not differential privacy.
