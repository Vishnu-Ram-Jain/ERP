"""Prepares PostgreSQL on a computer: one user and one database for each ERP, and one for the tests.

    python -m tools.database check
    python -m tools.database setup --name silvix_main --env .env      a new ERP: an empty database, and its address written into .env
    python -m tools.database setup --name silvix_main --env .env --only-user        before records are moved into it
    python -m tools.database setup-tests                              once on a computer where the tests run

``--server`` is the address of the administrator of PostgreSQL, normally postgresql://postgres@localhost:5432/postgres. Its password is
asked for (or read from the user's own pgpass file) and never kept. The passwords made here are random; they are written only into the
named file and never shown.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import secrets
import sys
from pathlib import Path

import asyncpg
from sqlalchemy.engine import make_url

from app.core.postgres import MAIN, VERSION
from tools import postgres
from tools.postgres import Refused, opened
from tools.postgres import quoted as _q

BACKEND = Path(__file__).resolve().parent.parent
SERVER = "postgresql://postgres@localhost:5432/postgres"
TESTS = "silvix_test"
_NAME = re.compile(r"silvix(_[a-z0-9]+)+")


def administrator(url: str) -> str:
    """The address with a password that works."""
    try:
        with opened(url):
            return url
    except (asyncpg.InvalidPasswordError, asyncpg.InvalidAuthorizationSpecificationError):
        if not sys.stdin.isatty():
            raise Refused("the administrator's password of PostgreSQL is needed") from None
    typed = make_url(url).set(password=getpass.getpass(f"Password of the PostgreSQL user {make_url(url).username}: "))
    return typed.render_as_string(hide_password=False)


def version(url: str) -> str:
    with opened(url) as db:
        number, encoding = db.one("SHOW server_version"), db.one("SHOW server_encoding")
    if not number.startswith(f"{MAIN}."):
        raise Refused(f"PostgreSQL {number} is running; the ERP needs PostgreSQL {MAIN} (every computer has {VERSION})")
    if encoding != "UTF8":
        raise Refused(f"the texts of this PostgreSQL are {encoding}, not UTF8")
    return number


def _user(url: str, name: str) -> str:
    """A new user who can log in and make databases (a backup is proved by restoring it), and nothing more. Gives its password."""
    password = secrets.token_urlsafe(32)
    with opened(url) as db:
        if db.one("SELECT 1 FROM pg_roles WHERE rolname = $1", name):
            raise Refused(f"there is a PostgreSQL user {name} already; nothing was changed")
        db.run(f"CREATE ROLE {_q(name)} LOGIN CREATEDB PASSWORD '{password}'")
    return password


def _undo(url: str, name: str) -> None:
    with opened(url) as db:
        db.run(f"DROP ROLE IF EXISTS {_q(name)}")


def with_address(text: str, address: str) -> str:
    """The settings file with this DATABASE_URL and everything else as it was."""
    line, end = f"DATABASE_URL={address}", "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    places = [i for i, old in enumerate(lines) if re.match(r"\s*DATABASE_URL\s*=", old)]
    if len(places) > 1:
        raise Refused("DATABASE_URL is there more than once: correct the settings file first")
    if places:
        lines[places[0]] = line
    else:
        lines.append(line)
    return end.join(lines) + end


def _write(file: Path, text: str) -> None:
    """Whole or not at all, and readable only for this user of the computer."""
    new = file.with_name(file.name + ".new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="") as out:
        out.write(text)
    os.replace(new, file)


def _read(file: Path) -> str:
    with file.open(encoding="utf-8", newline="") as f:
        return f.read()


def _address(url: str, user: str, password: str, database: str) -> str:
    return make_url(url).set(drivername="postgresql+asyncpg", username=user, password=password, database=database).render_as_string(
        hide_password=False)


def setup(server: str, name: str, env: Path, only_user: bool = False) -> list[str]:
    """The user and the database have the same name. The settings file is changed only when everything else worked."""
    if not _NAME.fullmatch(name) or name.startswith(TESTS):
        raise Refused(f"{name}: the name begins with silvix_, has small letters and digits, and is not one of the tests")
    if not env.is_file():
        raise Refused(f"there is no file {env}: copy .env.example first")
    url = administrator(server)
    version(url)
    text = _read(env)
    password = _user(url, name)
    try:
        new = with_address(text, _address(url, name, password, name))
        if not only_user:
            postgres.create(url, name, name)
        _write(env, new)
    except BaseException:
        if not only_user:
            with opened(url) as db:
                ours = db.one("SELECT 1 FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba WHERE d.datname = $1 AND r.rolname = $1", name)
            if ours:                                                 # made above: the user is new, so nothing older can belong to it
                postgres.drop(url, name)
        _undo(url, name)
        raise
    return [f"user {name}" + ("" if only_user else f" and its empty database {name}"), f"the address stands in {env.name}, not shown here"]


def setup_tests(server: str, file: Path = BACKEND / "tests.env", name: str = TESTS) -> list[str]:
    """The tests' own user. It can open no database of an ERP, so a mistake in a test cannot reach one."""
    if file.exists():
        raise Refused(f"{file.name} is there already: the tests are set up")
    url = administrator(server)
    version(url)
    password = _user(url, name)
    try:
        with opened(url) as db:                                      # to enter records of old versions without their neighbours
            db.run(f"GRANT SET ON PARAMETER session_replication_role TO {_q(name)}")
        postgres.create(url, name, name)
        _write(file, f"# Written by python -m tools.database setup-tests. Never in Git.\nTEST_POSTGRES_URL={_address(url, name, password, name)}\n"
                     f"TEST_POSTGRES_CONFIRM_WIPE={name}\n")
    except BaseException:
        with opened(url) as db:
            db.run(f"DROP DATABASE IF EXISTS {_q(name)}" if db.one("SELECT 1 FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba "
                                                                   "WHERE d.datname = $1 AND r.rolname = $1", name) else "SELECT 1")
            db.run(f"DROP OWNED BY {_q(name)}", f"DROP ROLE {_q(name)}")
        raise
    return [f"user and database {name}", f"the address stands in {file.name}, not shown here"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.database", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="step", required=True)
    for step in ("check", "setup", "setup-tests"):
        p = sub.add_parser(step)
        p.add_argument("--server", default=os.environ.get("PG_ADMIN_URL", SERVER))
        if step == "setup":
            p.add_argument("--name", required=True)
            p.add_argument("--env", type=Path, required=True, help="the settings file of this ERP")
            p.add_argument("--only-user", action="store_true", help="no empty database: records are moved into it next")
    a = ap.parse_args(argv)
    try:
        if a.step == "check":
            notes = [f"PostgreSQL {version(administrator(a.server))}", *(postgres.program(n) for n in ("pg_dump", "pg_restore"))]
        elif a.step == "setup":
            notes = setup(a.server, a.name, a.env, a.only_user)
        else:
            notes = setup_tests(a.server)
    except (Refused, OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as e:
        print(f"  PROBLEM: {e}\n{a.step}: FAILED, nothing was changed")
        return 1
    print("\n".join(f"  {n}" for n in notes) + f"\n{a.step}: done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
