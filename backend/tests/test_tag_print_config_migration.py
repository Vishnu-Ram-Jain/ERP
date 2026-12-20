"""Migration e7c3a9f1b5d2 (Tag Printing P3): the immutable Tag Print Configuration versions.

Additive: creates ``tag_print_config_versions`` and its append-only triggers; no existing table
or row changes (the Bill Print ``print_settings`` included). The downgrade is refused once a
version has been saved, and is clean before that.

Alembic runs in subprocesses against throw-away SQLite files of their own (never the test
database and never a developer or business database).
"""
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from app.modules.tag_print import catalog, models
from tests.migration_db import BACKEND, alembic as _alembic, alembic_run, database_at

BEFORE = "b2df8b917e21"
THIS = "e7c3a9f1b5d2"
TABLE = "tag_print_config_versions"

pytestmark = pytest.mark.asyncio


def _dump(con) -> dict[str, list]:
    """Every pre-existing table's rows (the whole database before this revision)."""
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                       "AND name NOT IN ('alembic_version', ?) ORDER BY name", (TABLE,))]
    return {n: con.execute(f'SELECT * FROM "{n}" ORDER BY rowid').fetchall() for n in names}


def _objects(con, kind: str) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = ? AND tbl_name = ?", (kind, TABLE))}


def _insert(con, version: int) -> None:
    cfg = catalog.default_config()
    con.execute(f"INSERT INTO {TABLE} (version, base_version, config_schema, config, config_sha256, saved_by_user_id) "
                "VALUES (?, ?, 1, ?, ?, 1)", (version, version - 1, json.dumps(cfg), catalog.sha256(cfg)))
    con.commit()


async def test_upgrade_is_additive_immutable_and_downgrade_is_guarded():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        before = _dump(con)
        assert TABLE not in {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert _dump(con) == before                                   # nothing existing changed
        assert con.execute(f"SELECT count(*) FROM {TABLE}").fetchone() == (0,)   # version 0 = defaults
        assert _objects(con, "trigger") == {f"{TABLE}_no_update", f"{TABLE}_no_delete"}
        ddl = con.execute("SELECT sql FROM sqlite_master WHERE name = ?", (TABLE,)).fetchone()[0]
        for piece in ("ck_tag_print_config_versions_version_positive", "ck_tag_print_config_versions_base_is_previous",
                      "uq_tag_print_config_versions_version", "fk_tag_print_config_versions_saved_by_user_id_users"):
            assert piece in ddl

        _insert(con, 1)
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            con.execute(f"UPDATE {TABLE} SET config_sha256 = 'x' WHERE version = 1")
        con.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            con.execute(f"DELETE FROM {TABLE} WHERE version = 1")
        con.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            con.execute(f"DELETE FROM {TABLE}")                       # emptying the table
        con.rollback()
        assert con.execute(f"SELECT count(*) FROM {TABLE}").fetchone() == (1,)
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            _insert(con, 1)                                           # a version number is never reused
        con.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            con.execute(f"INSERT INTO {TABLE} (version, base_version, config_schema, config, config_sha256, "
                        "saved_by_user_id) VALUES (3, 1, 1, '{}', 'x', 1)")   # base must be version - 1
        con.rollback()
        con.close()

        r = alembic_run(db, "downgrade", BEFORE)                      # a saved version exists
        assert r.returncode != 0 and "Downgrade refused" in (r.stderr + r.stdout)
        con = sqlite3.connect(db)
        assert con.execute(f"SELECT count(*) FROM {TABLE}").fetchone() == (1,)
        assert con.execute("SELECT version_num FROM alembic_version").fetchone() == (THIS,)
        con.close()


async def test_downgrade_before_any_save_is_clean_and_reversible():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        before = _dump(con)
        con.close()
        _alembic(db, "upgrade", THIS)
        _alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert not _objects(con, "table") and not _objects(con, "trigger")
        assert _dump(con) == before
        con.close()
        _alembic(db, "upgrade", THIS)                                 # and up again
        con = sqlite3.connect(db)
        assert _objects(con, "trigger") == {f"{TABLE}_no_update", f"{TABLE}_no_delete"}
        con.close()


def _migration_module():
    path = BACKEND / "alembic" / "versions" / f"{THIS}_tag_print_config_versions.py"
    spec = importlib.util.spec_from_file_location("tag_print_migration", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_model_and_migration_create_the_same_protections():
    """A schema built from the models (tests, fresh installs) and a migrated one get the
    identical append-only triggers on both engines."""
    mig = _migration_module()
    assert mig.SQLITE_TRIGGERS == models.SQLITE_TRIGGERS
    assert mig.POSTGRESQL_TRIGGERS == models.POSTGRESQL_TRIGGERS
    assert mig.MESSAGE == models.APPEND_ONLY_MESSAGE


async def test_postgresql_sql_blocks_update_delete_and_truncate_static():
    """STATIC verification only (no PostgreSQL server is used): renders the migration's
    PostgreSQL SQL offline and checks the statements that protect the saved versions."""
    env = {**os.environ, "DATABASE_URL": "postgresql+asyncpg://offline:offline@127.0.0.1:1/offline"}
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", f"{BEFORE}:{THIS}", "--sql"], cwd=BACKEND,
                       env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]
    sql = " ".join(r.stdout.split())
    fn = f"{TABLE}_append_only()"
    # The function always raises (an integrity error), whatever fired it.
    assert re.search(rf"CREATE OR REPLACE FUNCTION {re.escape(fn)} RETURNS trigger LANGUAGE plpgsql AS \$\$ "
                     r"BEGIN RAISE EXCEPTION '[^']*append-only[^']*' USING ERRCODE = "
                     r"'integrity_constraint_violation'; END \$\$;", sql)
    # UPDATE and DELETE of any single row (and therefore of all rows).
    assert (f"CREATE TRIGGER {TABLE}_no_change BEFORE UPDATE OR DELETE ON {TABLE} "
            f"FOR EACH ROW EXECUTE FUNCTION {fn};") in sql
    # TRUNCATE (emptying the table at once; row triggers do not fire for TRUNCATE).
    assert (f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION {fn};") in sql
    # Numbering rules, and no physical limits as database constraints (those stay in code).
    for piece in ("CONSTRAINT uq_tag_print_config_versions_version UNIQUE (version)",
                  "CHECK (version >= 1)", "CHECK (base_version = version - 1)", "config JSON NOT NULL"):
        assert piece in sql
    assert "label_width" not in sql and "_mm" not in sql
    # The triggers are created after the table, in the same transaction as the version stamp.
    assert sql.index(f"CREATE TABLE {TABLE}") < sql.index(f"CREATE TRIGGER {TABLE}_no_change") \
        < sql.index("UPDATE alembic_version") < sql.index("COMMIT;")
