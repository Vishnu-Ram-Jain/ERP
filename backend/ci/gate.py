"""The one required check: passes only when every test is proved to have run and passed.

    python -m ci.gate --reports DIR --groups backend=8 [--base REV]
    NEEDS='${{ toJSON(needs) }}'  CI_COMMIT=<sha>

It fails closed. A failed, cancelled or skipped job, a missing, incomplete or foreign report, a test
that is absent, run twice, deselected, unexpectedly skipped or removed without approval, and any error
in this script itself all make it fail. For a change to documents only (``ci.scope``) the test jobs must
all have been skipped, and nothing else is needed.

The server rehearsal (deploy/load/rehearsal.sh) is needed when ``ci.scope`` says so. It then has to succeed and to leave a report, for
this commit, of every step the script has.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from io import BytesIO
from pathlib import Path

from ci import groups as grouping

SCOPE_JOB = "scope"
SERVER_JOB = "server"
BACKEND = grouping.BACKEND
MAX_LISTED = 40
SERVER_REPORT = "result-server-1.json"


def check_jobs(needs: dict, required: set[str]) -> tuple[bool, bool, list[str]]:
    """``(is code, needs the server rehearsal, problems)`` from the results of the other jobs."""
    problems = []
    if set(needs) != (every := required | {SCOPE_JOB, SERVER_JOB}):
        problems.append(f"the gate must wait for exactly these jobs: {', '.join(sorted(every))}")
    scope = needs.get(SCOPE_JOB) or {}
    if scope.get("result") != "success":
        problems.append(f"job {SCOPE_JOB}: {scope.get('result', 'missing')}")
    answer = (scope.get("outputs") or {}).get("code")
    if answer not in ("true", "false"):
        problems.append(f"job {SCOPE_JOB} did not say whether this is a code change")
    code = answer != "false"
    rehearse = (scope.get("outputs") or {}).get("server")
    if rehearse not in ("true", "false") or (rehearse == "true" and not code):
        problems.append(f"job {SCOPE_JOB} did not say whether the server rehearsal is needed")
    server = rehearse != "false"
    for name in sorted(required | {SERVER_JOB}):
        result = (needs.get(name) or {}).get("result", "missing")
        wanted = "success" if (server if name == SERVER_JOB else code) else "skipped"
        if result != wanted:
            problems.append(f"job {name}: {result}, expected {wanted}")
    return code, server, problems


def check_server(folder: Path, commit: str, script: Path) -> list[str]:
    """The report of the server rehearsal: this commit, finished, and every step of the script in its order."""
    files = list(folder.rglob(SERVER_REPORT))
    if len(files) != 1:
        return [f"report {SERVER_REPORT}: {'missing' if not files else 'found more than once'}"]
    try:
        r = json.loads(files[0].read_text(encoding="utf-8"))
        ok = isinstance(r, dict) and r.get("complete") is True and isinstance(r.get("steps"), list)
    except ValueError:
        ok = False
    if not ok:
        return [f"report {SERVER_REPORT}: incomplete"]
    if not commit or r.get("commit") != commit or r.get("suite") != SERVER_JOB:
        return [f"report {SERVER_REPORT}: made for another commit"]
    steps = re.findall(r'^step "(.+)"$', script.read_text(encoding="utf-8"), re.M)
    if not steps or r["steps"] != steps:
        return [f"report {SERVER_REPORT}: {len(r['steps'])} steps instead of the {len(steps)} of the rehearsal"]
    return []


def load_reports(folder: Path, groups: dict[str, int], commit: str) -> tuple[dict, dict, list[str]]:
    """``(expected test lists, group reports, problems)``; every expected file exactly once."""
    problems, lists, runs = [], {}, {s: {} for s in groups}
    names = {f"tests-{s}.json": (s, 0) for s in groups}
    names |= {f"result-{s}-{i}.json": (s, i) for s, n in groups.items() for i in range(1, n + 1)}
    names["result-frontend-1.json"] = ("frontend", 1)
    found: dict[str, list[Path]] = {}
    for p in folder.rglob("*.json"):
        if p.name != SERVER_REPORT:                     # check_server
            found.setdefault(p.name, []).append(p)
    problems += [f"unexpected report {n}" for n in sorted(set(found) - set(names))]
    for name, (suite, group) in names.items():
        files = found.get(name, [])
        if len(files) != 1:
            problems.append(f"report {name}: {'missing' if not files else 'found more than once'}")
            continue
        try:
            r = json.loads(files[0].read_text(encoding="utf-8"))
            ok = isinstance(r, dict) and r.get("complete") is True and isinstance(r.get("tests"), list)
        except ValueError:
            ok = False
        if not ok:
            problems.append(f"report {name}: incomplete")
            continue
        total = 1 if suite == "frontend" else groups[suite]
        if r.get("suite") != suite or (group and (r.get("group"), r.get("groups")) != (group, total)):
            problems.append(f"report {name}: belongs to another group")
            continue
        if not commit or r.get("commit") != commit:
            problems.append(f"report {name}: made for another commit")
            continue
        if r.get("exit_status") != 0:
            problems.append(f"report {name}: the run ended with status {r.get('exit_status')}")
        if group:
            runs.setdefault(suite, {})[group] = r
        else:
            lists[suite] = r
    return lists, runs, problems


def _some(ids) -> str:
    ids = sorted(ids)
    more = f" and {len(ids) - MAX_LISTED} more" if len(ids) > MAX_LISTED else ""
    return ", ".join(ids[:MAX_LISTED]) + more


def check_suite(suite: str, expected: dict, runs: dict[int, dict], skips: list[str], backend: Path) -> list[str]:
    """Every test on the expected list ran exactly once, and passed or was allowed to skip."""
    problems = []
    listed = expected.get("collected") or []
    want = set(listed)
    if not expected.get("collect_only") or not want or len(want) != len(listed) or expected.get("deselected"):
        problems.append(f"{suite}: the expected test list is not usable")

    # The list itself is checked against the files in the repository.
    for file, args in grouping.targets(suite, backend).items():
        for a in args:
            if not any(i == a or i.startswith((a + "::", a + "[")) for i in want):
                problems.append(f"{suite}: {a} contributes no test")
    extra = {i.split("::")[0] for i in want} - set(grouping.targets(suite, backend))
    problems += [f"{suite}: {f} is not a test file" for f in sorted(extra)]

    ran: Counter = Counter()
    outcome: dict[str, dict] = {}
    for n, r in sorted(runs.items()):
        ids = [t["id"] for t in r["tests"]]
        ran.update(ids)
        outcome |= {t["id"]: t for t in r["tests"]}
        if r.get("deselected"):
            problems.append(f"{suite} group {n}: deselected {_some(r['deselected'])}")
        if Counter(r.get("collected") or []) != Counter(ids):
            problems.append(f"{suite} group {n}: found {len(r.get('collected') or [])} tests but ran {len(ids)}")
        unfinished = [t["id"] for t in r["tests"] if t.get("finished") is not True]
        if unfinished:
            problems.append(f"{suite} group {n}: not finished: {_some(unfinished)}")
    for text, ids in (
        ("did not run", want - set(ran)),
        ("ran but is not on the expected list", set(ran) - want),
        ("ran more than once", {i for i, k in ran.items() if k > 1}),
        ("failed", {i for i, t in outcome.items() if t["outcome"] not in ("passed", "skipped")}),
    ):
        if ids:
            problems.append(f"{suite}: {len(ids)} {text}: {_some(ids)}")

    if len(set(skips)) != len(skips):
        problems.append(f"{suite}: expected_skips.json lists a test twice")
    skipped = {i for i, t in outcome.items() if t["outcome"] == "skipped"}
    if skipped - set(skips):
        problems.append(f"{suite}: unexpectedly skipped: {_some(skipped - set(skips))}")
    if set(skips) - skipped:
        problems.append(f"{suite}: listed in expected_skips.json but not skipped: {_some(set(skips) - skipped)}")
    return problems


def check_frontend(runs: dict[int, dict], frontend: Path) -> list[str]:
    r = runs.get(1)
    if r is None:
        return []                                       # already reported as missing
    tests = frontend / "tests"
    files = {p.relative_to(tests).as_posix() for ext in ("ts", "tsx") for p in tests.rglob(f"*.test.{ext}")}
    ids = [t["id"] for t in r["tests"]]
    problems = []
    if not files or set(r.get("files") or []) != files or {i.split("::")[0] for i in ids} != files:
        problems.append("frontend: the test files that ran are not the test files in the repository")
    if len(set(ids)) != len(ids):
        problems.append(f"frontend: tests with the same name: {_some({i for i, k in Counter(ids).items() if k > 1})}")
    bad = {t["id"] for t in r["tests"] if t["outcome"] != "passed"}
    if bad:
        problems.append(f"frontend: {len(bad)} not passed: {_some(bad)}")
    return problems


def names_in(root: Path) -> set[str]:
    """The test functions of a source tree and its frontend test files."""
    names = set()
    for p in (root / "backend" / "tests").rglob("*.py"):
        if not (p.name.startswith("test_") or p.name.endswith("_test.py")):
            continue
        file = p.relative_to(root / "backend").as_posix()
        for node in ast.parse(p.read_text(encoding="utf-8")).body:
            is_class = isinstance(node, ast.ClassDef) and node.name.startswith("Test")
            inner, prefix = (node.body, f"{file}::{node.name}") if is_class else ([node], file)
            names |= {f"{prefix}::{f.name}" for f in inner
                      if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name.startswith("test")}
    names |= {f"frontend/tests/{p.relative_to(root / 'frontend' / 'tests').as_posix()}"
              for ext in ("ts", "tsx") for p in (root / "frontend" / "tests").rglob(f"*.test.{ext}")}
    return names


def check_removals(before: set[str], after: set[str], approved: list[str]) -> list[str]:
    gone = before - after - set(approved)
    return [f"{len(gone)} test(s) removed or renamed without an entry in ci/removed_tests.txt: {_some(gone)}"] if gone else []


def names_at(rev: str, root: Path) -> set[str]:
    data = subprocess.run(["git", "archive", rev, "backend/tests", "frontend/tests"], cwd=root, check=True, capture_output=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=BytesIO(data)) as tar:
            tar.extractall(tmp, filter="data")
        return names_in(Path(tmp))


def summary(problems: list[str], runs: dict[str, dict[int, dict]]) -> str:
    out = [f"## CI gate: {'failed' if problems else 'passed'}", ""]
    out += [f"- {p}" for p in problems] + ([""] if problems else [])
    rows = [(s, n, r) for s, g in runs.items() for n, r in sorted(g.items())]
    if rows:
        out += ["| Suite | Group | Passed | Skipped | Failed | Test time |", "| --- | --- | --- | --- | --- | --- |"]
        for s, n, r in rows:
            c = Counter(t["outcome"] for t in r["tests"])
            bad = len(r["tests"]) - c["passed"] - c["skipped"]
            out.append(f"| {s} | {n} | {c['passed']} | {c['skipped']} | {bad} | {sum(t['seconds'] for t in r['tests']):.0f} s |")
        for title, pick in (("Failing tests", lambda t: t["outcome"] not in ("passed", "skipped")),
                            ("Skipped tests", lambda t: t["outcome"] == "skipped")):
            hits = [f"- `{s}` {t['id']}" + (f" ({t['reason']})" if t.get("reason") else "")
                    for s, _, r in rows for t in r["tests"] if pick(t)]
            if hits:
                out += ["", f"### {title}", *hits]
        slow = sorted(((t["seconds"], s, t["id"]) for s, _, r in rows for t in r["tests"]), reverse=True)[:15]
        out += ["", "### Slowest tests", *(f"- {sec:.1f} s `{s}` {i}" for sec, s, i in slow)]
    return "\n".join(out) + "\n"


def timings(runs: dict[str, dict[int, dict]]) -> dict:
    """New contents for ``timings.json``."""
    out: dict = {}
    for suite in grouping.SUITES:
        per: Counter = Counter()
        for r in runs.get(suite, {}).values():
            for t in r["tests"]:
                per[t["id"].split("::")[0]] += t["seconds"]
        out[suite] = {f: round(s, 1) for f, s in sorted(per.items())}
    return out


def main(argv=None, env=os.environ) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reports", type=Path, required=True)
    ap.add_argument("--groups", required=True, help="backend=8")
    ap.add_argument("--jobs", required=True, help="the jobs that must succeed, comma separated")
    ap.add_argument("--base", help="compare the tests with this commit (pull requests)")
    ap.add_argument("--timings", type=Path)
    a = ap.parse_args(argv)
    groups = {s: int(n) for s, n in (g.split("=") for g in a.groups.split(","))}
    if set(groups) != set(grouping.SUITES):
        raise SystemExit("--groups must name every suite")

    code, server, problems = check_jobs(json.loads(env["NEEDS"]), set(a.jobs.split(",")))
    runs: dict = {}
    if code:
        lists, runs, more = load_reports(a.reports, groups, env.get("CI_COMMIT", ""))
        problems += more
        skips = json.loads((BACKEND / "ci" / "expected_skips.json").read_text(encoding="utf-8"))
        for suite in groups:
            if suite in lists:
                problems += check_suite(suite, lists[suite], runs[suite], skips[suite], BACKEND)
        if server:
            problems += check_server(a.reports, env.get("CI_COMMIT", ""), BACKEND.parent / "deploy" / "load" / "rehearsal.sh")
        problems += check_frontend(runs.get("frontend", {}), BACKEND.parent / "frontend")
        if a.base:
            problems += check_removals(names_at(a.base, BACKEND.parent), names_in(BACKEND.parent),
                                       grouping.read_list(BACKEND / "ci" / "removed_tests.txt"))
        if a.timings and not problems:
            a.timings.write_text(json.dumps(timings(runs), indent=1) + "\n", encoding="utf-8")
    text = summary(problems, runs)
    print(text)
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    for p in problems:
        print(f"::error::{p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
