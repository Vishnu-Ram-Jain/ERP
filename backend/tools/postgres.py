"""Plain connections and the PostgreSQL programs, for the tools of this folder (no ERP code runs here)."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import asyncpg
from sqlalchemy.engine import URL, make_url

from app.core.postgres import MAIN, NEW_DATABASE


class Refused(Exception):
    """A check failed, or the step would be unsafe."""


class _Loop:
    """One event loop in a thread of its own, so that these programs need no ``async``."""
    loop = None

    @classmethod
    def run(cls, work):
        if cls.loop is None:
            cls.loop = asyncio.new_event_loop()
            threading.Thread(target=cls.loop.run_forever, daemon=True).start()
        return asyncio.run_coroutine_threadsafe(work, cls.loop).result()


def plain(url: str, database: str | None = None) -> str:
    """The address as the PostgreSQL programs write it, of another database of the same server when one is named."""
    parsed: URL = make_url(url)
    if not parsed.drivername.startswith("postgresql"):
        raise Refused("this is not the address of a PostgreSQL database")
    return parsed.set(drivername="postgresql", database=database or parsed.database).render_as_string(hide_password=False)


def name_of(url: str) -> str:
    return make_url(url).database or ""


def quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class Database:
    """One connection. Numbers come as exact decimals."""

    def __init__(self, url: str, read_only: bool = False):
        settings = {"TimeZone": "UTC", "DateStyle": "ISO, YMD", "extra_float_digits": "1"}
        if read_only:
            settings["default_transaction_read_only"] = "on"
        try:
            self.con = _Loop.run(asyncpg.connect(plain(url), server_settings=settings, command_timeout=None))
        except asyncpg.InvalidCatalogNameError:
            raise Refused(f"there is no database {name_of(url)}") from None

    def rows(self, sql: str, *values) -> list[tuple]:
        return [tuple(r) for r in _Loop.run(self.con.fetch(sql, *values))]

    def one(self, sql: str, *values):
        return _Loop.run(self.con.fetchval(sql, *values))

    def run(self, *statements: str) -> None:
        for s in statements:
            _Loop.run(self.con.execute(s))

    def many(self, table: str, columns: list[str], rows: list[tuple]) -> None:
        """Adds records in PostgreSQL's own copy format: every value has the exact type of its column, or it is refused."""
        _Loop.run(self.con.copy_records_to_table(table, records=rows, columns=columns, schema_name="public"))

    @contextmanager
    def moment(self) -> Iterator[None]:
        """Everything read inside belongs to one moment, whatever others save meanwhile."""
        self.run("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        try:
            yield
        finally:
            self.run("ROLLBACK")

    def close(self) -> None:
        _Loop.run(self.con.close())


@contextmanager
def opened(url: str, read_only: bool = False) -> Iterator[Database]:
    db = Database(url, read_only)
    try:
        yield db
    finally:
        db.close()


def create(server: str, name: str, owner: str | None = None) -> str:
    """A new empty database beside the one of ``server``. It fails when the name is taken: nothing existing is ever replaced."""
    with opened(server) as db:
        db.run(f"CREATE DATABASE {quoted(name)} {NEW_DATABASE}" + (f" OWNER {quoted(owner)}" if owner else ""))
        db.run(f"REVOKE ALL ON DATABASE {quoted(name)} FROM PUBLIC")          # the user of one ERP cannot even open the other one's
    return make_url(server).set(database=name).render_as_string(hide_password=False)


def drop(server: str, name: str) -> None:
    with opened(server) as db:
        db.run(f"DROP DATABASE IF EXISTS {quoted(name)} WITH (FORCE)")


# ------------------------------------------------------------------ the programs of PostgreSQL
PLACES = ("/Applications/Postgres.app/Contents/Versions/{0}/bin", "C:/Program Files/PostgreSQL/{0}/bin", "/usr/lib/postgresql/{0}/bin",
          "/usr/local/opt/postgresql@{0}/bin", "/opt/homebrew/opt/postgresql@{0}/bin")


def program(name: str) -> str:
    """The path of pg_dump, pg_restore, … of the right main version. PG_BIN names another folder."""
    folders = [os.environ["PG_BIN"]] if os.environ.get("PG_BIN") else [p.format(MAIN) for p in PLACES]
    found = [f for f in (shutil.which(name, path=str(Path(p))) for p in folders) if f] or [f for f in (shutil.which(name),) if f]
    for path in found:
        version = subprocess.run([path, "--version"], capture_output=True, text=True).stdout
        if (m := re.search(r"(\d+)\.", version)) and int(m[1]) == MAIN:
            return path
    raise Refused(f"{name} of PostgreSQL {MAIN} was not found. Install PostgreSQL {MAIN}, or name its folder in PG_BIN.")


def run_program(name: str, url: str, *args: str) -> str:
    """The password goes through the environment: a command line can be seen by every program of the computer."""
    u = make_url(url)
    env = {**os.environ, "PGHOST": u.host or "localhost", "PGPORT": str(u.port or 5432), "PGUSER": u.username or "", "PGDATABASE": u.database or "",
           "PGPASSWORD": str(u.password or "")}
    done = subprocess.run([program(name), *args], env=env, capture_output=True, text=True)
    if done.returncode:
        raise Refused(f"{name} failed: {done.stderr.strip()[-800:]}")
    return done.stdout
