# Baseline (2026-10-03, before any code changes)

Environment: Python 3.14.3, deps from requirements.txt installed cleanly in `.venv`. No Postgres available, so the app fell back to local SQLite (`ayush_local.db`) and the health check reported `pgvector_extension: false`.
App starts, loads 18,503 records into the hash index, and every probed endpoint returns a response. "Starts and responds" is not the same as "correct". Findings below are observed behaviour.

| Probe | Result | Verdict |
|---|---|---|
| GET /health | 200, DB connected (SQLite) | OK for dev; must fail in prod if Postgres is missing |
| GET /$expand?q=kasa | 200, 10 results | OK |
| GET /$expand?q=Kasa | 200, same as lowercase | OK |
| GET /$expand?q=zzzqqq (nonsense) | **200, 10 unrelated results**, took 2.9 s | **BAD**: fake semantic tier returns arbitrary rows as matches. Clinically unsafe. |
| POST /$translate kasa | 200, biomedicine_code MD12 | **BAD**: code comes from a hardcoded map, not authoritative data |
| POST /$translate nonsense | 404 with clear message | Good behaviour, keep |
| POST /fhir/problem-list/double-code kasa | 201, **"Concept 'kasa' not found in DB"**, NAMASTE-only Condition | **BAD**: contradicts /$translate, which found the same term |
| GET /api/history | 200, returns seeded named patients with ABHA ids, no auth | **BAD**: demo PII-like data, unauthenticated |
| GET /analytics/morbidity-frequency (no auth) | 200, 1,200 hardcoded "records" | **BAD**: fake data and no auth despite docs saying auth is required |
| GET /openapi.json | 200 | OK |

Other facts:
- `numpy` is imported but not listed in requirements.txt (arrives via pandas).
- No `tests/` directory; pytest is installed but there is nothing to run.
- Local Python is 3.14; Dockerfile targets 3.11. CI must pin one version.

These rows map to checklist items in Phase 3 (expand fake tier, translate hardcoding, translate/Bundle inconsistency), Phase 5 (auth on history/analytics) and Phase 4 (seed data).
