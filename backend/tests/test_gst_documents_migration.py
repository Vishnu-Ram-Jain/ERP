"""The GST Phase 1B migrations (owner approval 2026-12-26) on throw-away SQLite files: additive, reversible while unused,
refused before anything changes once any GST record exists, with the same triggers as the models. The PostgreSQL twin
is test_gst_migration_postgres.py."""
import importlib
import sqlite3

import pytest

from tests.migration_db import alembic, alembic_run, database_at, insert, migration
from tests.test_gst_migration import copy_of, fill, run
from tools import release_check

START = "c7f2a9e4d1b8"
DOCUMENTS = "d6e3b9f2a5c1"
DEALERS = "e9b5c2d7f4a6"
RETURNS = "f1a6d3c8e5b7"
CREDIT = "b7d2f4a9c6e1"                                                   # GST Phase 2
DEALER_CREDIT = "d3f8b1c6a4e2"
COST = "a9e4c2f7d5b1"
PORTAL = "c8d2f5a1e7b4"
NUMBERS = "c1a7e4f9b2d6"                                                  # instance and numbers
BRANCHES = "d7f3b1a9c5e8"
LATE_FEE = "e4a7c1d9f2b8"                                                 # GST final enhancements
# (revision, table, a record entered since the release, how the refusal names it)
REFUSED_DOWNGRADES = [
    (DOCUMENTS, "gst_options", "INSERT INTO gst_options (option_key, value, valid_from, reason) VALUES "
     "('cash_limit', '10000', '2026-12-01', 'Set by the owner')", "1 GST option(s)"),
    (DOCUMENTS, "gst_periods", "INSERT INTO gst_periods (period) VALUES ('2027-04')", "1 GST month(s)"),
    (DOCUMENTS, "gst_document_series", "INSERT INTO gst_document_series (doc_type, fy, last_no) VALUES ('CN', '2627', 1)",
     "1 document number series"),
    (DEALERS, "gift_items", "INSERT INTO gift_items (name, hsn_code, gst_rate) VALUES ('Steel cup', '7323', 5)",
     "1 gift item(s)"),
    (DEALERS, "purchases", "UPDATE purchases SET metal_two_supply = '1' WHERE id = (SELECT min(id) FROM purchases)",
     "1 purchase(s) with a GST choice"),
    (RETURNS, "gst_exception_notes", "INSERT INTO gst_exception_notes (period, code, state, note, created_by) VALUES "
     "('2027-04', 'repair_advance', 'explained', 'Asked the accountant', 1)", "1 note(s) on an open GST point"),
]
# Phase 2 is a release of its own: it steps back alone, whatever Phase 1B holds, and is refused for its own records.
_CREDIT_RECORDS = [
    ("supplier_bills", "INSERT INTO supplier_bills (kind, supplier_name, invoice_no, invoice_date, fy, taxable, rate, total, claim) "
     "VALUES ('stock', 'Shop Fittings', 'SF/1', '2027-04-05', '2728', 1000, 0, 1000, 'no')",
     "1 GST bill(s) of an expense, order or Non-Tag Entry"),
    ("gstr2b_imports", "INSERT INTO gstr2b_imports (period, version, sha256, file_key, layout, parts, document_count, totals, status, "
     "created_by) VALUES ('2027-04', 1, '" + "a" * 64 + "', 'gstr2b/aa.zip', 'totals', 1, 0, '{}', 'current', 1)",
     "1 uploaded GSTR-2B file(s)"),
    ("itc_documents", "INSERT INTO itc_documents (purchase_id, dealer_id, doc_type, entry_date, supplier_name, taxable) VALUES "
     "(1, 1, 'INV', '2027-04-05', 'D', 1000)", "1 input credit record(s)"),
    ("gst_options", "INSERT INTO gst_options (option_key, value, valid_from, reason) VALUES ('rcm_rent', '997212@18', '2027-04-01', "
     "'Set by the owner')", "1 GST setting(s) of this release"),
]
_DEALER_RECORDS = [
    ("gst_credit_ledger_entries", "INSERT INTO gst_credit_ledger_entries (entry_date, line_no, kind, balance_cgst, balance_sgst, "
     "balance_igst, created_by) VALUES ('2027-05-20', 1, 'credit', 5, 5, 0, 1)", "1 line(s) of the Electronic Credit Ledger"),
    ("dealer_transactions", "INSERT INTO dealer_transactions (txn_no, dealer_id, txn_date, direction, status, version, is_deleted) "
     "VALUES ('DT2728ABC0009', 1, '2027-04-05', 'adjust', 'active', 1, '0')", "1 set-off entr(ies) with a dealer"),
    ("purchase_return_credit_notes", "INSERT INTO purchase_return_credit_notes (kind, dealer_id, fy, purchase_id, note_no, note_date, "
     "received_on, taxable, cgst, sgst, igst) VALUES ('DN', 1, '2728', 1, 'DN/1', '2027-04-05', '2027-04-05', 10, 0, 0, 0)", "1 dealer note(s) for a changed price"),
    ("purchase_return_applications", "INSERT INTO purchase_return_applications (return_id, version, target, value, credit_note_id) "
     "VALUES (1, 1, 'return', 10, 1)", "1 credit note(s) posted to a dealer's account"),
    ("itc_documents", "INSERT INTO itc_documents (credit_note_id, dealer_id, doc_type, entry_date, supplier_name, taxable) VALUES "
     "(1, 1, 'CN', '2027-04-05', 'D', 100)", "1 credit note(s) in the credit register"),
]
_PORTAL_RECORDS = [
    ("gst_portal_balances", "INSERT INTO gst_portal_balances (period, ledger, kind, cgst, sgst, igst, created_by) VALUES "
     "('2027-04', 'credit', 'opening', 5, 5, 0, 1)", "1 portal balance(s)"),
    ("gst_payments", "INSERT INTO gst_payments (period, paid_on, cgst, sgst, igst, interest, late_fee, mode, reference, idempotency_key, "
     "request_hash, created_by) VALUES ('2027-04', '2027-05-20', 5, 5, 0, 0, 0, 'Cash', 'CPIN1', 'k1', 'h1', 1)", "1 GST payment(s)"),
    ("gst_options", "INSERT INTO gst_options (option_key, value, valid_from, reason) VALUES ('late_fee_day', '50', '2027-04-01', "
     "'Set by the owner')", "1 setting(s) for a late GSTR-3B"),
]
NEW_KEYS = {"turnover_band": "2627@small", "late_fee_cap_nil": "500", "late_fee_cap_small": "2000", "late_fee_cap_medium": "5000"}


def setting(key: str, value: str) -> str:
    return ("INSERT INTO gst_options (option_key, value, valid_from, reason) VALUES "
            f"('{key}', '{value}', '2027-04-01', 'Set by the owner')")


# (revision, the one before it, table, record, how the refusal names it)
CREDIT_RECORDS = [(CREDIT, RETURNS, *r) for r in _CREDIT_RECORDS] + [(DEALER_CREDIT, CREDIT, *r) for r in _DEALER_RECORDS] + [
    (COST, DEALER_CREDIT, "gst_cost_entries", "INSERT INTO gst_cost_entries (document_id, place, entry_date, amount, created_by) "
     "VALUES (1, 'other', '2027-05-20', 30, 1)", "1 entr(ies) of GST in cost")] + [(PORTAL, COST, *r) for r in _PORTAL_RECORDS] + [
    (LATE_FEE, PORTAL, f"gst_options_{k}", setting(k, v), "1 setting(s) for the highest late fee") for k, v in NEW_KEYS.items()]


def parents(add, revision: str) -> None:
    """What the records of ``revision`` above belong to; none of it stops that downgrade by itself."""
    if revision == DEALER_CREDIT:
        returns_with_notes(add, 1, ("AB/1", "2027-04-01"), fy="2728", dealer_id=1)
    elif revision == COST:
        add("itc_documents", purchase_id=1, dealer_id=1, doc_type="INV", entry_date="2027-04-05", supplier_name="D", taxable="1000")
    elif revision == PORTAL:
        add("users", username="owner", full_name="Owner", is_active="1", is_deleted="0", role_id=add("roles", name="Owner"))


def returns_with_notes(add, dealer: int, *notes, **columns) -> None:
    """Returns of one dealer with a credit note each, as Phase 1B recorded them; ``columns``: what Phase 2 adds to a note."""
    batch = add("purchase_return_batches", idempotency_key="returns")
    for n, (no, day) in enumerate(notes, start=1):
        rid = add("purchase_returns", return_no=f"PR2627ABC{n:04d}", batch_id=batch, branch_id=1, dealer_id=dealer, return_date=day,
                  method="value", status="active", version=1)
        add("purchase_return_credit_notes", purchase_return_id=rid, note_no=no, note_date=day, received_on=day, taxable="100",
            cgst="1.50", sgst="1.50", status="active", **columns)


@pytest.fixture
def shop(tmp_path):
    db = database_at(START, tmp_path / "shop.db")
    con = sqlite3.connect(db)
    fill(lambda table, **values: insert(con, table, **values))
    con.commit()
    con.close()
    return db


def objects(db) -> list[tuple]:
    """Every table, index and trigger with its definition; SQLite may move a table's columns in the text, never here."""
    return sorted(run(db, "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))


def shape(db) -> dict:
    """Every table's columns (with type, NOT NULL and default), foreign keys and indexes, whatever SQLite's own text of
    a table that was altered back looks like."""
    out = {}
    for (t,) in run(db, "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
        out[t] = (sorted(c[1:] for c in run(db, f"PRAGMA table_info({t})")),
                  sorted(k[2:] for k in run(db, f"PRAGMA foreign_key_list({t})")),
                  sorted(("" if i[1].startswith("sqlite_autoindex") else i[1], i[2], i[4], tuple(c[2] for c in run(db, f"PRAGMA index_info('{i[1]}')")))
                         for i in run(db, f"PRAGMA index_list({t})")))
    return out


def same_as_before(before, db) -> bool:
    """Every record is as it was, and the structure is the same."""
    problems = [p for p in release_check.compare(before, db)[0] if p != "the structure changed without a migration"]
    assert problems == [], problems
    assert [o[:3] for o in objects(db)] == [o[:3] for o in objects(before)]
    assert shape(db) == shape(before)
    return True


def test_up_down_and_up_again(shop):
    before = copy_of(shop, "before.db")
    alembic(shop, "upgrade", "head")
    alembic(shop, "check")                                                  # the same as the models
    problems, notes = release_check.compare(before, shop)
    assert problems == [], problems                                         # every existing table and column: identical
    alembic(shop, "downgrade", START)
    assert same_as_before(before, shop)
    alembic(shop, "upgrade", "head")
    assert run(shop, "PRAGMA integrity_check") == [("ok",)] and run(shop, "PRAGMA foreign_key_check") == []


@pytest.mark.parametrize(("revision", "table", "sql", "text"), REFUSED_DOWNGRADES)
def test_any_gst_record_refuses_the_downgrade_before_anything_changes(shop, revision, table, sql, text):
    alembic(shop, "upgrade", RETURNS)
    run(shop, sql)
    _refused(shop, START, text)


@pytest.mark.parametrize(("revision", "before", "table", "sql", "text"), CREDIT_RECORDS, ids=[f"{c[0]}-{c[2]}" for c in CREDIT_RECORDS])
def test_a_phase_2_record_refuses_its_downgrade(shop, revision, before, table, sql, text):
    alembic(shop, "upgrade", revision)
    _add(shop, lambda add: parents(add, revision))
    run(shop, sql)
    assert run(shop, "PRAGMA foreign_key_check") == []                      # a record the shop could have
    _refused(shop, before, text)


def test_phase_2_steps_back_alone_and_keeps_every_phase_1b_record(shop):
    alembic(shop, "upgrade", RETURNS)
    for _, _, sql, _ in REFUSED_DOWNGRADES:
        run(shop, sql)
    _notes(shop, ("AB/1", "2027-03-31"), ("ab/1", "2027-04-01"))                   # one number in two years: both may stay
    before = copy_of(shop, "before.db")
    alembic(shop, "upgrade", "head")
    assert run(shop, "SELECT note_no, kind, dealer_id, fy, purchase_id FROM purchase_return_credit_notes ORDER BY id") == [
        ("AB/1", "CN", 7, "2627", None), ("ab/1", "CN", 7, "2728", None)]
    assert run(shop, "SELECT count(*) FROM dealer_ledger_entries WHERE operation LIKE 'pr_note%'") == [(0,)]       # nothing is posted
    alembic(shop, "downgrade", RETURNS)
    assert same_as_before(before, shop)


def late_fee_settings_up_down_and_up(run, step, refused, same) -> None:
    """The saved settings keep their value, date and id through every step; the four new names are accepted only above it. Both
    databases; ``same()``: True when nothing differs from the first call."""
    for key, value in (("late_fee_cap", "10000"), ("late_fee_day", "50"), ("cash_limit", "10000")):
        run(setting(key, value))
    same()
    with pytest.raises(refused):
        run(setting("turnover_band", "2627@small"))
    for _ in range(2):
        step("upgrade", LATE_FEE)
        assert run("SELECT count(*) FROM gst_options") == [(3,)]                   # nothing is added by itself
        with pytest.raises(refused):
            run(setting("late_fee_cap_other", "1"))
        with pytest.raises(refused):                                               # one current value of each: the old rule stays
            run(setting("late_fee_cap", "9000"))
        step("downgrade", PORTAL)
        assert same()
    step("upgrade", LATE_FEE)
    for key, value in NEW_KEYS.items():
        run(setting(key, value))
    assert run("SELECT count(*) FROM gst_options") == [(7,)]


def test_the_late_fee_settings_up_down_and_up(shop):
    alembic(shop, "upgrade", PORTAL)
    kept = []

    def same() -> bool:
        if not kept:
            return bool(kept.append(copy_of(shop, "before.db")))
        return same_as_before(kept[0], shop)
    late_fee_settings_up_down_and_up(lambda sql: run(shop, sql), lambda *a: alembic(shop, *a), sqlite3.IntegrityError, same)
    assert run(shop, "PRAGMA integrity_check") == [("ok",)]


def _add(shop, work) -> None:
    con = sqlite3.connect(shop)
    work(lambda table, **values: insert(con, table, **values))
    con.commit()
    con.close()


def _notes(shop, *notes) -> None:
    _add(shop, lambda add: returns_with_notes(add, 7, *notes))


def test_one_note_on_two_returns_stops_the_upgrade(shop):
    alembic(shop, "upgrade", CREDIT)
    _notes(shop, ("AB/1", "2027-04-01"), ("ab/1", "2027-05-01"))
    before = copy_of(shop, "before.db")
    r = alembic_run(shop, "upgrade", DEALER_CREDIT)
    assert r.returncode != 0 and "credit note ab/1 on PR2627ABC0001 and PR2627ABC0002" in r.stderr, r.stderr[-1500:]
    assert release_check.compare(before, shop)[0] == [] and objects(before) == objects(shop)
    run(shop, "UPDATE purchase_return_credit_notes SET status = 'cancelled', cancel_reason = 'Entered twice', cancelled_by = 1, "
              "cancelled_at = '2027-05-02' WHERE note_no = 'ab/1'")
    alembic(shop, "upgrade", DEALER_CREDIT)


def _refused(shop, target, text):
    before = copy_of(shop, "before.db")
    r = alembic_run(shop, "downgrade", target)
    assert r.returncode != 0 and "nothing was changed" in r.stderr and text in r.stderr, r.stderr[-1500:]
    assert release_check.compare(before, shop)[0] == [] and objects(before) == objects(shop)


@pytest.mark.parametrize(("revision", "module", "names"), [
    (DOCUMENTS, "gst.document_models", ("REFUSED_UPDATES", "LOOKUPS", "NO_DELETE")),
    (DEALERS, "gst.dealer_models", ("REFUSED_UPDATES", "LOOKUPS", "NO_DELETE")),
    (RETURNS, "gst.return_models", ("REFUSED_UPDATES", "LOOKUPS", "NO_DELETE")),
    (CREDIT, "itc.models", ("REFUSED_UPDATES", "LOOKUPS", "NO_DELETE")),
    (DEALER_CREDIT, "itc.models", ("LEDGER_REFUSED", "", "LEDGER_NO_DELETE")),
    (COST, "itc.models", ("COST_REFUSED", "", "COST_NO_DELETE")),
    (PORTAL, "gst.portal_models", ("REFUSED_UPDATES", "", "NO_DELETE")),
    (NUMBERS, "instance.models", ("REFUSED_UPDATES", "", "NO_DELETE")),
    (BRANCHES, "branches.stamp", ("REFUSED_UPDATES", "", ""))])
def test_the_migrations_own_triggers_are_the_models(revision, module, names):
    from app.modules.gst import triggers
    models = importlib.import_module(f"app.modules.{module}")
    m = migration(revision)
    refused, lookups, no_delete = (getattr(models, n, ()) if n else () for n in names)
    assert (m.REFUSED_UPDATES, m.LOOKUPS, tuple(m.NO_DELETE)) == (refused, lookups, tuple(no_delete))
    for dialect in ("sqlite", "postgresql"):
        for table in m.TABLES:
            assert m.statements(dialect, table, m.REFUSED_UPDATES, m.LOOKUPS, m.NO_DELETE) == triggers.statements(
                dialect, table, refused, lookups, no_delete)


def test_the_triggers_of_the_transfers_and_the_cash_book_are_the_models():
    """That migration covers three modules, in the order it makes them."""
    from app.modules.cash_book import models as cash
    from app.modules.gst import triggers
    from app.modules.inventory.models import TAGGED_REFUSED
    from app.modules.transfers import models as transfers
    m = migration("a3c9e5d1b7f4")
    refused = (*transfers.REFUSED_UPDATES, *cash.REFUSED_UPDATES, *TAGGED_REFUSED)
    no_delete = (*transfers.NO_DELETE, *cash.NO_DELETE)
    assert set(m.REFUSED_UPDATES) == set(refused) and set(m.NO_DELETE) == set(no_delete)
    for dialect in ("sqlite", "postgresql"):
        for table in m.TABLES:
            assert m.statements(dialect, table, m.REFUSED_UPDATES, (), m.NO_DELETE) == triggers.statements(
                dialect, table, refused, (), no_delete)


ROWS = {
    # Every kind of allocation and a scheme gift, as the shop has them before the release.
    "dealer_transactions": [dict(txn_no="DT2627ABC0001", direction="pay", status="active", version=1)],
    "dealer_transaction_allocations": [
        dict(transaction_id=1, version=1, target="opening", value_by_money="12.50", metal_by_metal="1.125"),
        dict(transaction_id=1, version=1, target="purchase", purchase_id=1, value_by_metal="100.10", conversion_rate="185.55"),
        dict(transaction_id=1, version=2, target="sale", sale_id=1, value_by_money="0.01"),
        dict(transaction_id=1, version=2, target="sale_credit", sale_id=1, metal_by_money="2.000"),
        dict(transaction_id=1, version=2, target="purchase_return", purchase_return_id=1, value_by_money="7")],
    "scheme_gift_issues": [dict(chit_id=1, item="Silver coin", quantity=2, status="issued", remarks="Diwali"),
                           dict(chit_id=1, item="Bag", quantity=1, status="cancelled", cancel_reason="Not given")],
}


def test_the_rebuilt_tables_keep_every_row_check_index_and_total(shop):
    alembic(shop, "upgrade", DOCUMENTS)
    con = sqlite3.connect(shop)
    for table, rows in ROWS.items():
        for row in rows:
            insert(con, table, **row)
    con.commit()
    con.close()
    names = "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name IN ('dealer_transaction_allocations', 'scheme_gift_issues')"
    totals = ("SELECT count(*), sum(value_by_money), sum(value_by_metal), sum(metal_by_metal), sum(metal_by_money) "
              "FROM dealer_transaction_allocations")
    before, indexes, sums = copy_of(shop, "before.db"), set(run(shop, names)), run(shop, totals)
    alembic(shop, "upgrade", DEALERS)
    assert release_check.compare(before, shop)[0] == [] and run(shop, totals) == sums
    assert indexes < set(run(shop, names))
    assert run(shop, "SELECT DISTINCT value_by_gst, gst_txn_id FROM dealer_transaction_allocations") == [(0, None)]
    for sql in ("UPDATE dealer_transaction_allocations SET value_by_money = -1 WHERE id = 1",          # the old rules stay
                "UPDATE dealer_transaction_allocations SET sale_id = 1 WHERE id = 1",
                "UPDATE dealer_transaction_allocations SET target = 'metal_gst' WHERE id = 1",         # and the new one
                "UPDATE scheme_gift_issues SET sale_id = 1 WHERE id = 1", "UPDATE scheme_gift_issues SET quantity = 0 WHERE id = 1"):
        with pytest.raises(sqlite3.IntegrityError):
            run(shop, sql)
    alembic(shop, "downgrade", DOCUMENTS)
    assert same_as_before(before, shop) and set(run(shop, names)) == indexes


def test_a_filed_month_cannot_be_reopened_and_a_number_never_goes_back(shop):
    alembic(shop, "upgrade", DOCUMENTS)
    run(shop, "INSERT INTO gst_periods (period, status) VALUES ('2027-04', 'gstr1_filed')",
        "INSERT INTO gst_document_series (doc_type, fy, last_no) VALUES ('CN', '2627', 4)")
    for sql in ("UPDATE gst_periods SET status = 'open'", "DELETE FROM gst_periods",
                "UPDATE gst_document_series SET last_no = 3", "DELETE FROM gst_document_series"):
        with pytest.raises(sqlite3.IntegrityError):
            run(shop, sql)
    run(shop, "UPDATE gst_periods SET status = 'gstr3b_filed'", "UPDATE gst_document_series SET last_no = 5")
    with pytest.raises(sqlite3.IntegrityError):
        run(shop, "UPDATE gst_periods SET note = 'later'")
