# CLAUDE.md — Silvix ERP

Standing instructions for every Claude Code session in this repository. Keep this file short.
Detailed explanations are in `docs/`, linked below.

## 1. Start of every session (mandatory)

1. Read this file, then [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md).
2. Read the documentation of the area you will touch (map in §9). Purchase work requires
   [docs/PURCHASE_MODULE.md](docs/PURCHASE_MODULE.md), [docs/BUSINESS_RULES.md](docs/BUSINESS_RULES.md) and
   [docs/DEALER_LEDGER_AND_ACCOUNTING.md](docs/DEALER_LEDGER_AND_ACCOUNTING.md).
3. Check the Git state: `git status`, `git branch -a`, `git log --oneline -15`.
4. Read the actual source code and tests of that area. **The code is the source of truth**. Documentation can be out of
   date; if it disagrees with the code, say so and do not silently pick one.
5. Work out what is already implemented and what is pending before proposing anything. Never redo finished work.
6. Do not assume any earlier conversation is available. Everything a session needs must be in the repository.
7. Before changing a business calculation, an accounting rule, a permission or the database schema, get the owner's approval
   (§6).
8. Work on a feature branch and open a pull request. Never push directly to `master` or to the integration branch.

## 2. Project in one paragraph

Silvix is a custom ERP for a single-branch **silver jewellery shop** (branch "Manikonda", code `M`), replacing the shop's old
ERP ("Zinger"). It is used by the shop Admin and employees only; there is no customer or dealer login. Money is INR, weights
are grams. Built so far: auth and RBAC, employees, customers, dealers (suppliers), product master data, daily silver rates,
**dealer purchases** (draft → posted → amended/cancelled, with settlement rules and a dealer ledger), **receipt-based
inventory tagging** (Tag and Multi-tag), a read-only **dashboard summary**, audited **inventory
editing** (ERP-DEV-033) and **Dealer Transactions** (settling dealer balances, ERP-DEV-034). Merged 2026-12-12: inventory Purchase Value
and selling price (Sales Stage 2) and **Sales core** (Stage 3: bills, invoice printing, cancellation, customer ledger). Sold Items,
Pending Payments, Collect Payment and dealer sale settlement (Stages 4–5) merged 2026-12-12 (PR #15) and released to `master` (PR #16).
Sales enhancements ERP-DEV-065–076 released 2026-12-12 (PR #19, release PR #20).
Purchase Return, Old Silver Process and many other screens are not built yet.
Details: [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md).

## 3. Stack and layout

| Layer | Technology (versions pinned in `backend/requirements.txt`, `frontend/package.json`) |
|---|---|
| Backend | Python 3.12, FastAPI, async SQLAlchemy 2.0, Alembic, Pydantic v2, JWT (PyJWT) + Argon2 |
| Database | SQLite (`backend/silvix.db`, local, git-ignored). PostgreSQL is supported by the code (`asyncpg`) but not deployed |
| Frontend | React 18 + TypeScript + Vite 6 + Ant Design 5 + TanStack Query 5 + axios |
| Tests | pytest + pytest-asyncio (`backend/tests`), Node's built-in test runner (`frontend/tests`) |

```
backend/app/core/        config, database, security (JWT), exceptions (error envelope), uploads
backend/app/common/      money rounding, row locking, list-query engine, reference validation, UTC type
backend/app/auth|rbac|audit/   login/refresh/me, roles+permissions, audit log
backend/app/modules/<m>/ models.py · schemas.py · service.py · router.py  (purchases also: pricing.py, lifecycle.py)
backend/alembic/versions/      migrations (single head: d8e2f4a6b1c3, sales enhancements; owner's database migrated 2026-12-12)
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

## 5. Business-critical rules (summary; details in docs/BUSINESS_RULES.md)

- **Money**: always `Decimal`, 2 dp, **ROUND_HALF_UP**, rounded where it is produced (`app/common/money.py`,
  `frontend/src/core/money.ts`). Never use float for money.
- **Weights of new purchases**: 3 dp **ROUND_HALF_UP** (`purchases/pricing.round_weight`). Historical purchases keep their
  original half-even rounding.
- **Two purchase calculations coexist.** `purchases.calc_version = 2` means the settlement rules (every purchase saved since
  2026-12-04). `NULL` means historical: it keeps its original calculation and **never enters the dealer ledger**. Never
  recalculate or migrate historical purchases.
- **Txn Adjust Type decides the settlement** (Pure Wt / Pure Wt With Mc(Value) / Pure Wt With Charges As Wt / Bill Value /
  Bill Value With Tax). Tax is purchase-level only, applied once. Piece Value is not a charge. TDS comes only out of money.
  Formulas are in [docs/PURCHASE_MODULE.md](docs/PURCHASE_MODULE.md).
- **Dealer ledger**: append-only. `balance = dealer opening balance (master fields) + Σ ledger entries`. Credit (+) = the shop
  owes the dealer; Debit (−) = the dealer owes the shop. Only Credit purchases under the settlement rules post entries; Cash
  and Carry posts none. See [docs/DEALER_LEDGER_AND_ACCOUNTING.md](docs/DEALER_LEDGER_AND_ACCOUNTING.md).
- **Dealer Transactions (ERP-DEV-034)**: settle the opening balance and posted Credit purchases (Pay settles Cr, Receive
  settles Dr; partial or full; never an advance); conversion rate default = the day's 99.9 rate on a pure gram, stored;
  money and metal rows must equal what changes hands; **no TDS at settlement**; own ledger entries (`dealer_txn`), edit =
  reversal + new version, cancel = reversal, both with a reason. A settled purchase cannot be cancelled, change dealer or
  Business Model, or be amended below what is settled; a settled opening balance cannot shrink below it or change side.
- **Purchase rules of 2026-12-09 (Phase 2)**: Round Off is entered ≥ 0 and **deducted**; Credit purchases have no Payment
  Mode (saved blank); every gm line needs Rate/Grm > 0 and all gm lines share one rate; Receipt No = `Y` + FY + 3 letters of
  the dealer's Short Code + one shop-wide counter per FY (`purchases/receipts.py`). The approved data migrations
  `e5c1a7d3f9b2` (Round Off sign) and `f6d2b8e4a7c1` (renumbering, old number kept in `original_receipt_no`, historical
  receipts included) are the only exceptions to "never migrate historical purchases".
- **Purity correction (2026-12-12)**: a tagged line's Purity can be changed in an amendment; the purchase keeps
  calculating from `billed_purity` (figures and dealer balance never move); only in-stock pieces take the new purity;
  Tag Numbers unchanged ([docs/PURCHASE_MODULE.md](docs/PURCHASE_MODULE.md) §9.1).
- **Lifecycle**: draft → posted → cancelled (terminal). Posted purchases are never deleted; they are amended (with a reason,
  field-audited) or cancelled. Purchase lines are never deleted and recreated (ids are stable; tagged inventory points at
  them).
- **Inventory**: assets in stock are edited only through the audited edit (ERP-DEV-033: `inventory:update`, reason
  required; Tag Number, Purchase ID, purchase line and Dealer never change; an edit never touches the purchase or the
  ledger). Tagged qty ≤ purchased qty, and tagged gross weight ≤ purchased gross weight
  (zero tolerance). Tagging needs an `Idempotency-Key`. A piece on the wrong purchase is voided (with a reason) and tagged again.
  Phase 3 (2026-12-09): each piece has a Purchase MC and a **Sale MC** (required > 0 when tagged or entered directly; stored with an internal `net_sale_mc`) and its **own Category / Subcategory / Section** (default: the purchase line's; the line is not
  changed; the Tag Number follows the piece's Subcategory). Multi-tag (gm and Piece lines) is one tagging request.
  Sales Stage 2 (2026-12-11): each piece stores a **Purchase Value** (its share of the line's Sub Total, by weight, in
  tagging order, exact to the paisa; recalculated only while `in_stock`; NULL = Not Available) and a selling price
  (`sale_price`: Sale Rate on weight pieces, 0 = priced at sale; Sale Piece Price > 0 on Piece lines). Purchase Value
  is sent only to holders of `sale:view_cost` (`inventory/costing.py`).
  Piece charges (2026-12-12): a tagged weight piece's Purchase MC / MC Type / Wastage come from its purchase line
  (read-only; a flat line value is shared by weight); the sale side has its own Sale MC Type, Sale Wastage and Sale
  Wst Type; H/M is no longer entered (`inventory/charges.py`).
- **Sales (Stage 3, 2026-12-11)**: details in [docs/SALES_MODULE.md](docs/SALES_MODULE.md). Only `in_stock` pieces with an HSN
  are sold (`in_stock → sold`); a saved bill is changed only by a bill edit (2026-12-12, `sale:edit`: take items off, re-set
  the discount, Due Date, Remark; `sales/edit.py`) or cancelled (even after delivery: same pieces back unchanged,
  ledger reversed, money all refunded or all kept as credit). Sale Value = fixed price, or metal (with wastage) + Sale MC only.
  One discount mode; a Final Amount ends the bill exactly (GST worked back). GST from the Tax Master ("Sale" / "Sale_Others").
  Customer ledger `customer_ledger_entries` (+ Cr / − Dr); dealer bills post `source_type 'sale'` to the dealer ledger.
  Cost and markup only for `sale:view_cost`, never on the invoice. 2026-12-12: an exchange excess is credited or paid
  out (Cash / UPI / Bank Transfer; confirmed paid back on cancel); an amount due needs a Due Date (default bill + 30);
  customer financials are calculated live; the invoice is portrait. Stage 5: a Receive Dealer Transaction settles
  dealer bills; `sales.dealer_settled` is backend-maintained; a settled bill cannot be cancelled or edited below it.
  Enhancements (ERP-DEV-065–076, 2026-12-12): a Sale-Rate-0 piece is priced on **purity points** (purity + purchase
  wastage % + Sale Wastage %; /gm, /pcs Sale Wastage stays weight); every bill names an **Employee**; a Bill % / Final
  Amount discount is **shared over the lines** (`discount_type 'bill'`); Edit Bill can **add items** (today's rate, own
  `silver_rate` per line); an **own-product exchange** puts the shop's sold piece back in stock with its Tag Number
  (`old_silver_items.status 'restocked'`, source line `exchanged`); a Dealer Transaction row may carry its **own Silver
  Rate**; Credit Days and Credit Date must agree on Credit purchases; auto Sale Wastage for Silver Articles at tagging.
- **Customers**: mobile numbers are unique among non-deleted customers, compared in a normalised 10-digit form
  (`customers/mobile.py`, migration `a7c3e9d1b5f2`). Address is optional; Pincode is required.
- **Wording**: the purchase number is shown to users as **Purchase ID** (column `receipt_no` and the API are unchanged).
- **Backend is authoritative.** Frontend rule modules (e.g. `purchaseRules.ts`) mirror the backend for display and early
  warnings. A rule change must be made in both places, with tests in both.
- **Soft delete everywhere.** Business rows are never hard-deleted.

## 6. Never do without explicit owner approval

- Change a business calculation, rounding rule, tax rule, settlement mapping, ledger sign or accounting behaviour.
- Add, change or drop a migration, or change the schema. Migrations must be additive and reversible.
- Reset, recreate, clean, reseed or run destructive commands against any developer's database, including `backend/silvix.db`.
- Change `SECRET_KEY` or any secret, or edit someone's `.env`.
- Commit, push, open or merge a pull request (unless the task explicitly asks for it), force-push, or rewrite shared history.
- Change permissions or what a role can do.
- Publish QA evidence, datasets or anything under `backend/qa/reports/evidence/` or `backend/qa/dataset/`.

## 7. Never, under any circumstances

- Commit `.env`, credentials, passwords, tokens, private keys, `*.db` files, database backups (`backups/`), uploads
  (`backend/storage/`) or customer/dealer/business data. Never print secrets in output, reports or commits.
- Use real or production data in automated tests. Tests run on a throw-away SQLite file (`backend/tests/conftest.py` refuses to
  run against `backend/silvix.db`); the optional PostgreSQL tests require a dedicated database they are allowed to wipe.
- Use `git add -A` / `git add .` / `git commit -a`. Stage files by explicit path and review `git diff --cached`.
- Force-push, or delete or overwrite a remote branch.

## 8. How to handle a feature request

1. Restate the requirement. Read the related docs, code and tests.
2. Report what already exists, the gaps, and any conflict with the rules above or with an earlier owner decision
   ([docs/DECISION_LOG.md](docs/DECISION_LOG.md)). If a field mapping or formula is ambiguous, stop and show the evidence.
   Never guess.
3. Propose a plan: the files, the formulas with a worked example, the migration (if any), and the tests. Wait for approval.
4. Implement on a feature branch. Update the backend and the frontend mirror together.
5. Run the automated tests (§10), then a manual check on a **scratch copy** of the database, never the developer's main one.
6. Update the docs (`PROJECT_STATUS.md`, `DECISION_LOG.md`, the module doc) in the same pull request.
7. Report exact test counts. Never claim a test or a manual check passed unless it was actually run.

## 9. Documentation map

| File | Read it for |
|---|---|
| [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) | What is implemented, tested, pending; what needs approval |
| [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md) | Business, users, processes, modules, scope |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Backend/frontend structure, request flow, auth, errors, conventions |
| [docs/DATABASE_AND_MIGRATIONS.md](docs/DATABASE_AND_MIGRATIONS.md) | Tables, relationships, Alembic chain, safe migration practice |
| [docs/BUSINESS_RULES.md](docs/BUSINESS_RULES.md) | Every owner-confirmed rule, its code location and its tests |
| [docs/PURCHASE_MODULE.md](docs/PURCHASE_MODULE.md) | Purchase form, formulas, Txn Adjust Types with worked examples |
| [docs/DEALER_LEDGER_AND_ACCOUNTING.md](docs/DEALER_LEDGER_AND_ACCOUNTING.md) | Ledger design, signs, posting/reversal examples |
| [docs/SALES_MODULE.md](docs/SALES_MODULE.md) | Sales bills, pricing, discounts, GST, exchange, ledgers, cancellation, printing |
| [docs/DECISION_LOG.md](docs/DECISION_LOG.md) | Chronological owner decisions and their status |
| [docs/DEVELOPMENT_WORKFLOW.md](docs/DEVELOPMENT_WORKFLOW.md) | Branches, approvals, PRs, commit hygiene |
| [docs/LOCAL_DEVELOPMENT_SETUP.md](docs/LOCAL_DEVELOPMENT_SETUP.md) | Fresh-clone setup, run, test, build |
| [docs/TESTING_AND_QA.md](docs/TESTING_AND_QA.md) | Test structure, scratch databases, manual QA, exclusions |
| `docs/history/`, `docs/QA-REPORT-*.md`, `docs/UAT-REPORT-*.md`, `backend/qa/reports/` | Historical records; not current specs |
| `requirements/*.md` | The owner's original field specifications (Customer, Dealer, Employee, Purchase) |

## 10. Commands (Windows PowerShell; run from the folder shown)

```powershell
# backend/
.\.venv\Scripts\python.exe -m pytest -q                      # full backend suite (~6–10 min)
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
  purchase → sale bill → branch → dealer.
- New or changed foreign-key ids are validated (`app/common/references.py`), giving a field-specific 422.
- Important writes call `record_audit` (`app/audit/service.py`). Purchase amendments also write `purchase_change_logs`.
- Line endings are mixed in this repo. Preserve each file's existing endings; check with `git ls-files --eol <file>`.
- Tests: add a backend test for every rule, plus a frontend test when the form mirrors it.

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
- **Full regression** (whole backend suite, `npm test`, `npm run build`) runs at the combined integration checkpoint,
  before a pull request is opened or merged, and after a merge that resolved conflicts in code.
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
