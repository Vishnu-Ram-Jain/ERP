"""One-time run (temporary branch, never merged): every backend test file with the test database on PostgreSQL.

    python -m ci.postgres_once 8 1     # the test files of group 1 of 8, one per line
"""
import json
import sys

from ci.groups import BACKEND, assign, backend_files

if __name__ == "__main__":
    t = json.loads((BACKEND / "ci" / "timings.json").read_text(encoding="utf-8"))
    seconds = {f: t["postgres"].get(f, t["sqlite"].get(f, 5) * (1 if "migration" in f else 3)) for f in backend_files()}
    print("\n".join(assign(backend_files(), seconds, int(sys.argv[1]))[int(sys.argv[2]) - 1]))
