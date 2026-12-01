#!/bin/sh
set -eu

echo "[CartPilot] Running Alembic database migrations..."
/app/.venv/bin/alembic upgrade head

echo "[CartPilot] Starting CartPilot Telegram bot..."
exec /app/.venv/bin/python -m src.interfaces.telegram.bot
