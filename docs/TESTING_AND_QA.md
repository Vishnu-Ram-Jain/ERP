# Testing and QA

How Silvix is tested, what the results were when this was last checked, and how to test safely without touching anyone's
data. Commands are in [LOCAL_DEVELOPMENT_SETUP.md §6](LOCAL_DEVELOPMENT_SETUP.md#6-tests).

## 1. Current results

| Suite | Result | Where it was run |
|---|---|---|
| Backend, published branch (`d949667`) | **544 passed, 1 skipped** | Clean clone of `feature/purchase-settlement-manual-qa` |
| Backend, owner's working tree | 560 passed, 2 skipped | Includes the local-only dataset test (§7) |
| Frontend unit tests | **118 passed** | `npm test` |
| Frontend type-check + build | passed | `npm run build` |
| `alembic check` on a fresh database | no differences between the models and the migrations | — |
| **Purchase Improvements Phase 2** (`feature/purchase-improvements-2`, 2026-12-09, uncommitted at the time) | Backend **669 passed, 1 skipped**; frontend **157 passed**; type-check + build pass; `alembic check` clean at head `f6d2b8e4a7c1`; migration reconciliation **34/34 checks passed**; manual UI check of the four list screens on a scratch database | macOS, scratch databases only (§5, §6) |
| **Phase 3** (`feature/phase3-improvements`, 2026-12-09, uncommitted at the time) | After the release review and the final MC Type decision: backend **733 passed, 1 skipped**; frontend **183 passed**; type-check + build pass; one Alembic head `b8d4f0e2c6a3`, `alembic check` clean; migrations upgraded, downgraded and re-upgraded on a fresh database and on a read-only copy of the owner's database (row hashes of every table, purchase totals, payments, ledger sums and Tag Numbers unchanged; integrity and foreign-key checks clean); manual UI check on a scratch database | macOS, scratch databases only |
| **Inventory Improvements** (`feature/inventory-improvements`, 2026-12-09, uncommitted at the time) | Baseline verified first (733 passed, 1 skipped; 183; build pass). After ERP-DEV-031–033: backend **765 passed, 1 skipped** (new `test_inventory_edit.py`, 32 tests; two tests rewritten for the superseded read-only rule); frontend **191 passed** (`assetEdit.test.ts`, `amendNotices.test.ts`); type-check + build pass; no migration (head `b8d4f0e2c6a3`). Manual UI check on a scratch copy of the owner's database: dashboard without Estimation; Weight Details and Multi-tag order; Edit from the list, recalculation, Change History; over-limit Gross Wt refused; only the edited asset and the audit log changed | — |
| **Dealer Transactions** (`feature/dealer-transactions`, 2026-12-09, uncommitted at the time) | Baseline (Phase 3) 733 passed, 1 skipped; 183. After ERP-DEV-034: backend **753 passed, 1 skipped** (new `test_dealer_transactions.py`, 20 tests); frontend **187 passed** (`settlementRules.test.ts`); type-check + build pass; `alembic check` clean; single head `c9e5a1f3d7b2`. Migration on a scratch copy of the owner's database: upgrade, downgrade, re-upgrade; all 33 existing tables byte-identical after each step; dealer balances unchanged; `integrity_check` ok; no FK violations. Manual UI check on that copy: add (Oldest First, conversion, split payment, metal by purity), view, edit (version 2), cancel; ledger post / reversal / replacement / reversal; balance restored | — |
| **Integration branch after PRs #3–#6** (`5b7671b`, 2026-12-09) | Backend **785 passed, 1 skipped** (both feature suites kept); frontend **195 passed**; type-check + build pass; single head `c9e5a1f3d7b2`; `alembic check` clean on a fresh database. Owner's database migrated to this head: reconciliation passed (33 existing tables identical, dealer balances unchanged); the seed added only the 4 new permissions and a second run on a copy changed nothing | — |
| **Sales Stage 2** (`feature/inventory-cost-sale-price`, 2026-12-11, merged as PR #10) | Baseline 785 passed, 1 skipped; 195. After Stage 2: backend **799 passed, 1 skipped** (new `test_inventory_costing.py` 13 tests, `test_inventory_cost_migration.py` 1; 6 existing tests updated to the approved Sale Rate / read-only Purchase Piece Price behaviour, 19 Piece tagging payloads given a Sale Piece Price); frontend **201 passed** (`purchaseValue.test.ts`, `assetEdit.test.ts` extended); type-check + build pass; single head `d2f7b4a9c1e6`; `alembic check` clean. Migration on a scratch copy of the owner's database: 14 pieces allocated, 5,280.00 in total, 0 Not Available, 12 Piece Rates carried over as Sale Rates; purchases, lines, ledger, dealer balances, Tag Numbers and Piece Rates unchanged. Manual UI check on a fresh scratch database: tagging preview 1,135.32 / 756.88 (owner example), Sale Rate saved as Total Amount, Piece line refused without a Sale Piece Price then tagged at 500 (Purchase Value 350), Gross Wt edit 4 → 3 g recalculated 756.88 → 567.66 with a history entry, an employee with only `inventory:read` sees no Purchase Value (list, details, history) | — |
| **Sales Stage 3** (`feature/sales-core`, 2026-12-11, merged as PR #11) | Baseline (Stage 2) 799 passed, 1 skipped; 201. After Stage 3: backend **830 passed, 1 skipped** (new `test_sales.py` 30 tests, `test_sales_migration.py` 1; `test_list_filters_and_paging.py` updated: `status=sold` is now valid); frontend **209 passed** (new `saleRules.test.ts` 8); type-check + build pass; single head `e3b9d5a7c2f4`; `alembic check` clean; Final Amount checked for every paisa up to the cap on three subtotals, both supplies. Migration on a scratch copy of the owner's database: 7 new tables empty, every existing row identical (old columns compared), 14 pieces still `in_stock`; the copy's Tax Master has exactly one CGST / SGST "Sale" and one IGST "Sale_Others" row, and Silver has the Receipt HSN 711311. Manual check on that copy (API and browser): calculated coin 156.84/g × 10 g = 1,568.40, bill 2 % discount 37.37, GST 27.47 + 27.47, total 1,885.97, exchange 602.88, due 783.09 (browser preview identical to the server); Final Amount 400 inter-state, IGST 11.65; dealer bill moved the dealer balance by the 312.00 due; cancel after delivery with refund (balance back to 0, pieces sellable again, asset history Sold / Returned to stock), cancel keeping 100.00 as dealer credit; A4 and A5 print with CANCELLED mark; print settings saved (version 1) | — |
| **Sales Stage 3, owner feedback** (2026-12-12, decisions A–G and small fixes, merged as PR #11) | Before: 830 passed, 1 skipped; 209. After: backend **841 passed, 1 skipped** (new `test_piece_charges.py` 7 tests, `test_sales.py` 3 (excess paid out, due date, customer financials), `test_inventory_cost_migration.py` 1; `test_sales_migration.py` extended; inventory and dashboard tests updated as on Stage 2; the weight-piece edit refusal no longer says "bought at a Piece Rate"); frontend **217 passed** (`pieceCharges.test.ts`, `assetCompare.test.ts`, due-date rules in `saleRules.test.ts`, `assetEdit.test.ts` updated); type-check + build pass; single head `e3b9d5a7c2f4`; `alembic check` clean. Scratch copy of the owner's database rebuilt and migrated to head: 14 pieces got Sale MC Type / Sale Wastage copied; purchases, lines, dealers and the dealer ledger identical to the copy; existing pieces' purchase MC / wastage unchanged. API check: excess 6,351.00 paid out by UPI (no credit), refused without a mode; due date refused when missing and before the bill date, saved 11-01-2027; cancel refused until the payout is confirmed paid back, then recorded; customer financials 2 bills / 721.00 / Txn −6,251.00 → after cancel 1 / 412.00 / 100.00, Debit 312.00. Browser check: tagging (10 g → Total P.MC 20.00, Purchase Value 1,620.00, Rate/g 160.00), asset Purchase vs Sale, Add Sale (no Item Type, excess choice, Due Date default), bill view Due Date, A4 portrait invoice with Due Date | — |
| **Integration branch after PRs #8–#11** (`e60353d` = merged `d712362`, 2026-12-12) | Backend **858 passed, 1 skipped** (5 min 13 s; new `test_purchase_purity_costing.py`, `test_sales_purity_correction.py`); frontend **221 passed** (10 s); type-check + build pass (19 s); single head `b5d7f9a1c3e6`; `alembic check` clean; upgrade / downgrade / upgrade reconciled on a scratch copy of the owner's database |
| **Owner's manual test of the settlement rules** | **Pending** | Checklist: [PURCHASE_MODULE.md §12](PURCHASE_MODULE.md#12-manual-testing-checklist) |

The skipped backend test is `test_inventory_void_concurrency.py::test_postgres_cancel_refuses_when_a_lock_skipping_void_commits_mid_cancel`,
which needs PostgreSQL (§4). Any other skip or failure is new and must be investigated.

## 2. Backend tests (`backend/tests/`)

- **Framework:** pytest + pytest-asyncio (`pytest.ini`: `asyncio_mode = auto`, session-scoped event loop). There are no
  separate unit and integration folders. Most tests are **API-level integration tests** that call the real FastAPI app
  through `httpx` (fixture `client`) and sign in as the seeded admin (fixture `admin_token`). A few call service functions
  directly.
- **Isolation (`conftest.py`):** before the app is imported, `DATABASE_URL` is pointed at a **new temporary SQLite file**, and
  `STORAGE_DIR` at a temporary folder. The schema is created and the seed run once per session. The run **aborts** if the
  resolved database is `backend/silvix.db`. Your development database and uploads are never touched.
- **Helpers:** `_idem.py` (a fresh `Idempotency-Key` per tagging call), `_nontag.py` (valid Non-Tag Entry references),
  `_required.py` (mandatory master fields), `_pg_target.py` (PostgreSQL safety gate).
- **Coverage map:** which test file covers which rule is listed per rule in [BUSINESS_RULES.md](BUSINESS_RULES.md), and for
  purchases in [PURCHASE_MODULE.md §11](PURCHASE_MODULE.md#11-tests).
- **Concurrency tests** (`test_purchase_concurrency.py`, `test_inventory_void_concurrency.py`, the race tests in
  `test_duplicate_invoice.py`, `test_gm_weight_limit.py`, `test_daily_base_rate.py`) run real parallel requests. Some include a
  "control" test that removes the lock to prove the race is real. A control test is **expected** to show the anomaly.

## 3. Frontend tests (`frontend/tests/`)

Node's built-in runner. `npm test` compiles `tests/` with `tests/tsconfig.json` into `.test-build/` and runs the listed files:
`purchaseRules`, `money`, `failedDialog`, `failedDialogContent`, `tagOperations`, `tagQuantity`, `tagWeight`,
`nonTagValidation`, `assetDisplay`, `dealerBalance`, `xlsxExport` (the `.xlsx` writer: unzips the workbook and checks its XML),
`listState` (remembered list state, filter parameters, date ranges), and for Phase 3 `rateHistory`, `customerMobile`, `typeAhead`, `tagRows` (Sale MC, per-piece classification, Multi-tag) and `dashboard` (periods, trend Estimate). They test the **pure rule modules** (no browser, no React rendering apart from
`failedDialogContent`). A new test file must be added to the `test` script in `frontend/package.json`, or it will not run.

When a backend rule is mirrored in the frontend (e.g. `purchaseRules.ts`), test both sides with the same example numbers.

## 4. Optional PostgreSQL run

The code supports PostgreSQL, and a few tests need its row locks. The run **destroys every table** in the target database, so
it is protected by three environment variables (`backend/tests/_pg_target.py`):

| Variable | Meaning |
|---|---|
| `TEST_POSTGRES_URL` | `postgresql+asyncpg://…` of a **dedicated, throw-away** database |
| `TEST_POSTGRES_CONFIRM_WIPE` | Must equal that database's name (explicit consent to wipe it) |
| `TEST_POSTGRES_ALLOWED_HOSTS` | Comma-separated hosts allowed besides the loopback |

Never point it at a database that holds anything you want to keep. No PostgreSQL run is recorded for the current branch.

## 5. Migration testing

For a new migration ([DATABASE_AND_MIGRATIONS.md §8](DATABASE_AND_MIGRATIONS.md#8-safe-migration-practice)):
1. `alembic heads`: exactly one head.
2. On a **new scratch file** (set `DATABASE_URL` for the command only): `upgrade head` → `check` → `downgrade -1` →
   `upgrade head`.
3. On a **copy** of your own development database (never the original): `upgrade head` and confirm the existing rows are
   unchanged, especially historical purchases.
4. Run the full backend suite.
5. A **data** migration also needs a reconciliation on a populated scratch copy (before/after snapshots of row counts,
   totals, ledger sums per dealer, payments and every copied reference; upgrade → downgrade → upgrade again; `PRAGMA
   integrity_check` and `foreign_key_check`). `backend/tests/test_receipt_migration.py` runs `f6d2b8e4a7c1` up, down and up
   on its own temporary file inside the suite.

**Reconciliation of 2026-12-09 (`e5c1a7d3f9b2` Round Off sign, `f6d2b8e4a7c1` Receipt No).** Run on a copy of a scratch QA
database plus synthetic rows covering: settlement-rule and historical purchases, three financial years, posting order
different from id order, a purchase with no dealer, Short Codes with fewer than three letters or none, a number already in
the new format, cancelled and draft purchases, Round Off of both signs, inventory rows (one typed with spaces and lower
case, one unrelated), tagging requests, change history and ledger entries including a reversal. 34 checks passed: totals,
payments, lines and ledger values unchanged; balances per dealer unchanged; every copy of a number updated; numbers unique
and deterministic; downgrade restores everything exactly; integrity and foreign keys clean. The synthetic rows only
exercise the migrations. Before the owner's database is migrated, the same script runs on a **copy** of it (with the
owner's approval) and its report is reviewed.

## 6. Manual QA

- Manual testing is done in the browser against **your own** development database. For anything risky (migrations,
  cancellations of many records, scripts), test against a **copy**: stop the backend, copy `backend/silvix.db` to a scratch
  file, and start a second backend with `DATABASE_URL` pointing at the copy on another port. Then run the frontend with
  `$env:SILVIX_API="http://127.0.0.1:<port>"`.
- The current manual checklist is [PURCHASE_MODULE.md §12](PURCHASE_MODULE.md#12-manual-testing-checklist).
- **Historical data cannot be reproduced on a fresh database.** Historical purchases (`calc_version NULL`), historical drafts,
  legacy lines, withdrawn adjust types and the old QA anomalies exist only in the owner's database. Those checklist items
  can only be run by the owner. Do not try to fabricate such rows with SQL to "test" them. Ask the owner, and record who ran
  what.
- **Reporting results:** state exactly what was run, on which database (fresh / copy / own), the record ids, the expected
  and actual values, and screenshots where useful. A manual test counts as **Manually verified** only when the owner
  confirms it.

## 7. QA scripts and reports in the repository (historical)

| Path | What it is | Status |
|---|---|---|
| `docs/QA-REPORT-2026-09-30.md`, `docs/UAT-REPORT-2026-10-04.md` | Earlier QA/UAT reports | Historical records |
| `backend/qa/scenarios.py`, `backend/qa/uat.py` | Black-box API scenario runners (2026-09/10) against an isolated server (default `:8001`, `qa/qa.db`) | Historical; predate the piece, ledger and settlement rules |
| `backend/qa/db_audit.py` | Read-only integrity audit of a SQLite file | Historical; still uses the old 0.050 g tagging tolerance (GM-012 is now zero tolerance) |
| `backend/qa/reports/SILVIX_*_REPORT*.md` | Comprehensive QA report (2026-11-30) and Sprint 1 report | Historical. They cite evidence files under `backend/qa/reports/evidence/`, which are **not published** (local only, by owner decision), so those links do not resolve in a clone |
| `backend/qa/reports/harness/` | Live API campaign (`live_api_campaign.py`), isolated campaign, credential/redaction helper; see its `README.md` | Usable with care: the live campaign **creates records that are never cleaned up** in the target database. Run it only against a copy. Its README still says sanitized logs are committed; since 2026-12-05 the whole evidence folder is git-ignored |

**Local-only, never published** (owner decision): `backend/qa/dataset/` (the draft test-dataset script, written before the
settlement rules; not yet reviewed or run), `backend/tests/test_dataset_script.py` (its tests) and
`backend/qa/reports/evidence/`. A fresh clone does not have them, and the published suite does not need them.

## 8. When a test fails

1. Re-run the single test: `.\.venv\Scripts\python.exe -m pytest -q tests/<file>.py::<test>`.
2. Check the environment first: `SEED_ADMIN_PASSWORD` override (login errors), a second backend holding a lock, Node
   version.
3. Read the test's docstring. Most tests state the rule and the decision they protect.
4. If the code is wrong: fix it on your branch and add or adjust a test that would have caught it.
   If the **test** encodes an owner decision that seems wrong: **do not change the expectation**. Report it to the owner
   with the evidence ([DECISION_LOG.md](DECISION_LOG.md)).
5. Never skip, delete or weaken a test to make a run pass. Never report a run you did not execute. Report exact counts
   (passed / failed / skipped / errors).

## 9. Risk-based testing (owner instruction 2026-12-12)

The standing rule is [CLAUDE.md §12](../CLAUDE.md). Choose the tests by what changed, and reuse a passing result for
the same commit instead of running it again.

| Change | Tests to run |
|---|---|
| Documentation only | None |
| Localised code change (one function, one screen) | That test file or feature (`pytest tests/test_x.py`, `pytest -k name`) |
| Financial or inventory logic (pricing, settlement, ledgers, tagging, costing, sales) | Every test file of the affected modules |
| New migration, or a changed `down_revision` | `tests/test_*migration*.py`, `alembic heads` (one head), upgrade → downgrade → upgrade on a scratch copy |
| Integration checkpoint (before opening or merging a PR, after a merge that resolved code conflicts) | Full backend suite, `npm test`, `npm run build` |

`npm run build` already runs the TypeScript check (`tsc --noEmit`), so a separate type-check is not needed.
Do not restart the API or the frontend between checks unless the code they serve has changed.

## 10. Test suite audit — baseline 2026-12-12

Measured on the combined integration run (`e60353d`, identical to the merged `d712362`), one process on the owner's
Mac. No test was changed or removed; the recommendations below wait for the owner's approval.

**Baseline.** Backend: 858 passed, 1 skipped (PostgreSQL-only) from 615 test functions in 56 files; 5 min 19 s wall,
of which test bodies 255 s and fixture setup 53 s. Frontend: 221 tests in 10 s (4.9 s running, the rest is the
TypeScript compile); `npm run build` 19 s. The frontend needs no optimisation.

**Slowest backend tests** (call time): migration round trips 4.4–6.1 s each (`test_purchase_purity_migration`,
`test_sales_migration`, `test_receipt_migration`, `test_inventory_cost_migration` ×2, `test_customer_mobile` migration
3.8 s); `test_daily_base_rate::…separate_processes…` 4.4 s; `test_list_filters_and_paging::…beyond_2000` 2.8 s; the
`test_purchase_concurrency` races 2.3–2.4 s; `test_type_ahead` 2.3 s; the rest ≤ 1.3 s (median 0.25 s, 17 tests
over 1 s). By file: `test_sales.py` 14.8 s, `test_purchase_amendment_validation.py` 13.3 s,
`test_tagging_hardening.py` 12.7 s, `test_customer_mobile.py` 12.6 s, `test_purchase_settlement.py` 12.5 s.

**Expensive setup.**
- One SQLite file per session: schema `create_all` and seed run once (`conftest._prepare_db`). Tests share the
  database and keep apart by creating their own data; nothing is rolled back between tests.
- `admin_token` is function-scoped (1,148 uses in 51 files): every test logs in again, and each login runs one Argon2
  verify (measured 44.5 ms; time cost 3, 64 MiB). This is most of the 53 s of setup.
- The 7 migration tests each migrate a new scratch database from empty, through an Alembic subprocess: about 37 s
  in all. `test_customer_mobile`'s `scratch_db` setup takes 2.5 s.

**Duplication.**
- No two tests have identical bodies. Two pairs are at least 90 % similar, both in the same file, and each pair tests
  the opposite sides of one rule: the TDS pair in `test_purchase_tax_master_and_tds.py`, and the piece-rate / gm-rate
  pair in `test_purchase_transaction_type.py`. They could be parametrised, for little gain.
- The same names in different files test different things: `test_permissions` (Sales and Dealer Transactions) and
  `test_upgrade_downgrade_upgrade` (two different migrations).
- The frontend rule tests (`purchaseRules`, `saleRules`, `settlementRules`) repeat backend calculations **on
  purpose**. The frontend mirrors the backend and a rule is tested in both places (CLAUDE.md §5).

**Obsolete or superseded.** `test_inventory.py::test_create_inventory_computes_weights` still sends an H/M charge
on a direct entry and expects `hm_with_tax` 53.10. Decision G (2026-12-12) removed H/M from Non-Tag Entry, but only
on the screen: the API still accepts it. The owner must decide whether the backend should also ignore H/M on direct
entries (a business change) or keep this test as a check of the API's older behaviour. The other H/M tests already
check the new rule.

**Weak assertions.**
- 76 tests check only status codes. Most are refusal tests, where the status code is the contract.
- 4 tests accept several codes: `test_sales::test_sold_pieces_are_frozen`, `test_tagging_phase3::…over_the_pending…`
  and `…retry_with_the_same_key…`, and `test_uploads::test_path_traversal_is_impossible`. These could check one
  exact code and the field.
- The 15 tests that seem to have no `assert` all check through helper functions (`_assert_rejected` and others).

**Fixtures and dependencies.** No unused fixtures. The development dependencies are only `pytest` and
`pytest-asyncio`. 38 of the 56 files import helpers from other test files (for example
`test_purchase_transaction_type`), which ties the files to each other.

**Missing critical coverage.**
1. Downgrade cleanup: the reconciliation found that downgrading `e3b9d5a7c2f4` / `d2f7b4a9c1e6` leaves the
   `sale:edit` and `sale:view_cost` permission rows behind. Schema and data are unaffected, and no test covers it.
2. The PostgreSQL row-lock test is skipped everywhere until a dedicated PostgreSQL test database is configured.
3. Migration tests check one revision at a time. Upgrading the owner's current revision to the head is checked only
   by the manual reconciliation on a scratch copy.

**Recommendations, for approval, in order of gain over risk.** None of them removes coverage.
1. Make the admin token session-scoped: tokens last 60 minutes, and no test changes the admin's login. Expected
   saving about 40 s (about 13 %).
2. Migrate one template database per session for the migration tests, and copy it for each test. About 20 s.
3. Make the 4 several-codes assertions check one exact code and the field.
4. Owner decision on the H/M direct-entry test (above).
5. Move shared helpers into `tests/_*.py` modules, in a separate PR with no change in behaviour.
6. Before any parallel run: give each worker its own database file and seed. `pytest-xdist` is not added now.

Expected result of 1–2: about 5 min 20 s → about 4 min 20 s.
