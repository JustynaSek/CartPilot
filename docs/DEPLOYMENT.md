# CartPilot — Deployment Guide (24/7)

CartPilot ships with a production `Dockerfile` (`python:3.13-slim` + `uv`, non-root user), a `fly.toml` for **Fly.io**, and a `docker-compose.yml` for local dev or VPS hosting.

On startup, `scripts/entrypoint.sh` automatically runs `alembic upgrade head` (creating/updating all tables and the `pgvector` extension) and then starts the Telegram bot.

---

## Option 1 (Recommended): Fly.io + Neon PostgreSQL (~10–12 PLN / mo)

* **Neon** (`neon.tech`): Free Tier PostgreSQL 16 with built-in `pgvector` (0.5 GB storage).
* **Fly.io** (`fly.io`): Runs our `Dockerfile` 24/7 in **Warsaw (`waw`)** (~$2–3/mo on `shared-cpu-1x` / `512mb`).

### Step 1: Create the database on Neon
1. Sign in at [neon.tech](https://neon.tech) → **Create Project** (Region: `AWS Europe (Frankfurt)` for lowest latency to Warsaw).
2. Click **Connect** and copy the PostgreSQL connection string (`postgresql://neondb_owner:...@...neon.tech/neondb?sslmode=require&channel_binding=require`).
   *(CartPilot automatically converts `postgresql://` + `sslmode=require` to `postgresql+asyncpg://` + `ssl=require` — you can paste Neon's URL as-is!)*

### Step 2: Deploy the bot on Fly.io
1. Install `flyctl` on Windows PowerShell:
   ```powershell
   powershell -Command "iwr https://fly.io/install.ps1 -useb | iex"
   ```
2. Log in and create the app (pick a unique app name if `cartpilot-bot` is taken):
   ```powershell
   fly auth login
   fly launch --no-deploy --copy-config
   ```
3. Set your secrets (never stored in Git):
   ```powershell
   fly secrets set `
     CARTPILOT_DATABASE_URL="postgresql://..." `
     TELEGRAM_BOT_TOKEN="your-botfather-token" `
     ADMIN_TELEGRAM_IDS="your-telegram-id" `
     GEMINI_API_KEY="your-gemini-key"
   ```
4. Deploy 24/7 (stop your local terminal bot first — Telegram allows only 1 polling instance per token!):
   ```powershell
   fly deploy
   fly logs
   ```
5. Future updates after merging a PR: just run `fly deploy`!

---

## Option 2: Local Development vs. Full Docker Stack

* **Local dev (DB only — run Python directly via `uv`):**
  ```powershell
  docker compose up -d
  uv run python -m src.interfaces.telegram.bot
  ```
* **Full stack in Docker (DB + Migrations + Bot 24/7):**
  ```powershell
  docker compose --profile app up -d --build
  docker compose --profile app logs -f bot
  ```

---

## Option 3: Railway or VPS (Hetzner CX22 ~4 EUR/mo)

* **Railway:** Connect GitHub repo → Railway auto-detects `Dockerfile` → add PostgreSQL (`pgvector`) → set `CARTPILOT_DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `ADMIN_TELEGRAM_IDS`, `GEMINI_API_KEY`.
* **VPS (Ubuntu/Debian with Docker Compose):**
  ```bash
  git clone https://github.com/JustynaSek/CartPilot.git && cd CartPilot
  cp .env.example .env && nano .env
  docker compose --profile app up -d --build
  ```
  *(Never run `docker compose down -v` unless you intentionally want to wipe all database data!)*
