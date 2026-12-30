"""pytest plugin that writes the result of one run, test by test, as JSON for ``ci.gate``.

    CI_REPORT_FILE=out.json CI_SUITE=backend CI_GROUP=1 CI_GROUPS=8 CI_COMMIT=<sha> \
        python -m pytest -p ci.report_plugin …

With ``--collect-only`` the file is the expected test list. ``complete`` is written only when pytest
reaches the end of its session, so an interrupted run can never look finished.
"""
from __future__ import annotations

import json
import os
import platform

_RANK = {"passed": 0, "skipped": 1, "xfailed": 1, "xpassed": 2, "failed": 3}


class Recorder:
    def __init__(self, path: str):
        self.path = path
        self.collected: list[str] = []
        self.deselected: list[str] = []
        self.tests: dict[str, dict] = {}

    def pytest_deselected(self, items):
        self.deselected += [i.nodeid for i in items]

    def pytest_collection_finish(self, session):
        self.collected = [i.nodeid for i in session.items]

    def pytest_runtest_logreport(self, report):
        t = self.tests.setdefault(report.nodeid, {"id": report.nodeid, "outcome": "passed", "seconds": 0.0, "phases": []})
        t["seconds"] = round(t["seconds"] + report.duration, 4)
        t["phases"].append(report.when)
        outcome = report.outcome
        if hasattr(report, "wasxfail"):
            outcome = "xfailed" if report.skipped else "xpassed"
        if _RANK[outcome] > _RANK[t["outcome"]]:
            t["outcome"] = outcome
        if report.skipped and isinstance(report.longrepr, tuple):
            t["reason"] = str(report.longrepr[2])[:300]

    def pytest_sessionfinish(self, session, exitstatus):
        env = os.environ.get
        data = {
            "suite": env("CI_SUITE", ""), "group": int(env("CI_GROUP", "0")), "groups": int(env("CI_GROUPS", "0")),
            "commit": env("CI_COMMIT", ""), "python": platform.python_version(),
            "collect_only": bool(session.config.option.collectonly),
            "collected": self.collected, "deselected": self.deselected,
            # A test that did not reach its teardown did not finish.
            "tests": [{k: v for k, v in t.items() if k != "phases"} | {"finished": t["phases"][-1] == "teardown"}
                      for t in self.tests.values()],
            "exit_status": int(exitstatus), "complete": True,
        }
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)


def pytest_configure(config):
    path = os.environ.get("CI_REPORT_FILE")
    if path:
        config.pluginmanager.register(Recorder(path), "silvix-ci-report")
