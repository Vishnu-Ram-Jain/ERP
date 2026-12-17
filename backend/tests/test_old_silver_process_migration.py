"""Migration e7b3d9f1a5c8 (Old Silver Process, owner-approved 2026-12-17): additive upgrade that keeps
every existing row; the Shop Metal Stock row starts at 0 with tracking from the upgrade; downgrade
refused while any process data or metal movement exists, reversible otherwise.

Runs Alembic in a subprocess against a throw-away SQLite file of its own (never the test database
and never a developer database).
"""
import sqlite3
import tempfile
from pathlib import Path

import pytest

from tests.migration_db import alembic as _alembic, alembic_run, database_at, insert
from tests.test_sales_enhancements_migration import _seed

BEFORE = "a9c4e6f8b2d5"
THIS = "e7b3d9f1a5c8"
TABLES = ("old_silver_batches", "old_silver_batch_lines", "old_silver_tag_requests", "shop_metal_stock",
          "shop_metal_movements")
KEPT = ("old_silver_items", "products", "sales", "dealer_transactions")


def _tables(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _rows(con, table, skip=()) -> list[tuple]:
    cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})") if r[1] not in skip]
    return con.execute(f"SELECT {', '.join(sorted(cols))} FROM {table} ORDER BY id").fetchall()


@pytest.mark.asyncio
async def test_upgrade_keeps_rows_downgrade_is_guarded_and_reversible():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "mig.db"
        database_at(BEFORE, db)
        con = sqlite3.connect(db)
        ids = _seed(con)
        before = {t: _rows(con, t) for t in KEPT}
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert set(TABLES) <= _tables(con)
        assert {t: _rows(con, t, skip={"old_silver_line_id"}) for t in KEPT} == before   # nothing existing changed
        assert con.execute("SELECT id, balance FROM shop_metal_stock").fetchall() == [(1, 0)]
        assert con.execute("SELECT count(*) FROM shop_metal_movements").fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM products WHERE old_silver_line_id IS NOT NULL").fetchone()[0] == 0
        # The rebuilt status check accepts the new statuses; the restocked index survived the rebuild.
        con.execute("UPDATE old_silver_items SET status = 'processing' WHERE id = ?", (ids["old"],))
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("UPDATE old_silver_items SET status = 'melted' WHERE id = ?", (ids["old"],))
        assert con.execute("SELECT count(*) FROM sqlite_master WHERE name = 'uq_old_silver_items_restocked_source'"
                            ).fetchone()[0] == 1
        # One active line per item; an inactive (cancelled) line does not block another.
        batch = dict(kind="melting", batch_date="2026-12-17", branch_id=ids["branch"], status="pending", item_count=1,
                     gross_wt="10", net_wt="10", pure_wt="8", value="1480")
        b1 = insert(con, "old_silver_batches", batch_no="ML2627-0001", idempotency_key="mig-key-0001", **batch)
        b2 = insert(con, "old_silver_batches", batch_no="ML2627-0002", idempotency_key="mig-key-0002", **batch)
        line = dict(line_no=1, old_silver_item_id=ids["old"], sale_id=ids["sale"], gross_wt="10", net_wt="10",
                    purity_pct="80", pure_wt="8", value="1480", closed=0)
        insert(con, "old_silver_batch_lines", batch_id=b1, is_active=1, **line)
        with pytest.raises(sqlite3.IntegrityError):
            insert(con, "old_silver_batch_lines", batch_id=b2, is_active=1, **line)
        insert(con, "old_silver_batch_lines", batch_id=b2, is_active=0, **line)
        with pytest.raises(sqlite3.IntegrityError):         # the stock is never negative
            con.execute("UPDATE shop_metal_stock SET balance = -1")
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        con.commit()
        con.close()

        # Downgrade refused while any process data exists, one kind at a time; nothing changes.
        steps = [
            (None, "DELETE FROM old_silver_batch_lines; DELETE FROM old_silver_batches"),     # throw-away file only
            (None, "UPDATE old_silver_items SET status = 'received'"),
            ("INSERT INTO shop_metal_movements (movement_date, source_type, pure_wt, balance_after, reason, "
             "reference, created_at) VALUES ('2026-12-17', 'opening', 5, 5, 'x', '', '2026-12-17')",
             "DELETE FROM shop_metal_movements"),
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
        con.execute("INSERT INTO permissions (code, module, description) VALUES ('old_silver:read', 'sales', 'View')")
        con.commit()
        con.close()
        _alembic(db, "downgrade", BEFORE)
        con = sqlite3.connect(db)
        assert not (set(TABLES) & _tables(con))
        assert {t: _rows(con, t) for t in KEPT} == before
        assert con.execute("SELECT count(*) FROM permissions WHERE code = 'old_silver:read'").fetchone()[0] == 0
        with pytest.raises(sqlite3.IntegrityError):         # the old status check is back
            con.execute("UPDATE old_silver_items SET status = 'processing' WHERE id = ?", (ids["old"],))
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        con.close()

        _alembic(db, "upgrade", THIS)
        con = sqlite3.connect(db)
        assert set(TABLES) <= _tables(con)
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        con.close()
