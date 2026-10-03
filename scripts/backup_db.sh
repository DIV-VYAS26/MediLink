#!/usr/bin/env bash
# Logical backup of the application database (Postgres custom format, compressed).
# Usage: DATABASE_URL=postgresql://... BACKUP_DIR=/backups ./scripts/backup_db.sh
# NOTE: untested in this repository's CI. Rehearse it in staging before relying on it (checklist Phase 4 gate).
set -euo pipefail
: "${DATABASE_URL:?DATABASE_URL must be set}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
mkdir -p "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$BACKUP_DIR/ayush_${STAMP}.dump"
pg_dump --format=custom --no-owner --no-privileges --file="$OUT" "$DATABASE_URL"
# integrity check: the archive must be listable
pg_restore --list "$OUT" > /dev/null
sha256sum "$OUT" > "$OUT.sha256"
echo "backup ok: $OUT"
