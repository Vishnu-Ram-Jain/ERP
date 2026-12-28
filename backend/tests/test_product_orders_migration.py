"""Migration a8d3f6c1e9b5 (Product Orders, owner-approved 2026-12-21): new tables and columns only, no
existing row changed; one active reservation per piece; downgrade refused while an order exists,
reversible otherwise. Runs Alembic on a throw-away SQLite file of its own."""
import sqlite3
import tempfile
from pathlib import Path

import pytest

from tests.migration_db import alembic, alembic_run, insert

BEFORE = "f3c6a9d2e7b4"
THIS = "a8d3f6c1e9b5"
TABLES = {"product_orders", "product_order_items", "product_order_events", "product_order_payments",
          "product_order_acquisitions", "product_order_acquisition_payments", "product_order_pieces"}


def _tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


@pytest.mark.asyncio
async def test_upgrade_is_additive_and_downgrade_guarded():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        alembic(db, "upgrade", BEFORE)
        con = sqlite3.connect(db)
        branch = insert(con, "branches", code="M", name="Main")
        cust = insert(con, "customers", name="A", mobile="9000000001", code="C1")
        piece = insert(con, "products", branch_id=branch, tag_number="12345678", name="Ring", status="in_stock")
        sale = insert(con, "sales", bill_no="S2627-00001", branch_id=branch, party_type="customer", customer_id=cust,
                      net_payable="100.00", idempotency_key="k1", status="active", payment_status="unpaid",
                      delivery_status="delivered", supply="intra", discount_mode="none")
        old = {t: (_columns(con, t), con.execute(f"SELECT * FROM {t}").fetchall())
               for t in ("products", "sales", "sale_items", "customers")}
        con.commit()
        con.close()

        alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert TABLES <= _tables(con)
        for t, (cols, rows) in old.items():
            assert con.execute(f"SELECT {', '.join(cols)} FROM {t}").fetchall() == rows
        assert con.execute("SELECT order_id, order_advance FROM sales WHERE id = ?", (sale,)).fetchone() == (None, 0)
        order = insert(con, "product_orders", order_no="O2627-00001", branch_id=branch, customer_id=cust,
                       status="in_progress")
        item = insert(con, "product_order_items", order_id=order, line_no=1, is_active=1, qty=1, estimate="1",
                      transaction_type="gm", category_id=1, subcategory_id=1)
        row = dict(order_id=order, order_item_id=item, product_id=piece, source="stock")
        insert(con, "product_order_pieces", status="released", **row)
        insert(con, "product_order_pieces", status="reserved", **row)
        with pytest.raises(sqlite3.IntegrityError):                     # one active reservation per piece
            insert(con, "product_order_pieces", status="reserved", **row)
        con.commit()
        con.close()

        r = alembic_run(db, "downgrade", BEFORE)
        assert r.returncode != 0 and "refused" in r.stderr.lower(), r.stderr[-300:]
        con = sqlite3.connect(db)
        con.executescript("DELETE FROM product_order_pieces; DELETE FROM product_order_items; "
                          "DELETE FROM product_orders;")               # throw-away file only
        con.commit()
        con.close()
        alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert not TABLES & _tables(con)
        for t, (cols, rows) in old.items():
            assert _columns(con, t) == cols and con.execute(f"SELECT * FROM {t}").fetchall() == rows
        con.close()
        alembic(db, "upgrade", "head")
        # One head, and the database reaches it with these tables. Since 2026-12-22 the head is the merge revision
        # b3f9d1e7c5a2, which joins this migration and the Coupon Code ones (owner).
        head, = alembic(db, "heads").stdout.split("\n")[0].split()[:1]
        assert alembic(db, "heads").stdout.count("(head)") == 1 and head in alembic(db, "current").stdout
        con = sqlite3.connect(db)
        assert TABLES <= _tables(con)
        con.close()
