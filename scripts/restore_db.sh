#!/usr/bin/env bash
# Restore a backup made by backup_db.sh into the database named by DATABASE_URL.
# Usage: DATABASE_URL=postgresql://... ./scripts/restore_db.sh path/to/ayush_X.dump
# DESTRUCTIVE: drops and recreates objects in the target database. Never point at production
# without an approved incident ticket. NOTE: untested in this repository's CI; rehearse in staging.
set -euo pipefail
: "${DATABASE_URL:?DATABASE_URL must be set}"
DUMP="${1:?path to .dump file required}"
[ -f "$DUMP.sha256" ] && sha256sum --check "$DUMP.sha256"
pg_restore --clean --if-exists --no-owner --no-privileges --dbname="$DATABASE_URL" "$DUMP"
echo "restore finished; now run: alembic upgrade head   and   alembic check"
