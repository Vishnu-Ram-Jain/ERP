"""The parts of the server package (deploy/, docs/SERVER.md) that need no server: what the backup decides, what a recovery takes, the
screens delivered by the API, and that both instances stay apart. The whole life of a server is rehearsed by .github/workflows/server.yml."""
import datetime as dt
import importlib.util
import re
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core import screens
from app.core.exceptions import AppError, app_error_handler
from app.core.uploads import _KEY_RE

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
spec = importlib.util.spec_from_file_location("erp_backup", DEPLOY / "backup" / "backup.py")
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


def india(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=backup.INDIA)


def base(text: str) -> dict:
    return {"name": "x", "at": india(text).astimezone(dt.timezone.utc).isoformat()}


# ------------------------------------------------------------------ when
@pytest.mark.parametrize("now, last, month, expected", [
    ("2027-01-10 15:00", None, {}, ["night"]),                                                   # the first copy at once
    ("2027-01-11 01:59", "2027-01-10 02:00", {"label": "2027-01"}, []),
    ("2027-01-11 02:00", "2027-01-10 02:00", {"label": "2027-01"}, ["night"]),
    ("2027-01-11 23:00", "2027-01-11 02:00", {"label": "2027-01"}, []),
    ("2027-01-11 12:00", "2027-01-09 02:00", {"label": "2027-01"}, ["night"]),                    # the server was off at night
    ("2027-02-01 02:00", "2027-01-31 02:00", {"label": "2027-01"}, ["night", "month"]),
])
def test_every_night_and_every_month(now, last, month, expected):
    assert backup.due(india(now), base(last) if last else {}, month) == expected


def test_a_point_without_a_full_copy_is_never_reported_as_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "STATE", tmp_path)
    monkeypatch.setattr(backup, "sql", lambda *a, **k: pytest.fail("the database was asked"))
    with pytest.raises(RuntimeError, match="no full copy yet"):
        backup.point()


# ------------------------------------------------------------------ what a recovery takes
def test_the_newest_point_or_the_last_one_before_a_time():
    points = ["erp_20270115T090000Z.json", "erp_20270115T090500Z.json", "erp_20270115T091000Z.json"]
    assert backup.choose(points, "latest") == "erp_20270115T091000Z"
    assert backup.choose(points, "20270115T0905") == "erp_20270115T090500Z"
    assert backup.choose(points, "20270115T0909") == "erp_20270115T090500Z"
    with pytest.raises(SystemExit):
        backup.choose(points, "20270115T0800")


def test_only_the_change_log_from_the_copy_to_the_point_and_of_every_timeline():
    names = ["000000010000000000000004", "000000010000000000000005", "000000010000000000000006", "000000020000000000000006",
             "000000020000000000000007", "00000002.history", "000000010000000000000005.00000028.backup"]
    assert backup.needed_log(names, "20270115T020000Z_000000010000000000000005", "000000020000000000000006") == [
        "000000010000000000000005", "000000010000000000000006", "000000020000000000000006", "00000002.history"]


def test_a_recovery_never_writes_over_anything(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE", "store:points")
    monkeypatch.setenv("INSTANCE", "main")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "PG_VERSION").write_text("16")
    with pytest.raises(SystemExit, match="never writes over"):
        backup.fetch("key", "latest", tmp_path / "data", tmp_path / "log", tmp_path / "files")


# ------------------------------------------------------------------ comparing
def test_an_update_may_add_but_never_change():
    before = {"sales": {"rows": 10, "total": "1234.50"}, "permissions": {"rows": 50, "id": "1275"}}
    same = {**before, "new_table": {"rows": 1}, "sales": {"rows": 10, "total": "1234.50", "new_column": "0"}}
    assert backup.differences(before, same) == []
    assert backup.differences(before, {**before, "permissions": {"rows": 52, "id": "1378"}}) == []                # new rights
    assert backup.differences(before, {**before, "permissions": {"rows": 49, "id": "1275"}}) == ["permissions.rows: 50 before, 49 now"]
    assert backup.differences(before, {**before, "sales": {"rows": 10, "total": "1234.51"}}) == ["sales.total: 1234.50 before, 1234.51 now"]
    assert backup.differences(before, {"permissions": before["permissions"]}) == ["sales: the table is missing"]


def test_every_number_of_every_table_is_compared():
    parts = backup.totals_query([["sales", "id", "integer"], ["sales", "note", "text"], ["sales", "total", "numeric"],
                                 ["login_sessions", "id", "integer"], ["names", "code", "text"], *[["wide", f"c{n}", "numeric"] for n in range(45)]])
    assert len(parts) == 4 and not any("login_sessions" in p for p in parts)
    assert 'sum("id")' in parts[0] and 'sum("total")' in parts[0] and "note" not in parts[0]
    assert "count(*)" in parts[1] and 'sum("c44")' in parts[3]


def test_the_backup_knows_the_names_of_uploaded_files():
    key = f"invoices/12/{'a1' * 16}.pdf"
    assert _KEY_RE.match(key) and re.fullmatch(backup.FILE_KEY, key)
    assert re.findall(backup.FILE_KEY, f'{{"file": "{key}", "x": 1}}') == [key]


# ------------------------------------------------------------------ the screens
@pytest.fixture
def built(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>ERP</title>")
    (tmp_path / "assets" / "a-1.js").write_text("1")
    (tmp_path.parent / "secret.txt").write_text("secret")
    app = FastAPI()
    app.add_exception_handler(AppError, app_error_handler)
    screens.mount(app, str(tmp_path))
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_pages_files_and_unknown_addresses(built):
    async with built as c:
        for page in ("/", "/sales/12", "/settings/logins"):
            r = await c.get(page)
            assert (r.status_code, r.text, r.headers["cache-control"]) == (200, "<title>ERP</title>", "no-cache")
        assert (await c.head("/")).status_code == 200
        r = await c.get("/assets/a-1.js")
        assert r.text == "1" and "immutable" in r.headers["cache-control"]
        assert (await c.get("/assets/old-0.js")).status_code == 404                               # never a page in place of a program
        assert (await c.get("/api/nothing")).json()["code"] == "not_found"
        for outside in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt"):
            assert "secret" not in (await c.get(outside)).text


def test_without_the_setting_the_api_has_no_pages(tmp_path):
    app = FastAPI()
    n = len(app.routes)
    screens.mount(app, "")
    assert len(app.routes) == n
    with pytest.raises(RuntimeError, match="no built screens"):
        screens.mount(app, str(tmp_path))


# ------------------------------------------------------------------ the containers
def test_only_the_gateway_has_an_open_port():
    instance = (DEPLOY / "instance" / "compose.yml").read_text()
    assert not re.search(r"^\s*ports:", instance, re.M) and "inside: {internal: true}" in instance
    assert re.findall(r"^\s+ports: (.*)$", (DEPLOY / "gateway" / "compose.yml").read_text(), re.M) == ['["80:80", "443:443", "443:443/udp"]']


def test_no_secret_is_in_the_package_and_the_scripts_are_sound():
    for f in DEPLOY.rglob("*"):
        if f.is_file() and "__pycache__" not in f.parts:
            text = f.read_text()
            assert not re.search(r"AGE-SECRET-KEY-1|BEGIN [A-Z ]*PRIVATE KEY|AKIA[0-9A-Z]{16}|age1[0-9a-z]{50}", text), f
    for script in ("erp", "instance/roles.sh", "load/rehearsal.sh"):
        subprocess.run(["bash", "-n", str(DEPLOY / script)], check=True)


def test_the_reports_process_gets_what_only_reads():
    """The gateway sends the reports to a second process: everything there is read with GET, and only one process sends WhatsApp."""
    from app.main import app
    text = (DEPLOY / "gateway" / "Caddyfile").read_text(encoding="utf-8")
    lines = [line.split() for line in text.partition("@reports {")[2].partition("}")[0].strip().splitlines()]
    assert lines[0] == ["method", "GET", "HEAD"] and lines[1][0] == "path"
    for path in lines[1][1:]:
        methods = {m for r in app.routes if r.path.startswith(path.removesuffix("*")) for m in r.methods}
        assert methods == {"GET"}, path
    reports = (DEPLOY / "instance" / "compose.yml").read_text(encoding="utf-8").partition("\n  reports:\n")[2].partition("\n  backup:\n")[0]
    assert 'WHATSAPP_WORKER_ENABLED: "false"' in reports and "read_only: true" in reports and "cap_drop: [ALL]" in reports
