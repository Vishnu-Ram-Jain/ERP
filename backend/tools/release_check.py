"""Release helper: readiness, verified backup, reconciliation and smoke test of the shop database.

    python -m tools.release_check ready
    python -m tools.release_check backup    --label <release>
    python -m tools.release_check reconcile --backup backups/<file>.db [--corrected <table> ...]
    python -m tools.release_check smoke     --api http://127.0.0.1:8000 --web http://127.0.0.1:5173

The database is only ever opened **read-only**. This program never migrates, restores, overwrites or
deletes a database, never updates code and never starts or stops the application: those stay separate
steps, each with the owner's approval (docs/DEVELOPMENT_WORKFLOW.md §10).

Everything it writes (the backup, and a JSON record with table names, row counts and checksums, never
the contents) goes into ``backend/backups/``, which Git ignores. Exit status 0 means every check passed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
DATABASE = BACKEND / "silvix.db"
BACKUPS = BACKEND / "backups"
# A sign-in during the smoke test adds rows here. Rows that were there before must still be unchanged.
MAY_GROW = ("audit_logs",)


class Refused(Exception):
    """A check failed, or the step would be unsafe."""


def open_read_only(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise Refused(f"there is no database file {path}")
    con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    con.execute("PRAGMA query_only = ON")
    return con


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def tables(con) -> dict[str, list[str]]:
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                       "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {t: [r[1] for r in con.execute(f"PRAGMA table_info({_q(t)})")] for t in names}


def digest(con, table: str, columns: list[str], limit: int | None = None) -> tuple[int, str]:
    """``(rows, checksum)`` of these columns of a table, in row order; of the first ``limit`` rows."""
    h, n = hashlib.sha256(), 0
    end = f" LIMIT {int(limit)}" if limit is not None else ""
    for row in con.execute(f"SELECT {', '.join(map(_q, columns))} FROM {_q(table)} ORDER BY rowid{end}"):
        h.update(repr(row).encode())
        n += 1
    return n, h.hexdigest()


def objects(con) -> set[tuple[str, str, str]]:
    return {tuple(r) for r in con.execute("SELECT type, name, coalesce(sql, '') FROM sqlite_master "
                                          "WHERE name NOT LIKE 'sqlite_%'")}


def snapshot(path: Path) -> dict:
    con = open_read_only(path)
    try:
        con.execute("BEGIN")                                  # one consistent view of every table
        if (bad := con.execute("PRAGMA integrity_check").fetchall()) != [("ok",)]:
            raise Refused(f"{path.name}: integrity check failed ({len(bad)} finding(s))")
        if bad := con.execute("PRAGMA foreign_key_check").fetchall():
            raise Refused(f"{path.name}: {len(bad)} row(s) refer to a record that does not exist")
        found = tables(con)
        revision = [r[0] for r in con.execute("SELECT version_num FROM alembic_version")] if "alembic_version" in found else []
        return {"revision": revision, "tables": {t: list(digest(con, t, c)) for t, c in found.items()}}
    finally:
        con.close()


def _corrections(a, b, table: str, columns: list[str]) -> tuple[list[str], str]:
    """``(problems, note)`` of a table whose rows the migration itself corrects. Every changed or added row must be
    exactly what the migration wrote to the audit log: its old values in the backup and its new values now. After a
    rollback and a second release the entries of a row must follow on from one another without a gap."""
    after_columns = tables(b)[table]
    old = {r[0]: r[1:] for r in a.execute(f"SELECT id, {', '.join(map(_q, columns))} FROM {_q(table)}")}
    now = {r[0]: dict(zip(after_columns, r[1:])) for r in b.execute(
        f"SELECT id, {', '.join(map(_q, after_columns))} FROM {_q(table)}")}
    last = a.execute("SELECT coalesce(max(id), 0) FROM audit_logs").fetchone()[0]
    actions = [f"migration:{r[0]}{way}" for r in b.execute("SELECT version_num FROM alembic_version") for way in ("", ":down")]
    logged: dict[int, list] = {}
    for row_id, was, became in b.execute(
            f"SELECT entity_id, before, after FROM audit_logs WHERE id > ? AND entity_type = ? "
            f"AND action IN ({', '.join('?' * len(actions))}) ORDER BY id", (last, table, *actions)):
        logged.setdefault(row_id, []).append((json.loads(was or "null"), json.loads(became or "null")))
    problems, changed, added = [f"{table}: row {i} is gone" for i in old if i not in now], 0, 0
    for i, row in now.items():
        before_row = dict(zip(columns, old[i])) if i in old else None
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


def compare(before: Path, after: Path, may_grow=MAY_GROW, corrected=()) -> tuple[list[str], list[str]]:
    """``(problems, notes)`` between two databases. After a migration only the columns both have are
    compared; new tables and columns are notes, anything that disappeared is a problem. ``corrected``: the tables
    whose rows this release corrects, checked row by row against the migration's audit entries."""
    a, b = open_read_only(before), open_read_only(after)
    try:
        a.execute("BEGIN"), b.execute("BEGIN")
        ta, tb = tables(a), tables(b)
        problems = [f"{t}: the table is gone" for t in ta if t not in tb]
        problems += [f"{t}: named as corrected, but there is no such table" for t in corrected if t not in ta]
        notes = [f"{t}: new table" for t in tb if t not in ta]
        for t in (t for t in ta if t in tb):
            if gone := [c for c in ta[t] if c not in tb[t]]:
                problems.append(f"{t}: column(s) gone: {', '.join(gone)}")
            if new := [c for c in tb[t] if c not in ta[t]]:
                notes.append(f"{t}: new column(s): {', '.join(new)}")
            shared = [c for c in ta[t] if c in tb[t]]
            if t == "alembic_version" or not shared:
                continue
            old, now = digest(a, t, shared), digest(b, t, shared)
            if old == now:
                continue
            if t in corrected:
                wrong, note = _corrections(a, b, t, shared)
                problems.extend(wrong)
                notes.append(note)
            elif t in may_grow and now[0] > old[0] and digest(b, t, shared, old[0]) == old:
                notes.append(f"{t}: {now[0] - old[0]} row(s) added, earlier rows unchanged")
            else:
                problems.append(f"{t}: changed ({old[0]} rows before, {now[0]} now)")
        rev = [[r[0] for r in c.execute("SELECT version_num FROM alembic_version")] if "alembic_version" in t else []
               for c, t in ((a, ta), (b, tb))]
        if rev[0] != rev[1]:
            notes.append(f"migrated from {', '.join(rev[0]) or 'none'} to {', '.join(rev[1]) or 'none'}")
        elif objects(a) != objects(b):
            problems.append("the structure changed without a migration")
        return problems, notes
    finally:
        a.close(), b.close()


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


def backup(database: Path, folder: Path, label: str, now: dt.datetime) -> tuple[Path, dict]:
    """A new, verified, write-protected copy. Nothing existing is overwritten or removed."""
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", label):
        raise Refused("the label may hold only small letters, digits and single hyphens")
    folder.mkdir(exist_ok=True)
    size = database.stat().st_size if database.is_file() else 0
    if shutil.disk_usage(folder).free < 5 * size + 50_000_000:
        raise Refused("not enough free disk space for a backup")
    live = snapshot(database)
    target = folder / f"silvix-before-{label}-{now:%Y%m%d-%H%M%S}.db"
    if target.exists() or target.with_suffix(".db.part").exists():
        raise Refused(f"{target.name} already exists")
    part = target.with_suffix(".db.part")                     # gets its real name only once it is verified
    source, copy = open_read_only(database), sqlite3.connect(part)
    try:
        source.backup(copy)
    finally:
        source.close(), copy.close()
    if snapshot(part) != live or snapshot(database) != live:
        raise Refused(f"the database changed during the backup: stop the application and repeat ({part.name} is unusable)")
    # Prove that it can be restored: into a scratch file, never over a database in use.
    with tempfile.TemporaryDirectory(prefix="restore-check-", dir=folder) as tmp:
        restored = Path(tmp) / "restored.db"
        shutil.copyfile(part, restored)
        if checksum(restored) != checksum(part) or compare(part, restored) != ([], []) or snapshot(restored) != live:
            raise Refused(f"the backup could not be restored correctly ({part.name} is unusable)")
    part.rename(target)
    target.chmod(0o400)
    return target, {"backup": target.name, "size": target.stat().st_size, "sha256": checksum(target), **live}


def code_heads(backend: Path = BACKEND) -> list[str]:
    """The migration head(s) of the code, read from the files without touching a database."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    config = Config()
    config.set_main_option("script_location", str(backend / "alembic"))
    return sorted(ScriptDirectory.from_config(config).get_heads())


def ready(database: Path) -> tuple[list[str], list[str]]:
    def git(*args):
        return subprocess.run(["git", *args], cwd=BACKEND, check=True, capture_output=True, text=True).stdout.strip()

    problems, notes = [], []
    notes.append(f"code: {git('rev-parse', 'HEAD')} on {git('branch', '--show-current') or 'no branch'}")
    if git("status", "--porcelain", "--untracked-files=no"):
        problems.append("the checkout has uncommitted changes")
    heads, live = code_heads(), snapshot(database)
    notes.append(f"database: {len(live['tables'])} tables, integrity and references correct")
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.release_check", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="step", required=True)
    for name in ("ready", "backup", "reconcile", "smoke"):
        p = sub.add_parser(name)
        if name != "smoke":
            p.add_argument("--database", type=Path, default=DATABASE)
        if name in ("backup", "reconcile"):
            p.add_argument("--folder", type=Path, default=BACKUPS, help="where the backup and the record are kept")
        if name == "backup":
            p.add_argument("--label", required=True)
        if name == "reconcile":
            p.add_argument("--backup", type=Path, required=True)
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
        if a.step == "ready":
            problems, notes = ready(a.database)
        elif a.step == "backup":
            path, record = backup(a.database, a.folder, a.label, now)
            _record(a.folder, f"{path.stem}.json", record)
            problems, notes = [], [f"backup {path}", f"{len(record['tables'])} tables identical, restore proved",
                                   f"sha256 {record['sha256']}"]
        elif a.step == "reconcile":
            snapshot(a.database)                              # integrity and references
            problems, notes = compare(a.backup, a.database, corrected=a.corrected)
            _record(a.folder, f"{a.backup.stem}-reconciled-{now:%Y%m%d-%H%M%S-%f}.json",
                    {"backup": a.backup.name, "problems": problems, "notes": notes, "after": snapshot(a.database)})
        else:
            problems, notes = smoke(a.api.rstrip("/"), a.web.rstrip("/") if a.web else None)
    except Refused as e:
        problems, notes = [str(e)], []
    except (sqlite3.Error, OSError, subprocess.CalledProcessError) as e:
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
