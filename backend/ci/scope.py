"""What does this change contain? Decides whether the tests must run, and checks the documents.

    python -m ci.scope            # in GitHub Actions: writes code=true|false and server=true|false to $GITHUB_OUTPUT

A change is "documents only" when **every** changed file matches the short allow-list below. Anything
else, and anything that cannot be determined, is code and gets the full regression. The server rehearsal is needed as well when a file a
server or its database is made of changes, for every release to ``master``, and when it cannot be determined.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent.parent
INTEGRATION_BRANCH = "feature/purchase-settlement-manual-qa"

# The only files that may skip the tests: Markdown in the two document folders, and these by name.
# No test and no part of the application reads any of them (checked by tests/test_ci_tools.py).
_DOCUMENT_FOLDERS = re.compile(r"(docs|requirements)/[^\x00-\x1f]+\.md")
_DOCUMENT_FILES = {"CLAUDE.md", "README.md", "backend/README.md", "frontend/README.md"}

# What a server is made of: its package, the programs and versions in its images, how the ERP starts, logs in, updates its database and
# is checked. The rest of the application is proved by the tests, and by the rehearsal before every release.
_SERVER = re.compile(
    r"(deploy|\.github|backend/(alembic|ci|tools|app/(core|auth|common)))/.*|backend/(alembic\.ini|requirements[^/]*\.txt|app/(main|seed)\.py)"
    r"|frontend/(package(-lock)?\.json|vite\.config\.[a-z]+|index\.html)")

# Never in the repository, which is public.
_PRIVATE = re.compile(
    r"(^|/)(\.env(?!\.example$)[^/]*|[^/]+\.(db|sqlite3?|pem|key|p12|pfx|dump|bak)|[^/]+\.db\.bak[^/]*)$"
    r"|(^|/)backups/|^backend/storage/|^backend/qa/reports/evidence/", re.I)

_PLAIN_FILE = ("100644", "000000")      # 000000: the side of an added or deleted file that is absent


def git(*args: str, root: Path = ROOT) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout


def is_document(path: str) -> bool:
    return ".." not in path.split("/") and (path in _DOCUMENT_FILES or bool(_DOCUMENT_FOLDERS.fullmatch(path)))


def changes(base: str, head: str = "HEAD", root: Path = ROOT) -> list[tuple[str, str, str]]:
    """``(path, old mode, new mode)`` of every changed file. A rename is a deletion and an addition."""
    parts = git("diff", "--raw", "--no-renames", "--no-abbrev", "-z", base, head, root=root).split("\0")
    out = []
    for meta, path in zip(parts[0::2], parts[1::2]):
        old, new = meta.lstrip(":").split()[:2]
        out.append((path, old, new))
    return out


def documents_only(changed: list[tuple[str, str, str]]) -> bool:
    """False for an empty list: nothing to go by means the full regression."""
    return bool(changed) and all(
        is_document(p) and old in _PLAIN_FILE and new in _PLAIN_FILE for p, old, new in changed)


def server_needed(changed: list[tuple[str, str, str]], env) -> bool:
    """Only for a code change. True for an empty list: nothing to go by."""
    if documents_only(changed):
        return False
    release = env.get("GITHUB_EVENT_NAME") == "pull_request" and env.get("GITHUB_BASE_REF") == "master"
    return release or not changed or any(_SERVER.fullmatch(p) for p, _, _ in changed)


def base_commit(env, root: Path = ROOT) -> str | None:
    """The commit to compare HEAD with, or None when it cannot be trusted."""
    event = env.get("GITHUB_EVENT_NAME")
    if event == "pull_request":
        # HEAD is GitHub's merge of the pull request; its first parent is the target branch.
        parents = git("rev-list", "--parents", "-n", "1", "HEAD", root=root).split()[1:]
        return parents[0] if len(parents) == 2 else None
    if event == "push":
        before = env.get("PUSH_BEFORE") or ""
        if not re.fullmatch(r"[0-9a-f]{40}", before) or set(before) == {"0"}:
            return None
        ok = subprocess.run(["git", "merge-base", "--is-ancestor", before, "HEAD"], cwd=root, capture_output=True)
        return before if ok.returncode == 0 else None
    return None


def private_files(root: Path = ROOT) -> list[str]:
    return [p for p in git("ls-files", "-z", root=root).split("\0") if p and _PRIVATE.search(p)]


_LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(<?([^)>\s]+)>?(?:\s+\"[^\"]*\")?\)")
_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)


def broken_links(paths: list[str], root: Path = ROOT) -> list[str]:
    """Links in these documents to repository files that do not exist."""
    out = []
    for path in paths:
        file = root / path
        if not file.is_file():
            continue
        for target in _LINK.findall(_CODE.sub("", file.read_text(encoding="utf-8"))):
            if re.match(r"[a-z][a-z0-9+.-]*:|#|/", target, re.I):
                continue
            if not (file.parent / unquote(target.split("#", 1)[0])).exists():
                out.append(f"{path}: {target}")
    return out


def main(env=os.environ) -> int:
    problems = []
    base = base_commit(env)
    changed = changes(base) if base else []
    code, server = not documents_only(changed), server_needed(changed, env)
    for path, _, _ in changed:
        print(path)
    print(f"compared with {base or 'nothing (cannot be determined)'}: "
          f"{'code, full regression' if code else 'documents only'}{', with the server rehearsal' if server else ''}")

    problems += [f"private file in the repository: {p}" for p in private_files()]
    documents = [p for p, _, _ in changed if p.endswith(".md")]
    problems += [f"broken link in {link}" for link in broken_links(documents)]
    if env.get("GITHUB_EVENT_NAME") == "pull_request" and env.get("GITHUB_BASE_REF") == "master" and (
            env.get("GITHUB_HEAD_REF") != INTEGRATION_BRANCH or env.get("PR_HEAD_REPO") != env.get("GITHUB_REPOSITORY")):
        problems.append("master receives release pull requests from the integration branch only")

    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"code={'true' if code else 'false'}\nserver={'true' if server else 'false'}\n")
    for p in problems:
        print(f"::error::{p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
