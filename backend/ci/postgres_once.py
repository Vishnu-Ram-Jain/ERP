"""One-time run (temporary branch, never merged): the ERP tests that are not in postgres_tests.txt, on PostgreSQL.

    python -m ci.postgres_once 4 1     # the pytest arguments of group 1 of 4, one per line

Left out: tests of database upgrades (written for SQLite files; PostgreSQL has its own, test_gst_migration_postgres.py) and
tests that use no database. Tests of a file that already run on PostgreSQL are not repeated.
"""
import json
import sys

from ci.groups import BACKEND, assign, backend_files, read_list

NO_DATABASE = {f"tests/test_{n}.py" for n in (
    "ci_tools", "gst_credit_use", "gst_notes", "pg_target_guard", "release_check", "server_package", "whatsapp_phone")}


def arguments(groups: int, group: int) -> list[str]:
    listed = read_list(BACKEND / "ci" / "postgres_tests.txt")
    files = [f for f in backend_files() if f not in listed and f not in NO_DATABASE and "migration" not in f]
    seconds = json.loads((BACKEND / "ci" / "timings.json").read_text(encoding="utf-8"))["sqlite"]
    mine = assign(files, seconds, groups)[group - 1]
    return mine + [f"--deselect={e}" for e in listed if "::" in e and e.split("::", 1)[0] in mine]


if __name__ == "__main__":
    print("\n".join(arguments(int(sys.argv[1]), int(sys.argv[2]))))
