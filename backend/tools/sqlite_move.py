"""TEMPORARY (owner decision 2026-12-30): moves the records of an ERP from its SQLite file to PostgreSQL, and in an emergency back.

    python -m tools.sqlite_move to-postgres --sqlite silvix.db --into <new database>
    python -m tools.sqlite_move compare     --sqlite silvix.db --database postgresql://…
    python -m tools.sqlite_move to-sqlite   --database postgresql://… --original <the protected silvix.db> --out <new file>.db

The ERP itself no longer knows SQLite. The way back is for the last SQLite version of the ERP (Git tag release-2026-12-30-last-sqlite):
it carries every record made since the move into a file which that version can open. When the owner no longer wants a way back, this
file, tests/test_sqlite_move.py and tests/data/sqlite_schema.sql are deleted; nothing else uses them.

Nothing existing is changed: the SQLite file is only read, a database or file of the given name must not exist yet, and when a single
value differs the new one is removed again. Exit status 0 means that every record was compared and is the same.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from pathlib import Path

import asyncpg

from tools import postgres
from tools import release_check as rc
from tools.postgres import Database, Refused, name_of, opened
from tools.postgres import quoted as _q

BACKEND = Path(__file__).resolve().parent.parent
SHOWN = 10                                                   # differences listed of each table


# ------------------------------------------------------------------ one value
def exact(value, kind: str):
    """A value of the SQLite file as the PostgreSQL column of this type holds it. ValueError when that would change it."""
    if value is None:
        return None
    if kind in ("integer", "bigint", "smallint"):
        if type(value) is int or (type(value) is float and value.is_integer()):
            return int(value)
    elif kind.startswith("numeric"):
        if type(value) in (int, float, str):
            given = Decimal(repr(value) if type(value) is float else value)
            if "," not in kind:
                return given
            digits, scale = (int(n) for n in kind[kind.index("(") + 1:-1].split(","))
            kept = given.quantize(Decimal(1).scaleb(-scale), ROUND_HALF_EVEN)
            # SQLite keeps 10.1 as the nearest binary number; only that difference may disappear, never a digit somebody entered.
            if abs(kept - given) <= abs(given) * Decimal("1e-14") and abs(kept) < Decimal(10) ** (digits - scale):
                return kept
    elif kind == "boolean":
        if type(value) is int and value in (0, 1):
            return bool(value)
    elif kind == "date":
        if type(value) is str:
            return dt.date.fromisoformat(value)
    elif kind.startswith("timestamp"):
        if type(value) is str:
            at = dt.datetime.fromisoformat(value)
            if kind == "timestamp without time zone":
                return at
            return at.astimezone(dt.timezone.utc) if at.tzinfo else at.replace(tzinfo=dt.timezone.utc)
    elif kind.startswith("json"):
        json.loads(value)
        return value
    elif type(value) is str and "\0" not in value:
        limit = int(kind[kind.index("(") + 1:-1]) if "(" in kind else None
        if limit is None or len(value) <= limit:
            return value
    raise ValueError(f"does not fit {kind}")


def as_sqlite(value, kind: str):
    """The way the last SQLite version writes the same value."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dt.datetime):
        at = value.astimezone(dt.timezone.utc).replace(tzinfo=None) if value.tzinfo else value
        return at.isoformat(" ", "microseconds")
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


# ------------------------------------------------------------------ the SQLite side
def open_sqlite(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise Refused(f"there is no file {path}")
    con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    con.execute("PRAGMA query_only = ON")
    con.execute("BEGIN")
    if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or con.execute("PRAGMA foreign_key_check").fetchall():
        con.close()
        raise Refused(f"{path.name} is damaged or has a record that refers to nothing")
    return con


def sqlite_tables(con) -> dict[str, list[str]]:
    names = [n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {t: [r[1] for r in con.execute(f"PRAGMA table_info({_q(t)})")] for t in names}


def sqlite_revision(con) -> list[str]:
    return [r[0] for r in con.execute("SELECT version_num FROM alembic_version")]


def sqlite_rows(con, table: str, columns: dict[str, str]) -> tuple[dict[tuple, tuple], list[str]]:
    """Every record under its key, exact, and what cannot be kept exactly."""
    out, wrong = {}, []
    names = list(columns)
    order = [c for c in ("id", "request_id", "user_id", "role_id", "permission_id") if c in names] if "id" not in names else ["id"]
    for row in con.execute(f"SELECT {', '.join(map(_q, names))} FROM {_q(table)}"):
        values, key = [], tuple(row[names.index(c)] for c in order) or row
        for name, value in zip(names, row):
            try:
                values.append(exact(value, columns[name]))
            except (ValueError, InvalidOperation) as e:
                wrong.append(f"{table} {key}: {name} {e}")
                values.append(None)
        if key in out:
            raise Refused(f"{table}: the key {key} is there twice")
        out[key] = tuple(values)
    return out, wrong


def _same_shape(con, db: Database) -> dict[str, dict[str, str]]:
    """The tables and columns must be the same on both sides, and of the same version of the ERP."""
    here, there = sqlite_tables(con), rc.tables(db)
    if (a := sqlite_revision(con)) != (b := rc._revision(db, there)):
        raise Refused(f"the SQLite file is at {a or 'no version'} and the PostgreSQL database at {b or 'no version'}: both must be of the "
                      "same version of the ERP")
    if odd := sorted(set(here) ^ set(there)) + [f"{t}.{c}" for t in here if t in there for c in set(here[t]) ^ set(there[t])]:
        raise Refused(f"only one of the two has {', '.join(odd[:SHOWN])}")
    return there


# ------------------------------------------------------------------ comparing
def _pg_rows(db: Database, table: str, columns: dict[str, str]) -> dict[tuple, tuple]:
    names = list(columns)
    order = ["id"] if "id" in names else [c for c in ("request_id", "user_id", "role_id", "permission_id") if c in names]
    return {tuple(r[names.index(c)] for c in order) or r: r for r in db.rows(f"SELECT {', '.join(map(_q, names))} FROM {_q(table)}")}


def _sums(con, db: Database, table: str, columns: dict[str, str]) -> list[str]:
    """A second look that does not use exact(): each database counts and adds up by itself."""
    here, there, names = ["count(*)"], ["count(*)"], ["rows"]
    for c, kind in columns.items():
        if kind.startswith("numeric(") or kind in ("integer", "bigint"):
            scale = int(kind[:-1].split(",")[1]) if "," in kind else 0
            here.append(f"coalesce(sum(CAST(round({_q(c)} * 1e{scale}) AS INTEGER)), 0)")
            there.append(f"coalesce(sum({_q(c)} * 1e{scale}), 0)")
        elif kind == "boolean":
            here.append(f"coalesce(sum({_q(c)}), 0)")
            there.append(f"count(*) FILTER (WHERE {_q(c)})")
        elif kind.startswith(("character", "text")):
            here.append(f"coalesce(sum(length({_q(c)})), 0)")
            there.append(f"coalesce(sum(length({_q(c)})), 0)")
        elif kind == "date" or kind.startswith("timestamp"):
            here.append(f"coalesce(sum(CAST(strftime('%s', substr({_q(c)}, 1, 19)) AS INTEGER)), 0)")
            there.append(f"coalesce(sum(floor(extract(epoch FROM {_q(c)}))), 0)")
        else:
            here.append(f"count({_q(c)})")
            there.append(f"count({_q(c)})")
        names.append(c)
    a = con.execute(f"SELECT {', '.join(here)} FROM {_q(table)}").fetchone()
    [b] = db.rows(f"SELECT {', '.join(there)} FROM {_q(table)}")
    return [f"{table}: the total of {n} differs" for n, x, y in zip(names, a, b) if Decimal(x) != Decimal(y)]


def compare(file: Path, url: str) -> tuple[list[str], dict]:
    """``(problems, counts)``: every value of every record of every table, both ways, then the totals, links and next numbers."""
    problems, rows, values = [], 0, 0
    with closing(open_sqlite(file)) as con, opened(url, read_only=True) as db, db.moment():
        tables = _same_shape(con, db)
        for table, columns in tables.items():
            here, wrong = sqlite_rows(con, table, columns)
            there = _pg_rows(db, table, columns)
            wrong += [f"{table} {k}: missing in PostgreSQL" for k in here if k not in there]
            wrong += [f"{table} {k}: only in PostgreSQL" for k in there if k not in here]
            for k, row in here.items():
                if k in there and row != there[k]:
                    wrong += [f"{table} {k}: {c} differs" for c, x, y in zip(columns, row, there[k]) if x != y]
            wrong += _sums(con, db, table, columns)
            problems += wrong[:SHOWN] + ([f"{table}: {len(wrong) - SHOWN} more"] if len(wrong) > SHOWN else [])
            rows, values = rows + len(here), values + len(here) * len(columns)
        problems += rc.broken_links(db)
        problems += [f"{t}: the next number {n} is in use already" for t, (n, highest) in rc.counters(db).items() if n <= highest]
    return problems, {"tables": len(tables), "rows": rows, "values": values}


# ------------------------------------------------------------------ there
def _checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _structure(url: str, revision: str) -> None:
    done = subprocess.run([sys.executable, "-m", "alembic", "upgrade", revision], cwd=BACKEND, capture_output=True, text=True,
                          env={**os.environ, "DATABASE_URL": postgres.plain(url).replace("postgresql:", "postgresql+asyncpg:", 1)})
    if done.returncode:
        raise Refused(f"the tables could not be made: {done.stderr.strip()[-800:]}")


def to_postgres(file: Path, server: str, name: str, owner: str | None = None) -> tuple[str, dict]:
    """A new database with everything of the file. ``server``: a user who may make databases and switch the links off meanwhile."""
    before = _checksum(file) if file.is_file() else ""
    with closing(open_sqlite(file)) as con:
        [revision] = sqlite_revision(con)
        url = postgres.create(server, name, owner)
        try:
            _structure(url, revision)
            with opened(url) as db:
                tables = _same_shape(con, db)
                db.run("BEGIN", "SET LOCAL session_replication_role = replica")
                wrong: list[str] = []
                for table, columns in tables.items():
                    if table == "alembic_version":
                        continue
                    found, bad = sqlite_rows(con, table, columns)
                    wrong += bad
                    db.run(f"DELETE FROM {_q(table)}")               # what the empty structure brought with it
                    if found and not wrong:
                        db.many(table, list(columns), list(found.values()))
                if wrong:
                    raise Refused(f"{len(wrong)} value(s) cannot be kept exactly: " + "; ".join(wrong[:SHOWN]))
                set_counters(db)
                db.run("COMMIT")
                if owner:
                    _give(db, owner)
                db.run("ANALYZE")
            problems, counts = compare(file, url)
            if _checksum(file) != before:
                problems.append("the file changed meanwhile: stop the ERP and repeat")
            if problems:
                raise Refused("; ".join(problems[:SHOWN]))
        except BaseException:
            postgres.drop(server, name)                              # only the one made above
            raise
    return url, counts


def set_counters(db: Database) -> None:
    """The next record of every table gets the number after the highest one, as SQLite would give it."""
    for table, column in db.rows(
            "SELECT c.relname, a.attname FROM pg_class s JOIN pg_depend d ON d.classid = 'pg_class'::regclass AND d.objid = s.oid "
            "AND d.deptype IN ('a', 'i') JOIN pg_class c ON c.oid = d.refobjid JOIN pg_attribute a ON a.attrelid = c.oid "
            "AND a.attnum = d.refobjsubid WHERE s.relkind = 'S' AND c.relnamespace = 'public'::regnamespace"):
        db.rows(f"SELECT setval(pg_get_serial_sequence($1, $2), coalesce(max({_q(column)}), 0) + 1, false) FROM {_q(table)}", _q(table), column)


def _give(db: Database, owner: str) -> None:
    """The ERP's own user owns its tables; the user who moved the records does not keep them."""
    db.run(f"ALTER SCHEMA public OWNER TO {_q(owner)}")
    for kind, name in db.rows("SELECT CASE relkind WHEN 'S' THEN 'SEQUENCE' ELSE 'TABLE' END, relname FROM pg_class c WHERE relnamespace = "
                              "'public'::regnamespace AND relkind IN ('r', 'S') ORDER BY relkind"):
        if kind == "TABLE" or not db.one("SELECT 1 FROM pg_depend WHERE classid = 'pg_class'::regclass AND deptype IN ('a', 'i') "
                                         "AND objid = $1::regclass", f"public.{_q(name)}"):
            db.run(f"ALTER {kind} public.{_q(name)} OWNER TO {_q(owner)}")
    for (signature,) in db.rows("SELECT oid::regprocedure::text FROM pg_proc WHERE pronamespace = 'public'::regnamespace"):
        db.run(f"ALTER FUNCTION {signature} OWNER TO {_q(owner)}")


# ------------------------------------------------------------------ and back
def to_sqlite(url: str, original: Path, out: Path) -> tuple[Path, dict]:
    """A copy of the protected file of the move, brought to what PostgreSQL holds now. A record that did not change since the move stays
    as it is in the file, bit by bit; the file's own rules are put back word for word."""
    if out.exists():
        raise Refused(f"{out} is there already")
    part = out.with_name(out.name + ".part")
    if part.exists():
        raise Refused(f"{part} is there already")
    changed = {"kept": 0, "changed": 0, "added": 0, "removed": 0}
    try:
        with closing(open_sqlite(original)) as old, opened(url, read_only=True) as db, db.moment():
            tables = _same_shape(old, db)
            shutil.copyfile(original, part)
            part.chmod(0o600)
            with closing(sqlite3.connect(part, isolation_level=None)) as con:
                con.execute("PRAGMA foreign_keys = OFF")
                con.execute("BEGIN EXCLUSIVE")
                guards = con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY rowid").fetchall()
                for name, _ in guards:
                    con.execute(f"DROP TRIGGER {_q(name)}")
                for table, columns in tables.items():
                    if table == "alembic_version":
                        continue
                    before, wrong = sqlite_rows(old, table, columns)
                    if wrong:
                        raise Refused("; ".join(wrong[:SHOWN]))
                    now, key = _pg_rows(db, table, columns), "id" if "id" in columns else None
                    keys = [key] if key else [c for c in ("request_id", "user_id", "role_id", "permission_id") if c in columns]
                    gone = [k for k in before if now.get(k) != before[k]]
                    con.executemany(f"DELETE FROM {_q(table)} WHERE {' AND '.join(f'{_q(c)} = ?' for c in keys)}", gone)
                    new = [[as_sqlite(v, kind) for v, kind in zip(row, columns.values())] for k, row in now.items() if before.get(k) != row]
                    con.executemany(f"INSERT INTO {_q(table)} ({', '.join(map(_q, columns))}) VALUES ({', '.join('?' * len(columns))})", new)
                    changed["kept"] += len(before) - len(gone)
                    changed["changed"] += len([k for k in gone if k in now])
                    changed["removed"] += len([k for k in gone if k not in now])
                    changed["added"] += len([k for k in now if k not in before])
                for _, sql in guards:
                    con.execute(sql)
                con.execute("COMMIT")
                if con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name").fetchall() != sorted(guards):
                    raise Refused("the rules of the file are not what they were")
        problems, counts = compare(part, url)
        if problems:
            raise Refused("; ".join(problems[:SHOWN]))
        part.rename(out)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return out, {**counts, **changed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.sqlite_move", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="step", required=True)
    for name in ("to-postgres", "compare", "to-sqlite"):
        p = sub.add_parser(name)
        if name != "to-sqlite":
            p.add_argument("--sqlite", type=Path, required=True, help="the SQLite file; it is only read")
        if name == "to-postgres":
            p.add_argument("--server", required=True, help="address with the administrator of PostgreSQL (tools.database shows it)")
            p.add_argument("--into", required=True, help="name of the new database")
            p.add_argument("--owner", help="the ERP's own user in PostgreSQL")
        else:
            p.add_argument("--database", required=True)
        if name == "to-sqlite":
            p.add_argument("--original", type=Path, required=True, help="the protected SQLite file of the move")
            p.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    try:
        if a.step == "to-postgres":
            url, counts = to_postgres(a.sqlite, a.server, a.into, a.owner)
            notes, problems = [f"new database {name_of(url)}"], []
        elif a.step == "compare":
            problems, counts = compare(a.sqlite, a.database)
            notes = []
        else:
            out, counts = to_sqlite(a.database, a.original, a.out)
            notes, problems = [f"new file {out}: {counts['kept']} records unchanged since the move, {counts['changed']} changed, "
                               f"{counts['added']} new, {counts['removed']} removed"], []
        notes.append(f"{counts['tables']} tables, {counts['rows']} records, {counts['values']} values compared")
    except Refused as e:
        problems, notes = [str(e)], []
    except (sqlite3.Error, asyncpg.PostgresError, asyncpg.InterfaceError, OSError) as e:
        problems, notes = [f"{type(e).__name__}: {e}"], []
    for n in notes:
        print(f"  {n}")
    for p in problems:
        print(f"  PROBLEM: {p}")
    print(f"{a.step}: {'FAILED, nothing was made' if problems else 'passed, every record is the same'}")
    return 1 if problems else 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
