# Production Readiness Checklist

Legend: [x] done, [ ] to do, [~] partly done, [!] blocked, [-] not applicable. Update this file as work lands. Each phase ends with a gate.

## Phase 0: Decisions  (see DECISIONS.md)
- [x] Target defined: certified product
- [!] Terminology data + WHO credentials (D2, owner to supply)
- [x] Auth approach (D3, provisional)
- [ ] Hosting and region (D4)
- [x] Frontend choice: Next.js (D5)
- [x] Clinical-safety stance (D6)
- [x] Semantic search removed for now (D7 default, revisit when real data arrives)
Gate: written scope sign-off  -> [~]

## Phase 1: Repo hygiene and baseline
- [x] Remove nested duplicate project (archived)
- [x] Archive legacy frontend and unrelated script
- [x] git init, .gitignore updated (.next, local DB)
- [x] Baseline captured (docs/BASELINE.md); deps install cleanly on Python 3.14
- [x] numpy added; dev deps split into requirements-dev.txt; CI matrix Python 3.11/3.12 (Docker 3.11)
- [ ] Exact lockfile (pip-compile/uv) for reproducible prod builds
- [x] ruff (clean) and eslint (clean) configured; mypy configured but not gated: 24 findings, mostly Optional typing, backlog
- [ ] Formatter (ruff format) adoption
- [ ] pre-commit hooks
- [x] CI workflow written (.github/workflows/ci.yml); not yet run, repo has no remote
- [x] README rewritten
- [ ] docs/architecture.md rewritten (still says 384-dim)
Gate: clean checkout builds and passes CI  -> local run green; waiting on first real CI run

## Phase 2: Data and terminology quality   [!] blocked on D2
- [~] FINDING: the source 'tm2_code' column is mostly NAMASTE's OWN hierarchical code. Only 806 of 7,358 concepts (11%, 788 distinct) carry a real ICD-11 TM2 code, in the form 'SR11 (AAA-1)'. Previously ALL were labelled verified TM2 mappings. Now parsed (db/codes.py): the rest are reported UNMAPPED everywhere. [ ] WHO titles still needed (needs WHO API credentials, D2)
- [~] 11,145 rows loaded as system_category 'ICD-10' are a plain ICD-10 code list (codes in the tm2_code column). Now excluded from every published NAMASTE resource and from concept resolution; [ ] still to be moved to their own ICD-10 code system or dropped (owner decision)
- [~] Whitespace/NBSP now cleaned on load and on output (db/codes.clean_text). [ ] '(TM2)' suffixes and trailing arrow characters in display text remain
- [~] Duplicates measured: 81 codes / 459 rows share a transliteration (e.g. 'aiyam' = 72 concepts). Interim: excluded from published CodeSystem/ConceptMap (counted, CodeSystem marked fragment) and refused by the resolver. [ ] Needs unique codes from the official export. NAMASTE codes also collide ACROSS the three traditions (276 shared): needs decision D9
- [ ] Real NAMASTE codes
- [ ] Transliteration synonym table
- [ ] Dataset versions + licence attribution
- [ ] Mapping provenance + human review queue
- [ ] Clinical expert sign-off on sample
- [ ] Data validation tests
Gate: clinical reviewer signs off accuracy report

## Phase 3: Backend correctness
- [x] Hardcoded biomedicine map kept per owner decision but labelled: responses carry demo_data + biomedicine_source='demo-sample-unverified'; map disabled by default when APP_ENV=production (ALLOW_DEMO_DATA); sample-only answers are mapping_status=candidate, confidence 0.0; substring 'kasa' hack removed
- [x] translate and Bundle workflow consistent: shared resolver db/lookup.py (exact, then transliteration-tolerant; refuses to guess when ambiguous: 409 / warning)
- [x] Bundle fixes: system URI, no invented versions/provenance, case-insensitive + transliteration lookup, all codings validated, status taken from sender ("unknown" if absent), exact patient-reference match
- [x] ICD-11 validator: warning-level hit no longer hides later error rules
- [x] /$translate: loose substring fallback replaced by exact display tier (AYUSH only; ambiguous skipped); seed and hash index no longer invent source_version
- [x] Fake semantic tier removed from /$expand (D7 default); encoder/vector_store modules still present as unused stubs
- [x] /Bundle and /fhir/Bundle share one pipeline (api/services/bundle_ingest.py); duplicate bundle ids -> 409; coding classified by exact system URI (no substring guessing); recorded_by stored
- [x] Audit entry in the same transaction; write refused (503) if audit cannot be recorded (/Bundle, /fhir/Bundle, corrections)
- [x] Same fail-closed audit rule for /fhir/problem-list/double-code and /fhir/Condition persistence
- [x] FHIR routes (/fhir/*) return OperationOutcome (application/fhir+json) for HTTP and validation errors (api/errors.py)
- [x] audit_row.id crash when audit logging fails (bundle.py, correction_logger.py)
- [x] /$expand: lang filter applied on substring tier; LIKE wildcards escaped; deterministic ORDER BY
- [x] Pagination (limit/offset + X-Total-Count): problem-list, history, connections, claims dashboard. Analytics are aggregates (no lists to page)
Gate: every endpoint specified and tested  -> met for implemented endpoints; formal API spec/docs still to write (Phase 10)

## Phase 4: Database
- [x] Alembic migrations 0001 (schema) and 0002 (lower() indexes); upgrade/downgrade/check verified on SQLite; test_migrations.py guards it
- [x] APP_ENV=production: Postgres mandatory, startup refuses otherwise; no create_all; schema-migrated check; errors do not leak credentials
- [x] Demo seeding moved to db/seed.py, off in production; terminology load is an explicit command (python -m db.seed terminology)
- [-] pgvector HNSW index: not applicable while semantic search is removed (D7)
- [~] Functional indexes added (lower(source_term/code/tm2_code/display)). Uniqueness constraints blocked on stable NAMASTE codes (Phase 2)
- [~] backup/restore scripts + runbook written (docs/runbooks/database.md). NOT rehearsed; retention periods undecided (owner/legal)
- [x] History ids are server-assigned UUIDs
Gate: restore tested end to end  -> NOT MET (no Postgres/Docker on the dev machine; CI job `backend-postgres` runs migrations + suite on real Postgres, first run pending)

## Phase 5: Security and compliance
- [x] Authentication: API keys with roles (D3): SHA-256 hashed, constant-time compare, expiry, revocation, 401 + WWW-Authenticate, CLI to manage. [ ] ABHA/ABDM provider still to plug in behind security.auth.authenticate_request
- [x] Deny-by-default policy table; permissions attached at router level; test walks every route and fails if one is reachable anonymously (unless on the public list); per-patient access control; denials audited. Mutation-tested.
- [x] APP_ENV=production refuses to boot with default/short SECRET_KEY, default DB password, '*'/localhost CORS, demo/dev switches on. [ ] Secret manager integration is a deployment task
- [x] Explicit CORS origins (no wildcard regex, no credentials mode); rate limit per credential + auth-failure lockout; body-size cap incl. streamed bodies; security headers; docs off in production. NOTE rate limits are per process (see runbook)
- [!] Deployment-time: TLS termination, Postgres sslmode, volume + backup encryption. Documented in docs/runbooks/security.md; cannot be verified from the repo
- [x] Hash-chained audit log (verify endpoint + CLI; tampering and deletion detected in tests); reads of patient data audited; audit holds ids only; correction free text stored as digest. [ ] REVOKE UPDATE/DELETE on audit_logs for the app role at deployment
- [~] Consent records (+ optional enforcement REQUIRE_CONSENT_FOR_WRITES), admin export, admin erasure (confirm + reason, audited): done and tested. DPIA and breach plan are DRAFTS (docs/compliance/) needing DPO/legal; retention periods undecided; patients have no self-service
- [~] pip-audit / npm audit / secret scan: clean on 2026-10-03 and wired into CI (first CI run pending). [!] Independent security review: needs an external reviewer
Gate: independent review, no open high findings  -> NOT MET (no external review yet)

## Phase 6: Standards conformance
- [~] Validated against the official FHIR R4B models (fhir.resources.R4B) in tests/test_fhir_conformance.py: Condition, Bundle, CodeSystem, ConceptMap, ValueSet, CapabilityStatement, OperationOutcome, Parameters. This found and fixed real defects (invalid codes, malformed extensions, non-standard fields). [!] NRCeS/ABDM profile validation still open: needs the HL7 validator (Java) and the IG package; not available on the dev machine
- [x] CapabilityStatement (schema-valid, no longer names the Ministry as publisher, lists operations, describes API-key security) and ValueSet (read, search, $expand, $validate-code)
- [x] $lookup, $validate-code (CodeSystem and ValueSet), $expand (standard + alias), $translate (Parameters in/out, standard output names, provenance as extensions, reverse direction)
- [!] Real NHCX rules: needs the official rule source from NHA/NHCX; the development rules remain and are labelled so
- [x] WHO attribution: CC BY-ND 3.0 IGO copyright statement on the TM2 CodeSystem and ConceptMaps; codes/URIs unchanged; additions labelled as not from WHO; no WHO titles are reproduced
Gate: conformance report  -> PARTLY MET (R4B schema conformance automated and green; NRCeS profile validation and real NHCX rules still open)

## Phase 6 extra findings fixed along the way
- [x] ConceptMap marked every concept "unmapped" (built only from a table the seed never fills) and ran one query per concept; now built in one pass from the data
- [x] ICD-10 rows were being published inside the NAMASTE CodeSystem
- [x] Invented provenance removed: publisher no longer claims the Ministry/WHO issued this server; versions are the owner-supplied release or a content hash; WHO release/TM2 versions are claimed only if configured; placeholder text ("ICD-11 TM2 Code X", "__unmapped__") removed; resources are "draft" until approved
- [x] Package `fhir/` renamed `fhir_tools/` because it shadowed the installed `fhir.resources` library (declared in requirements but unusable)
- [x] Mock WHO sync no longer writes fabricated versions into the database
- [x] SQLAlchemy 2.1 maps plain postgresql:// to the uninstalled psycopg v3: URLs now pin psycopg2 (this was hidden by the silent SQLite fallback)

## Phase 7 extra findings fixed along the way
- [x] Ingestor `read_csv` did not collapse internal whitespace (found by the new tests)
- [x] Mock WHO fallback in /$translate could return INVENTED TM2 concepts ("TM2.001 Cough in Traditional Medicine"); now off unless demo data is enabled, flagged demo_data, exact matches only
- [x] Removed dead fake "semantic search" modules (vector_store returned arbitrary rows with a made-up 0.85 similarity; mock encoder; fake explainer)
- [x] ETL FHIR generator rewritten to the same honest rules as the API; three stale generated FHIR files (18 MB, wrong claims) and a byte-identical duplicate dataset archived
- [x] Search index now built from the database (single source of truth) instead of a separate JSON file; admin reindex endpoint
- [x] Frontend api.ts no longer defaults to a hosted production URL

## Phase 7: Testing
- [x] Backend suite: 221 tests passing, 93% line coverage (CI gate 90%); security tests are mutation-checked
- [x] Unit tests: resolver, code parsing, ingestor, FHIR generator, WHO client (mocked HTTP), scheduler, hash index, seed loader, key CLI, client-IP handling, rate limiter, size cap, config guard, audit chain, validators
- [!] Written to run on Postgres (CI job `backend-postgres`: migrations + whole suite against pgvector). NOT yet executed anywhere: no Postgres/Docker on the dev machine and the repo has no remote. Postgres-only behaviour (advisory-lock audit chain, ILIKE/LIKE ESCAPE, timestamptz) is therefore unverified
- [x] FHIR contract tests: every resource/Parameters/OperationOutcome the service produces is validated against the official R4B models (tests/test_fhir_conformance.py)
- [~] Harness + 16-entry regression baseline (tests/gold/mapping_gold.json) are in place and passing. NOT a gold standard until a clinician reviews it: `python scripts/check_gold_review.py` is a release gate and currently FAILS by design
- [~] scripts/loadtest.py + docs/runbooks/performance.md. Proposed targets (p95 <= 250 ms, errors <= 0.1% at 20 clients) MET on a laptop with SQLite; the first run found and fixed a cold-cache stampede (9 s -> 94 ms) and slow search/translate paths (up to 7x faster). Targets need owner agreement; writes, Postgres and multi-instance not yet measured
- [~] Vitest + Testing Library + axe-core set up (8 tests: API client, Navbar incl. automated a11y). Frontend lint, type-check and production build pass. The pages themselves are stubs (D5), so page tests and browser contrast/keyboard checks belong to Phase 8
- [x] Coverage gate in CI: --cov-fail-under=90 (measured 93%); frontend `npm test` and dependency audit also in CI (workflow not yet run: no remote)
Gate: CI green at agreed coverage  -> LOCALLY MET (backend 221 tests, frontend 8, lint clean, 93% coverage); NOT CONFIRMED in CI (never run) and Postgres run still pending

## Phase 8: Frontend
- [ ] All pages on real endpoints
- [ ] Login, error, loading, empty states
- [ ] Provenance shown in UI
- [ ] Accessibility, mobile
- [ ] Env-based API URL
Gate: clinician usability test

## Phase 9: DevOps and observability
- [ ] Multi-stage Docker, non-root, probes
- [ ] Fix docker-compose frontend service for Next.js
- [ ] Staging/production, IaC
- [ ] CI/CD + rollback
- [ ] Structured logs, metrics, tracing, error tracking
- [ ] Alerts + runbook
- [ ] Scheduler as separate job
Gate: deploy and rollback rehearsed

## Phase 10: Launch readiness
- [ ] API docs, user guide, ops runbook
- [ ] Clinical-safety case + limitations
- [ ] Release/versioning/support plan
- [ ] Go/no-go review
