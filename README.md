# Online Code Judge Platform

A full-stack, sandboxed Online Code Judge Platform built with **Next.js + Tailwind CSS + Monaco Editor**, **FastAPI**, **PostgreSQL**, **Redis + Celery**, a **fresh-container sandbox runner** (Piston v2 API compatible), **Groq AI Judge**, and **Mailpit** for email testing.

---

## Architecture Overview

- **Frontend (`web`)**: Next.js 15 + Tailwind CSS + Monaco Editor (`:3000`)
  - Student Portal & Split-Pane Solve View (`/student`, `/student/tests/[id]`)
  - Teacher / Judge Workspace (`/judge`)
  - Separate Admin Login & Console (`/admin-login`, `/admin`)
- **Backend API (`api`)**: FastAPI + SQLAlchemy 2.0 + Alembic + WebSockets (`:8000`)
- **Worker (`worker`)**: Celery worker + Beat scheduler for queued execution, AI assessment, auto-submit sweeps, and async SMTP delivery
- **Runner (`runner`)**: Piston-compatible HTTP API (`/api/v2/execute`, `/api/v2/runtimes`, `/execute-batch`, `/health`) spawning a fresh, disposable container (`ocj-sandbox:latest`) per execution (`--network=none`, `--read-only`, `--cap-drop=ALL`, `--user=65534:65534`, `--pids-limit=32`, `--memory`, `--cpus`)
- **Database (`db`)**: PostgreSQL 16 with named volume `pgdata`
- **Queue (`redis`)**: Redis 7 with named volume `redisdata`
- **Email (`mailpit`)**: Mailpit SMTP (`:1025`) & Web UI (`:8025`)

---

## Quick Start (Single Command)

1. Optional: copy `.env.example` to `.env` and customize secrets or `GROQ_API_KEY`:
   ```bash
   cp .env.example .env
   ```
2. Start the entire platform:
   ```bash
   docker compose up --build
   ```
3. Open the services:
   - **Frontend**: http://localhost:3000
   - **Backend API Docs**: http://localhost:8000/docs
   - **Health Endpoint**: http://localhost:8000/health
   - **Mailpit Inbox**: http://localhost:8025

---

## Database Migrations & Seeding

Migrations run automatically on `api` startup (`alembic upgrade head`). To run manually:

```bash
docker compose exec api alembic upgrade head
```

### Idempotent Seed Commands

- **Essentials-only seed** (1 admin from `ADMIN_EMAIL`/`ADMIN_PASSWORD` + platform settings; refuses to run in `APP_ENV=production` without a strong password):
  ```bash
  docker compose exec api python -m app.seed --essentials
  ```
- **Demo seed** (essentials + 2 judges, 10 students, 10 problems each with 2 public + 8 hidden test cases + starter code + verified reference solutions, 1 ready test with access code `OCJ-DEMO26`, and sample submissions across verdicts):
  ```bash
  docker compose exec api python -m app.seed --demo
  ```

### Default Demo Accounts (`SEED_DEMO=true`)

| Role | Email | Password | Portal |
|---|---|---|---|
| Admin | `admin@codejudge.local` | `AdminChangeMe123!` | `/admin-login` |
| Judge 1 | `judge1@codejudge.local` | `JudgePass123!` | `/login` |
| Judge 2 | `judge2@codejudge.local` | `JudgePass123!` | `/login` |
| Students 1–10 | `student1@codejudge.local` .. `student10@codejudge.local` | `StudentPass123!` | `/login` |
| Demo Test Access Code | `OCJ-DEMO26` | *(no password)* | `/student` |

---

## Supported Languages & Verdicts

- **Languages**: Python 3.12, C++17 (`g++`), C17 (`gcc`), Java 17 (`javac`/`java`), JavaScript (Node.js)
- **Output Modes**: `exact`, `ignore_trailing_whitespace` (default), `token_by_token`, `float_tolerance`
- **Verdicts**: `Accepted`, `Wrong Answer`, `Compilation Error`, `Runtime Error`, `Time Limit Exceeded`, `Memory Limit Exceeded`, `Output Limit Exceeded`, `Internal Error`

---

## Running Tests & Scans

### Backend Unit, Integration, Hidden-Leak, AI & Email Tests (70%+ coverage gate)

```bash
cd backend
pytest
```

### Live Sandbox & Malicious Payload Tests (with Docker Compose running)

```bash
RUN_SANDBOX_TESTS=1 RUNNER_URL=http://localhost:2000 pytest tests/test_engine_and_malicious.py
```

### Frontend Lint & Playwright E2E

```bash
cd frontend
npm run lint
npx playwright test
```

### Load Simulation (10 / 50 / 100 Users)

```bash
# Locust
cd loadtests
locust -f locustfile.py --headless -u 50 -r 10 -t 2m --host http://localhost:8000

# Or k6
VUS=50 DURATION=1m k6 run loadtests/k6_simulation.js
```

### OWASP ZAP Baseline Scan

```bash
docker run --rm --network=host -t ghcr.io/zaproxy/zaproxy:stable \
  zap-baseline.py -t http://localhost:8000 -r zap_api_report.html
```
