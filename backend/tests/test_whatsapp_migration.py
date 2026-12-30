"""Migration e5a2c8f1d7b3 (WhatsApp invoice sending, owner decisions D1-D16, 2026-12-22).

Only new tables: every existing table definition and row identical after upgrade, downgrade and upgrade again; the
same triggers and indexes as the models; the database refuses deleting history or changing a saved number; downgrade
refused once there is something to lose. Throw-away files, never a developer database."""

import pytest

from app.modules.whatsapp import models as wa_models
from tests.migration_db import (alembic, alembic_run, connect, contents, database_at, definition, insert, IntegrityError,
                                migration, models_database, objects, problems, structure, tables)
from tests.test_sales_enhancements_migration import _seed

BEFORE, THIS = "c4e7a1d9b2f6", "e5a2c8f1d7b3"
TABLES = wa_models.TABLES


def _state(con) -> dict:
    """Everything that is not of this release."""
    without = ("alembic_version", *TABLES)
    return {"records": contents(con, without), "structure": structure(con, without)}


def test_the_migration_triggers_are_a_frozen_copy_of_the_models():
    mig = migration(THIS)
    for table in TABLES:
        assert mig._statements("postgresql", table) == wa_models.statements(table), table


def test_upgrade_is_additive_guarded_and_reversible_until_something_is_recorded():
    db = database_at(BEFORE)
    con = connect(db)
    ids = _seed(con)                                                     # a shop with a customer bill
    role = insert(con, "roles", name="Mig Admin")
    user = insert(con, "users", username="mig-whatsapp", role_id=role, is_active=1, is_deleted=0)
    con.commit()
    before = _state(con)
    assert before["records"]["sales"] and before["records"]["customers"]
    customer = con.execute("SELECT customer_id FROM sales WHERE id = ?", (ids["sale"],)).fetchone()[0]
    con.close()

    alembic(db, "upgrade", THIS)
    con = connect(db)
    assert _state(con) == before                                         # nothing existing changed
    assert all(con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0 for t in TABLES)
    migrated = {t: (definition(con, t), objects(con, (t,))) for t in TABLES}
    perm = insert(con, "permissions", code="whatsapp:send", module="whatsapp", description="Send")
    con.execute("INSERT INTO user_permissions (user_id, permission_id) VALUES (?, ?)", (user, perm))
    con.execute("INSERT INTO role_permissions (role_id, permission_id) VALUES (?, ?)", (role, perm))
    con.commit()
    con.close()

    built = connect(models_database())
    try:                                                                 # the same columns, rules, triggers and indexes
        assert {t: (definition(built, t), objects(built, (t,))) for t in TABLES} == migrated
    finally:
        built.close()
    assert len([n for _, found in migrated.values() for n in found if n.endswith("_no_delete")]) == len(wa_models.NO_DELETE)

    alembic(db, "downgrade", BEFORE)
    con = connect(db)
    assert _state(con) == before                                         # the permission and its grants too
    assert not [n for n in (*tables(con), *objects(con)) if "whatsapp" in n]
    assert con.execute("SELECT count(*) FROM pg_proc WHERE proname LIKE '%whatsapp%'").fetchone() == (0,)
    con.close()

    alembic(db, "upgrade", THIS)
    con = connect(db)
    number = insert(con, "customer_whatsapp_numbers", customer_id=customer, number_e164="+919848012345",
                    no_whatsapp=0, source="customer_created", is_current=1, set_by=user, end_reason="")
    con.commit()
    with pytest.raises(IntegrityError):                          # a second current number
        insert(con, "customer_whatsapp_numbers", customer_id=customer, number_e164="+919848012346",
               no_whatsapp=0, source="customer_profile", is_current=1, set_by=user, end_reason="")
    with pytest.raises(IntegrityError):                          # not an E.164 number
        insert(con, "customer_whatsapp_numbers", customer_id=customer, number_e164="9848012345",
               no_whatsapp=0, source="customer_profile", is_current=0, set_by=user,
               ended_by=user, ended_at="2026-12-22 10:00:00", end_reason="corrected")
    with pytest.raises(IntegrityError, match="cannot be changed"):
        con.execute("UPDATE customer_whatsapp_numbers SET number_e164 = '+919848099999' WHERE id = ?", (number,))
    with pytest.raises(IntegrityError, match="cannot be deleted"):
        con.execute("DELETE FROM customer_whatsapp_numbers")
    # Ending the current number is allowed (that is how a correction keeps the history).
    con.execute("UPDATE customer_whatsapp_numbers SET is_current = false, ended_by = ?, "
                "ended_at = '2026-12-22 10:00:00', end_reason = 'corrected' WHERE id = ?", (user, number))
    con.commit()
    assert problems(con) == []
    con.close()

    r = alembic_run(db, "downgrade", BEFORE)
    assert r.returncode != 0 and "Downgrade refused" in r.stderr
    con = connect(db)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == THIS
    assert con.execute("SELECT count(*) FROM customer_whatsapp_numbers").fetchone()[0] == 1
    assert _state(con) == before
    con.close()


def test_a_message_keeps_its_facts_and_one_in_flight_attempt_per_bill():
    con = connect(models_database())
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
        with pytest.raises(IntegrityError):                          # a second attempt in flight
            message("k2", "rendering")
        con.execute("UPDATE whatsapp_messages SET status = 'accepted', provider_message_id = 'wamid.1' "
                    "WHERE id = ?", (first,))
        message("k3")                                                        # the next one may start
        for column, value in (("recipient_e164", "'+919848000000'"), ("provider_message_id", "'wamid.2'"),
                              ("idempotency_key", "'other'")):
            with pytest.raises(IntegrityError, match="cannot be changed"):
                con.execute(f"UPDATE whatsapp_messages SET {column} = {value} WHERE id = ?", (first,))
        with pytest.raises(IntegrityError):                          # failed needs its stage
            con.execute("UPDATE whatsapp_messages SET status = 'failed' WHERE id = ?", (first,))
        with pytest.raises(IntegrityError):                          # a retry names its origin
            insert(con, "whatsapp_messages", sale_id=sale, bill_no="S1", customer_id=cust, customer_name="C",
                   recipient_e164="+919848012345", recipient_source="entered", kind="retry", template_name="t",
                   template_language="en", status="failed", failure_stage="send", requested_by=user,
                   idempotency_key="k4", request_hash="h" * 64)
        with pytest.raises(IntegrityError, match="cannot be deleted"):
            con.execute("DELETE FROM whatsapp_messages")
        insert(con, "whatsapp_status_events", message_id=first, provider_message_id="wamid.1", status="delivered")
        with pytest.raises(IntegrityError):                          # the same status twice
            insert(con, "whatsapp_status_events", message_id=first, provider_message_id="wamid.1",
                   status="delivered")
        with pytest.raises(IntegrityError, match="cannot be changed"):
            con.execute("UPDATE whatsapp_status_events SET status = 'read'")
        with pytest.raises(IntegrityError):                          # only one settings row
            insert(con, "whatsapp_settings", id=2)
    finally:
        con.close()
