"""Migration d2f7b4a9c1e6: inventory Purchase Value and selling price (Sales Stage 2).

Runs Alembic in a subprocess against a throw-away SQLite file of its own (never the test
database and never a developer database): upgrade to the revision before, insert
representative rows, upgrade, check the backfill, downgrade, check, upgrade again.
"""
import sqlite3
import tempfile
from pathlib import Path

import pytest

from tests.migration_db import alembic as _alembic, database_at, insert as _insert

BEFORE = "c9e5a1f3d7b2"
THIS = "d2f7b4a9c1e6"


def _seed(db: Path) -> dict:
    con = sqlite3.connect(db)
    branch = _insert(con, "branches", code="M", name="Manikonda")
    dealer = _insert(con, "dealers", name="Mig Dealer", short_code="MIG", unique_id="MIG-C1", is_deleted=0)
    purchase = _insert(con, "purchases", branch_id=branch, receipt_no="Y2627MIG0001", dealer_id=dealer,
                       status="posted", calc_version=2, total_with_tax="3292.20", pay_amount="3292.20",
                       is_deleted=0)
    gm = _insert(con, "purchase_items", purchase_id=purchase, line_no=1, transaction_type="gm", pcs=3,
                 gross_wt="10.000", sub_total="1892.20", is_deleted=0)
    pc = _insert(con, "purchase_items", purchase_id=purchase, line_no=2, transaction_type="piece", pcs=4,
                 gross_wt="0", sub_total="1400.00", piece_rate="350.00", is_deleted=0)
    free = _insert(con, "purchase_items", purchase_id=purchase, line_no=3, transaction_type="gm", pcs=1,
                   gross_wt="2.000", sub_total="0", is_deleted=0)

    def product(tag, **kw):
        return _insert(con, "products", branch_id=branch, tag_number=tag, name=tag, **kw)

    ids = {
        "a": product("MIG-A", purchase_item_id=gm, transaction_type="gm", gross_wt="6.000", pcs_rate="40.00",
                     status="in_stock", is_deleted=0),
        "void": product("MIG-V", purchase_item_id=gm, transaction_type="gm", gross_wt="1.000", pcs_rate="0",
                        status="voided", is_deleted=1),
        "b": product("MIG-B", purchase_item_id=gm, transaction_type="gm", gross_wt="4.000", pcs_rate="0",
                     status="in_stock", is_deleted=0),
        "p1": product("MIG-P1", purchase_item_id=pc, transaction_type="piece", pcs_rate="350.00",
                      status="in_stock", is_deleted=0),
        "free": product("MIG-F", purchase_item_id=free, transaction_type="gm", gross_wt="2.000",
                        pcs_rate="0", status="in_stock", is_deleted=0),
        "direct": product("MIG-D", gross_wt="5.000", pcs_rate="99.00", status="in_stock", is_deleted=0),
    }
    con.commit()
    con.close()
    return ids


def _state(db: Path) -> dict:
    con = sqlite3.connect(db)
    cols = [r[1] for r in con.execute("PRAGMA table_info(products)")]
    extra = ", purchase_value, sale_price" if "purchase_value" in cols else ""
    out = {
        "products": {r[0]: tuple(r[1:]) for r in con.execute(
            f"SELECT id, tag_number, pcs_rate, gross_wt, status, is_deleted, purchase_item_id{extra} FROM products")},
        "lines": con.execute("SELECT id, sub_total, gross_wt, pcs, piece_rate FROM purchase_items ORDER BY id").fetchall(),
        "purchases": con.execute("SELECT id, receipt_no, total_with_tax, pay_amount, status FROM purchases").fetchall(),
        "has_columns": "purchase_value" in cols and "sale_price" in cols,
    }
    con.close()
    return out


@pytest.fixture()
def db():
    path = Path(tempfile.mkdtemp(prefix="silvix_cost_mig_")) / "mig.db"
    yield path
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


def _money(v):
    return None if v is None else f"{float(v):.2f}"


def test_backfill_downgrade_and_upgrade_again(db):
    database_at(BEFORE, db)
    ids = _seed(db)
    before = _state(db)
    assert not before["has_columns"]

    _alembic(db, "upgrade", THIS)
    up = _state(db)
    got = {k: (_money(up["products"][i][-2]), _money(up["products"][i][-1])) for k, i in ids.items()}
    assert got == {
        # Line 1: S 1,892.20 over 10 g; the voided piece does not count: 6 g then 4 g.
        "a": ("1135.32", "40.00"),        # its Piece Rate carried over as its Sale Rate
        "b": ("756.88", "0.00"),
        "void": (None, "0.00"),
        "p1": ("350.00", None),           # Piece line: by count; Sale Piece Price Not Set
        "free": (None, "0.00"),           # Sub Total 0: cost not determinable, not 0
        "direct": (None, "99.00"),        # direct entry: no purchase line
    }
    # Nothing else changed: purchase rows, lines, Tag Numbers, Piece Rates, statuses.
    assert up["lines"] == before["lines"] and up["purchases"] == before["purchases"]
    assert {i: r[:6] for i, r in up["products"].items()} == {i: r[:6] for i, r in before["products"].items()}

    _alembic(db, "downgrade", BEFORE)
    down = _state(db)
    assert not down["has_columns"]
    assert down == before

    _alembic(db, "upgrade", THIS)
    again = _state(db)
    assert again == up


def test_sale_charge_columns_copy_the_current_values(db):
    """Owner 2026-12-12 (decision E): the new Sale MC Type, Sale Wastage and Sale Wst Type start
    as copies of each piece's current MC Type, Wastage and Wst Type (unknown types fall back to
    /gm and %); the downgrade drops them again."""
    database_at(BEFORE, db)
    con = sqlite3.connect(db)
    branch = _insert(con, "branches", code="M", name="Manikonda")

    def product(tag, **kw):
        return _insert(con, "products", branch_id=branch, tag_number=tag, name=tag, gross_wt="5.000",
                       status="in_stock", is_deleted=0, **kw)

    ids = {
        "gm": product("SC-GM", mc_type="/gm", wastage="5.000", wastage_type="%"),
        "pcs": product("SC-PCS", mc_type="/pcs", wastage="0.250", wastage_type="/pcs"),
        "pct": product("SC-PCT", mc_type="%", wastage="0.100", wastage_type="/gm"),
        "odd": product("SC-ODD", mc_type="Fixed", wastage="0", wastage_type="weird"),
    }
    con.commit()
    con.close()

    _alembic(db, "upgrade", THIS)
    con = sqlite3.connect(db)
    got = {k: con.execute("SELECT sale_mc_type, sale_wastage, sale_wastage_type, mc_type, wastage_type "
                          "FROM products WHERE id = ?", (i,)).fetchone() for k, i in ids.items()}
    con.close()
    assert {k: (v[0], f"{float(v[1]):.3f}", v[2]) for k, v in got.items()} == {
        "gm": ("/gm", "5.000", "%"),
        "pcs": ("/pcs", "0.250", "/pcs"),
        "pct": ("%", "0.100", "/gm"),
        "odd": ("/gm", "0.000", "%"),
    }
    assert {k: v[3:] for k, v in got.items()} == {   # the purchase-side values are not changed
        "gm": ("/gm", "%"), "pcs": ("/pcs", "/pcs"), "pct": ("%", "/gm"), "odd": ("Fixed", "weird")}

    _alembic(db, "downgrade", BEFORE)
    con = sqlite3.connect(db)
    cols = {r[1] for r in con.execute("PRAGMA table_info(products)")}
    con.close()
    assert not cols & {"sale_mc_type", "sale_wastage", "sale_wastage_type"}
