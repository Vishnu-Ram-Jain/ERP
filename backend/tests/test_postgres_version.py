"""One PostgreSQL version everywhere (owner decision 2026-12-30): the Mac, Windows, GitHub and the servers."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import start_check
from app.core.database import AsyncSessionLocal
from app.core.postgres import MAIN, NEW_DATABASE, VERSION

REPO = Path(__file__).resolve().parents[2]


def test_every_place_names_the_same_version():
    assert VERSION.split(".")[0] == str(MAIN)
    ci = "".join(f.read_text(encoding="utf-8") for f in sorted((REPO / ".github/workflows").glob("*.yml")))
    server = (REPO / "deploy/backup/Dockerfile").read_text(encoding="utf-8")
    named = re.findall(r"postgres:([\w.]+)", ci) + re.findall(r"FROM postgres:([\w.]+)", server)
    assert len(named) >= 2 and set(named) == {VERSION}
    assert f"/usr/lib/postgresql/{MAIN}/" in server or "/usr/lib/postgresql" not in server


def test_new_databases_sort_the_same_everywhere():
    """A server's first database is made by the image, every other one by the tools: both with the built-in rules."""
    compose = (REPO / "deploy/instance/compose.yml").read_text(encoding="utf-8")
    assert "--locale-provider=builtin" in compose and "--locale=C.UTF-8" in compose and "--encoding=UTF8" in compose
    assert "LOCALE_PROVIDER builtin LOCALE 'C.UTF-8'" in NEW_DATABASE and "ENCODING 'UTF8'" in NEW_DATABASE


async def test_the_erp_does_not_start_on_another_main_version(monkeypatch):
    async with AsyncSessionLocal() as s:
        await start_check.check(s)
        monkeypatch.setattr(start_check, "MAIN", MAIN + 1)
        with pytest.raises(start_check.UnsafeStart, match=f"needs PostgreSQL {MAIN + 1}, and PostgreSQL {MAIN} is running"):
            await start_check.check(s)


@pytest.mark.parametrize("address", ["", "sqlite+aiosqlite:///./silvix.db", "postgresql://u:hidden-word@localhost/silvix_main"])
def test_only_the_address_of_a_postgresql_database_is_accepted(address, tmp_path):
    r = subprocess.run([sys.executable, "-c", "import app.core.database"], cwd=REPO / "backend", capture_output=True, text=True,
                       env={**os.environ, "DATABASE_URL": address})
    assert r.returncode and "python -m tools.database setup" in r.stderr and "hidden-word" not in r.stderr
