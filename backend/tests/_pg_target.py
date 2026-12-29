"""Safety gate for the database of the tests (TEST_POSTGRES_URL).

Every run makes a database of its own beside the one named there (``<name>_run_<random>``), works only in that one and drops it
at the end. Two runs at the same time therefore never share a database, and no existing database is ever wiped.

A test target is accepted only if ALL of these hold. The first group is checked from
the URL and environment alone, before the app is imported or any connection exists:

1. ``TEST_POSTGRES_URL`` uses ``postgresql+asyncpg`` and has no query options (they
   could redirect the connection, e.g. ``?host=``).
2. The database name is a dedicated test name: ``silvix_test`` or
   ``silvix_test_<suffix>`` (lowercase letters / digits / underscores), with no
   production-like word (prod, production, live, main, master, primary, backup).
3. The host is local (localhost / 127.0.0.1 / ::1), or listed exactly in
   ``TEST_POSTGRES_ALLOWED_HOSTS`` (comma separated, e.g. a CI service container).
4. Explicit destructive opt-in: ``TEST_POSTGRES_CONFIRM_WIPE`` must equal the database
   name exactly — typing the name is the acknowledgement that it will be wiped.
5. The target is not the application's own database (``DATABASE_URL`` from the
   environment or backend/.env): same host, port and database name is refused.

Then, on the live connection and BEFORE anything is dropped:

6. ``current_database()`` is the database that was validated (no alias/pooler surprise).
7. The database is either completely empty (no tables in any user schema) or carries
   the marker table this suite writes after its first setup. A database holding
   tables without the marker was not created by this suite and is never wiped.

Any failure raises before the destructive step; there is no fallback to any other database.

The values come from the environment or, on a developer's computer, from ``backend/tests.env`` (written by
``python -m tools.database setup-tests``, never in Git).
"""
from __future__ import annotations

import os
import re
import secrets
import time
from dataclasses import dataclass, replace
from pathlib import Path

from sqlalchemy.engine import URL, make_url

URL_ENV = "TEST_POSTGRES_URL"
CONFIRM_ENV = "TEST_POSTGRES_CONFIRM_WIPE"
HOSTS_ENV = "TEST_POSTGRES_ALLOWED_HOSTS"
MARKER_TABLE = "silvix_test_target_marker"

_NAME_RE = re.compile(r"^silvix_test(_[a-z0-9]+)*$")
_FORBIDDEN_WORDS = {"prod", "production", "live", "main", "master", "primary", "backup"}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_BACKEND_DIR = Path(__file__).resolve().parent.parent


class UnsafeTestDatabase(Exception):
    """The PostgreSQL test target failed validation; nothing was connected or changed."""


@dataclass(frozen=True)
class PgTarget:
    url: str
    database: str
    host: str
    port: int

    def describe(self) -> str:  # never includes the password
        return f"{self.host}:{self.port}/{self.database}"


def environment(file: Path = _BACKEND_DIR / "tests.env") -> dict[str, str]:
    """The environment, and what the setup wrote for the tests of this computer."""
    lines = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
    saved = dict(line.split("=", 1) for line in lines if line.startswith("TEST_POSTGRES_") and "=" in line)
    return {**saved, **os.environ}


def _refuse(reason: str) -> UnsafeTestDatabase:
    return UnsafeTestDatabase(
        f"Refusing to use {URL_ENV} as a test database: {reason}\n"
        "The PostgreSQL test run DESTROYS all tables in its target. See tests/_pg_target.py."
    )


def _app_database_urls(env: dict[str, str], env_file: Path | None) -> list[str]:
    """The application's own DATABASE_URL(s): environment and backend/.env."""
    urls = [env["DATABASE_URL"]] if env.get("DATABASE_URL") else []
    if env_file is not None and env_file.is_file():
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key.strip() == "DATABASE_URL" and value.strip():
                urls.append(value.strip().strip("'\""))
    return urls


def _same_database(a: URL, b: URL) -> bool:
    if not b.drivername.startswith("postgresql"):
        return False
    host_a = (a.host or "localhost").lower()
    host_b = (b.host or "localhost").lower()
    if {host_a, host_b} <= _LOCAL_HOSTS:
        host_a = host_b = "local"
    return host_a == host_b and (a.port or 5432) == (b.port or 5432) and a.database == b.database


def validate_target(env: dict[str, str] | None = None, env_file: Path | None = None) -> PgTarget:
    """Static checks 1-5. Raises UnsafeTestDatabase; never connects."""
    env = dict(os.environ) if env is None else env
    env_file = (_BACKEND_DIR / ".env") if env_file is None else env_file
    raw = (env.get(URL_ENV) or "").strip()
    if not raw:
        raise _refuse("it is empty.")
    try:
        url = make_url(raw)
    except Exception:  # noqa: BLE001 - any parse failure is a refusal
        raise _refuse("it is not a valid database URL.") from None

    if url.drivername != "postgresql+asyncpg":
        raise _refuse(f"driver must be postgresql+asyncpg (got {url.drivername!r}).")
    if url.query:
        raise _refuse("query options are not allowed (they can redirect the connection).")

    name = url.database or ""
    if not _NAME_RE.fullmatch(name):
        raise _refuse(
            f"database name {name!r} is not a dedicated test name "
            "(expected 'silvix_test' or 'silvix_test_<suffix>')."
        )
    words = set(name.split("_"))
    if words & _FORBIDDEN_WORDS:
        raise _refuse(f"database name {name!r} contains a production-like word.")

    host = (url.host or "").lower()
    if not host:
        raise _refuse("an explicit host is required (no default / socket connections).")
    allowed = _LOCAL_HOSTS | {h.strip().lower() for h in (env.get(HOSTS_ENV) or "").split(",") if h.strip()}
    if host not in allowed:
        raise _refuse(f"host {host!r} is not local; list it exactly in {HOSTS_ENV} if it is a "
                      "dedicated test server.")

    if (env.get(CONFIRM_ENV) or "") != name:
        raise _refuse(f"destructive opt-in missing: set {CONFIRM_ENV}={name} to confirm that "
                      f"every table in {name!r} may be destroyed.")

    for app_url in _app_database_urls(env, env_file):
        try:
            if _same_database(url, make_url(app_url)):
                raise _refuse("it points at the application's own DATABASE_URL.")
        except UnsafeTestDatabase:
            raise
        except Exception:  # noqa: BLE001 - an unparsable app URL can't be this target
            continue

    return PgTarget(url=raw, database=name, host=host, port=url.port or 5432)


def check_existing_tables(tables: set[str], current_database: str, target: PgTarget) -> None:
    """Live checks 6-7, decided from what the connection reported (pure, testable)."""
    if current_database != target.database:
        raise _refuse(f"connected to {current_database!r}, not the validated {target.database!r}.")
    if tables and MARKER_TABLE not in tables:
        raise _refuse(
            f"{target.describe()} already has {len(tables)} table(s) but no {MARKER_TABLE} "
            "marker, so it was not created by this test suite. Use an empty database."
        )


def own_database(target: PgTarget) -> PgTarget:
    """The new database of this run, beside the validated one."""
    name = f"{target.database}_run_{int(time.time()):x}_{secrets.token_hex(3)}"
    return replace(target, url=make_url(target.url).set(database=name).render_as_string(hide_password=False), database=name)


async def create_own(base: PgTarget, own: PgTarget) -> None:
    """CREATE DATABASE fails when the name exists: nothing that is already there can be used or wiped."""
    from app.core.postgres import NEW_DATABASE              # a module without any setting: safe before the app is configured

    con = await _connect(base)
    try:
        for (old,) in await con.fetch("SELECT datname FROM pg_database WHERE datname ~ $1", f"^{base.database}_run_[0-9a-f]+_[0-9a-f]+"):
            made = int(old[len(base.database) + 5:].split("_")[0], 16)
            if time.time() - made > 24 * 3600:                              # left by a run that was stopped
                await con.execute(f'DROP DATABASE IF EXISTS "{old}"')
        await con.execute(f'CREATE DATABASE "{own.database}" {NEW_DATABASE}')
    finally:
        await con.close()


async def drop_own(base: PgTarget, own: PgTarget) -> None:
    con = await _connect(base)
    try:
        await con.execute(f'DROP DATABASE "{own.database}" WITH (FORCE)')
    finally:
        await con.close()


async def _connect(target: PgTarget):
    import asyncpg

    return await asyncpg.connect(make_url(target.url).set(drivername="postgresql").render_as_string(hide_password=False))


async def verify_connected_target(conn, target: PgTarget) -> None:
    """Run on the test connection BEFORE drop_all."""
    from sqlalchemy import text

    current = (await conn.execute(text("SELECT current_database()"))).scalar_one()
    tables = set((await conn.execute(text(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"
    ))).scalars())
    check_existing_tables(tables, current, target)


async def mark_target(conn) -> None:
    """Record that this database belongs to the test suite (checked on later runs)."""
    from sqlalchemy import text

    await conn.execute(text(
        f"CREATE TABLE IF NOT EXISTS {MARKER_TABLE} (note TEXT NOT NULL)"
    ))
    await conn.execute(text(f"DELETE FROM {MARKER_TABLE}"))
    await conn.execute(text(
        f"INSERT INTO {MARKER_TABLE} (note) VALUES "
        "('Silvix test database: every test run DROPS AND RECREATES all tables here.')"
    ))


def warning_banner(target: PgTarget) -> str:
    return (
        f"WARNING: PostgreSQL test run in {target.describe()}, a new database of this run - it is "
        "DROPPED with all its tables at the end."
    )
