"""Migration b2df8b917e21 (Tag Printing P1): the shop-wide Tag Number counter.

Additive: creates ``tag_number_counter`` with its single row at 1000000 and its range checks; no
product is renumbered. The first numbers issued on a migrated database are 10000008, ... and skip
a number a product already carries. The seed never adds a second counter row or resets it. The
downgrade is refused once a number has been issued.

Alembic and the seed run in subprocesses against throw-away SQLite files of their own (never the
test database and never a developer or business database).
"""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.modules.inventory import numbering
from tests.migration_db import BACKEND, alembic as _alembic, alembic_run, database_at, insert

BEFORE = "d8e2f4a6b1c3"
THIS = "b2df8b917e21"

pytestmark = pytest.mark.asyncio


def _products(con) -> list[tuple]:
    return con.execute("SELECT * FROM products ORDER BY id").fetchall()


def _tables(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _seed(db: Path) -> None:
    r = subprocess.run([sys.executable, "-c", "import asyncio; from app.seed import seed; asyncio.run(seed())"],
                       cwd=BACKEND, env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]


async def _allocate(db: Path, n: int) -> list[str]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{db}")
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as s:
            tags = await numbering.allocate(s, n)
            await s.commit()
            return tags
    finally:
        await engine.dispose()


async def test_counter_migration_seed_and_guarded_downgrade():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        branch = insert(con, "branches", name="Manikonda", code="M")
        # Historical Tag Numbers: an old-format one and an all-digit one typed in the past.
        insert(con, "products", tag_number="SBB-925-000123", name="Old ring", status="in_stock", branch_id=branch)
        insert(con, "products", tag_number="10000016", name="Typed", status="voided", is_deleted=1, branch_id=branch)
        con.commit()
        before = _products(con)
        assert "tag_number_counter" not in _tables(con)
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert _products(con) == before                                       # nothing renumbered
        assert con.execute("SELECT id, next_value FROM tag_number_counter").fetchall() == [(1, 1000000)]
        for sql in ("UPDATE tag_number_counter SET next_value = 999999",
                    "UPDATE tag_number_counter SET next_value = 10000001",
                    "INSERT INTO tag_number_counter (id, next_value) VALUES (2, 1000000)"):
            with pytest.raises(sqlite3.IntegrityError):
                con.execute(sql)
        con.rollback()
        con.close()

        # The first numbers on a migrated database; the typed 10000016 is skipped, not reused. The allocation and the seed
        # belong to the current schema, so they run on a copy at the head. The seed adds no second row and never resets
        # the counter.
        head = Path(tmp) / "head.db"
        shutil.copyfile(db, head)
        _alembic(head, "upgrade", "head")
        assert await _allocate(head, 3) == ["10000008", "10000024", "10000032"]
        _seed(head)
        _seed(head)
        con = sqlite3.connect(head)
        assert con.execute("SELECT id, next_value, first_value, last_value FROM tag_number_counter").fetchall() == [
            (1, 1000004, 1000000, 1999999)]
        con.close()

        con = sqlite3.connect(db)
        con.execute("UPDATE tag_number_counter SET next_value = 1000004")      # the same three numbers, in the version of then
        con.commit()
        con.close()
        refused = alembic_run(db, "downgrade", BEFORE)
        assert refused.returncode != 0 and "Downgrade refused" in refused.stderr
        con = sqlite3.connect(db)
        assert con.execute("SELECT next_value FROM tag_number_counter").fetchall() == [(1000004,)]
        con.execute("UPDATE tag_number_counter SET next_value = 1000000")      # as if nothing was issued
        con.commit()
        con.close()
        _alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert "tag_number_counter" not in _tables(con)
        assert [r[0] for r in con.execute("SELECT tag_number FROM products WHERE name IN ('Old ring', 'Typed') "
                                          "ORDER BY id")] == ["SBB-925-000123", "10000016"]
        con.close()


async def test_seed_creates_the_counter_on_a_schema_built_from_the_models():
    """Test databases are built with create_all, not migrations: the seed adds the row once."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "models.db"
        build = ("import asyncio\n"
                 "from app.core.database import Base, engine\n"
                 "import app.main  # registers every model\n"
                 "async def go():\n"
                 "    async with engine.begin() as conn:\n"
                 "        await conn.run_sync(Base.metadata.create_all)\n"
                 "    await engine.dispose()\n"
                 "asyncio.run(go())\n")
        r = subprocess.run([sys.executable, "-c", build], cwd=BACKEND,
                           env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
                           capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stderr[-3000:]
        _seed(db)
        _seed(db)
        con = sqlite3.connect(db)
        assert con.execute("SELECT id, next_value FROM tag_number_counter").fetchall() == [(1, 1000000)]
        con.close()
        assert await _allocate(db, 1) == ["10000008"]
