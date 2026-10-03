# MediLink (AYUSH EMR Terminology Microservice): Updated Overview

Snapshot date: 2026-10-03. This document consolidates what the project is, what it does, how it is built, what was done to it during the production-readiness work, and what is still open. Detail lives in the linked files; this is the map.

Related documents: [README.md](README.md) · [docs/PRODUCTION_CHECKLIST.md](docs/PRODUCTION_CHECKLIST.md) · [docs/DECISIONS.md](docs/DECISIONS.md) · [docs/BASELINE.md](docs/BASELINE.md) · [docs/architecture.md](docs/architecture.md) (outdated, see section 12) · [docs/runbooks/](docs/runbooks/) · [docs/compliance/](docs/compliance/)

---

## 1. What the project is

A web service that lets electronic medical record (EMR) systems work with **traditional Indian medicine diagnoses** (Ayurveda, Siddha, Unani) alongside international coding standards.

- **NAMASTE** (National AYUSH Morbidity and Standardized Terminologies Electronic portal, Ministry of AYUSH) defines standard terms for traditional diagnoses, in transliterated Sanskrit, Tamil and Arabic/Urdu.
- **ICD-11 TM2** (WHO's Traditional Medicine Module 2) is the international classification for those conditions.
- Insurers and national statistics understand ICD, not traditional terms. The service bridges the two: search a term, translate it, record a diagnosis with both codes ("double coding"), and check whether the record looks ready for an insurance claim (NHCX).

It exposes everything as **FHIR R4** resources and operations so EMRs can integrate with standard tooling.

**Current maturity: pre-production.** The code, tests and security model are substantially built. The terminology data, hosting, official rule sets, clinical review and an independent security review are not done (section 10). It is not for clinical use yet.

## 2. Features

### Terminology
- **Search** `GET /$expand?q=`: exact match, then literal substring match, over about 7,400 AYUSH concepts. No match returns an empty list (the earlier fake "semantic" tier was removed).
- **Translate** `POST /$translate`: NAMASTE term/code to ICD-11 TM2, reporting honestly when a concept has no TM2 mapping.
- **FHIR terminology**: CodeSystem (NAMASTE, TM2 fragment), ConceptMap (NAMASTE to TM2 and reverse), ValueSet with `$expand` and `$validate-code`, CodeSystem `$lookup` and `$validate-code`, ConceptMap `$translate` (standard `Parameters` in and out), and a public CapabilityStatement at `/metadata`.

### Clinical
- **Bundle ingestion** `POST /Bundle` and `POST /fhir/Bundle`: one shared pipeline (structure validation, consent check, ICD-11 rule validation of every coding, NHCX readiness, optional correction log, persist, audit, single commit).
- **Double coding** `POST /fhir/problem-list/double-code` and `POST /fhir/Condition`: resolves a traditional term, builds a FHIR Condition and Bundle with the NAMASTE coding, plus TM2 and biomedicine codings only when genuinely available.
- **Problem list, history, doctor-patient connections**, with pagination and per-patient access control.

### Claims and reporting
- **NHCX claim readiness** dashboard and re-validation (`/claims/*`), driven by rule files. The rules shipped are development rules, labelled as such.
- **Ministry analytics** (`/analytics/*`): aggregates computed from stored conditions, with small groups hidden so counts cannot single out a patient.

### Privacy and operations
- **Consent records** (grant, list, revoke), optional enforcement before patient-data writes.
- **Data-subject rights**: admin export and erasure of one patient's data, both audited.
- **Tamper-evident audit log** (hash chain) with a verify endpoint and CLI.
- **API keys with roles**, managed by a command-line tool.
- **Admin reindex** of the in-memory search index.

## 3. Tech stack

| Area | Technology |
|---|---|
| Backend | Python 3.11+ (developed on 3.14), FastAPI, Uvicorn, Pydantic v2 |
| Database | PostgreSQL 16 with pgvector (target); SQLite fallback for development only |
| ORM / migrations | SQLAlchemy 2.x, Alembic (migrations 0001 to 0004) |
| Data / ETL | pandas, httpx (WHO API client) |
| FHIR validation | `fhir.resources` (R4B models) used in tests |
| Auth | API keys with SHA-256 hashed secrets and a deny-by-default role policy |
| Frontend | Next.js 16, React 19, Tailwind 4, TypeScript (unfinished: see section 11) |
| Backend tests | pytest, pytest-cov, ruff (lint), mypy (configured, not gated) |
| Frontend tests | Vitest, Testing Library, axe-core |
| CI | GitHub Actions workflow (written, never run: no remote repository yet) |
| Packaging | Docker and docker-compose files (frontend service needs fixing) |

## 4. Project layout

| Path | Purpose |
|---|---|
| `api/` | FastAPI app: `main.py`, `config.py`, `errors.py`, `security_middleware.py`, `routes/` (terminology, clinical, claims, analytics, privacy, history, health, metadata), `routes/fhir/` (CodeSystem, ConceptMap, ValueSet, `$translate`, operations, Bundle), `services/` (Bundle ingestion, access control, consent, FHIR parameters, published-concept views), `validators/` and rule JSON files |
| `db/` | Models, session handling (environment rules), `codes.py` (code interpretation), `lookup.py` (the shared resolver), `seed.py` |
| `etl/` | NAMASTE CSV ingestor, FHIR generator, WHO ICD-11 client and sync scheduler |
| `fhir_tools/` | Condition builder, Bundle builder, double-coding workflow, Bundle validation (renamed from `fhir/`, which shadowed the FHIR library) |
| `indexing/` | In-memory search index, built from the database |
| `security/` | Authentication, access policy, audit logger and chain verification, key-management CLI, request helpers |
| `migrations/` | Alembic environment and versions |
| `tests/` | 221 backend tests, including conformance, security, ETL, gold-standard harness |
| `scripts/` | Load test, gold-set review gate, database backup and restore scripts |
| `frontend/` | Next.js app and its tests |
| `docs/` | Checklist, decisions, baseline, runbooks, compliance drafts |

## 5. Security model (built in Phase 5)

- **Authentication**: `Authorization: Bearer <key>` or `X-API-Key`. Keys look like `ayk_<prefix>_<secret>`; only a hash is stored; keys can expire and be revoked. Create with `python -m security.manage_keys create --name X --role doctor`.
- **Roles**: admin, doctor, practitioner, researcher, insurance_clerk. A deny-by-default policy table decides what each may do. Public routes: `/health`, `/`, `/metadata`.
- **No route exposed by omission**: a test walks every route and fails if one answers without credentials unless it is on the public list.
- **Patient-level access**: clinicians see only patients they recorded data for or are connected to; others get 404 (existence not revealed).
- **Audit**: every read and write of patient data is logged (ids only, never names or free text); writes are refused if the audit entry cannot be recorded.
- **Hardening**: rate limiting per credential plus a lockout for repeated failed logins, body-size cap, security headers, explicit CORS, API docs off in production, and a startup guard that refuses to boot in production with default secrets, default database password, wildcard or localhost CORS, or demo switches on.
- **Privacy**: consent records, export, erasure, small-group suppression in analytics.

Details: [docs/runbooks/security.md](docs/runbooks/security.md).

## 6. Important finding about the data

The source column called `tm2_code` is mostly **NAMASTE's own hierarchical code** (about 89% of concepts), not an ICD-11 TM2 code. Only 806 of 7,358 concepts (11%) carry a real TM2 code, in the compound form `SR11 (AAA-1)`. The original ingestion labelled every concept a verified TM2 mapping. The service now separates the two codes, and concepts without a genuine TM2 code are reported **unmapped** in every output.

Related data facts:
- 81 transliterated terms (459 concepts) are shared by several different concepts (for example one Siddha humour name used by 72 diseases). These cannot be published as unique FHIR codes and are excluded, counted, and refused by the resolver.
- NAMASTE codes collide across the three traditions (276 shared).
- 11,145 rows in the dataset are a plain ICD-10 list, not NAMASTE; they are excluded from all NAMASTE outputs.
- Displays carry artefacts such as "(TM2)" suffixes.

## 7. What was done in this work (by phase)

### Phase 0: decisions and cleanup
Target set to a certified product; auth, frontend and safety stance decided (see [docs/DECISIONS.md](docs/DECISIONS.md), D1 to D14). Duplicate nested project, legacy frontend and an unrelated script were moved to `Desktop\namaste-archive-2026-10-03\` (not deleted). Git initialised (no commits made).

### Phase 1: repository baseline
Dependencies pinned and split (`requirements-dev.txt`), missing `numpy` added, ruff and mypy configured, CI workflow written, README rewritten, baseline behaviour recorded in [docs/BASELINE.md](docs/BASELINE.md).

### Phase 3: backend correctness
Shared concept resolver (never guesses when ambiguous); Bundle fixes (system URI, no invented versions, case-insensitive and transliteration-tolerant lookup, all codings validated, status from the sender); ICD-11 validator no longer hides errors behind warnings; audit written in the same transaction and fail-closed; fake semantic search removed; one shared Bundle pipeline; FHIR errors as OperationOutcome; pagination; server-assigned history ids; hardcoded sample biomedicine codes kept as chosen but flagged `demo_data` and off in production.

### Phase 4: database
Alembic migrations with a test guarding model/migration agreement; production refuses to start without a reachable, migrated Postgres; demo seeding off in production; functional indexes; backup and restore scripts and runbook; Postgres driver pinned (a plain `postgresql://` URL selected an uninstalled driver on SQLAlchemy 2.1, hidden by the silent SQLite fallback).

### Phase 5: security and compliance
Everything in section 5, plus a fully rewritten analytics module (previously fabricated numbers), claims and history rewritten with access control, DPIA and breach-response drafts, dependency and secret scans in CI.

### Phase 6: standards conformance
Every FHIR resource and operation output validated against the official R4B models; this found and fixed invalid codes, malformed extensions, non-standard fields and a ConceptMap that listed every concept as unmapped. Added `$lookup`, `$validate-code`, ValueSet operations and standard `$translate`. Removed false claims (publisher no longer says the Ministry or WHO issued this server; invented versions and placeholder titles removed; WHO attribution added; resources are "draft" until approved).

### Phase 7: testing
221 backend tests at 93% coverage (CI gate 90%); security tests mutation-checked; ETL, CLI, WHO client (mocked), scheduler, validators covered; gold-standard harness with a regression baseline; load-test tool with a measured run; frontend test tooling with automated accessibility checks. The load test found and fixed a cold-cache stampede (9 s down to 94 ms) and slow search and translate paths (up to 7 times faster).

### Other defects found and removed along the way
Mock WHO data served as real answers; dead fake semantic-search modules; stale generated FHIR files (18 MB, wrong claims) and a duplicate dataset (archived); a package named `fhir` that broke the FHIR library; mock sync writing fabricated versions to the database; frontend defaulting to a hosted production URL; free-text symptoms stored in the permanent audit log (now only a digest).

## 8. Checklist status (summary)

Legend: done, partly done, blocked, not applicable. Full per-item detail: [docs/PRODUCTION_CHECKLIST.md](docs/PRODUCTION_CHECKLIST.md).

| Phase | Status | Gate |
|---|---|---|
| 0 Decisions | Mostly done; hosting (D4) and data (D2) open | Scope sign-off pending |
| 1 Repo baseline | Done except lockfile, formatter, pre-commit, architecture doc rewrite | Local run green; CI never run |
| 2 Data quality | **Blocked** on the official NAMASTE export and WHO credentials (D2); key findings recorded and interim mitigations in place | Needs clinical reviewer |
| 3 Backend correctness | Done | Met for implemented endpoints; formal API docs still to write |
| 4 Database | Done in code; scripts untested | **Not met**: restore not rehearsed, Postgres not run |
| 5 Security and compliance | Core done; DPIA and breach plan are drafts; encryption is deploy-time | **Not met**: needs independent review |
| 6 Standards | R4B conformance done | Partly met: NRCeS profile validation and real NHCX rules open |
| 7 Testing | Done locally | Locally met; CI and Postgres run unconfirmed |
| 8 Frontend | **Not started** (pages are stubs) | n/a |
| 9 DevOps and observability | **Not started** | n/a |
| 10 Launch readiness | **Not started** | n/a |

## 9. Verified state (last run)

- Backend: 221 tests passed, 93.25% coverage, ruff clean.
- Migrations match the models (`alembic check`).
- Frontend: lint, type-check, production build and 8 tests pass.
- Dependency audit: no known vulnerabilities in production Python or npm dependencies (dev-only linting tools have 5 known advisories).
- Load test (laptop, SQLite, one process, 20 clients): all five scenarios meet the proposed p95 of 250 ms with 0% errors. Indicative only.

## 10. What is still open

### Needs your decision
| # | Decision |
|---|---|
| D2 | Provide the official NAMASTE export and WHO ICD-11 API credentials (unblocks Phase 2) |
| D4 | Hosting and region (health data should stay in India) |
| D9 | Code-system identity for the three traditions (one CodeSystem each, or an agreed code prefix) |
| D10 | Whether patient-data writes must require recorded consent (built, off by default) |

### Needs something outside this environment
- Run CI including the Postgres job (needs a git remote and Docker or Postgres). Postgres-specific behaviour is unverified until then.
- Clinician review of the gold mapping set (`python scripts/check_gold_review.py` fails by design until done).
- Independent security review or penetration test.
- NRCeS/ABDM profile validation (needs the HL7 validator and the implementation-guide package).
- Real NHCX rules from the National Health Authority.
- DPO or legal completion of the DPIA and breach-response drafts; retention periods; backup targets (RPO/RTO); a restore rehearsal.
- Encryption in transit and at rest, and revoking update/delete rights on the audit table (deployment tasks).

### Known limitations
- ABHA/ABDM login is not integrated (API keys are used by choice; an ABHA provider would plug in behind one function).
- Rate-limit counters are per process; scaling out needs a shared store or gateway limits.
- Clinician-doctor connections are self-asserted until backed by patient consent artefacts.
- Write endpoints, Postgres and multi-instance behaviour have not been load-tested.

## 11. Frontend status (important)

The Next.js app in `frontend/` is an **unfinished migration**: only the home page and navigation exist; Search, Translate, Bundle, History and People pages show a "being migrated" message. The working UI (about 4,600 lines: login, search, translate, bundle, history, people, analytics, claims portal) is the original Vite app, archived at `Desktop\namaste-archive-2026-10-03\frontend-legacy`. Phase 8 must port it, wire it to the authenticated API, and decide how the browser obtains credentials (a browser should not hold a long-lived API key; a small server-side proxy is the likely answer).

## 12. Known stale or risky items

- [docs/architecture.md](docs/architecture.md) still describes a planned design (384-dimension embeddings, semantic search); it needs rewriting.
- `docker-compose.yml` builds the frontend expecting the old Vite setup; the Next.js app has no Dockerfile yet.
- **A backend is deployed at `namaste-fhir-terminology-0dlp.onrender.com`.** If it still runs the original code it has no authentication and returns demo patient records. Redeploy or take it down.
- The default `.env.example` values are for development only; production refuses to start with them.

## 13. How to run it

```bash
python -m venv .venv
.venv\Scripts\activate                       # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m uvicorn api.main:app --port 8001   # development: falls back to a local SQLite file
python -m security.manage_keys create --name "dev admin" --role admin   # prints a key once
```
Interactive API docs at `/docs` (development only). Frontend: `cd frontend && npm install && npm run dev` with `NEXT_PUBLIC_API_BASE_URL` set to the backend address.

Checks: `ruff check .`, `pytest`, `alembic check`, `cd frontend && npm run lint && npm test && npm run build`.
Load test: `python scripts/loadtest.py --key <key>` (see [docs/runbooks/performance.md](docs/runbooks/performance.md)).

Production needs `APP_ENV=production`, a real `SECRET_KEY`, a Postgres `DATABASE_URL`, explicit `ALLOWED_ORIGINS`, and `alembic upgrade head` run before start; the terminology is loaded once with `python -m db.seed terminology`.

## 14. Suggested next steps

1. Redeploy or remove the live Render backend; answer D9, D10 and D4.
2. Push the repository to GitHub so CI (including the Postgres job) can run, and fix whatever it reveals.
3. Obtain the official NAMASTE export and WHO credentials, then do Phase 2 (data quality, unique codes, real TM2 titles).
4. Phase 8: port the working UI from the archive onto the authenticated API.
5. Phase 9: Dockerfiles, staging, deploy and rollback, monitoring and alerting.
6. Arrange the clinician review, the independent security review and the DPO sign-offs, then Phase 10.
