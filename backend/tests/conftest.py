"""Test fixtures: a fresh in-memory-style SQLite DB per test session.

We point DATABASE_URL at a temporary file DB, create the schema, seed it, and
hand out an httpx client bound to the ASGI app.
"""
import os
import tempfile

import pytest_asyncio

# Configure an isolated database BEFORE importing the app/settings.
_TMP_DB = os.path.join(tempfile.gettempdir(), "silvix_test.db")
if os.path.exists(_TMP_DB):
    os.remove(_TMP_DB)
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TMP_DB}"
# Uploaded files go to a throw-away private storage dir, never the project's.
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="silvix_test_storage_")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.core.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _prepare_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await seed()
    yield
    await engine.dispose()


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def admin_token(client):
    resp = await client.post(
        "/api/auth/login", data={"username": "admin", "password": "admin123"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]
