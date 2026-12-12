"""Migration c3e7a9d5f1b4 (dealer sale settlement, ERP-DEV-042): additive upgrade that keeps
every existing row; downgrade refused while a sale settlement exists.

Runs Alembic in a subprocess against a throw-away SQLite file of its own (never the test
database and never a developer database).
"""
import sqlite3
import tempfile
from pathlib import Path

import pytest

from tests.migration_db import alembic as _alembic, alembic_run, database_at, insert

BEFORE = "b5d7f9a1c3e6"
THIS = "c3e7a9d5f1b4"
T = "dealer_transaction_allocations"


def _columns(con, table) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def _rows(con, table) -> list[tuple]:
    cols = [c for c in sorted(_columns(con, table)) if c not in ("sale_id", "dealer_settled")]
    return con.execute(f"SELECT {', '.join(cols)} FROM {table} ORDER BY id").fetchall()


def _seed(con) -> dict:
    dealer = insert(con, "dealers", name="Migration Dealer", short_code="MIG")
    branch = insert(con, "branches", name="Manikonda", code="M")
    sale = insert(con, "sales", bill_no="S2627-09001", bill_date="2026-12-01", branch_id=branch, party_type="dealer",
                  dealer_id=dealer, party_name="Migration Dealer", supply="intra", excess_settlement="",
                  status="active", discount_mode="none", payment_status="unpaid", delivery_status="not_delivered",
                  net_payable="1030.00", amount_due="1030.00")
    txn = insert(con, "dealer_transactions", txn_no="DT2627MIG0001", dealer_id=dealer, txn_date="2026-12-02",
                 direction="receive", status="active", version=1)
    alloc = insert(con, T, transaction_id=txn, version=1, target="opening", value_by_money="100.00")
    con.commit()
    return {"dealer": dealer, "sale": sale, "txn": txn, "alloc": alloc}


@pytest.mark.asyncio
async def test_upgrade_keeps_rows_and_enforces_the_target_source_rule():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        ids = _seed(con)
        before = {t: _rows(con, t) for t in ("sales", T, "dealer_transactions", "dealers")}
        assert "sale_id" not in _columns(con, T) and "dealer_settled" not in _columns(con, "sales")
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert "sale_id" in _columns(con, T) and "dealer_settled" in _columns(con, "sales")
        assert {t: _rows(con, t) for t in before} == before                  # nothing existing changed
        assert con.execute(f"SELECT sale_id FROM {T}").fetchall() == [(None,)]
        assert con.execute("SELECT dealer_settled FROM sales").fetchall() == [(0,)]
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        idx = {r[0] for r in con.execute(f"SELECT name FROM sqlite_master WHERE tbl_name = '{T}' AND type = 'index'")}
        assert {"ix_dealer_transaction_allocations_sale_id", "ix_dealer_transaction_allocations_purchase_id",
                "ix_dealer_transaction_allocations_txn_version"} <= idx

        base = dict(transaction_id=ids["txn"], version=1, value_by_money="10.00")
        for bad in ({"target": "sale"},                                       # no sale id
                    {"target": "sale", "sale_id": ids["sale"], "purchase_id": 1},  # two sources
                    {"target": "opening", "sale_id": ids["sale"]},
                    {"target": "purchase", "purchase_id": 1, "sale_id": ids["sale"]},
                    {"target": "refund"}):
            with pytest.raises(sqlite3.IntegrityError):
                insert(con, T, **base, **bad)
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("UPDATE sales SET dealer_settled = -1")
        insert(con, T, **base, target="sale", sale_id=ids["sale"])
        con.commit()
        con.close()

        # Downgrade refused while a sale settlement exists; nothing is changed.
        r = alembic_run(db, "downgrade", BEFORE)
        assert r.returncode != 0 and "Downgrade refused" in r.stderr
        con = sqlite3.connect(db)
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == THIS
        assert con.execute(f"SELECT count(*) FROM {T} WHERE target = 'sale'").fetchone()[0] == 1
        con.execute(f"DELETE FROM {T} WHERE target = 'sale'")                  # throw-away file only
        con.commit()
        con.close()

        # Without one, the downgrade restores the previous schema and keeps the rows.
        _alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert "sale_id" not in _columns(con, T) and "dealer_settled" not in _columns(con, "sales")
        assert {t: _rows(con, t) for t in before} == before
        ddl = con.execute(f"SELECT sql FROM sqlite_master WHERE name = '{T}'").fetchone()[0]
        assert "target_matches_purchase" in ddl and "'sale'" not in ddl
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert "sale_id" in _columns(con, T) and {t: _rows(con, t) for t in before} == before
        con.close()
