"""tools/database.py: each ERP gets a PostgreSQL user and a database of its own, nothing that exists is touched, no password is shown."""
import stat
import sys

import asyncpg
import pytest

from tests import migration_db as m
from tools import database, postgres
from tools.postgres import Refused, name_of, opened, plain


@pytest.fixture
def names():
    """Two ERPs of this run; the users and databases are dropped at the end."""
    run = name_of(m.url_of()).removeprefix("silvix_test_")
    out = [f"silvix_{run}_{x}" for x in "ab"] + [f"silvix_test_{run}_t"]
    yield out
    with opened(m.url_of()) as db:
        for n in out:
            db.run(f'DROP DATABASE IF EXISTS "{n}" WITH (FORCE)')
            if db.one("SELECT 1 FROM pg_roles WHERE rolname = $1", n):
                db.run(f'DROP OWNED BY "{n}"', f'DROP ROLE "{n}"')


def _exists(name) -> tuple[bool, bool]:
    with opened(m.url_of()) as db:
        return bool(db.one("SELECT 1 FROM pg_roles WHERE rolname = $1", name)), bool(db.one("SELECT 1 FROM pg_database WHERE datname = $1", name))


@pytest.fixture
def env(tmp_path):
    file = tmp_path / ".env"
    file.write_bytes(b"APP_NAME=Shop\r\n# DATABASE_URL=example\r\nDATABASE_URL=sqlite+aiosqlite:///./silvix.db\r\nSECRET_KEY=keep=me\r\n")
    return file


def _address(file) -> str:
    [line] = [x for x in file.read_text().splitlines() if x.startswith(("DATABASE_URL=", "TEST_POSTGRES_URL="))]
    return line.split("=", 1)[1]


def test_each_erp_has_its_own_user_and_cannot_open_the_other(names, env, tmp_path, capsys):
    other = tmp_path / "second.env"
    other.write_text("INSTANCE_LETTER=B\n")
    for name, file in zip(names, (env, other)):
        assert database.main(["setup", "--server", m.url_of(), "--name", name, "--env", str(file)]) == 0
        password = _address(file).split(":")[2].split("@")[0]
        assert len(password) >= 40 and password not in capsys.readouterr().out
        assert sys.platform == "win32" or stat.S_IMODE(file.stat().st_mode) == 0o600
    # Every other line of the settings file is as it was, with its line endings.
    lines = env.read_bytes().split(b"\r\n")
    assert [*lines[:2], *lines[3:]] == [b"APP_NAME=Shop", b"# DATABASE_URL=example", b"SECRET_KEY=keep=me", b""]
    assert other.read_text().startswith("INSTANCE_LETTER=B\nDATABASE_URL=postgresql+asyncpg://")
    with opened(_address(env)) as db:
        assert db.rows("SELECT current_user::text, current_database()::text") == [(names[0], names[0])]
        assert db.rows("SELECT rolsuper, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = current_user") == [(False, False, True)]
        assert db.rows("SELECT datlocprovider, datlocale, pg_encoding_to_char(encoding) FROM pg_database WHERE datname = current_database()") == [
            (b"b", "C.UTF-8", "UTF8")]
        db.run("CREATE TABLE t (id integer)")
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        with opened(plain(_address(env), names[1])):
            pass


def test_nothing_that_exists_is_touched(names, env, tmp_path, monkeypatch):
    before = env.read_bytes()
    database.setup(m.url_of(), names[0], env)
    after = env.read_bytes()
    with pytest.raises(Refused, match="already"):
        database.setup(m.url_of(), names[0], env)
    assert env.read_bytes() == after and _exists(names[0]) == (True, True)
    # A database of that name without its user: it stays, and the half-made user goes again.
    postgres.create(m.url_of(), names[1])
    with pytest.raises(asyncpg.DuplicateDatabaseError):
        database.setup(m.url_of(), names[1], env)
    assert _exists(names[1]) == (False, True) and env.read_bytes() == after
    postgres.drop(m.url_of(), names[1])
    env.write_bytes(before)

    def full(*_):
        raise OSError("the disk is full")
    monkeypatch.setattr(database, "_write", full)
    with pytest.raises(OSError):
        database.setup(m.url_of(), names[1], env)
    assert _exists(names[1]) == (False, False) and env.read_bytes() == before
    for bad in ("postgres", "silvix_test", "silvix_test_x", "Silvix_Main", 'silvix_a"; DROP'):
        with pytest.raises(Refused):
            database.setup(m.url_of(), bad, env)
    with pytest.raises(Refused, match=".env.example"):
        database.setup(m.url_of(), names[1], tmp_path / "none.env")
    with pytest.raises(Refused, match="more than once"):
        database.with_address("DATABASE_URL=a\nDATABASE_URL=b\n", "c")


def test_the_user_of_the_tests(names, env, tmp_path):
    from tests import _pg_target
    file = tmp_path / "tests.env"
    database.setup(m.url_of(), names[0], env)
    database.setup_tests(m.url_of(), file, names[2])
    saved = {k: v for k, v in _pg_target.environment(file).items() if k not in ("TEST_POSTGRES_URL", "TEST_POSTGRES_CONFIRM_WIPE")}
    lines = dict(x.split("=", 1) for x in file.read_text().splitlines()[1:])
    target = _pg_target.validate_target({**saved, **lines}, tmp_path / "none")
    assert target.database == names[2]
    with opened(target.url) as db:
        assert db.one("SELECT rolsuper FROM pg_roles WHERE rolname = current_user") is False
        db.run("SET session_replication_role = replica")                 # needed to enter the records of an old version
    with pytest.raises(asyncpg.InsufficientPrivilegeError):               # an ERP is out of reach for every test
        with opened(plain(target.url, names[0])):
            pass
    with pytest.raises(Refused, match="set up"):
        database.setup_tests(m.url_of(), file, names[2])


def test_another_main_version_is_refused(monkeypatch):
    assert database.version(m.url_of()).startswith("17.")
    monkeypatch.setattr(database, "MAIN", 18)
    with pytest.raises(Refused, match="needs PostgreSQL 18"):
        database.version(m.url_of())
