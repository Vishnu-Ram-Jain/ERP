"""Migration c4f7a2e9d6b1 (Tag Printing): print handovers and outcomes.

Additive: two new append-only tables and two extra rules on the physical tables; no existing row changes and nothing
is seeded. The downgrade is refused once a handover or an outcome exists, and is clean before that. Alembic runs in
subprocesses against throw-away SQLite files of their own; PostgreSQL is checked statically only (NOT_RUN live).
"""
import importlib.util
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from app.modules.tag_print import outcome_models as om
from app.modules.tag_print import p6_rules
from app.modules.tag_print.physical_models import ACCEPTANCES, LINKS, RISKS, TEST_RUNS
from tests.migration_db import BACKEND, alembic, alembic_run, database_at, insert

BEFORE, THIS = "b8e3d1f5a2c7", "c4f7a2e9d6b1"


def _schema(con) -> dict[str, str]:
    return dict(con.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'alembic%'"))


def _rows(con) -> dict[str, list]:
    names = [n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'alembic%' "
                                       "AND name NOT LIKE 'sqlite_%'") if n not in om.TABLES]
    return {n: con.execute(f'SELECT * FROM "{n}" ORDER BY rowid').fetchall() for n in names}


def _request(con, rid: int, labels: int, kind="labels") -> None:
    insert(con, "tag_print_requests", id=rid, request_key=f"key-{rid}", request_hash="h", kind=kind, config_version=1,
           config_sha256="s", user_id=1, label_count=labels, response="{}")


def _limited_acceptance(con) -> None:
    """Raw rows as the program would have written them before this revision (foreign keys are not enforced here)."""
    run = insert(con, TEST_RUNS, kind="full", f2="f2", lineage_id=1, outcome="passed_limited", checklist="[]")
    risk = insert(con, RISKS, decision_ref="O-9", scope="{}")
    insert(con, ACCEPTANCES, test_run_id=run, f2="f2", lineage_id=1, scope="limited", risk_acceptance_ids=f"[{risk}]")


def _link(con, rid: int, acceptance: int | None = 1) -> None:
    insert(con, LINKS, request_id=rid, acceptance_id=acceptance, lineage_id=1, guard_generation=0)


@pytest.fixture
def db():
    with tempfile.TemporaryDirectory() as tmp:
        yield database_at(BEFORE, Path(tmp) / "mig.db")


def test_the_upgrade_keeps_every_row_and_adds_the_database_rules(db):
    con = sqlite3.connect(db)
    _limited_acceptance(con)
    _request(con, 1, 15)
    _link(con, 1)
    con.commit()
    schema, rows = _schema(con), _rows(con)
    con.close()
    alembic(db, "upgrade", THIS)
    con = sqlite3.connect(db)
    after = _schema(con)
    assert _rows(con) == rows and {k: after[k] for k in schema} == schema          # nothing existing was altered
    assert {n for n in after if n not in schema} == {
        *om.TABLES, *om.BACKSTOPS, *(f"{t}_{s}" for t in om.TABLES for s in ("no_update", "no_delete"))}
    assert all(con.execute(f"SELECT count(*) FROM {t}").fetchone() == (0,) for t in om.TABLES)

    # 15 labels were used before the upgrade: 5 more fit, a sixth does not; a TEST ONLY label is never counted.
    for rid, labels, kind in ((2, 6, "labels"), (3, 5, "labels"), (4, 1, "test"), (5, 1, "labels")):
        _request(con, rid, labels, kind)
    with pytest.raises(sqlite3.IntegrityError, match="at most 20"):
        _link(con, 2)
    _link(con, 3)
    _link(con, 4)
    with pytest.raises(sqlite3.IntegrityError, match="at most 20"):
        _link(con, 5)
    run = con.execute(f"SELECT test_run_id FROM {ACCEPTANCES}").fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError, match="one acceptance only"):
        insert(con, ACCEPTANCES, test_run_id=run, f2="f2", lineage_id=1, scope="limited", risk_acceptance_ids="[1]")
    insert(con, "tag_print_post_acceptance_verifications", acceptance_id=1, results="[]", outcome="passed")
    _link(con, 5)                                                                  # the inspection passed
    con.close()


def test_the_downgrade_is_clean_before_any_record_and_refused_after(db):
    con = sqlite3.connect(db)
    schema = _schema(con)
    con.close()
    alembic(db, "upgrade", THIS)
    alembic(db, "downgrade", BEFORE)
    con = sqlite3.connect(db)
    assert _schema(con) == schema
    con.close()
    alembic(db, "upgrade", THIS)
    con = sqlite3.connect(db)
    _request(con, 1, 1, "test")
    insert(con, om.HANDOVERS, request_id=1, page_token="t", handed_over_by_user_id=1, handed_over_at="2026-12-20 10:00:00")
    con.commit()
    con.close()
    r = alembic_run(db, "downgrade", BEFORE)
    assert r.returncode != 0 and "Downgrade refused" in r.stderr
    con = sqlite3.connect(db)
    assert con.execute(f"SELECT count(*) FROM {om.HANDOVERS}").fetchone() == (1,)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone() == (THIS,)
    con.close()


def test_the_frozen_migration_sql_equals_the_models():
    spec = importlib.util.spec_from_file_location(
        "tag_print_outcomes_migration", BACKEND / "alembic" / "versions" / f"{THIS}_tag_print_outcomes.py")
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert tuple(mig.SQLITE_STATEMENTS) == om.sqlite_statements()
    assert tuple(mig.POSTGRESQL_STATEMENTS) == om.postgresql_statements()
    assert mig.TABLES == om.TABLES and mig.ADDED_TO_EXISTING == om.ADDED_TO_EXISTING
    assert om.PILOT_LABELS == p6_rules.PILOT_LABELS


def test_the_model_schema_equals_the_migrated_schema(db):
    """Columns, keys and constraints of the two tables: a schema built from the models is the migrated one."""
    from sqlalchemy import create_engine, inspect
    import app.main  # noqa: F401
    from app.core.database import Base
    alembic(db, "upgrade", THIS)
    built = create_engine("sqlite://")
    migrated = create_engine(f"sqlite:///{db}")
    try:
        with built.connect() as con:
            Base.metadata.create_all(con)
            a, b = inspect(con), inspect(migrated)
            for t in om.TABLES:
                def shape(i):
                    cols = [(c["name"], str(c["type"]), c["nullable"], c["primary_key"]) for c in i.get_columns(t)]
                    checks = sorted((c["name"], c["sqltext"]) for c in i.get_check_constraints(t))
                    keys = sorted((f["constrained_columns"], f["referred_table"]) for f in i.get_foreign_keys(t))
                    return cols, checks, keys
                assert shape(a) == shape(b), t
    finally:
        built.dispose()
        migrated.dispose()


def test_postgresql_sql_static():
    env = {**os.environ, "DATABASE_URL": "postgresql+asyncpg://offline:offline@127.0.0.1:1/offline"}
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", f"{BEFORE}:{THIS}", "--sql"], cwd=BACKEND, env=env,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]
    sql = " ".join(r.stdout.split())
    for t in om.TABLES:
        assert f"CREATE TRIGGER {t}_no_change BEFORE UPDATE OR DELETE ON {t}" in sql
        assert f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}" in sql
    for name, (table, _) in om.BACKSTOPS.items():
        assert f"CREATE TRIGGER {name} BEFORE INSERT ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()" in sql
    assert "ALTER TABLE" not in sql and "CASCADE" not in sql.upper()
