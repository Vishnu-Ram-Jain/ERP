"""The release tool (tools/release_check.py): it must notice every difference, prove its backup and
never change the database it looks at. All databases here are small ones of their own, dropped after each test."""
import datetime as dt
import http.server
import json
import tarfile
import threading

import asyncpg
import pytest

from tests import migration_db as m
from tools import release_check as rc

NOW = dt.datetime(2026, 1, 2, 3, 4, 5)


@pytest.fixture
def shop():
    """The address of a small database."""
    name = m.empty_database()
    _change(m.url_of(name), """
        CREATE TABLE alembic_version (version_num TEXT PRIMARY KEY);
        INSERT INTO alembic_version VALUES ('r1');
        CREATE TABLE dealers (id SERIAL PRIMARY KEY, name TEXT, balance NUMERIC(12, 2));
        INSERT INTO dealers (name, balance) VALUES ('A', '10.50'), ('B', '-3.00');
        CREATE TABLE bills (id SERIAL PRIMARY KEY, dealer_id INTEGER REFERENCES dealers (id), total NUMERIC(12, 2));
        INSERT INTO bills (dealer_id, total) VALUES (1, '100.10'), (2, '0.90');
        CREATE TABLE audit_logs (id SERIAL PRIMARY KEY, action TEXT);
        INSERT INTO audit_logs (action) VALUES ('login');
        CREATE FUNCTION no() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'no'; END $$;
        CREATE TRIGGER bills_no_delete BEFORE DELETE ON bills FOR EACH ROW EXECUTE FUNCTION no();
    """)
    return m.url_of(name)


def _change(url, *sql):
    with rc.opened(url) as db:
        db.run(*sql)


def _copy(url) -> str:
    return m.url_of(m.copy_of(rc.name_of(url)))


def _databases() -> set[str]:
    with rc.opened(m.url_of()) as db:
        return {n for (n,) in db.rows("SELECT datname FROM pg_database WHERE datname LIKE current_database() || '%'")}


def test_backup_is_complete_verified_and_write_protected(shop, tmp_path, capsys):
    before, databases = rc.snapshot(shop), _databases()
    folder, uploads = tmp_path / "backups", tmp_path / "uploads"
    (uploads / "bills").mkdir(parents=True)
    (uploads / "bills" / "1.jpg").write_bytes(b"picture")
    assert rc.main(["backup", "--database", shop, "--folder", str(folder), "--label", "test-release", "--files", str(uploads)]) == 0
    copy, = folder.glob("*.dump")
    record, = folder.glob("*.json")
    files, = folder.glob("*.tar.gz")
    assert copy.name.startswith(f"{rc.name_of(shop)}-before-test-release-")
    assert [f.stat().st_mode & 0o222 for f in (copy, files)] == [0, 0]
    with rc.scratch(copy, shop) as restored:
        assert rc.compare(shop, restored) == ([], []) and rc.snapshot(restored) == rc.snapshot(shop) == before
    with tarfile.open(files) as tar:
        assert tar.getnames() == ["files/bills/1.jpg"] and tar.extractfile("files/bills/1.jpg").read() == b"picture"
    data = json.loads(record.read_text())
    assert data["file_count"] == 1 and data["next_numbers"] == {"audit_logs": 2, "bills": 3, "dealers": 3}
    assert data["revision"] == ["r1"] and data["tables"]["dealers"][0] == 2 and data["sha256"] == rc.checksum(copy)
    assert "10.5" not in record.read_text() + capsys.readouterr().out         # counts and checksums, no contents
    assert len(list(folder.iterdir())) == 3 and _databases() == databases      # nothing left over, on the disk or in PostgreSQL


def test_backup_never_overwrites_and_refuses_a_bad_label(shop, tmp_path):
    rc.backup(shop, tmp_path / "b", "x", NOW)
    with pytest.raises(rc.Refused, match="already exists"):
        rc.backup(shop, tmp_path / "b", "x", NOW)
    for label in ("", "../x", "A", "a b", "a--b", "x.db"):
        with pytest.raises(rc.Refused, match="label"):
            rc.backup(shop, tmp_path / "b", label, NOW)


def test_a_write_during_the_backup_is_noticed(shop, tmp_path, monkeypatch):
    real, databases = rc.compare, _databases()

    def compare(before, after):
        found = real(before, after)
        _change(shop, "UPDATE dealers SET balance = 0 WHERE id = 1")
        return found

    monkeypatch.setattr(rc, "compare", compare)
    with pytest.raises(rc.Refused, match="stop the application"):
        rc.backup(shop, tmp_path / "b", "x", NOW)
    assert not list((tmp_path / "b").glob("*.dump"))                            # no file that looks like a good backup
    assert _databases() == databases


def test_a_file_that_changes_during_the_backup_is_noticed(shop, tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "1.jpg").write_bytes(b"picture")
    real = rc.checksum

    def checksum(path):
        found = real(path)
        if path.name == "1.jpg":
            path.write_bytes(b"another")
        return found

    monkeypatch.setattr(rc, "checksum", checksum)
    with pytest.raises(rc.Refused, match="uploaded files changed"):
        rc.backup(shop, tmp_path / "b", "x", NOW, uploads)
    assert not list((tmp_path / "b").glob("*.dump"))


@pytest.mark.parametrize(("sql", "text"), [
    ("UPDATE bills SET total = '100.11' WHERE id = 1", "bills: changed"),
    ("INSERT INTO bills (dealer_id, total) VALUES (1, 5)", "bills: changed (2 rows before, 3 now)"),
    ("SET session_replication_role = replica; DELETE FROM dealers WHERE name = 'B'", "row(s) refer to a record that does not exist"),
    ("ALTER SEQUENCE bills_id_seq RESTART WITH 2", "the next number of bills is in use already"),
    ("ALTER SEQUENCE audit_logs_id_seq RESTART WITH 9; ALTER SEQUENCE bills_id_seq RESTART WITH 3; UPDATE bills SET dealer_id = 1 WHERE id = 2",
     "bills: changed (2 rows before, 2 now)"),
    ("UPDATE audit_logs SET action = 'other'", "audit_logs: changed"),
    ("DELETE FROM audit_logs", "audit_logs: changed"),
    ("DROP TRIGGER bills_no_delete ON bills", "structure changed without a migration"),
    ("ALTER TABLE bills DISABLE TRIGGER bills_no_delete", "structure changed without a migration"),
    ("ALTER TABLE bills ALTER COLUMN total TYPE NUMERIC(12, 1) USING 0", "bills: changed"),
    ("CREATE OR REPLACE FUNCTION no() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN OLD; END $$", "structure changed without a migration"),
    ("DROP TABLE audit_logs", "audit_logs: the table is gone"),
    ("ALTER TABLE bills DROP COLUMN total", "bills: column(s) gone: total"),
])
def test_reconcile_notices_every_kind_of_change(shop, tmp_path, capsys, sql, text):
    copy, record = rc.backup(shop, tmp_path / "b", "x", NOW)
    rc._record(tmp_path / "b", f"{copy.stem}.json", record)
    args = ["reconcile", "--database", shop, "--folder", str(tmp_path / "b"), "--backup", str(copy)]
    _change(shop, sql)
    with rc.opened(shop) as db:
        before = [rc.digest(db, t, c, ["id"]) for t, c in rc.tables(db).items()]
    assert rc.main(args) == 1 and text in capsys.readouterr().out
    with rc.opened(shop) as db:
        assert [rc.digest(db, t, c, ["id"]) for t, c in rc.tables(db).items()] == before


def test_reconcile_accepts_added_audit_rows_only_when_the_earlier_ones_are_unchanged(shop):
    copy = _copy(shop)
    _change(shop, "INSERT INTO audit_logs (action) VALUES ('login')")
    assert rc.compare(copy, shop) == ([], ["audit_logs: 1 row(s) added, earlier rows unchanged"])
    _change(shop, "UPDATE audit_logs SET action = 'x' WHERE id = 1")
    assert rc.compare(copy, shop)[0] == ["audit_logs: changed (1 rows before, 2 now)"]


def test_after_a_migration_the_earlier_columns_are_still_compared(shop):
    copy = _copy(shop)
    _change(shop, "ALTER TABLE bills ADD COLUMN note TEXT DEFAULT 'n'", "CREATE TABLE extra (id INTEGER)",
            "UPDATE alembic_version SET version_num = 'r2'")
    problems, notes = rc.compare(copy, shop)
    assert problems == [] and notes == ["extra: new table", "bills: new column(s): note", "migrated from r1 to r2"]
    _change(shop, "UPDATE bills SET total = 1 WHERE id = 2")
    assert rc.compare(copy, shop)[0] == ["bills: changed (2 rows before, 2 now)"]


def test_a_corrected_table_must_match_the_migrations_audit_entries(shop, tmp_path, capsys):
    """The GST release corrects master rows: each must be exactly what the migration recorded, nothing else may change."""
    _change(shop, "DROP TABLE audit_logs", "CREATE TABLE audit_logs (id SERIAL PRIMARY KEY, action TEXT, "
            "entity_type TEXT, entity_id INTEGER, before JSON, after JSON)",
            "CREATE TABLE taxes (id INTEGER PRIMARY KEY, label TEXT, rate NUMERIC, is_active BOOLEAN)",
            "INSERT INTO taxes VALUES (1, 'A', 1.5, true), (2, 'B', 3, true)")
    dump, record = rc.backup(shop, tmp_path / "b", "x", NOW)
    rc._record(tmp_path / "b", f"{dump.stem}.json", record)
    copy = _copy(shop)
    # The way each database writes a value: PostgreSQL true and "1.50"; entries from the time of SQLite have 1 and 1.5.
    entry = "INSERT INTO audit_logs (action, entity_type, entity_id, before, after) VALUES ('migration:r2', 'taxes', {}, {}, {})"
    _change(shop, "UPDATE alembic_version SET version_num = 'r2'", "ALTER TABLE taxes ADD COLUMN note TEXT DEFAULT ''",
            "UPDATE taxes SET is_active = false, note = 'off' WHERE id = 1", "INSERT INTO taxes VALUES (3, 'C', 5, true, 'new')",
            entry.format(1, """'{"id": 1, "label": "A", "rate": 1.5, "is_active": 1, "note": ""}'""",
                         """'{"id": 1, "label": "A", "rate": "1.50", "is_active": false, "note": "off"}'"""),
            entry.format(3, "'null'", """'{"id": 3, "label": "C", "rate": 5, "is_active": 1, "note": "new"}'"""))
    assert rc.compare(copy, shop)[0] == ["taxes: changed (2 rows before, 3 now)"]        # not named: still a problem
    problems, notes = rc.compare(copy, shop, corrected=["taxes"])
    assert problems == []
    assert "taxes: 1 row(s) corrected and 1 added, each exactly as the migration recorded it" in notes
    # Rolled back and released again: the entries of row 1 follow on from one another.
    was, became = ("""'{"id": 1, "label": "A", "rate": 1.5, "is_active": %s, "note": "%s"}'""" % v for v in ((1, ""), (0, "off")))
    down = entry.replace("migration:r2", "migration:r2:down")
    _change(shop, down.format(1, became, was), entry.format(1, was, became))
    assert rc.compare(copy, shop, corrected=["taxes"])[0] == []
    _change(shop, down.format(1, was, was), entry.format(1, became, became))                 # a step is missing
    assert rc.compare(copy, shop, corrected=["taxes"])[0] == [
        "taxes: row 1 was changed or added, but not as the migration recorded it"]
    _change(shop, "DELETE FROM audit_logs WHERE id > 4")
    args = ["reconcile", "--database", shop, "--folder", str(tmp_path / "b"), "--backup", str(dump), "--corrected"]
    assert rc.main([*args, "taxes"]) == 0
    assert rc.main([*args, "taxes", "no_such_table"]) == 1 and "there is no such table" in capsys.readouterr().out
    _change(shop, "UPDATE taxes SET rate = 4 WHERE id = 2")                                # never recorded
    assert rc.compare(copy, shop, corrected=["taxes"])[0] == [
        "taxes: row 2 was changed or added, but not as the migration recorded it"]
    _change(shop, "UPDATE taxes SET rate = 3 WHERE id = 2", "UPDATE taxes SET rate = 2 WHERE id = 1")   # then altered
    assert rc.main([*args, "taxes"]) == 1 and "row 1 was changed or added" in capsys.readouterr().out
    _change(shop, "DELETE FROM taxes WHERE id = 1")
    assert rc.compare(copy, shop, corrected=["taxes"])[0] == ["taxes: row 1 is gone"]


def test_the_database_cannot_be_written_through_the_tool(shop):
    with rc.opened(shop, read_only=True) as db:
        for sql in ("DELETE FROM audit_logs", "CREATE TABLE x (id INTEGER)", "UPDATE dealers SET name = 'x'"):
            with pytest.raises(asyncpg.ReadOnlySQLTransactionError):
                db.run(sql)


def test_a_missing_database_fails(shop, tmp_path, capsys):
    folder, databases = tmp_path / "b", _databases()
    assert rc.main(["backup", "--database", m.url_of("silvix_test_not_there"), "--folder", str(folder), "--label", "x"]) == 1
    assert "there is no database silvix_test_not_there" in capsys.readouterr().out
    assert _databases() == databases and not list(folder.glob("*"))             # looking never creates it


def test_a_restore_makes_a_new_database_and_never_replaces_one(shop, tmp_path, capsys):
    dump, record = rc.backup(shop, tmp_path / "b", "x", NOW)
    rc._record(tmp_path / "b", f"{dump.stem}.json", record)
    name = f"{rc.name_of(shop)}_back"
    args = ["restore", "--database", shop, "--backup", str(dump), "--into"]
    _change(shop, "INSERT INTO bills (dealer_id, total) VALUES (1, 7)")
    try:
        assert rc.main([*args, name]) == 0
        assert rc.snapshot(m.url_of(name))["tables"] == record["tables"]
        _change(m.url_of(name), "INSERT INTO bills (dealer_id, total) VALUES (2, 3)")      # the counters were restored too
        with rc.opened(m.url_of(name)) as db:
            assert db.rows("SELECT max(id) FROM bills") == [(3,)]
        capsys.readouterr()
        for taken in (name, rc.name_of(shop)):
            assert rc.main([*args, taken]) == 1 and "already exists" in capsys.readouterr().out
        with rc.opened(shop) as db:
            assert db.rows("SELECT count(*), sum(total) FROM bills") == [(3, 108)]                  # the one in use is untouched
    finally:
        m.drop_made([name])


def test_a_damaged_backup_is_refused(shop, tmp_path, capsys):
    dump, record = rc.backup(shop, tmp_path / "b", "x", NOW)
    rc._record(tmp_path / "b", f"{dump.stem}.json", record)
    packed = dump.with_name(record["files"])
    for file in (dump, packed):
        good = file.read_bytes()
        file.chmod(0o600)
        file.write_bytes(good[:-20] + b"\xff" * 20)
        for step in (["restore", "--into", "silvix_test_never"], ["reconcile", "--folder", str(tmp_path / "b")]):
            assert rc.main([*step, "--database", shop, "--backup", str(dump)]) == 1
            assert ("checksum differs" if file == dump else "missing or changed") in capsys.readouterr().out
        file.write_bytes(good)
    dump.with_suffix(".json").unlink()
    assert rc.main(["restore", "--into", "silvix_test_never", "--database", shop, "--backup", str(dump)]) == 1
    # A damaged file that is restored all the same leaves no half database.
    databases = _databases()
    dump.write_bytes(dump.read_bytes()[:-400])
    with pytest.raises(rc.Refused):
        rc.restore(dump, shop, f"{rc.name_of(shop)}_half")
    assert _databases() == databases


def test_shop_data_is_never_written_where_git_would_see_it(shop, capsys):
    folder = rc.BACKEND / "tools"
    assert rc.main(["backup", "--database", shop, "--folder", str(folder), "--label", "x"]) == 1
    assert "not ignored by Git" in capsys.readouterr().out and not list(folder.glob("*.dump*"))


def test_readiness_compares_the_revision_with_the_code(shop):
    heads = rc.code_heads()
    assert len(heads) == 1
    assert any(n.startswith("MIGRATION NEEDED: r1 -> ") for n in rc.ready(shop)[1])
    _change(shop, f"UPDATE alembic_version SET version_num = '{heads[0]}'")
    assert f"revision {heads[0]}: no migration needed" in rc.ready(shop)[1]


def test_smoke_reads_only_and_notices_an_open_address(monkeypatch):
    seen, answers = [], {"/api/health": (200, b'{"status": "ok"}'), "/": (200, b'<div id="root"></div>')}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            status, body = answers.get(self.path, (401, b"{}"))
            self.send_response(status), self.end_headers(), self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        assert rc.main(["smoke", "--api", url, "--web", url]) == 0
        assert set(seen) == {None}                                              # never signed in; GET only (501 otherwise)
        answers["/api/sales"] = (200, b"[]")
        assert "/api/sales without signing in: 200, expected 401" in rc.smoke(url, None)[0]
        answers["/api/health"] = (500, b"")
        assert "health: 500" in rc.smoke(url, None)[0]
    finally:
        server.shutdown(), server.server_close()
    with pytest.raises(rc.Refused, match="no answer"):
        rc.smoke(url, None)
    with pytest.raises(rc.Refused, match="only against this computer"):
        rc.smoke("http://example.test", None)
