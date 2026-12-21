"""Migration b6d2e8f4a1c7 (dealer bill credit, owner-approved 2026-12-19): the allocation
target ``sale_credit`` (with its bill) is accepted, existing rows are unchanged; downgrade is
refused while a bill credit is settled, otherwise it restores the previous schema.

Runs Alembic in a subprocess against a throw-away SQLite file of its own (never the test
database and never a developer database).
"""
import sqlite3
import tempfile
from pathlib import Path

import pytest

from tests.migration_db import alembic as _alembic, alembic_run, database_at, insert

BEFORE = "c4f8a2e6d9b1"
THIS = "b6d2e8f4a1c7"
A = "dealer_transaction_allocations"


def _rows(con) -> list[tuple]:
    return con.execute(f"SELECT * FROM {A} ORDER BY id").fetchall()


def _schema(con) -> set[str]:
    """The table's columns and constraints, in any order (a rebuilt table may list them in
    another order)."""
    sql = con.execute(f"SELECT sql FROM sqlite_master WHERE type = 'table' AND name = '{A}'").fetchone()[0]
    return {line.strip().rstrip(",") for line in sql.splitlines()[1:-1]}


def _seed(con) -> dict:
    dealer = insert(con, "dealers", name="Migration Dealer", short_code="MIG")
    branch = insert(con, "branches", name="Manikonda", code="M")
    sale = insert(con, "sales", bill_no="S2627-09001", bill_date="2026-12-01", branch_id=branch, party_type="dealer",
                  dealer_id=dealer, party_name="Migration Dealer", supply="intra", excess_settlement="",
                  status="cancelled", discount_mode="none", payment_status="paid", delivery_status="not_delivered",
                  net_payable="1203.16", amount_paid="203.16")
    txn = insert(con, "dealer_transactions", txn_no="DT2627MIG0001", dealer_id=dealer, txn_date="2026-12-02",
                 direction="pay", status="active", version=1)
    insert(con, A, transaction_id=txn, version=1, target="opening", value_by_money="100.00")
    con.commit()
    return {"sale": sale, "txn": txn}


@pytest.mark.asyncio
async def test_upgrade_accepts_bill_credit_downgrade_is_guarded_and_reversible():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        ids = _seed(con)
        before_rows, before_schema = _rows(con), _schema(con)
        row = dict(transaction_id=ids["txn"], version=1, value_by_money="203.16")
        with pytest.raises(sqlite3.IntegrityError):                  # not accepted before the upgrade
            insert(con, A, **row, target="sale_credit", sale_id=ids["sale"])
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert _rows(con) == before_rows                              # nothing existing changed
        assert "target VARCHAR(20) NOT NULL" in _schema(con)
        for bad in ({"target": "sale_credit"}, {"target": "sale_credit", "sale_id": ids["sale"], "purchase_id": 1},
                    {"target": "other", "sale_id": ids["sale"]}):
            with pytest.raises(sqlite3.IntegrityError):
                insert(con, A, **row, **bad)
        insert(con, A, **row, target="sale_credit", sale_id=ids["sale"])
        insert(con, A, **row, target="sale", sale_id=ids["sale"])    # the old targets still work
        con.commit()
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        con.close()

        r = alembic_run(db, "downgrade", BEFORE)
        assert r.returncode != 0 and "Downgrade refused" in r.stderr, r.stderr[-300:]
        con = sqlite3.connect(db)
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == THIS
        con.execute(f"DELETE FROM {A} WHERE target IN ('sale_credit', 'sale')")   # throw-away file only
        con.commit()
        con.close()

        _alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert _rows(con) == before_rows and _schema(con) == before_schema
        con.close()
        _alembic(db, "upgrade", THIS)                                  # and up again
