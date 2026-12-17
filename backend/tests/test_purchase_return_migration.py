"""Migration a9c4e6f8b2d5 (Purchase Return, owner-approved 2026-12-16): additive upgrade that
keeps every existing row unchanged; downgrade refused while any Purchase Return data exists.

Runs Alembic in a subprocess against a throw-away SQLite file of its own (never the test
database and never a developer database).
"""
import sqlite3
import tempfile
from pathlib import Path

import pytest

from tests.migration_db import alembic as _alembic, alembic_run, database_at, insert

BEFORE = "d8e2f4a6b1c3"
THIS = "a9c4e6f8b2d5"
TABLES = ("purchase_return_batches", "purchase_returns", "purchase_return_items", "purchase_return_applications")
A = "dealer_transaction_allocations"


def _tables(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(con, table) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def _rows(con, table, skip=()) -> list[tuple]:
    cols = [c for c in sorted(_columns(con, table)) if c not in skip]
    return con.execute(f"SELECT {', '.join(cols)} FROM {table} ORDER BY id").fetchall()


def _seed(con) -> dict:
    branch = insert(con, "branches", name="Manikonda", code="M")
    dealer = insert(con, "dealers", unique_id="DLR-MIG", name="Migration Dealer", short_code="MIG",
                    contact_number="9000000001")
    purchase = insert(con, "purchases", branch_id=branch, receipt_no="2627MIG0001", status="posted",
                      dealer_id=dealer)
    line = insert(con, "purchase_items", purchase_id=purchase, line_no=1, pcs=2, gross_wt="10", sub_total="975")
    product = insert(con, "products", tag_number="MIG0001", status="in_stock", branch_id=branch, name="Piece",
                     purchase_item_id=line)
    txn = insert(con, "dealer_transactions", txn_no="DT2627MIG0001", dealer_id=dealer,
                 direction="pay", status="active", version=1, txn_date="2026-12-01")
    alloc = insert(con, A, transaction_id=txn, version=1, target="purchase", purchase_id=purchase,
                   value_by_money="10")
    con.commit()
    return {"branch": branch, "dealer": dealer, "purchase": purchase, "line": line, "product": product,
            "txn": txn, "alloc": alloc}


def _return(con, ids, *, product=True) -> int:
    batch = insert(con, "purchase_return_batches", idempotency_key="pr-migration-0001", request_hash="x")
    ret = insert(con, "purchase_returns", return_no="PR2627MIG0001", batch_id=batch, branch_id=ids["branch"],
                 dealer_id=ids["dealer"], return_date="2026-12-16", status="active", version=1, method="pure",
                 document="{}")
    item = dict(return_id=ret, version=1, is_current=1, line_no=1, purchase_id=ids["purchase"],
                purchase_item_id=ids["line"], weighted=1, snapshot="{}")
    if product:
        insert(con, "purchase_return_items", kind="tagged", product_id=ids["product"], qty=1, **item)
    else:
        insert(con, "purchase_return_items", kind="untagged", qty=1, **item)
    return ret


@pytest.mark.asyncio
async def test_upgrade_keeps_rows_downgrade_is_guarded_and_reversible():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        ids = _seed(con)
        before = {t: _rows(con, t) for t in ("products", "purchases", "dealer_ledger_entries")}
        allocs = _rows(con, A)
        assert not (set(TABLES) & _tables(con))
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert set(TABLES) <= _tables(con)
        assert "purchase_return_id" in _columns(con, A)
        assert {t: _rows(con, t) for t in before} == before                     # nothing existing changed
        assert _rows(con, A, skip={"purchase_return_id"}) == allocs
        assert con.execute(f"SELECT purchase_return_id FROM {A}").fetchall() == [(None,)]
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

        # The rebuilt checks: a note target needs its note and nothing else; old targets still work.
        ret = _return(con, ids)
        row = dict(transaction_id=ids["txn"], version=1, value_by_money="1")
        for bad in ({"target": "purchase_return"}, {"target": "purchase_return", "purchase_return_id": ret,
                                                     "purchase_id": ids["purchase"]},
                    {"target": "purchase", "purchase_id": ids["purchase"], "purchase_return_id": ret},
                    {"target": "other"}):
            with pytest.raises(sqlite3.IntegrityError):
                insert(con, A, **row, **bad)
        insert(con, A, **row, target="purchase_return", purchase_return_id=ret)
        # One piece on at most one current return item; a tagged item needs its piece, qty 1.
        item = dict(return_id=ret, version=2, line_no=1, purchase_id=ids["purchase"], purchase_item_id=ids["line"],
                    weighted=1, snapshot="{}")
        for bad in ({"is_current": 1, "kind": "tagged", "product_id": ids["product"], "qty": 1},
                    {"is_current": 0, "kind": "tagged", "qty": 1},
                    {"is_current": 0, "kind": "untagged", "product_id": ids["product"], "qty": 1},
                    {"is_current": 0, "kind": "tagged", "product_id": ids["product"], "qty": 2}):
            with pytest.raises(sqlite3.IntegrityError):
                insert(con, "purchase_return_items", **item, **bad)
        insert(con, "purchase_return_items", **item, is_current=0, kind="tagged", product_id=ids["product"], qty=1)
        for bad in ({"method": "metal_value"}, {"method": "pure", "metal_basis": "gross"},
                    {"method": "value", "status": "open"}):
            with pytest.raises(sqlite3.IntegrityError):
                insert(con, "purchase_returns", return_no="PR-BAD", batch_id=1, branch_id=ids["branch"],
                       dealer_id=ids["dealer"], return_date="2026-12-16", version=1, document="{}",
                       **{"status": "active", **bad})
        con.commit()
        con.close()

        # Downgrade refused while any Purchase Return data exists, one kind at a time; nothing changes.
        steps = [
            (None, f"DELETE FROM {A} WHERE target = 'purchase_return'"),
            (None, "DELETE FROM purchase_return_items; DELETE FROM purchase_returns; "
                   "DELETE FROM purchase_return_batches"),                       # throw-away file only
            ("UPDATE products SET status = 'returned'", "UPDATE products SET status = 'in_stock'"),
            (f"INSERT INTO dealer_ledger_entries (dealer_id, entry_date, source_type, source_id, source_ref, "
             f"operation, amendment_no, value, metal, narration, created_at) VALUES ({ids['dealer']}, '2026-12-16', "
             "'purchase_return', 1, 'PR', 'pr_post', 1, 0, 0, '', '2026-12-16')",
             "DELETE FROM dealer_ledger_entries WHERE source_type = 'purchase_return'"),
        ]
        for setup, undo in steps:
            con = sqlite3.connect(db)
            if setup:
                con.execute(setup)
                con.commit()
            con.close()
            r = alembic_run(db, "downgrade", BEFORE)
            assert r.returncode != 0 and "Downgrade refused" in r.stderr, r.stderr[-300:]
            con = sqlite3.connect(db)
            assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == THIS
            con.executescript(undo)
            con.commit()
            con.close()

        con = sqlite3.connect(db)
        con.execute("INSERT INTO permissions (code, module, description) VALUES "
                    "('purchase_return:read', 'dealers', 'View')")
        con.commit()
        con.close()
        _alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert not (set(TABLES) & _tables(con))
        assert "purchase_return_id" not in _columns(con, A)
        assert {t: _rows(con, t) for t in before} == before
        assert _rows(con, A) == allocs
        assert con.execute("SELECT count(*) FROM permissions WHERE code LIKE 'purchase_return:%'").fetchone()[0] == 0
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert set(TABLES) <= _tables(con)
        assert {t: _rows(con, t) for t in before} == before
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        con.close()
