"""Migration a7e2c9f4b1d6 (Coupon Code, ERP-DEV-093): six additive tables; every existing row and table definition
identical after upgrade, downgrade and upgrade again; the same triggers and tables as the models; downgrade refused
once a lot exists. Runs on throw-away files of its own, never a developer database."""
import sqlite3
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine

import app.main  # noqa: F401  (registers every model)
from app.core.database import Base
from app.modules.coupons.models import TABLES
from tests.migration_db import alembic, alembic_run, database_at, insert
from tests.test_sales_enhancements_migration import _seed

BEFORE, THIS = "f3c6a9d2e7b4", "a7e2c9f4b1d6"


def _state(con) -> dict:
    """Every table's definition and rows, except the new ones and Alembic's own."""
    out = {}
    for name, sql in con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'").fetchall():
        if name not in TABLES and name != "alembic_version":
            out[name] = (sql, con.execute(f'SELECT * FROM "{name}"').fetchall())
    return out


def _coupon_objects(con) -> dict[str, str]:
    marks = ", ".join("?" for _ in TABLES)
    return {n: " ".join((sql or "").split()) for n, sql in con.execute(
        f"SELECT name, sql FROM sqlite_master WHERE tbl_name IN ({marks}) AND type IN ('trigger', 'index') "
        "AND sql IS NOT NULL", TABLES)}


def test_upgrade_is_additive_and_reversible_until_a_lot_exists():
    with tempfile.TemporaryDirectory() as tmp:
        db = database_at(BEFORE, Path(tmp) / "mig.db")
        con = sqlite3.connect(db)
        ids = _seed(con)                                                     # a shop with a bill
        role = insert(con, "roles", name="Mig Admin")
        user = insert(con, "users", username="mig-coupon", role_id=role, is_active=1, is_deleted=0)
        con.commit()
        before = _state(con)
        assert before["sales"][1] and before["products"][1]
        con.close()

        alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert _state(con) == before
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert set(TABLES) <= names and "coupon_redemptions" not in names    # that one is phase 9
        assert all(con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0 for t in TABLES)
        migrated = _coupon_objects(con)
        perm = insert(con, "permissions", code="coupon:read", module="coupons", description="View")
        con.execute("INSERT INTO user_permissions (user_id, permission_id) VALUES (?, ?)", (user, perm))
        con.commit()
        con.close()

        # The migration's triggers and indexes are the models' ones.
        built = Path(tmp) / "models.db"
        engine = create_engine(f"sqlite:///{built}")
        Base.metadata.create_all(engine)
        engine.dispose()
        con = sqlite3.connect(built)
        assert _coupon_objects(con) == migrated and len([n for n in migrated if n.endswith("_no_delete")]) == 6
        con.close()

        alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert _state(con) == before                                         # the permission and its grant are gone too
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'coupon%'").fetchall()
        con.close()

        alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        fmt = insert(con, "coupon_format_versions", version=1, prefix="SLV", random_length=8, charset="mixed",
                     separator="-", group_size=4, saved_by=user)
        insert(con, "coupon_lots", lot_no="CL001", branch_id=ids["branch"], quantity=1, format_version_id=fmt,
               idempotency_key="k", request_hash="h", created_by=user)
        con.commit()
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        con.close()
        r = alembic_run(db, "downgrade", BEFORE)
        assert r.returncode != 0 and "Downgrade refused" in r.stderr
        con = sqlite3.connect(db)
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == THIS
        assert con.execute("SELECT lot_no FROM coupon_lots").fetchall() == [("CL001",)]
        assert _state(con) == before
        with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
            con.execute("DELETE FROM coupon_lots")
        con.close()
