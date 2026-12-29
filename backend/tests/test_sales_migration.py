"""Migration e3b9d5a7c2f4 (Sales core): additive upgrade, data-losing but complete downgrade.

Runs Alembic in a subprocess against a throw-away database of its own (never the test
database and never a developer database).
"""

import pytest

from tests.migration_db import alembic as _alembic, columns, connect, database_at, definition, objects, tables

BEFORE = "d2f7b4a9c1e6"
THIS = "e3b9d5a7c2f4"
NEW_TABLES = {"sales", "sale_items", "sale_events", "sale_payments", "old_silver_items",
              "customer_ledger_entries", "print_settings"}


_tables = tables


def _columns(con, table) -> set[str]:
    return set(columns(con, table))


@pytest.mark.asyncio
async def test_upgrade_downgrade_upgrade():
    db = database_at(BEFORE)
    con = connect(db)
    assert not (NEW_TABLES & _tables(con)) and "gstin" not in _columns(con, "customers")
    con.close()

    _alembic(db, "upgrade", THIS)
    con = connect(db)
    assert NEW_TABLES <= _tables(con) and "gstin" in _columns(con, "customers")
    idx = objects(con, {"sale_items"})["uq_sale_items_active_product"]
    assert "UNIQUE" in idx and "WHERE is_active" in idx
    # Owner 2026-12-12: Due Date and the exchange-excess choice; no Item Type on old silver;
    # payments also record an excess paid out and paid back.
    assert {"due_date", "excess_settlement", "excess_payout_mode"} <= _columns(con, "sales")
    assert "item_type" not in _columns(con, "old_silver_items")
    pay = " ".join(definition(con, "sale_payments"))
    assert "'payout'" in pay and "'paid_back'" in pay
    # A permission added by the seed is removed by the downgrade.
    con.execute("INSERT INTO permissions (code, module, description) VALUES ('sale:read', 'sale', 'x')")
    con.commit()
    con.close()

    _alembic(db, "downgrade", BEFORE)
    con = connect(db)
    assert not (NEW_TABLES & _tables(con)) and "gstin" not in _columns(con, "customers")
    assert con.execute("SELECT count(*) FROM permissions WHERE code = 'sale:read'").fetchone()[0] == 0
    con.close()

    _alembic(db, "upgrade", THIS)
    con = connect(db)
    assert NEW_TABLES <= _tables(con)
    con.close()
