"""Migration e2b7f4c9a1d6 (login safety, owner approval 2026-12-28): new empty tables, no login, password or permission changes, it
goes back to exactly what was there, and it refuses while somebody has a second step. SQLite here; test_gst_migration_postgres.py
runs the same steps on PostgreSQL."""
import sqlite3

import pytest

from tests.migration_db import alembic_run, database_at, insert, migration
from tests.test_instance_migration import tools

BEFORE, THIS = "a3c9e5d1b7f4", "e2b7f4c9a1d6"
M = migration(THIS)
STEP = ("INSERT INTO user_second_step (user_id, secret_encrypted, key_version, confirmed_at, recovery_codes) "
        "VALUES (1, 'x', 1, {confirmed}, '[]')")


def fill_records(add) -> None:
    add("roles", name="Admin", is_superuser="1")
    for name in ("admin", "left"):
        add("users", username=name, password_hash=f"hash of {name}", full_name=name, is_active="1", role_id=1)


def logins_stay_and_everything_goes_back(run, step, same) -> None:
    same()
    for _ in range(2):
        assert step("upgrade", THIS) == ""
        assert [(u, h, bool(m)) for u, h, m in run("SELECT username, password_hash, must_change_password FROM users ORDER BY id")] == [
            ("admin", "hash of admin", False), ("left", "hash of left", False)]
        for table in M.NEW_TABLES:
            assert run(f"SELECT count(*) FROM {table}") == [(0,)]
        run(STEP.format(confirmed="NULL"))                                   # begun and never confirmed: no obstacle
        assert step("downgrade", BEFORE) == ""
        assert same()


def a_second_step_refuses_the_downgrade(run, step, same) -> None:
    assert step("upgrade", THIS) == ""
    run(STEP.format(confirmed="'2026-12-28 10:00:00'"))
    same()
    error = step("downgrade", BEFORE)
    assert "nothing was changed" in error and "1 person(s) have a second step" in error, error[-1500:]
    assert same()
    run("DELETE FROM user_second_step")
    assert step("downgrade", BEFORE) == ""


@pytest.fixture
def shop(tmp_path):
    db = database_at(BEFORE, tmp_path / "shop.db")
    con = sqlite3.connect(db)
    fill_records(lambda table, **values: insert(con, table, **values))
    con.commit()
    con.close()
    return db


def test_logins_stay_and_everything_goes_back(shop):
    logins_stay_and_everything_goes_back(*tools(shop))
    assert alembic_run(shop, "upgrade", "head").returncode == 0


def test_a_second_step_refuses_the_downgrade(shop):
    a_second_step_refuses_the_downgrade(*tools(shop))
