"""Migration e5a2c8f1d7b3 (WhatsApp invoice sending, owner decisions D1-D16, 2026-12-22).

Only new tables: every existing table definition and row identical after upgrade, downgrade and upgrade again; the
same triggers and indexes as the models; the database refuses deleting history or changing a saved number; downgrade
refused once there is something to lose. Throw-away files, never a developer database."""
import sqlite3
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine

import app.main  # noqa: F401  (registers every model)
from app.core.database import Base
from app.modules.whatsapp import models as wa_models
from tests.migration_db import alembic, alembic_run, insert
from tests.test_sales_enhancements_migration import _seed

BEFORE, THIS = "c4e7a1d9b2f6", "e5a2c8f1d7b3"
TABLES = wa_models.TABLES


def _state(con) -> dict:
    out = {}
    for name, sql in con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'").fetchall():
        if name not in TABLES and name != "alembic_version":
            out[name] = (sql, con.execute(f'SELECT * FROM "{name}"').fetchall())
    return out


def _objects(con) -> dict[str, str]:
    marks = ", ".join("?" for _ in TABLES)
    return {n: " ".join((sql or "").split()) for n, sql in con.execute(
        f"SELECT name, sql FROM sqlite_master WHERE tbl_name IN ({marks}) AND type IN ('trigger', 'index') "
        "AND sql IS NOT NULL", TABLES)}


def _tables(con) -> dict[str, str]:
    marks = ", ".join("?" for _ in TABLES)
    return {n: " ".join(sql.split()) for n, sql in con.execute(
        f"SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name IN ({marks})", TABLES)}


def _models_db(folder: str) -> sqlite3.Connection:
    built = Path(folder) / "models.db"
    engine = create_engine(f"sqlite:///{built}")
    Base.metadata.create_all(engine)
    engine.dispose()
    return sqlite3.connect(built)


def test_the_migration_triggers_are_a_frozen_copy_of_the_models():
    from importlib import util
    spec = util.spec_from_file_location("m", Path(__file__).parents[1] / "alembic" / "versions"
                                        / "e5a2c8f1d7b3_whatsapp_invoice_sending.py")
    mig = util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    for dialect in ("sqlite", "postgresql"):
        for table in TABLES:
            assert mig._statements(dialect, table) == wa_models.statements(dialect, table), (dialect, table)


def test_upgrade_is_additive_guarded_and_reversible_until_something_is_recorded():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        alembic(db, "upgrade", BEFORE)
        con = sqlite3.connect(db)
        ids = _seed(con)                                                     # a shop with a customer bill
        role = insert(con, "roles", name="Mig Admin")
        user = insert(con, "users", username="mig-whatsapp", role_id=role, is_active=1, is_deleted=0)
        con.commit()
        before = _state(con)
        assert before["sales"][1] and before["customers"][1]
        customer = con.execute("SELECT customer_id FROM sales WHERE id = ?", (ids["sale"],)).fetchone()[0]
        con.close()

        alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert _state(con) == before                                         # nothing existing changed
        assert all(con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0 for t in TABLES)
        migrated, migrated_tables = _objects(con), _tables(con)
        perm = insert(con, "permissions", code="whatsapp:send", module="whatsapp", description="Send")
        con.execute("INSERT INTO user_permissions (user_id, permission_id) VALUES (?, ?)", (user, perm))
        con.execute("INSERT INTO role_permissions (role_id, permission_id) VALUES (?, ?)", (role, perm))
        con.commit()
        con.close()

        built = _models_db(tmp)
        try:
            assert _objects(built) == migrated                               # the same triggers and indexes
            assert set(_tables(built)) == set(migrated_tables) == set(TABLES)
        finally:
            built.close()
        assert len([n for n in migrated if n.endswith("_no_delete")]) == len(wa_models.NO_DELETE)

        alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert _state(con) == before                                         # the permission and its grants too
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name LIKE '%whatsapp%'").fetchall()
        con.close()

        alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        con.execute("PRAGMA foreign_keys = ON")
        number = insert(con, "customer_whatsapp_numbers", customer_id=customer, number_e164="+919848012345",
                        no_whatsapp=0, source="customer_created", is_current=1, set_by=user, end_reason="")
        con.commit()
        with pytest.raises(sqlite3.IntegrityError):                          # a second current number
            insert(con, "customer_whatsapp_numbers", customer_id=customer, number_e164="+919848012346",
                   no_whatsapp=0, source="customer_profile", is_current=1, set_by=user, end_reason="")
        with pytest.raises(sqlite3.IntegrityError):                          # not an E.164 number
            insert(con, "customer_whatsapp_numbers", customer_id=customer, number_e164="9848012345",
                   no_whatsapp=0, source="customer_profile", is_current=0, set_by=user,
                   ended_by=user, ended_at="2026-12-22 10:00:00", end_reason="corrected")
        with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
            con.execute("UPDATE customer_whatsapp_numbers SET number_e164 = '+919848099999' WHERE id = ?", (number,))
        with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
            con.execute("DELETE FROM customer_whatsapp_numbers")
        # Ending the current number is allowed (that is how a correction keeps the history).
        con.execute("UPDATE customer_whatsapp_numbers SET is_current = 0, ended_by = ?, "
                    "ended_at = '2026-12-22 10:00:00', end_reason = 'corrected' WHERE id = ?", (user, number))
        con.commit()
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        con.close()

        r = alembic_run(db, "downgrade", BEFORE)
        assert r.returncode != 0 and "Downgrade refused" in r.stderr
        con = sqlite3.connect(db)
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == THIS
        assert con.execute("SELECT count(*) FROM customer_whatsapp_numbers").fetchone()[0] == 1
        assert _state(con) == before
        con.close()


def test_a_message_keeps_its_facts_and_one_in_flight_attempt_per_bill():
    with tempfile.TemporaryDirectory() as tmp:
        con = _models_db(tmp)
        try:
            sale = _seed(con)["sale"]
            cust = con.execute("SELECT customer_id FROM sales WHERE id = ?", (sale,)).fetchone()[0]
            role = insert(con, "roles", name="R")
            user = insert(con, "users", username="u", role_id=role, is_active=1, is_deleted=0)

            def message(key, status="pending", **extra):
                return insert(con, "whatsapp_messages", sale_id=sale, bill_no="S1", customer_id=cust,
                              customer_name="C", recipient_e164="+919848012345", recipient_source="registered_mobile",
                              kind="send", template_name="t", template_language="en", status=status,
                              requested_by=user, idempotency_key=key, request_hash="h" * 64, **extra)

            first = message("k1")
            con.commit()
            with pytest.raises(sqlite3.IntegrityError):                          # a second attempt in flight
                message("k2", "rendering")
            con.execute("UPDATE whatsapp_messages SET status = 'accepted', provider_message_id = 'wamid.1' "
                        "WHERE id = ?", (first,))
            message("k3")                                                        # the next one may start
            for column, value in (("recipient_e164", "'+919848000000'"), ("provider_message_id", "'wamid.2'"),
                                  ("idempotency_key", "'other'")):
                with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
                    con.execute(f"UPDATE whatsapp_messages SET {column} = {value} WHERE id = ?", (first,))
            with pytest.raises(sqlite3.IntegrityError):                          # failed needs its stage
                con.execute("UPDATE whatsapp_messages SET status = 'failed' WHERE id = ?", (first,))
            with pytest.raises(sqlite3.IntegrityError):                          # a retry names its origin
                insert(con, "whatsapp_messages", sale_id=sale, bill_no="S1", customer_id=cust, customer_name="C",
                       recipient_e164="+919848012345", recipient_source="entered", kind="retry", template_name="t",
                       template_language="en", status="failed", failure_stage="send", requested_by=user,
                       idempotency_key="k4", request_hash="h" * 64)
            with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
                con.execute("DELETE FROM whatsapp_messages")
            insert(con, "whatsapp_status_events", message_id=first, provider_message_id="wamid.1", status="delivered")
            with pytest.raises(sqlite3.IntegrityError):                          # the same status twice
                insert(con, "whatsapp_status_events", message_id=first, provider_message_id="wamid.1",
                       status="delivered")
            with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
                con.execute("UPDATE whatsapp_status_events SET status = 'read'")
            with pytest.raises(sqlite3.IntegrityError):                          # only one settings row
                insert(con, "whatsapp_settings", id=2)
        finally:
            con.close()
