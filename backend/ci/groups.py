"""Divide the backend test files into groups of about equal running time.

    python -m ci.groups sqlite 4 1        # the pytest arguments of group 1 of 4, one per line

The files are found on disk, so a new test file is always given to a group. ``timings.json`` only
balances the groups: a file without a recorded time counts as an average one. ``ci.gate`` checks
separately that every test really ran exactly once.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
SUITES = ("sqlite", "postgres")


def read_list(path: Path) -> list[str]:
    """The entries of a list file: one per line, ``#`` starts a comment."""
    lines = (line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line]


def backend_files(backend: Path = BACKEND) -> list[str]:
    found = {p for pattern in ("test_*.py", "*_test.py") for p in (backend / "tests").rglob(pattern)}
    return sorted(p.relative_to(backend).as_posix() for p in found)


def targets(suite: str, backend: Path = BACKEND) -> dict[str, list[str]]:
    """``{test file: pytest arguments}`` of a suite."""
    if suite == "sqlite":
        return {f: [f] for f in backend_files(backend)}
    if suite != "postgres":
        raise ValueError(f"unknown suite {suite!r}")
    out: dict[str, list[str]] = {}
    for entry in read_list(backend / "ci" / "postgres_tests.txt"):
        out.setdefault(entry.split("::", 1)[0], []).append(entry)
    for file, entries in out.items():
        if len(set(entries)) != len(entries) or (file in entries and len(entries) > 1):
            raise ValueError(f"postgres_tests.txt lists tests of {file} more than once")
        if not (backend / file).is_file():
            raise ValueError(f"postgres_tests.txt lists {file}, which does not exist")
    return out


def assign(files: list[str], seconds: dict[str, float], groups: int) -> list[list[str]]:
    """Longest file first, always to the group with the least work so far. Same input, same result."""
    if groups < 1 or len(files) < groups:
        raise ValueError(f"cannot divide {len(files)} files into {groups} groups")
    known = sorted(seconds[f] for f in files if f in seconds)
    default = known[len(known) // 2] if known else 1.0
    load, out = [0.0] * groups, [[] for _ in range(groups)]
    for f in sorted(files, key=lambda f: (-seconds.get(f, default), f)):
        i = min(range(groups), key=lambda i: (load[i], i))
        load[i] += seconds.get(f, default)
        out[i].append(f)
    return [sorted(g) for g in out]


def arguments(suite: str, groups: int, group: int, backend: Path = BACKEND) -> list[str]:
    if not 1 <= group <= groups:
        raise ValueError(f"group {group} is not between 1 and {groups}")
    chosen = targets(suite, backend)
    seconds = json.loads((backend / "ci" / "timings.json").read_text(encoding="utf-8")).get(suite, {})
    return [a for f in assign(sorted(chosen), seconds, groups)[group - 1] for a in chosen[f]]


if __name__ == "__main__":
    print("\n".join(arguments(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))))
