"""The CI tools (backend/ci): the quality gate must fail closed, no test may be lost between the
groups, and only real documents may skip the tests."""
import copy
import json
import re
import subprocess

import pytest

from ci import gate, groups, scope
from tests._unique import HEX, uniq

SHA = "a" * 40
JOBS = {"checks", "backend", "frontend"}
STEPS = ["Two instances", "Main is lost completely"]


def _needs(code="true", server="true", **results):
    want = "success" if code == "true" else "skipped"
    server = server if code == "true" else "false"
    return {"scope": {"result": "success", "outputs": {"code": code, "server": server}},
            **{j: {"result": results.get(j, want), "outputs": {}} for j in JOBS},
            "server": {"result": results.get("server", "success" if server == "true" else "skipped"), "outputs": {}}}


def _case(i, outcome="passed"):
    return {"id": i, "outcome": outcome, "seconds": 0.1, "finished": True}


def _report(suite, group, total, ids, **kw):
    return {"suite": suite, "group": group, "groups": total, "commit": SHA, "collect_only": group == 0,
            "collected": list(ids), "deselected": [], "tests": [_case(i) for i in ids] if group else [],
            "exit_status": 0, "complete": True, **kw}


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """A small repository with a complete, passing set of reports; ``go()`` runs the gate on it."""
    backend, reports = tmp_path / "repo" / "backend", tmp_path / "reports"
    for f in ("test_a", "test_b", "test_c"):
        (backend / "tests").mkdir(parents=True, exist_ok=True)
        (backend / "tests" / f"{f}.py").write_text("def test_1(): ...\ndef test_2(): ...\n")
    (backend / "ci").mkdir()
    (backend / "ci" / "removed_tests.txt").write_text("")
    (backend / "ci" / "expected_skips.json").write_text('{"backend": ["tests/test_c.py::test_2"]}')
    front = tmp_path / "repo" / "frontend" / "tests"
    front.mkdir(parents=True)
    (front / "x.test.ts").write_text("")
    (tmp_path / "repo" / "deploy" / "load").mkdir(parents=True)
    (tmp_path / "repo" / "deploy" / "load" / "rehearsal.sh").write_text(
        "step() { echo; }\n" + "".join(f'step "{x}"\ntrue\n' for x in STEPS))
    monkeypatch.setattr(gate, "BACKEND", backend)

    class Run:
        needs = _needs()
        root = tmp_path / "repo"
        files = {
            "tests-backend.json": _report("backend", 0, 0, [f"tests/test_{f}.py::test_{n}" for f in "abc" for n in "12"]),
            "result-backend-1.json": _report("backend", 1, 2, ["tests/test_a.py::test_1", "tests/test_a.py::test_2"]),
            "result-backend-2.json": _report("backend", 2, 2, [f"tests/test_{f}.py::test_{n}" for f in "bc" for n in "12"]),
            "result-server-1.json": {"suite": "server", "commit": SHA, "complete": True, "steps": STEPS},
            "result-frontend-1.json": _report("frontend", 1, 1, ["x.test.ts::adds up"], files=["x.test.ts"]),
        }

        def test(self, name, i):
            return next(t for t in self.files[name]["tests"] if t["id"] == i)

        def go(self):
            for name, r in self.files.items():
                folder = reports / name.removesuffix(".json")
                folder.mkdir(parents=True, exist_ok=True)
                (folder / name).write_text(r if isinstance(r, str) else json.dumps(r))
            code = gate.main(["--reports", str(reports), "--groups", "backend=2", "--jobs", ",".join(JOBS)],
                             {"NEEDS": json.dumps(self.needs), "CI_COMMIT": SHA})
            return code, capsys.readouterr().out

    r = Run()
    r.files = copy.deepcopy(Run.files)
    r.test("result-backend-2.json", "tests/test_c.py::test_2")["outcome"] = "skipped"
    return r


def _fails(run, text):
    code, out = run.go()
    assert code == 1 and text in out, out


def test_a_complete_run_passes(run):
    code, out = run.go()
    assert code == 0 and "CI gate: passed" in out, out


# --- the six failures the owner asked for ----------------------------------------------------
def test_a_failing_test_fails_the_gate(run):
    run.test("result-backend-1.json", "tests/test_a.py::test_2")["outcome"] = "failed"
    _fails(run, "1 failed: tests/test_a.py::test_2")


@pytest.mark.parametrize("result", ["cancelled", "failure", "skipped", None, ""])
@pytest.mark.parametrize("job", sorted(JOBS))
def test_a_group_that_did_not_succeed_fails_the_gate(run, job, result):
    run.needs = _needs(**{job: result})
    _fails(run, f"job {job}: {result}, expected success")


def test_a_test_file_missing_from_the_groups_fails_the_gate(run):
    r = run.files["result-backend-2.json"]
    r["tests"], r["collected"] = r["tests"][2:], r["collected"][2:]
    _fails(run, "2 did not run: tests/test_b.py::test_1, tests/test_b.py::test_2")


def test_a_test_file_missing_from_the_expected_list_fails_the_gate(run):
    (run.root / "backend" / "tests" / "test_new.py").write_text("def test_1(): ...\n")
    _fails(run, "backend: tests/test_new.py contributes no test")


def test_a_test_in_two_groups_fails_the_gate(run):
    r = run.files["result-backend-2.json"]
    r["tests"].append(_case("tests/test_a.py::test_1"))
    r["collected"].append("tests/test_a.py::test_1")
    _fails(run, "1 ran more than once: tests/test_a.py::test_1")


@pytest.mark.parametrize("name", ["tests-backend.json", "result-backend-2.json", "result-frontend-1.json",
                                  "result-server-1.json"])
def test_a_missing_or_incomplete_report_fails_the_gate(run, name):
    whole = run.files.pop(name)
    _fails(run, f"report {name}: missing")
    for broken in ("", '{"suite": "sq', "[]", json.dumps({**whole, "complete": False})):
        run.files[name] = broken
        _fails(run, f"report {name}: incomplete")


@pytest.mark.parametrize("change", [{"commit": "b" * 40}, {"group": 2}, {"groups": 3}, {"suite": "frontend"},
                                    {"exit_status": 2}, {"deselected": ["tests/test_a.py::test_9"]}])
def test_a_report_of_something_else_fails_the_gate(run, change):
    run.files["result-backend-1.json"] |= change
    assert run.go()[0] == 1


def test_a_test_that_was_found_but_not_finished_fails_the_gate(run):
    r = run.files["result-backend-1.json"]
    lost = r["tests"].pop()
    _fails(run, "backend group 1: found 2 tests but ran 1")
    r["tests"].append({**lost, "finished": False})
    _fails(run, "not finished: tests/test_a.py::test_2")


def test_an_unexpected_skip_fails_the_gate(run):
    run.test("result-backend-1.json", "tests/test_a.py::test_2")["outcome"] = "skipped"
    _fails(run, "unexpectedly skipped: tests/test_a.py::test_2")


def test_an_expected_skip_that_ran_must_be_taken_off_the_list(run):
    run.test("result-backend-2.json", "tests/test_c.py::test_2")["outcome"] = "passed"
    _fails(run, "listed in expected_skips.json but not skipped")


@pytest.mark.parametrize("outcome", ["xfailed", "xpassed", "failed", "error"])
def test_only_passed_and_agreed_skips_count(run, outcome):
    run.test("result-backend-1.json", "tests/test_a.py::test_1")["outcome"] = outcome
    _fails(run, "backend: 1 failed")


def test_a_frontend_file_that_did_not_run_fails_the_gate(run):
    (run.root / "frontend" / "tests" / "y.test.tsx").write_text("")
    _fails(run, "frontend: the test files that ran are not")


# --- documents only ---------------------------------------------------------------------------
def test_documents_only_passes_without_reports_and_only_when_the_tests_were_skipped(run):
    run.files, run.needs = {}, _needs("false")
    assert run.go()[0] == 0
    run.needs = _needs("false", backend="success")
    _fails(run, "job backend: success, expected skipped")


@pytest.mark.parametrize("scope_job", [
    {"result": "failure", "outputs": {"code": "false", "server": "false"}}, {"result": "success", "outputs": {}},
    {"result": "success", "outputs": {"code": "", "server": "false"}}, {"result": "cancelled"}, {}])
def test_an_unclear_scope_never_skips_the_tests(run, scope_job):
    run.files, run.needs = {}, {**_needs("false"), "scope": scope_job}
    assert run.go()[0] == 1


# --- the server rehearsal (owner 2026-12-30: the gate cannot pass when it fails or is missing) -----------------
@pytest.mark.parametrize("result", ["cancelled", "failure", "skipped", None, ""])
def test_a_needed_rehearsal_that_did_not_succeed_fails_the_gate(run, result):
    run.needs = _needs(server="true")
    run.needs["server"]["result"] = result
    _fails(run, f"job server: {result}, expected success")


def test_a_rehearsal_that_is_not_known_to_the_gate_fails_it(run):
    del run.needs["server"]
    _fails(run, "the gate must wait for exactly these jobs: backend, checks, frontend, scope, server")
    _fails(run, "job server: missing, expected success")


@pytest.mark.parametrize("change", [{"commit": "b" * 40}, {"steps": STEPS[:1]}, {"steps": STEPS[::-1]}, {"steps": []}, {"suite": "backend"}])
def test_a_rehearsal_that_does_not_prove_every_step_fails_the_gate(run, change):
    run.files["result-server-1.json"] |= change
    _fails(run, "report result-server-1.json: ")


def test_without_a_change_of_the_server_the_rehearsal_is_not_needed(run):
    run.needs = _needs(server="false")
    del run.files["result-server-1.json"]
    assert run.go()[0] == 0
    run.needs = _needs(server="false")
    run.needs["server"]["result"] = "failure"
    _fails(run, "job server: failure, expected skipped")
    for unclear in ("", None, "no"):
        run.needs = _needs()
        run.needs["scope"]["outputs"]["server"] = unclear
        _fails(run, "did not say whether the server rehearsal is needed")


def test_the_real_rehearsal_and_the_real_workflow_belong_together():
    root = groups.BACKEND.parent
    script = (root / "deploy" / "load" / "rehearsal.sh").read_text(encoding="utf-8")
    steps = re.findall(r'^step "(.+)"$', script, re.M)
    assert len(steps) >= 12 and len(re.findall(r"^\s*step\b(?!\()", script, re.M)) == len(steps) == len(set(steps))
    assert script.rindex("LIMIT MISSED") < script.index('"$REPORT"')                     # no report when a speed limit was missed
    server = (root / ".github" / "workflows" / "server.yml").read_text(encoding="utf-8")
    assert f"/{gate.SERVER_REPORT}" in server and "bash deploy/load/rehearsal.sh" in server and "continue-on-error" not in server
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "    uses: ./.github/workflows/server.yml\n" in ci and "    if: needs.scope.outputs.server == 'true'\n" in ci
    assert "    needs: [scope, checks, backend, frontend, server]\n    if: always()\n" in ci
    assert ci.count("continue-on-error") == 1                                          # the download the gate itself checks


@pytest.mark.parametrize(("path", "needed"), [
    ("deploy/erp", True), ("deploy/instance/compose.yml", True), (".github/workflows/server.yml", True), ("backend/requirements.txt", True),
    ("backend/alembic/versions/x.py", True), ("backend/app/core/database.py", True), ("backend/app/auth/router.py", True),
    ("backend/app/main.py", True), ("backend/tools/release_check.py", True), ("frontend/package-lock.json", True),
    ("backend/app/modules/sales/service.py", False), ("frontend/src/App.tsx", False), ("backend/tests/test_sales.py", False)])
def test_when_the_rehearsal_is_needed(path, needed):
    pr = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "feature/purchase-settlement-manual-qa"}
    changed = [("docs/A.md", "100644", "100644"), (path, "100644", "100644")]
    assert scope.server_needed(changed, pr) is needed
    assert scope.server_needed(changed, {**pr, "GITHUB_BASE_REF": "master"})              # every release
    assert scope.server_needed([], pr) and not scope.server_needed(changed[:1], {**pr, "GITHUB_BASE_REF": "master"})


def test_a_job_the_gate_does_not_know_fails_it(run):
    run.needs = {**_needs(), "extra": {"result": "success"}}
    _fails(run, "the gate must wait for exactly these jobs")


# --- removed tests -----------------------------------------------------------------------------
def test_a_removed_test_needs_an_approved_entry(run):
    before = gate.names_in(run.root)
    assert {"tests/test_a.py::test_1", "frontend/tests/x.test.ts"} <= before
    (run.root / "backend" / "tests" / "test_a.py").write_text("def test_1(): ...\n")
    after = gate.names_in(run.root)
    assert "tests/test_a.py::test_2" in gate.check_removals(before, after, [])[0]
    assert gate.check_removals(before, after, ["tests/test_a.py::test_2"]) == []


# --- groups ------------------------------------------------------------------------------------
@pytest.mark.parametrize(("suite", "n"), [("backend", 1), ("backend", 4), ("backend", 8)])
def test_every_file_is_in_exactly_one_group(suite, n):
    want = sorted(a for args in groups.targets(suite).values() for a in args)
    parts = [groups.arguments(suite, n, i) for i in range(1, n + 1)]
    assert sorted(a for p in parts for a in p) == want and all(parts)
    assert parts == [groups.arguments(suite, n, i) for i in range(1, n + 1)]        # always the same


def test_a_new_test_file_joins_a_group_without_any_registration():
    files = groups.backend_files()
    parts = groups.assign([*files, "tests/test_zz_new.py"], {f: 1.0 for f in files}, 4)
    assert sum(p.count("tests/test_zz_new.py") for p in parts) == 1


def test_groups_are_balanced_by_time():
    parts = groups.assign(list("abcd"), {"a": 9, "b": 5, "c": 4, "d": 1}, 2)
    assert parts == [["a", "d"], ["b", "c"]]


def test_every_test_runs_on_postgresql():
    """There is one suite and one database. No test may skip itself because of the database or have a list of its own."""
    assert groups.SUITES == ("backend",) and json.loads((groups.BACKEND / "ci" / "expected_skips.json").read_text()) == {"backend": []}
    assert groups.targets("backend") == {f: [f] for f in groups.backend_files()}
    hits = [f"{f}: {line.strip()}" for f in groups.backend_files() if f != "tests/test_ci_tools.py"
            for line in (groups.BACKEND / f).read_text(encoding="utf-8").splitlines() if re.search(r"dialect\.name|skip.*(sqlite|postgres)", line, re.I)]
    assert hits == []


def test_the_protection_rules_require_the_gate_by_its_real_name():
    """GitHub waits for ever for a required check that no job reports."""
    root = groups.BACKEND.parent / ".github"
    jobs = "".join(p.read_text(encoding="utf-8") for p in (root / "workflows").glob("*.yml"))
    for name in ("integration", "master"):
        rules = json.loads((root / "rulesets" / f"{name}.json").read_text(encoding="utf-8"))
        checks = [r["parameters"]["required_status_checks"] for r in rules["rules"] if r["type"] == "required_status_checks"]
        assert [c["context"] for c in checks[0]] == ["CI gate"] and "    name: CI gate\n" in jobs
        assert rules["bypass_actors"] == [] and rules["enforcement"] == "active"
        assert {r["type"] for r in rules["rules"]} == {"deletion", "non_fast_forward", "pull_request", "required_status_checks"}


# --- scope -------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["docs/PROJECT_STATUS.md", "docs/tag-printing/CURRENT_STATUS.md", "CLAUDE.md",
                                  "requirements/sales.md", "backend/README.md"])
def test_documents(path):
    assert scope.documents_only([(path, "100644", "100644")])


@pytest.mark.parametrize("path", [
    ".github/workflows/ci.yml", "backend/requirements.txt", "backend/requirements-dev.txt", "requirements.txt",
    "requirements/tool.py", "frontend/package.json", "frontend/package-lock.json", "backend/alembic/versions/x.py",
    "backend/alembic.ini", "backend/pytest.ini", "backend/ci/timings.json", "backend/ci/expected_skips.json",
    "docs/script.py", "docs/data.json", "docs/page.html", "docs/x.md.py", "backend/app/notes.md", "backend/tests/x.md",
    "frontend/src/a.md", ".claude/settings.json", ".claude/x.md", "NOTES.md", ".gitignore", "docs/../backend/x.md",
    "Docs/x.md", "docs/x.MD"])
def test_everything_else_is_code_even_among_documents(path):
    assert not scope.documents_only([(path, "100644", "100644")])
    assert not scope.documents_only([("docs/A.md", "100644", "100644"), (path, "100644", "100644")])


@pytest.mark.parametrize("mode", ["100755", "120000", "160000"])
def test_programs_links_and_submodules_are_never_documents(mode):
    assert not scope.documents_only([("docs/A.md", "000000", mode)])


def _git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "commit.gpgsign=false", *args],
                          cwd=root, check=True, capture_output=True, text=True).stdout.strip()


def test_scope_in_a_real_repository(tmp_path):
    root = tmp_path
    _git(root, "init", "-q", "-b", "main")
    (root / "docs").mkdir()
    (root / "docs" / "a.md").write_text("[ok](b.md) [web](https://example.test) `[no](c.md)`\n")
    (root / "docs" / "b.md").write_text("x\n" * 20)
    (root / "app.py").write_text("print(1)\n" * 20)
    _git(root, "add", "."), _git(root, "commit", "-qm", "one")
    first = _git(root, "rev-parse", "HEAD")
    assert not scope.documents_only(scope.changes(first, "HEAD", root))                # nothing changed: full run

    _git(root, "checkout", "-qb", "topic")
    (root / "docs" / "a.md").write_text("[gone](c.md)\n")
    _git(root, "commit", "-qam", "documents")
    pr = {"GITHUB_EVENT_NAME": "pull_request"}
    assert scope.base_commit(pr, root) is None                                          # not a merge commit
    _git(root, "checkout", "-q", "main")
    _git(root, "commit", "-q", "--allow-empty", "-m", "moved on")
    target = _git(root, "rev-parse", "HEAD")
    _git(root, "merge", "-q", "--no-ff", "topic", "-m", "merge")
    assert scope.base_commit(pr, root) == target
    assert scope.documents_only(scope.changes(target, "HEAD", root))
    assert scope.broken_links(["docs/a.md", "docs/b.md"], root) == ["docs/a.md: c.md"]

    push = {"GITHUB_EVENT_NAME": "push", "PUSH_BEFORE": first}
    assert scope.base_commit(push, root) == first
    for unusable in ("", "0" * 40, "f" * 40, "main"):
        assert scope.base_commit({**push, "PUSH_BEFORE": unusable}, root) is None
    assert scope.base_commit({"GITHUB_EVENT_NAME": "workflow_dispatch"}, root) is None

    _git(root, "mv", "app.py", "docs/app.md")                                           # code renamed to a document
    _git(root, "commit", "-qm", "rename")
    assert {p for p, _, _ in scope.changes("HEAD^", "HEAD", root)} == {"app.py", "docs/app.md"}
    assert not scope.documents_only(scope.changes("HEAD^", "HEAD", root))


def test_private_files_are_recognised():
    private = [".env", "backend/.env", "backend/.env.local", "backend/silvix.db", "x/y.sqlite3", "backend/backups/a.txt",
               "backend/storage/1.jpg", "k.pem", "a.db.bak-1", "backend/qa/reports/evidence/x.md"]
    public = ["backend/.env.example", "backend/app/core/database.py", "docs/DATABASE_AND_MIGRATIONS.md"]
    assert [p for p in private + public if scope._PRIVATE.search(p)] == private


def test_no_program_reads_a_document_that_may_skip_the_tests():
    root = groups.BACKEND.parent
    names = re.compile(r"""["'/](docs|requirements)/|["'/](CLAUDE|README)\.md""")
    hits = [p.relative_to(root).as_posix() for folder in ("backend/app", "backend/alembic", "backend/tests", "frontend/src",
                                                         "frontend/tests")
            for p in (root / folder).rglob("*") if p.suffix in (".py", ".ts", ".tsx", ".mjs")
            and p.name != "test_ci_tools.py"
            for line in p.read_text(encoding="utf-8").splitlines()
            if names.search(line) and re.search(r"open\(|read_text|read_bytes|Path\(|readFile|import ", line)]
    assert hits == []


# --- unique test codes ---------------------------------------------------------------------------
def test_short_codes_never_repeat():
    codes = [uniq(3, "abcd") for _ in range(64)]                                        # all there are
    assert len(set(codes)) == 64
    with pytest.raises(RuntimeError):
        uniq(3, "abcd")
    assert len({uniq(5) for _ in range(5000)}) == 5000 and set(uniq(5)) <= set(HEX)
