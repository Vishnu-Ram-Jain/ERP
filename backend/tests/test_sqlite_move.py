"""The temporary tool that moves an ERP from SQLite to PostgreSQL and back (tools/sqlite_move.py): every value arrives exactly, records
made after the move come back too, and anything that does not fit stops it and leaves nothing behind."""
import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest

from tests import migration_db as m
from tests import test_transfers_migration as transfers
from tools import release_check as rc
from tools import sqlite_move as move
from tools.postgres import Refused

SCHEMA = Path(__file__).parent / "data" / "sqlite_schema.sql"
AT = "e2b7f4c9a1d6"


def _fill(db: str) -> None:
    """Purchases, bills, money, stock, orders, people and settings, as the ERP of the last SQLite version has them."""
    con = m.connect(db)
    transfers.fill_records(lambda table, **values: m.insert(con, table, **values))
    con.commit()
    con.close()
    m.alembic(db, "upgrade", AT)
    m.seed(db)
    con = m.connect(db)                                                 # values that are easily lost on the way
    m.insert(con, "customers", name="Lakṣmī ‘ఆభరణాలు’ \n\t\"x\" ₹", mobile="9000000009", code="MCUST000077", cust_seq=77, address="a;b'c")
    m.insert(con, "expenses", expense_no="EXP2627-00099", branch_id=1, status="active", version=1, idempotency_key="big",
             amount="99999999.99", category_id=1, expense_date="2028-02-29", created_at="2026-12-31 18:29:59.999999")
    con.execute("UPDATE sales SET branch_print = '{\"b\": 1.10,  \"a\": null}' WHERE id = 1")
    con.commit()
    con.close()


@pytest.fixture(scope="module")
def ready(tmp_path_factory) -> tuple[str, Path, Path]:
    """Made once: the example shop in PostgreSQL, the empty SQLite file of a new ERP, and the shop as a SQLite file."""
    folder, db = tmp_path_factory.mktemp("sqlite"), m.database_at(transfers.OLDER)
    _fill(db)
    empty = folder / "empty.db"
    con = sqlite3.connect(empty)
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    con.close()
    file, counts = move.to_sqlite(m.url_of(db), empty, folder / "shop.db")
    assert counts["added"] > 150 and counts["kept"] == counts["changed"] == 0
    m.keep(db)
    return db, empty, file


@pytest.fixture
def shop(ready) -> str:
    return m.copy_of(ready[0])


@pytest.fixture
def file(ready, tmp_path) -> Path:
    return Path(shutil.copyfile(ready[2], tmp_path / "shop.db"))


@pytest.fixture
def made():
    """Names for the databases the tool makes, dropped at the end."""
    names = [f"{rc.name_of(m.url_of())}_moved{n}" for n in range(3)]
    yield names
    m.drop_made(names)


def _databases() -> set[str]:
    with rc.opened(m.url_of()) as db:
        return {n for (n,) in db.rows("SELECT datname FROM pg_database")}


def _bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_every_record_goes_there_and_back(ready, file, tmp_path, made):
    before = _bytes(file)
    url, _ = move.to_postgres(file, m.url_of(), made[0])
    # The same records, columns, rules, indexes and triggers as the database the records came from; the next numbers too.
    assert rc.compare(m.url_of(ready[0]), url) == ([], [])
    assert move.compare(file, url)[0] == [] and _bytes(file) == before
    again, counts = move.to_sqlite(url, file, tmp_path / "again.db")
    assert counts["added"] == counts["changed"] == counts["removed"] == 0
    assert _contents(again) == _contents(file)


def _contents(path: Path) -> dict:
    con = sqlite3.connect(path)
    try:
        return {t: con.execute(f'SELECT *, typeof(rowid) FROM "{t}" ORDER BY rowid').fetchall() for t in move.sqlite_tables(con)} | {
            "": con.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()}
    finally:
        con.close()


def test_records_made_after_the_move_come_back(file, tmp_path, made):
    """The emergency: work went on in PostgreSQL. New, changed and removed records, and the numbers given meanwhile, are all in the file."""
    protected = file
    protected.chmod(0o400)
    before = _bytes(protected)
    url, _ = move.to_postgres(protected, m.url_of(), made[0])
    con = m.connect(made[0])
    [(last,)] = con.execute("SELECT max(id) FROM sales").fetchall()
    sale = m.insert(con, "sales", bill_no="S2627-00007", branch_id=1, party_type="customer", customer_id=1, net_payable="1234.50", status="active",
                    idempotency_key="after", payment_status="paid", delivery_status="delivered", supply="intra", discount_mode="none")
    assert sale == last + 1                                             # the number SQLite would have given
    m.insert(con, "customer_ledger_entries", customer_id=1, source_type="sale", source_id=sale, operation="sale", amount="-1234.50", branch_id=1)
    m.insert(con, "number_series", kind="sale", branch_id=1, scope=1, fy="2627", last_no=7)
    con.execute("UPDATE products SET status = 'sold' WHERE id = 1")
    con.execute("DELETE FROM role_permissions WHERE permission_id = (SELECT min(permission_id) FROM role_permissions)")
    con.commit()
    con.close()

    back, counts = move.to_sqlite(url, protected, tmp_path / "back.db")
    assert _bytes(protected) == before
    assert (counts["added"], counts["changed"]) == (3, 1) and counts["removed"] >= 1
    now, then = _contents(back), _contents(protected)
    assert now[""] == then[""]                                          # every table, index and trigger word for word
    con = sqlite3.connect(back)
    assert con.execute("SELECT bill_no, net_payable FROM sales WHERE id = ?", (sale,)).fetchall() == [("S2627-00007", 1234.5)]
    assert con.execute("SELECT last_no FROM number_series WHERE kind = 'sale' AND fy = '2627'").fetchall() == [(7,)]
    assert con.execute("SELECT round(sum(amount), 2) FROM customer_ledger_entries").fetchall() == [(-1274.5,)]
    with pytest.raises(sqlite3.IntegrityError):                         # and the file protects its history again
        con.execute("DELETE FROM customer_ledger_entries")
        con.execute("UPDATE number_series SET last_no = 1")
    con.close()
    # A second move of that file has the new records too.
    assert rc.compare(url, move.to_postgres(back, m.url_of(), made[1])[0]) == ([], [])


@pytest.mark.parametrize(("sql", "text"), [
    ("UPDATE sales SET net_payable = 100.123 WHERE id = 1", "sales (1,): net_payable does not fit numeric(14,2)"),
    ("UPDATE sales SET net_payable = 'much' WHERE id = 1", "sales (1,): net_payable"),
    ("UPDATE products SET gross_wt = 10.0004 WHERE id = 1", "products (1,): gross_wt does not fit"),
    ("UPDATE users SET is_active = 2 WHERE id = 1", "users (1,): is_active does not fit boolean"),
    ("UPDATE expenses SET expense_date = '2026-02-30' WHERE id = 1", "expenses (1,): expense_date"),
    ("UPDATE sales SET created_at = 'yesterday' WHERE id = 1", "sales (1,): created_at"),
    ("UPDATE branches SET code = 'LONGER THAN TEN LETTERS' WHERE id = 1", "branches (1,): code does not fit character varying"),
    ("UPDATE customers SET name = 'a' || char(0) || 'b' WHERE id = 1", "customers (1,): name does not fit"),
    ("UPDATE sales SET branch_print = '{broken' WHERE id = 1", "sales (1,): branch_print"),
    ("UPDATE sale_events SET event_no = 1.5 WHERE id = 1", "sale_events (1,): event_no does not fit integer"),
    ("UPDATE sales SET customer_id = 999 WHERE id = 1", "a record that refers to nothing"),
    ("UPDATE alembic_version SET version_num = 'a3c9e5d1b7f4'", "only one of the two has"),
    ("ALTER TABLE sales ADD COLUMN extra TEXT", "only one of the two has sales.extra")])
def test_what_cannot_be_kept_exactly_stops_the_move(file, made, sql, text):
    con = sqlite3.connect(file)
    con.execute("PRAGMA ignore_check_constraints = ON")
    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
        con.execute(f"DROP TRIGGER {name}")
    con.execute(sql)
    con.commit()
    con.close()
    with pytest.raises(Refused) as refused:
        move.to_postgres(file, m.url_of(), made[0])
    assert text in str(refused.value)
    assert made[0] not in _databases()                                  # nothing half done is left


@pytest.mark.parametrize(("sql", "text"), [
    ("UPDATE sales SET net_payable = net_payable + 0.01 WHERE id = 1", "sales (1,): net_payable differs"),
    ("UPDATE customers SET name = name || ' ' WHERE id = 1", "customers (1,): name differs"),
    ("UPDATE sales SET created_at = created_at + interval '1 second' WHERE id = 1", "sales (1,): created_at differs"),
    ("INSERT INTO roles (name, description, is_superuser, is_system) VALUES ('New', '', false, false)", "only in PostgreSQL"),
    ("SET session_replication_role = replica; DELETE FROM products WHERE id = 1", "products (1,): missing in PostgreSQL"),
    ("ALTER SEQUENCE sales_id_seq RESTART WITH 1", "sales: the next number 1 is in use already")])
def test_the_comparison_notices_every_difference(shop, file, sql, text):
    assert move.compare(file, m.url_of(shop))[0] == []
    with rc.opened(m.url_of(shop)) as db:
        db.run(sql)
    problems = move.compare(file, m.url_of(shop))[0]
    assert [p for p in problems if text in p], problems


def test_nothing_that_exists_is_replaced(shop, file, tmp_path, made, monkeypatch, capsys):
    with pytest.raises(Refused, match="is there already"):
        move.to_sqlite(m.url_of(shop), file, file)
    args = ["to-postgres", "--sqlite", str(file), "--server", m.url_of(), "--into"]
    assert move.main([*args, shop]) == 1 and "already exists" in capsys.readouterr().out
    assert move.compare(file, m.url_of(shop))[0] == []                  # the one in use is untouched
    assert move.main([*args[:2], str(tmp_path / "none.db"), *args[3:], made[0]]) == 1
    # Somebody still works in the old ERP: nothing can be written into the file while it is moved.
    real, tried = move.set_counters, []

    def meanwhile(db):
        con = sqlite3.connect(file, timeout=0.2)
        try:
            con.execute("UPDATE customers SET address = 'later' WHERE id = 1")
            con.commit()
        except sqlite3.OperationalError as e:
            tried.append(str(e))
        finally:
            con.close()
        real(db)
    monkeypatch.setattr(move, "set_counters", meanwhile)
    assert move.main([*args, made[0]]) == 0 and tried == ["database is locked"]


def test_the_values_as_the_columns_hold_them():
    D = move.Decimal
    assert move.exact(10.1, "numeric(12,2)") == D("10.10") and move.exact(0.1 + 0.2, "numeric(12,2)") == D("0.30")
    assert move.exact(2871.61, "numeric(12,2)") == D("2871.61") and move.exact(-0.005, "numeric(12,3)") == D("-0.005")
    assert str(move.exact("2026-12-12 09:07:09", "timestamp with time zone")) == "2026-12-12 09:07:09+00:00"
    assert move.exact(None, "integer") is None and move.exact(5.0, "integer") == 5 and move.exact(1, "boolean") is True
    for value, kind in ((0.125, "numeric(12,2)"), (1e12, "numeric(12,2)"), (True, "integer"), (b"x", "text"), (1, "text"), ("1", "integer")):
        with pytest.raises(ValueError):
            move.exact(value, kind)
