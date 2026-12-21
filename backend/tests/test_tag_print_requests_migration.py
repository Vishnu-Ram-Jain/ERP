"""Migration a4d8c2e6f9b3 (Tag Printing P4): the append-only print audit trail.

Additive: creates ``tag_print_requests`` and ``tag_print_log`` with their constraints, the partial
unique index "one first print per item" and append-only triggers; no existing table or row changes
(P3's ``tag_print_config_versions`` included). The downgrade is refused once anything has been
recorded, and is clean before that.

Alembic runs in subprocesses against throw-away SQLite files of their own (never the test
database and never a developer or business database). PostgreSQL is checked statically: the
migration's PostgreSQL SQL is rendered offline (no PostgreSQL server is used).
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

BEFORE = "e7c3a9f1b5d2"
THIS = "a4d8c2e6f9b3"
REQUESTS, LOG = "tag_print_requests", "tag_print_log"
NEW = (REQUESTS, LOG)

pytestmark = pytest.mark.asyncio


def _dump(con) -> dict[str, list]:
    """Every pre-existing table's rows."""
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                       "AND name NOT IN ('alembic_version', ?, ?) ORDER BY name", NEW)]
    return {n: con.execute(f'SELECT * FROM "{n}" ORDER BY rowid').fetchall() for n in names}


def _objects(con, kind: str) -> set[str]:
    return {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type = ? AND tbl_name IN (?, ?) AND name NOT LIKE 'sqlite_%'",
        (kind, *NEW))}


TRIGGERS = {f"{t}_{s}" for t in NEW for s in ("no_update", "no_delete")}
INDEXES = {"ix_tag_print_requests_requested_at", "ix_tag_print_requests_user_id", "ix_tag_print_log_product_id",
           "ix_tag_print_log_request_id", "ix_tag_print_log_tag_number", "uq_tag_print_log_first_print"}


def _request(con, rid: int, key: str, kind="labels", count=1) -> None:
    con.execute(f"INSERT INTO {REQUESTS} (id, request_key, request_hash, kind, config_version, config_sha256, user_id, "
                "label_count, response) VALUES (?, ?, 'h', ?, 1, 's', 1, ?, '{}')", (rid, key, kind, count))


def _log(con, rid: int, pos: int, product: int, action: str) -> None:
    con.execute(f"INSERT INTO {LOG} (request_id, position, product_id, tag_number, action, printed_values) "
                "VALUES (?, ?, ?, 'T', ?, '{}')", (rid, pos, product, action))


async def test_upgrade_is_additive_append_only_and_downgrade_is_guarded():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        cfg = catalog.default_config()
        con.execute("INSERT INTO tag_print_config_versions (version, base_version, config_schema, config, "
                    "config_sha256, saved_by_user_id) VALUES (1, 0, 1, ?, ?, 1)", (json.dumps(cfg), catalog.sha256(cfg)))
        con.commit()
        before = _dump(con)
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert _dump(con) == before                                   # nothing existing changed (P3 included)
        assert _objects(con, "trigger") == TRIGGERS
        assert _objects(con, "index") == INDEXES
        first = con.execute("SELECT sql FROM sqlite_master WHERE name = 'uq_tag_print_log_first_print'").fetchone()[0]
        assert "UNIQUE" in first and "WHERE action = 'print'" in first
        ddl = " ".join(r[0] for r in con.execute("SELECT sql FROM sqlite_master WHERE name IN (?, ?)", NEW))
        for piece in ("ck_tag_print_requests_kind_valid", "ck_tag_print_requests_label_count_valid",
                      "uq_tag_print_requests_request_key", "fk_tag_print_requests_config_version_tag_print_config_versions",
                      "fk_tag_print_requests_user_id_users", "ck_tag_print_log_action_valid",
                      "uq_tag_print_log_request_position", "uq_tag_print_log_request_product",
                      "fk_tag_print_log_request_id_tag_print_requests", "fk_tag_print_log_product_id_products"):
            assert piece in ddl, piece
        assert "CASCADE" not in ddl.upper()                           # nothing cascades into the history

        _request(con, 1, "key-0001")
        _log(con, 1, 1, 7, "print")
        con.commit()
        for stmt in (f"UPDATE {REQUESTS} SET reason = 'x'", f"DELETE FROM {REQUESTS} WHERE id = 1",
                     f"DELETE FROM {REQUESTS}", f"UPDATE {LOG} SET action = 'reprint'", f"DELETE FROM {LOG}"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                con.execute(stmt)
            con.rollback()
        for bad in (lambda: _request(con, 2, "key-0001"),                       # key used once only
                    lambda: _request(con, 3, "key-0003", kind="other"),
                    lambda: _request(con, 4, "key-0004", kind="test", count=2),
                    lambda: _request(con, 5, "key-0005", count=0),
                    lambda: _request(con, 6, "key-0006", count=201)):
            with pytest.raises(sqlite3.IntegrityError):
                bad()
            con.rollback()
        _request(con, 7, "key-0007")
        _request(con, 8, "key-0008", kind="test")
        con.commit()
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            _log(con, 7, 1, 7, "print")                                         # a second first print of item 7
        con.rollback()
        _log(con, 7, 1, 7, "reprint")                                          # a reprint is fine
        con.commit()
        for bad in (lambda: _log(con, 7, 1, 8, "reprint"),                      # position reused
                    lambda: _log(con, 7, 2, 7, "reprint"),                      # same item twice in a request
                    lambda: _log(con, 7, 3, 9, "test"),
                    lambda: _log(con, 7, 0, 9, "print")):
            with pytest.raises(sqlite3.IntegrityError):
                bad()
            con.rollback()
        assert con.execute(f"SELECT count(*) FROM {LOG}").fetchone() == (2,)
        con.close()

        r = alembic_run(db, "downgrade", BEFORE)                      # history exists
        assert r.returncode != 0 and "Downgrade refused" in (r.stderr + r.stdout)
        con = sqlite3.connect(db)
        assert con.execute(f"SELECT count(*) FROM {REQUESTS}").fetchone() == (3,)
        assert con.execute("SELECT version_num FROM alembic_version").fetchone() == (THIS,)
        con.close()


async def test_downgrade_before_anything_is_recorded_is_clean_and_reversible():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        before = _dump(con)
        con.close()
        _alembic(db, "upgrade", THIS)
        _alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert not _objects(con, "table") and not _objects(con, "trigger") and not _objects(con, "index")
        assert _dump(con) == before
        assert {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")} >= {
            "tag_print_config_versions_no_update", "tag_print_config_versions_no_delete"}    # P3 untouched
        con.close()
        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert _objects(con, "trigger") == TRIGGERS
        con.close()


def _migration_module():
    path = BACKEND / "alembic" / "versions" / f"{THIS}_tag_print_requests_and_log.py"
    spec = importlib.util.spec_from_file_location("tag_print_requests_migration", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_model_and_migration_create_the_same_protections():
    mig = _migration_module()
    assert mig.REQUESTS_SQLITE_TRIGGERS == models.REQUESTS_SQLITE_TRIGGERS
    assert mig.REQUESTS_POSTGRESQL_TRIGGERS == models.REQUESTS_POSTGRESQL_TRIGGERS
    assert mig.LOG_SQLITE_TRIGGERS == models.LOG_SQLITE_TRIGGERS
    assert mig.LOG_POSTGRESQL_TRIGGERS == models.LOG_POSTGRESQL_TRIGGERS
    assert (mig.REQUESTS_MESSAGE, mig.LOG_MESSAGE) == (models.REQUESTS_MESSAGE, models.LOG_MESSAGE)


async def test_postgresql_sql_protects_the_history_static():
    """STATIC verification only (no PostgreSQL server is used): the migration's PostgreSQL SQL."""
    env = {**os.environ, "DATABASE_URL": "postgresql+asyncpg://offline:offline@127.0.0.1:1/offline"}
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", f"{BEFORE}:{THIS}", "--sql"], cwd=BACKEND,
                       env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]
    sql = " ".join(r.stdout.split())
    for table in NEW:
        fn = f"{table}_append_only()"
        assert re.search(rf"CREATE OR REPLACE FUNCTION {re.escape(fn)} RETURNS trigger LANGUAGE plpgsql AS \$\$ "
                         r"BEGIN RAISE EXCEPTION '[^']*append-only[^']*' USING ERRCODE = "
                         r"'integrity_constraint_violation'; END \$\$;", sql), table
        assert (f"CREATE TRIGGER {table}_no_change BEFORE UPDATE OR DELETE ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {fn};") in sql
        assert (f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
                f"FOR EACH STATEMENT EXECUTE FUNCTION {fn};") in sql
    assert "CREATE UNIQUE INDEX uq_tag_print_log_first_print ON tag_print_log (product_id) WHERE action = 'print';" in sql
    assert "CONSTRAINT uq_tag_print_requests_request_key UNIQUE (request_key)" in sql
    assert "REFERENCES tag_print_config_versions (version)" in sql and "CASCADE" not in sql.upper()
    assert sql.index(f"CREATE TABLE {LOG}") < sql.index(f"CREATE TRIGGER {LOG}_no_change") \
        < sql.index("UPDATE alembic_version") < sql.index("COMMIT;")
