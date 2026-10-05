#!/bin/sh
set -eu

alembic upgrade head
python -m db.seed terminology

exec uvicorn api.main:app --host 0.0.0.0 --port "${PORT:-8000}"
