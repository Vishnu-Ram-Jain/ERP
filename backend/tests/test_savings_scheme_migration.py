"""Migration e5b9c2d7f1a4 (Savings Scheme Batch A, owner approval 2026-12-23): eight new tables only,
no existing row changed; one Chit ID per group serial; downgrade refused once a scheme type exists,
reversible otherwise. Runs Alembic on a throw-away database of its own."""
import pytest

from tests.migration_db import (alembic, alembic_run, columns, connect, database_at, insert, IntegrityError,
                                rows as rows_of, tables)

BEFORE = "e5a2c8f1d7b3"         # WhatsApp (re-parented 2026-12-23)
THIS = "e5b9c2d7f1a4"
TABLES = {"scheme_types", "scheme_type_adjustments", "scheme_chits", "scheme_chit_adjustments", "scheme_events",
          "scheme_payments", "scheme_payment_versions", "scheme_gift_issues"}


_tables = tables


def test_upgrade_is_additive_and_downgrade_guarded():
    db = database_at(BEFORE)
    con = connect(db)
    branch = insert(con, "branches", code="M", name="Main")
    cust = insert(con, "customers", name="A", mobile="9000000001", code="C1")
    before = _tables(con)
    snap = {t: rows_of(con, t) for t in ("branches", "customers")}
    con.commit()
    con.close()

    alembic(db, "upgrade", THIS)
    con = connect(db)
    assert _tables(con) == before | TABLES
    for t, rows in snap.items():
        assert rows_of(con, t) == rows
    t = insert(con, "scheme_types", name="Weight 5", group_code="WS5", kind="weight", months=5, min_due="1000",
               max_due="500000", bonus_type="none", bonus_value="0", late_rule="flexible",
               adjustment_type="WEIGHT", waive_purchase_wastage=0, refund_allowed=0, status="active")
    with pytest.raises(IntegrityError):                       # a Money adjustment on a Weight type
        insert(con, "scheme_types", name="Bad", group_code="BAD", kind="weight", months=5, min_due="1",
               max_due="2", bonus_type="none", bonus_value="0", late_rule="flexible", adjustment_type="INR",
               waive_purchase_wastage=0, refund_allowed=0, status="active")
    chit = dict(group_code="WS5", scheme_type_id=t, scheme_name="Weight 5", branch_id=branch, customer_id=cust,
                customer_name="A", kind="weight", months=5, instalment="2000", bonus_type="none", bonus_value="0",
                late_rule="flexible", adjustment_type="WEIGHT", waive_purchase_wastage=0, refund_allowed=0,
                terms="{}", status="active", credibility="neutral", due_offset=0)
    insert(con, "scheme_chits", chit_no="WS50002", serial=2, **chit)
    with pytest.raises(IntegrityError):                       # one chit per group serial
        insert(con, "scheme_chits", chit_no="WS50002X", serial=2, **chit)
    with pytest.raises(IntegrityError):                       # exactly 4 digits: at most 9,999
        insert(con, "scheme_chits", chit_no="WS510000", serial=10000, **chit)
    con.commit()
    con.close()

    r = alembic_run(db, "downgrade", BEFORE)
    assert r.returncode != 0 and "Downgrade refused" in r.stderr
    con = connect(db)
    con.execute("DELETE FROM scheme_chits")
    con.execute("DELETE FROM scheme_types")
    con.commit()
    con.close()
    alembic(db, "downgrade", BEFORE)
    con = connect(db)
    assert _tables(con) == before
    for t, rows in snap.items():
        assert rows_of(con, t) == rows
    con.close()
    alembic(db, "upgrade", THIS)


def test_closure_migration_one_active_disbursement_and_guarded_downgrade():
    db = database_at("f7d3a8c5e2b9")
    con = connect(db)
    branch = insert(con, "branches", code="M", name="Main")
    cust = insert(con, "customers", name="A", mobile="9000000001", code="C1")
    t = insert(con, "scheme_types", name="Money 5", group_code="MS5", kind="money", months=5, min_due="1000",
               max_due="500000", bonus_type="none", bonus_value="0", late_rule="flexible", adjustment_type="INR",
               waive_purchase_wastage=0, refund_allowed=0, status="active")
    chit = insert(con, "scheme_chits", chit_no="MS50001", serial=1, group_code="MS5", scheme_type_id=t,
                  scheme_name="Money 5", branch_id=branch, customer_id=cust, customer_name="A", kind="money", months=5,
                  instalment="2000", bonus_type="none", bonus_value="0", late_rule="flexible", adjustment_type="INR",
                  waive_purchase_wastage=0, refund_allowed=0, terms="{}", status="closed", credibility="neutral",
                  due_offset=0)
    row = dict(chit_id=chit, branch_id=branch, closure_type="early", basis="INR", disbursement_type="sale",
               principal_cost="2000", principal_open="2000", bonus_open="0", offer_amount="0", offer_left="0",
               bonus_left="0", principal_left="2000", cost_left="2000", bonus_eligible=0, bonus_value="0")
    insert(con, "scheme_disbursements", disb_no="M2627DISB0001", status="cancelled", **row)
    insert(con, "scheme_disbursements", disb_no="M2627DISB0002", status="active", **row)
    with pytest.raises(IntegrityError):                       # one active disbursement per chit
        insert(con, "scheme_disbursements", disb_no="M2627DISB0003", status="active", **row)
    with pytest.raises(IntegrityError):                       # an early closure is principal only
        insert(con, "scheme_disbursements", disb_no="M2627DISB0004", status="cancelled",
               **{**row, "offer_amount": "100", "offer_left": "100"})
    con.commit()
    con.close()
    r = alembic_run(db, "downgrade", THIS)
    assert r.returncode != 0 and "Downgrade refused" in r.stderr
    con = connect(db)
    con.execute("DELETE FROM scheme_disbursements")
    con.commit()
    con.close()
    alembic(db, "downgrade", THIS)
    con = connect(db)
    assert "scheme_disbursements" not in _tables(con) and "scheme_chits" in _tables(con)
    con.close()


def test_redemption_migration_columns_and_guarded_downgrade():
    db = database_at("b8e4d1f6a3c7")
    con = connect(db)
    cols = set(columns(con, "scheme_disbursement_entries"))
    assert {"rounding", "waiver", "covered_grams", "details"} <= cols
    assert "scheme_paid" in columns(con, "sales")
    assert "disbursement_entry_id" in columns(con, "product_order_payments")
    con.close()
    alembic(db, "downgrade", "f7d3a8c5e2b9")            # nothing used yet: allowed
    con = connect(db)
    assert "scheme_paid" not in columns(con, "sales")
    con.close()
    alembic(db, "upgrade", "b8e4d1f6a3c7")
    con = connect(db)
    branch = insert(con, "branches", code="M", name="Main")
    cust = insert(con, "customers", name="A", mobile="9000000001", code="C1")
    t = insert(con, "scheme_types", name="Money 5", group_code="MS5", kind="money", months=5, min_due="1000",
               max_due="500000", bonus_type="none", bonus_value="0", late_rule="flexible", adjustment_type="INR",
               waive_purchase_wastage=0, refund_allowed=0, status="active")
    chit = insert(con, "scheme_chits", chit_no="MS50001", serial=1, group_code="MS5", scheme_type_id=t,
                  scheme_name="Money 5", branch_id=branch, customer_id=cust, customer_name="A", kind="money", months=5,
                  instalment="2000", bonus_type="none", bonus_value="0", late_rule="flexible", adjustment_type="INR",
                  waive_purchase_wastage=0, refund_allowed=0, terms="{}", status="closed", credibility="neutral",
                  due_offset=0)
    d = insert(con, "scheme_disbursements", disb_no="M2627DISB0001", status="active", chit_id=chit,
               branch_id=branch, closure_type="early", basis="INR", disbursement_type="sale", principal_cost="2000",
               principal_open="2000", bonus_open="0", offer_amount="0", offer_left="0", bonus_left="0",
               principal_left="1000", cost_left="1000", bonus_eligible=0, bonus_value="0")
    ev = insert(con, "scheme_events", chit_id=chit, event_no=1, kind="used", event_date="2026-12-23",
                request_hash="", reason="", details="{}")
    insert(con, "scheme_disbursement_entries", disbursement_id=d, event_id=ev, kind="use", entry_date="2026-12-23",
           offer="0", bonus="0", principal="1000", cost="1000", forfeited_offer="0", forfeited_bonus="0",
           amount="1000", rounding="0", waiver="0", covered_grams="0", mode="Chit", reference="S2627-00001",
           source_type="sale", source_id=1)
    con.commit()
    con.close()
    r = alembic_run(db, "downgrade", "f7d3a8c5e2b9")
    assert r.returncode != 0 and "Downgrade refused" in r.stderr
