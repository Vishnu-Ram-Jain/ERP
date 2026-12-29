"""Migration d7f3b1a9c5e8 (branches, owner approval 2026-12-28): every record gets the one present branch, nothing else changes,
it goes back to exactly what was there, and it refuses, before anything changes, what the other version cannot keep. SQLite
here; test_gst_migration_postgres.py runs the same steps on PostgreSQL."""
import sqlite3

import pytest

from tests.migration_db import alembic_run, database_at, insert, migration
from tests.test_instance_migration import fill_numbers, tools

BEFORE, THIS = "c1a7e4f9b2d6", "d7f3b1a9c5e8"
M = migration(THIS)
SECOND = "INSERT INTO branches (id, code, name, sort_order, is_active, is_deleted{more}) VALUES (77, 'T', 'Second', 1, '1', '0'{values})"


def fill_records(add) -> None:
    fill_numbers(add)
    ev = add("sale_events", sale_id=1, event_no=1, kind="sale")
    add("sale_payments", sale_id=1, event_id=ev, kind="payment", mode="Cash", amount="60.00")
    add("customer_ledger_entries", customer_id=1, source_type="sale", source_id=1, operation="sale", amount="-40.00")
    add("dealer_ledger_entries", dealer_id=1, source_type="purchase", source_id=1, operation="post", value="50.00", metal="0")
    add("purchase_payments", purchase_id=1, line_no=1, mode="Cash", amount="10.00")
    add("expense_payments", expense_id=1, version=1, mode="UPI", amount="10.00")
    add("gst_payments", period="2026-05", paid_on="2026-06-20", cgst="5", sgst="5", mode="Cash", reference="CPIN1",
        idempotency_key="g1", created_by=1)
    ev = add("product_order_events", order_id=1, event_no=1, kind="ordered")
    add("product_order_payments", order_id=1, event_id=ev, kind="advance", mode="Cash", amount="5.00")
    for no, status in (("O2627-00006", "in_progress"), ("O2627-00007", "delivered")):
        add("product_orders", order_no=no, branch_id=1, customer_id=1, status=status, order_type="repair")
    add("shop_metal_movements", source_type="adjustment", pure_wt="5", balance_after="5")
    add("old_silver_items", sale_id=1, line_no=1, gross_wt="5", net_wt="5", purity_pct="92.5", rate_per_g="80", pure_wt="4.625",
        value="370", status="received", own_product="0")
    add("print_settings", document_type="sale_invoice", version=1)
    add("audit_logs", action="create", entity_type="sale", entity_id=1)
    for n in (1, 2):
        add("employees", code=f"M0526emp00{n}", emp_seq=n, name=f"E{n}", contact_number="1", branch_id=1, default_branch_id=1,
            is_active="1", is_deleted="0")


def every_record_gets_the_branch(run, step, same, refused) -> None:
    same()
    for _ in range(2):
        assert step("upgrade", THIS) == ""
        for table in (*M.MONEY, *M.DONE_AT, "old_silver_items", "shop_metal_stock", "audit_logs"):
            [(all_rows, here)] = run(f"SELECT count(*), sum(CASE WHEN branch_id = 1 THEN 1 ELSE 0 END) FROM {table}")
            assert all_rows == (here or 0), table
        assert run("SELECT count(*) FROM sale_payments") == run("SELECT count(*) FROM dealer_transactions") == [(1,)]
        assert run("SELECT order_type, status, delivery_branch_id, item_branch_id FROM product_orders ORDER BY id") == [
            ("new", "ordered", None, None), ("repair", "in_progress", None, 1), ("repair", "delivered", 1, 1)]
        assert run("SELECT number_code, transit_alert_days, address_line1, opened_on FROM branches") == [("01", 2, "", None)]
        assert run("SELECT employee_id, branch_id, created_by FROM employee_branches ORDER BY 1") == [(1, 1, 1), (2, 1, 1)]
        assert run("SELECT branch_id, scope FROM print_settings") == [(None, 0)]
        assert run("SELECT count(*) FROM coupon_lots WHERE all_branches") == [(1,)]
        assert step("downgrade", BEFORE) == ""
        assert same()
    assert step("upgrade", THIS) == ""
    run(SECOND.format(more=", number_code", values=", '02'"))
    for table in ("sale_payments", "dealer_transactions", "gst_payments", "gst_documents", "customer_ledger_entries", "sale_events",
                  "shop_metal_movements"):
        with pytest.raises(refused, match="branch|cannot"):
            run(f"UPDATE {table} SET branch_id = 77")
    run("UPDATE sale_payments SET reference = 'corrected', branch_id = 1")                  # the same branch is no change
    run("UPDATE old_silver_items SET branch_id = 77")                                       # goods may move


def the_upgrade_refuses(run, step, same) -> None:
    run(SECOND.format(more="", values=""))
    same()
    error = step("upgrade", THIS)
    assert "NOTHING WAS CHANGED" in error and "2 branches" in error, error[-1500:]
    assert same()


IN_USE = [(SECOND.format(more=", number_code", values=", '02'"), "2 branches"),
          ("UPDATE coupon_lots SET all_branches = false", "1 coupon lot(s) limited to a branch"),
          ("INSERT INTO print_settings (document_type, branch_id, scope, settings, version) VALUES ('sale_invoice', 1, 1, '{}', 1)",
           "1 print settings of a branch"),
          ("UPDATE branches SET phone = '9000000000'", "1 branch(es) with an own address or phone"),
          ("UPDATE sales SET branch_print = '{\"name\": \"A\"}' WHERE id = 1", "1 bill(s) with the branch's own address")]


def the_downgrade_refuses(run, step, same, sql, text) -> None:
    assert step("upgrade", THIS) == ""
    run(sql)
    same()
    error = step("downgrade", BEFORE)
    assert "nothing was changed" in error and text in error, error[-1500:]
    assert same()


@pytest.fixture
def shop(tmp_path):
    db = database_at(BEFORE, tmp_path / "shop.db")
    con = sqlite3.connect(db)
    fill_records(lambda table, **values: insert(con, table, **values))
    con.commit()
    con.close()
    return db


def test_every_record_gets_the_one_branch_and_goes_back(shop):
    every_record_gets_the_branch(*tools(shop), sqlite3.IntegrityError)


def test_a_second_branch_stops_the_upgrade(shop):
    the_upgrade_refuses(*tools(shop))


@pytest.mark.parametrize(("sql", "text"), IN_USE, ids=[t for _, t in IN_USE])
def test_what_the_version_before_cannot_keep_refuses_the_downgrade(shop, sql, text):
    the_downgrade_refuses(*tools(shop), sql, text)


def test_the_same_as_the_models_and_every_protection_is_back(shop):
    """SQLite makes 26 tables again: the result is what the models say, and each trigger from before is there word for word."""
    run, step, _ = tools(shop)
    triggers = "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name"
    before = dict(run(triggers))
    assert step("upgrade", THIS) == ""
    after = dict(run(triggers))
    assert before.items() <= after.items()
    assert set(after) - set(before) == {f"{t}_branch_fixed" for t in M.TABLES}
    assert run("PRAGMA foreign_key_check") == [] and run("PRAGMA integrity_check") == [("ok",)]


def test_a_stop_half_way_leaves_nothing_behind(shop):
    """All or nothing also on SQLite: a table in the way of the last step, and every change before it is taken back."""
    run, step, same = tools(shop)
    run("CREATE TABLE _new_audit_logs (x INTEGER)")
    same()
    assert "_new_audit_logs already exists" in step("upgrade", THIS)
    assert same()


def test_an_empty_database_gets_its_branch_from_the_setup(tmp_path):
    from tests.test_tag_number_counter_migration import _seed
    db = database_at(BEFORE, tmp_path / "new.db")
    run, step, _ = tools(db)
    assert step("upgrade", THIS) == "" and run("SELECT count(*) FROM shop_metal_stock") == [(0,)]
    assert step("downgrade", BEFORE) == "" and run("SELECT id, balance FROM shop_metal_stock") == [(1, 0)]
    assert step("upgrade", "head") == ""
    r = alembic_run(db, "check")
    assert r.returncode == 0, r.stdout[-1500:]
    _seed(db)
    assert run("SELECT number_code, name FROM branches") == [("01", "Manikonda")]
    assert run("SELECT branch_id, balance FROM shop_metal_stock") == [(1, 0)]
