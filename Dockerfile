# --- Stage 1: Build Angular 19 SPA production bundle ---
FROM node:22-slim AS frontend-builder

WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- Stage 2: Lean Python runtime (FastAPI + Angular SPA + Telegram bot) ---
FROM python:3.13-slim

# Copy official `uv` binary for fast, reproducible dependency installs.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYDANTIC_AI_NO_BANNER=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    FRONTEND_DIST_DIR=/app/frontend_dist \
    PORT=8000

WORKDIR /app

# 1. Install production dependencies first (cached unless pyproject.toml / uv.lock change).
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 2. Copy application code, Alembic migrations, entrypoint, and built Angular SPA.
COPY alembic.ini ./
COPY alembic/ ./alembic/
COPY src/ ./src/
COPY scripts/entrypoint.sh ./scripts/entrypoint.sh
COPY --from=frontend-builder /frontend/dist/cartpilot/browser ./frontend_dist

# Normalize line endings (Windows safety), make executable, and run as non-root user.
RUN sed -i 's/\r$//' /app/scripts/entrypoint.sh \
    && chmod +x /app/scripts/entrypoint.sh \
    && useradd --create-home --shell /usr/sbin/nologin cartpilot \
    && chown -R cartpilot:cartpilot /app

USER cartpilot
EXPOSE 8000

ENTRYPOINT ["/app/scripts/entrypoint.sh"]
