"""Release helper: readiness, verified backup, restore, reconciliation and smoke test of one ERP's database.

    python -m tools.release_check ready
    python -m tools.release_check backup    --label <release>
    python -m tools.release_check restore   --backup backups/<file>.dump --into <new database>
    python -m tools.release_check reconcile --backup backups/<file>.dump [--corrected <table> ...]
    python -m tools.release_check smoke     --api http://127.0.0.1:8000 --web http://127.0.0.1:5173

The ERP's database is only ever opened **read-only**. This program never migrates, overwrites or deletes it, never updates code and
never starts or stops the application: those stay separate steps, each with the owner's approval (docs/DEVELOPMENT_WORKFLOW.md §10).
A restore always goes into a NEW database with a name of its own. The database is the one of the settings (DATABASE_URL); another one
is named with ``--database postgresql://…``.

A backup is three files: the database, the uploaded files with the settings (.env), and a JSON record with table names, row counts and
checksums, never the contents. All go into ``backend/backups/``, which Git ignores. Exit status 0 means every check passed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path

import asyncpg

from app.core.postgres import VERSION
from tools import postgres
from tools.postgres import Database, Refused, name_of, opened
from tools.postgres import quoted as _q

BACKEND = Path(__file__).resolve().parent.parent
BACKUPS = BACKEND / "backups"
# A sign-in during the smoke test adds rows here. Rows that were there before must still be unchanged.
MAY_GROW = ("audit_logs",)


# ------------------------------------------------------------------ what a database holds
def tables(db: Database) -> dict[str, dict[str, str]]:
    """Every table with its columns and their types."""
    out: dict[str, dict[str, str]] = {}
    for table, column, kind in db.rows(
            "SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid "
            "WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped "
            "ORDER BY c.relname, a.attnum"):
        out.setdefault(table, {})[column] = kind
    return out


def keys(db: Database) -> dict[str, list[str]]:
    """The columns that name a record of each table."""
    out: dict[str, list[str]] = {}
    for table, column in db.rows(
            "SELECT c.relname, a.attname FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid, "
            "unnest(k.conkey) WITH ORDINALITY u(num, n) JOIN pg_attribute a ON a.attnum = u.num "
            "WHERE k.contype = 'p' AND c.relnamespace = 'public'::regnamespace AND a.attrelid = c.oid ORDER BY c.relname, u.n"):
        out.setdefault(table, []).append(column)
    return out


def digest(db: Database, table: str, columns: dict[str, str], key: list[str], limit: int | None = None) -> tuple[int, str]:
    """``(rows, checksum)`` of these columns of a table, in the order of its key; of the first ``limit`` rows. PostgreSQL reads every
    value exactly; a number counts by its value (1.5 is 1.50)."""
    values = ", ".join(f"trim_scale({_q(c)})" if kind.startswith("numeric") else f"{_q(c)}::text" for c, kind in columns.items())
    order = ", ".join(map(_q, [c for c in key if c in columns])) or f"ROW({values})::text"
    end = f" LIMIT {int(limit)}" if limit is not None else ""
    [(n, text)] = db.rows(
        f"SELECT count(*), encode(sha256(coalesce(string_agg(h, '' ORDER BY n), '')::bytea), 'hex') FROM (SELECT "
        f"row_number() OVER (ORDER BY {order}) AS n, encode(sha256(convert_to(ROW({values})::text, 'UTF8')), 'hex') AS h "
        f"FROM {_q(table)} ORDER BY n{end}) t")
    return n, text


def objects(db: Database) -> set[tuple[str, str]]:
    """The structure: columns, rules, indexes, triggers and their functions. After a restore PostgreSQL writes the same rule with its
    casts and brackets in other places (``ARRAY['a'::varchar]::text[]``, ``ARRAY[('a'::varchar)::text]``), so these are left out."""
    found = {(f"{t}.{c}", kind) for t, columns in tables(db).items() for c, kind in columns.items()}
    for sql in ("SELECT c.relname || '.' || a.attname, 'NOT NULL ' || a.attnotnull || coalesce(' DEFAULT ' || pg_get_expr(d.adbin, d.adrelid), '') "
                "FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum "
                "WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped",
                "SELECT conrelid::regclass || ' ' || conname, pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE connamespace = 'public'::regnamespace AND conrelid <> 0",
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'",
                "SELECT c.relname || ' ' || t.tgname, pg_get_triggerdef(t.oid) || ' ' || t.tgenabled::text FROM pg_trigger t JOIN pg_class c "
                "ON c.oid = t.tgrelid WHERE NOT t.tgisinternal AND c.relnamespace = 'public'::regnamespace",
                "SELECT proname, pg_get_functiondef(oid) FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND prokind = 'f'"):
        found |= {(str(name), _CASTS.sub("", str(text))) for name, text in db.rows(sql)}
    return found


_CASTS = re.compile(r"::(character varying|text)(\[\])?|[()]")


def counters(db: Database) -> dict[str, tuple[int, int]]:
    """``{table: (the number the next new record gets, the highest number in use)}``; not of a table that may hold one row only."""
    out = {}
    for table, column, counter in db.rows(
            "SELECT c.relname, a.attname, s.oid::regclass::text FROM pg_class s JOIN pg_depend d ON d.classid = 'pg_class'::regclass "
            "AND d.objid = s.oid AND d.deptype IN ('a', 'i') JOIN pg_class c ON c.oid = d.refobjid JOIN pg_attribute a "
            "ON a.attrelid = c.oid AND a.attnum = d.refobjsubid WHERE s.relkind = 'S' AND c.relnamespace = 'public'::regnamespace "
            "AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = c.oid AND pg_get_constraintdef(k.oid) = 'CHECK ((id = 1))') "
            "ORDER BY c.relname"):
        [(last, called)] = db.rows(f"SELECT last_value, is_called FROM {counter}")
        out[table] = (last + 1 if called else last, db.one(f"SELECT coalesce(max({_q(column)}), 0) FROM {_q(table)}"))
    return out


def broken_links(db: Database) -> list[str]:
    """Every link is looked up, not only trusted: records entered while the links were switched off are found too."""
    out = [f"the index {n} is not usable" for (n,) in db.rows("SELECT indexrelid::regclass::text FROM pg_index WHERE NOT indisvalid")]
    out += [f"the rule {n} was never checked" for (n,) in db.rows("SELECT conname FROM pg_constraint WHERE NOT convalidated")]
    for child, cols, parent, targets in db.rows(
            "SELECT c.conrelid::regclass::text, "
            "(SELECT array_agg(quote_ident(a.attname) ORDER BY k.n) FROM unnest(c.conkey) WITH ORDINALITY k(num, n) "
            " JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.num), c.confrelid::regclass::text, "
            "(SELECT array_agg(quote_ident(a.attname) ORDER BY k.n) FROM unnest(c.confkey) WITH ORDINALITY k(num, n) "
            " JOIN pg_attribute a ON a.attrelid = c.confrelid AND a.attnum = k.num) FROM pg_constraint c WHERE c.contype = 'f'"):
        given = " AND ".join(f"x.{c} IS NOT NULL" for c in cols)
        same = " AND ".join(f"p.{t} = x.{c}" for c, t in zip(cols, targets))
        if n := db.one(f"SELECT count(*) FROM {child} x WHERE {given} AND NOT EXISTS (SELECT 1 FROM {parent} p WHERE {same})"):
            out.append(f"{child}: {n} row(s) refer to a record that does not exist")
    return out


def _revision(db: Database, found) -> list[str]:
    return [r[0] for r in db.rows("SELECT version_num FROM alembic_version")] if "alembic_version" in found else []


def snapshot(url: str) -> dict:
    with opened(url, read_only=True) as db, db.moment():
        if bad := broken_links(db):
            raise Refused(f"{name_of(url)}: " + "; ".join(bad))
        numbers = counters(db)
        if behind := [t for t, (following, highest) in numbers.items() if following <= highest]:
            raise Refused(f"{name_of(url)}: the next number of {', '.join(behind)} is in use already")
        found, key = tables(db), keys(db)
        return {"revision": _revision(db, found), "next_numbers": {t: n for t, (n, _) in numbers.items()},
                "tables": {t: list(digest(db, t, c, key.get(t, []))) for t, c in found.items()}}


# ------------------------------------------------------------------ comparing two databases
def _value(value, kind: str):
    """One value the way it can be compared, from a record or from an entry of the audit log (numbers and times are texts there)."""
    if value is None:
        return None
    try:
        if kind.startswith(("numeric", "double", "real")):
            return Decimal(str(value))
        if kind.startswith("timestamp"):
            at = value if isinstance(value, dt.datetime) else dt.datetime.fromisoformat(value)
            return at if at.tzinfo else at.replace(tzinfo=dt.timezone.utc)
    except (ValueError, InvalidOperation):
        return value
    if kind == "boolean":
        return bool(value)
    if kind.startswith("json"):
        return json.loads(value) if isinstance(value, str) else value
    return str(value) if kind == "date" else value


def _corrections(a: Database, b: Database, table: str, columns: dict[str, str]) -> tuple[list[str], str]:
    """``(problems, note)`` of a table whose rows the migration itself corrects. Every changed or added row must be
    exactly what the migration wrote to the audit log: its old values in the backup and its new values now. After a
    rollback and a second release the entries of a row must follow on from one another without a gap."""
    after = tables(b)[table]

    def alike(row: dict | None) -> dict | None:
        return None if row is None else {c: _value(v, after.get(c, "")) for c, v in row.items()}

    def records(db: Database, names) -> dict[int, dict]:
        return {r[0]: alike(dict(zip(names, r[1:]))) for r in db.rows(f"SELECT id, {', '.join(map(_q, names))} FROM {_q(table)}")}

    old, now = records(a, list(columns)), records(b, list(after))
    last = a.one("SELECT coalesce(max(id), 0) FROM audit_logs")
    actions = [f"migration:{r}{way}" for r in _revision(b, tables(b)) for way in ("", ":down")]
    logged: dict[int, list] = {}
    for row_id, was, became in b.rows("SELECT entity_id, before::text, after::text FROM audit_logs WHERE id > $1 AND entity_type = $2 "
                                      "AND action = ANY($3::text[]) ORDER BY id", last, table, actions):
        logged.setdefault(row_id, []).append((alike(json.loads(was or "null")), alike(json.loads(became or "null"))))
    problems, changed, added = [f"{table}: row {i} is gone" for i in old if i not in now], 0, 0
    for i, row in now.items():
        before_row = old.get(i)
        if before_row is not None and before_row == {c: row[c] for c in columns}:
            continue
        entries = logged.get(i, [])
        gap = any(one[1] != following[0] for one, following in zip(entries, entries[1:]))
        if not entries or gap or entries[-1][1] != row or (
                entries[0][0] is not None if before_row is None else
                entries[0][0] is None or {c: entries[0][0].get(c) for c in columns} != before_row):
            problems.append(f"{table}: row {i} was changed or added, but not as the migration recorded it")
        elif before_row is None:
            added += 1
        else:
            changed += 1
    return problems, f"{table}: {changed} row(s) corrected and {added} added, each exactly as the migration recorded it"


def compare(before: str, after: str, may_grow=MAY_GROW, corrected=()) -> tuple[list[str], list[str]]:
    """``(problems, notes)`` between two databases, given by their addresses. After a migration only the columns both have are
    compared; new tables and columns are notes, anything that disappeared is a problem. ``corrected``: the tables
    whose rows this release corrects, checked row by row against the migration's audit entries."""
    with opened(before, read_only=True) as a, opened(after, read_only=True) as b, a.moment(), b.moment():
        ta, tb, key = tables(a), tables(b), keys(a)
        problems = [f"{t}: the table is gone" for t in ta if t not in tb]
        problems += [f"{t}: named as corrected, but there is no such table" for t in corrected if t not in ta]
        notes = [f"{t}: new table" for t in tb if t not in ta]
        for t in (t for t in ta if t in tb):
            if gone := [c for c in ta[t] if c not in tb[t]]:
                problems.append(f"{t}: column(s) gone: {', '.join(gone)}")
            if new := [c for c in tb[t] if c not in ta[t]]:
                notes.append(f"{t}: new column(s): {', '.join(new)}")
            shared = {c: kind for c, kind in ta[t].items() if c in tb[t]}
            if t == "alembic_version" or not shared:
                continue
            old, now = digest(a, t, shared, key.get(t, [])), digest(b, t, shared, key.get(t, []))
            if old == now:
                continue
            if t in corrected:
                wrong, note = _corrections(a, b, t, shared)
                problems.extend(wrong)
                notes.append(note)
            elif t in may_grow and now[0] > old[0] and digest(b, t, shared, key.get(t, []), old[0]) == old:
                notes.append(f"{t}: {now[0] - old[0]} row(s) added, earlier rows unchanged")
            else:
                problems.append(f"{t}: changed ({old[0]} rows before, {now[0]} now)")
        # A number that was given once is never given again, also when its record was refused.
        ca, cb = counters(a), counters(b)
        problems += [f"{t}: the next number went back from {ca[t][0]} to {cb[t][0]}" for t in ca if t in cb and cb[t][0] < ca[t][0]]
        ra, rb = _revision(a, ta), _revision(b, tb)
        if ra != rb:
            notes.append(f"migrated from {', '.join(ra) or 'none'} to {', '.join(rb) or 'none'}")
        elif objects(a) != objects(b):
            problems.append("the structure changed without a migration")
        return problems, notes


# ------------------------------------------------------------------ backup and restore
def checksum(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _ignored(folder: Path) -> bool:
    """Whether Git ignores the folder itself, and not only files with a database ending."""
    r = subprocess.run(["git", "check-ignore", "-q", str(folder.resolve() / "record.json")], cwd=BACKEND, capture_output=True)
    return r.returncode == 0


def _record(folder: Path, name: str, data: dict) -> Path:
    path = folder / name
    with path.open("x", encoding="utf-8") as f:               # never over an earlier record
        json.dump(data, f, indent=1)
    return path


def restore(dump: Path, server: str, name: str) -> str:
    """The database of a backup file as a new database beside the one of ``server``; the address of the new one."""
    if not dump.is_file():
        raise Refused(f"there is no backup file {dump}")
    url = postgres.create(server, name)                       # refused when the name is taken
    try:
        postgres.run_program("pg_restore", url, "--dbname", name, "--no-owner", "--no-privileges", "--exit-on-error", "--single-transaction",
                             str(dump))
    except Refused:
        postgres.drop(server, name)
        raise
    return url


@contextmanager
def scratch(dump: Path, server: str) -> Iterator[str]:
    """A backup as a throw-away database, dropped at the end."""
    name = f"{name_of(server)[:40]}_check_{secrets.token_hex(4)}"
    url = restore(dump, server, name)
    try:
        yield url
    finally:
        postgres.drop(server, name)


def _pack(target: Path, files: Path | None, env_file: Path | None) -> dict[str, str]:
    """The uploaded files and the settings; ``{name: checksum}`` of what is inside, read back from the packed file."""
    wanted = {}
    with tarfile.open(target, "x:gz") as tar:
        for path in sorted(p for p in files.rglob("*") if p.is_file()) if files and files.is_dir() else []:
            wanted[f"files/{path.relative_to(files).as_posix()}"] = checksum(path)
            tar.add(path, f"files/{path.relative_to(files).as_posix()}")
        if env_file and env_file.is_file():
            wanted["settings.env"] = checksum(env_file)
            tar.add(env_file, "settings.env")
    with tarfile.open(target) as tar:
        inside = {m.name: hashlib.file_digest(tar.extractfile(m), "sha256").hexdigest() for m in tar.getmembers()}
    if inside != wanted:
        raise Refused(f"the uploaded files changed during the backup: stop the application and repeat ({target.name} is unusable)")
    return inside


def backup(database: str, folder: Path, label: str, now: dt.datetime, files: Path | None = None,
           env_file: Path | None = None) -> tuple[Path, dict]:
    """A new, verified, write-protected copy. Nothing existing is overwritten or removed."""
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", label):
        raise Refused("the label may hold only small letters, digits and single hyphens")
    folder.mkdir(exist_ok=True)
    live = snapshot(database)
    with opened(database, read_only=True) as db:
        size = db.one("SELECT pg_database_size(current_database())")
    if files and files.is_dir():
        size += sum(p.stat().st_size for p in files.rglob("*") if p.is_file())
    if shutil.disk_usage(folder).free < 5 * size + 50_000_000:
        raise Refused("not enough free disk space for a backup")
    target = folder / f"{name_of(database)}-before-{label}-{now:%Y%m%d-%H%M%S}.dump"
    part = target.with_suffix(".dump.part")                   # gets its real name only once it is verified
    if target.exists() or part.exists():
        raise Refused(f"{target.name} already exists")
    postgres.run_program("pg_dump", database, "--format=custom", "--no-password", "--file", str(part))
    # Prove that it can be restored: into a throw-away database, never over a database in use.
    with scratch(part, database) as restored:
        if compare(database, restored) != ([], []) or snapshot(restored) != live or snapshot(database) != live:
            raise Refused(f"the database changed during the backup: stop the application and repeat ({part.name} is unusable)")
    packed = target.with_suffix(".files.tar.gz")
    inside = _pack(packed, files, env_file)
    part.rename(target)
    target.chmod(0o400), packed.chmod(0o400)
    return target, {"backup": target.name, "size": target.stat().st_size, "sha256": checksum(target), "files": packed.name,
                    "files_sha256": checksum(packed), "file_count": len([n for n in inside if n.startswith("files/")]),
                    "with_settings": "settings.env" in inside, **live}


def verified(dump: Path) -> dict:
    """The record of a backup, after checking that neither of its files changed since."""
    record = dump.with_suffix(".json")
    if not dump.is_file() or not record.is_file():
        raise Refused(f"there is no backup {dump} with its record")
    data = json.loads(record.read_text(encoding="utf-8"))
    if checksum(dump) != data["sha256"]:
        raise Refused(f"{dump.name} is not the file that was made: its checksum differs")
    packed = dump.with_name(data["files"])
    if not packed.is_file() or checksum(packed) != data["files_sha256"]:
        raise Refused(f"{packed.name} is missing or changed")
    return data


def code_heads(backend: Path = BACKEND) -> list[str]:
    """The migration head(s) of the code, read from the files without touching a database."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    config = Config()
    config.set_main_option("script_location", str(backend / "alembic"))
    return sorted(ScriptDirectory.from_config(config).get_heads())


def ready(database: str) -> tuple[list[str], list[str]]:
    def git(*args):
        return subprocess.run(["git", *args], cwd=BACKEND, check=True, capture_output=True, text=True).stdout.strip()

    problems, notes = [], []
    notes.append(f"code: {git('rev-parse', 'HEAD')} on {git('branch', '--show-current') or 'no branch'}")
    if git("status", "--porcelain", "--untracked-files=no"):
        problems.append("the checkout has uncommitted changes")
    heads, live = code_heads(), snapshot(database)
    notes.append(f"database: {len(live['tables'])} tables, all links and next numbers correct")
    with opened(database, read_only=True) as db:
        version = db.one("SHOW server_version").split()[0]
    (notes if version == VERSION else problems).append(f"PostgreSQL {version}" + ("" if version == VERSION else f", expected {VERSION}"))
    if len(heads) != 1:
        problems.append(f"the code has {len(heads)} migration heads")
    if live["revision"] == heads:
        notes.append(f"revision {heads[0]}: no migration needed")
    else:
        notes.append(f"MIGRATION NEEDED: {', '.join(live['revision']) or 'none'} -> {', '.join(heads)} (owner approval)")
    if not _ignored(BACKUPS):
        problems.append("Git does not ignore the backup folder")
    return problems, notes


def _get(url: str) -> tuple[int, bytes]:
    if not re.match(r"http://(localhost|127\.0\.0\.1)(:\d+)?(/|$)", url):
        raise Refused(f"{url}: the smoke test runs only against this computer")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except OSError as e:
        raise Refused(f"{url}: no answer ({type(e).__name__})") from None


CLOSED = ("purchases", "sales", "inventory", "customers", "dealers", "employees", "orders", "expenses",
          "dashboard/summary", "reports/day-book")


def smoke(api: str, web: str | None) -> tuple[list[str], list[str]]:
    """GET requests only, and without signing in, so that nothing is written, not even a sign-in record."""
    problems, notes = [], []
    status, body = _get(f"{api}/api/health")
    try:
        ok = status == 200 and json.loads(body).get("status") == "ok"
    except ValueError:
        ok = False
    (notes if ok else problems).append(f"health: {status}")
    for path in CLOSED:
        status, _ = _get(f"{api}/api/{path}")
        if status != 401:
            problems.append(f"/api/{path} without signing in: {status}, expected 401")
    notes.append(f"{len(CLOSED)} data addresses checked: closed without signing in")
    if web:
        status, body = _get(f"{web}/")
        (notes if status == 200 and b'id="root"' in body else problems).append(f"web page: {status}")
        status, _ = _get(f"{web}/api/health")
        (notes if status == 200 else problems).append(f"web page to API: {status}")
    notes.append("by hand: sign in and open the screens named in the release plan (nothing is saved)")
    return problems, notes


def _settings() -> tuple[str, Path]:
    """The database and the folder of uploads of the ERP whose settings are read here."""
    from app.core.config import settings
    return settings.database_url, Path(settings.storage_dir).resolve()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.release_check", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="step", required=True)
    for name in ("ready", "backup", "restore", "reconcile", "smoke"):
        p = sub.add_parser(name)
        if name != "smoke":
            p.add_argument("--database", help="address of the database; without it, the one of the settings")
        if name in ("backup", "reconcile"):
            p.add_argument("--folder", type=Path, default=BACKUPS, help="where the backup and the record are kept")
        if name == "backup":
            p.add_argument("--label", required=True)
            p.add_argument("--files", type=Path, help="folder of the uploaded files; without it, the one of the settings")
            p.add_argument("--settings", type=Path, default=Path(".env"), help="settings file that belongs to this ERP")
        if name in ("restore", "reconcile"):
            p.add_argument("--backup", type=Path, required=True)
        if name == "restore":
            p.add_argument("--into", required=True, help="name of the new database")
        if name == "reconcile":
            p.add_argument("--corrected", nargs="+", default=[], metavar="TABLE",
                           help="tables whose rows the migration corrects (named in the release plan)")
        if name == "smoke":
            p.add_argument("--api", default="http://127.0.0.1:8000")
            p.add_argument("--web")
    a = ap.parse_args(argv)
    now = dt.datetime.now()
    try:
        if a.step in ("backup", "reconcile") and a.folder.resolve().is_relative_to(BACKEND.parent) and not _ignored(a.folder):
            raise Refused(f"{a.folder} is not ignored by Git: shop data must never be kept there")
        if a.step != "smoke":
            uploads = getattr(a, "files", None) or (None if a.database else _settings()[1])
            database = a.database or _settings()[0]
        if a.step == "ready":
            problems, notes = ready(database)
        elif a.step == "backup":
            path, record = backup(database, a.folder, a.label, now, uploads, None if a.database else a.settings)
            _record(a.folder, f"{path.stem}.json", record)
            problems, notes = [], [f"backup {path}", f"{len(record['tables'])} tables identical, restore proved",
                                   f"{record['file_count']} uploaded file(s)" + (", settings" if record["with_settings"] else ""),
                                   f"sha256 {record['sha256']}"]
        elif a.step == "restore":
            wanted = verified(a.backup)
            got = snapshot(restore(a.backup, database, a.into))
            same = all(got[k] == wanted[k] for k in ("revision", "next_numbers", "tables"))
            problems = [] if same else [f"the new database {a.into} is not what the record of the backup says"]
            notes = [f"new database {a.into}, {len(got['tables'])} tables as in the record of the backup" if same else f"new database {a.into}",
                     f"the uploaded files are in {wanted['files']}"]
        elif a.step == "reconcile":
            verified(a.backup)
            after = snapshot(database)                        # links and next numbers
            with scratch(a.backup, database) as earlier:
                problems, notes = compare(earlier, database, corrected=a.corrected)
            _record(a.folder, f"{a.backup.stem}-reconciled-{now:%Y%m%d-%H%M%S-%f}.json",
                    {"backup": a.backup.name, "problems": problems, "notes": notes, "after": after})
        else:
            problems, notes = smoke(a.api.rstrip("/"), a.web.rstrip("/") if a.web else None)
    except Refused as e:
        problems, notes = [str(e)], []
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, tarfile.TarError, subprocess.CalledProcessError) as e:
        problems, notes = [f"{type(e).__name__}: {e}"], []
    for n in notes:
        print(f"  {n}")
    for p in problems:
        print(f"  PROBLEM: {p}")
    print(f"{a.step}: {'FAILED' if problems else 'passed'}")
    return 1 if problems else 0


if __name__ == "__main__":
    os.umask(0o077)                                           # backups and records: this user only
    sys.exit(main())
