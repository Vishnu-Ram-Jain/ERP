"""Migration d8e2f4a6b1c3 (sales enhancements, ERP-DEV-067/068/070/075): additive upgrade that
keeps every existing row unchanged; downgrade refused while an own-product exchange exists.

Runs Alembic in a subprocess against a throw-away SQLite file of its own (never the test
database and never a developer database).
"""
import sqlite3
import tempfile
from pathlib import Path

import pytest

from tests.migration_db import alembic as _alembic, alembic_run, database_at, insert

BEFORE = "c3e7a9d5f1b4"
THIS = "d8e2f4a6b1c3"
NEW = {"sales": {"employee_id", "employee_name"}, "sale_items": {"silver_rate", "pricing_purity", "exchanged"},
       "old_silver_items": {"own_product", "product_id", "source_sale_item_id", "source_value"}}


def _columns(con, table) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def _rows(con, table) -> list[tuple]:
    cols = [c for c in sorted(_columns(con, table)) if c not in NEW[table]]
    return con.execute(f"SELECT {', '.join(cols)} FROM {table} ORDER BY id").fetchall()


def _seed(con) -> dict:
    branch = insert(con, "branches", name="Manikonda", code="M")
    cust = insert(con, "customers", name="Migration Customer", mobile="9000000001", pincode="500089")
    product = insert(con, "products", tag_number="MIG0001", status="sold", branch_id=branch)
    sale = insert(con, "sales", bill_no="S2627-09001", bill_date="2026-12-01", branch_id=branch,
                  party_type="customer", customer_id=cust, party_name="Migration Customer", supply="intra",
                  excess_settlement="", status="active", discount_mode="percent", discount_pct="5",
                  payment_status="unpaid", delivery_status="delivered", net_payable="1030.00", amount_due="1030.00")
    item = insert(con, "sale_items", sale_id=sale, line_no=1, product_id=product, is_active=1, pricing="calculated",
                  line_rate="171.13", sale_value="1000.00", discount_amount="0", line_value="1000.00")
    old = insert(con, "old_silver_items", sale_id=sale, line_no=1, gross_wt="10", less_wt="0", net_wt="10",
                 purity_pct="80", rate_per_g="148", pure_wt="8", value="1480.00", status="received")
    con.commit()
    return {"branch": branch, "product": product, "sale": sale, "item": item, "old": old}


@pytest.mark.asyncio
async def test_upgrade_keeps_rows_downgrade_is_guarded_and_reversible():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        ids = _seed(con)
        before = {t: _rows(con, t) for t in NEW}
        assert all(not (cols & _columns(con, t)) for t, cols in NEW.items())
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert all(cols <= _columns(con, t) for t, cols in NEW.items())
        assert {t: _rows(con, t) for t in NEW} == before                  # nothing existing changed
        assert con.execute("SELECT employee_id, employee_name FROM sales").fetchall() == [(None, "")]
        assert con.execute("SELECT silver_rate, pricing_purity, exchanged FROM sale_items").fetchall() == [
            (None, None, 0)]
        assert con.execute("SELECT own_product, product_id, source_sale_item_id, source_value "
                           "FROM old_silver_items").fetchall() == [(0, None, None, None)]
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

        line = dict(sale_id=ids["sale"], product_id=ids["product"], is_active=1, pricing="calculated",
                    sale_value="1", discount_amount="0", line_value="1")
        # One active line per piece, unless the earlier line's piece was taken back (exchanged).
        with pytest.raises(sqlite3.IntegrityError):
            insert(con, "sale_items", line_no=2, **line)
        con.execute("UPDATE sale_items SET exchanged = 1 WHERE id = ?", (ids["item"],))
        insert(con, "sale_items", line_no=2, **line)
        # An own-product row needs its piece, source line and value; an external row none of them.
        own = dict(sale_id=ids["sale"], gross_wt="6", less_wt="0", net_wt="6", purity_pct="90", rate_per_g="166.67",
                   pure_wt="5.4", value="900.00")
        for bad in ({"own_product": 1, "status": "restocked", "product_id": ids["product"]},
                    {"own_product": 0, "status": "restocked"},
                    {"own_product": 0, "status": "received", "product_id": ids["product"]},
                    {"own_product": 1, "status": "lost", "product_id": ids["product"],
                     "source_sale_item_id": ids["item"], "source_value": "1000"}):
            with pytest.raises(sqlite3.IntegrityError):
                insert(con, "old_silver_items", line_no=9, **own, **bad)
        good = dict(own_product=1, status="restocked", product_id=ids["product"], source_sale_item_id=ids["item"],
                    source_value="1000.00")
        insert(con, "old_silver_items", line_no=2, **own, **good)
        with pytest.raises(sqlite3.IntegrityError):                    # taken back once while it stands
            insert(con, "old_silver_items", line_no=3, **own, **good)
        con.commit()
        con.close()

        # Downgrade refused while any new-rule business data exists, one kind at a time; nothing changes.
        cleanups = ["DELETE FROM old_silver_items WHERE own_product = 1",
                    "DELETE FROM sale_items WHERE line_no = 2",                    # throw-away file only
                    "UPDATE sale_items SET exchanged = 0"]
        later = [("UPDATE sales SET employee_name = 'Seller'", "UPDATE sales SET employee_name = ''"),
                 ("UPDATE sale_items SET silver_rate = 185", "UPDATE sale_items SET silver_rate = NULL"),
                 ("UPDATE sale_items SET pricing_purity = 97.5", "UPDATE sale_items SET pricing_purity = NULL"),
                 ("UPDATE sale_items SET discount_type = 'bill'", "UPDATE sale_items SET discount_type = NULL")]
        for setup, undo in [(None, c) for c in cleanups[:1]] + [(None, ";".join(cleanups[1:]))] + later:
            con = sqlite3.connect(db)
            if setup:
                con.execute(setup)
                con.commit()
            con.close()
            r = alembic_run(db, "downgrade", BEFORE)
            assert r.returncode != 0 and "Downgrade refused" in r.stderr, r.stderr[-300:]
            con = sqlite3.connect(db)
            assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == THIS
            con.executescript(undo)
            con.commit()
            con.close()

        # Without one, the downgrade restores the previous schema and keeps the rows.
        _alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert all(not (cols & _columns(con, t)) for t, cols in NEW.items())
        assert {t: _rows(con, t) for t in NEW} == before
        ddl = con.execute("SELECT sql FROM sqlite_master WHERE name = 'uq_sale_items_active_product'").fetchone()[0]
        assert "exchanged" not in ddl
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert {t: _rows(con, t) for t in NEW} == before
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        con.close()
