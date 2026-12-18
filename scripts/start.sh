#!/usr/bin/env bash
# Start the dashboard host: migrate the database, then serve.
set -euo pipefail
mkdir -p data
python3 -m alembic upgrade head
exec python3 -m uvicorn app.api.main:app --host 0.0.0.0 --port "${PORT:-7860}" --proxy-headers --forwarded-allow-ips='*'
