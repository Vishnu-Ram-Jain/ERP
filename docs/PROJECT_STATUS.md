# Project Status

**As of 2026-12-13**: sales enhancements ERP-DEV-065–076 released (PR #19, release PR #20), the owner's database migrated to `d8e2f4a6b1c3`, and the owner's manual acceptance passed in all scenarios (2026-12-13). Earlier: PRs #2–#15 merged into the integration branch `feature/purchase-settlement-manual-qa` (Sales Stages 4–5 PR #15 at `24a54b6`); released to `master` by PR #16 (`6f2665f`, same code); the owner's database migrated to the head `c3e7a9d5f1b4`. Update this file in every pull
request that changes the status of anything below.

Labels: **Implemented** (code + automated tests) · **Manually verified** (the owner tested it by hand and said so) ·
**Pending** (approved, not done) · **Future scope** (not designed or approved).

## 1. Where the code is

| Item | State |
|---|---|
| GitHub repository | Private repository on GitHub (access by invitation) |
| Integration branch | `feature/purchase-settlement-manual-qa`. 2026-12-12: PRs #8–#11 merged with merge commits, in order #8 Dealer Transaction purity default (`3a82cec`), #9 purity correction (`f478d50`), #10 inventory Purchase Value and selling price (`dfb66df`), #11 Sales core (`d712362`); code tested at `e60353d` (identical tree to `d712362`). Earlier: PRs #2–#7 merged 2026-12-08/09 |
| `master` | Released code: `6f2665f` (release PR #16), the same code as the integration branch `24a54b6` |
| Alembic head | **`d8e2f4a6b1c3`** (sales enhancements, follows `c3e7a9d5f1b4`; released 2026-12-12 (PR #19 into the integration branch, merge `2505b97`; release PR #20 into `master`, merge `c8a66e5`; CI green on both); the owner's database migrated to it the same day, backup `backend/backups/silvix-before-sales-enhancements-20261212-180105.db` (884,736 bytes, SHA-256 `f8ce3fb1c8ceda78a63e4ac02a8f4caaa63de24bb69d4e59f32d6d616b66f1cd`, integrity ok, restore-tested)) (single head; merge revisions `f1a3c5e7b9d2` and `b5d7f9a1c3e6` join `a4c8e2f6b9d1`, `d2f7b4a9c1e6` and `e3b9d5a7c2f4`) |
| Owner's `silvix.db` | At **`d8e2f4a6b1c3`** (sales enhancements; migrated 2026-12-12 on the owner's approval with the app stopped, after a verified backup `backups/silvix-before-sales-enhancements-20261212-180105.db` and a rehearsal on a copy; every existing row count and total unchanged, integrity and foreign keys clean, `alembic check` clean, no seed needed; read-only smoke test of the Sales, Inventory, Purchase, Dashboard and Dealer Transaction screens passed). Before that at **`c3e7a9d5f1b4`** (dealer sale settlement; migrated 2026-12-12 on the owner's approval with the app stopped, after a verified backup `backups/silvix-before-sales-completion-20261212-134400.db` (integrity ok, revision `b5d7f9a1c3e6`, restore-tested: identical to the live database in all 44 tables; SHA-256 `e681cfa5…6fccb9`) and a rehearsal on a copy. Reconciliation passed: all 43 existing tables identical apart from the two new columns (`sales.dealer_settled`, `dealer_transaction_allocations.sale_id`), no sales yet, 4 existing allocations keep `sale_id` NULL, dealer balance 5,675.00 Cr / 5.000 g Cr unchanged, 14 pieces and Tag Numbers unchanged, integrity and foreign keys clean, `alembic check` clean; no seed needed. Read-only smoke test of the eight Sales / Inventory / Dealer Transaction screens passed). Before that at **`b5d7f9a1c3e6`** (Purity correction, Purchase Value and selling price, Sales core; migrated 2026-12-12 on the owner's approval, after a verified backup `backups/silvix-before-sales-20261212-084800.db` (integrity ok, identical to the live database) and a rehearsal on a copy with identical results. Reconciliation passed: every existing row unchanged apart from the revision row; 7 new tables and the new columns added; the seed added only 7 permissions (36 → 43; `print_settings:manage`, `sale:cancel`, `sale:collect`, `sale:create`, `sale:edit`, `sale:read`, `sale:view_cost`), users unchanged; dealer balance unchanged; Purchase Value allocated to all 14 live pieces (0 Not Available), Sale Rate copied from their Piece Rate (no Piece-line pieces, so none Not Set); integrity and foreign keys clean; `alembic check` clean). Before that at `c9e5a1f3d7b2` (Dealer Transactions, migrated 2026-12-09 on the owner's approval, after a verified backup `backups/silvix-before-dealer-transactions-20261209-193732.db` (identical to the live database); reconciliation passed: all 33 existing tables identical, the 3 new tables empty, dealer balances unchanged, integrity and foreign keys clean, `alembic check` clean; then `python -m app.seed` added only the 4 `dealer_transaction:*` permissions (32 → 36), users and grants unchanged). The owner's main working folder runs the integration branch. Before that at `b8d4f0e2c6a3` (Phase 3 migrations `a7c3e9d1b5f2` and `b8d4f0e2c6a3` applied 2026-12-09 on the owner's approval, after a verified backup `backups/silvix-before-phase3-20261209-135113.db` (contents equal to the original, restore tested) and with a reconciliation that passed: every pre-existing table's rows identical, purchase totals, payments, ledger and dealer balances and Tag Numbers unchanged, integrity and foreign keys clean, 2 mobiles normalised, 4 pieces Sale MC 0 → "Not Set"). Before that at `f6d2b8e4a7c1` (migrated 2026-12-09 on the owner's approval, after a reconciliation on a copy passed 34 of 34 checks and a verified backup `backups/silvix-before-phase2-20261209-081940.db`). Its 2 posted purchases were renumbered M2627RMO0001/0002 → Y2627AMA0001/0002 (old numbers kept in `original_receipt_no`); totals, payments and the dealer ledger values are unchanged. |
| Not on GitHub, by owner decision | `.env`, `silvix.db` and backups, `backend/qa/reports/evidence/`, `backend/qa/dataset/`, `backend/tests/test_dataset_script.py`, uploads |
| Published history | Rewritten before publication to exclude QA evidence; differs from the owner's older local `master` |

## 2. Implemented

| Area | Status | Owner sign-off |
|---|---|---|
| Auth (JWT + refresh), RBAC (43 permissions, per-user grants), audit log | Implemented | Committed (no dated sign-off recorded) |
| Employees, Customers, Dealers (master data, codes, opening balances) | Implemented | Committed (no dated sign-off recorded) |
| Product meta data (types, purities, categories, subcategories, sections, HSN, taxes, labels, specifications) | Implemented | Committed (no dated sign-off recorded) |
| Silver rates: single 99.9 base rate, derived purities | Implemented | Approved for commit 2026-11-18 |
| Purchase lifecycle (draft / post / amend / cancel, reasons, change log, R1/R2/R6) | Implemented | Approved for commit 2026-11-16 and 2026-11-19 |
| Piece / gm Transaction Types, piece tagging, idempotent tagging | Implemented | Approved for commit 2026-11-26 |
| PUR-029 duplicate invoice, INV-015 Purchase Rate, GM-012 overweight block | Implemented | Approved for commit 2026-12-02 |
| **Purchase settlement rules** (Txn Adjust Type mapping, purchase-level tax, Charges As Wt, Piece Value, TDS, Round Off, rounding, Cash and Carry, withdrawn types, hallmark/Stone exclusion) | Implemented; automated tests pass | Approved for publication 2026-12-05; **owner's manual test Pending** |
| **Dealer ledger** (append-only, Credit only, reversals, dealer change, Dealer CR/DR card) | Implemented; automated tests pass | Approved for publication 2026-12-05; **owner's manual test Pending** |
| Cash and Carry requires a Payment Mode to post or amend (2026-12-06) | Superseded by split payments (2026-12-08) | Owner confirmed 2026-12-08 |
| Purchase lines require Category, Subcategory and Section to post or amend (historical tagged-line exception) (2026-12-08) | Implemented; merged 2026-12-09 (with PR #3) | Owner confirmed 2026-12-08 |
| **Cash and Carry split payments** (one row per mode, total = Net Payable to post or amend, derived Payment Mode, amendment history; table `purchase_payments`, migration `d4b8e2f6a1c3`) (2026-12-08) | Implemented; automated tests pass; checked by hand on a scratch database; merged 2026-12-09 (with PR #3) | Owner approved 2026-12-08; owner's manual test Pending |
| **Purchase Improvements Phase 2** (2026-12-09): Round Off deducted (ERP-DEV-005, migration `e5c1a7d3f9b2`); Receipt No `Y`+FY+dealer code+shop-wide counter with renumbering (ERP-DEV-006, migration `f6d2b8e4a7c1`); Credit has no Payment Mode (ERP-DEV-007/008); Rate/Grm required and shared, Metal Rate column (ERP-DEV-009/010); dealer Current Balance (ERP-DEV-011); filter panels, kept list state, Save Amendment returns to the list (ERP-DEV-012/013); Subcategory Short Code removed (ERP-DEV-014); page sizes up to 2000 and `.xlsx` downloads (ERP-DEV-015) | Implemented on `feature/purchase-improvements-2`; automated tests pass; migrations reconciled on scratch copies; list screens checked by hand on a scratch database; merged 2026-12-09 (PR #3); owner's database migrated 2026-12-09 | Owner approved the design 2026-12-09; owner's manual test Pending |
| **Phase 3** (2026-12-09): Rate Not Set opens Silver Rate; Rates menu and Rate History with Excel; "Purchase ID" wording; customer Address optional; unique normalised customer mobile with a live check (migration `a7c3e9d1b5f2`); type-ahead on six fields (5 characters, 10 results); Purchase MC and Sale MC (migration `b8d4f0e2c6a3`; also required on new Non-Tag entries since the review); Category / Subcategory / Section per piece; Multi-tag on gm and Piece lines; dashboard summary with the Indicative Stock Metal Value (`GET /dashboard/summary`) | Implemented on `feature/phase3-improvements`; automated tests pass; migrations reconciled on a fresh database and a read-only copy of the owner's database; checked by hand on a scratch database; **owner's database migrated 2026-12-09**; merged 2026-12-09 (PR #4) | Owner approved the implementation and the release 2026-12-09 |
| Inventory: receipt tagging, list, asset details, Find the Asset, void, Non-Tag Entry | Implemented | Committed (no dated sign-off recorded) |
| **Inventory Improvements** (2026-12-09): Estimation removed from the dashboard (ERP-DEV-031); Category / Subcategory / Section first in Weight Details and Multi-tag (ERP-DEV-032); **editing assets in stock** with a reason, Change History, Piece Rate amendment notice (ERP-DEV-033, supersedes "tagged inventory is read-only"); no schema change | Implemented; automated tests pass; checked by hand on a scratch database; merged 2026-12-09 (PR #5); no database step | Owner approved the requirements and the release 2026-12-09; owner's manual test Pending |
| **Dealer Transactions** (ERP-DEV-034, 2026-12-09): Add Transaction (settle the opening balance and posted Credit purchases, partly or fully, Pay or Receive, money and/or metal with a stored conversion rate, split payments, Oldest First), history list (filters, paging, Excel), view, edit and cancel by reversal; purchase and opening-balance safeguards; permissions `dealer_transaction:*`; migration `c9e5a1f3d7b2` (three additive tables). Purchase Return not built | Implemented; automated tests pass; manual check on a scratch copy; merged 2026-12-09 (PR #6); **owner's database migrated 2026-12-09** and seeded | Owner specification and D-A–D-D approved 2026-12-09; **owner's manual test Pending** |
| **Purity correction in Purchase Amend** (2026-12-12): a tagged line's Purity can be corrected (also with sold pieces); purchase figures and dealer balance stay at the billed purity (`billed_purity`, migration `a4c8e2f6b9d1`); in-stock pieces take the new purity, audited; Tag Numbers unchanged | Merged (PR #9, 2026-12-12); automated tests pass; scratch-copy check; owner's database not migrated | Owner 2026-12-12; **owner's manual test Pending**; owner's database not migrated |
| **Sales Stage 2 — inventory Purchase Value and selling price** (2026-12-11, `feature/inventory-cost-sale-price`): each piece stores its Purchase Value (its share of the purchase line's Sub Total, by weight, exact to the paisa, recalculated only while in stock) and a selling price (Sale Rate on weight pieces, Sale Piece Price > 0 on Piece lines; the Piece Rate stays as Purchase Piece Price, read-only); new permission `sale:view_cost` gates the cost in the API, history, screens and Excel; migration `d2f7b4a9c1e6`. **2026-12-12 (owner feedback, decisions D–G)**: a tagged weight piece's purchase charges come from its line (read-only P.MC, P.MC Type, Total P.MC, P.Wst, P.Wst Type, P.Wst (g)), own Sale MC Type / Sale Wastage / Sale Wst Type, Purchase Value and Purchase Rate/g in tagging, H/M removed from the screens, Purchase vs Sale on the asset view | Implemented; automated tests pass (backend 806 passed, 1 skipped, frontend 208); migration and reconciliation on a scratch copy of the owner's database; manual UI check on a scratch database; **merged 2026-12-12 (PR #10); owner's database not migrated** | Sales design and Stage 2 decisions 1–4 approved 2026-12-11; **owner's manual test Pending** |
| **Sales Stage 3 — Sales core** (2026-12-11, `feature/sales-core`, on top of Stage 2): Sales list (filters, summary, Excel, column choice), Add Sale (customer or dealer, + New Customer, B2B GSTIN, intra / inter-state GST from the Tax Master, Silver Rate default, tag scan, calculated or fixed pricing, per-line / bill % / Final Amount discount, old silver exchange, split payments, Customer Balance, delivered ticks), bill view with history, cancel even after delivery (refund or credit), A4/A5 invoice with CANCELLED mark, Bill Print Configuration (Settings menu), customer GSTIN, Sales and Balance History tabs on the customer, Sold status on inventory; permissions `sale:read/create/collect/cancel/edit`, `print_settings:manage`; migration `e3b9d5a7c2f4`. **2026-12-12 (owner feedback)**: exchange excess credited or paid out (Cash / UPI / Bank Transfer, confirmed paid back on cancel), Due Date for an amount due (default bill + 30), live customer financials, portrait A4 / A5 invoice, no Item Type on old silver, "Rate/g (purity)"; **bill edit** (take items off back to stock, re-set the discount, Due Date, Remark; refund or credit; ledger re-posted; "Revised on" invoice; `sale:edit`); plus the Stage 2 piece-charge changes (decisions D–G). Sold Items, Pending Payments, Old Silver Process are Coming Soon (Stage 4); Dealer Transaction Receive for sale bills is Stage 5 | Implemented; automated tests pass (backend 849 passed, 1 skipped, frontend 219; 2026-12-12 with the bill edit); migration and reconciliation on a scratch copy of the owner's database; manual API and UI check on that copy; **merged 2026-12-12 (PR #11); owner's database not migrated** | Stage 3 design and decisions 1–10 approved 2026-12-11 (decision 9, mandatory invoice fields, still to be confirmed with the accountant); **owner's manual test Pending** |
| **Sales Stages 4–5** (2026-12-12, `feature/sales-completion`): **Sold Items** (ERP-DEV-040; per item from the saved snapshot, filters, summary, Excel, cost for `sale:view_cost`), **delivery** of chosen items across bills, **Pending Payments** (ERP-DEV-041; customer bills with an amount due, overdue highlighted) with **Collect Payment** (six money modes, optional delivery), **Dashboard Sales and Exchange** (ERP-DEV-057/058; money received incl. GST, by payment date, refunds deducted); **dealer sale settlement** (ERP-DEV-042): Dealer Transaction Receive settles dealer bills (partial / full, money / metal), `sales.dealer_settled`, bill edit / cancel safeguards, migration `c3e7a9d5f1b4` | Implemented; module tests (backend 110) and manual API / UI check on scratch databases; CI on the final revision: backend 880 passed, 1 skipped; frontend 224; build pass; **Merged 2026-12-12 (PR #15, integration `24a54b6`) and released to `master` (PR #16, `6f2665f`); owner's database migrated to `c3e7a9d5f1b4`** | Stage 4 accepted, Stage 5 schema approved and release approved 2026-12-12; **owner's manual test Pending** |
| **Sales enhancements ERP-DEV-065–076** (2026-12-12, released 2026-12-12 (PR #19 into the integration branch, merge `2505b97`; release PR #20 into `master`, merge `c8a66e5`; CI green on both)): Credit Days ↔ Credit Date (065); auto Sale Wastage for Silver Articles (066); Employee on a bill (067); purity-point pricing (068); Edit Bill in the Sales list (069); add items through Edit Bill at today's rate (070); save message (071); invoice "Silver rate" label (072); Purchase ID link (073); bill discount shared over the lines (074); own-product exchange back to stock with its Tag Number (075); a Silver Rate per Dealer Transaction row (076); migration `d8e2f4a6b1c3` | Implemented; **Manually verified**; module tests, scratch visual QA (see [TESTING_AND_QA.md](TESTING_AND_QA.md)) and CI green | Development approved 2026-12-12; released and owner's database migrated 2026-12-12; **owner's manual acceptance passed in all scenarios 2026-12-13** |
| Horizontal navigation | Implemented | Approved for commit 2026-11-19 |

"Approved for commit" means the owner reviewed the implementation report and approved committing it (dates from the owner's instructions). It is **not** a record of
owner manual testing. The repository records no item as **Manually verified** by the owner. Earlier scripted QA/UAT runs
(2026-09-30, 2026-10-04, 2026-11-30) are documented in the reports listed in [TESTING_AND_QA.md §7](TESTING_AND_QA.md#7-qa-scripts-and-reports-in-the-repository-historical).

Automated results: backend 544 passed, 1 skipped (PostgreSQL-only); frontend 118 passed; type-check and build pass
([TESTING_AND_QA.md](TESTING_AND_QA.md)). On `feature/friend-development` with split payments (2026-12-08): backend 601
passed, 1 skipped; frontend 132 passed; type-check and build pass. On `feature/purchase-improvements-2` (2026-12-09): backend
669 passed, 1 skipped; frontend 157 passed; type-check and build pass. On `feature/inventory-improvements` (2026-12-09): backend 765
passed, 1 skipped; frontend 191 passed; type-check and build pass. On `feature/dealer-transactions` (2026-12-09): backend 753
passed, 1 skipped; frontend 187 passed; type-check and build pass. **Integration branch after all merges (2026-12-09): backend
785 passed, 1 skipped; frontend 195 passed; type-check and build pass.**

## 3. Next: manual testing (Pending)

The owner and the second developer test the settlement round with
[PURCHASE_MODULE.md §12](PURCHASE_MODULE.md#12-manual-testing-checklist). Items 13–14 (historical purchases and drafts)
can only be run on the owner's database. Findings go into issues or a fix branch; nothing merges into the integration branch
until the owner agrees.

## 4. Pending (approved, not done)

From the approved 2026-12-01 milestone ([history doc §12.1–12.3](history/ARCHITECTURE_PLAN_AND_PHASES.md)):

| # | Item | Notes |
|---|---|---|
| 1 | Review and finish the **test-dataset script** | A draft exists only in the owner's working tree. It was written **before** the settlement rules and must be brought up to date before it is reviewed. It must not run before the owner approves it |
| 2 | **PUR-029 unique-index migration** | Partial unique index on (dealer, normalised invoice no) as a safety net; design in history §12.1. Needs a new migration after `c7e2f4a9b1d5`, with owner approval |
| 3 | **One full development-database reset** (owner's database) | Rebuild from migrations + seed, create the dataset via the API, rotate `SECRET_KEY`, verify. Approved 2026-12-01; **not executed**. Never run it without the owner's explicit go-ahead on the day |
| 4 | DB-014 cleanup | Done by the reset |
| 5 | Assets tagged before INV-015 show Purchase Rate 0 | Replaced by the reset |
| 6 | **Sales module** (design approved 2026-12-11, [DECISION_LOG](DECISION_LOG.md)) | Five stages, one branch and PR each: (1) Dealer Transaction purity default 100 (ERP-DEV-035, merged PR #8); (2) inventory Purchase Value and Sale Rate / Sale Piece Price; (3) Sales core with configurable bill printing (stages 1–3 merged 2026-12-12, PRs #8, #10, #11); (4) Sold Items and Pending Payments; (5) dealer sale bills in Dealer Transaction → Receive. A technical design is approved before Stages 2 and 3 |

## 5. Open owner decisions (do not implement)

| ID | Question |
|---|---|
| CALC-015 | Tax-inclusive purchase entry |
| INV-012 | Voided assets in the Inventory List |
| IDEM-024B | Recovering an unreadable tagging operation without a usable key |
| CALC-016 (inventory) | Weight rounding for tagging/inventory (purchases are decided: 3 dp half-up) |
| — | Lock or separately audit dealer opening balances after the old-ERP import? |
| — | Enforce dealer Min/Max Credit Value? |
| — | Upgrade the pre-existing vulnerable frontend dependencies (`react-router`, `axios`)? |
| ERP-DEV-080 | **GST adjustments, credit / debit notes and monthly GST filing support** — pending accountant confirmation; **High, before commercial production**. Linked to decision 9 and ERP-DEV-050. Proposed scope and the open accountant questions: [DECISION_LOG](DECISION_LOG.md) (2026-12-12, GST). Not implemented; no proposed GST treatment is an approved rule |

## 6. Known limitations

- The bill image can be uploaded only through the API; the purchase form has no upload control.
- Dealer opening-balance fields are editable by anyone with `dealer:update`, and balances follow immediately.
- A historical draft holding a Stone Cost cannot be saved (no input to clear it); none existed when this was implemented.
- Inventory weights use Decimal's default half-even rounding.
- `npm audit --omit=dev` reports 5 advisories in `react-router`, `axios` and `follow-redirects` that predate Phase 2 (the new
  `fflate` 0.8.3 has none). Upgrading them is a separate task.
- Excel "Download All" stops at 100,000 rows per file (narrow the filters beyond that). List state is kept per browser tab
  (`sessionStorage`), not per user.
- Receipt numbering relies on the branch-row lock plus the unique index; a second branch would need a shop-wide lock.
- No production deployment, backups or HTTPS exist. CI (GitHub Actions) runs the tests on pull requests and on the
  integration branch (PR #13, 2026-12-12); branch protection is not configured. The code runs on SQLite; PostgreSQL
  support is tested only by the optional run.

### Technical findings to fix (tracked 2026-12-12; proposals need the owner's approval)

| # | Finding | Proposed fix | Priority |
|---|---|---|---|
| T1 | Downgrading `e3b9d5a7c2f4` / `d2f7b4a9c1e6` leaves the `sale:edit` and `sale:view_cost` permission rows (schema and data unaffected; seen in the reconciliation) | A new, additive cleanup in the next migration that touches permissions, or extend the downgrade of a **not yet deployed** migration only; deployed migrations are not rewritten. Add an assertion to the migration test | Low: downgrades are rare and the rows grant nothing on an older code version |
| T2 | PostgreSQL row-lock and concurrency behaviour has no verified coverage (the PostgreSQL test is skipped without a dedicated database) | Create a dedicated `silvix_test` PostgreSQL database (local or a CI service container) and run `test_purchase_concurrency` and the lock tests there, in CI when PostgreSQL is adopted | Medium; High before any PostgreSQL deployment |
| T3 | Upgrading from an older deployed revision to the head has no automated test (only the manual rehearsal on a copy) | One migration test that builds a small populated database at a deployed revision (template `c9e5a1f3d7b2`) and upgrades it to the head, checking integrity, foreign keys and unchanged rows | Medium |
| T4 | ~~Direct entry still accepted H/M~~ | **Closed 2026-12-12**: a direct entry ignores H/M and stores 0, like tagging; existing values kept; no migration; tests updated | — |
| P1 | Parallel backend tests (`pytest-xdist`, one database per worker; [TESTING_AND_QA.md §12](TESTING_AND_QA.md)) | Not now (owner 2026-12-12); revisit when test time becomes a real bottleneck. Needs approval: new dependency | Backlog |
- Old documents (`docs/history/`, QA/UAT reports, `backend/qa/`) describe earlier states; see the notes at their top.

## 7. Future scope (needs requirements and approval)

Purchase Return (Dealer Transaction) · Sales Return · Old Silver Process · Purchase Invoice ·
Dealer Approved List · Product Import · Non Sale · Product Orders · Repairs · Section transfers · old-ERP data migration
(including dealer opening balances) · tag printing (TVS LP 46 NEO) · messaging · weighing-scale integration · production
deployment.

Deferred by the owner (2026-12-12, recorded in [DECISION_LOG](DECISION_LOG.md)):
- **ERP-DEV-077** own-product reacquisition cost and profitability reporting (a taken-back piece keeps its Purchase
  Value; the markup method is unchanged).
- **ERP-DEV-059–064** comprehensive code quality and performance optimisation: **not started**. PR #14 was the earlier
  development and test efficiency work, not this exercise.

Done in the enhancements release: **ERP-DEV-078** (two order-dependent tests made independent of other files' data)
and **ERP-DEV-079** (runtime isolation rules, [DEVELOPMENT_WORKFLOW.md §9](DEVELOPMENT_WORKFLOW.md)).

## 8. Needs owner approval before anyone starts

- Anything in §4 and §5.
- Any change to purchase calculations, tax, rounding, the settlement mapping or the ledger.
- Any new migration or schema change.
- Any change to permissions or roles.
- Merging this documentation pull request and any later pull request.
