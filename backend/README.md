# Silvix ERP — Backend

FastAPI + SQLAlchemy (async) + Alembic. Runs on PostgreSQL 17, which must be installed
first ([docs/LOCAL_DEVELOPMENT_SETUP.md](../docs/LOCAL_DEVELOPMENT_SETUP.md) §1).

## First-time setup (Windows PowerShell)

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
copy .env.example .env
.\.venv\Scripts\python.exe -m tools.database setup --name silvix_main --env .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.seed
```

## Run the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

- API base: http://127.0.0.1:8000/api
- Interactive docs: http://127.0.0.1:8000/docs
- Admin login: `SEED_ADMIN_USERNAME` / `SEED_ADMIN_PASSWORD` from your `.env` (the example file uses `admin` / `admin123`;
  set your own before the first seed). Generate your own `SECRET_KEY` too
  ([docs/LOCAL_DEVELOPMENT_SETUP.md](../docs/LOCAL_DEVELOPMENT_SETUP.md)).

## Run tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests run on throw-away PostgreSQL databases of their own (`python -m tools.database setup-tests`, once). They sign in as `admin` / `admin123`. If your `.env` uses
another password, run them with `$env:SEED_ADMIN_PASSWORD="admin123"` set. See [docs/TESTING_AND_QA.md](../docs/TESTING_AND_QA.md).

## Common tasks

| Task | Command |
|------|---------|
| Create a migration after model changes | `alembic revision --autogenerate -m "message"` |
| Apply migrations | `alembic upgrade head` |
| Re-run seed (idempotent) | `python -m app.seed` |

Migrations must be reviewed and approved by the owner before they are added; see
[docs/DATABASE_AND_MIGRATIONS.md](../docs/DATABASE_AND_MIGRATIONS.md).

## Layout

```
app/
  core/      config, database, security (JWT), exceptions (error envelope), uploads
  common/    model mixins, money rounding, row locking, list-query engine, reference validation
  rbac/      Permission, Role, User + permission catalog
  auth/      login / refresh / me + permission guards
  audit/     audit log model + helper
  modules/   one package per module (models, schemas, service, router), e.g. purchases/, dealers/, inventory/
  main.py    FastAPI app
  seed.py    idempotent seed data
```

Full description: [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).
