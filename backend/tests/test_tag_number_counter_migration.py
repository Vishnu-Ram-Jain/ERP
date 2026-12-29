"""Migration b2df8b917e21 (Tag Printing P1): the shop-wide Tag Number counter.

Additive: creates ``tag_number_counter`` with its single row at 1000000 and its range checks; no
product is renumbered. The first numbers issued on a migrated database are 10000008, ... and skip
a number a product already carries. The seed never adds a second counter row or resets it. The
downgrade is refused once a number has been issued.

Alembic and the seed run in subprocesses against throw-away databases of their own (never the
test database and never a developer or business database).
"""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.modules.inventory import numbering
from tests.migration_db import (alembic as _alembic, alembic_run, connect, copy_of, database_at, insert, IntegrityError,
                                models_database, seed, tables, url_of)

BEFORE = "d8e2f4a6b1c3"
THIS = "b2df8b917e21"

pytestmark = pytest.mark.asyncio


def _products(con) -> list[tuple]:
    return con.execute("SELECT * FROM products ORDER BY id").fetchall()


_tables = tables


async def _allocate(db: str, n: int) -> list[str]:
    engine = create_async_engine(url_of(db, "postgresql+asyncpg"))
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as s:
            tags = await numbering.allocate(s, n)
            await s.commit()
            return tags
    finally:
        await engine.dispose()


async def test_counter_migration_seed_and_guarded_downgrade():
    db = database_at(BEFORE)
    con = connect(db)
    branch = insert(con, "branches", name="Manikonda", code="M")
    # Historical Tag Numbers: an old-format one and an all-digit one typed in the past.
    insert(con, "products", tag_number="SBB-925-000123", name="Old ring", status="in_stock", branch_id=branch)
    insert(con, "products", tag_number="10000016", name="Typed", status="voided", is_deleted=1, branch_id=branch)
    con.commit()
    before = _products(con)
    assert "tag_number_counter" not in _tables(con)
    con.close()

    _alembic(db, "upgrade", THIS)
    con = connect(db)
    assert _products(con) == before                                       # nothing renumbered
    assert con.execute("SELECT id, next_value FROM tag_number_counter").fetchall() == [(1, 1000000)]
    for sql in ("UPDATE tag_number_counter SET next_value = 999999",
                "UPDATE tag_number_counter SET next_value = 10000001",
                "INSERT INTO tag_number_counter (id, next_value) VALUES (2, 1000000)"):
        with pytest.raises(IntegrityError):
            con.execute(sql)
    con.rollback()
    con.close()

    # The first numbers on a migrated database; the typed 10000016 is skipped, not reused. The allocation and the seed
    # belong to the current schema, so they run on a copy at the head. The seed adds no second row and never resets
    # the counter.
    head = copy_of(db)
    _alembic(head, "upgrade", "head")
    assert await _allocate(head, 3) == ["10000008", "10000024", "10000032"]
    seed(head)
    seed(head)
    con = connect(head)
    assert con.execute("SELECT id, next_value, first_value, last_value FROM tag_number_counter").fetchall() == [
        (1, 1000004, 1000000, 1999999)]
    con.close()

    con = connect(db)
    con.execute("UPDATE tag_number_counter SET next_value = 1000004")      # the same three numbers, in the version of then
    con.commit()
    con.close()
    refused = alembic_run(db, "downgrade", BEFORE)
    assert refused.returncode != 0 and "Downgrade refused" in refused.stderr
    con = connect(db)
    assert con.execute("SELECT next_value FROM tag_number_counter").fetchall() == [(1000004,)]
    con.execute("UPDATE tag_number_counter SET next_value = 1000000")      # as if nothing was issued
    con.commit()
    con.close()
    _alembic(db, "downgrade", BEFORE)
    con = connect(db)
    assert "tag_number_counter" not in _tables(con)
    assert [r[0] for r in con.execute("SELECT tag_number FROM products WHERE name IN ('Old ring', 'Typed') "
                                      "ORDER BY id")] == ["SBB-925-000123", "10000016"]
    con.close()


async def test_seed_creates_the_counter_on_a_schema_built_from_the_models():
    """Test databases are built with create_all, not migrations: the seed adds the row once."""
    db = models_database()
    seed(db)
    seed(db)
    con = connect(db)
    assert con.execute("SELECT id, next_value FROM tag_number_counter").fetchall() == [(1, 1000000)]
    con.close()
    assert await _allocate(db, 1) == ["10000008"]
