"""The GST Phase 1B migrations (owner approval 2026-12-26) on throw-away SQLite files: additive, reversible while unused,
refused before anything changes once any GST record exists, with the same triggers as the models. The PostgreSQL twin
is test_gst_migration_postgres.py."""
import importlib.util
import sqlite3
from pathlib import Path

import pytest

from tests.migration_db import BACKEND, alembic, alembic_run, database_at, insert
from tests.test_gst_migration import copy_of, fill, run
from tools import release_check

START = "c7f2a9e4d1b8"
DOCUMENTS = "d6e3b9f2a5c1"
# (revision, table, a record entered since the release, how the refusal names it)
REFUSED_DOWNGRADES = [
    (DOCUMENTS, "gst_options", "INSERT INTO gst_options (option_key, value, valid_from, reason) VALUES "
     "('cash_limit', '10000', '2026-12-01', 'Set by the owner')", "1 GST option(s)"),
    (DOCUMENTS, "gst_periods", "INSERT INTO gst_periods (period) VALUES ('2027-04')", "1 GST month(s)"),
    (DOCUMENTS, "gst_document_series", "INSERT INTO gst_document_series (doc_type, fy, last_no) VALUES ('CN', '2627', 1)",
     "1 document number series"),
]


def migration(revision: str):
    path = next(Path(BACKEND / "alembic" / "versions").glob(f"{revision}_*.py"))
    spec = importlib.util.spec_from_file_location(f"m_{revision}", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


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


def test_up_down_and_up_again(shop):
    before = copy_of(shop, "before.db")
    alembic(shop, "upgrade", "head")
    alembic(shop, "check")                                                  # the same as the models
    problems, notes = release_check.compare(before, shop)
    assert problems == [], problems                                         # every existing table and column: identical
    alembic(shop, "downgrade", START)
    problems, _ = release_check.compare(before, shop)
    assert problems == [] and [o[:3] for o in objects(shop)] == [o[:3] for o in objects(before)]
    alembic(shop, "upgrade", "head")
    assert run(shop, "PRAGMA integrity_check") == [("ok",)] and run(shop, "PRAGMA foreign_key_check") == []


@pytest.mark.parametrize(("revision", "table", "sql", "text"), REFUSED_DOWNGRADES)
def test_any_gst_record_refuses_the_downgrade_before_anything_changes(shop, revision, table, sql, text):
    alembic(shop, "upgrade", "head")
    run(shop, sql)
    before = copy_of(shop, "before.db")
    r = alembic_run(shop, "downgrade", START)
    assert r.returncode != 0 and "nothing was changed" in r.stderr and text in r.stderr, r.stderr[-1500:]
    assert release_check.compare(before, shop)[0] == [] and objects(before) == objects(shop)


def test_the_migrations_own_triggers_are_the_models():
    from app.modules.gst import document_models as models
    m = migration(DOCUMENTS)
    assert (m.REFUSED_UPDATES, m.LOOKUPS, tuple(m.NO_DELETE)) == (models.REFUSED_UPDATES, models.LOOKUPS, tuple(models.NO_DELETE))
    from app.modules.gst import triggers
    for dialect in ("sqlite", "postgresql"):
        for table in m.TABLES:
            assert m.statements(dialect, table, m.REFUSED_UPDATES, m.LOOKUPS, m.NO_DELETE) == triggers.statements(
                dialect, table, models.REFUSED_UPDATES, models.LOOKUPS, models.NO_DELETE)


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
