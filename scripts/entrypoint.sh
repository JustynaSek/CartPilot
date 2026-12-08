#!/bin/sh
set -eu

echo "[CartPilot] Running Alembic database migrations..."
/app/.venv/bin/alembic upgrade head

echo "[CartPilot] Starting CartPilot Web (FastAPI + Angular) & Telegram bot..."
exec /app/.venv/bin/python -m src.interfaces.runner
