"""Test fixtures: a new PostgreSQL database for every test run, with the schema and the first records of a new ERP, and an httpx
client bound to the ASGI app.

The run works only in a database it made itself and drops it at the end. Where that database may be made is checked by
tests/_pg_target.py BEFORE the app is imported or anything connects:
  TEST_POSTGRES_URL=postgresql+asyncpg://USER:PASS@localhost:5432/silvix_test
  TEST_POSTGRES_CONFIRM_WIPE=silvix_test        (must repeat the database name)
  TEST_POSTGRES_ALLOWED_HOSTS=<host>            (only for a non-local test server)
`python -m tools.database setup-tests` prepares this once on a computer. If the check fails the run stops.
"""
import os
import sys
import tempfile
import time

import pytest
import pytest_asyncio

from tests import _clock, _pg_target  # noqa: E402

try:
    _BASE = _pg_target.validate_target(_pg_target.environment())
except _pg_target.UnsafeTestDatabase as exc:
    raise pytest.UsageError(str(exc)) from None
_PG_TARGET = _pg_target.own_database(_BASE)
os.environ["DATABASE_URL"] = _TEST_DATABASE_URL = _PG_TARGET.url
print(_pg_target.warning_banner(_PG_TARGET), file=sys.stderr)
# Uploaded files go to a throw-away private storage dir, never the project's.
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="silvix_test_storage_")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from sqlalchemy.engine import make_url  # noqa: E402

# Every test runs in its own event loop, and an asyncpg connection only works in the loop that
# opened it: never hand a pooled connection from one test to the next.
import functools  # noqa: E402

import sqlalchemy.ext.asyncio as _sa_asyncio  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

_sa_asyncio.create_async_engine = functools.partial(_sa_asyncio.create_async_engine, poolclass=NullPool)

from app.core.config import settings  # noqa: E402
from app.core.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402

# Belt and braces: the app must really be on the test database chosen above (an
# environment variable wins over backend/.env, but never assume it).
if settings.database_url != _TEST_DATABASE_URL or engine.url != make_url(_TEST_DATABASE_URL):
    raise pytest.UsageError("The app is not configured with the test database; refusing to run.")
_clock.install()

# The tests start from the default Tag Printing settings, whatever the developer's backend/.env holds.
settings.tag_print_owner_username = settings.tag_print_owner_passphrase_hash = ""
settings.tag_print_require_p6 = False
# They are the Main instance.
settings.instance_letter, settings.instance_name, settings.instance_uid = "", "Main", ""


def pytest_report_header(config):
    return [_pg_target.warning_banner(_PG_TARGET), f"the clock of the tests starts at {_clock.START:%d %B %Y %H:%M}"]


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _prepare_db():
    await _pg_target.create_own(_BASE, _PG_TARGET)
    try:
        async with engine.begin() as conn:                   # tables made here use the tests' now()
            await conn.exec_driver_sql(_clock.SQL)
            await conn.exec_driver_sql(f'ALTER DATABASE "{_PG_TARGET.database}" SET search_path = public, pg_catalog')
        async with engine.begin() as conn:
            await _pg_target.verify_connected_target(conn, _PG_TARGET)       # the right database, and empty
            await conn.run_sync(Base.metadata.create_all)
            await _pg_target.mark_target(conn)
        await _first_records()
        yield
    finally:
        await engine.dispose()
        if (m := sys.modules.get("tests.migration_db")) is not None:
            m.drop_made(m._kept)
        await _pg_target.drop_own(_BASE, _PG_TARGET)


async def _first_records() -> None:
    await seed()
    from tests import _product_data
    await _product_data.ensure()
    from tests import _employee
    await _employee.ensure()
    from tests import _metal_stock
    await _metal_stock.ensure()


@pytest.fixture(autouse=True)
def _drop_migration_databases():
    yield
    if (m := sys.modules.get("tests.migration_db")) is not None:
        m.drop_made(m._made)


@pytest.fixture
def p6_required(monkeypatch):
    """The whole P6 gate of Tag Printing. It is off by default (owner decision 2026-12-21)."""
    monkeypatch.setattr(settings, "tag_print_require_p6", True)


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# The admin's access token is obtained by a real login once and reused by the tests that
# only need to act as the admin (owner instruction 2026-12-12): each login costs an Argon2
# verification, and ~1,150 tests asked for one. The token is an immutable string, and the
# server still checks it on every request (signature, expiry, the user still active and
# not deleted), so a test that broke the admin account would fail loudly, not silently.
# It is renewed well before it expires. Only the admin is cached: every other user
# (staff, restricted roles) still logs in inside its own test, and the login, refresh,
# expiry, inactive-employee and RBAC tests keep calling /api/auth/login themselves.
_ADMIN_TOKEN_REUSE_SECONDS = settings.access_token_expire_minutes * 60 / 2
_admin_login: dict[str, object] = {}


@pytest_asyncio.fixture
async def admin_token(client):
    issued_at = _admin_login.get("at")
    if issued_at is None or time.monotonic() - issued_at > _ADMIN_TOKEN_REUSE_SECONDS:
        resp = await client.post(
            "/api/auth/login", data={"username": "admin", "password": "admin123"}
        )
        assert resp.status_code == 200, resp.text
        _admin_login.update(token=resp.json()["access_token"], at=time.monotonic())
        client.cookies.clear()                 # so that a later login in the same test is not on the admin's computer
    return _admin_login["token"]
