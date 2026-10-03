# Database runbook

## Environments
| APP_ENV | Database | Tables | Demo data |
|---|---|---|---|
| production | Postgres required; process refuses to start if unreachable | never auto-created; must be migrated; verified at startup | never (unless `ALLOW_DEMO_DATA=true`, do not set) |
| development / test | Postgres, else local SQLite fallback (warning logged) | auto-created | on by default |

## Deploying a schema change
1. `alembic upgrade head` (run as a release step, before new app instances start).
2. `alembic check` must report no differences.
3. Roll back with `alembic downgrade -1` only if the migration has a tested downgrade.

## Loading terminology in production
`python -m db.seed terminology` (loads only when the concepts table is empty). The web server never loads it implicitly in production.
Real terminology updates should go through the ETL ingestor with versioned releases (Phase 2).

## Backup and restore
- `scripts/backup_db.sh` creates a compressed `pg_dump` plus checksum and verifies the archive is readable.
- `scripts/restore_db.sh` restores into the target database (destructive).
- **Status: scripts written, NOT yet rehearsed.** Phase 4 gate requires a timed restore test in staging, recorded here:
  - Last rehearsal: _none yet_
  - Measured restore time / data check: _none yet_
- Targets to decide with the owner: RPO (max data loss), RTO (max downtime), backup frequency, off-site copy, encryption of backup storage.

## Retention
Retention periods for clinical records, audit logs and backups are a legal/clinical decision (DPDP Act, medical-records rules, DPO input). **Not decided.** Until decided, nothing is auto-deleted.
