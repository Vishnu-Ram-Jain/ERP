# Silvix ERP — Backend

FastAPI + SQLAlchemy (async) + Alembic. Runs on SQLite locally (no install) and
PostgreSQL in production (change `DATABASE_URL`).

## First-time setup (Windows PowerShell)

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
copy .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.seed
```

## Run the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

- API base: http://localhost:8000/api
- Interactive docs: http://localhost:8000/docs
- Default admin login: `admin` / `admin123` (change in `.env` before first seed, or change later)

## Run tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## Common tasks

| Task | Command |
|------|---------|
| Create a migration after model changes | `alembic revision --autogenerate -m "message"` |
| Apply migrations | `alembic upgrade head` |
| Re-run seed (idempotent) | `python -m app.seed` |

## Layout

```
app/
  core/      config, database, security, exceptions
  common/    shared model mixins
  rbac/      Permission, Role, User + permission catalog
  auth/      login / refresh / me + permission guards
  audit/     audit log model + helper
  modules/
    branches/
    metal_rates/   rate groups, purities, daily rates
  main.py    FastAPI app
  seed.py    idempotent seed data
```
