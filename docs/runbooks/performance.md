# Performance and load testing

`scripts/loadtest.py` drives a RUNNING server over real HTTP (all middleware, authentication and the database included):

```bash
python -m security.manage_keys create --name load --role doctor --practitioner-id LOAD-1
python scripts/loadtest.py --base http://127.0.0.1:8000 --key ayk_... --seconds 20 --concurrency 20
python scripts/loadtest.py --key ayk_... --only expand        # one scenario
```
For a load test start the server with `RATE_LIMIT_PER_MINUTE=100000000` or the limiter will (correctly) answer 429.

## Targets (PROPOSED, to be agreed with the owner for the real hardware)
- p95 latency <= 250 ms at 20 concurrent clients on the read endpoints
- error rate <= 0.1%
Not yet defined: required throughput (requests/second), peak concurrency, data volume growth.

## Last measurement: 2026-10-03
Environment: developer laptop, ONE uvicorn process, SQLite, 18.5k concept rows loaded, 20 concurrent clients, 10 s per scenario. **Indicative only**: not Postgres, not production hardware, client and server on the same machine.

| scenario | req/s | p50 ms | p95 ms | p99 ms | errors |
|---|---|---|---|---|---|
| GET /$expand?q=kasa | 287 | 67 | 91 | 126 | 0% |
| POST /$translate | 153 | 122 | 183 | 197 | 0% |
| GET /fhir/CodeSystem/$lookup | 208 | 94 | 124 | 142 | 0% |
| GET /fhir/ValueSet/$expand?filter=cough | 169 | 116 | 152 | 172 | 0% |
| GET /health | 283 | 37 | 219 | 335 | 0% |

All scenarios meet the proposed p95 target. **Not yet measured:** write endpoints (Bundle ingest, double-coding, audit-chain appends under concurrency), Postgres, multiple instances, soak/long-run behaviour, memory growth.

## What the first run found and what was fixed
| Finding | Cause | Fix | Effect |
|---|---|---|---|
| `$lookup` median 9.4 s under load | cold-cache stampede: every concurrent request rebuilt the published-concept set | single-flight lock + warm-up at startup | 94 ms median, no stall |
| `/$expand` 38 req/s, p95 721 ms | substring tier scanned the table with `lower() LIKE` per request | substring search served from the in-memory index built from the database | 287 req/s, p95 91 ms |
| `$translate` 45 req/s | resolver query made SQLite scan every AYUSH row (planner ignored the functional indexes) | one single-column indexed query per lookup | 153 req/s |
| ValueSet filter 79 req/s | lowercase strings recomputed for every concept on every request | precomputed once per cached set | 169 req/s |

## Operating notes
- The search index is built from the database at startup. After loading terminology data call `POST /api/admin/reindex` (admin key) or restart.
- The published-concept cache refreshes itself when the concept row count or newest update time changes.
- Scale-out: each process holds its own index, cache and rate-limit counters (see security runbook for the limiter caveat).
