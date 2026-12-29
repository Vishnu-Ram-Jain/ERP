"""Migration a3c9e5d1b7f4 (transfers and cash, owner approval 2026-12-28): new empty tables, every piece keeps the branch that
tagged it, nothing else changes, it goes back to exactly what was there, and it refuses, before anything changes, what the version
before cannot keep. SQLite here; test_gst_migration_postgres.py runs the same steps on PostgreSQL."""
import sqlite3

import pytest

from tests.migration_db import alembic_run, database_at, insert, migration
from tests.test_branches_migration import fill_records as fill_older
from tests.test_instance_migration import tools

OLDER, BEFORE, THIS = "c1a7e4f9b2d6", "d7f3b1a9c5e8", "a3c9e5d1b7f4"
M = migration(THIS)
CHANGED = tuple(M.CHECKS)


def fill_records(add) -> None:
    """At ``OLDER``, so that the branches come from the migration before: a record in each table that gets a new word or column."""
    fill_older(add)
    line = add("purchase_items", purchase_id=1, line_no=1, pcs=5, gross_wt="50", net_wt="50", transaction_type="gm")
    for n, (status, bought) in enumerate((("in_stock", line), ("sold", line), ("voided", line), ("in_stock", None))):
        add("products", tag_number=f"1000{n}000", status=status, branch_id=1, purchase_item_id=bought, gross_wt="10", net_wt="10",
            purchase_value="100.00")
    add("old_silver_items", sale_id=1, line_no=2, gross_wt="7", net_wt="7", purity_pct="92.5", rate_per_g="80", pure_wt="6.475",
        value="518", status="processed", own_product="0")


def pieces_keep_their_branch(run, step, same, refused) -> None:
    same()
    for _ in range(2):
        assert step("upgrade", THIS) == ""
        assert run("SELECT status, tagged_branch_id FROM products ORDER BY id") == [
            ("in_stock", 1), ("sold", 1), ("voided", 1), ("in_stock", 1)]
        for table in M.NEW_TABLES:
            assert run(f"SELECT count(*) FROM {table}") == [(0,)]
        assert step("downgrade", BEFORE) == ""
        assert same()
    assert step("upgrade", THIS) == ""
    run("UPDATE products SET status = 'in_transit' WHERE id = 1")
    run("UPDATE old_silver_items SET status = 'lost' WHERE id = 1")
    run("INSERT INTO branches (id, code, name, sort_order, is_active, is_deleted, number_code) VALUES (77, 'T', 'Second', 1, '1', '0', '02')")
    run("UPDATE products SET branch_id = 77 WHERE id = 1")
    with pytest.raises(refused, match="tagged cannot be changed"):
        run("UPDATE products SET tagged_branch_id = 77 WHERE id = 1")


T = "INSERT INTO stock_transfers (from_branch_id, to_branch_id, status, idempotency_key, request_hash, created_by, updated_by, version) "
IN_USE = [
    (T + "VALUES (1, 77, 'requested', 'k', 'h', 1, 1, 1)", "1 stock transfer(s) or request(s)"),
    ("INSERT INTO cash_counts (branch_id, count_date, count_no, expected, counted, difference, idempotency_key, request_hash, created_by) "
     "VALUES (1, '2026-05-01', 1, 10, 10, 0, 'k', 'h', 1)", "1 cash count(s)"),
    ("UPDATE products SET status = 'in_transit' WHERE id = 1", "1 piece(s) in transit or lost"),
    ("UPDATE old_silver_items SET status = 'lost' WHERE id = 1", "1 old silver item(s) in transit or lost")]


def the_downgrade_refuses(run, step, same, sql, text) -> None:
    assert step("upgrade", THIS) == ""
    run("INSERT INTO branches (id, code, name, sort_order, is_active, is_deleted, number_code) VALUES (77, 'T', 'Second', 1, '1', '0', '02')")
    run(sql)
    same()
    error = step("downgrade", BEFORE)
    assert "nothing was changed" in error and text in error, error[-1500:]
    assert same()


@pytest.fixture(scope="module")
def filled(tmp_path_factory):
    db = database_at(OLDER, tmp_path_factory.mktemp("filled") / "shop.db")
    con = sqlite3.connect(db)
    fill_records(lambda table, **values: insert(con, table, **values))
    con.commit()
    con.close()
    r = alembic_run(db, "upgrade", BEFORE)
    assert r.returncode == 0, r.stderr[-2000:]
    return db


@pytest.fixture
def shop(filled, tmp_path):
    a, b = sqlite3.connect(filled), sqlite3.connect(tmp_path / "shop.db")
    a.backup(b)
    a.close()
    b.close()
    return tmp_path / "shop.db"


def test_pieces_keep_their_branch_and_everything_goes_back(shop):
    pieces_keep_their_branch(*tools(shop), sqlite3.IntegrityError)


@pytest.mark.parametrize(("sql", "text"), IN_USE, ids=[t for _, t in IN_USE])
def test_what_the_version_before_cannot_keep_refuses_the_downgrade(shop, sql, text):
    the_downgrade_refuses(*tools(shop), sql, text)


def test_every_protection_of_before_is_still_there(shop):
    run, step, _ = tools(shop)
    triggers = "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name"
    indexes = "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL ORDER BY name"
    before, listed = dict(run(triggers)), dict(run(indexes))
    assert step("upgrade", THIS) == ""
    after = dict(run(triggers))
    assert before.items() <= after.items() and listed.items() <= dict(run(indexes)).items()
    assert {n for n in set(after) - set(before)} == {
        *(f"{t}_{name}" for t, name, _, _ in M.REFUSED_UPDATES), *(f"{t}_no_delete" for t in M.NO_DELETE)}
    con = sqlite3.connect(shop)
    with pytest.raises(sqlite3.IntegrityError, match="tagged_branch_given"):              # a purchased piece names its branch
        insert(con, "products", tag_number="X", status="in_stock", branch_id=1, purchase_item_id=1)
    con.close()
    assert run("PRAGMA foreign_key_check") == [] and run("PRAGMA integrity_check") == [("ok",)]


@pytest.mark.parametrize("table", [CHANGED[-1], "gst_cost_entries"])
def test_a_stop_half_way_leaves_nothing_behind(shop, table):
    run, step, same = tools(shop)
    run(f"CREATE TABLE _new_{table} (x INTEGER)")
    same()
    assert "already exists" in step("upgrade", THIS)
    assert same()


def test_the_words_of_the_lists_are_the_models():
    """The CHECK texts the migration writes are those of the models, letter by letter."""
    from app.core.database import Base
    from app.main import app  # noqa: F401  (loads every model)
    for table, checks in M.CHECKS.items():
        rules = {str(c.name): str(c.sqltext) for c in Base.metadata.tables[table].constraints if hasattr(c, "sqltext")}
        for name, _, now in checks:
            assert now in rules.values(), (table, name)


def test_a_new_database_is_the_same_as_the_models(tmp_path):
    db = database_at(BEFORE, tmp_path / "new.db")
    assert tools(db)[1]("upgrade", "head") == ""
    r = alembic_run(db, "check")
    assert r.returncode == 0, r.stdout[-1500:]
