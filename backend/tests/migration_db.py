"""Throw-away PostgreSQL databases for the migration tests (owner instructions 2026-12-12 and 2026-12-30).

Every migration test starts from a database at "the revision before" its migration. Each test gets its OWN copy (isolated state;
nothing is shared between tests), dropped when the test ends. The copies come from template databases built once per test session by
a real ``alembic upgrade`` of an EMPTY database, step by step through ``TEMPLATE_REVISIONS``, in one Alembic process instead of
one full upgrade per test: fresh-database migration coverage is kept, and an Alembic process
(~1.2 s to start) is no longer paid again for every test.

Alembic always runs in a subprocess with ``DATABASE_URL`` pointing at a database made here: never the test database and never a
developer database. Every name starts with the name of this run's own test database, so two runs never meet.
"""
import asyncio
import importlib.util
import itertools
import os
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import asyncpg

from app.core.postgres import NEW_DATABASE

BACKEND = Path(__file__).resolve().parent.parent

# What the database answers when it refuses a record: a rule of a table, a trigger that protects history, or a text that is too long.
IntegrityError = (asyncpg.IntegrityConstraintViolationError, asyncpg.RaiseError, asyncpg.StringDataRightTruncationError)

# The starting revisions the migration tests use, oldest first: each is an ancestor of the
# next in its tuple, so one file can be upgraded through them in turn (the build checks the
# revision reached at every step). Add a revision here when a new migration test needs it.
# Purchase Return to Reporting and Tag Printing were developed side by side after the last shared
# revision (joined by c7a4e1d9f3b8 and f3c6a9d2e7b4), so each of those tuples starts from that shared template.
_SHARED = ("e5c1a7d3f9b2", "f6d2b8e4a7c1", "c9e5a1f3d7b2", "d2f7b4a9c1e6", "b5d7f9a1c3e6",
           "c3e7a9d5f1b4", "d8e2f4a6b1c3")
_BRANCHES = (("a9c4e6f8b2d5", "e7b3d9f1a5c8", "c4f8a2e6d9b1"),
             ("b2df8b917e21", "e7c3a9f1b5d2", "a4d8c2e6f9b3", "b8e3d1f5a2c7", "f3c6a9d2e7b4", "a7e2c9f4b1d6",
              "b3f9d1e7c5a2", "c4e7a1d9b2f6", "e5a2c8f1d7b3", "f7d3a8c5e2b9", "b8e4d1f6a3c7", "c7f2a9e4d1b8",
              "d6e3b9f2a5c1", "e9b5c2d7f4a6", "f1a6d3c8e5b7", "b7d2f4a9c6e1", "d3f8b1c6a4e2",
              "a9e4c2f7d5b1", "c8d2f5a1e7b4", "e4a7c1d9f2b8", "f5b8d2a6c3e1", "c1a7e4f9b2d6",
              "d7f3b1a9c5e8", "a3c9e5d1b7f4", "e2b7f4c9a1d6"))
TEMPLATE_REVISIONS = _SHARED + tuple(rev for branch in _BRANCHES for rev in branch)

_BUILD = r"""
import asyncio, sys
import asyncpg
from alembic import command
from alembic.config import Config

server, work, prefix, how, *revisions = sys.argv[1:]
cfg = Config("alembic.ini")


def sql(database, *statements):
    async def go():
        con = await asyncpg.connect(server, database=database)
        try:
            for s in statements:
                answer = await con.fetch(s) if s.startswith("SELECT") else await con.execute(s)
            return answer
        finally:
            await con.close()
    return asyncio.run(go())


sql(None, f'CREATE DATABASE "{work}" {how}')
for rev in revisions:
    start, _, rev = rev.rpartition(">")
    if start:                                 # a branch: go back to the shared template
        sql(None, f'DROP DATABASE "{work}"', f'CREATE DATABASE "{work}" TEMPLATE "{prefix}{start}"')
    command.upgrade(cfg, rev)
    reached = sql(work, "SELECT version_num FROM alembic_version")[0][0]
    assert reached == rev, f"template build reached {reached}, expected {rev}"
    sql(None, f'CREATE DATABASE "{prefix}{rev}" TEMPLATE "{work}"')
"""

_numbers = itertools.count(1)
_templates_built = False
_made: list[str] = []                           # the databases of the running test
_kept: list[str] = []                           # the templates, for the whole session


# ------------------------------------------------------------------ one connection at a time, without async
class _Loop:
    """The event loop of these connections, in a thread of its own: a test that is itself async can use them too."""
    loop = None

    @classmethod
    def run(cls, work):
        if cls.loop is None:
            cls.loop = asyncio.new_event_loop()
            threading.Thread(target=cls.loop.run_forever, daemon=True).start()
        return asyncio.run_coroutine_threadsafe(work, cls.loop).result(300)


def _own_url():
    from app.core.database import engine
    return engine.url


def url_of(name: str | None = None, driver: str = "postgresql") -> str:
    url = _own_url()
    return url.set(drivername=driver, database=name or url.database).render_as_string(hide_password=False)


def _plain(value):
    """A value as the tests compare it: exact numbers, dates and times (UTC) as text."""
    import datetime as dt
    if isinstance(value, dt.datetime):
        return str(value.astimezone(dt.timezone.utc).replace(tzinfo=None) if value.tzinfo else value)
    return str(value) if isinstance(value, dt.date) else value


def literal(value) -> str:
    """A value as text in SQL; PostgreSQL gives it the type of its column."""
    return "NULL" if value is None else "'" + (str(int(value)) if isinstance(value, bool) else str(value)).replace("'", "''") + "'"


class Rows:
    def __init__(self, rows: list[tuple], columns: list[str]):
        self.rows, self.description = rows, [(c,) for c in columns]

    def fetchall(self) -> list[tuple]:
        rows, self.rows = self.rows, []
        return rows

    def fetchone(self) -> tuple | None:
        return self.rows.pop(0) if self.rows else None

    def __iter__(self) -> Iterator[tuple]:
        return iter(self.fetchall())


class Connection:
    """One connection: a transaction begins with the first statement and ends with commit() or rollback(). A refused statement
    changes nothing and does not end the transaction."""

    def __init__(self, database: str):
        self.con = _Loop.run(asyncpg.connect(url_of(database)))
        self.tx = None
        self.typed = False

    async def _execute(self, sql: str, params) -> Rows:
        if self.tx is None:
            self.tx = self.con.transaction()
            await self.tx.start()
        if params:
            values = iter(params)
            sql = re.sub(r"\?", lambda _: literal(next(values)), sql)
        async with self.con.transaction():
            statement = await self.con.prepare(sql)
            rows = await statement.fetch()
            self.typed |= sql.lstrip()[:6].upper() == "INSERT"
            return Rows([tuple(_plain(v) for v in r) for r in rows], [a.name for a in statement.get_attributes()])

    def execute(self, sql: str, params=()) -> Rows:
        return _Loop.run(self._execute(sql, params))

    def executescript(self, sql: str) -> None:
        for statement in filter(str.strip, sql.split(";")):
            self.execute(statement)

    def unlinked(self, sql: str, params=()) -> Rows:
        """The same for a record whose neighbours do not matter to the test and are left out: links and triggers are not asked."""
        self.execute("SET LOCAL session_replication_role = replica")
        try:
            return self.execute(sql, params)
        finally:
            self.execute("SET LOCAL session_replication_role = origin")

    def commit(self) -> None:
        if self.tx is not None:
            if self.typed:                      # a record typed with its number: the counter goes on after it
                self.execute(_COUNTERS)
                self.typed = False
            _Loop.run(self.tx.commit())
            self.tx = None

    def rollback(self) -> None:
        if self.tx is not None:
            _Loop.run(self.tx.rollback())
            self.tx = None

    def close(self) -> None:
        self.rollback()
        _Loop.run(self.con.close())


_COUNTERS = """DO $$ DECLARE t record; BEGIN
  FOR t IN SELECT c.relname AS name, s.oid::regclass AS counter FROM pg_class s
           JOIN pg_depend d ON d.classid = 'pg_class'::regclass AND d.objid = s.oid AND d.deptype IN ('a', 'i')
           JOIN pg_class c ON c.oid = d.refobjid JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = d.refobjsubid
           WHERE s.relkind = 'S' AND a.attname = 'id' LOOP
    EXECUTE format('SELECT setval(%L, greatest((SELECT max(id) FROM %I), 1), (SELECT max(id) FROM %I) IS NOT NULL)',
                   t.counter, t.name, t.name);
  END LOOP; END $$"""


def connect(database: str) -> Connection:
    return Connection(database)


def _server(*statements: str) -> None:
    async def go():
        con = await asyncpg.connect(url_of())
        try:
            for s in statements:
                await con.execute(s)
        finally:
            await con.close()
    _Loop.run(go())


# ------------------------------------------------------------------ Alembic
def _env(database: str) -> dict:
    return {**os.environ, "DATABASE_URL": url_of(database, "postgresql+asyncpg")}


def alembic_run(db: str, *args: str) -> subprocess.CompletedProcess:
    """Run one Alembic command against ``db``; the caller checks the result."""
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=_env(db),
                          capture_output=True, text=True, timeout=300)


def seed(db: str) -> None:
    """The first records of a new ERP, as ``python -m app.seed`` enters them."""
    r = subprocess.run([sys.executable, "-m", "app.seed"], cwd=BACKEND, env=_env(db), capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]


def alembic(db: str, *args: str) -> subprocess.CompletedProcess:
    """Run one Alembic command against ``db`` and require it to succeed."""
    r = alembic_run(db, *args)
    assert r.returncode == 0, r.stderr[-3000:]
    return r


# ------------------------------------------------------------------ databases
def _prefix() -> str:
    return f"{_own_url().database}_t_"


def _build_templates() -> None:
    global _templates_built
    if _templates_built:
        return
    steps = [*_SHARED, *(f"{_SHARED[-1]}>{rev}" if rev == branch[0] else rev for branch in _BRANCHES for rev in branch)]
    work = f"{_own_url().database}_work"
    _kept.extend([work, *(f"{_prefix()}{rev}" for rev in TEMPLATE_REVISIONS)])
    r = subprocess.run([sys.executable, "-c", _BUILD, url_of(), work, _prefix(), NEW_DATABASE, *steps],
                       cwd=BACKEND, env=_env(work), capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-3000:]
    _templates_built = True


def _new(source: str) -> str:
    name = f"{_own_url().database}_m{next(_numbers)}"
    _server(f'CREATE DATABASE "{name}" {source}')         # fails if it exists: only a database made here is dropped
    _made.append(name)
    return name


def empty_database() -> str:
    """A new database without any table."""
    return _new(NEW_DATABASE)


def copy_of(database: str) -> str:
    return _new(f'TEMPLATE "{database}"')


def keep(database: str) -> None:
    """Dropped at the end of the run, not after the present test: something several tests copy."""
    _made.remove(database)
    _kept.append(database)


def database_at(revision: str) -> str:
    """The name of a new database at ``revision``, which only the calling test uses."""
    if revision not in TEMPLATE_REVISIONS:
        raise ValueError(f"No template at {revision}; add it to TEMPLATE_REVISIONS (oldest first).")
    _build_templates()
    return copy_of(f"{_prefix()}{revision}")


def models_database() -> str:
    """A new database with the tables, indexes and triggers the models themselves create."""
    from app.core.database import Base
    name = empty_database()

    async def go():
        from sqlalchemy.ext.asyncio import create_async_engine
        engine = create_async_engine(url_of(name, "postgresql+asyncpg"))
        try:
            async with engine.begin() as con:
                await con.run_sync(Base.metadata.create_all)
        finally:
            await engine.dispose()
    _Loop.run(go())
    return name


def drop_made(names: list[str]) -> None:
    """Called after every test with its own databases, and at the end of the run with the templates (conftest.py)."""
    if names:
        _server(*(f'DROP DATABASE IF EXISTS "{n}" WITH (FORCE)' for n in names))
        names.clear()


# ------------------------------------------------------------------ what a database holds
def tables(con: Connection) -> set[str]:
    return {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
                                      "AND table_type = 'BASE TABLE'")}


def columns(con: Connection, table: str) -> list[str]:
    return [r[0] for r in con.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                                      "AND table_name = ? ORDER BY ordinal_position", (table,))]


def definition(con: Connection, table: str) -> list[str]:
    """The columns and rules of a table, in any order. CURRENT_TIMESTAMP and now() are two spellings of the same."""
    return sorted(r[0] for r in con.execute(
        "SELECT a.attname || ' ' || format_type(a.atttypid, a.atttypmod) || CASE WHEN a.attnotnull THEN ' NOT NULL' ELSE '' END "
        "|| coalesce(' DEFAULT ' || replace(pg_get_expr(d.adbin, d.adrelid), 'CURRENT_TIMESTAMP', 'now()'), '') FROM pg_attribute a "
        "LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
        "WHERE a.attrelid = ?::regclass AND a.attnum > 0 AND NOT a.attisdropped "
        "UNION ALL SELECT conname || ' ' || pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = ?::regclass",
        (f'"{table}"', f'"{table}"')))


def objects(con: Connection, names=None, kinds=("index", "trigger")) -> dict[str, str]:
    """Every index, and every trigger with the function it calls, of these tables (all, if none are named)."""
    out = {}
    if "index" in kinds:
        out |= {n: sql for t, n, sql in con.execute("SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
                if names is None or t in names}
    if "trigger" in kinds:
        out |= {n: sql for t, n, sql in con.execute(
            "SELECT c.relname, t.tgname, pg_get_triggerdef(t.oid) || ' ' || p.prosrc FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "JOIN pg_proc p ON p.oid = t.tgfoid WHERE NOT t.tgisinternal") if names is None or t in names}
    return out


def rows(con: Connection, table: str) -> list[tuple]:
    """Every record of a table, in the order of its number (or of its first column)."""
    return con.execute(f'SELECT * FROM "{table}" ORDER BY {"id" if "id" in columns(con, table) else 1}').fetchall()


def contents(con: Connection, without=("alembic_version",)) -> dict[str, list[tuple]]:
    return {t: sorted(con.execute(f'SELECT * FROM "{t}"').fetchall(), key=str) for t in sorted(tables(con) - set(without))}


def structure(con: Connection, without=("alembic_version",)) -> dict:
    names = tables(con) - set(without)
    return {**{t: definition(con, t) for t in names}, "": objects(con, names)}


def problems(con: Connection) -> list[str]:
    """Records whose link leads nowhere, and indexes or rules the database does not trust. Every link is looked up: records that
    were entered with unlinked() are found too."""
    out = [f"index {n}" for (n,) in con.execute("SELECT indexrelid::regclass::text FROM pg_index WHERE NOT indisvalid")]
    out += [f"rule {n}" for (n,) in con.execute("SELECT conname FROM pg_constraint WHERE NOT convalidated")]
    for name, child, cols, parent, targets in con.execute(
            "SELECT c.conname, c.conrelid::regclass::text, "
            "(SELECT array_agg(quote_ident(a.attname) ORDER BY k.n) FROM unnest(c.conkey) WITH ORDINALITY k(num, n) "
            " JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.num), c.confrelid::regclass::text, "
            "(SELECT array_agg(quote_ident(a.attname) ORDER BY k.n) FROM unnest(c.confkey) WITH ORDINALITY k(num, n) "
            " JOIN pg_attribute a ON a.attrelid = c.confrelid AND a.attnum = k.num) FROM pg_constraint c WHERE c.contype = 'f'"):
        given = " AND ".join(f"x.{c} IS NOT NULL" for c in cols)
        same = " AND ".join(f"p.{t} = x.{c}" for c, t in zip(cols, targets))
        n = con.execute(f"SELECT count(*) FROM {child} x WHERE {given} AND NOT EXISTS (SELECT 1 FROM {parent} p WHERE {same})").fetchone()[0]
        if n:
            out.append(f"{name}: {n}")
    return out


_BLANK = {"boolean": "false", "date": "2026-05-01", "json": "{}", "jsonb": "{}"}


def insert(con: Connection, table: str, **values) -> int | None:
    """Insert a row, giving every other NOT NULL column without a default a blank value. Neighbours that do not matter to a test
    may be left out."""
    for name, kind in con.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = 'public' AND "
                                  "table_name = ? AND is_nullable = 'NO' AND column_default IS NULL AND is_identity = 'NO'", (table,)):
        if name not in values:
            values[name] = _BLANK.get(kind, "2026-05-01 10:00:00" if kind.startswith("timestamp")
                                      else "0" if kind in ("smallint", "integer", "bigint", "numeric", "double precision") else "")
    marks = ", ".join("?" for _ in values)
    has_id = "id" in columns(con, table)
    sql = f'INSERT INTO "{table}" ({", ".join(values)}) VALUES ({marks}){" RETURNING id" if has_id else ""}'
    try:
        row = con.execute(sql, list(values.values()))
    except asyncpg.ForeignKeyViolationError:
        if has_id and "id" not in values:                    # the refused attempt has used up a number
            con.execute("SELECT setval(s, currval(s), false) FROM pg_get_serial_sequence(?, 'id') s", (f'"{table}"',))
        row = con.unlinked(sql, list(values.values()))
    return row.fetchone()[0] if has_id else None


def compare(before: str, after: str, **how) -> tuple[list[str], list[str]]:
    """The release tool's comparison of two databases of a test: ``(problems, notes)``."""
    from tools import release_check
    return release_check.compare(url_of(before), url_of(after), **how)


def neighbours(con: Connection) -> None:
    """The people and pieces a tag printing record belongs to."""
    insert(con, "users", id=1, username="printer", full_name="Printer", role_id=insert(con, "roles", name="Printer"))
    for number in (7, 8, 9):
        insert(con, "products", id=number, tag_number=f"T{number}", name="Ring", status="in_stock",
               branch_id=con.execute("SELECT min(id) FROM branches").fetchone()[0] or insert(con, "branches", code="M", name="Main"))
    con.commit()


def head() -> str:
    """The newest revision (the only one without a follower)."""
    files = [p.read_text(encoding="utf-8") for p in (BACKEND / "alembic" / "versions").glob("*.py")]
    ids = {m[1]: s for s in files if (m := re.search(r"^revision[^=]*= *['\"](\w+)", s, re.M))}
    followed = {r for s in ids.values() for r in re.findall(r"\w{12}", re.search(r"^down_revision[^=]*=(.*)", s, re.M)[1])}
    [last] = set(ids) - followed
    return last


def migration(revision: str):
    """The module of one migration, for the rules and texts it carries itself."""
    path = next((BACKEND / "alembic" / "versions").glob(f"{revision}_*.py"))
    spec = importlib.util.spec_from_file_location(f"m_{revision}", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m
