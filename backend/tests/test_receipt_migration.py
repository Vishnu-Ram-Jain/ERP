"""Migration f6d2b8e4a7c1: renumbering existing receipts (ERP-DEV-006).

Runs Alembic in a subprocess against a throw-away SQLite file of its own (never the test
database and never a developer database): upgrade to the revision before, insert
representative rows in the OLD format, upgrade, check, downgrade, check, upgrade again.
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
BEFORE = "e5c1a7d3f9b2"
THIS = "f6d2b8e4a7c1"


def _alembic(db: Path, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"}
    r = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]


def _insert(con: sqlite3.Connection, table: str, **values) -> int:
    """Insert a row, giving every other NOT NULL column without a default a blank value."""
    for _, name, typ, notnull, default, pk in con.execute(f"PRAGMA table_info({table})"):
        if name in values or pk or not notnull or default is not None:
            continue
        t = (typ or "").upper()
        values[name] = ("2026-05-01 10:00:00" if "DATETIME" in t or "TIMESTAMP" in t else
                        "2026-05-01" if t == "DATE" else
                        0 if any(k in t for k in ("INT", "NUM", "DEC", "BOOL", "FLOAT")) else "")
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    return con.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(values.values())).lastrowid


def _seed(db: Path) -> dict:
    con = sqlite3.connect(db)
    branch = _insert(con, "branches", code="M", name="Manikonda")
    amar = _insert(con, "dealers", name="Amar", short_code="Amar", unique_id="MIG-D1", is_deleted=0)
    xy = _insert(con, "dealers", name="Xy", short_code="x-y 1", unique_id="MIG-D2", is_deleted=0)

    def purchase(receipt, dealer, day, posted_at, status="posted"):
        return _insert(con, "purchases", branch_id=branch, receipt_no=receipt, dealer_id=dealer,
                       transaction_date=day, posted_at=posted_at, status=status, calc_version=2,
                       total_with_tax="1000.00", pay_amount="1000.00", is_deleted=0)

    ids = {
        "a": purchase("M2627RMO0001", amar, "2026-05-01", "2026-05-01 10:00:00"),
        "b": purchase("M2627RMO0002", xy, "2026-06-01", "2026-06-01 09:00:00", status="cancelled"),
        "c": purchase("M2526RMO0005", amar, "2026-02-01", "2026-02-01 09:00:00"),
        "d": purchase("M2627RMO0003", None, "2026-07-01", "2026-05-01 10:00:00"),   # same posting time as a
        "draft": purchase(None, amar, "2026-07-02", None, status="draft"),
        "new": purchase("Y2627ZZZ0007", amar, "2026-08-01", "2026-08-01 09:00:00"),  # already in the new format
    }
    item = _insert(con, "purchase_items", purchase_id=ids["a"], line_no=1, is_deleted=0)
    _insert(con, "products", tag_number="MIG-T1", name="Tagged", receipt_number="M2627RMO0001", purchase_item_id=item, is_deleted=0)
    _insert(con, "products", tag_number="MIG-T2", name="Typed", receipt_number=" m2627rmo0001 ", is_deleted=0)
    _insert(con, "products", tag_number="MIG-T3", name="Other", receipt_number="M2627RMO0009", is_deleted=0)
    _insert(con, "inventory_tag_requests", idempotency_key="k1", actor_user_id=1, purchase_item_id=item,
            receipt_no="M2627RMO0001", request_hash="h")
    _insert(con, "dealer_ledger_entries", dealer_id=amar, source_type="purchase", source_id=ids["a"],
            source_ref="M2627RMO0001", operation="post", value="1000.00", metal="0")
    _insert(con, "purchase_change_logs", purchase_id=ids["a"], receipt_no="M2627RMO0001", amendment_no=0,
            change_type="post", field="status", old_value="draft", new_value="posted (M2627RMO0001)",
            changed_at="2026-05-01 10:00:00")
    con.commit()
    con.close()
    return ids


def _state(db: Path) -> dict:
    con = sqlite3.connect(db)
    q = lambda sql, *a: con.execute(sql, a).fetchall()  # noqa: E731
    cols = [r[1] for r in con.execute("PRAGMA table_info(purchases)")]
    orig = ", original_receipt_no" if "original_receipt_no" in cols else ", NULL"
    out = {
        "purchases": {r[0]: (r[1], r[2]) for r in q(f"SELECT id, receipt_no{orig} FROM purchases")},
        "money": q("SELECT id, total_with_tax, pay_amount, status, dealer_id FROM purchases ORDER BY id"),
        "products": q("SELECT name, receipt_number FROM products ORDER BY name"),
        "tag_requests": q("SELECT receipt_no FROM inventory_tag_requests"),
        "ledger": q("SELECT source_ref, value, metal FROM dealer_ledger_entries"),
        "logs": q("SELECT receipt_no, old_value, new_value FROM purchase_change_logs"),
        "audit": q("SELECT action, entity_id FROM audit_logs WHERE action LIKE 'renumber_receipt%' ORDER BY id"),
        "has_column": "original_receipt_no" in cols,
    }
    con.close()
    return out


@pytest.fixture()
def db():
    path = Path(tempfile.mkdtemp(prefix="silvix_receipt_mig_")) / "mig.db"
    yield path
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


def test_upgrade_downgrade_and_upgrade_again(db):
    _alembic(db, "upgrade", BEFORE)
    ids = _seed(db)
    before = _state(db)

    _alembic(db, "upgrade", THIS)
    up = _state(db)
    expected = {
        # FY 2026-27 continues after the Y2627ZZZ0007 already issued; order: posting time,
        # then id (a and d were posted at the same time); dealer code from the Short Code.
        ids["a"]: ("Y2627AMA0008", "M2627RMO0001"),
        ids["d"]: ("Y2627XXX0009", "M2627RMO0003"),            # no dealer
        ids["b"]: ("Y2627XYX0010", "M2627RMO0002"),            # cancelled: renumbered too, never reused
        ids["c"]: ("Y2526AMA0001", "M2526RMO0005"),            # its own financial year
        ids["draft"]: (None, None),
        ids["new"]: ("Y2627ZZZ0007", None),
    }
    assert up["purchases"] == expected
    numbers = [n for n, _ in up["purchases"].values() if n]
    assert len(numbers) == len(set(numbers))                    # unique
    assert up["money"] == before["money"]                       # totals, status, dealer untouched
    assert up["products"] == [("Other", "M2627RMO0009"), ("Tagged", "Y2627AMA0008"), ("Typed", "Y2627AMA0008")]
    assert up["tag_requests"] == [("Y2627AMA0008",)]
    assert [r[0] for r in up["ledger"]] == ["Y2627AMA0008"]
    assert [r[1:] for r in up["ledger"]] == [r[1:] for r in before["ledger"]]   # ledger values untouched
    assert up["logs"] == [("Y2627AMA0008", "draft", "posted (Y2627AMA0008)")]
    assert sorted(e for _, e in up["audit"]) == sorted([ids["a"], ids["b"], ids["c"], ids["d"]])

    _alembic(db, "downgrade", BEFORE)
    down = _state(db)
    assert not down["has_column"]
    assert {k: v[0] for k, v in down["purchases"].items()} == {k: v[0] for k, v in before["purchases"].items()}
    assert down["money"] == before["money"]
    # Every copy is back; the one typed with spaces/lower case now holds the exact number.
    assert down["products"] == [("Other", "M2627RMO0009"), ("Tagged", "M2627RMO0001"), ("Typed", "M2627RMO0001")]
    assert (down["tag_requests"], down["ledger"], down["logs"]) == \
        (before["tag_requests"], before["ledger"], before["logs"])
    assert [a for a, _ in down["audit"]].count("renumber_receipt_reverted") == 4

    _alembic(db, "upgrade", THIS)
    again = _state(db)
    assert again["purchases"] == expected                       # deterministic
    assert again["money"] == before["money"]
