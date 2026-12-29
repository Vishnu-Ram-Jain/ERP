"""Migration c7f2a9e4d1b8 (GST Phase 1A) on PostgreSQL, with the shop's masters in the database: upgrade,
downgrade to the exact original rows without the audit log, upgrade again, and both refusals. The SQLite twin is
test_gst_migration.py. It works in a database of its own beside the test database, created and dropped here."""
import asyncio
import json

import pytest

from app.core.database import engine
from tests.migration_db import alembic, alembic_run, head
from tests.test_gst_documents_migration import (CREDIT_RECORDS, LATE_FEE, PORTAL, REFUSED_DOWNGRADES, RETURNS,
                                                late_fee_settings_up_down_and_up, parents, returns_with_notes)
from tests.test_gst_hsn_list_migration import a_code_twice_stops_the_upgrade, error_of, one_list_up_down_and_up
from tests import test_branches_migration as branches
from tests import test_login_migration as logins
from tests import test_transfers_migration as transfers
from tests import test_instance_migration as instance
from tests.test_gst_migration import BEFORE, CATEGORIES, KEPT, THIS, fill, only_one_current_registration

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="needs PostgreSQL: set TEST_POSTGRES_URL")

NAME = "silvix_test_gst_migration"
MASTERS = {"taxes", "hsn_codes", "product_categories"}
_BLANK = {"boolean": "false", "date": "2026-05-01", "json": "{}", "jsonb": "{}"}


def _url(name: str, driver: str = "postgresql") -> str:
    return engine.url.set(drivername=driver, database=name).render_as_string(hide_password=False)


def _with(name: str, work):
    """``await work(connection)`` on database ``name``."""
    import asyncpg

    async def go():
        con = await asyncpg.connect(_url(name))
        try:
            return await work(con)
        finally:
            await con.close()
    return asyncio.run(go())


def run(sql: str) -> list[tuple]:
    async def work(con):
        return [tuple(r) for r in await con.fetch(sql)]
    return _with(NAME, work)


def _fill(rows_of=fill) -> None:
    """The rows ``rows_of(add)`` asks for."""
    async def work(con):
        columns: dict[str, list] = {}
        for r in await con.fetch("SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = "
                                 "'public' AND is_nullable = 'NO' AND column_default IS NULL AND is_identity = 'NO'"):
            columns.setdefault(r[0], []).append((r[1], r[2]))
        rows = []                                           # rows_of() is not async: note the rows, then insert them in order
        ids: dict[str, int] = {}
        for (table,) in await con.fetch("SELECT table_name FROM information_schema.columns "
                                        "WHERE table_schema = 'public' AND column_name = 'id'"):
            ids[table] = await con.fetchval(f'SELECT coalesce(max(id), 0) FROM "{table}"')

        def add(table: str, **values) -> int:
            ids[table] += 1
            for name, kind in columns.get(table, []):
                if name not in values and name != "id":
                    values[name] = _BLANK.get(kind, "2026-05-01 10:00:00" if kind.startswith("timestamp")
                                              else "0" if kind in ("integer", "bigint", "numeric", "double precision") else "")
            rows.append((table, values, ids[table]))
            return ids[table]

        rows_of(add)
        for table, values, expected in rows:
            literals = ", ".join("NULL" if v is None else "'" + str(v).replace("'", "''") + "'" for v in values.values())    # PostgreSQL gives each its type
            row_id = await con.fetchval(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({literals}) RETURNING id")
            assert row_id == expected, (table, row_id, expected)
    _with(NAME, work)


def contents() -> dict[str, list[dict]]:
    """Every row of every table."""
    async def work(con):
        names = [r[0] for r in await con.fetch("SELECT table_name FROM information_schema.tables "
                                               "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY 1")]
        return {n: sorted((json.loads(r[0]) for r in await con.fetch(f'SELECT to_jsonb(t)::text FROM "{n}" t')), key=str)
                for n in names if n not in ("alembic_version", "audit_logs")}
    return _with(NAME, work)


def structure() -> list[tuple]:
    return run("SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns "
               "WHERE table_schema = 'public' ORDER BY 1, 2") + run(
               "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace = 'public'::regnamespace ORDER BY 1") + run(
               "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1")


@pytest.fixture
def empty():
    """The URL of a database without any table, dropped at the end."""
    async def create(con):
        await con.execute(f"CREATE DATABASE {NAME}")        # fails if it exists: only a database made here is dropped

    async def drop(con):
        await con.execute(f"DROP DATABASE {NAME}")

    _with(engine.url.database, create)
    try:
        yield _url(NAME, "postgresql+asyncpg")
    finally:
        _with(engine.url.database, drop)


@pytest.fixture
def shop(empty):
    """The database at the revision before the release, with the shop's masters."""
    alembic(empty, "upgrade", BEFORE)
    _fill()
    return empty


def test_up_down_and_up_again_with_the_shops_masters(shop):
    before, shape = contents(), structure()
    alembic(shop, "upgrade", THIS)
    after = contents()
    assert set(after) - set(before) == {"gst_registrations", "gst_rates", "import_records"}
    for table in set(before) - MASTERS:                                                     # no other record is touched
        columns = before[table][0].keys() if before[table] else ()
        assert sorted(({k: r[k] for k in columns} for r in after[table]), key=str) == before[table], table
    active = {r[0] for r in run("SELECT label FROM taxes WHERE is_active")}
    assert active == {f"{k} - {r} ({p})" for k, r, p in KEPT} | {"CGST - 9 (Repair)", "SGST - 9 (Repair)", "IGST - 18 (Repair_Others)"}
    assert dict(run("SELECT c.name, h.hsn_code FROM product_categories c JOIN hsn_codes h ON h.id = c.hsn_id")) == {
        name: code for name, (_, code) in CATEGORIES.items()}
    assert run("SELECT tax_source, cgst, cgst_rate, supplier_gstin, tax_amount::text FROM purchases") == [("", None, None, "", "29.26")]
    assert run("SELECT count(*) FROM audit_logs WHERE action = 'migration:c7f2a9e4d1b8'") == [(15 + 4 + 3 + 7,)]

    run("DELETE FROM audit_logs")
    alembic(shop, "downgrade", BEFORE)
    assert contents() == before and structure() == shape                                    # exactly as it was
    alembic(shop, "upgrade", THIS)
    assert run("SELECT count(*) FROM taxes WHERE NOT is_active") == [(15,)]


def test_the_refusals_change_nothing(shop):
    run("UPDATE taxes SET rate = 5 WHERE label = 'IGST - 3 (Expense)'")
    before, shape = contents(), structure()
    r = alembic_run(shop, "upgrade", THIS)
    assert r.returncode != 0 and "NOTHING WAS CHANGED" in r.stderr, r.stderr[-1500:]
    assert contents() == before and structure() == shape
    run("UPDATE taxes SET rate = 3 WHERE label = 'IGST - 3 (Expense)'")
    alembic(shop, "upgrade", THIS)
    run("UPDATE dealers SET gst_reg_type = 'unregistered'")
    before, shape = contents(), structure()
    r = alembic_run(shop, "downgrade", BEFORE)
    assert r.returncode != 0 and "1 dealer(s) with GST details" in r.stderr, r.stderr[-1500:]
    assert contents() == before and structure() == shape


def test_the_database_allows_one_current_registration(shop):
    import asyncpg

    alembic(shop, "upgrade", THIS)
    only_one_current_registration(run, asyncpg.UniqueViolationError)
    assert run("SELECT valid_from::text FROM gst_registrations WHERE valid_to IS NULL") == [("2026-08-01",)]
    assert run("SELECT count(*) FROM gst_registrations") == [(4,)]


# ------------------------------------------------------------------ GST Phase 1B
def test_phase_1b_up_down_and_up_again(shop):
    """The schema is the same as the models; empty, it goes back to exactly what it was; nothing else is touched, except that
    the HSN list gets the goods codes it did not have."""
    alembic(shop, "upgrade", THIS)
    before, shape = contents(), structure()
    alembic(shop, "upgrade", "head")
    alembic(shop, "check")                                                                  # the same as the models
    after = contents()
    known = {r["id"] for r in before["hsn_codes"]}
    assert [r["hsn_code"] for r in after["hsn_codes"] if r["id"] not in known] == ["7112"]
    after["hsn_codes"] = [r for r in after["hsn_codes"] if r["id"] in known]
    for table in before:
        columns = before[table][0].keys() if before[table] else ()
        assert sorted(({k: r[k] for k in columns} for r in after[table]), key=str) == before[table], table
    # Every new table is empty, except that the instance knows who it is (its number series start with the first numbers)
    # and each employee has the one branch.
    assert {t for t in set(after) - set(before) if after[t]} - {"employee_branches"} == {"instance_identity"}
    assert len(after["employee_branches"]) == len(before["employees"])
    alembic(shop, "downgrade", THIS)
    assert contents() == before and structure() == shape
    assert run("SELECT count(*) FROM pg_proc WHERE proname LIKE 'gst\\_%'") == [(0,)]
    alembic(shop, "upgrade", "head")


@pytest.mark.parametrize(("revision", "table", "sql", "text"), REFUSED_DOWNGRADES, ids=[r[1] for r in REFUSED_DOWNGRADES])
def test_phase_1b_downgrade_is_refused_by_any_gst_record(shop, revision, table, sql, text):
    alembic(shop, "upgrade", "head")
    run(sql)
    before, shape = contents(), structure()
    r = alembic_run(shop, "downgrade", THIS)
    assert r.returncode != 0 and "nothing was changed" in r.stderr and text in r.stderr, r.stderr[-1500:]
    assert contents() == before and structure() == shape


# ------------------------------------------------------------------ GST Phase 2
@pytest.mark.parametrize(("revision", "before", "table", "sql", "text"), CREDIT_RECORDS, ids=[f"{c[0]}-{c[2]}" for c in CREDIT_RECORDS])
def test_a_phase_2_record_refuses_its_downgrade(shop, revision, before, table, sql, text):
    """From the newest revision, as the shop would be: the steps above the refusing one are undone as well."""
    alembic(shop, "upgrade", "head")
    _fill(lambda add: parents(add, revision))
    if run(f"SELECT 1 FROM information_schema.columns WHERE table_name = '{table}' AND column_name = 'branch_id' AND is_nullable = 'NO'"):
        run(f"ALTER TABLE {table} ALTER COLUMN branch_id SET DEFAULT 1")                      # the records are written as before the branches
    run(sql)
    records, shape = contents(), structure()
    r = alembic_run(shop, "downgrade", before)
    assert r.returncode != 0 and "nothing was changed" in r.stderr and text in r.stderr, r.stderr[-1500:]
    assert f"before revision {revision}" in r.stderr                                        # this migration refused, not another
    assert contents() == records and structure() == shape
    assert run("SELECT version_num FROM alembic_version") == [(head(),)]


def test_the_late_fee_settings_up_down_and_up(shop):
    import asyncpg

    alembic(shop, "upgrade", PORTAL)
    kept = []

    def same() -> bool:
        kept.append((contents(), structure()))
        return kept[0] == kept[-1]
    late_fee_settings_up_down_and_up(run, lambda *a: alembic(shop, *a), asyncpg.IntegrityConstraintViolationError, same)


def _same():
    kept: dict[str, tuple] = {}
    return lambda name: kept.setdefault(name, now := (contents(), structure())) == now


def test_one_hsn_list_up_down_and_up(shop):
    import asyncpg

    alembic(shop, "upgrade", LATE_FEE)
    one_list_up_down_and_up(run, lambda *a: error_of(shop, *a), asyncpg.UniqueViolationError, _same())


def test_a_code_twice_stops_the_one_hsn_list(shop):
    alembic(shop, "upgrade", LATE_FEE)
    a_code_twice_stops_the_upgrade(run, lambda *a: error_of(shop, *a), _same())


def test_phase_2_steps_back_alone_and_keeps_every_phase_1b_record(shop):
    alembic(shop, "upgrade", RETURNS)
    for _, _, sql, _ in REFUSED_DOWNGRADES:
        run(sql)
    dealer = []

    def rows(add):
        dealer.append(add("dealers", name="E", short_code="E1", unique_id="E1", is_active="true", is_deleted="false"))
        returns_with_notes(add, dealer[0], ("AB/1", "2027-03-31"), ("ab/1", "2027-04-01"))  # one number in two years
    _fill(rows)
    before, shape = contents(), structure()
    alembic(shop, "upgrade", "head")
    assert run("SELECT note_no, kind, dealer_id, fy, purchase_id FROM purchase_return_credit_notes ORDER BY id") == [
        ("AB/1", "CN", dealer[0], "2627", None), ("ab/1", "CN", dealer[0], "2728", None)]
    assert run("SELECT count(*) FROM dealer_ledger_entries WHERE operation LIKE 'pr\\_note%'") == [(0,)]        # nothing is posted
    alembic(shop, "downgrade", RETURNS)
    assert contents() == before and structure() == shape


# ------------------------------------------------------------------ instance and numbers (c1a7e4f9b2d6)
@pytest.fixture
def numbered(empty):
    """The database at the revision before, with a record of every kind of number."""
    alembic(empty, "upgrade", instance.BEFORE)
    _fill(instance.fill_numbers)
    same = _same()
    return run, (lambda *a: error_of(empty, *a)), (lambda: same("numbers"))


def test_every_series_starts_from_the_highest_number_and_goes_back(numbered):
    instance.series_start_and_go_back(*numbered)


@pytest.mark.parametrize(("sql", "text"), instance.UNREADABLE, ids=["bill", "expense", "tag", "branches"])
def test_what_cannot_be_read_stops_the_numbers(numbered, sql, text):
    instance.the_upgrade_refuses(*numbered, sql, text)


@pytest.mark.parametrize(("sql", "text"), instance.FOREIGN, ids=["instance", "branch", "purchase"])
def test_a_number_of_another_instance_or_branch_refuses_the_downgrade(numbered, sql, text):
    instance.the_downgrade_refuses(*numbered, sql, text)


# ------------------------------------------------------------------ branches (d7f3b1a9c5e8)
@pytest.fixture
def branched(empty):
    """The database at the revision before, with money, ledger entries and events."""
    alembic(empty, "upgrade", branches.BEFORE)
    _fill(branches.fill_records)
    same = _same()
    return run, (lambda *a: error_of(empty, *a)), (lambda: same("branches"))


def test_every_record_gets_the_one_branch_and_goes_back(branched):
    import asyncpg

    branches.every_record_gets_the_branch(*branched, asyncpg.IntegrityConstraintViolationError)


def test_a_second_branch_stops_the_upgrade(branched):
    branches.the_upgrade_refuses(*branched)


@pytest.mark.parametrize(("sql", "text"), branches.IN_USE, ids=[t for _, t in branches.IN_USE])
def test_what_the_version_before_cannot_keep_refuses_the_downgrade(branched, sql, text):
    branches.the_downgrade_refuses(*branched, sql, text)


# ------------------------------------------------------------------ transfers and cash (a3c9e5d1b7f4)
@pytest.fixture
def moved(empty):
    alembic(empty, "upgrade", transfers.OLDER)
    _fill(transfers.fill_records)
    alembic(empty, "upgrade", transfers.BEFORE)
    same = _same()
    return run, (lambda *a: error_of(empty, *a)), (lambda: same("transfers"))


def test_pieces_keep_their_branch_and_everything_goes_back(moved):
    import asyncpg

    transfers.pieces_keep_their_branch(*moved, asyncpg.IntegrityConstraintViolationError)


@pytest.mark.parametrize(("sql", "text"), transfers.IN_USE, ids=[t for _, t in transfers.IN_USE])
def test_goods_and_cash_on_the_way_refuse_the_downgrade(moved, sql, text):
    transfers.the_downgrade_refuses(*moved, sql, text)


# ------------------------------------------------------------------ login safety (e2b7f4c9a1d6)
@pytest.fixture
def people(empty):
    alembic(empty, "upgrade", logins.BEFORE)
    _fill(logins.fill_records)
    same = _same()
    return run, (lambda *a: error_of(empty, *a)), (lambda: same("logins"))


def test_logins_stay_and_everything_goes_back(people):
    logins.logins_stay_and_everything_goes_back(*people)


def test_a_second_step_refuses_the_downgrade(people):
    logins.a_second_step_refuses_the_downgrade(*people)
