# Silvix ERP

A custom, production-ready ERP for a silver jewellery shop — built incrementally,
module by module. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full
design, decisions, and roadmap.

## Stack

- **Backend:** Python 3.12, FastAPI, async SQLAlchemy, Alembic. SQLite in dev,
  PostgreSQL in production.
- **Frontend:** React + TypeScript + Vite + Ant Design, TanStack Query.

## Run it locally (two terminals)

**1. Backend** (http://localhost:8000)

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
copy .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.seed
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

**2. Frontend** (http://localhost:5173)

```powershell
cd frontend
npm install
npm run dev
```

Sign in with **admin / admin123** (change in `backend/.env` before the first seed).

## What's built so far

- Foundation: auth (JWT), RBAC, audit log, branches, reusable structure
- **Phase 1 — Silver Rates:** Admin sets per-gram rates per purity per day; live
  rate on the dashboard; rate history

## Next

Phase 2 — Employees / HR, then Customers, then Dealers. See the roadmap in the
architecture doc.
