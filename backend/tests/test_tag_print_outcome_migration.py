"""Migration c4f7a2e9d6b1 (Tag Printing): print handovers and outcomes.

Additive: two new append-only tables and two extra rules on the physical tables; no existing row changes and nothing
is seeded. The downgrade is refused once a handover or an outcome exists, and is clean before that. Alembic runs in
subprocesses against throw-away databases of their own.
"""
import importlib.util
import os
import subprocess
import sys

import pytest

from app.modules.tag_print import outcome_models as om
from app.modules.tag_print import p6_rules
from app.modules.tag_print.physical_models import ACCEPTANCES, LINKS, RISKS, TEST_RUNS
from tests.migration_db import (alembic, alembic_run, BACKEND, connect, contents, database_at, definition, insert,
                                IntegrityError, models_database, objects, structure)

BEFORE, THIS = "b8e3d1f5a2c7", "c4f7a2e9d6b1"


def _schema(con) -> dict:
    found = structure(con)
    return {**found.pop(""), **found}


def _rows(con) -> dict[str, list]:
    return contents(con, ("alembic_version", *om.TABLES))


def _request(con, rid: int, labels: int, kind="labels") -> None:
    insert(con, "tag_print_requests", id=rid, request_key=f"key-{rid}", request_hash="h", kind=kind, config_version=1,
           config_sha256="s", user_id=1, label_count=labels, response="{}")


def _limited_acceptance(con) -> None:
    """Raw rows as the program would have written them before this revision (their neighbours are left out)."""
    run = insert(con, TEST_RUNS, kind="full", f2="f2", lineage_id=1, outcome="passed_limited", checklist="[]")
    risk = insert(con, RISKS, decision_ref="O-9", scope="{}")
    insert(con, ACCEPTANCES, test_run_id=run, f2="f2", lineage_id=1, scope="limited", risk_acceptance_ids=f"[{risk}]")


def _link(con, rid: int, acceptance: int | None = 1) -> None:
    insert(con, LINKS, request_id=rid, acceptance_id=acceptance, lineage_id=1, guard_generation=0)


@pytest.fixture
def db():
    yield database_at(BEFORE)


def test_the_upgrade_keeps_every_row_and_adds_the_database_rules(db):
    con = connect(db)
    _limited_acceptance(con)
    _request(con, 1, 15)
    _link(con, 1)
    con.commit()
    schema, rows = _schema(con), _rows(con)
    con.close()
    alembic(db, "upgrade", THIS)
    con = connect(db)
    after = _schema(con)
    assert _rows(con) == rows and {k: after[k] for k in schema} == schema          # nothing existing was altered
    assert {n for n in after if n not in schema} == {
        *om.TABLES, *om.BACKSTOPS, *(f"{t}_{s}" for t in om.TABLES for s in ("no_change", "no_truncate")),
        *(n for n in after if n[:3] in ("pk_", "uq_", "ix_") and any(t in after[n] for t in om.TABLES))}
    assert all(con.execute(f"SELECT count(*) FROM {t}").fetchone() == (0,) for t in om.TABLES)

    # 15 labels were used before the upgrade: 5 more fit, a sixth does not; a TEST ONLY label is never counted.
    for rid, labels, kind in ((2, 6, "labels"), (3, 5, "labels"), (4, 1, "test"), (5, 1, "labels")):
        _request(con, rid, labels, kind)
    with pytest.raises(IntegrityError, match="at most 20"):
        _link(con, 2)
    _link(con, 3)
    _link(con, 4)
    with pytest.raises(IntegrityError, match="at most 20"):
        _link(con, 5)
    run = con.execute(f"SELECT test_run_id FROM {ACCEPTANCES}").fetchone()[0]
    with pytest.raises(IntegrityError, match="one acceptance only"):
        insert(con, ACCEPTANCES, test_run_id=run, f2="f2", lineage_id=1, scope="limited", risk_acceptance_ids="[1]")
    insert(con, "tag_print_post_acceptance_verifications", acceptance_id=1, results="[]", outcome="passed")
    _link(con, 5)                                                                  # the inspection passed
    con.close()


def test_the_downgrade_is_clean_before_any_record_and_refused_after(db):
    con = connect(db)
    schema = _schema(con)
    con.close()
    alembic(db, "upgrade", THIS)
    alembic(db, "downgrade", BEFORE)
    con = connect(db)
    assert _schema(con) == schema
    con.close()
    alembic(db, "upgrade", THIS)
    con = connect(db)
    _request(con, 1, 1, "test")
    insert(con, om.HANDOVERS, request_id=1, page_token="t", handed_over_by_user_id=1, handed_over_at="2026-12-20 10:00:00")
    con.commit()
    con.close()
    r = alembic_run(db, "downgrade", BEFORE)
    assert r.returncode != 0 and "Downgrade refused" in r.stderr
    con = connect(db)
    assert con.execute(f"SELECT count(*) FROM {om.HANDOVERS}").fetchone() == (1,)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone() == (THIS,)
    con.close()


def test_the_frozen_migration_sql_equals_the_models():
    spec = importlib.util.spec_from_file_location(
        "tag_print_outcomes_migration", BACKEND / "alembic" / "versions" / f"{THIS}_tag_print_outcomes.py")
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert tuple(mig.POSTGRESQL_STATEMENTS) == om.statements()
    assert mig.TABLES == om.TABLES and mig.ADDED_TO_EXISTING == om.ADDED_TO_EXISTING
    assert om.PILOT_LABELS == p6_rules.PILOT_LABELS


def test_the_model_schema_equals_the_migrated_schema(db):
    """Columns, keys, rules, indexes and triggers of the two tables: a schema built from the models is the migrated one."""
    alembic(db, "upgrade", THIS)
    migrated, built = connect(db), connect(models_database())
    try:
        for t in om.TABLES:
            assert definition(migrated, t) == definition(built, t) and objects(migrated, (t,)) == objects(built, (t,)), t
    finally:
        migrated.close(), built.close()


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
