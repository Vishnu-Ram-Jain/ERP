# CLAUDE.md — Silvix ERP

Standing instructions for every Claude Code session in this repository. Keep this file short: permanent instructions,
safeguards and approval gates only. Business detail lives in `docs/` (map in §9).

## 1. Start of every session (mandatory)

1. Read this file, then [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) §1 (where the code is) and §4–§5 (pending work,
   open decisions). Read the rest of it only when the task concerns status, releases or the backlog.
2. Read **only** the documents your task needs (§9). Do not load the accounting history for a screen tweak.
3. Check the Git state: `git status`, `git branch -a`, `git log --oneline -15`.
4. Read the actual source code and tests of that area. **The code is the source of truth**. Documentation can be out of
   date; if it disagrees with the code, say so and do not silently pick one.
5. Work out what is already implemented and what is pending before proposing anything. Never redo finished work.
6. Do not assume any earlier conversation is available. Everything a session needs must be in the repository.
7. Before changing a business calculation, an accounting rule, a permission or the database schema, get the owner's approval
   (§6).
8. Work on a feature branch and open a pull request. Never push directly to `master` or to the integration branch.
9. Do not re-read a file you have already read in the session unless it changed.
10. **Token efficiency** (owner 2026-12-17): keep context and reports concise, reuse earlier findings and results, and
    avoid repeated repository investigation and unnecessary work, never at the cost of functionality, security or data
    integrity.

## 2. Project in one paragraph

Silvix is a custom ERP for a single-branch **silver jewellery shop** (branch "Manikonda", code `M`), replacing the shop's old
ERP ("Zinger"). It is used by the shop Admin and employees only; there is no customer or dealer login. Money is INR, weights
are grams. Built: auth and RBAC, employees, customers, dealers, product master data, daily silver rates, dealer purchases
with settlement rules and a dealer ledger, receipt-based tagging, audited inventory editing, Dealer Transactions, Sales
(bills, invoices, edit, cancellation, collections, exchange, customer ledger) and a dashboard. Purchase Return and the Dealer Details
Transactions tab (dealer ledger history) were released to the integration branch on 2026-12-17 (PR #27). Old Silver Process, Melting and Shop Metal Stock (ERP-DEV-087) were released to the integration branch on 2026-12-17. Reporting and Expenses Phase 1 was released on 2026-12-19; Reporting Phase 2 (ERP-DEV-089–091) on 2026-12-21 (PR #32). Tag Printing (PR #33, 2026-12-21) is in the code but not released to the shop. Product Orders (ERP-DEV-093), payment receipts and dealer vouchers were released on 2026-12-22 (PR #36; master PR #37). Coupon Code (ERP-DEV-094) was merged into the integration branch (PR #35, `a7b0121`) and the integration branch into `master` (PR #41, `7ccbdc1`). Coupon Code and ERP-DEV-095 (screen enhancements, Non-Tag Entry Purchase Value, Repair orders, Tray Number, migration `c4e7a1d9b2f6`) were released to production on 2026-12-22 (PR #44; master PR #45); New and Repair orders share one advance process; GST on an advance is charged only on the final bill (ERP-DEV-096, decided 2026-12-25). WhatsApp invoice sending (ERP-DEV-097) and Savings Scheme ([SAVINGS_SCHEME](docs/SAVINGS_SCHEME.md)) were released on 2026-12-24 (release PR #53, `master` `95316f5`); WhatsApp sending stays off until configured and authorised. Business analytics Phase 1 (Business Trends tab, [ANALYTICS_MODULE](docs/ANALYTICS_MODULE.md), ERP-DEV-098) was merged into `master` on 2026-12-27 (PR #85, `d038480`), and Phase 2 (purchases, stock, customers, silver rate) the same day (PR #88, `1bb2bb2`); Phase 3 (profit, PR #91) and Phase 4 (Forecast & Suggestions, PR #94) on 2026-12-28 and the source alignment (dashboard figures read from report outputs, PR #97) on 2026-12-29; all of it is in the integration branch since 2026-12-29; not yet released to the shop. Instances and branches ([INSTANCES_AND_BRANCHES](docs/INSTANCES_AND_BRANCHES.md), ERP-DEV-099) were merged into the integration branch on 2026-12-29 (PR #95, `f67688a`); not released. A new ERP starts without product master data. Every paged table sorts on the server (ARCHITECTURE §6). Not built yet: the other "Coming soon" screens. Current status: [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md);
overview: [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md).

## 3. Stack and layout

| Layer | Technology (versions pinned in `backend/requirements.txt`, `frontend/package.json`) |
|---|---|
| Backend | Python 3.12, FastAPI, async SQLAlchemy 2.0, Alembic, Pydantic v2, JWT (PyJWT) + Argon2 |
| Database | PostgreSQL 17 (`asyncpg`), the same version everywhere (`backend/app/core/postgres.py`). An old `backend/silvix.db` (SQLite) is moved with [DATABASE_AND_MIGRATIONS §9](docs/DATABASE_AND_MIGRATIONS.md) |
| Frontend | React 18 + TypeScript + Vite 6 + Ant Design 5 + TanStack Query 5 + axios |
| Tests | pytest + pytest-asyncio (`backend/tests`), Node's built-in test runner (`frontend/tests`) |

```
backend/app/core/        config, database, security (JWT), exceptions (error envelope), uploads
backend/app/common/      money rounding, row locking, list-query engine, reference validation, UTC type
backend/app/auth|rbac|audit/   login/refresh/me, roles+permissions, audit log
backend/app/modules/<m>/ models.py · schemas.py · service.py · router.py  (purchases also: pricing.py, lifecycle.py)
backend/alembic/versions/      migrations (integration branch: e2b7f4c9a1d6, login safety, PR #95, after
                               a3c9e5d1b7f4, transfers and cash, after
                               d7f3b1a9c5e8, branches, after
                               c1a7e4f9b2d6, instance and numbers, after f5b8d2a6c3e1, one HSN list, PR #86, after
                               e4a7c1d9f2b8, GST final enhancements, PR #80, after c8d2f5a1e7b4, GST Phase 2, PRs #72-#74 and #79, after a9e4c2f7d5b1,
                               d3f8b1c6a4e2, b7d2f4a9c6e1 and f1a6d3c8e5b7, GST Phase 1B, PRs #69-#71, after d6e3b9f2a5c1,
                               e9b5c2d7f4a6 and c7f2a9e4d1b8, GST Phase 1A, PR #68; none released;
                               master: b8e4d1f6a3c7, Savings Scheme, PR #50: after
                               e5a2c8f1d7b3, WhatsApp, 2026-12-22, head of the integration
                               branch since PR #48, `4b251dd`; after c4e7a1d9b2f6, Repair orders and Tray Number, the head
                               of master, which follows the merge b3f9d1e7c5a2 joining
                               Product Orders a8d3f6c1e9b5 and Coupon Code d4b8f1c6a3e9; the owner's
                               database: e2b7f4c9a1d6, migrated 2026-12-29)
frontend/src/core/       API client (JWT refresh), auth context, money helpers
frontend/src/features/<m>/     pages + api.ts (TanStack Query hooks) + pure rule modules (unit-tested)
```

Architecture details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Database: [docs/DATABASE_AND_MIGRATIONS.md](docs/DATABASE_AND_MIGRATIONS.md).

## 4. Branches

- `master`: the released code. Since 2026-12-12 (owner) it receives **release PRs from the integration branch only**
  (first: PR #16, `6f2665f`, same code as the integration branch). Never push to it directly or base work on it.
- `feature/purchase-settlement-manual-qa`: the **shared development (integration) branch**. It holds the full project and the
  Purchase settlement implementation (`d949667`). Branch from it and target pull requests at it.
- Feature branches: `feature/<topic>`, `fix/<topic>`, `docs/<topic>`, `chore/<topic>`. **Branch by functional scope**
  (owner 2026-12-12): a new branch only for a major module, a substantial feature, broad infrastructure or a hotfix;
  small related changes, fixes, tests and docs go on the active branch they belong to, as separate logical commits.
  One PR per coherent feature or batch. Migrations are coordinated so there is one head.
- **Runtime isolation (ERP-DEV-079)**: a branch is not runtime isolation. Never let changes reload into an application
  using the shop database. While the owner's app runs, develop schema / financial changes in one feature worktree; dev
  and QA servers use scratch databases and their own ports (check both first); stopping the owner's app needs approval;
  code and database revision are released together ([DEVELOPMENT_WORKFLOW.md §9](docs/DEVELOPMENT_WORKFLOW.md)).

Workflow details: [docs/DEVELOPMENT_WORKFLOW.md](docs/DEVELOPMENT_WORKFLOW.md).

## 5. Critical financial safeguards (detail: [docs/BUSINESS_RULES.md](docs/BUSINESS_RULES.md), quick reference §13)

- **Money**: always `Decimal`, 2 dp, **ROUND_HALF_UP**, rounded where it is produced (`app/common/money.py`,
  `frontend/src/core/money.ts`). Never float. Weights of new purchases: 3 dp ROUND_HALF_UP. Never move a rounding point.
- **History is frozen.** Historical purchases (`calc_version` NULL) keep their calculation and never enter the dealer
  ledger; saved bills keep their saved prices and rates. Never recalculate or migrate historical records.
- **Ledgers are append-only** (dealer and customer). Changes are reversals plus new entries. Credit (+) = the shop owes;
  Debit (−) = the other party owes.
- **Nothing business-related is deleted**: soft delete; posted purchases are amended or cancelled; purchase lines keep their
  ids; Tag Numbers, Purchase ID, purchase line and Dealer of a piece never change.
- **Integrity controls stay**: row locks (`lock_row`, order purchase → sale bill → product order → chit → disbursement → branch → dealer → GST month → credit record → number series), `Idempotency-Key` on
  tagging, sales and settlements, atomic rollback, audit (`record_audit`, `purchase_change_logs`).
- **Cost and markup** are sent only to holders of `sale:view_cost`, never printed on an invoice.
- **Backend is authoritative.** Frontend rule modules mirror it; a rule change is made in both, with tests in both.
- GST (ERP-DEV-080): build only the phase the owner has authorised ([docs/GST_MODULE.md](docs/GST_MODULE.md) §2); no other GST treatment.

## 6. Never do without explicit owner approval

- Change a business calculation, rounding rule, tax rule, settlement mapping, ledger sign or accounting behaviour.
- Add, change or drop a migration, or change the schema. Migrations must be additive and reversible.
- Reset, recreate, clean, reseed or run destructive commands against any developer's database, including `backend/silvix.db` and the ERPs' PostgreSQL databases.
- Change `SECRET_KEY` or any secret, or edit someone's `.env`.
- Restore a backup over the database of an ERP, or move one from SQLite to PostgreSQL or back.
- Commit, push, open or merge a pull request (unless the task explicitly asks for it), force-push, or rewrite shared history.
- Change permissions or what a role can do.
- Publish QA evidence, datasets or anything under `backend/qa/reports/evidence/` or `backend/qa/dataset/`.

## 7. Never, under any circumstances

- Commit `.env`, credentials, passwords, tokens, private keys, `*.db` files, database backups (`backups/`), uploads
  (`backend/storage/`) or customer/dealer/business data. Never print secrets in output, reports or commits.
- Use real or production data in automated tests. Tests run on throw-away PostgreSQL databases of their own
  and refuse the address of an ERP (`backend/tests/_pg_target.py`).
- Use `git add -A` / `git add .` / `git commit -a`. Stage files by explicit path and review `git diff --cached`.
- Force-push, or delete or overwrite a remote branch.
- Reset the database of an ERP or its SQLite original (`backend/silvix.db`), delete its records for testing, replace it with synthetic data or run
  destructive scripts against it (ERP-DEV-083). Keep every backup in `backend/backups/`. Reset only scratch databases whose
  isolation is verified.

## 8. How to handle a feature request

1. Restate the requirement. Read the related docs, code and tests (§9).
2. Report what already exists, the gaps, and any conflict with the rules or with an earlier owner decision
   ([docs/DECISION_LOG.md](docs/DECISION_LOG.md)). If a field mapping or formula is ambiguous, stop and show the evidence.
   Never guess.
3. Propose a plan: the files, the formulas with a worked example, the migration (if any), and the tests. Wait for approval.
4. Implement on a feature branch. Update the backend and the frontend mirror together.
5. Run the tests by risk (§12), then a manual check on a **scratch copy** of the database, never the developer's main one.
6. Update the docs (`PROJECT_STATUS.md`, `DECISION_LOG.md`, the module doc) in the same pull request.
7. Report exact test counts. Never claim a test or a manual check passed unless it was actually run.

## 9. Which documents to read (selective loading)

| Task | Read |
|---|---|
| Any task | this file; PROJECT_STATUS §1, §4–§5 |
| Purchase form, calculation, amendment | [PURCHASE_MODULE](docs/PURCHASE_MODULE.md), [BUSINESS_RULES](docs/BUSINESS_RULES.md) §3–§7, §12 |
| Dealer ledger, Dealer Transactions, settlement | [DEALER_LEDGER_AND_ACCOUNTING](docs/DEALER_LEDGER_AND_ACCOUNTING.md), BUSINESS_RULES §8 |
| Inventory, tagging, costing | BUSINESS_RULES §9 (+ PURCHASE_MODULE §9 for purity correction) |
| Sales, invoices, exchange, customer ledger | [SALES_MODULE](docs/SALES_MODULE.md) |
| Old silver melting / retagging, Shop Metal Stock | [OLD_SILVER_PROCESS](docs/OLD_SILVER_PROCESS.md) |
| Expenses, reports, Profit & Loss | [REPORTING_AND_EXPENSES](docs/REPORTING_AND_EXPENSES.md) |
| Product Orders (advances, order tagging, delivery) | [PRODUCT_ORDERS](docs/PRODUCT_ORDERS.md), SALES_MODULE |
| Savings Scheme (chits, closure, Chit on bills / orders, scheme reports) | [SAVINGS_SCHEME](docs/SAVINGS_SCHEME.md), SALES_MODULE §7.3 |
| GST (phases, decisions, Zinger dependencies) | [GST_MODULE](docs/GST_MODULE.md) |
| Tag Printing | [tag-printing/CURRENT_STATUS](docs/tag-printing/CURRENT_STATUS.md) |
| Coupon Code | [COUPON_MODULE](docs/COUPON_MODULE.md) |
| Instances, branches, numbering, transfers between branches | [INSTANCES_AND_BRANCHES](docs/INSTANCES_AND_BRANCHES.md) |
| Login, second step, sessions, start checks of a server | [LOGIN_SAFETY](docs/LOGIN_SAFETY.md) |
| Server, backup, recovery, updates, load test | [SERVER](docs/SERVER.md) |
| WhatsApp invoice sending | [WHATSAPP_MODULE](docs/WHATSAPP_MODULE.md), [WHATSAPP_SETUP](docs/WHATSAPP_SETUP.md) |
| Business analytics dashboard (Trends, Forecast & Suggestions) | [ANALYTICS_MODULE](docs/ANALYTICS_MODULE.md), [REPORTING_AND_EXPENSES](docs/REPORTING_AND_EXPENSES.md) §3 |
| Rates, purity | BUSINESS_RULES §10 |
| Permissions, validation, auth | BUSINESS_RULES §11, [ARCHITECTURE](docs/ARCHITECTURE.md) |
| Migration or schema | [DATABASE_AND_MIGRATIONS](docs/DATABASE_AND_MIGRATIONS.md) |
| Tests, QA, scratch databases | [TESTING_AND_QA](docs/TESTING_AND_QA.md) |
| Git, PRs, CI, runtime isolation | [DEVELOPMENT_WORKFLOW](docs/DEVELOPMENT_WORKFLOW.md) |
| Release, backup, updating the shop application | DEVELOPMENT_WORKFLOW §10 (each step needs its own approval) |
| Fresh setup | [LOCAL_DEVELOPMENT_SETUP](docs/LOCAL_DEVELOPMENT_SETUP.md) |
| Why a rule is what it is, superseded rules | [DECISION_LOG](docs/DECISION_LOG.md) (search it; do not read it whole) |
| Minor UI change (no rule) | the screen's code and its `frontend/tests`; no business documents |
| Documentation-only change | the documents concerned; no code exploration |

Historical records, not specs: `docs/history/`, `docs/QA-REPORT-*.md`, `docs/UAT-REPORT-*.md`, `backend/qa/reports/`.
The owner's original field specifications: `requirements/*.md`.

## 10. Commands (Windows PowerShell; run from the folder shown)

```powershell
# backend/
.\.venv\Scripts\python.exe -m pytest -q                      # full backend suite (once before: python -m tools.database setup-tests)
.\.venv\Scripts\python.exe -m alembic heads                  # must print exactly one head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload  # API on http://127.0.0.1:8000 (docs at /docs)
# frontend/
npm test             # unit tests
npm run build        # type-check (tsc --noEmit) + production build
npm run dev          # http://127.0.0.1:5173 (proxies /api to :8000)
```

The backend tests sign in as `admin` / `admin123`. If your `.env` sets another `SEED_ADMIN_PASSWORD`, run them with
`$env:SEED_ADMIN_PASSWORD="admin123"` (an environment variable overrides `.env`). Full setup is in
[docs/LOCAL_DEVELOPMENT_SETUP.md](docs/LOCAL_DEVELOPMENT_SETUP.md).

## 11. Code conventions

- Business logic lives in `service.py` / `lifecycle.py` / `pricing.py`, not in routers or React components.
- Refusals raise the typed errors in `app/core/exceptions.py`: 422 `validation_error`, 409 `conflict`, 403
  `permission_denied`, 404 `not_found`, 503 `database_busy`. The body is always `{code, message, details}`.
- Every write that checks a quantity or balance first takes the row lock (`app/common/locking.lock_row`). The lock order is
  purchase → sale bill → product order → chit → disbursement → branch → dealer.
- New or changed foreign-key ids are validated (`app/common/references.py`), giving a field-specific 422.
- Important writes call `record_audit` (`app/audit/service.py`). Purchase amendments also write `purchase_change_logs`.
- Line endings are mixed in this repo. Preserve each file's existing endings; check with `git ls-files --eol <file>`.
- Tests: add a backend test for every rule, plus a frontend test when the form mirrors it.
- **Continuous maintenance** (owner 2026-12-13): check for an existing component, hook or helper before writing one;
  avoid duplicate implementations; remove obsolete code your change leaves behind; consolidate only logic that is truly
  equivalent (same precision, rounding, transaction and error behaviour); add no dependency without approval; check the
  queries and requests a change adds (no N+1, no redundant requests, no stale balances); keep docs short and
  authoritative. Do this inside the current branch. A broad audit only at milestones or when measurements show a need.

## 12. Testing efficiency (owner instruction 2026-12-12)

Test by risk, and never run the same suite twice on the same code.

- **Reuse results.** A suite that passed on a commit is not rerun on that same commit. Quote the earlier result with
  its commit id.
- **Localised change** (one function, one screen): run the tests of that file or feature (`pytest tests/test_x.py`,
  or `pytest -k name`).
- **Financial or inventory change** (pricing, settlement, ledgers, tagging, costing, sales): run every test file of the
  affected modules.
- **Migration added, or its `down_revision` changed**: run the migration tests (`tests/test_*migration*.py`) and
  `alembic heads` (exactly one head). Also run upgrade → downgrade → upgrade on a scratch copy of the database.
- **Full regression** (whole backend suite, `npm test`, `npm run build`) runs before a code pull request is merged, after a
  merge that resolved conflicts in code, and for every release. **CI runs it** ("CI gate" must be green). From the day
  branch protection is on (owner 2026-12-25; PROJECT_STATUS §1 says whether it is), do not repeat it locally except for
  financial calculations, migrations, security or permissions, locks and transactions, changes across several modules,
  or when CI is not available. Until then, run it locally before a PR is opened, as before.
- **Documentation-only changes** need no application tests.
- **Servers.** Do not restart or rebuild the API or frontend between checks unless the code they serve changed.
- **CI** (GitHub Actions, [DEVELOPMENT_WORKFLOW.md §8](docs/DEVELOPMENT_WORKFLOW.md)) is the release-level regression:
  a green run on a commit is that commit's full result; do not repeat it locally.
- **Low-risk test maintenance** may be done without asking each time: removing confirmed exact duplicates or unused
  helpers, parametrising repetitive tests, consolidating identical scenarios at the same layer, cheaper setup, shared
  helpers, exact assertions. Removing unique or critical coverage, test-architecture changes, new dependencies and
  parallel test runs need the owner's approval. The protected coverage list is in
  [TESTING_AND_QA.md §9](docs/TESTING_AND_QA.md); that coverage is always kept. Never delete a failing test, weaken
  isolation, or replace an integration test with mocks for speed. Add no dependency without approval.
- **Reports are concise**: what changed, exact test counts with the commit, CI result, what was not verified.
