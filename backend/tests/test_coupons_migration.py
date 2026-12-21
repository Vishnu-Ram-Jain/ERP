"""The Coupon Code migrations (ERP-DEV-093): a7e2c9f4b1d6 (six tables) and d4b8f1c6a3e9 (coupon_redemptions). Only new
tables; every existing row and table definition identical after upgrade, downgrade and upgrade again; the same triggers
and indexes as the models; downgrade refused once there is something to lose. Throw-away files, never a developer
database."""
import sqlite3
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine

import app.main  # noqa: F401  (registers every model)
from app.core.database import Base
from app.modules.coupons.models import TABLES as ALL_TABLES
from tests.migration_db import alembic, alembic_run, database_at, insert
from tests.test_sales_enhancements_migration import _seed

BEFORE, THIS, USES = "f3c6a9d2e7b4", "a7e2c9f4b1d6", "d4b8f1c6a3e9"
REDEMPTIONS = "coupon_redemptions"
TABLES = tuple(t for t in ALL_TABLES if t != REDEMPTIONS)                    # what a7e2c9f4b1d6 creates


def _state(con, new=TABLES) -> dict:
    """Every table's definition and rows, except the new ones and Alembic's own."""
    out = {}
    for name, sql in con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'").fetchall():
        if name not in new and name != "alembic_version":
            out[name] = (sql, con.execute(f'SELECT * FROM "{name}"').fetchall())
    return out


def _coupon_objects(con, tables=TABLES) -> dict[str, str]:
    marks = ", ".join("?" for _ in tables)
    return {n: " ".join((sql or "").split()) for n, sql in con.execute(
        f"SELECT name, sql FROM sqlite_master WHERE tbl_name IN ({marks}) AND type IN ('trigger', 'index') "
        "AND sql IS NOT NULL", tables)}


def _models_objects(folder: str, tables) -> dict[str, str]:
    """The triggers and indexes the models themselves create."""
    built = Path(folder) / "models.db"
    engine = create_engine(f"sqlite:///{built}")
    Base.metadata.create_all(engine)
    engine.dispose()
    con = sqlite3.connect(built)
    try:
        return _coupon_objects(con, tables)
    finally:
        con.close()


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
        assert set(TABLES) <= names and REDEMPTIONS not in names             # that one is the next migration
        assert all(con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0 for t in TABLES)
        migrated = _coupon_objects(con)
        perm = insert(con, "permissions", code="coupon:read", module="coupons", description="View")
        con.execute("INSERT INTO user_permissions (user_id, permission_id) VALUES (?, ?)", (user, perm))
        con.commit()
        con.close()

        # The migration's triggers and indexes are the models' ones.
        assert _models_objects(tmp, TABLES) == migrated
        assert len([n for n in migrated if n.endswith("_no_delete")]) == 6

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


def test_the_redemptions_table_is_additive_and_reversible_until_a_coupon_was_used():
    with tempfile.TemporaryDirectory() as tmp:
        db = database_at(THIS, Path(tmp) / "mig.db")
        con = sqlite3.connect(db)
        ids = _seed(con)                                                     # a shop with a bill
        role = insert(con, "roles", name="Mig Admin")
        user = insert(con, "users", username="mig-redeem", role_id=role, is_active=1, is_deleted=0)
        fmt = insert(con, "coupon_format_versions", version=1, prefix="SLV", random_length=8, charset="mixed",
                     separator="-", group_size=4, saved_by=user)
        lot = insert(con, "coupon_lots", lot_no="CL001", branch_id=ids["branch"], quantity=1, format_version_id=fmt,
                     idempotency_key="k", request_hash="h", created_by=user)
        terms = insert(con, "coupon_lot_terms", lot_id=lot, version=1, amount=500, valid_from="2026-12-01",
                       valid_until="2026-12-31", created_by=user)
        coupon = insert(con, "coupons", lot_id=lot, serial=1, terms_id=terms, code="SLV-AAAA-BBBB", code_key="SLVAAAABBBB",
                        print_state="unprinted")
        con.commit()
        new = (REDEMPTIONS,)
        before = _state(con, new)
        assert before["sales"][1] and before["coupons"][1]
        sale, customer = con.execute("SELECT id, customer_id FROM sales WHERE customer_id IS NOT NULL").fetchone()
        con.close()

        alembic(db, "upgrade", USES)
        con = sqlite3.connect(db)
        assert _state(con, new) == before
        assert con.execute(f"SELECT count(*) FROM {REDEMPTIONS}").fetchone()[0] == 0
        assert _coupon_objects(con, new) == _models_objects(tmp, new)
        perm = insert(con, "permissions", code="coupon:redeem", module="coupons", description="Use")
        con.execute("INSERT INTO user_permissions (user_id, permission_id) VALUES (?, ?)", (user, perm))
        con.commit()
        con.close()

        alembic(db, "downgrade", THIS)
        con = sqlite3.connect(db)
        assert _state(con, new) == before                                    # the permission and its grant are gone too
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name LIKE '%coupon_redemptions%'").fetchall()
        con.close()

        alembic(db, "upgrade", USES)
        con = sqlite3.connect(db)
        insert(con, REDEMPTIONS, coupon_id=coupon, sale_id=sale, amount=500, eligible_amount=5000, customer_id=customer,
               redeemed_by=user)
        con.commit()
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        con.close()
        r = alembic_run(db, "downgrade", THIS)
        assert r.returncode != 0 and "Downgrade refused" in r.stderr
        con = sqlite3.connect(db)
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == USES
        assert con.execute(f"SELECT sale_id FROM {REDEMPTIONS}").fetchall() == [(sale,)]
        assert _state(con, new) == before
        con.close()
