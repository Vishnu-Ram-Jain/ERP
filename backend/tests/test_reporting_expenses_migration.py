"""Migration c4f8a2e6d9b1 (Expenses and Reporting, owner-approved 2026-12-18): four additive tables,
no existing row changed; checks enforced; downgrade refused while any expense, category or
subcategory exists, reversible otherwise (permissions removed with their grants).

Runs Alembic in a subprocess against a throw-away database of its own (never the test database
and never a developer database).
"""

import pytest

from tests.migration_db import (alembic as _alembic, alembic_run, connect, database_at, insert, IntegrityError, problems,
                                tables)
from tests.test_sales_enhancements_migration import _seed

BEFORE = "e7b3d9f1a5c8"
THIS = "c4f8a2e6d9b1"
TABLES = ("expense_categories", "expense_subcategories", "expenses", "expense_payments")
KEPT = ("sales", "products", "dealers", "permissions")


_tables = tables


def _rows(con, table) -> list[tuple]:
    return con.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()


@pytest.mark.asyncio
async def test_upgrade_is_additive_checks_hold_downgrade_is_guarded_and_reversible():
    db = database_at(BEFORE)
    con = connect(db)
    ids = _seed(con)
    before = {t: _rows(con, t) for t in KEPT}
    con.close()

    _alembic(db, "upgrade", THIS)
    con = connect(db)
    assert set(TABLES) <= _tables(con)
    assert {t: _rows(con, t) for t in KEPT} == before                  # nothing existing changed
    cat = insert(con, "expense_categories", name="Rent", is_active=1, is_deleted=0)
    with pytest.raises(IntegrityError):                         # unique category name
        insert(con, "expense_categories", name="Rent", is_active=1, is_deleted=0)
    sub = insert(con, "expense_subcategories", category_id=cat, name="Shop", is_active=1, is_deleted=0)
    with pytest.raises(IntegrityError):                         # unique within its category
        insert(con, "expense_subcategories", category_id=cat, name="Shop", is_active=1, is_deleted=0)
    row = dict(expense_date="2026-12-18", branch_id=ids["branch"], category_id=cat, subcategory_id=sub,
               status="active", version=1)
    e = insert(con, "expenses", expense_no="EXP2627-00001", amount="100.00", **row)
    for bad in ({"amount": "0"}, {"amount": "-1"}):                     # an expense is positive
        with pytest.raises(IntegrityError):
            insert(con, "expenses", expense_no="EXP2627-00002", **{**row, **bad})
    with pytest.raises(IntegrityError):
        insert(con, "expenses", expense_no="EXP2627-00003", amount="5", **{**row, "status": "deleted"})
    insert(con, "expense_payments", expense_id=e, version=1, mode="Cash", amount="100.00")
    with pytest.raises(IntegrityError):                         # one row per mode and version
        insert(con, "expense_payments", expense_id=e, version=1, mode="Cash", amount="1.00")
    with pytest.raises(IntegrityError):
        insert(con, "expense_payments", expense_id=e, version=2, mode="UPI", amount="0")
    assert problems(con) == []
    con.commit()
    con.close()

    # Downgrade refused while any expense data exists, one kind at a time; nothing changes.
    for undo in ("DELETE FROM expense_payments; DELETE FROM expenses",       # throw-away file only
                 "DELETE FROM expense_subcategories", "DELETE FROM expense_categories"):
        r = alembic_run(db, "downgrade", BEFORE)
        assert r.returncode != 0 and "Downgrade refused" in r.stderr, r.stderr[-300:]
        con = connect(db)
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == THIS
        con.executescript(undo)
        con.commit()
        con.close()

    con = connect(db)
    con.execute("INSERT INTO permissions (code, module, description) VALUES ('expense:read', 'reports', 'View')")
    con.commit()
    con.close()
    _alembic(db, "downgrade", BEFORE)
    con = connect(db)
    assert not (set(TABLES) & _tables(con))
    assert {t: _rows(con, t) for t in KEPT} == before
    assert problems(con) == []
    con.close()

    _alembic(db, "upgrade", THIS)
    con = connect(db)
    assert set(TABLES) <= _tables(con)
    con.close()
