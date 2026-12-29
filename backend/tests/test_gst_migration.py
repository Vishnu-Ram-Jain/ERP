"""Migration c7f2a9e4d1b8 (GST Phase 1A, owner approval 2026-12-25): checks the masters first and changes nothing when
one is unexpected; additive; the exact original rows come back without the audit log; refused once used. Runs Alembic
on a throw-away SQLite file of its own."""
import json
import sqlite3

import pytest

from tests.migration_db import alembic, alembic_run, database_at, insert
from tools import release_check

BEFORE, THIS = "b8e4d1f6a3c7", "c7f2a9e4d1b8"
TYPES = ("Silver", "Silver Articles", "Bar-Silver", "Non Sale Purchase", "Gold")
# The shop's Tax Master as it was: (type, rate, purpose); the three Repair rows come from their own migration.
KEPT = [("SGST", "1.5", "Purchase"), ("CGST", "1.5", "Purchase"), ("IGST", "3", "Purchase"), ("SGST", "1.5", "Sale"),
        ("CGST", "1.5", "Sale"), ("IGST", "3", "Sale_Others")]
RETIRED = [("IGST", "3", "Expense"), ("IGST", "3", "Karigar"), ("SGST", "14", "Gift Articles"), ("CGST", "0.75", "Stone"),
           ("SGST", "1.5", "Karigar"), ("SGST", "9", "Accessories"), ("CGST", "14", "Gift Articles"),
           ("CGST", "1.5", "Karigar"), ("IGST", "1.5", "Stone_Others"), ("CGST", "1.5", "Expense"),
           ("CGST", "9", "Accessories"), ("IGST", "28", "Gift Articles_Others"), ("IGST", "28", "Gift_Articles_Others"),
           ("SGST", "1.5", "Expense"), ("IGST", "18", "Accessories_Others")]
HSN = [("Bar Silver", "71069100", "Bar-Silver", "Issue", "3", 0), ("Gifts", "000000", "Non Sale Purchase", "Issue", "3", 0),
       ("SILVER ARTICLES", "71061000", "Silver Articles", "Receipt", "3", 0),
       ("SILVER ARTICLES", "71061000", "Silver Articles", "Issue", "3", 1),
       ("Gold Jewellery", "71131910", "Gold", "Issue", "1.5", 0), ("Silver Jewellery", "711311", "Silver", "Receipt", "3", 0)]
CATEGORIES = {"BAR SILVER": ("Silver", "7106"), "SILVER COIN": ("Non Sale Purchase", "7118"),
              "SILVER PHOTO FRAME": ("Silver Articles", "7114"), "AGARBATHI STANDS": ("Silver Articles", "7114"),
              "LINKS": ("Silver", "711311"), "HOOKS": ("Silver", "711311"), "Rings": ("Silver", "711311")}
MASTERS = ("taxes", "hsn_codes", "product_categories")


def run(db, *sql):
    con = sqlite3.connect(db)
    try:
        out = [con.execute(s).fetchall() for s in sql]
        con.commit()
    finally:
        con.close()                                         # also after a refusal, or the file stays locked
    return out[-1]


def fill(add) -> None:
    """The shop's masters before the release, with a purchase and a dealer that must not change. ``add(table, **values)``
    inserts one row and returns its id (SQLite here, PostgreSQL in test_gst_migration_postgres.py)."""
    branch = add("branches", code="M", name="Main")
    types = {n: add("product_types", name=n, is_active=1, is_deleted=int(n not in TYPES[:2])) for n in TYPES}
    for kind, rate, purpose in KEPT + RETIRED:
        add("taxes", label=f"{kind} - {rate} ({purpose})", tax_type=kind, rate=rate, purpose=purpose, is_active=1, is_deleted=0)
    codes = [add("hsn_codes", hsn_name=n, hsn_code=c, product_type_id=types[t], hsn_type=k, tax_pct=p, is_active=1, is_deleted=d)
             for n, c, t, k, p, d in HSN]
    for name, (t, _) in CATEGORIES.items():
        add("product_categories", name=name, product_type_id=types[t], is_active=1, is_deleted=0)
    dealer = add("dealers", name="D", short_code="D1", unique_id="D1", gstin_number="old text")
    purchase = add("purchases", branch_id=branch, dealer_id=dealer, product_type_id=types["Silver"], status="posted",
                   tax_base="975.00", tax_amount="29.26")
    add("purchase_items", purchase_id=purchase, hsn_id=codes[2], line_no=1)


@pytest.fixture
def shop(tmp_path):
    db = database_at(BEFORE, tmp_path / "shop.db")
    con = sqlite3.connect(db)
    fill(lambda table, **values: insert(con, table, **values))
    con.commit()
    con.close()
    return db


def copy_of(db, name):
    con, out = sqlite3.connect(db), sqlite3.connect(db.with_name(name))
    con.backup(out)
    con.close(), out.close()
    return db.with_name(name)


def test_upgrade_corrects_the_masters_and_nothing_else(shop):
    before = copy_of(shop, "before.db")
    alembic(shop, "upgrade", THIS)
    problems, notes = release_check.compare(before, shop, corrected=["taxes", "hsn_codes"])
    assert problems == []                                       # every other table and column: identical
    assert "taxes: 15 row(s) corrected and 0 added, each exactly as the migration recorded it" in notes
    assert "hsn_codes: 4 row(s) corrected and 3 added, each exactly as the migration recorded it" in notes
    assert "migrated from b8e4d1f6a3c7 to c7f2a9e4d1b8" in notes and not [n for n in notes if n.startswith("purchases: changed")]
    active = {r[0] for r in run(shop, "SELECT label FROM taxes WHERE is_active = 1")}
    assert active == {f"{k} - {r} ({p})" for k, r, p in KEPT} | {"CGST - 9 (Repair)", "SGST - 9 (Repair)", "IGST - 18 (Repair_Others)"}
    assert dict(run(shop, "SELECT c.name, h.hsn_code FROM product_categories c JOIN hsn_codes h ON h.id = c.hsn_id")) == {
        name: code for name, (_, code) in CATEGORIES.items()}
    assert {r[0] for r in run(shop, "SELECT hsn_code FROM hsn_codes WHERE is_active = 1 AND is_deleted = 0")} == {
        "711311", "7114", "7106", "7118"}
    # Nothing is worked out for the existing purchase, and its line keeps its old code.
    assert run(shop, "SELECT tax_source, cgst, cgst_rate, supplier_gstin, tax_amount FROM purchases") == [("", None, None, "", 29.26)]
    assert run(shop, "SELECT h.hsn_code FROM purchase_items i JOIN hsn_codes h ON h.id = i.hsn_id") == [("71061000",)]
    # The date of the repair notification was not confirmed, so none is stated.
    assert dict(run(shop, "SELECT code, statutory_from FROM gst_rates")) == {
        **dict.fromkeys(("711311", "7114", "7118", "7106", "7112"), "2025-09-22"), "9987": None}
    assert [run(shop, f"SELECT count(*) FROM {t}")[0][0] for t in ("gst_registrations", "import_records")] == [0, 0]


def test_downgrade_restores_the_exact_masters_without_the_audit_log(shop):
    run(shop, "UPDATE taxes SET is_active = 0 WHERE label = 'IGST - 3 (Karigar)'")          # already off before the release
    before = copy_of(shop, "before.db")
    out = alembic(shop, "upgrade", THIS)
    assert "already switched off, kept as they are: tax IGST - 3 (Karigar)" in out.stdout
    run(shop, "DELETE FROM audit_logs")
    alembic(shop, "downgrade", BEFORE)
    problems, _ = release_check.compare(before, shop)
    assert problems == [] and release_check.snapshot(shop)["tables"].keys() == release_check.snapshot(before)["tables"].keys()
    tables = lambda db: run(db, "SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name")  # noqa: E731
    assert [t[0] for t in tables(shop)] == [t[0] for t in tables(before)]
    alembic(shop, "upgrade", THIS)                                                          # and up again
    assert run(shop, "SELECT count(*) FROM taxes WHERE is_active = 0") == [(15,)]


@pytest.mark.parametrize(("sql", "text"), [
    ("UPDATE taxes SET rate = 5 WHERE label = 'IGST - 3 (Expense)'", "the expected tax is missing: IGST / 3 / Expense"),
    ("DELETE FROM taxes WHERE label = 'CGST - 1.5 (Sale)'", "the expected tax is missing: CGST / 1.5 / Sale"),
    ("INSERT INTO taxes (label, tax_type, rate, purpose, is_active, is_deleted) VALUES ('Own', 'IGST', 5, 'Own', 1, 0)",
     "is not in the approved list: IGST / 5 / Own"),
    ("UPDATE taxes SET is_active = 0 WHERE label = 'SGST - 1.5 (Sale)'", "must be active: SGST - 1.5 (Sale)"),
    ("UPDATE product_categories SET name = 'Toe Rings' WHERE name = 'Rings'", "is not in the approved list: Toe Rings / Silver"),
    ("INSERT INTO hsn_codes (hsn_name, hsn_code, hsn_type, tax_pct, product_type_id, is_active, is_deleted) SELECT hsn_name, "
     "hsn_code, hsn_type, tax_pct, product_type_id, 1, 0 FROM hsn_codes WHERE hsn_code = '711311'", "is a duplicate of row"),
])
def test_an_unexpected_master_row_stops_the_upgrade_before_any_change(shop, sql, text):
    run(shop, sql)
    before = copy_of(shop, "before.db")
    r = alembic_run(shop, "upgrade", THIS)
    assert r.returncode != 0 and "NOTHING WAS CHANGED" in r.stderr and text in r.stderr, r.stderr[-1500:]
    assert release_check.compare(before, shop) == ([], [])


@pytest.mark.parametrize(("sql", "text"), [
    ("INSERT INTO gst_registrations (legal_name, trade_name, gstin, address, pincode, state_code, registered_on, valid_from) "
     "VALUES ('L', 'T', '36ABCDE1234F1Z1', 'A', '500089', '36', '2026-01-01', '2026-01-01')", "1 GST registration(s)"),
    ("INSERT INTO import_records (source_system, entity_type, entity_id, source_ref, batch, gst_status) "
     "VALUES ('zinger', 'dealer', 1, 'Z1', 'b1', 'not_applicable')", "1 import record(s)"),
    ("UPDATE dealers SET gst_reg_type = 'unregistered'", "1 dealer(s) with GST details"),
    ("UPDATE purchases SET tax_source = 'saved'", "1 purchase(s) with a saved tax"),
    ("UPDATE taxes SET is_active = 1 WHERE label = 'IGST - 3 (Expense)'", "(IGST - 3 (Expense)) was changed"),
    ("UPDATE purchase_items SET hsn_id = (SELECT id FROM hsn_codes WHERE hsn_code = '7114')", "on the new code 7114"),
    ("UPDATE product_categories SET hsn_id = (SELECT id FROM hsn_codes WHERE hsn_code = '7114') WHERE name = 'LINKS'",
     "category LINKS was changed"),
    ("UPDATE gst_rates SET valid_to = '2027-03-31' WHERE code = '7114'", "GST rate 7114 was entered or changed"),
])
def test_downgrade_is_refused_once_gst_information_was_entered(shop, sql, text):
    alembic(shop, "upgrade", THIS)
    run(shop, sql)
    before = copy_of(shop, "before.db")
    r = alembic_run(shop, "downgrade", BEFORE)
    assert r.returncode != 0 and "Downgrade refused, nothing was changed" in r.stderr and text in r.stderr, r.stderr[-1500:]
    assert release_check.compare(before, shop) == ([], [])


def test_the_backup_restores_the_state_before_the_release(shop, tmp_path):
    """The way back after use: the verified backup, compared with what was there."""
    import datetime as dt
    before = copy_of(shop, "before.db")
    backup, record = release_check.backup(shop, tmp_path / "backups", "gst-foundation", dt.datetime(2026, 12, 25))
    alembic(shop, "upgrade", THIS)
    run(shop, "UPDATE dealers SET gst_reg_type = 'regular', state_code = '36'")
    shop.write_bytes(backup.read_bytes())
    assert release_check.compare(before, shop) == ([], []) and record["revision"] == [BEFORE]
    assert BEFORE in alembic(shop, "current").stdout


def test_the_database_keeps_the_gst_rules_itself(shop):
    alembic(shop, "upgrade", THIS)
    con = sqlite3.connect(shop)
    con.execute("PRAGMA foreign_keys = ON")
    rate = dict(kind="HSN", description="x", rate="3")
    imported = dict(source_system="zinger", batch="b1")
    insert(con, "import_records", entity_type="sale", entity_id=1, source_ref="S1", gst_status="review", **imported)
    insert(con, "import_records", entity_type="customer", entity_id=1, source_ref="C1", gst_status="not_applicable", **imported)
    insert(con, "import_records", entity_type="customer", entity_id=1, source_ref="C2", gst_status="not_applicable", **imported)
    for table, values in (
            ("gst_rates", dict(rate, code="7114", valid_from="2027-01-01")),                          # a second current row
            ("gst_rates", dict(rate, code="7115", valid_from="2027-01-01", treatment="exempt")),      # exempt with a rate
            ("gst_rates", dict(rate, code="7115", valid_from="2027-01-02", valid_to="2027-01-01")),
            ("import_records", dict(imported, entity_type="sale", entity_id=1, source_ref="S2", gst_status="review")),
            ("import_records", dict(imported, entity_type="sale", entity_id=2, source_ref="S1", gst_status="review")),
            ("import_records", dict(imported, entity_type="customer", entity_id=2, source_ref="C3", gst_status="reported_elsewhere")),
            ("import_records", dict(imported, entity_type="sale", entity_id=3, source_ref="S3", gst_status="not_applicable")),
            ("purchases", dict(branch_id=1, dealer_id=1, tax_source="guessed"))):
        with pytest.raises(sqlite3.IntegrityError):
            insert(con, table, **values)
    con.close()


REGISTRATION = ("INSERT INTO gst_registrations (legal_name, trade_name, gstin, address, pincode, state_code, registered_on, valid_from, "
                "valid_to) VALUES ('L', 'T', '36ABCDE1234F1Z1', 'A', '500089', '36', '2026-01-01', '{0}', {1})")


def only_one_current_registration(execute, refused) -> None:
    """Plain SQL on the migrated database, nothing of the application in between. ``execute(sql)`` runs and commits one
    statement; ``refused`` is the database's unique-key error. Also used by test_gst_migration_postgres.py."""
    execute(REGISTRATION.format("2025-01-01", "'2025-12-31'"))                       # closed ones: as many as there are
    execute(REGISTRATION.format("2026-01-01", "'2026-06-30'"))
    execute(REGISTRATION.format("2026-07-01", "NULL"))                               # the current one
    with pytest.raises(refused):
        execute(REGISTRATION.format("2026-08-01", "NULL"))                           # a second current one
    with pytest.raises(refused):
        execute("UPDATE gst_registrations SET valid_to = NULL WHERE valid_from = '2026-01-01'")     # a closed one opened again
    execute("UPDATE gst_registrations SET valid_to = '2026-07-31' WHERE valid_from = '2026-07-01'")
    execute(REGISTRATION.format("2026-08-01", "NULL"))                               # allowed once the earlier one is closed


def test_the_database_allows_one_current_registration(shop):
    alembic(shop, "upgrade", THIS)
    only_one_current_registration(lambda sql: run(shop, sql), sqlite3.IntegrityError)
    assert run(shop, "SELECT valid_from FROM gst_registrations WHERE valid_to IS NULL") == [("2026-08-01",)]
    assert run(shop, "SELECT count(*) FROM gst_registrations") == [(4,)]


def test_a_new_installation_gets_the_corrected_lists_from_the_seed(tmp_path):
    """An empty database has no masters to correct: the seed enters the final ones. Its reference rows are the ones of the
    migration, except that silver jewellery starts with the 4-digit code (owner 2026-12-27)."""
    import os
    import subprocess
    import sys
    from app.modules.gst.reference import GST_RATES
    from tests.migration_db import BACKEND
    db = database_at(BEFORE, tmp_path / "new.db")
    alembic(db, "upgrade", "head")                          # the seed belongs to the latest version
    assert run(db, "SELECT count(*) FROM gst_rates") == [(0,)]
    r = subprocess.run([sys.executable, "-m", "app.seed"], cwd=BACKEND, capture_output=True, text=True, timeout=300,
                       env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"})
    assert r.returncode == 0, r.stderr[-2000:]
    four = lambda code: "7113" if code == "711311" else code  # noqa: E731
    assert {c for c, in run(db, "SELECT hsn_code FROM hsn_codes")} == {c for c, *_, in GST_RATES if c not in ("9987", "9988")}
    assert run(db, "SELECT count(*) FROM taxes") == [(9,)]
    # No product master data (owner 2026-12-29): the shop enters its own, and a later start of the seed brings nothing back.
    for table in ("product_types", "purities", "metal_standards", "product_categories", "product_subcategories",
                  "product_specifications", "product_labels", "product_sections"):
        assert run(db, f"SELECT count(*) FROM {table}") == [(0,)], table
    assert run(db, "SELECT count(*) FROM lookup_items WHERE category IN ('floor', 'section', 'weight_range')") == [(0,)]
    assert run(db, "SELECT count(*) FROM lookup_items")[0][0] and run(db, "SELECT count(*) FROM expense_categories")[0][0]
    # The seed and the migration state the same reference rows.
    import importlib.util
    spec = importlib.util.spec_from_file_location("gst_migration", BACKEND / "alembic/versions/c7f2a9e4d1b8_gst_foundation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert [(four(r[0]), *r[1:]) for r in module.RATES] == [tuple(r) for r in GST_RATES] and json.loads(json.dumps(run(db, "SELECT count(*) FROM gst_rates"))) == [[6]]
