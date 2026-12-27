"""Migration f5b8d2a6c3e1 (one HSN list, owner approval 2026-12-27) on throw-away SQLite files: it only adds the missing rows
and the index, changes no existing row, goes back to exactly the state before while its rows are unused, and refuses otherwise.
The PostgreSQL twin is in test_gst_migration_postgres.py and runs the same steps."""
import sqlite3

import pytest

from tests.migration_db import alembic, alembic_run
from tests.test_gst_documents_migration import LATE_FEE, same_as_before
from tests.test_gst_migration import copy_of, run, shop  # noqa: F401

HSN_LIST = "f5b8d2a6c3e1"
ACTIVE = "SELECT hsn_code, count(*) FROM hsn_codes WHERE is_active AND NOT is_deleted GROUP BY hsn_code ORDER BY hsn_code"
NEW_CODE = ("INSERT INTO gst_rates (code, variant, kind, description, unit_code, treatment, rate, valid_from) VALUES "
            "('{0}', '', '{1}', '{2}', 'GMS', 'taxable', {3}, '{4}')")
CORRECTION = "INSERT INTO audit_logs (action, entity_type, entity_id) VALUES ('correct', 'hsn_code', 1)"
# Only the names of tables and values both databases read alike; (what somebody did since the release, how to undo it, the refusal)
IN_USE = [
    ("UPDATE product_categories SET hsn_id = (SELECT id FROM hsn_codes WHERE hsn_code = '7112') WHERE name = 'LINKS'",
     "UPDATE product_categories SET hsn_id = (SELECT hsn_id FROM product_categories WHERE name = 'HOOKS') WHERE name = 'LINKS'",
     "7112: 1 category or purchase record(s) have it"),
    ("UPDATE hsn_codes SET note = 'Not sold' WHERE hsn_code = '7112'", "UPDATE hsn_codes SET note = '' WHERE hsn_code = '7112'",
     "7112: its row in the HSN list was changed"),
    (CORRECTION, "DELETE FROM audit_logs WHERE action = 'correct'", "1 correction(s) of an HSN code"),
    ("INSERT INTO gst_options (option_key, value, valid_from, reason) VALUES ('register', 'off@2027-04-01', '2027-05-01', 'Switched off')",
     "DELETE FROM gst_options", "the GST register was switched off after it had started"),
]


def one_list_up_down_and_up(run, step, refused_by_index, same) -> None:
    """Both databases. ``step(revision command, target)`` returns the error text, or "" when it succeeded; ``same(name)``: nothing
    differs from the first call with this name."""
    # One code of the shop's list has no row yet (7112), one is new with two rates by date, one is a service.
    run(NEW_CODE.format("7115", "HSN", "Other articles", 5, "2020-01-01"))
    run("UPDATE gst_rates SET valid_to = '2025-12-31' WHERE code = '7115'")
    run(NEW_CODE.format("7115", "HSN", "Other articles of silver", 3, "2026-01-01"))
    old = run("SELECT id, hsn_code, hsn_name FROM hsn_codes ORDER BY id")
    links = run("SELECT name, hsn_id FROM product_categories ORDER BY name")
    missing = {r[0] for r in run("SELECT code FROM gst_rates WHERE kind = 'HSN'")} - {r[0] for r in run("SELECT hsn_code FROM hsn_codes "
                                                                                                       "WHERE NOT is_deleted")}
    assert {"7112", "7115"} <= missing and same("before")
    for _ in range(2):
        assert step("upgrade", HSN_LIST) == ""
        assert run("SELECT id, hsn_code, hsn_name FROM hsn_codes ORDER BY id")[:len(old)] == old              # no existing row changed
        assert run("SELECT name, hsn_id FROM product_categories ORDER BY name") == links                      # nor the code of a category
        assert {n for _, n in run(ACTIVE)} == {1} and missing <= {c for c, _ in run(ACTIVE)}
        assert run("SELECT hsn_name, tax_pct * 1000 FROM hsn_codes WHERE hsn_code = '7115'") == [("Other articles of silver", 3000)]
        assert run("SELECT count(*) FROM hsn_codes WHERE hsn_code LIKE '99%'") == [(0,)]                       # services are not goods
        assert run(f"SELECT count(*) FROM audit_logs WHERE action = 'migration:{HSN_LIST}'")[0][0] >= len(missing)
        with pytest.raises(refused_by_index):                                                                  # one active row per code
            run("INSERT INTO hsn_codes (hsn_name, hsn_code, hsn_type, tax_pct, is_active, is_deleted) VALUES ('Twice', '7112', 'Issue', 3, '1', '0')")
        assert step("downgrade", LATE_FEE) == "" and same("before")
    assert step("upgrade", HSN_LIST) == "" and same("after")
    for sql, undo, text in IN_USE:
        run(sql)
        assert same(text)                                                                                       # the state with the new record
        error = step("downgrade", LATE_FEE)
        assert "Downgrade refused, nothing was changed" in error and text in error, error
        assert same(text) and run("SELECT version_num FROM alembic_version") == [(HSN_LIST,)]
        run(undo)
    assert same("after") and step("downgrade", LATE_FEE) == "" and same("before")


def a_code_twice_stops_the_upgrade(run, step, same) -> None:
    run("INSERT INTO hsn_codes (hsn_name, hsn_code, hsn_type, tax_pct, is_active, is_deleted) VALUES ('Twice', '7118', 'Issue', 3, '1', '0')")
    assert same("before")
    error = step("upgrade", HSN_LIST)
    assert "NOTHING WAS CHANGED" in error and "7118: 2 active rows" in error and same("before")
    run("UPDATE hsn_codes SET is_active = '0' WHERE hsn_name = 'Twice'")
    assert step("upgrade", HSN_LIST) == ""                                                                     # one switched off is no problem


def error_of(db, *args) -> str:
    r = alembic_run(db, *args)
    return "" if r.returncode == 0 else r.stderr or "failed"


def _same(db):
    kept: dict[str, object] = {}

    def same(name: str) -> bool:
        if name in kept:
            return same_as_before(kept[name], db)
        kept[name] = copy_of(db, f"kept-{len(kept)}.db")
        return True
    return same


def test_one_list_up_down_and_up(shop):  # noqa: F811
    alembic(shop, "upgrade", LATE_FEE)
    one_list_up_down_and_up(lambda sql: run(shop, sql), lambda *a: error_of(shop, *a), sqlite3.IntegrityError, _same(shop))
    assert run(shop, "PRAGMA integrity_check") == [("ok",)]


def test_a_code_twice_stops_the_upgrade(shop):  # noqa: F811
    alembic(shop, "upgrade", LATE_FEE)
    a_code_twice_stops_the_upgrade(lambda sql: run(shop, sql), lambda *a: error_of(shop, *a), _same(shop))
