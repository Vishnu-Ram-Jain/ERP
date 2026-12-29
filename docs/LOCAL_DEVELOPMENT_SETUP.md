# Local Development Setup

Setting up Silvix on a new Windows machine from a fresh clone. Every developer has **their own** `.env`, secret key, admin
password and database. None of them are in the repository, and none may ever be committed.

**What was verified** (2026-12-05, on a fresh clone of `feature/purchase-settlement-manual-qa`): `alembic upgrade head`,
`alembic current`, `alembic heads`, `alembic check` and `python -m app.seed` on a new, empty SQLite file, plus the backend test
fixtures with and without a custom `SEED_ADMIN_PASSWORD`. The project has been built and tested only on Windows with
Python 3.12.7 and Node 22.20. Installing the dependencies into a brand-new virtual environment was **not** repeated during
that check.

## 1. Prerequisites

| Tool | Version used by the project | Notes |
|---|---|---|
| Git | any recent (2.39 used) | — |
| Python | **3.12** (3.12.7) | The Windows `py` launcher is used below (`py -3.12`) |
| Node.js | **22** (22.20) | Only Node 22.20 has been tested (see `frontend/README.md`) |
| GitHub access | collaborator on the private repository | — |

No database server is needed: SQLite is a file. PostgreSQL is only needed for the optional PostgreSQL test run.

## 2. Clone and check out the development branch

Copy the HTTPS URL of this private repository from GitHub (Code → HTTPS), then:

```powershell
git clone <repository-url> ERP
```

```powershell
cd ERP
```

```powershell
git checkout feature/purchase-settlement-manual-qa
```

`master` holds only GitHub's initial README commit. The project lives on `feature/purchase-settlement-manual-qa`
([DEVELOPMENT_WORKFLOW.md](DEVELOPMENT_WORKFLOW.md)).

## 3. Backend

All backend commands run **from `backend/`**. The settings file `.env` and the SQLite path `./silvix.db` are resolved relative
to the current directory.

```powershell
cd backend
```

```powershell
py -3.12 -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` = `requirements.txt` (runtime, exact pins) + pytest, pytest-asyncio and httpx.

WhatsApp invoice PDFs (and two of their tests) also need the browser Playwright drives, about 140 MB, once per
computer (it goes to `%LOCALAPPDATA%\ms-playwright`, or `~/Library/Caches/ms-playwright` on a Mac):

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium --only-shell
```

### 3.1 Create your `.env`

```powershell
copy .env.example .env
```

Then edit `backend/.env` (git-ignored):

| Setting | What to put |
|---|---|
| `SECRET_KEY` | Your own random value (signs the login tokens). Generate one with the command below and paste it in. Never share it, print it in reports, or commit it |
| `SEED_ADMIN_USERNAME` / `SEED_ADMIN_PASSWORD` | The admin login the seed creates **on first run only**. Choose your own password. See §6 for its effect on the tests |
| `DATABASE_URL` | Keep `sqlite+aiosqlite:///./silvix.db` (file `backend/silvix.db`) |
| `CORS_ORIGINS` | Can stay as is; the dev frontend reaches the API through the Vite proxy (same origin) |
| `STORAGE_DIR` | Optional. Private uploads go to `backend/storage/` by default (git-ignored) |

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Changing `SECRET_KEY` later signs everyone out. That is harmless on your own machine. **Never change another developer's or
the owner's key.**

### 3.2 Create the database

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

```powershell
.\.venv\Scripts\python.exe -m alembic heads
```

`alembic heads` must print exactly one head: `d4b8e2f6a1c3 (head)` (`c7e2f4a9b1d5 (head)` on a branch without split payments). `alembic current` shows where your database is.

```powershell
.\.venv\Scripts\python.exe -m app.seed
```

The seed is idempotent (safe to re-run; it only adds what is missing). At the end it prints the admin username **and
password** to the console, so don't paste that output anywhere. On an empty database it creates:

| Seeded | Count |
|---|---|
| Permissions | 124 |
| Roles | 2: `Admin` (superuser) and `Employee` (no permissions) |
| Users | 1: your seed admin |
| Branch | 1: Manikonda (`M`) |
| Product types, purities, metal standards, categories, subcategories, specifications, labels, sections | **0**: entered under Products → Master Data (owner 2026-12-29) |
| Taxes / GST rates | 9 / 6 |
| HSN codes | 5 |
| Lookup items | 71 |
| Dealers, customers, purchases, daily rates | **0**: create your own test data in the UI |

For a scratch database with the made-up product master data of the tests: `python -m tests._product_data` (refused for `silvix.db`).

A fresh database has **no historical purchases** (`calc_version NULL`). The historical-compatibility paths can only be tried
on a database that already holds them. The owner's database does, but it is not shared. Do not ask for it, and do not
publish database files to make examples work.

### 3.3 Run the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

- API: `http://127.0.0.1:8000/api`
- Interactive API docs (Swagger): `http://127.0.0.1:8000/docs`

## 4. Frontend

In a second terminal, from the repository root:

```powershell
cd frontend
```

```powershell
npm install
```

```powershell
npm run dev
```

Open **`http://127.0.0.1:5173`** and sign in with your seed admin. The dev server listens on the IPv4 loopback only
(`vite.config.ts`, on purpose; never add `--host`). It proxies `/api` to `http://localhost:8000`. To point it at another
backend, set `SILVIX_API` before `npm run dev`, e.g. `$env:SILVIX_API="http://127.0.0.1:8001"`.

First steps in a fresh database: Silver Rates → enter today's 99.9 rate; Dealer → Dealer Details → add a dealer (optionally
with an opening Credit/Debit balance); then Dealer → Purchase.

## 5. Build and type-check

From `frontend/`:

```powershell
npm run build
```

This runs `tsc --noEmit` (type-check) and then `vite build` (output in `frontend/dist/`, git-ignored).
`npm run preview` serves the build on 127.0.0.1.

## 6. Tests

Backend, from `backend/` (the full suite takes several minutes):

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The tests always run on a **throw-away SQLite file** in the temp folder, with a temporary upload folder. `tests/conftest.py`
refuses to run if the configured database is `backend/silvix.db`. The test fixtures sign in as `admin` / `admin123`. If your
`.env` sets a different `SEED_ADMIN_PASSWORD`, every test that signs in fails at its login fixture (verified). Override it for the test run only, because
an environment variable takes precedence over `.env`:

```powershell
$env:SEED_ADMIN_PASSWORD="admin123"; .\.venv\Scripts\python.exe -m pytest -q
```

Frontend, from `frontend/`:

```powershell
npm test
```

Details, expected counts and the optional PostgreSQL run: [TESTING_AND_QA.md](TESTING_AND_QA.md).

## 7. Things that must stay local

| Path | Why |
|---|---|
| `backend/.env` | Your secrets |
| `backend/silvix.db`, any `*.db`, `backend/backups/` | Your database and its backups |
| `backend/storage/` | Uploaded files |
| `backend/qa/reports/evidence/`, `backend/qa/dataset/`, `backend/tests/test_dataset_script.py` | Local QA material (owner decision: never published) |
| `.venv/`, `node_modules/`, `frontend/dist/`, `frontend/.test-build/`, `*.log` | Generated |

Most of these are covered by `.gitignore`. **`backend/qa/dataset/` and `backend/tests/test_dataset_script.py` are not**, so
always stage files by explicit path ([DEVELOPMENT_WORKFLOW.md](DEVELOPMENT_WORKFLOW.md)).

## 8. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Port 5173 is in use` | Another dev server is running (`strictPort`). Stop it; the port is not changed automatically |
| Login fails right after setup | The seed only creates the admin on its first run. Changing `SEED_ADMIN_PASSWORD` afterwards does not change an existing user |
| Many backend tests error in the login fixture | `SEED_ADMIN_PASSWORD` is not `admin123` for the test run (§6) |
| `alembic heads` shows two heads | Someone added a migration on another branch. Do not "fix" it alone; see [DATABASE_AND_MIGRATIONS.md](DATABASE_AND_MIGRATIONS.md) |
| `503 database_busy` | A SQLite write lock timed out (e.g. two writers). Nothing was saved; retry |
| `http://localhost:5173` does not load | Use `http://127.0.0.1:5173`: the dev server listens on IPv4 only |
