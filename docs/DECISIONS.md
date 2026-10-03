# Decision Record

Last updated: 2026-10-03. Status: DECIDED, OPEN (waiting on the owner), BLOCKED.

| # | Decision | Status | Choice / note |
|---|----------|--------|---------------|
| D1 | Product target | DECIDED | **Certified product.** Phases 5, 6 and 10 run at full strictness (independent security review, conformance report, clinical-safety case). |
| D2 | Terminology data source | OPEN | Owner supplies the official NAMASTE export and WHO ICD-11 API credentials later. **Phase 2 is BLOCKED until then.** Meanwhile the data is treated as sample/demo. |
| D3 | Authentication | DECIDED | **API keys with roles** (owner's choice), behind one interface (`security.auth.authenticate_request`). Not compatible with ABHA tokens as-is; an ABHA provider would be added behind the same interface. |
| D4 | Hosting and region | OPEN | Not chosen. Health data should be hosted in India. Kept cloud-neutral (Docker + Postgres/pgvector). |
| D5 | Frontend | DECIDED, **needs follow-up** | Next.js in `frontend/`. NOTE: that app is an unfinished migration (pages are stubs). The working UI (about 4,600 lines: login, search, translate, bundle, history, people, analytics, claims) is the Vite app archived in `namaste-archive-2026-10-03/frontend-legacy`. Phase 8 must port it. |
| D6 | Clinical-safety stance | DECIDED | Decision support only; a clinician confirms every code. Biomedicine codes are never inferred. |
| D7 | Semantic search | DECIDED (default) | Removed until a real model and a measured accuracy target exist. |
| D8 | Standards baseline | DECIDED | FHIR R4 (validated against R4B models), NRCeS ABDM/NHCX profiles (open), ICD-11 under WHO licence (CC BY-ND 3.0 IGO). |
| D9 | Code-system identity for the three traditions | OPEN | NAMASTE codes collide across Ayurveda/Siddha/Unani (276 shared). Options: one CodeSystem per tradition under URIs the owner controls, or a code prefix agreed with the Ministry. Until decided only unambiguous concepts are published. |
| D10 | Consent enforcement | OPEN | `REQUIRE_CONSENT_FOR_WRITES` exists, default OFF. ON means every patient-data write needs an active consent record. Legal/DPO decision. |
| D11 | Publisher identity of this server | DECIDED (interim) | Resources name this deployment as an unofficial publisher (`PUBLISHER_NAME`), never the Ministry or WHO. Change only with written permission to represent them. |
| D12 | Meaning of the source `tm2_code` column | DECIDED (from data analysis) | It holds NAMASTE's own code for ~89% of rows; a genuine ICD-11 TM2 code appears only in the compound `TM2 (NAMASTE)` form (~11%). Everything else is "unmapped". Confirm against the official export. |
| D13 | Hardcoded sample biomedicine codes (Cough=MD12 ...) | DECIDED | Kept as owner chose, but labelled `demo_data` / `demo-sample-unverified` in every response and disabled by default in production. |
| D14 | Git commits | DECIDED | None made by the assistant; the owner commits. |

## Housekeeping done
- Nested duplicate project (byte-identical backend), `frontend-legacy` and `build_friendflix.py` (unrelated) moved to `Desktop/namaste-archive-2026-10-03/`, not deleted.
- Docker files copied to the project root.
- Local dev DB `ayush_local.db` deleted (generated; predates schema changes).

## Known follow-ups
- `docker-compose.yml` builds the frontend from `./frontend` expecting a Vite Dockerfile; the Next.js app has none (Phase 9).
- A backend is deployed at `namaste-fhir-terminology-0dlp.onrender.com` (the default API URL in the frontend). If it still runs the original code it has no authentication and returns demo patient records. Redeploy or take it down.
