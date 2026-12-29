"""Migration c4e7a1d9b2f6 (owner 2026-12-22): Repair orders, Tray Number and the Order Type values.

Additive: three new columns whose defaults keep every existing row's meaning; the Order Type lookup
renamed in place (same ids, so no piece changes classification); "Approval" made inactive; Exchange
and Return added; the 18 % Repair tax rows added. The downgrade is refused once a Repair order or a
Tray Number exists, and restores the previous state otherwise. Runs on a throw-away SQLite file."""
import sqlite3
import tempfile
from pathlib import Path

from tests.migration_db import alembic, alembic_run, insert

BEFORE = "b3f9d1e7c5a2"
THIS = "c4e7a1d9b2f6"
OLD_LABELS = ["Purchase", "Order", "Approval", "Repair"]


def _columns(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


def _order_types(con):
    return con.execute("SELECT id, label, value, is_active FROM lookup_items WHERE category = 'order_type' "
                       "ORDER BY sort_order, id").fetchall()


def test_upgrade_maps_the_order_types_and_downgrade_is_guarded():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        alembic(db, "upgrade", BEFORE)
        con = sqlite3.connect(db)
        ids = {label: insert(con, "lookup_items", category="order_type", label=label, value=label, is_active=1,
                             sort_order=n, is_deleted=0) for n, label in enumerate(OLD_LABELS)}
        branch = insert(con, "branches", code="M", name="Main")
        cust = insert(con, "customers", name="A", mobile="9000000001", code="C1")
        pieces = [insert(con, "products", branch_id=branch, tag_number=f"1234567{n}", name="Ring", status="in_stock",
                         order_type_id=ids[label]) for n, label in enumerate(("Order", "Approval"))]
        order = insert(con, "product_orders", order_no="O2627-00001", branch_id=branch, customer_id=cust,
                       status="in_progress")
        sale = insert(con, "sales", bill_no="S2627-00001", branch_id=branch, party_type="customer", customer_id=cust,
                      net_payable="100.00", idempotency_key="k1", status="active", payment_status="unpaid",
                      delivery_status="delivered", supply="intra", discount_mode="none")
        insert(con, "taxes", label="CGST - 1.5 (Sale)", tax_type="CGST", rate="1.5", purpose="Sale", is_active=1,
               is_deleted=0)
        old = {t: (_columns(con, t), con.execute(f"SELECT * FROM {t}").fetchall())
               for t in ("products", "sales", "product_orders", "customers")}
        con.commit()
        con.close()

        alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        # Existing rows keep every value; the new columns say "not a repair, no tray".
        for t, (cols, rows) in old.items():
            assert con.execute(f"SELECT {', '.join(cols)} FROM {t}").fetchall() == rows
        assert con.execute("SELECT order_type FROM product_orders WHERE id = ?", (order,)).fetchone() == ("new",)
        assert con.execute("SELECT repair_charge FROM sales WHERE id = ?", (sale,)).fetchone() == (None,)
        assert {r[0] for r in con.execute("SELECT tray_no FROM products")} == {""}
        # Renamed in place (same ids); Approval kept but inactive; Exchange and Return added.
        types = _order_types(con)
        assert types[:4] == [(ids["Purchase"], "Purchases", "Purchases", 1), (ids["Order"], "Product Orders", "Product Orders", 1),
                             (ids["Approval"], "Approval", "Approval", 0), (ids["Repair"], "Repairs", "Repairs", 1)]
        assert [(r[1], r[3]) for r in types[4:]] == [("Exchange", 1), ("Return", 1)]
        assert [r[0] for r in con.execute("SELECT order_type_id FROM products ORDER BY id")] == [ids["Order"], ids["Approval"]]
        assert con.execute("SELECT tax_type, rate, purpose FROM taxes WHERE purpose LIKE 'Repair%' ORDER BY id").fetchall() == [
            ("CGST", 9, "Repair"), ("SGST", 9, "Repair"), ("IGST", 18, "Repair_Others")]

        # A Repair order or a Tray Number would be lost: the downgrade is refused.
        con.execute("UPDATE product_orders SET order_type = 'repair' WHERE id = ?", (order,))
        con.commit()
        con.close()
        r = alembic_run(db, "downgrade", BEFORE)
        assert r.returncode != 0 and "refusing to downgrade" in r.stderr.lower(), r.stderr[-300:]
        con = sqlite3.connect(db)
        con.execute("UPDATE product_orders SET order_type = 'new'")
        con.execute("UPDATE products SET tray_no = 'T01' WHERE id = ?", (pieces[0],))
        con.commit()
        con.close()
        r = alembic_run(db, "downgrade", BEFORE)
        assert r.returncode != 0 and "tray number" in r.stderr.lower(), r.stderr[-300:]
        con = sqlite3.connect(db)
        con.execute("UPDATE products SET tray_no = ''")                    # throw-away file only
        con.commit()
        con.close()

        alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        for t, (cols, rows) in old.items():
            assert _columns(con, t) == cols and con.execute(f"SELECT * FROM {t}").fetchall() == rows
        assert [(r[1], r[3]) for r in _order_types(con)] == [(label, 1) for label in OLD_LABELS]
        assert con.execute("SELECT COUNT(*) FROM taxes WHERE purpose LIKE 'Repair%'").fetchone() == (0,)
        con.close()

        # Re-upgrade to this migration itself and check its own result (the original check).
        alembic(db, "upgrade", THIS)
        assert THIS in alembic(db, "current").stdout
        con = sqlite3.connect(db)
        assert [r[1] for r in _order_types(con)] == ["Purchases", "Product Orders", "Approval", "Repairs", "Exchange", "Return"]
        assert con.execute("SELECT COUNT(*) FROM taxes WHERE purpose LIKE 'Repair%'").fetchone() == (3,)
        con.close()
        # Later migrations (WhatsApp e5a2c8f1d7b3, then Savings Scheme) follow THIS: one head, and the database reaches it.
        # The GST migration accepts only the shop's complete tax list or an empty one: the made-up Sale row goes first.
        con = sqlite3.connect(db)
        con.execute("DELETE FROM taxes WHERE purpose = 'Sale'")
        con.commit()
        con.close()
        alembic(db, "upgrade", "head")
        head = alembic(db, "heads").stdout.split()[0]
        assert alembic(db, "heads").stdout.count("(head)") == 1 and head in alembic(db, "current").stdout


def test_an_existing_repair_tax_row_is_not_added_twice():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        alembic(db, "upgrade", BEFORE)
        con = sqlite3.connect(db)
        insert(con, "taxes", label="CGST 9 Repair (own)", tax_type="CGST", rate="9", purpose="Repair", is_active=1,
               is_deleted=0)
        con.commit()
        con.close()
        alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert con.execute("SELECT label FROM taxes WHERE purpose LIKE 'Repair%' ORDER BY id").fetchall() == [
            ("CGST 9 Repair (own)",), ("SGST - 9 (Repair)",), ("IGST - 18 (Repair_Others)",)]
        # No order types yet (a new database): the seed adds them, the migration adds none.
        assert _order_types(con) == []
        con.close()
