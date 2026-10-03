# Personal data breach response plan: DRAFT

> **Status: engineering draft. Legal counsel and the DPO must confirm the notification duties, deadlines, contacts and thresholds before this is adopted.** The DPDP material in the research notes gave a 72-hour reporting window to the Data Protection Board and affected individuals; **[DPO]** confirm the exact current rule text and format.

## Roles (fill in)
| Role | Name | Contact |
|---|---|---|
| Incident commander | _tbd_ | |
| Technical lead | _tbd_ | |
| DPO | _tbd_ | |
| Communications / legal | _tbd_ | |

## Phases
1. **Detect.** Sources today: failed-auth lockouts and 5xx in logs; `PBAC_DENY` and unusual `PATIENT_DATA_READ`/`PATIENT_DATA_EXPORT` volume in the audit log; `verify-audit` reporting a chain break (possible tampering). Automated alerting is not built yet (Phase 9).
2. **Contain (first hour).** Revoke affected keys (`python -m security.manage_keys revoke <id>`); rotate `SECRET_KEY`; block addresses at the gateway; if the database is suspected, take the service offline.
3. **Assess.** Which patients, which fields, which period. Use `audit_logs` (actor, patient ids, timestamps) to scope. Run `GET /api/admin/audit/verify` to confirm the evidence itself is intact; if the chain is broken, treat the log as compromised and use database backups and infrastructure logs.
4. **Notify.** Within the legally required window: Data Protection Board and affected individuals, with the content the law requires **[DPO]**. Also notify insurers/partners if their data or credentials are involved.
5. **Recover.** Patch root cause, restore from a verified backup if needed (see `docs/runbooks/database.md`; the restore has not been rehearsed yet), re-issue keys.
6. **Review.** Written post-incident report within 14 days: timeline, cause, data affected, actions, prevention. Update DPIA and this plan.

## Evidence to preserve
Audit rows for the period (export, hash-verified), application and gateway logs, database snapshot, list of keys and their last-used times (`api_keys.last_used_at`).

## Open items
Contacts and role holders; decision on who may speak to regulators; alerting; rehearsal (table-top exercise at least once before go-live).
