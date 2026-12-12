"""Migration e3b9d5a7c2f4 (Sales core): additive upgrade, data-losing but complete downgrade.

Runs Alembic in a subprocess against a throw-away SQLite file of its own (never the test
database and never a developer database).
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
BEFORE = "d2f7b4a9c1e6"
THIS = "e3b9d5a7c2f4"
NEW_TABLES = {"sales", "sale_items", "sale_events", "sale_payments", "old_silver_items",
              "customer_ledger_entries", "print_settings"}


def _alembic(db: Path, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"}
    r = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]


def _tables(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(con, table) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


@pytest.mark.asyncio
async def test_upgrade_downgrade_upgrade():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        _alembic(db, "upgrade", BEFORE)
        con = sqlite3.connect(db)
        assert not (NEW_TABLES & _tables(con)) and "gstin" not in _columns(con, "customers")
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert NEW_TABLES <= _tables(con) and "gstin" in _columns(con, "customers")
        idx = con.execute("SELECT sql FROM sqlite_master WHERE name = 'uq_sale_items_active_product'").fetchone()
        assert idx and "UNIQUE" in idx[0] and "is_active = 1" in idx[0]
        # Owner 2026-12-12: Due Date and the exchange-excess choice; no Item Type on old silver;
        # payments also record an excess paid out and paid back.
        assert {"due_date", "excess_settlement", "excess_payout_mode"} <= _columns(con, "sales")
        assert "item_type" not in _columns(con, "old_silver_items")
        pay = con.execute("SELECT sql FROM sqlite_master WHERE name = 'sale_payments'").fetchone()[0]
        assert "'payout'" in pay and "'paid_back'" in pay
        # A permission added by the seed is removed by the downgrade.
        con.execute("INSERT INTO permissions (code, module, description) VALUES ('sale:read', 'sale', 'x')")
        con.commit()
        con.close()

        _alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert not (NEW_TABLES & _tables(con)) and "gstin" not in _columns(con, "customers")
        assert con.execute("SELECT count(*) FROM permissions WHERE code = 'sale:read'").fetchone()[0] == 0
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert NEW_TABLES <= _tables(con)
        con.close()
