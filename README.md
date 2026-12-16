# SyllabusPilot

SyllabusPilot is a full-stack academic study planner built with **React + Vite** and **FastAPI + SQLAlchemy + SQLite**. It helps students organize semesters, courses, syllabus topics, assignments, and exams; parse text-based PDF syllabi with Google Gemini; generate deterministic timezone-aware study schedules; track study analytics and workload health; run focused countdown study sessions with notes; and export plans to `.ics` calendars.

---

## Key Features (Implemented & Verified)

- **Authentication & User Isolation**
  - Email/password registration and login using `bcrypt` password hashing and Bearer JWT access tokens.
  - Optional Google Sign-In using official OAuth 2.0 ID token verification (`GOOGLE_CLIENT_ID` / `VITE_GOOGLE_CLIENT_ID`).
  - Strict per-user data isolation across all academic, schedule, analytics, and import endpoints.
- **Academic Organization & IANA Timezone Preferences**
  - Semesters (with atomic single active-semester selection), courses (credits, difficulty, color tag), syllabus topics, and academic tasks (`ASSIGNMENT`, `EXAM`, `QUIZ`, `PROJECT`, `READING`).
  - Searchable, regionally grouped IANA timezone selector (with `Asia/Kolkata` preference and DST-safe UTC storage/conversion).
  - Saved scheduling preferences: weekday/weekend max study minutes, default block duration, weekday/weekend preferred start hours, default break duration, and default planning horizon.
- **Deterministic Study Scheduling Engine**
  - Priority scoring driven by task urgency, grade weight, course difficulty, and difficulty overrides.
  - Enforces daily study limits, preferred weekday/weekend start hours, break padding, exam preparation buffer (relaxing gracefully before hard deadlines), and conflict-free non-overlapping study blocks.
  - Preserves historical `COMPLETED`, `MISSED`, and `SKIPPED` blocks as well as earlier `PLANNED` sessions during rebalancing.
- **Modular AI Syllabus PDF Parser (Google Gemini)**
  - Uploads text-based syllabus PDFs (up to `10 MB` and `60` pages) and extracts structured topics, units, week numbers, subtopics, page references, and confidence/uncertainty notes.
  - Prompt-injection safeguards treat PDF content strictly as untrusted data.
  - Explicit student review/edit/reorder/approval workflow with server-side parse drafts, SHA-256 duplicate-PDF detection, request fingerprinting, idempotency protection, and atomic **Append** or confirmed **Replace** imports.
  - Scanned/image-only PDFs are detected cleanly via the modular `OCRProvider` / `NoOpOCRProvider` abstraction and return `OCR_REQUIRED`.
- **Workload Health, Task Coverage & Study Analytics**
  - Task-level coverage bars distinguishing completed work, remaining work, and upcoming scheduled minutes.
  - Live workload health status (`healthy`, `caution`, `overloaded`), score (`0–100`), dry-run feasibility checks, and deduplicated alerts.
  - Study analytics dashboard across `4`/`6`/`8`/`12`-week windows, user-wide study streaks, course distributions, and task-type rollups.
- **Interactive Focus Timer, Session Notes & Calendar Export**
  - Countdown focus timer supporting today's `PLANNED` sessions and standalone custom durations (`1–480` min), monotonic (`performance.now()`) + wall-clock anomaly detection, throttled-tab visibility resync, frozen target time at `00:00`, no automatic session completion, stale-session reconciliation, and explicit confirmation without overwriting existing notes.
  - Inline session notes editor (`2000`-character limit, explicit save/cancel/clear) that syncs across Today's Study Plan, the 7-day grid, and exported `.ics` events.
  - RFC 5545 `.ics` calendar export with deployment-scoped UUIDv5 UIDs, UTF-8 octets folding, and optional planned sessions, completed sessions, and task deadlines.
  - Dashboard **Getting Started Checklist** tracking live active-semester setup progress with per-user dismiss/reopen persistence, plus accessible `ConfirmModal` dialogs across destructive actions.

---

## Tech Stack & Architecture

- **Frontend:** React 18, React Router DOM 6, Vite 6, plain HTML/CSS (`frontend/`)
- **Backend:** Python 3.11+, FastAPI, Uvicorn, SQLAlchemy 2, Pydantic Settings (`backend/`)
- **Database:** SQLite with foreign-key enforcement (`PRAGMA foreign_keys = ON;`), `busy_timeout = 5000`, and WAL mode (`PRAGMA journal_mode = WAL;`)
- **AI / Auth Integrations (Optional):** `google-genai` (Gemini API), `google-auth`, `@react-oauth/google`, `pypdf`
- **Container Packaging:** Python 3.11 slim backend (`appuser` non-root, single Uvicorn worker) + multi-stage Node 20 Alpine / Nginx Alpine frontend reverse-proxying `/api/` to `backend:8000`

### Repository Structure

```text
SyllabusPilot/
├── .env.docker.example
├── .gitignore
├── docker-compose.yml
├── README.md
├── backend/
│   ├── .dockerignore
│   ├── .env.example
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── main.py
│   │   ├── models/
│   │   │   ├── academic_task.py
│   │   │   ├── course.py
│   │   │   ├── semester.py
│   │   │   ├── study_session.py
│   │   │   ├── syllabus_import.py
│   │   │   ├── syllabus_parse_draft.py
│   │   │   ├── syllabus_topic.py
│   │   │   ├── types.py
│   │   │   └── user.py
│   │   ├── routers/
│   │   │   ├── analytics.py
│   │   │   ├── auth.py
│   │   │   ├── courses.py
│   │   │   ├── schedule.py
│   │   │   ├── semesters.py
│   │   │   ├── syllabus.py
│   │   │   ├── tasks.py
│   │   │   ├── topics.py
│   │   │   └── users.py
│   │   ├── schemas/
│   │   ├── services/
│   │   │   ├── analytics.py
│   │   │   ├── extraction_validator.py
│   │   │   ├── gemini_client.py
│   │   │   ├── ics_exporter.py
│   │   │   ├── ocr_provider.py
│   │   │   ├── pdf_extractor.py
│   │   │   ├── pdf_validator.py
│   │   │   ├── scheduler.py
│   │   │   ├── syllabus_errors.py
│   │   │   ├── syllabus_import_service.py
│   │   │   └── syllabus_prompts.py
│   │   └── utils/
│   └── tests/
└── frontend/
    ├── .dockerignore
    ├── .env.example
    ├── Dockerfile
    ├── nginx.conf
    ├── package.json
    ├── vite.config.js
    ├── src/
    │   ├── api/
    │   ├── components/
    │   ├── context/
    │   ├── pages/
    │   ├── styles/
    │   └── utils/
    └── tests/
```

---

## Prerequisites

- **Local Development:** Python `3.11+` and Node.js `18+` (or `20+`) with `npm`.
- **Docker Deployment:** Docker Engine and Docker Compose v2 (`docker compose`).
- **Optional Integrations:**
  - Google Cloud OAuth 2.0 Web Client ID (for Google Sign-In).
  - Google Gemini API key (for AI PDF syllabus parsing).

---

## Environment Variables

### Backend (`backend/.env` or Docker environment)

| Variable | Default | Description |
|---|---|---|
| `APP_NAME` | `SyllabusPilot API` | FastAPI title and health check app name. |
| `APP_INSTANCE_ID` | `syllabuspilot-local-default` | Deployment identifier used to generate stable UUIDv5 `.ics` event UIDs. **Set a unique, permanent value for every non-local deployment** and keep it unchanged across restarts. |
| `DATABASE_URL` | `sqlite:///./syllabus_pilot.db` | SQLAlchemy database URL. Docker Compose sets `sqlite:////app/data/syllabus_pilot.db`. |
| `FRONTEND_URL` | `http://localhost:5173` | Allowed CORS browser origin (`http://localhost:8080` under default Compose). |
| `JWT_SECRET_KEY` | `dev-only-...` | HS256 signing secret. **Must be replaced with a strong random secret (`>= 32` chars) in production.** |
| `JWT_ALGORITHM` | `HS256` | JWT signature algorithm. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `1440` | JWT expiration duration in minutes (`1440` = 24 hours). |
| `GOOGLE_CLIENT_ID` | `""` | Optional Google OAuth Web Client ID for `/api/auth/google`. |
| `GEMINI_API_KEY` | `""` | Optional Gemini API key for `/api/courses/{id}/syllabus/parse`. |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model used for syllabus extraction. |
| `GEMINI_TIMEOUT_SECONDS` | `45` | Timeout for Gemini API calls in seconds. |
| `MAX_SYLLABUS_PDF_MB` | `10` | Maximum syllabus PDF upload size in megabytes. |
| `SYLLABUS_DRAFT_TTL_MINUTES` | `120` | Expiration window for unimported parse drafts. |

### Frontend (`frontend/.env` or Docker build args)

| Variable | Behavior |
|---|---|
| `VITE_API_URL` | When **unset** (or `null`), defaults to `http://localhost:8000` for local Vite development. When set to **`""`** (empty string, used in Docker Nginx builds), sends relative `/api/...` requests to the Nginx reverse proxy. When set to an explicit URL, trailing slashes are trimmed automatically. |
| `VITE_GOOGLE_CLIENT_ID` | Optional Google OAuth Web Client ID matching backend `GOOGLE_CLIENT_ID`. This is a **public** OAuth client identifier (not a private client secret). |

> **Important (Docker Frontend Build-Time Embedding):** Vite embeds `VITE_GOOGLE_CLIENT_ID` and `VITE_API_URL` statically into the JavaScript bundle during `npm run build` (the Dockerfile builder stage). Simply restarting an existing `frontend` container will **not** pick up changes to either variable — you must rebuild the frontend image:
>
> ```bash
> docker compose --env-file .env.docker up -d --build frontend
> ```

---

## Local Development Setup

### 1. Windows PowerShell

**Backend Setup & Run (Terminal 1):**

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit backend\.env to customize JWT_SECRET_KEY, APP_INSTANCE_ID, GOOGLE_CLIENT_ID, or GEMINI_API_KEY
python -m uvicorn app.main:app --reload --port 8000
```

**Frontend Setup & Run (Terminal 2):**

```powershell
cd frontend
npm.cmd install
Copy-Item .env.example .env
# Edit frontend\.env if you want to set VITE_GOOGLE_CLIENT_ID
npm.cmd run dev
```

Open `http://localhost:5173` (backend health endpoint: `http://localhost:8000/api/health`).

### 2. Linux / macOS

**Backend Setup & Run (Terminal 1):**

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit backend/.env as needed
python -m uvicorn app.main:app --reload --port 8000
```

**Frontend Setup & Run (Terminal 2):**

```bash
cd frontend
npm install
cp .env.example .env
# Edit frontend/.env as needed
npm run dev
```

---

## Running Tests & Production Build

### Backend Tests (`pytest`)

From `backend/` with the virtual environment active (or referencing `venv` directly):

```powershell
# Windows PowerShell
cd backend
.\venv\Scripts\python.exe -m pytest
```

```bash
# Linux / macOS
cd backend
./venv/bin/python -m pytest
```

### Frontend Tests & Production Build

From `frontend/`:

```powershell
# Windows PowerShell
cd frontend
npm.cmd test
npm.cmd run build
```

```bash
# Linux / macOS
cd frontend
npm test
npm run build
```

---

## Docker Setup & Deployment

The included [docker-compose.yml](file:///c:/Users/srihi/OneDrive/Desktop/SyllabusPilot/docker-compose.yml) builds two containers:

- `backend`: `python:3.11-slim`, runs as non-root `appuser` (`UID/GID 10001`), runs `--workers 1`, stores SQLite inside `/app/data`, exposes port `8000` only on the internal Docker network, and reports health via `/api/health`.
- `frontend`: multi-stage `node:20-alpine` build served by `nginx:alpine`, proxies `/api/` to `http://backend:8000` (with `client_max_body_size 15m;`), handles React Router SPA fallbacks (`try_files`), and waits for backend health.

### Start with Docker Compose

1. Create a Docker environment file from `.env.docker.example` and replace `JWT_SECRET_KEY` and `APP_INSTANCE_ID`:

```bash
cp .env.docker.example .env.docker
```

Generate a strong JWT secret with Python if needed:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

2. Build and start the stack:

```bash
docker compose --env-file .env.docker up -d --build
```

3. Verify services and health:

```bash
docker compose --env-file .env.docker ps
```

Open `http://localhost:8080` (or your configured `FRONTEND_PORT`) in your browser. Health check endpoint through the Nginx proxy: `http://localhost:8080/api/health`.

If you later update `VITE_GOOGLE_CLIENT_ID` or `VITE_API_URL`, rebuild the `frontend` Docker image rather than just restarting the container so Vite embeds the updated build-time values:

```bash
docker compose --env-file .env.docker up -d --build frontend
```

---

## SQLite Persistence, Safe Backups & Restore (WAL Mode)

Because SQLite runs with `PRAGMA journal_mode = WAL;`, recent committed writes may reside in `syllabus_pilot.db-wal` and `syllabus_pilot.db-shm` alongside `syllabus_pilot.db`. **Never copy only `syllabus_pilot.db` with `cp` while the backend is running**, as doing so can miss uncheckpointed WAL data or produce an inconsistent backup.

### Option A: Safe Online Backup (While Running)

Use Python's built-in `sqlite3.Connection.backup()` inside the running `backend` container to create a consistent point-in-time snapshot cleanly across active WAL transactions:

```bash
docker compose exec backend python -c "import sqlite3; src = sqlite3.connect('/app/data/syllabus_pilot.db'); dst = sqlite3.connect('/app/data/syllabus_pilot.backup.db'); src.backup(dst); dst.close(); src.close()"
docker compose cp backend:/app/data/syllabus_pilot.backup.db ./syllabus_pilot.backup.db
docker compose exec backend rm -f /app/data/syllabus_pilot.backup.db
```

### Option B: Safe Offline Backup (Cold Copy)

Stop the `backend` container cleanly so SQLite closes and checkpoints the database, then archive the `/app/data` volume:

```bash
docker compose stop backend
docker run --rm -v syllabuspilot_syllabuspilot_data:/data -v "$(pwd):/backup" alpine tar czf /backup/syllabuspilot-data.tar.gz -C /data .
docker compose start backend
```

*(Note: verify your exact Compose volume name via `docker volume ls`.)*

### Safe Restore

1. Stop the backend so no connections hold locks or replay stale WAL sidecars:
   ```bash
   docker compose stop backend
   ```
2. Replace `/app/data/syllabus_pilot.db` with your verified backup **and remove any old `.db-wal` / `.db-shm` files**, ensuring ownership remains `10001:10001` (`appuser:appgroup`):
   ```bash
   docker compose run --rm --user 0 --entrypoint sh backend -c "rm -f /app/data/syllabus_pilot.db-wal /app/data/syllabus_pilot.db-shm && chown 10001:10001 /app/data/syllabus_pilot.db && chmod 640 /app/data/syllabus_pilot.db"
   ```
   *(First copy your backup file into the volume before fixing permissions, or extract your `tar.gz` archive into the stopped volume.)*
3. Start the backend again:
   ```bash
   docker compose up -d backend
   ```

---

## Operational Notes & Scope Boundaries

- **Single Uvicorn Worker (`--workers 1`):** SQLite uses file-level locking; keep Uvicorn at `--workers 1` when using SQLite. Moving to PostgreSQL is recommended if horizontal multi-worker scaling is needed later.
- **HTTPS / TLS in Production:** Put a TLS-terminating reverse proxy (e.g., Caddy, Traefik, Nginx, or a cloud load balancer) in front of the `frontend` container for HTTPS in public deployments, and set `FRONTEND_URL` to your `https://` origin.
- **No Built-In OCR Engine Yet:** Scanned image-only PDFs are intentionally rejected with `OCR_REQUIRED` via the `NoOpOCRProvider` abstraction; only text-based PDFs are extracted currently.
- **Manual Assignment/Exam Deadlines:** AI syllabus extraction focuses on course topic structure; graded deadlines and estimated study durations are added via the course task form.
- **Onboarding Schedule Evidence:** The Getting Started checklist checks upcoming `PLANNED` sessions/minutes rather than historical completed minutes alone; until the backend records a per-semester `last_schedule_generated_at` timestamp, completing or skipping every `PLANNED` session leaves Step 5 unconfirmed.
