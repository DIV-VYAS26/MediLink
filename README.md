# MediLink

Bridging Traditional Medicine with Modern Healthcare through Seamless Ayurvedic Data Interoperability.

**AYUSH EMR Terminology Microservice.** Full project context: [updated overview.md](updated%20overview.md).

FastAPI service that maps traditional Indian medicine terms (NAMASTE: Ayurveda, Siddha, Unani) to ICD-11 TM2, exposes them as FHIR R4 terminology resources, and validates FHIR Bundles for NHCX claim readiness.

> **Status: pre-production.** Data in this repo is sample/demo data (placeholder TM2 codes). Not for clinical use. Progress toward production is tracked in [docs/PRODUCTION_CHECKLIST.md](docs/PRODUCTION_CHECKLIST.md); decisions in [docs/DECISIONS.md](docs/DECISIONS.md); measured starting point in [docs/BASELINE.md](docs/BASELINE.md).

## Layout
| Path | Purpose |
|---|---|
| `api/` | FastAPI app, routes (`routes/`, `routes/fhir/`), validators and rule files |
| `db/` | SQLAlchemy models and session handling |
| `etl/` | NAMASTE CSV ingestor, FHIR generator, WHO ICD-11 client and sync scheduler |
| `fhir_tools/` | Condition builder, Bundle builder, problem-list (double-coding) workflow, Bundle validation |
| `indexing/` | In-memory hash index (exact lookup). Embedding/vector modules are stubs. |
| `security/` | Auth, access-control and audit stubs (**not production-safe yet**) |
| `frontend/` | Next.js 16 / React 19 / Tailwind UI |
| `tests/` | pytest suite. `xfail` tests document known bugs and flip when fixed |

## Run locally
```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # edit values
uvicorn api.main:app --reload --port 8000
```
Without a reachable Postgres the app falls back to a local SQLite file (development only). API docs: http://localhost:8000/docs

Frontend:
```bash
cd frontend && npm install && npm run dev      # http://localhost:3000
```
Set `NEXT_PUBLIC_API_BASE_URL` to point at the API.

Docker (frontend, backend and PostgreSQL/pgvector):
```bash
docker compose up --build
```
Open http://localhost:3002. The backend is at http://localhost:8001 and API docs at
http://localhost:8001/docs. Override `MEDILINK_FRONTEND_PORT`, `MEDILINK_BACKEND_PORT`, or
`MEDILINK_DB_PORT` if those host ports are unavailable. Docker stores PostgreSQL data in the
`pgdata` named volume. Container restart/rebuild preserves accounts; `down -v` deletes that volume.

## Accounts and roles
Signup now creates a PostgreSQL-backed account, rather than a browser-local demo account.
Emails are normalized and unique across roles. Passwords are hashed with Argon2id; browser sessions
use expiring HttpOnly cookies and CSRF protection. Old browser-only demo accounts are not migrated:
register again through the new signup form. Shared demo login is disabled in the Docker stack.

Create the first administrator interactively (the password is not stored in shell history):
```bash
docker-compose exec backend python -m security.manage_users
# With Docker Compose v2 installed as a plugin, use: docker compose ...
```
For a local Python run, initialize the database first, then run
`.venv/bin/python -m security.manage_users` against the same database as the API.

1. Sign up as a **patient** or **doctor**, then sign in using that account type.
2. Patients get immediate access to their own profile, consent settings, history, and care team.
3. Doctor accounts start **pending**. An administrator approves them under **Accounts**.
4. Under **Patient assignments**, an administrator links a registered patient ID to an approved doctor ID
   (IDs appear in Accounts). Doctors cannot self-assign patients or take over an assignment.
5. The patient grants treatment consent under **Profile**. Docker enables consent enforcement.
6. Approved doctors can add clinical history and FHIR records only for currently assigned patients.
   Patients cannot add diagnoses, create mappings, use translation tools, or manage other accounts.
7. Administrators manage accounts, assignments, and system tools; they cannot write clinical diagnoses.

Administrators can create additional administrators through Accounts. Public administrator signup is
not available. Disabling an account revokes its sessions. `SESSION_HOURS` controls session duration
(default 12 hours). ABHA is optional; internal patient IDs identify patient records.

Deployment details and limitations: [account setup](docs/runbooks/accounts.md).
Email verification and password-reset delivery are not implemented; configure these before opening
public registration. The included Docker Compose profile is local development, not a production deployment.

## Checks
```bash
ruff check .
pytest
cd frontend && npm run lint && npm test && npm run build -- --webpack
```
CI (`.github/workflows/ci.yml`) runs checks on Python 3.11 and 3.12.

## Integration API credentials
Existing machine integrations can still use independently generated API keys:
```bash
python -m security.manage_keys create --name "Clinic A" --role doctor --practitioner-id AYU-1
```
Send `Authorization: Bearer <key>` or `X-API-Key`. These are separate from browser user sessions;
see [security runbook](docs/runbooks/security.md) for the legacy credential access model.

## Main endpoints
- Terminology search/translate: `GET /$expand?q=`, `POST /$translate`
- FHIR terminology: `GET /fhir/CodeSystem[/namaste-ayush|/icd11-tm2]`, `GET /fhir/ConceptMap[/...]`, `GET /fhir/ValueSet[/$expand|/namaste-ayush]`,
  `GET|POST /fhir/CodeSystem/$lookup`, `.../$validate-code`, `POST /fhir/ConceptMap/$translate`, `GET /metadata` (CapabilityStatement)
- Clinical: `POST /Bundle`, `POST /fhir/Bundle`, `POST /fhir/problem-list/double-code`, `GET /fhir/problem-list/{patient_id}`, `/api/history`, `/api/connections`
- Privacy: `/api/consents`, `/api/admin/patients/{id}/export|DELETE`, `/api/admin/audit/verify`
- Reporting: `/analytics/*` (researcher/admin, small groups suppressed), `/claims/*`

## Important data note
In the source data most `tm2_code` values are NAMASTE's own codes. Only about 11% of concepts carry a real ICD-11 TM2 code; the rest are reported as **unmapped**. See [docs/DECISIONS.md](docs/DECISIONS.md) (D9, D12).

## Architecture
See [docs/architecture.md](docs/architecture.md). Note: that document still describes a planned 384-dim embedding design; the code uses 768 and semantic search is currently removed (see D7 in DECISIONS.md).
