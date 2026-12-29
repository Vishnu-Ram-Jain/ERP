# Development Workflow

How work is done on Silvix, by people and by Claude Code sessions. The short version is in [CLAUDE.md](../CLAUDE.md).

## 1. The ten steps

| # | Step | Details |
|---|---|---|
| 1 | Read `CLAUDE.md` | Standing rules |
| 2 | Read [PROJECT_STATUS.md](PROJECT_STATUS.md) | What is done, pending and awaiting approval |
| 3 | Read the module docs | e.g. [PURCHASE_MODULE.md](PURCHASE_MODULE.md), [BUSINESS_RULES.md](BUSINESS_RULES.md), [DECISION_LOG.md](DECISION_LOG.md) |
| 4 | Inspect Git | `git status`, `git branch -a`, `git log --oneline -15`, `git fetch` |
| 5 | Inspect the code and tests | The code is the source of truth; report any doc/code disagreement |
| 6 | Separate implemented from pending | Never redo finished work; never assume a pending item is done |
| 7 | Do not rely on old conversations | Everything needed must be in the repository. If it is not, ask the owner, then write it down |
| 8 | Get approval | The owner approves any change to calculations, accounting, tax, rounding, ledger, permissions or schema **before** implementation (plan with worked example first) |
| 9 | Work on a branch | One coherent feature or batch of related changes per branch (§2), from the latest integration branch |
| 10 | Open a pull request | Into the integration branch, with tests, docs and an exact report; the owner merges |

## 2. Branches (2026-12-12)

| Branch | Role |
|---|---|
| `master` | The released code (owner decision 2026-12-12). Updated only by a **release PR from the integration branch** with green CI (first: PR #16, `6f2665f`). Never push to it directly or base work on it |
| `feature/purchase-settlement-manual-qa` | **The integration branch.** The whole project plus the purchase settlement work (`d949667`). Base all work on it and target all pull requests at it |

There is **no** `main` or `develop` branch. Do not create one without the owner's agreement.

**Published history:** the GitHub history was rewritten **before** the first publication so that it contains no QA evidence
files. It is therefore not identical to the owner's older local `master`. Commits on GitHub are the reference. Never
force-push, and never rewrite published history.

### Naming

- `feature/<topic>`: new functionality (e.g. `feature/dealer-transaction-screen`)
- `fix/<topic>`: a bug fix
- `docs/<topic>`: documentation only
- `chore/<topic>`: tooling, dependencies, test infrastructure

### When to create a branch (owner instruction 2026-12-12)

Branches follow functional scope, not tracking IDs. This supersedes the earlier "one concern per branch" rule.

- **A new branch** is for a major business module, a substantial independent feature, significant architectural
  refactoring, broad technical infrastructure, work that genuinely needs isolation, or an urgent hotfix.
- **No new branch** for a minor UI or wording change, a field default, a column order, a minor validation, a related
  bug fix, a test change, a documentation update or a separate ERP-DEV ID. Put it on the active branch it belongs to.
  Several small independent improvements requested together go on one general improvements branch.
- Before creating a branch, check whether an active branch can take the work safely. Never put work on an unrelated
  or already approved release branch just to save a branch.
- A migration does not by itself need its own branch (see §7 for coordination).
- Start each branch from the latest integration branch and keep it short-lived.

### Worktrees

Use a separate Git worktree when two pieces of work really run in parallel, or for runtime isolation (§9). After a merge, list the merged
branches and unused worktrees and propose their cleanup. Deleting any branch, local or remote, needs the owner's
approval.

### Life of a change

```mermaid
flowchart LR
    I[integration branch<br/>feature/purchase-settlement-manual-qa] -->|git switch -c| F[feature/topic]
    F -->|commits, tests, docs| P[Pull request into integration]
    P -->|owner review + manual test| M{Owner merges?}
    M -->|yes| I
    M -->|changes requested| F
```

Keep your branch current with `git fetch` and `git merge origin/feature/purchase-settlement-manual-qa` (a merge, not a
rebase of anything already pushed).

## 3. Commits

- **Stage by explicit path.** Never `git add -A`, `git add .` or `git commit -a`. Some local-only folders are not
  git-ignored ([LOCAL_DEVELOPMENT_SETUP.md §7](LOCAL_DEVELOPMENT_SETUP.md#7-things-that-must-stay-local)).
- Review `git diff --cached --stat` and `git diff --cached` before every commit.
- One logical change per commit. Within a branch, separate commits tell the requirements apart (for example one per
  ERP-DEV item). Messages follow the existing style: `feat(purchases): …`, `fix(inventory): …`,
  `docs: …`, `test(qa): …`, `chore(db): …`.
- **Line endings are mixed** in this repository (some files CRLF, some LF). Keep each file's existing endings. Check with
  `git ls-files --eol <file>`, and run `git diff --check` before committing.
- Claude Code sessions commit, push or open pull requests **only when the task explicitly asks for it**.

## 4. Pull requests

Prefer one pull request per coherent feature or batch of related improvements: tests and documentation travel with
the code they belong to. Avoid long stacks of dependent pull requests and parallel branches that change the same
shared files. Keep each one reviewable, and never combine unrelated major modules in one pull request.

Each pull request should contain:
- what changed and why, with the owner decision it implements (link [DECISION_LOG.md](DECISION_LOG.md));
- formulas with a worked example for any calculation change;
- migrations (if any), with upgrade/downgrade tested ([DATABASE_AND_MIGRATIONS.md](DATABASE_AND_MIGRATIONS.md));
- exact test results: backend passed/failed/skipped, frontend tests, `npm run build`;
- what was **not** tested, and the manual checks still needed by the owner;
- updated docs: `PROJECT_STATUS.md`, `DECISION_LOG.md`, the module doc.

Only the owner merges. Never merge your own pull request without the owner's explicit approval.

## 5. What always needs the owner's approval

See [CLAUDE.md §6–§7](../CLAUDE.md#6-never-do-without-explicit-owner-approval). In particular: calculations, rounding, tax,
settlement mapping, ledger and accounting; schema and migrations; permissions; resetting or modifying anyone's database;
secrets; publishing anything under `backend/qa/reports/evidence/` or `backend/qa/dataset/`; force-push and history rewrites.

## 6. Security rules

- Never commit `.env`, credentials, secrets, tokens or private keys.
- Never commit a database file or a backup.
- Never commit customer/dealer/business data.
- Never upload local QA evidence unless explicitly approved.
- Never reset the owner's existing development database without explicit approval.
- Never change `SECRET_KEY` or other secrets.
- Never force-push.
- Never rewrite shared branch history without explicit approval.
- Never run destructive database commands without explicit owner approval.
- Never use production data in automated tests.
- Use isolated test databases for integration and concurrency tests.

## 7. Two developers

- Each developer has their own clone, `.env`, `SECRET_KEY`, admin password and database. Nothing is shared except
  the repository.
- Coordinate before touching the same area. Purchase calculation files (`purchases/service.py`, `lifecycle.py`,
  `pricing.py`, `purchaseRules.ts`, `PurchaseFormPage.tsx`) and migrations conflict easily.
- **Migrations.** Before adding one: read the Alembic graph (`alembic heads`, `alembic history`), check the active
  branches for competing migrations, and combine related schema changes in one migration where they belong together.
  Keep one open pull request with a new migration at a time where possible. When two branches each added one, the
  second either re-points its `down_revision` (only if that migration has never been applied to a database that must be
  kept) or adds an empty merge revision, so the integration branch always has exactly one head. Never rewrite a
  migration that has been applied to a kept database. Backup, rehearsal and reconciliation before migrating the
  owner's database are unchanged ([DATABASE_AND_MIGRATIONS.md](DATABASE_AND_MIGRATIONS.md)).
- Record every owner decision you receive in `DECISION_LOG.md`, so the other developer and future sessions see it.

## 8. Continuous integration (GitHub Actions)

`.github/workflows/ci.yml` runs on every pull request into `master`, `feature/**` or `fix/**` (the integration branch
included) and on every push to the integration branch. A pull request is tested as it would be **after** its merge.

| Job | What it does |
|---|---|
| Scope and documents | Documents only, or code? No private file (database, `.env`, backup, upload) tracked; links between documents work; a PR into `master` comes from the integration branch |
| Migrations and test list | One Alembic head; upgrade and `alembic check` on an empty database; every migration from Savings Scheme on, down and up; the list of every test the gate expects |
| Backend group 1–8 | The whole backend suite, divided by measured duration; each group has its own PostgreSQL 17.12 server |
| Frontend tests and build | `npm test` (every `*.test.ts(x)` is found automatically), type-check and build |
| Server rehearsal | `server.yml`: the whole life of a server with two ERPs ([SERVER.md §6](SERVER.md)). Only when a file changed that a server or its database is made of (`backend/ci/scope.py`), and for **every release** |
| **CI gate** | **The one required check** (`backend/ci/gate.py`) |

**The gate fails closed.** It passes only when every job succeeded, every report is there, complete and made for this
commit, and every test on the expected list ran exactly once and passed. Where the server rehearsal is needed, it must have succeeded and
handed in a report, for this commit, of every step of its script; a missing answer whether it is needed is a failure. It fails on a failed, cancelled or skipped job,
a missing or incomplete report, a test that is absent, run twice, deselected, or skipped without being in
`backend/ci/expected_skips.json`, and on a test removed or renamed without an entry in `backend/ci/removed_tests.txt`
(owner approval). Its summary page lists the problems, the counts and the slowest tests.

- **A new test file needs no registration.** It is found and given to a group.
- **Documents only** (`docs/**.md`, `requirements/**.md`, `CLAUDE.md` and the README files, and nothing else): only the
  first job and the gate run. Anything else, or any doubt, is code.
- **Retries** apply to downloading packages and the browser only, never to tests.
- **Superseded runs:** a newer push to the same PR cancels the older run. Pushes to the integration branch run to the end.
- **Safety:** read-only repository access, test values only, no secrets. It never deploys, migrates a real database or
  merges anything.
- **Using CI results.** A green run on a commit is its full regression result: quote it instead of repeating it. A
  failing run is fixed at its cause; tests are never weakened and checks never disabled to make it pass.
- **Balance.** When one group takes much longer, copy the `timings.json` of a recent run's `timings` artifact to
  `backend/ci/timings.json`. It only changes the division, never which tests run.

### 8.1 Branch protection (owner decision 2026-12-25)

`master` and the integration branch are to be protected with the two rule files in `.github/rulesets/`: changes only
through a pull request, "CI gate" must be green, no force push, no deletion, and nobody on the bypass list, administrators
included. On the integration branch the PR must also be up to date with it. On `master` that last rule is off on purpose:
`master` holds release merge commits that the integration branch does not have, so it would block every release. The gate
tests the merged result there and accepts only the integration branch as source.

Only the repository's administrator (Vishnu) can switch it on. **Both can be switched on now**: GitHub takes the workflow
of a pull request from its merge result, so a release PR reports "CI gate" although `master` does not hold it yet. The
check names of the earlier workflow must **not** be required, not even for a while: "Backend tests and
migrations" and "Tag printing on PostgreSQL" no longer exist, and every release would wait for them for ever.

1. GitHub → repository → **Settings → Rules → Rulesets → New ruleset → Import a ruleset**.
2. Choose `.github/rulesets/integration.json`, check that enforcement is **Active** and the bypass list is empty, **Create**.
3. The same with `.github/rulesets/master.json`.
4. Check it: a draft PR with a failing test must show "Merging is blocked"; a direct push must be refused.

GitHub does not know the owner's approval: pull requests are opened from the owner's own account, and GitHub does not let
an author approve their own. **The owner's explicit approval of every merge, release and live migration stays a rule of
this project** (§4, CLAUDE.md §6). *Optional, needs the owner's decision:* a GitHub environment with the owner as
required reviewer would hold a release PR until the owner presses Approve on GitHub.

**Emergency bypass**: only with the owner's explicit approval. The administrator sets the ruleset to *Disabled*, makes the
one change and sets it to *Active* again; the reason, the commit and both times go into DECISION_LOG the same day, and
the full CI runs on the result.

## 9. Runtime isolation (ERP-DEV-079, owner 2026-12-12)

On 2026-12-12 the owner's running backend (`uvicorn --reload` in the main checkout) reloaded uncommitted model changes
while the shop database was still on the previous schema. A branch alone does not isolate a running application.

- Never let development changes reload into an application connected to a database with records to keep.
- While the owner's application must keep running, develop schema or financial-rule changes in an **isolated working
  directory**: one feature worktree per coherent feature (e.g. `.worktrees/<feature>`), reused for all of that feature's
  requirements, never one per requirement. Small changes that cannot affect the running application may stay in the main
  checkout.
- If isolation is not needed and the running application has to be stopped instead, ask the owner before stopping it.
- Development and QA servers use **scratch databases** only (`DATABASE_URL` with the name of a scratch database), on
  their own ports (`.claude/launch.json`: `silvix-api-qa` on 8001 with `silvix_qa_scratch`, `silvix-frontend-qa` on 5174). Before starting one, check the
  database name and that the ports are free; never start one without `DATABASE_URL` naming a scratch database.
- Application code and the database revision move together at release: stop the application, back up, migrate, update
  the checkout, restart, smoke test.

**The owner's application** (main checkout, integration branch, shop database), restarted after a release with:

```bash
cd backend && .venv/bin/python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
cd frontend && PATH=$HOME/.local/bin:$PATH npx vite --force
```

(API on http://127.0.0.1:8000, app on http://127.0.0.1:5173, which proxies `/api` to 8000; settings from `backend/.env`.)

## 10. Release (owner decision 2026-12-25)

**Merged is not deployed.** A release has two states, recorded apart in PROJECT_STATUS §1: *merged to `master`* and *in
production* (the shop computer runs it). Every step marked ✋ needs the owner's own approval; one never implies the next.

1. **Prepare.** The feature PRs already carry their documents and their PROJECT_STATUS entries, so there is no separate
   plan document and no plan PR. Open the PR integration → `master` with the template
   `.github/PULL_REQUEST_TEMPLATE/release.md`; its text is the release plan.
2. **Full regression.** "CI gate" green on that PR. It is always run for a release and never replaced by an earlier result.
3. ✋ **Merge** with a merge commit.
4. ✋ **Tag** the merge commit: `git tag -a release-YYYY-MM-DD -m "<title>; database revision <revision>"`, then push that one
   tag. Titles, commits and revisions only: the repository is public.
5. ✋ **Update the shop application.** In the main checkout, `backend/`, with the application stopped:

   ```bash
   .venv/bin/python -m tools.release_check ready
   .venv/bin/python -m tools.release_check backup --label <title>
   ```

   `ready`: clean checkout, one migration head, whether a migration is needed. `backup`: a new write-protected copy in
   `backend/backups/` (database, uploaded files, settings), restored into a scratch database and compared table by table to prove that it works.
   Then `git merge --ff-only <released commit>`, and `pip` / `npm` installs only if the plan names them.
6. ✋ **Migrate**, only if the plan names a migration, after a rehearsal on a scratch copy
   ([DATABASE_AND_MIGRATIONS.md](DATABASE_AND_MIGRATIONS.md)): `alembic upgrade head`.
7. **Check**, before anyone uses the application; restart it (§9) between the two commands:

   ```bash
   .venv/bin/python -m tools.release_check reconcile --backup backups/<file>.dump
   .venv/bin/python -m tools.release_check smoke --web http://127.0.0.1:5173
   ```

   `reconcile`: every row of every table is unchanged; only new audit rows are accepted. After a migration the earlier
   columns are compared and new tables and columns are listed; a migration that changes rows on purpose is reported as a
   problem unless the plan names its tables (`--corrected taxes hsn_codes`); each changed row must then be exactly what the
   migration wrote to the audit log. `smoke`: the application answers and no data address opens
   without signing in; it only reads. Then open the screens the plan names, without saving.
8. **Record** at once, in one documents-only PR into the integration branch: production commit, tag, revision, date, results.
   Never leave it for the next feature. It needs no second PR into `master`: the integration branch holds the current
   status, and `master` receives it with the next release.

**If something is wrong**: stop. The tool never migrates, restores, overwrites or deletes a database. Going back to the
earlier code needs ✋; restoring a backup over the shop database needs ✋ of its own (CLAUDE.md §6).

**Evidence** (backup, counts and checksums) stays in `backend/backups/` on the shop computer. It is never published.
