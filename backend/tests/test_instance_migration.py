"""Migration c1a7e4f9b2d6 (instance and numbers, owner approval 2026-12-28): every series starts from the highest number in use,
no record changes, it goes back to exactly what was there, and it refuses, before anything changes, what it cannot
read. SQLite here; test_gst_migration_postgres.py runs the same steps on PostgreSQL."""
import sqlite3

import pytest

from tests.migration_db import alembic_run, database_at, insert
from tests.test_gst_documents_migration import same_as_before
from tests.test_gst_migration import copy_of, run as run_sql

BEFORE, THIS = "f5b8d2a6c3e1", "c1a7e4f9b2d6"
# Numbers as the shop has them today: cancelled and deleted ones, an invoice added to an older bill, dealers whose
# letters look like an instance's, and a second financial year.
SALES = (("S2627-00002", "active", 0), ("S2627-00004", "cancelled", 0), ("S2627-00003", "active", 1), ("S2728-00001", "active", 0))
WANTED = {("sale", "2627"): 6, ("sale", "2728"): 1, ("purchase", "2627"): 10_000, ("dealer_transaction", "2627"): 7,
          ("purchase_return", "2627"): 2, ("credit_note", "2627"): 9, ("self_invoice", "2627"): 3, ("expense", "2627"): 12,
          ("order", "2627"): 5, ("melting", "2627"): 2, ("old_silver_receipt", "2627"): 1, ("customer", "ALL"): 41,
          ("dealer", "ALL"): 8, ("coupon_lot", "ALL"): 11}


def fill_numbers(add) -> None:
    branch = add("branches", code="M", name="Manikonda", is_active="1", is_deleted="0")
    user = add("users", username="owner", full_name="Owner", is_active="1", is_deleted="0", role_id=add("roles", name="Owner"))
    customer = add("customers", name="A", mobile="9000000001", code="MCUST000040", cust_seq=40)
    add("customers", name="Imported", mobile="9000000002", code="OLD-7", cust_seq=41)
    dealer = add("dealers", name="D", short_code="BAMA", unique_id="MDLR000008", dealer_seq=8)
    for n, (no, status, gone) in enumerate(SALES):
        add("sales", bill_no=no, branch_id=branch, party_type="customer", customer_id=customer, net_payable="100.00", status=status,
            is_deleted=str(gone), idempotency_key=f"s{n}", payment_status="unpaid", delivery_status="delivered", supply="intra",
            discount_mode="none")
    for n, no in enumerate(("Y2627BAM0042", "Y2627AMA10000")):
        add("purchases", branch_id=branch, dealer_id=dealer, receipt_no=no, status="posted")
    add("purchases", branch_id=branch, dealer_id=dealer, status="draft")
    add("dealer_transactions", txn_no="DT2627BCD0007", dealer_id=dealer, txn_date="2026-05-01", direction="pay", status="active",
        version=1)
    batch = add("purchase_return_batches", idempotency_key="r")
    add("purchase_returns", return_no="PR2627BAM0002", batch_id=batch, branch_id=branch, dealer_id=dealer, return_date="2026-05-01",
        method="value", status="active", version=1)
    add("expenses", expense_no="EXP2627-00012", branch_id=branch, status="active", version=1, idempotency_key="e",
        amount="10.00", category_id=add("expense_categories", name="Rent"))
    add("product_orders", order_no="O2627-00005", branch_id=branch, customer_id=customer, status="ordered")
    for no, kind, status in (("ML2627-0002", "melting", "cancelled"), ("OS2627-0001", "receipt", "open")):
        add("old_silver_batches", batch_no=no, kind=kind, branch_id=branch, status=status, idempotency_key=no, item_count=1,
            gross_wt="5.000", net_wt="5.000", pure_wt="4.000", value="400.00")
    add("coupon_lots", lot_no="CL011", branch_id=branch, quantity=1, idempotency_key="c", created_by=user,
        format_version_id=add("coupon_format_versions", version=1, prefix="SLV", random_length=8, charset="mixed", separator="-",
                              group_size=4, saved_by=user))
    for doc_type, last in (("CN", 9), ("SI", 3)):
        add("gst_document_series", doc_type=doc_type, fy="2627", last_no=last)
    add("gst_documents", doc_type="INV", doc_no="S2627-00006", revision_no=1, fy="2627", status="issued", statutory="1",
        document_date="2026-05-01", reporting_period="2026-05", sale_id=1, party_type="customer", party_id=customer,
        party_name="A", supply="intra", snapshot="{}", snapshot_sha256="0" * 64, layout_version=1, gst_effective="1")


def series_start_and_go_back(run, step, same) -> None:
    """``step(direction, revision)`` returns the error text, "" when it worked. ``same()``: nothing differs from the start."""
    same()
    for _ in range(2):
        assert step("upgrade", THIS) == ""
        assert {(k, fy): n for k, fy, n in run("SELECT kind, fy, last_no FROM number_series")} == WANTED
        assert run("SELECT DISTINCT kind FROM number_series WHERE branch_id IS NULL ORDER BY kind") == [
            ("coupon_lot",), ("customer",), ("dealer",)]
        assert run("SELECT letter, name, tag_first, tag_last FROM instance_identity") == [("", "Main", 1_000_000, 1_999_999)]
        assert run("SELECT next_value, first_value, last_value FROM tag_number_counter") == [(1_000_000, 1_000_000, 1_999_999)]
        assert step("downgrade", BEFORE) == ""
        assert same()
    # Numbers given since the upgrade: the version before must go on after them.
    assert step("upgrade", THIS) == ""
    run("UPDATE number_series SET last_no = 15 WHERE kind = 'credit_note'")
    run("INSERT INTO number_series (kind, branch_id, scope, fy, last_no) VALUES ('payment_voucher', 1, 1, '2627', 4)")
    run("UPDATE tag_number_counter SET next_value = 1000500")
    assert step("downgrade", BEFORE) == ""
    assert run("SELECT doc_type, last_no FROM gst_document_series ORDER BY doc_type") == [("CN", 15), ("PV", 4), ("SI", 3)]
    assert run("SELECT next_value FROM tag_number_counter") == [(1_000_500,)]


UNREADABLE = [
    ("UPDATE sales SET bill_no = 'S-17' WHERE id = 1", "sales: 'S-17' is not a number of today's format"),
    ("UPDATE expenses SET expense_no = 'EXP2627-02-00001'", "expenses: 'EXP2627-02-00001'"),
    ("UPDATE tag_number_counter SET next_value = 2000001", "next Tag Number 2000001 is outside the range of Main"),
    ("INSERT INTO branches (id, code, name, sort_order, is_active, is_deleted) VALUES (77, 'T', 'Second', 1, '1', '0')", "2 branches"),
]
# Numbers of another instance or branch, which the version before would misread or repeat.
FOREIGN = [("UPDATE sales SET bill_no = 'BS2627-00002' WHERE id = 1", "sales: 'BS2627-00002'"),
           ("UPDATE sales SET bill_no = 'S2627-02-00002' WHERE id = 1", "sales: 'S2627-02-00002'"),
           ("UPDATE purchases SET receipt_no = 'BY2627AMA10000' WHERE receipt_no = 'Y2627AMA10000'", "purchases: 'BY2627AMA10000'")]


def the_upgrade_refuses(run, step, same, sql, text) -> None:
    run(sql)
    same()
    error = step("upgrade", THIS)
    assert "NOTHING WAS CHANGED" in error and text in error, error[-1500:]
    assert same()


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
    fill_numbers(lambda table, **values: insert(con, table, **values))
    con.commit()
    con.close()
    return db


def tools(db):
    kept = []

    def step(*args) -> str:
        r = alembic_run(db, *args)
        return r.stderr if r.returncode else ""

    def same() -> bool:
        if not kept:
            return bool(kept.append(copy_of(db, "before.db")))
        return same_as_before(kept[0], db)
    return (lambda sql: run_sql(db, sql)), step, same


def test_every_series_starts_from_the_highest_number_and_goes_back(shop):
    series_start_and_go_back(*tools(shop))


@pytest.mark.parametrize(("sql", "text"), UNREADABLE, ids=["bill", "expense", "tag", "branches"])
def test_what_cannot_be_read_stops_the_upgrade(shop, sql, text):
    the_upgrade_refuses(*tools(shop), sql, text)


@pytest.mark.parametrize(("sql", "text"), FOREIGN, ids=["instance", "branch", "purchase"])
def test_a_number_of_another_instance_or_branch_refuses_the_downgrade(shop, sql, text):
    the_downgrade_refuses(*tools(shop), sql, text)


def test_an_empty_database_becomes_the_instance_its_settings_name(tmp_path, monkeypatch):
    """The setup, not the migration, decides: here Secondary. Going back is refused because of its letter."""
    from tests.test_tag_number_counter_migration import _seed
    db = database_at(BEFORE, tmp_path / "new.db")
    run, step, same = tools(db)
    assert step("upgrade", THIS) == ""
    assert run("SELECT count(*) FROM instance_identity") == run("SELECT count(*) FROM tag_number_counter") == [(0,)]
    assert step("downgrade", BEFORE) == ""
    assert run("SELECT id, next_value FROM tag_number_counter") == [(1, 1_000_000)]
    assert step("upgrade", "head") == ""
    monkeypatch.setenv("INSTANCE_LETTER", "B")
    monkeypatch.setenv("INSTANCE_NAME", "Secondary")
    _seed(db)
    assert run("SELECT letter, name, tag_first, tag_last FROM instance_identity") == [("B", "Secondary", 2_000_000, 2_999_999)]
    assert run("SELECT next_value, first_value, last_value FROM tag_number_counter") == [(2_000_000, 2_000_000, 2_999_999)]
    error = step("downgrade", BEFORE)
    assert "this instance has the letter B" in error, error[-1500:]
