"""Migration b8e3d1f5a2c7 (Tag Printing P5): the physical readiness gate's storage.

Additive: nine new tables, the guard row (1, 0) and triggers; no existing table or row changes
(P3 configuration versions, including schema-1 rows and their ``config_sha256``, and P4 request
history included). Nothing but the guard row is seeded: no confirmation or acceptance exists after
the upgrade, so every configuration starts BLOCKED. The downgrade is refused once any physical
record exists, and is clean before that.

Alembic runs in subprocesses against throw-away databases of their own (never the test
database, never the scratch preview database and never a business database).
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

from app.modules.tag_print import catalog, physical_models as pm
from tests.migration_db import (alembic as _alembic, alembic_run, BACKEND, connect, contents, database_at, IntegrityError,
                                neighbours, objects, tables)

BEFORE = "a4d8c2e6f9b3"
THIS = "b8e3d1f5a2c7"
NEW = (pm.GUARD, *pm.APPEND_ONLY_TABLES)

pytestmark = pytest.mark.asyncio


def _dump(con) -> dict[str, list]:
    """Every pre-existing table's rows."""
    return contents(con, ("alembic_version", *NEW))


def _objects(con, kind: str) -> set[str]:
    return tables(con) & set(NEW) if kind == "table" else set(objects(con, NEW, (kind,)))


TRIGGERS = ({f"{pm.GUARD}_protect", f"{pm.GUARD}_no_truncate"}
            | {f"{t}_{s}" for t in pm.APPEND_ONLY_TABLES for s in ("no_change", "no_truncate")}
            | {f"{t}_backstop" for t in (pm.LINKS, pm.CONFIRMATIONS, pm.ACCEPTANCES)})


def _v1_history(con) -> None:
    """A schema-1 configuration version and a P4 request that relied on it (pre-V2 history)."""
    neighbours(con)
    cfg = catalog.default_config()
    cfg["schema"] = 1
    cfg["physical"] = {"label_width_mm": 60, "label_height_mm": 30, "flag_split_mm": 30, "gap_mm": 3,
                       "offset_x_mm": 0, "offset_y_mm": 0}
    con.execute("INSERT INTO tag_print_config_versions (version, base_version, config_schema, config, "
                "config_sha256, saved_by_user_id) VALUES (1, 0, 1, ?, ?, 1)", (json.dumps(cfg), catalog.sha256(cfg)))
    con.execute("INSERT INTO tag_print_requests (id, request_key, request_hash, kind, config_version, config_sha256, "
                "user_id, label_count, response) VALUES (1, 'key-v1-0001', 'h', 'labels', 1, ?, 1, 1, '{}')",
                (catalog.sha256(cfg),))
    con.execute("INSERT INTO tag_print_log (request_id, position, product_id, tag_number, action, printed_values) "
                "VALUES (1, 1, 7, 'T', 'print', '{}')")
    con.commit()


def _confirmation(con, cid=1) -> None:
    con.execute(f"INSERT INTO {pm.CONFIRMATIONS} (id, lineage_id, kind, config_version, config_schema, f1v, f1e, "
                "confirmed_values, limit_basis, basis, estimated_keys, acknowledgement, entered_by_user_id, entered_at, "
                "confirmed_by_user_id, confirmed_at, guard_generation) VALUES (?, ?, 'initial', 1, 2, 'v', 'e', '{}', "
                "'{}', 'measured', '[]', 'a', 1, '2026-12-17 10:00:00', 1, '2026-12-17 10:00:00', 0)", (cid, cid))


async def test_upgrade_is_additive_seeds_only_the_guard_and_protects_the_records():
    db = database_at(BEFORE)
    con = connect(db)
    _v1_history(con)
    before = _dump(con)
    sha_before = con.execute("SELECT config_sha256, config FROM tag_print_config_versions").fetchall()
    con.close()

    _alembic(db, "upgrade", THIS)
    con = connect(db)
    assert _dump(con) == before                                   # nothing existing changed (P3 / P4 included)
    assert con.execute("SELECT config_sha256, config FROM tag_print_config_versions").fetchall() == sha_before
    assert _objects(con, "table") == set(NEW)
    assert _objects(con, "trigger") == TRIGGERS
    assert con.execute(f"SELECT id, state_generation FROM {pm.GUARD}").fetchall() == [(1, 0)]
    for t in pm.APPEND_ONLY_TABLES:                               # no fake P0 / P6 record: BLOCKED
        assert con.execute(f'SELECT count(*) FROM "{t}"').fetchone() == (0,), t

    for stmt, match in ((f"INSERT INTO {pm.GUARD} (id, state_generation) VALUES (2, 0)", "exactly one row"),
                        (f"DELETE FROM {pm.GUARD}", "exactly one row"),
                        (f"UPDATE {pm.GUARD} SET state_generation = -1", "exactly one row")):
        with pytest.raises(IntegrityError, match=match):
            con.execute(stmt)
        con.rollback()
    con.execute(f"UPDATE {pm.GUARD} SET state_generation = state_generation")    # the no-op lock: allowed
    con.execute(f"UPDATE {pm.GUARD} SET state_generation = state_generation + 1")
    con.rollback()
    assert con.execute(f"SELECT state_generation FROM {pm.GUARD}").fetchone() == (0,)

    _confirmation(con)
    con.commit()
    for stmt in (f"UPDATE {pm.CONFIRMATIONS} SET notes = 'x'", f"DELETE FROM {pm.CONFIRMATIONS}", f"TRUNCATE {pm.CONFIRMATIONS} CASCADE"):
        with pytest.raises(IntegrityError, match="append-only"):
            con.execute(stmt)
        con.rollback()
    with pytest.raises(IntegrityError, match="unrevoked lineage already exists"):
        _confirmation(con, 2)                                     # same F1v, second unrevoked lineage
    con.rollback()
    with pytest.raises(IntegrityError, match="generation changed"):   # stale link (backstop)
        con.execute(f"INSERT INTO {pm.LINKS} (request_id, f1v, f1e, f2, config_version, layout_sha256, "
                    "renderer_version, confirmation_id, lineage_id, guard_generation) "
                    "VALUES (1, 'v', 'e', 'f', 1, 'l', 1, 1, 1, 5)")
    con.rollback()
    con.close()

    r = alembic_run(db, "downgrade", BEFORE)                      # a physical record exists
    assert r.returncode != 0 and "Downgrade refused" in (r.stderr + r.stdout)
    con = connect(db)
    assert con.execute(f"SELECT count(*) FROM {pm.CONFIRMATIONS}").fetchone() == (1,)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone() == (THIS,)
    con.close()


async def test_downgrade_before_any_record_is_clean_and_reversible():
    db = database_at(BEFORE)
    con = connect(db)
    _v1_history(con)
    before = _dump(con)
    con.close()
    _alembic(db, "upgrade", THIS)
    _alembic(db, "downgrade", BEFORE)
    con = connect(db)
    assert not _objects(con, "table") and not _objects(con, "trigger")
    assert _dump(con) == before
    assert set(objects(con, kinds=("trigger",))) >= {
        "tag_print_requests_no_change", "tag_print_log_no_change", "tag_print_config_versions_no_change"}
    con.close()
    _alembic(db, "upgrade", THIS)
    con = connect(db)
    assert _objects(con, "trigger") == TRIGGERS
    assert con.execute(f"SELECT id, state_generation FROM {pm.GUARD}").fetchall() == [(1, 0)]
    con.close()


def _migration_module():
    path = BACKEND / "alembic" / "versions" / f"{THIS}_tag_print_physical_gate.py"
    spec = importlib.util.spec_from_file_location("tag_print_physical_migration", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_the_frozen_migration_sql_equals_the_models():
    mig = _migration_module()
    assert mig.GUARD_SEED == pm.GUARD_SEED
    assert tuple(mig.POSTGRESQL_STATEMENTS) == pm.statements()
    assert set(mig.RECORD_TABLES) == set(pm.APPEND_ONLY_TABLES)
    assert set(mig.DROP_ORDER) == set(NEW)


async def test_postgresql_sql_static():
    """The migration's SQL, rendered offline."""
    env = {**os.environ, "DATABASE_URL": "postgresql+asyncpg://offline:offline@127.0.0.1:1/offline"}
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", f"{BEFORE}:{THIS}", "--sql"], cwd=BACKEND,
                       env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]
    sql = " ".join(r.stdout.split())
    assert "INSERT INTO tag_print_physical_guard (id, state_generation) VALUES (1, 0);" in sql
    assert f"CREATE TRIGGER {pm.GUARD}_no_truncate BEFORE TRUNCATE ON {pm.GUARD}" in sql
    for t in pm.APPEND_ONLY_TABLES:
        assert f"CREATE TRIGGER {t}_no_change BEFORE UPDATE OR DELETE ON {t}" in sql, t
        assert f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}" in sql, t
    for fn in pm.BACKSTOP_FUNCTIONS:
        assert f"CREATE OR REPLACE FUNCTION {fn}() RETURNS trigger LANGUAGE plpgsql" in sql, fn
    assert "json_array_elements_text(NEW.risk_acceptance_ids)" in sql
    assert "CASCADE" not in sql.upper()
    assert sql.index(f"CREATE TABLE {pm.LINKS}") < sql.index(f"CREATE TRIGGER {pm.LINKS}_backstop") \
        < sql.index("UPDATE alembic_version") < sql.index("COMMIT;")
