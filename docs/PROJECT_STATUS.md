# Project Status

**As of 2026-12-15**: code optimisation and security remediation released (PR #23 into the integration branch, merge `2729b3a`; release PR #24 into `master`, merge `c56e5ae`, same tree; CI green on both) and the owner's application synchronised with it; the owner's database stays at `d8e2f4a6b1c3` (no migration). Earlier (2026-12-13): sales enhancements ERP-DEV-065–076 released and manually accepted. Update this file in every pull
request that changes the status of anything below.

Labels: **Implemented** (code + automated tests) · **Manually verified** (the owner tested it by hand and said so) ·
**Pending** (approved, not done) · **Future scope** (not designed or approved).

## 1. Where the code is

| Item | State |
|---|---|
| GitHub repository | Private repository on GitHub (access by invitation) |
| Integration branch | `feature/purchase-settlement-manual-qa` at `2729b3a` (2026-12-15, PR #23). 2026-12-12: PRs #8–#11 merged with merge commits, in order #8 Dealer Transaction purity default (`3a82cec`), #9 purity correction (`f478d50`), #10 inventory Purchase Value and selling price (`dfb66df`), #11 Sales core (`d712362`); code tested at `e60353d` (identical tree to `d712362`). Earlier: PRs #2–#7 merged 2026-12-08/09 |
| `master` | Released code: `c56e5ae` (release PR #24, 2026-12-15), the same tree as the integration branch `2729b3a`. Earlier releases: PR #16 `6f2665f`, PR #18, PR #20 `c8a66e5` |
| Alembic head | **`d8e2f4a6b1c3`** (sales enhancements, follows `c3e7a9d5f1b4`; released 2026-12-12 (PR #19 into the integration branch, merge `2505b97`; release PR #20 into `master`, merge `c8a66e5`; CI green on both); the owner's database migrated to it the same day, backup `backend/backups/silvix-before-sales-enhancements-20261212-180105.db` (884,736 bytes, SHA-256 `f8ce3fb1c8ceda78a63e4ac02a8f4caaa63de24bb69d4e59f32d6d616b66f1cd`, integrity ok, restore-tested)) (single head; merge revisions `f1a3c5e7b9d2` and `b5d7f9a1c3e6` join `a4c8e2f6b9d1`, `d2f7b4a9c1e6` and `e3b9d5a7c2f4`) |
| Owner's `silvix.db` | At **`d8e2f4a6b1c3`**. 2026-12-15: the owner's application was synchronised to `2729b3a` with the approved dependencies (no migration) after a verified backup `backups/silvix-before-optimized-release-20261215-011348.db` (917,504 bytes, SHA-256 `3a20300a915351a7a6d6dc3b3dd05b7caadb2ea907b389c6f185b678dc984afb`, integrity ok, no foreign-key violations, 44 tables / 557 rows equal to the live database, restore-tested); balances, bills, stock, purchases and Dealer Transactions unchanged; read-only smoke test passed. Before that (sales enhancements; migrated 2026-12-12 on the owner's approval with the app stopped, after a verified backup `backups/silvix-before-sales-enhancements-20261212-180105.db` and a rehearsal on a copy; every existing row count and total unchanged, integrity and foreign keys clean, `alembic check` clean, no seed needed; read-only smoke test of the Sales, Inventory, Purchase, Dashboard and Dealer Transaction screens passed). Before that at **`c3e7a9d5f1b4`** (dealer sale settlement; migrated 2026-12-12 on the owner's approval with the app stopped, after a verified backup `backups/silvix-before-sales-completion-20261212-134400.db` (integrity ok, revision `b5d7f9a1c3e6`, restore-tested: identical to the live database in all 44 tables; SHA-256 `e681cfa5…6fccb9`) and a rehearsal on a copy. Reconciliation passed: all 43 existing tables identical apart from the two new columns (`sales.dealer_settled`, `dealer_transaction_allocations.sale_id`), no sales yet, 4 existing allocations keep `sale_id` NULL, dealer balance 5,675.00 Cr / 5.000 g Cr unchanged, 14 pieces and Tag Numbers unchanged, integrity and foreign keys clean, `alembic check` clean; no seed needed. Read-only smoke test of the eight Sales / Inventory / Dealer Transaction screens passed). Before that at **`b5d7f9a1c3e6`** (Purity correction, Purchase Value and selling price, Sales core; migrated 2026-12-12 on the owner's approval, after a verified backup `backups/silvix-before-sales-20261212-084800.db` (integrity ok, identical to the live database) and a rehearsal on a copy with identical results. Reconciliation passed: every existing row unchanged apart from the revision row; 7 new tables and the new columns added; the seed added only 7 permissions (36 → 43; `print_settings:manage`, `sale:cancel`, `sale:collect`, `sale:create`, `sale:edit`, `sale:read`, `sale:view_cost`), users unchanged; dealer balance unchanged; Purchase Value allocated to all 14 live pieces (0 Not Available), Sale Rate copied from their Piece Rate (no Piece-line pieces, so none Not Set); integrity and foreign keys clean; `alembic check` clean). Before that at `c9e5a1f3d7b2` (Dealer Transactions, migrated 2026-12-09 on the owner's approval, after a verified backup `backups/silvix-before-dealer-transactions-20261209-193732.db` (identical to the live database); reconciliation passed: all 33 existing tables identical, the 3 new tables empty, dealer balances unchanged, integrity and foreign keys clean, `alembic check` clean; then `python -m app.seed` added only the 4 `dealer_transaction:*` permissions (32 → 36), users and grants unchanged). The owner's main working folder runs the integration branch. Before that at `b8d4f0e2c6a3` (Phase 3 migrations `a7c3e9d1b5f2` and `b8d4f0e2c6a3` applied 2026-12-09 on the owner's approval, after a verified backup `backups/silvix-before-phase3-20261209-135113.db` (contents equal to the original, restore tested) and with a reconciliation that passed: every pre-existing table's rows identical, purchase totals, payments, ledger and dealer balances and Tag Numbers unchanged, integrity and foreign keys clean, 2 mobiles normalised, 4 pieces Sale MC 0 → "Not Set"). Before that at `f6d2b8e4a7c1` (migrated 2026-12-09 on the owner's approval, after a reconciliation on a copy passed 34 of 34 checks and a verified backup `backups/silvix-before-phase2-20261209-081940.db`). Its 2 posted purchases were renumbered M2627RMO0001/0002 → Y2627AMA0001/0002 (old numbers kept in `original_receipt_no`); totals, payments and the dealer ledger values are unchanged. |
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

## 3. Latest release: code optimisation and security (2026-12-15)

ERP-DEV-059–064, 016, 081, 082 and 083 released: PR #23 (`2729b3a`) and release PR #24 (`c56e5ae`); CI 919 passed,
1 skipped (backend), 235 passed (frontend). The owner's application runs it (§1). Next work comes from the backlog (§4)
and needs the owner's approval.

## 4. Backlog (the single authoritative list)

Every open, deferred or recently closed tracked item. Anything open here needs the owner's approval before work starts.

| ID | Item | Status | Notes |
|---|---|---|---|
| ERP-DEV-016 | Dependency security: frontend findings, extended to the backend (2026-12-13) | **Done** (PR #23), except react-router (see next row) | Final (2026-12-15): axios 1.7.9 → 1.20.0; react-router-dom 6.28.0 → 6.30.6 (react-router 6.30.6, @remix-run/router 1.23.4); follow-redirects → 1.16.3; source-map-js 1.2.1 → 1.3.0 (build only, via Vite → postcss); PyJWT 2.10.1 → 2.15.0; python-multipart 0.0.19 → 0.0.31; Pillow 11.3.0 → 13.0.0; FastAPI 0.115.5 → 0.133.0 with Starlette 0.41.3 → 1.3.1 (now pinned); pytest 8.3.4 → 9.0.3 with pytest-asyncio 0.24.0 → 1.3.0 (dev). Backend audit: 0 advisories in 45 packages. Frontend: only react-router |
| ERP-DEV-016 (react-router) | react-router 6.30.6: four advisories with no 6.x fix | **Mitigated in the app; the package stays vulnerable** | GHSA-wrjc-x8rr-h8h6 (open redirect via backslash, applies only to the post-login return path): `safeInternalPath`. GHSA-x8j4-g9rr-8j87 (polynomial route matching, browser only: a crafted link could freeze the tab that opens it): `routablePath` collapses slash runs and caps the path at 2,048 characters before the router starts. GHSA-337j-9hxr-rhxg (SSR) and GHSA-7m2v-44vx-v55w (`redirect()` in data routers): not applicable, the app is a client-only declarative `<BrowserRouter>`. **Future technical requirement: migrate to react-router 7** (major), which fixes all four |
| ERP-DEV-017 | Dealer address layout warning | Open | Named by the owner; not investigated yet |
| ERP-DEV-050 | Statutory GST item (named by the owner, linked to ERP-DEV-080) | **Pending the accountant** | Do not implement |
| ERP-DEV-052 | Migration downgrade permission cleanup: downgrading `e3b9d5a7c2f4` / `d2f7b4a9c1e6` leaves the `sale:edit` and `sale:view_cost` permission rows | Open, Low | Additive cleanup in the next migration that touches permissions (deployed migrations are not rewritten), plus a migration-test assertion |
| ERP-DEV-053 | PostgreSQL integration and row-locking tests (skipped without a dedicated database) | Open, Medium; High before any PostgreSQL deployment | A dedicated `silvix_test` PostgreSQL database (local or CI service) running `test_purchase_concurrency` and the lock tests |
| ERP-DEV-054 | Automated upgrade test from an older deployed revision to the head | Open, Medium | Build a small populated database at a deployed revision (template `c9e5a1f3d7b2`), upgrade, check integrity, foreign keys and unchanged rows |
| ERP-DEV-055 | Direct entry accepted H/M | **Done** 2026-12-12 | PR #14 (`46c6d50`): a direct entry ignores H/M and stores 0, like tagging |
| ERP-DEV-056 | Parallel backend tests (`pytest-xdist`, [TESTING_AND_QA §12](TESTING_AND_QA.md)) | **Deferred** (owner 2026-12-12) | Revisit when test time is a real bottleneck; new dependency needs approval |
| ERP-DEV-059–064 | Code quality, architecture, security and performance optimisation | **Done** (PR #23, released PR #24) | — |
| ERP-DEV-077 | Own-product reacquisition cost and profitability reporting | **Deferred** (owner 2026-12-12) | A taken-back piece keeps its Purchase Value; markup method unchanged |
| ERP-DEV-080 | GST adjustments, credit / debit notes, monthly GST filing | **Pending the accountant**; High, before commercial production | See §5 |
| ERP-DEV-081 | Business dates use the shop's date (`business_today`), not the machine's | **Done** (PR #23) | Review and fixes recorded in DECISION_LOG 2026-12-13 |
| ERP-DEV-082 | Dashboard Expected MC Markup needs `sale:view_cost` as well as `inventory:read` | **Done** (PR #23) | Backend sends `markup: null` without it; the card is hidden |
| ERP-DEV-083 | Full reset of the owner's database (was §4 item 3, approved 2026-12-01) | **Withdrawn permanently** (owner 2026-12-13) | `backend/silvix.db` holds live shop records; see CLAUDE.md §6–§7 |
| ERP-DEV-084 | Silent list limits (scalability) | **Future requirement** | Dealer pickers load the first 200 dealers (`purchases/api.ts` `useDealerOptions`, `InventoryFormPage.tsx`) or 1,000 (`dealerTransactions/api.ts`); a dealer beyond the limit cannot be chosen, which would **block recording a valid purchase or Dealer Transaction**. A customer's Sales tab (`CustomerSalesTabs.tsx`) shows only the latest 200 bills, an **incomplete customer history** (the Sales list filtered by customer is complete). Excel exports page through all rows (2,000 per request, 100,000 per file). Recommended: searchable, paginated pickers or server-side type-ahead, and a paginated customer Sales tab. Not a problem at today's volumes (1 dealer, 4 customers) |
| — | Test-dataset script (2026-12-01 milestone) | Open | Draft only in the owner's working tree, written before the settlement rules; must be updated and approved, and **never runs against the owner's database** |
| PUR-029 | Unique-index migration on (dealer, normalised invoice no) | Open | Safety net; design in history §12.1; new migration needs approval |
| DB-014, INV-015 history | Old QA record with a pre-fix money value; assets tagged before INV-015 show Purchase Rate 0 | Open | Were to be fixed by the withdrawn reset. If such records exist in the owner's database, only an audited, non-destructive correction proposed to and approved by the owner may fix them |

## 5. Open owner decisions (do not implement)

| ID | Question |
|---|---|
| CALC-015 | Tax-inclusive purchase entry |
| INV-012 | Voided assets in the Inventory List |
| IDEM-024B | Recovering an unreadable tagging operation without a usable key |
| CALC-016 (inventory) | Weight rounding for tagging/inventory (purchases are decided: 3 dp half-up) |
| — | Lock or separately audit dealer opening balances after the old-ERP import? |
| — | Enforce dealer Min/Max Credit Value? |
| ERP-DEV-080 | **GST adjustments, credit / debit notes and monthly GST filing support** — pending accountant confirmation; **High, before commercial production**. Linked to decision 9 and ERP-DEV-050. Proposed scope and the open accountant questions: [DECISION_LOG](DECISION_LOG.md) (2026-12-12, GST). Not implemented; no proposed GST treatment is an approved rule |

## 6. Known limitations

- The bill image can be uploaded only through the API; the purchase form has no upload control.
- Dealer opening-balance fields are editable by anyone with `dealer:update`, and balances follow immediately.
- A historical draft holding a Stone Cost cannot be saved (no input to clear it); none existed when this was implemented.
- Inventory weights use Decimal's default half-even rounding.
- react-router 6 keeps four advisories that need version 7; the applicable two are mitigated in the app (ERP-DEV-016 in §4).
- Excel "Download All" stops at 100,000 rows per file (narrow the filters beyond that). List state is kept per browser tab
  (`sessionStorage`), not per user.
- Receipt numbering relies on the branch-row lock plus the unique index; a second branch would need a shop-wide lock.
- No production deployment, backups or HTTPS exist. CI (GitHub Actions) runs the tests on pull requests and on the
  integration branch (PR #13, 2026-12-12); branch protection is not configured. The code runs on SQLite; PostgreSQL
  support is tested only by the optional run.

Technical findings T1–T4 and P1 (2026-12-12) are now ERP-DEV-052–056 in §4.

- Old documents (`docs/history/`, QA/UAT reports, `backend/qa/`) describe earlier states; see the notes at their top.

## 7. Future scope (needs requirements and approval)

Purchase Return (Dealer Transaction) · Sales Return · Old Silver Process · Purchase Invoice ·
Dealer Approved List · Product Import · Non Sale · Product Orders · Repairs · Section transfers · old-ERP data migration
(including dealer opening balances) · tag printing (TVS LP 46 NEO) · messaging · weighing-scale integration · production
deployment.

Deferred by the owner (2026-12-12, recorded in [DECISION_LOG](DECISION_LOG.md)):
- **ERP-DEV-077** own-product reacquisition cost and profitability reporting (a taken-back piece keeps its Purchase
  Value; the markup method is unchanged).
- ERP-DEV-059–064 (code optimisation), deferred on 2026-12-12, was approved on 2026-12-13 and released on 2026-12-15 (§3, §4).

Done in the enhancements release: **ERP-DEV-078** (two order-dependent tests made independent of other files' data)
and **ERP-DEV-079** (runtime isolation rules, [DEVELOPMENT_WORKFLOW.md §9](DEVELOPMENT_WORKFLOW.md)).

## 8. Needs owner approval before anyone starts

- Anything in §4 and §5.
- Any change to purchase calculations, tax, rounding, the settlement mapping or the ledger.
- Any new migration or schema change.
- Any change to permissions or roles.
- Merging this documentation pull request and any later pull request.
