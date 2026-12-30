# Silvix ERP

A custom ERP for a silver jewellery shop, built incrementally, module by module. It is in active development
(not deployed).

**Start here:** [CLAUDE.md](CLAUDE.md) (standing rules) → [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) →
[docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md). Setup: [docs/LOCAL_DEVELOPMENT_SETUP.md](docs/LOCAL_DEVELOPMENT_SETUP.md).

## Stack

- **Backend:** Python 3.12, FastAPI, async SQLAlchemy 2.0, Alembic, Pydantic v2. PostgreSQL 17.
- **Frontend:** React 18 + TypeScript + Vite 6 + Ant Design 5, TanStack Query.

## Run it locally (two terminals, Windows PowerShell)

The development branch is `feature/purchase-settlement-manual-qa` (`master` holds only the initial README commit).

**1. Backend** (`http://127.0.0.1:8000`, API docs at `/docs`)

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
copy .env.example .env      # then set your own SECRET_KEY and admin password
.\.venv\Scripts\python.exe -m tools.database setup --name silvix_main --env .env      # PostgreSQL 17 must be installed
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.seed
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

**2. Frontend** (`http://127.0.0.1:5173`)

```powershell
cd frontend
npm install
npm run dev
```

Sign in with the admin user from your `backend/.env` (`SEED_ADMIN_USERNAME` / `SEED_ADMIN_PASSWORD`, created by the first
seed). Never commit `.env` or any database file.

## What's built

Auth and RBAC, audit log, employees, customers, dealers, product master data, daily silver rates (one 99.9 base rate),
dealer purchases (draft / post / amend / cancel, settlement rules, purchase-level tax, TDS) with an append-only dealer
ledger, and receipt-based inventory tagging. Details and what is pending: [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md).
