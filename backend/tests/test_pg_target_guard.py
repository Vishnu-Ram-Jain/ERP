"""The optional PostgreSQL test target is validated before anything connects.

These tests exercise tests/_pg_target.py directly with fake environments: nothing here
connects to PostgreSQL, and no database is created, read or dropped.
"""
import pytest

from tests._pg_target import (
    MARKER_TABLE,
    UnsafeTestDatabase,
    check_existing_tables,
    validate_target,
)

GOOD_URL = "postgresql+asyncpg://tester:secret@localhost:5432/silvix_test"


def _env(url=GOOD_URL, confirm="silvix_test", **extra):
    env = {"TEST_POSTGRES_URL": url, **extra}
    if confirm is not None:
        env["TEST_POSTGRES_CONFIRM_WIPE"] = confirm
    return env


def _no_env_file(tmp_path):
    return tmp_path / "missing.env"


# ------------------------------------------------------------------ accepted
@pytest.mark.parametrize("url,confirm", [
    (GOOD_URL, "silvix_test"),
    ("postgresql+asyncpg://tester:secret@127.0.0.1:55432/silvix_test_ci", "silvix_test_ci"),
    ("postgresql+asyncpg://tester@[::1]/silvix_test_local_2", "silvix_test_local_2"),
])
def test_dedicated_local_test_database_is_accepted(tmp_path, url, confirm):
    t = validate_target(_env(url, confirm), _no_env_file(tmp_path))
    assert t.database == confirm and t.url == url
    assert "secret" not in t.describe()  # never print the password


def test_listed_dedicated_test_server_is_accepted(tmp_path):
    env = _env("postgresql+asyncpg://ci:pw@postgres-ci:5432/silvix_test",
               TEST_POSTGRES_ALLOWED_HOSTS="postgres-ci")
    assert validate_target(env, _no_env_file(tmp_path)).host == "postgres-ci"


# ------------------------------------------------------------------ rejected
@pytest.mark.parametrize("url,needle", [
    ("", "empty"),
    ("not a url", "not a valid"),
    ("sqlite+aiosqlite:///./silvix_test.db", "driver"),
    ("postgresql://u:p@localhost/silvix_test", "driver"),                     # sync driver
    ("postgresql+asyncpg://u:p@localhost/silvix_test?host=/tmp", "query"),     # redirect
    ("postgresql+asyncpg://u:p@localhost/silvix", "dedicated test name"),      # the app's name
    ("postgresql+asyncpg://u:p@localhost/test", "dedicated test name"),
    ("postgresql+asyncpg://u:p@localhost/prod_test", "dedicated test name"),
    ("postgresql+asyncpg://u:p@localhost/silvix_testing", "dedicated test name"),
    ("postgresql+asyncpg://u:p@localhost/Silvix_Test", "dedicated test name"),
    ("postgresql+asyncpg://u:p@localhost/postgres", "dedicated test name"),
    ("postgresql+asyncpg://u:p@localhost/silvix_test_prod", "production-like"),
    ("postgresql+asyncpg://u:p@localhost/silvix_test_live_copy", "production-like"),
    ("postgresql+asyncpg://u:p@localhost/silvix_test_main", "production-like"),
    ("postgresql+asyncpg://u:p@db.example.com/silvix_test", "not local"),
    ("postgresql+asyncpg://u:p@10.0.0.5/silvix_test", "not local"),
    ("postgresql+asyncpg://u:p@/silvix_test", "explicit host"),
])
def test_unsafe_urls_are_rejected(tmp_path, url, needle):
    confirm = "silvix_test" if "silvix_test" in url else url.rsplit("/", 1)[-1]
    with pytest.raises(UnsafeTestDatabase, match=needle):
        validate_target(_env(url, confirm), _no_env_file(tmp_path))


@pytest.mark.parametrize("confirm", [None, "", "1", "yes", "true", "silvix_test_other", "SILVIX_TEST"])
def test_destructive_opt_in_must_name_the_database(tmp_path, confirm):
    with pytest.raises(UnsafeTestDatabase, match="opt-in"):
        validate_target(_env(confirm=confirm), _no_env_file(tmp_path))


def test_allowed_hosts_must_match_exactly(tmp_path):
    env = _env("postgresql+asyncpg://ci:pw@postgres-ci.prod.internal/silvix_test",
               TEST_POSTGRES_ALLOWED_HOSTS="postgres-ci")
    with pytest.raises(UnsafeTestDatabase, match="not local"):
        validate_target(env, _no_env_file(tmp_path))


def test_the_applications_own_database_is_refused_from_the_environment(tmp_path):
    env = _env(DATABASE_URL="postgresql+asyncpg://app:pw@127.0.0.1:5432/silvix_test")
    with pytest.raises(UnsafeTestDatabase, match="application's own"):
        validate_target(env, _no_env_file(tmp_path))


def test_the_applications_own_database_is_refused_from_dotenv(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("SECRET_KEY=x\nDATABASE_URL='postgresql+asyncpg://app:pw@localhost/silvix_test'\n")
    with pytest.raises(UnsafeTestDatabase, match="application's own"):
        validate_target(_env(), env_file)


def test_a_different_app_database_does_not_block_the_test_target(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=sqlite+aiosqlite:///./silvix.db\n")
    env = _env(DATABASE_URL="postgresql+asyncpg://app:pw@localhost:5432/silvix")
    assert validate_target(env, env_file).database == "silvix_test"


def test_the_real_dotenv_is_consulted_by_default(monkeypatch):
    """With no explicit env_file, backend/.env is read (and here it is SQLite, so the
    PostgreSQL test target is not the app's database)."""
    for k in ("DATABASE_URL",):
        monkeypatch.delenv(k, raising=False)
    env = _env()
    assert validate_target(env).database == "silvix_test"


# ------------------------------------------------------------------ live-connection decision
def _target(tmp_path):
    return validate_target(_env(), _no_env_file(tmp_path))


def test_empty_database_may_be_claimed(tmp_path):
    check_existing_tables(set(), "silvix_test", _target(tmp_path))


def test_database_previously_claimed_by_the_suite_may_be_reset(tmp_path):
    check_existing_tables({MARKER_TABLE, "purchases", "products"}, "silvix_test", _target(tmp_path))


def test_database_with_foreign_tables_is_never_wiped(tmp_path):
    with pytest.raises(UnsafeTestDatabase, match="not created by this test suite"):
        check_existing_tables({"purchases", "products", "users"}, "silvix_test", _target(tmp_path))


def test_connection_landing_on_another_database_is_refused(tmp_path):
    with pytest.raises(UnsafeTestDatabase, match="not the validated"):
        check_existing_tables(set(), "silvix", _target(tmp_path))
