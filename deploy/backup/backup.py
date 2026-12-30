#!/usr/bin/env python3
"""Backup of one instance (docs/SERVER.md §4).

``run``      every 5 minutes a complete recovery point, every night a full copy that is tested, every month a copy readable by itself
``point``    one recovery point now
``night``    the nightly copy and its test now
``month``    the monthly copy now
``totals``   record counts and sums of every table, as JSON (before and after an update)
``compare``  two such files; ends with an error when they differ
``fetch``    recovery: writes the database, change log and files of a point into empty folders

Every copy is locked with the public half of the instance's age key before it leaves the server. The half that opens it is not on the
server. The key of the storage can only add, never read or delete, so nothing here lists or reads the storage except ``fetch``."""
import argparse
import datetime as dt
import fcntl
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

SPOOL, STATE, WORK, FILES = (Path(p) for p in ("/spool", "/state", "/work", "/files"))
SENT = SPOOL / "sent"
EVERY = 300                                    # seconds between two points
NIGHT_HOUR = int(os.environ.get("NIGHT_HOUR", "2"))       # India time; the instances take turns
INDIA = dt.timezone(dt.timedelta(hours=5, minutes=30))
SEGMENT = re.compile(r"^[0-9A-F]{24}$")
FILE_KEY = r"[a-z_]+/[0-9]+/[0-9a-f]{32}\.(?:jpg|png|pdf)"                            # app/core/uploads.py
# Not business records; they change without anybody working.
# Logs may name a file that was replaced later.
LOGS = {"audit_logs", "purchase_change_logs"}
# An update may add rows here: new rights. Everywhere else the figures from before must stay exactly.
GROWING = {"permissions", "role_permissions"}
MOVING = {"login_sessions", "login_attempts", "user_second_step", "whatsapp_render_tickets", "alembic_version"}


def log(text: str) -> None:
    print(f"{dt.datetime.now(INDIA):%Y-%m-%d %H:%M:%S} {text}", flush=True)


def run(*args: str, **kw) -> str:
    done = subprocess.run(args, capture_output=True, text=True, **kw)
    if done.returncode:
        raise RuntimeError(f"{args[0]} failed: {done.stderr.strip()[-800:]}")
    return done.stdout


_held: list = []


def one_at_a_time(work):
    """A copy started by hand waits for the one of the clock."""
    @functools.wraps(work)
    def inner():
        if _held:                                       # the night makes points of its own
            return work()
        with open(STATE / "lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            _held.append(f)
            try:
                return work()
            finally:
                _held.clear()
    return inner


def sql(query: str, **connection: str) -> str:
    return run("psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-c", query, env={**os.environ, **connection}).strip()


def ping(name: str, ok: bool = True) -> None:
    """Tells the watcher outside the server. It gets no data, only "done" or "failed"; when it hears nothing, it raises the alarm."""
    if url := os.environ.get(name, "").strip():
        try:
            urllib.request.urlopen(url.rstrip("/") + ("" if ok else "/fail"), timeout=10).close()
        except OSError as exc:
            log(f"The watcher could not be reached: {exc}")


# ------------------------------------------------------------------ to the storage and back
def _pipe(source, steps: list[list[str]], target: Path) -> None:
    """source | step | step > target, and an error of any of them is an error."""
    with open(target, "wb") as out:
        running, last = [], source
        for i, step in enumerate(steps):
            p = subprocess.Popen(step, stdin=last, stdout=out if i == len(steps) - 1 else subprocess.PIPE, stderr=subprocess.PIPE)
            if last is not None:
                last.close()
            running.append(p)
            last = p.stdout
        errors = [(p.args[0], p.stderr.read().decode()[-400:], p.wait()) for p in reversed(running)]
    if bad := [f"{name}: {text}" for name, text, code in errors if code]:
        target.unlink(missing_ok=True)
        raise RuntimeError("; ".join(bad))


def locked(source: Path, target: Path) -> Path:
    _pipe(open(source, "rb"), [["zstd", "-q", "-c"], ["age", "-r", os.environ["AGE_RECIPIENT"]]], target)
    return target


def send(local: Path, name: str, store: str = "STORE") -> None:
    """The storage refuses a copy whose checksum does not agree, so a success means that it arrived whole."""
    run("rclone", "copyto", "--no-check-dest", "--s3-no-head", "--s3-no-check-bucket", "--retries", "3", "--contimeout", "15s", "--timeout", "60s",
        str(local), f"{os.environ[store].rstrip('/')}/{os.environ['INSTANCE']}/{name}")


def lock_and_send(source: Path, name: str, store: str = "STORE") -> None:
    WORK.mkdir(exist_ok=True)
    out = locked(source, WORK / "outgoing")
    try:
        send(out, name, store)
    finally:
        out.unlink(missing_ok=True)


# ------------------------------------------------------------------ a point every 5 minutes
def send_log() -> None:
    SENT.mkdir(exist_ok=True)
    for f in sorted(p for p in SPOOL.iterdir() if p.is_file() and not p.name.startswith(".")):
        lock_and_send(f, f"wal/{f.name}")
        f.rename(SENT / f.name)


def send_files() -> int:
    """Uploaded files never change, so each is sent once."""
    listed = STATE / "files.txt"
    sent = set(listed.read_text().splitlines()) if listed.exists() else set()
    all_files = sorted(str(p.relative_to(FILES)) for p in FILES.rglob("*") if p.is_file())
    with open(listed, "a") as out:
        for name in all_files:
            if name not in sent:
                try:
                    while time.time() - (FILES / name).stat().st_mtime < 2:      # still being written
                        time.sleep(1)
                    lock_and_send(FILES / name, f"files/{name}")
                except FileNotFoundError:                                        # refused by the ERP and taken away again
                    continue
                out.write(name + "\n")
                out.flush()
    return len(all_files)


@one_at_a_time
def point() -> dict:
    """The database marks the point first and the files are sent after it. A file is always stored before the record that names it, so
    every record up to the point finds its file."""
    if not (base := read("base").get("name")):
        raise RuntimeError("There is no full copy yet, so a point could not be recovered")
    at = dt.datetime.now(dt.timezone.utc)
    name = f"erp_{at:%Y%m%dT%H%M%SZ}"
    sql(f"SELECT pg_create_restore_point('{name}')")
    segment = sql("SELECT pg_walfile_name(pg_switch_wal())")
    for _ in range(120):
        if (SPOOL / segment).exists() or (SENT / segment).exists():
            break
        time.sleep(0.5)
    else:
        raise RuntimeError(f"The change log {segment} did not arrive within a minute")
    send_log()
    files = send_files()
    done = {"point": name, "at": at.isoformat(), "segment": segment, "files": files, "base": base}
    WORK.mkdir(exist_ok=True)
    (WORK / "point.json").write_text(json.dumps(done))
    lock_and_send(WORK / "point.json", f"points/{name}.json")
    write("point", done)
    ping("HEARTBEAT_URL")
    return done


def read(name: str) -> dict:
    f = STATE / f"{name}.json"
    return json.loads(f.read_text()) if f.exists() else {}


def write(name: str, data: dict) -> None:
    (STATE / f"{name}.json.new").write_text(json.dumps(data))
    (STATE / f"{name}.json.new").rename(STATE / f"{name}.json")


# ------------------------------------------------------------------ record counts and sums
def totals(**connection: str) -> dict:
    """Every table: rows, the last number and the sum of each number column, in one statement, so all belong to the same moment."""
    columns = json.loads(sql(
        "SELECT coalesce(json_agg(json_build_array(c.table_name, c.column_name, c.data_type)"
        " ORDER BY c.table_name, c.ordinal_position), '[]')"
        " FROM information_schema.columns c JOIN information_schema.tables t USING (table_schema, table_name)"
        " WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'", **connection))
    parts = totals_query(columns)
    out: dict[str, dict] = {}
    for line in sql(" UNION ALL ".join(parts), **connection).splitlines() if parts else []:
        table, _, values = line.partition("|")
        out.setdefault(table, {}).update(json.loads(values))
    return out


def totals_query(columns: list) -> list[str]:
    tables: dict[str, list[str]] = {}
    for table, column, kind in columns:
        if table in MOVING:
            continue
        tables.setdefault(table, [])
        if kind in ("integer", "bigint", "numeric", "smallint"):
            tables[table].append(column)
    parts = []
    for table, numbers in tables.items():
        for i in range(0, max(len(numbers), 1), 40):
            sums = "".join(f", '{c}', coalesce(sum(\"{c}\"), 0)::text" for c in numbers[i:i + 40])
            parts.append(f"SELECT '{table}', json_build_object('rows', count(*){sums})::text FROM \"{table}\"")
    return parts


def differences(before: dict, after: dict) -> list[str]:
    """What was there before must be there unchanged. New tables and columns are allowed."""
    out = []
    for table, values in before.items():
        now = after.get(table)
        if now is None:
            out.append(f"{table}: the table is missing")
            continue
        for k, v in values.items():
            if now.get(k) != v and not (table in GROWING and k in now and Decimal(now[k]) >= Decimal(v)):
                out.append(f"{table}.{k}: {v} before, {now.get(k, 'missing')} now")
    return out


def missing_files(**connection: str) -> list[str]:
    """Files that a record names and that are not in the folder of uploads."""
    texts = json.loads(sql(
        "SELECT coalesce(json_agg(json_build_array(c.table_name, c.column_name)), '[]') FROM information_schema.columns c"
        " JOIN information_schema.tables t USING (table_schema, table_name) WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'"
        " AND c.data_type IN ('character varying', 'text', 'json', 'jsonb')", **connection))
    found = sql(" UNION ".join(f"SELECT (regexp_matches(\"{c}\"::text, '({FILE_KEY})', 'g'))[1] FROM \"{t}\""
                               for t, c in texts if t not in LOGS), **connection)
    return [k for k in found.splitlines() if not (FILES / k).is_file()]


# ------------------------------------------------------------------ the nightly copy and its test
@one_at_a_time
def night() -> None:
    copy = WORK / "copy"
    shutil.rmtree(copy, ignore_errors=True)
    at = dt.datetime.now(dt.timezone.utc)
    run("pg_basebackup", "-D", str(copy), "-Fp", "-X", "none", "-c", "fast", "--no-password")
    start = SEGMENT_IN_LABEL.search((copy / "backup_label").read_text()).group(1)
    name = f"{at:%Y%m%dT%H%M%SZ}_{start}"
    packed = WORK / "base"
    _pipe(None, [["tar", "-C", str(copy), "-cf", "-", "."], ["zstd", "-q", "-c"], ["age", "-r", os.environ["AGE_RECIPIENT"]]], packed)
    send(packed, f"base/{name}")
    packed.unlink()
    write("base", {"name": name, "at": at.isoformat()})
    try:
        test_copy(copy)
    finally:
        shutil.rmtree(copy, ignore_errors=True)
    old = (at - dt.timedelta(hours=1)).timestamp()                  # the log before this copy is no longer needed here
    for f in SENT.iterdir():
        if f.stat().st_mtime < old:
            f.unlink()


SEGMENT_IN_LABEL = re.compile(r"START WAL LOCATION: \S+ \(file ([0-9A-F]{24})\)")


def quiet_point() -> tuple[dict, dict]:
    """A point at a moment when nobody saved anything, so that the copy can be compared figure by figure."""
    for _ in range(20):
        before = totals()
        p = point()
        if totals() == before:
            return p, before
        time.sleep(15)
    raise RuntimeError("Somebody was saving all the time; the copy could not be compared")


def recovery_settings(target: str, log_folder: str, timeline: int) -> str:
    return (f"restore_command = 'cp {log_folder}/%f %p'\nrecovery_target_name = '{target}'\nrecovery_target_timeline = '{timeline}'\n"
            "recovery_target_action = 'promote'\n")


def test_copy(copy: Path) -> None:
    """Starts the copy in this container, without a network address, and compares it with the real database. An untested backup is none."""
    p, expected = quiet_point()
    with open(copy / "postgresql.auto.conf", "a") as f:
        f.write(recovery_settings(p["point"], str(SENT), int(p["segment"][:8], 16)))
        f.write("archive_mode = off\nlisten_addresses = ''\nunix_socket_directories = '/work'\nshared_buffers = 32MB\nmax_connections = 60\n"
                "jit = off\nmax_parallel_workers_per_gather = 0\n")             # the comparison of every table would need several times the memory
    (copy / "pg_hba.conf").write_text("local all all trust\n")
    (copy / "recovery.signal").touch()
    copy.chmod(0o700)
    server = subprocess.Popen(["postgres", "-D", str(copy)], stdout=open(WORK / "copy.log", "wb"), stderr=subprocess.STDOUT)
    here = {"PGHOST": "/work", "PGUSER": "postgres"}
    try:
        for _ in range(600):
            if server.poll() is not None:
                raise RuntimeError("The copy did not start: " + (WORK / "copy.log").read_text()[-800:])
            try:
                if sql("SELECT pg_is_in_recovery()", **here) == "f":
                    break
            except RuntimeError:
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError("The copy did not finish its recovery")
        problems = differences(expected, totals(**here)) + [f"file missing: {k}" for k in missing_files(**here)]
    finally:
        server.terminate()
        server.wait(60)
    if problems:
        raise RuntimeError(f"The copy differs from the database in {len(problems)} place(s): " + "; ".join(problems[:10]))
    write("tested", {"at": dt.datetime.now(dt.timezone.utc).isoformat(), "point": p["point"], "tables": len(expected)})
    log(f"The nightly copy was started and agrees in {len(expected)} tables, up to {p['point']}")


@one_at_a_time
def month() -> None:
    """A copy that needs no other part: a normal export of the database, and all files."""
    label = f"{dt.datetime.now(INDIA):%Y-%m}"
    for name, command in (("database.dump", ["pg_dump", "-Fc", "--no-password"]), ("files.tar", ["tar", "-C", str(FILES), "-cf", "-", "."])):
        out = WORK / "monthly"
        _pipe(None, [command, ["age", "-r", os.environ["AGE_RECIPIENT"]]], out)
        send(out, f"{label}/{name}", "MONTHLY_STORE")
        out.unlink()
    write("month", {"label": label})


# ------------------------------------------------------------------ the clock
def nearly_full() -> list[str]:
    out = []
    for p in (SPOOL, WORK):
        use = shutil.disk_usage(p)
        if use.used / use.total > 0.8:
            out.append(f"The disk of {p} is {use.used * 100 // use.total} % full")
    return out


def due(now: dt.datetime, base: dict, monthly: dict) -> list[str]:
    """What the night still has to do. The first copy is made at once, whatever the hour."""
    if not base:
        return ["night"]
    out = []
    last = dt.datetime.fromisoformat(base["at"]).astimezone(INDIA)
    if now.hour >= NIGHT_HOUR and last.date() < now.date():
        out.append("night")
    if now.hour >= NIGHT_HOUR and monthly.get("label") != f"{now:%Y-%m}":
        out.append("month")
    return out


def forever() -> None:
    tried: dict[str, float] = {}
    while True:
        began = time.time()
        for what, work, watcher in (("night", night, "NIGHTLY_URL"), ("month", month, "NIGHTLY_URL")):
            if what in due(dt.datetime.now(INDIA), read("base"), read("month")) and time.time() - tried.get(what, 0) > 3600:
                tried[what] = time.time()
                try:
                    work()
                    ping(watcher)
                except Exception as exc:                              # noqa: BLE001 - the clock must go on
                    log(f"FAILED {what}: {exc}")
                    ping(watcher, ok=False)
        try:
            p = point()
            log(f"Point {p['point']} complete, {p['files']} files")
        except Exception as exc:                                      # noqa: BLE001
            log(f"FAILED point: {exc}")
            ping("HEARTBEAT_URL", ok=False)
        for text in nearly_full():
            log(text)
            ping("NIGHTLY_URL", ok=False)
        time.sleep(max(5, EVERY - (time.time() - began)))


# ------------------------------------------------------------------ recovery
def choose(points: list[str], wanted: str) -> str:
    """The newest point, or the newest one not later than ``wanted`` (UTC, 20270115T0905)."""
    names = sorted(p.removesuffix(".json") for p in points)
    fits = names if wanted == "latest" else [n for n in names if n <= f"erp_{wanted}~"]
    if not fits:
        raise SystemExit(f"There is no complete point {'at all' if wanted == 'latest' else 'before ' + wanted}.")
    return fits[-1]


def needed_log(names: list[str], base: str, last: str) -> list[str]:
    """The parts of the change log from the copy to the point, on any timeline, and the small files that name the timelines."""
    first = base.rsplit("_", 1)[1]
    return [n for n in names if n.endswith(".history") or (SEGMENT.match(n) and first[8:] <= n[8:] <= last[8:])]


def fetch(identity: str, wanted: str, data: Path, log_folder: Path, files: Path) -> None:
    """Needs the recovery key of the storage and the opening half of the age key, both brought by the owner."""
    root = f"{os.environ['STORE'].rstrip('/')}/{os.environ['INSTANCE']}"
    for folder in (data, log_folder, files):
        folder.mkdir(parents=True, exist_ok=True)
        if any(folder.iterdir()):
            raise SystemExit(f"{folder} is not empty. A recovery never writes over anything.")

    def names(part: str) -> list[str]:
        return run("rclone", "lsf", "-R", "--files-only", f"{root}/{part}").splitlines()

    def opened(source: Path, target: Path, *more: list[str]) -> None:
        _pipe(open(source, "rb"), [["age", "-d", "-i", identity], ["zstd", "-q", "-d", "-c"], *more], target)

    inbox = WORK / "inbox"
    shutil.rmtree(inbox, ignore_errors=True)
    inbox.mkdir(parents=True)
    chosen = choose(names("points"), wanted)
    run("rclone", "copyto", f"{root}/points/{chosen}.json", str(inbox / "p"))
    opened(inbox / "p", inbox / "point.json")
    p = json.loads((inbox / "point.json").read_text())
    log(f"Recovering {p['point']} from the copy {p['base']}")
    run("rclone", "copyto", f"{root}/base/{p['base']}", str(inbox / "base"))
    opened(inbox / "base", inbox / "tar.log", ["tar", "-C", str(data), "-xf", "-"])
    (inbox / "base").unlink()
    wanted_log = needed_log(names("wal"), p["base"], p["segment"])
    (inbox / "list").write_text("\n".join(wanted_log))
    run("rclone", "copy", "--files-from", str(inbox / "list"), "--transfers", "16", f"{root}/wal", str(inbox / "wal"))
    for n in wanted_log:
        opened(inbox / "wal" / n, log_folder / n)
    run("rclone", "copy", "--transfers", "16", f"{root}/files", str(inbox / "files"))
    for f in (inbox / "files").rglob("*"):
        if f.is_file():
            target = files / f.relative_to(inbox / "files")
            target.parent.mkdir(parents=True, exist_ok=True)
            opened(f, target)
    with open(data / "postgresql.auto.conf", "a") as f:
        f.write(recovery_settings(p["point"], str(log_folder), int(p["segment"][:8], 16)))
    (data / "recovery.signal").touch()
    data.chmod(0o700)
    shutil.rmtree(inbox)
    log(f"Ready: {len(wanted_log)} parts of the change log. Start the database now; it stops exactly at the point.")


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("what", choices=["run", "point", "night", "month", "totals", "compare", "missing-files", "fetch"])
    a.add_argument("files", nargs="*")
    a.add_argument("--identity")
    a.add_argument("--point", default="latest")
    x = a.parse_args()
    if x.what == "run":
        forever()
    elif x.what in ("point", "night", "month"):
        print(json.dumps(globals()[x.what]() or read({"night": "tested"}.get(x.what, x.what))))
    elif x.what == "totals":
        print(json.dumps(totals()))
    elif x.what in ("compare", "missing-files"):
        found = missing_files() if x.what == "missing-files" else differences(*(json.loads(Path(f).read_text()) for f in x.files))
        print("\n".join(found) or "No difference")
        sys.exit(bool(found))
    else:
        fetch(x.identity, x.point, Path("/restore/data"), Path("/spool/restore"), Path("/restore/files"))


if __name__ == "__main__":
    main()
