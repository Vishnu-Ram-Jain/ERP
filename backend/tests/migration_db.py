"""Throw-away SQLite databases for the migration tests (owner instruction 2026-12-12).

Every migration test starts from a database at "the revision before" its migration. Each
test gets its OWN copy (isolated state; nothing is shared between tests). The copies come
from template databases built once per test session by a real ``alembic upgrade`` of an
EMPTY file, step by step through ``TEMPLATE_REVISIONS``, in one Alembic process instead of
one full upgrade per test: fresh-database migration coverage is kept, and an Alembic process
(~1.2 s to start) is no longer paid again for every test.

Alembic always runs in a subprocess with ``DATABASE_URL`` pointing at a file of its own in
a new temporary folder: never the test database and never a developer database.
"""
import atexit
import importlib.util
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent

# The starting revisions the migration tests use, oldest first: each is an ancestor of the
# next in its tuple, so one file can be upgraded through them in turn (the build checks the
# revision reached at every step). Add a revision here when a new migration test needs it.
# Purchase Return to Reporting and Tag Printing were developed side by side after the last shared
# revision (joined by c7a4e1d9f3b8 and f3c6a9d2e7b4), so each of those tuples starts from that shared template.
_SHARED = ("e5c1a7d3f9b2", "f6d2b8e4a7c1", "c9e5a1f3d7b2", "d2f7b4a9c1e6", "b5d7f9a1c3e6",
           "c3e7a9d5f1b4", "d8e2f4a6b1c3")
_BRANCHES = (("a9c4e6f8b2d5", "e7b3d9f1a5c8", "c4f8a2e6d9b1"),
             ("b2df8b917e21", "e7c3a9f1b5d2", "a4d8c2e6f9b3", "b8e3d1f5a2c7", "f3c6a9d2e7b4", "a7e2c9f4b1d6",
              "b8e4d1f6a3c7", "c7f2a9e4d1b8", "d6e3b9f2a5c1", "e9b5c2d7f4a6", "f1a6d3c8e5b7", "b7d2f4a9c6e1", "d3f8b1c6a4e2",
              "a9e4c2f7d5b1", "c8d2f5a1e7b4", "e4a7c1d9f2b8", "f5b8d2a6c3e1", "c1a7e4f9b2d6",
              "d7f3b1a9c5e8", "a3c9e5d1b7f4"))
TEMPLATE_REVISIONS = _SHARED + tuple(rev for branch in _BRANCHES for rev in branch)

_BUILD = r"""
import sqlite3, sys
from alembic import command
from alembic.config import Config

work, out_dir, *revisions = sys.argv[1:]
cfg = Config("alembic.ini")
for rev in revisions:
    start, _, rev = rev.rpartition(">")
    if start:                                 # a branch: go back to the shared template
        src, dst = sqlite3.connect(f"{out_dir}/{start}.db"), sqlite3.connect(work)
        src.backup(dst)
        dst.close()
        src.close()
    command.upgrade(cfg, rev)
    src = sqlite3.connect(work)
    reached = src.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    assert reached == rev, f"template build reached {reached}, expected {rev}"
    dst = sqlite3.connect(f"{out_dir}/{rev}.db")
    src.backup(dst)
    dst.close()
    src.close()
"""

_template_dir: Path | None = None


def _env(db: Path | str) -> dict:
    """``db``: a file, or the URL of a throw-away PostgreSQL database (test_gst_migration_postgres.py)."""
    return {**os.environ, "DATABASE_URL": db if str(db).startswith("postgresql") else f"sqlite+aiosqlite:///{db}"}


def alembic_run(db: Path | str, *args: str) -> subprocess.CompletedProcess:
    """Run one Alembic command against ``db``; the caller checks the result."""
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=_env(db),
                          capture_output=True, text=True, timeout=300)


def alembic(db: Path | str, *args: str) -> subprocess.CompletedProcess:
    """Run one Alembic command against ``db`` and require it to succeed."""
    r = alembic_run(db, *args)
    assert r.returncode == 0, r.stderr[-3000:]
    return r


def _templates() -> Path:
    global _template_dir
    if _template_dir is None:
        folder = Path(tempfile.mkdtemp(prefix="silvix_migration_templates_"))
        atexit.register(shutil.rmtree, folder, True)
        work = folder / "work.db"
        steps = [*_SHARED, *(f"{_SHARED[-1]}>{rev}" if rev == branch[0] else rev for branch in _BRANCHES for rev in branch)]
        r = subprocess.run([sys.executable, "-c", _BUILD, str(work), str(folder), *steps],
                           cwd=BACKEND, env=_env(work), capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stderr[-3000:]
        _template_dir = folder
    return _template_dir


def database_at(revision: str, path: Path) -> Path:
    """Write a new database at ``revision`` to ``path`` (a file only the calling test uses)."""
    if revision not in TEMPLATE_REVISIONS:
        raise ValueError(f"No template at {revision}; add it to TEMPLATE_REVISIONS (oldest first).")
    src = sqlite3.connect(_templates() / f"{revision}.db")
    dst = sqlite3.connect(path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return path


def insert(con: sqlite3.Connection, table: str, **values) -> int:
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
