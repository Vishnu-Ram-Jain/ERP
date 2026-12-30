"""The database of a test server, for the scripts of this folder: ``QA_DB`` is its address (postgresql+asyncpg://…), never that of an ERP
somebody works with. ``?`` stands for a value."""
import itertools
import os
import re

from tools.postgres import Database, _Loop, name_of


class Found(list):
    def fetchall(self):
        return self

    def fetchone(self):
        return self[0] if self else None


class Opened:
    def __init__(self, read_only: bool = True):
        address = os.environ.get("QA_DB", "")
        if not address or not (read_only or re.search(r"qa|uat|test|scratch", name_of(address))):
            raise SystemExit("Set QA_DB to the address of a scratch database (docs/TESTING_AND_QA.md).")
        self.name, self.database = name_of(address), Database(address, read_only)

    def execute(self, sql: str, values=()) -> Found:
        number = itertools.count(1)
        return Found(_Loop.run(self.database.con.fetch(re.sub(r"\?", lambda _: f"${next(number)}", sql), *values)))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.database.close()
