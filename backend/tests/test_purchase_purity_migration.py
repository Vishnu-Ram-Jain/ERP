"""Migration a4c8e2f6b9d1: ``purchase_items.billed_purity`` (owner decision 2026-12-12).

Runs Alembic in a subprocess against a throw-away SQLite file of its own (never the test
database and never a developer database): additive upgrade, existing lines NULL, downgrade.
"""
import sqlite3
import tempfile
from pathlib import Path

from tests.migration_db import alembic as _alembic, database_at, insert as _insert

BEFORE = "c9e5a1f3d7b2"
THIS = "a4c8e2f6b9d1"


def _cols(db: Path) -> set[str]:
    con = sqlite3.connect(db)
    cols = {r[1] for r in con.execute("PRAGMA table_info(purchase_items)")}
    con.close()
    return cols


def test_upgrade_downgrade_upgrade():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        branch = _insert(con, "branches", code="M", name="Manikonda")
        dealer = _insert(con, "dealers", name="Mig Dealer", short_code="MIG", unique_id="MIG-P1", is_deleted=0)
        purchase = _insert(con, "purchases", branch_id=branch, receipt_no="Y2627MIG0001", dealer_id=dealer,
                           status="posted", calc_version=2, is_deleted=0)
        line = _insert(con, "purchase_items", purchase_id=purchase, line_no=1, transaction_type="gm", pcs=2,
                       gross_wt="10.000", purity="92.500", pure_wt="9.250", is_deleted=0)
        con.commit()
        before = con.execute("SELECT * FROM purchase_items WHERE id = ?", (line,)).fetchone()
        con.close()
        assert "billed_purity" not in _cols(db)

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        row = con.execute("SELECT billed_purity, purity, pure_wt FROM purchase_items WHERE id = ?", (line,)).fetchone()
        con.close()
        assert row == (None, 92.5, 9.25)

        _alembic(db, "downgrade", BEFORE)
        assert "billed_purity" not in _cols(db)
        con = sqlite3.connect(db)
        assert con.execute("SELECT * FROM purchase_items WHERE id = ?", (line,)).fetchone() == before
        con.close()
        _alembic(db, "upgrade", THIS)
        assert "billed_purity" in _cols(db)
