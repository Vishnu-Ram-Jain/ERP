"""The release tool (tools/release_check.py): it must notice every difference, prove its backup and
never change the database it looks at. All files here are small scratch databases."""
import datetime as dt
import http.server
import json
import sqlite3
import threading

import pytest

from tools import release_check as rc

NOW = dt.datetime(2026, 1, 2, 3, 4, 5)


@pytest.fixture
def shop(tmp_path):
    path = tmp_path / "shop.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE alembic_version (version_num TEXT);
        INSERT INTO alembic_version VALUES ('r1');
        CREATE TABLE dealers (id INTEGER PRIMARY KEY, name TEXT, balance NUMERIC);
        INSERT INTO dealers VALUES (1, 'A', '10.50'), (2, 'B', '-3.00');
        CREATE TABLE bills (id INTEGER PRIMARY KEY, dealer_id INTEGER REFERENCES dealers (id), total NUMERIC);
        INSERT INTO bills VALUES (1, 1, '100.10'), (2, 2, '0.90');
        CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, action TEXT);
        INSERT INTO audit_logs VALUES (1, 'login');
        CREATE TRIGGER bills_no_delete BEFORE DELETE ON bills BEGIN SELECT RAISE(ABORT, 'no'); END;
    """)
    con.close()
    return path


def _change(path, *sql):
    con = sqlite3.connect(path)
    for s in sql:
        con.execute(s)
    con.commit()
    con.close()


def test_backup_is_complete_verified_and_write_protected(shop, tmp_path, capsys):
    before = shop.read_bytes()
    folder = tmp_path / "backups"
    assert rc.main(["backup", "--database", str(shop), "--folder", str(folder), "--label", "test-release"]) == 0
    copy, = folder.glob("*.db")
    record, = folder.glob("*.json")
    assert copy.name.startswith("silvix-before-test-release-") and copy.stat().st_mode & 0o222 == 0
    assert rc.compare(shop, copy) == ([], []) and shop.read_bytes() == before
    data = json.loads(record.read_text())
    assert data["revision"] == ["r1"] and data["tables"]["dealers"][0] == 2 and data["sha256"] == rc.checksum(copy)
    assert "10.5" not in record.read_text() + capsys.readouterr().out         # counts and checksums, no contents
    assert sorted(p.suffix for p in folder.iterdir()) == [".db", ".json"]       # nothing left over


def test_backup_never_overwrites_and_refuses_a_bad_label(shop, tmp_path):
    rc.backup(shop, tmp_path / "b", "x", NOW)
    with pytest.raises(rc.Refused, match="already exists"):
        rc.backup(shop, tmp_path / "b", "x", NOW)
    for label in ("", "../x", "A", "a b", "a--b", "x.db"):
        with pytest.raises(rc.Refused, match="label"):
            rc.backup(shop, tmp_path / "b", label, NOW)


def test_a_write_during_the_backup_is_noticed(shop, tmp_path, monkeypatch):
    real, calls = rc.snapshot, []

    def snapshot(path):
        calls.append(path)
        if len(calls) == 2:
            _change(shop, "UPDATE dealers SET balance = 0 WHERE id = 1")
        return real(path)

    monkeypatch.setattr(rc, "snapshot", snapshot)
    with pytest.raises(rc.Refused, match="stop the application"):
        rc.backup(shop, tmp_path / "b", "x", NOW)
    assert not list((tmp_path / "b").glob("*.db"))                              # no file that looks like a good backup


@pytest.mark.parametrize(("sql", "text"), [
    ("UPDATE bills SET total = '100.11' WHERE id = 1", "bills: changed"),
    ("INSERT INTO bills VALUES (3, 1, 5)", "bills: changed (2 rows before, 3 now)"),
    ("DELETE FROM dealers WHERE id = 99 OR name = 'B'", "row(s) refer to a record that does not exist"),
    ("UPDATE audit_logs SET action = 'other'", "audit_logs: changed"),
    ("DELETE FROM audit_logs", "audit_logs: changed"),
    ("DROP TRIGGER bills_no_delete", "structure changed without a migration"),
    ("DROP TABLE audit_logs", "audit_logs: the table is gone"),
    ("ALTER TABLE bills DROP COLUMN total", "bills: column(s) gone: total"),
])
def test_reconcile_notices_every_kind_of_change(shop, tmp_path, capsys, sql, text):
    copy, _ = rc.backup(shop, tmp_path / "b", "x", NOW)
    args = ["reconcile", "--database", str(shop), "--folder", str(tmp_path / "b"), "--backup", str(copy)]
    _change(shop, sql)
    before = shop.read_bytes()
    assert rc.main(args) == 1 and text in capsys.readouterr().out
    assert shop.read_bytes() == before


def test_reconcile_accepts_added_audit_rows_only_when_the_earlier_ones_are_unchanged(shop, tmp_path):
    copy, _ = rc.backup(shop, tmp_path / "b", "x", NOW)
    _change(shop, "INSERT INTO audit_logs VALUES (2, 'login')")
    assert rc.compare(copy, shop) == ([], ["audit_logs: 1 row(s) added, earlier rows unchanged"])
    _change(shop, "UPDATE audit_logs SET action = 'x' WHERE id = 1")
    assert rc.compare(copy, shop)[0] == ["audit_logs: changed (1 rows before, 2 now)"]


def test_after_a_migration_the_earlier_columns_are_still_compared(shop, tmp_path):
    copy, _ = rc.backup(shop, tmp_path / "b", "x", NOW)
    _change(shop, "ALTER TABLE bills ADD COLUMN note TEXT DEFAULT 'n'", "CREATE TABLE extra (id INTEGER)",
            "UPDATE alembic_version SET version_num = 'r2'")
    problems, notes = rc.compare(copy, shop)
    assert problems == [] and notes == ["extra: new table", "bills: new column(s): note", "migrated from r1 to r2"]
    _change(shop, "UPDATE bills SET total = 1 WHERE id = 2")
    assert rc.compare(copy, shop)[0] == ["bills: changed (2 rows before, 2 now)"]


def test_a_corrected_table_must_match_the_migrations_audit_entries(shop, tmp_path, capsys):
    """The GST release corrects master rows: each must be exactly what the migration recorded, nothing else may change."""
    _change(shop, "DROP TABLE audit_logs", "CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, action TEXT, "
            "entity_type TEXT, entity_id INTEGER, before TEXT, after TEXT)",
            "CREATE TABLE taxes (id INTEGER PRIMARY KEY, label TEXT, rate NUMERIC, is_active BOOLEAN)",
            "INSERT INTO taxes VALUES (1, 'A', 1.5, 1), (2, 'B', 3, 1)")
    copy, _ = rc.backup(shop, tmp_path / "b", "x", NOW)
    entry = "INSERT INTO audit_logs (action, entity_type, entity_id, before, after) VALUES ('migration:r2', 'taxes', {}, {}, {})"
    _change(shop, "UPDATE alembic_version SET version_num = 'r2'", "ALTER TABLE taxes ADD COLUMN note TEXT DEFAULT ''",
            "UPDATE taxes SET is_active = 0, note = 'off' WHERE id = 1", "INSERT INTO taxes VALUES (3, 'C', 5, 1, 'new')",
            entry.format(1, """'{"id": 1, "label": "A", "rate": 1.5, "is_active": 1, "note": ""}'""",
                         """'{"id": 1, "label": "A", "rate": 1.5, "is_active": 0, "note": "off"}'"""),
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
    args = ["reconcile", "--database", str(shop), "--folder", str(tmp_path / "b"), "--backup", str(copy), "--corrected"]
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
    con = rc.open_read_only(shop)
    for sql in ("DELETE FROM audit_logs", "CREATE TABLE x (id INTEGER)", "UPDATE dealers SET name = 'x'"):
        with pytest.raises(sqlite3.OperationalError):
            con.execute(sql)
    con.close()


def test_a_missing_or_damaged_database_fails(shop, tmp_path, capsys):
    folder = str(tmp_path / "b")
    assert rc.main(["backup", "--database", str(tmp_path / "none.db"), "--folder", folder, "--label", "x"]) == 1
    assert not (tmp_path / "none.db").exists()                                  # looking never creates it
    shop.write_bytes(shop.read_bytes()[:4096] + b"\xff" * 4096 + shop.read_bytes()[8192:])
    assert rc.main(["backup", "--database", str(shop), "--folder", folder, "--label", "x"]) == 1
    assert not list((tmp_path / "b").glob("*.db"))


def test_shop_data_is_never_written_where_git_would_see_it(shop, capsys):
    folder = rc.BACKEND / "tools"
    assert rc.main(["backup", "--database", str(shop), "--folder", str(folder), "--label", "x"]) == 1
    assert "not ignored by Git" in capsys.readouterr().out and not list(folder.glob("*.db*"))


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
