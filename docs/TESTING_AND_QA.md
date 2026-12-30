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
| **GST review made simpler ERP-DEV-080** (`feature/gst-review-simplification`, 2026-12-28) | Full backend suite, eight parallel parts, before the last correction: **2,412 passed, 42 skipped, 4 failed** (`test_whatsapp_pdf_check.py`: Playwright is not installed on this computer; CI runs them). After it, every GST and input credit file on the final code: **435 passed, 31 skipped**. Six tests of `test_gst_returns.py` were missing by mistake during the full run; they are back unchanged and part of the 435. Frontend `npm test` **497 passed**, type-check and build clean. Browser check on made-up data: open lines, one reason for two lines, explanation with the mouse and with a tap at phone width, code change preview, codes, GSTR-3B lines | Mac, this worktree |
| **GST Phase 2, batch 1 ERP-DEV-080** (`feature/gst-itc-register`, working tree on `bed311c`, 2026-12-26) | Full backend suite, seven parallel parts: **2,240 passed, 18 skipped, 2 failed** (the two `test_whatsapp_render.py` real-browser tests need Playwright, not installed on this computer; CI runs them). `npm test` **472 passed**, type-check and build clean. New: `test_gstr2b.py` 34, `test_itc_register.py` 38 (both also in CI's PostgreSQL job), `creditRules.test.ts` 8. Browser check on a scratch database with an invented GSTR-2B. Not done: a sanitised real portal file (needed before the release) | Mac, this worktree |
| **GST Phase 1A ERP-DEV-080** (`feature/gst-foundation`, working tree on `895e6e7` before the first commit, 2026-12-26) | Full backend suite, four parallel parts: **2,023 passed, 8 skipped, 2 failed** (the two `test_whatsapp_render.py` real-browser tests need Playwright, not installed on this computer; CI runs them). `npm test` **450 passed**, type-check and build clean. New: `test_gst_migration.py` 20, `test_gst_masters.py` 14, `test_gst_parties.py` 10, `test_purchase_gst_snapshot.py` 10, `test_gst_registration.py` + `test_gst_imports.py` 12, `gstRules.test.ts` 5. Scratch copy of the shop database: upgrade → downgrade → upgrade, `alembic check`, `reconcile --corrected taxes hsn_codes` passed each time; backup restored identical. Browser check and six A4 invoices on made-up data. PostgreSQL runs in CI only: the GST tests above and `test_gst_migration_postgres.py` 3 (upgrade, exact downgrade and both refusals with the shop's masters; one current registration, enforced by the database itself, as on SQLite) |
| **Owner feedback 2026-12-24** (`feature/owner-feedback-2026-12-24`, uncommitted working tree on `1f4ca01`; no migration) | New: `test_branding_logo.py` 1 (logo without sign-in, nothing else exposed), `test_sales_non_tag.py` 7 (setting off/on, both permissions, same piece as Non-Tag Entry, retries and concurrent requests make one piece, refused form uses no Tag Number, abandoned piece stays in stock), `test_sales_price_edit.py` 19 (every MC type, Sale Value worked back, zero and negative MC, below metal, fixed lines, below cost and hidden cost, discounts, coupon shares, scheme waiver and B1, Sale Edit preview = save, retry, cancellation, asset unchanged; also added to CI's PostgreSQL job). Regression of the Sales, Inventory, Non-Tag, Coupons, Product Orders, Savings Scheme, Reports, dealer sale, branding, print settings, dashboard and WhatsApp files: **1,808 passed, 4 skipped, 2 failed** (both `test_whatsapp_render.py` real-browser tests: the Python Playwright package is not installed on this Mac; CI installs it; WhatsApp code unchanged). Frontend `npm test` **424 passed** (new: `couponMenu`, `nonTagFromSale`, `priceEdit`); `npm run build` passed. PostgreSQL not available on this Mac: CI's PostgreSQL job runs it after a push. Manual check on a scratch copy of a synthetic database (API :8011, UI :5183). Owner's focused checks (2026-12-24): new `test_an_entered_sale_value_stays_exact_when_its_mc_is_rounded` and a Sale Edit by an employee without `sale:view_cost` added to the below-cost test (`test_sales_price_edit.py` 19 passed); in the browser a configured logo on sign-in and the top bar, and one saved Sale Edit reconciled (preview, invoice, customer ledger reversal + new due, stock, edit event and audit). | Mac, this worktree |
| **Non-Tag Entry Piece Rate 2026-12-24** (PR #56, on `6e7b022`; no migration) | New `test_non_tag_piece_rate.py` **14** (single and multiple pieces, non-exact division 1,000 / 3 and 100.01 / 7 with the totals exact, refusals, Weight default unchanged, Add Sale, Asset Edit with and without `sale:view_cost`, sale at the fixed value, Sale Edit, cancellation, Profit & Loss). Regression of the inventory, Non-Tag, sales, reports, tagging, orders, coupons, Savings Scheme, dashboard and WhatsApp-number files: **1,823 passed, 4 skipped, 2 failed** (the two `test_whatsapp_render.py` real-browser tests: Playwright not installed on this Mac; CI installs it). `test_whatsapp_numbers.py` 6 passed after the test-only ordering fix. Frontend `npm test` **428 passed** (new cases in `nonTagCost`, `assetEdit`, `assetCompare`); `tsc` clean. Browser check on the scratch database (API :8011, UI :5183): a 3-piece entry saved with Purchase Value 1,000.00 / piece price 333.33 / Sale Value 1,500.00 and no purity or weight; edited to 4 pcs and 1,001.00 (piece price 250.25), audited | Mac, this worktree |
| **Piece cost visibility 2026-12-24** (PR #56, on `e925c1f`; no migration) | New `test_piece_cost_visibility.py` **5** (a tagged Piece item and a Piece Rate entry without `sale:view_cost`: list row, summary, asset details by id and tag, Change History incl. piece re-rates and the Add Sale fingerprint, sort by price and Total Amount never ordered by cost; a viewer enters the Purchase Value, cannot read or change it). Inventory, tagging, purchases, Non-Tag, sales, orders, old silver, reports, dashboard and tag-printing files: **1,221 passed, 4 skipped**. `npm test` **430 passed**; `tsc` clean. Browser (scratch DB): Piece Rate Non-Tag Entry from Add Sale, 2 pcs, Purchase Value 801 / Sale Value 1,200 (₹400.50 / ₹600.00 per piece shown); the bill line filled itself in (fixed price ₹1,200.00, markup 399.00), totals ₹1,236.00 | Mac, this worktree |
| **Savings Scheme** (`feature/savings-scheme`, 2026-12-23) | **Concurrency safeguards** (`test_savings_scheme_concurrency.py`, 6 tests, also in CI's PostgreSQL job): two bills on one disbursement that cannot pay both (INR amounts; a stale weight quote): one saved, the other refused with no bill, line, payment, event, ledger, stock, Day Book or bill-number trace; the same payment / enrolment sent twice at once with one Idempotency-Key: one record; two payments for the last instalment: one receipt, never more than the chit's months; payments on four chits at once: unique, gap-free receipts, each once in the Day Book. They found one defect, fixed: a duplicate request that found the first one's record under the lock rolled back before reading its id (HTTP 500; nothing saved twice). Locally 6 passed ×10 runs; all scheme tests 53 passed. **After the rebase onto the integration branch `5be1f84` (WhatsApp) and the migration re-parent**: migration, Savings Scheme, WhatsApp, sales, orders, repairs, coupons, customers, dealer-settlement and permission test files (50) **465 passed, 2 failed** (`test_whatsapp_render.py` real-browser tests: Playwright is not installed on the Mac used, CI installs it); reports **17 passed** (run on their own, test-order dependency in the backlog); frontend **414 passed**; build passes; one head `b8e4d1f6a3c7`; upgrade from `c4e7a1d9b2f6` and from `e5a2c8f1d7b3`, `alembic check` clean, downgrade and upgrade again; a scratch copy at the shop revision upgraded with existing rows unchanged and downgraded back to an identical schema and data; acceptance rebuilt on a fresh corrected-chain database: Sale Edit checks match the earlier run. Earlier, before the rebase:  Full backend **1,674 passed, 4 skipped, 1 failed** (`test_repairs_tray_migration.py` still expected its migration to be the head; corrected, it and the scheme migration test then **5 passed**); new `test_savings_scheme*.py` (Batches A–D); frontend **401 passed** (`schemeRules.test.ts`); type-check + build pass; migrations upgrade → `alembic check` clean → downgrade to `c4e7a1d9b2f6` → upgrade, one head `b8e4d1f6a3c7`. Final acceptance on a clean dataset built through the API only (SAVINGS_SCHEME §11): 28 workflow and reconciliation checks passed (quotes equal saved bills; every reversal restores the disbursement exactly; Day Book = non-imported active receipts once, refunds out; Customer Ledger and Shop Metal Stock untouched; P&L benefits, rate difference, rounding, waivers and product cost reconciled by hand; monthly P&L equals the period; liability today and as of the day before rebuilt correctly); all 10 reports, 10 dashboard cards, Excel / PDF / print, receipts, passbooks, vouchers and restricted users checked in the browser; printing and exporting wrote no business row; content fingerprints of all 96 tables before and after viewing, exporting and printing were identical (only new login audit rows). Excel files opened and checked (headings, frozen header, autofilter, number formats, every row); multi-page passbook (49 rows, 2 A4 pages) printed to PDF with repeated headings. **Sale Edit of scheme bills** (owner 2026-12-23): new `test_savings_scheme_sale_edit.py` 13 passed (settlement priority: INR, Weight and waiver cases); affected modules after the settlement-priority correction (sales, sales edit, schemes, orders, repairs, coupons, dealer bills) **265 passed**, reports files **17 passed** (run on their own: the known run-order dependency in the backlog); frontend **402 passed**, build passes; 19 checks on a fresh copy of the acceptance dataset (Lakshmi ₹3,000 scheme back, ₹140.26 refunded; Priya, Kiran, Padma) reconciled. Shop database not touched | worktree, scratch DBs |
| `alembic check` on a fresh database | no differences between the models and the migrations | — |
| **Product Orders** (`feature/product-orders`, 2026-12-22, uncommitted) | `test_product_orders.py` **37 passed** + `test_inventory_edit.py` (**69 passed** together, after the correction and receipt changes); migration test passed; affected existing modules **489 passed, 1 skipped** (before the last small changes); frontend **363 passed** (`orderRules.test.ts` added to `npm test`, where it had been missing; `paymentReceipts.test.ts` for the receipts and vouchers); type-check + build pass. Manual check and full reconciliation on a scratch database ([PRODUCT_ORDERS.md](PRODUCT_ORDERS.md)). Full regression left to CI | worktree, scratch DB |
| **Purchase Improvements Phase 2** (`feature/purchase-improvements-2`, 2026-12-09, uncommitted at the time) | Backend **669 passed, 1 skipped**; frontend **157 passed**; type-check + build pass; `alembic check` clean at head `f6d2b8e4a7c1`; migration reconciliation **34/34 checks passed**; manual UI check of the four list screens on a scratch database | macOS, scratch databases only (§5, §6) |
| **Phase 3** (`feature/phase3-improvements`, 2026-12-09, uncommitted at the time) | After the release review and the final MC Type decision: backend **733 passed, 1 skipped**; frontend **183 passed**; type-check + build pass; one Alembic head `b8d4f0e2c6a3`, `alembic check` clean; migrations upgraded, downgraded and re-upgraded on a fresh database and on a read-only copy of the owner's database (row hashes of every table, purchase totals, payments, ledger sums and Tag Numbers unchanged; integrity and foreign-key checks clean); manual UI check on a scratch database | macOS, scratch databases only |
| **Inventory Improvements** (`feature/inventory-improvements`, 2026-12-09, uncommitted at the time) | Baseline verified first (733 passed, 1 skipped; 183; build pass). After ERP-DEV-031–033: backend **765 passed, 1 skipped** (new `test_inventory_edit.py`, 32 tests; two tests rewritten for the superseded read-only rule); frontend **191 passed** (`assetEdit.test.ts`, `amendNotices.test.ts`); type-check + build pass; no migration (head `b8d4f0e2c6a3`). Manual UI check on a scratch copy of the owner's database: dashboard without Estimation; Weight Details and Multi-tag order; Edit from the list, recalculation, Change History; over-limit Gross Wt refused; only the edited asset and the audit log changed | — |
| **Dealer Transactions** (`feature/dealer-transactions`, 2026-12-09, uncommitted at the time) | Baseline (Phase 3) 733 passed, 1 skipped; 183. After ERP-DEV-034: backend **753 passed, 1 skipped** (new `test_dealer_transactions.py`, 20 tests); frontend **187 passed** (`settlementRules.test.ts`); type-check + build pass; `alembic check` clean; single head `c9e5a1f3d7b2`. Migration on a scratch copy of the owner's database: upgrade, downgrade, re-upgrade; all 33 existing tables byte-identical after each step; dealer balances unchanged; `integrity_check` ok; no FK violations. Manual UI check on that copy: add (Oldest First, conversion, split payment, metal by purity), view, edit (version 2), cancel; ledger post / reversal / replacement / reversal; balance restored | — |
| **Integration branch after PRs #3–#6** (`5b7671b`, 2026-12-09) | Backend **785 passed, 1 skipped** (both feature suites kept); frontend **195 passed**; type-check + build pass; single head `c9e5a1f3d7b2`; `alembic check` clean on a fresh database. Owner's database migrated to this head: reconciliation passed (33 existing tables identical, dealer balances unchanged); the seed added only the 4 new permissions and a second run on a copy changed nothing | — |
| **Sales Stage 2** (`feature/inventory-cost-sale-price`, 2026-12-11, merged as PR #10) | Baseline 785 passed, 1 skipped; 195. After Stage 2: backend **799 passed, 1 skipped** (new `test_inventory_costing.py` 13 tests, `test_inventory_cost_migration.py` 1; 6 existing tests updated to the approved Sale Rate / read-only Purchase Piece Price behaviour, 19 Piece tagging payloads given a Sale Piece Price); frontend **201 passed** (`purchaseValue.test.ts`, `assetEdit.test.ts` extended); type-check + build pass; single head `d2f7b4a9c1e6`; `alembic check` clean. Migration on a scratch copy of the owner's database: 14 pieces allocated, 5,280.00 in total, 0 Not Available, 12 Piece Rates carried over as Sale Rates; purchases, lines, ledger, dealer balances, Tag Numbers and Piece Rates unchanged. Manual UI check on a fresh scratch database: tagging preview 1,135.32 / 756.88 (owner example), Sale Rate saved as Total Amount, Piece line refused without a Sale Piece Price then tagged at 500 (Purchase Value 350), Gross Wt edit 4 → 3 g recalculated 756.88 → 567.66 with a history entry, an employee with only `inventory:read` sees no Purchase Value (list, details, history) | — |
| **Sales Stage 3** (`feature/sales-core`, 2026-12-11, merged as PR #11) | Baseline (Stage 2) 799 passed, 1 skipped; 201. After Stage 3: backend **830 passed, 1 skipped** (new `test_sales.py` 30 tests, `test_sales_migration.py` 1; `test_list_filters_and_paging.py` updated: `status=sold` is now valid); frontend **209 passed** (new `saleRules.test.ts` 8); type-check + build pass; single head `e3b9d5a7c2f4`; `alembic check` clean; Final Amount checked for every paisa up to the cap on three subtotals, both supplies. Migration on a scratch copy of the owner's database: 7 new tables empty, every existing row identical (old columns compared), 14 pieces still `in_stock`; the copy's Tax Master has exactly one CGST / SGST "Sale" and one IGST "Sale_Others" row, and Silver has the Receipt HSN 711311. Manual check on that copy (API and browser): calculated coin 156.84/g × 10 g = 1,568.40, bill 2 % discount 37.37, GST 27.47 + 27.47, total 1,885.97, exchange 602.88, due 783.09 (browser preview identical to the server); Final Amount 400 inter-state, IGST 11.65; dealer bill moved the dealer balance by the 312.00 due; cancel after delivery with refund (balance back to 0, pieces sellable again, asset history Sold / Returned to stock), cancel keeping 100.00 as dealer credit; A4 and A5 print with CANCELLED mark; print settings saved (version 1) | — |
| **Sales Stage 3, owner feedback** (2026-12-12, decisions A–G and small fixes, merged as PR #11) | Before: 830 passed, 1 skipped; 209. After: backend **841 passed, 1 skipped** (new `test_piece_charges.py` 7 tests, `test_sales.py` 3 (excess paid out, due date, customer financials), `test_inventory_cost_migration.py` 1; `test_sales_migration.py` extended; inventory and dashboard tests updated as on Stage 2; the weight-piece edit refusal no longer says "bought at a Piece Rate"); frontend **217 passed** (`pieceCharges.test.ts`, `assetCompare.test.ts`, due-date rules in `saleRules.test.ts`, `assetEdit.test.ts` updated); type-check + build pass; single head `e3b9d5a7c2f4`; `alembic check` clean. Scratch copy of the owner's database rebuilt and migrated to head: 14 pieces got Sale MC Type / Sale Wastage copied; purchases, lines, dealers and the dealer ledger identical to the copy; existing pieces' purchase MC / wastage unchanged. API check: excess 6,351.00 paid out by UPI (no credit), refused without a mode; due date refused when missing and before the bill date, saved 11-01-2027; cancel refused until the payout is confirmed paid back, then recorded; customer financials 2 bills / 721.00 / Txn −6,251.00 → after cancel 1 / 412.00 / 100.00, Debit 312.00. Browser check: tagging (10 g → Total P.MC 20.00, Purchase Value 1,620.00, Rate/g 160.00), asset Purchase vs Sale, Add Sale (no Item Type, excess choice, Due Date default), bill view Due Date, A4 portrait invoice with Due Date | — |
| **Integration branch after PRs #8–#11** (`e60353d` = merged `d712362`, 2026-12-12) | Backend **858 passed, 1 skipped** (5 min 13 s; new `test_purchase_purity_costing.py`, `test_sales_purity_correction.py`); frontend **221 passed** (10 s); type-check + build pass (19 s); single head `b5d7f9a1c3e6`; `alembic check` clean; upgrade / downgrade / upgrade reconciled on a scratch copy of the owner's database |
| **Test optimisation** (`chore/development-optimization`, 2026-12-12, uncommitted at the time) | Backend **858 passed, 1 skipped** in 4 min 45 s (pytest 279.9 s, was 313.5 s; §11); no frontend change (CI on `56fa370`: 221 passed, build passed) |
| **Sales Stages 4–5** (`feature/sales-completion`, 2026-12-12, uncommitted at the time) | Module tests on the Stage 5 code: backend **110 passed** (`test_sales.py`, `test_sales_edit.py`, `test_sales_purity_correction.py`, `test_sales_stage4.py`, `test_dealer_sale_settlement.py` 9, `test_dashboard.py`, `test_dealer_transactions.py`, `test_dealer_ledger.py`, every `test_*migration*.py` incl. the new `test_dealer_sale_settlement_migration.py`); `test_sales.py::test_dealer_bill_posts_to_the_dealer_ledger` updated (a dealer bill now appears as one Receive row; other rows unchanged); frontend **224 passed**; type-check + build pass; single head `c3e7a9d5f1b4`. Migration on a scratch copy of the owner's database: upgrade, downgrade (identical objects and data), re-upgrade; integrity and foreign keys clean. Scratch database: 14 business tables identical across the upgrade. Manual check (API and browser): dealer bill 824.00 with 100 paid → Receive row 724.00 Dr; Receive 300 cash → due 424.00, bill page and settlement link; mixed Receive (money 300 + 1.355 g at 156.50) over two bills → 412.00 paid / 324.00 due; bill cancel refused naming the transaction; edit → ledger `dt_amend_rev` / `dt_amend`; cancel → amounts due back; `dealer_settled` = allocations and dealer balance = Σ remaining after every step; dashboard Payments received 1,100.00 incl. 300.00 through Dealer Transactions. Full backend suite: left to CI | macOS, scratch databases only |
| **Sales Stages 4–5 release** (PR #15 → `24a54b6`, release PR #16 → `master` `6f2665f`, 2026-12-12) | CI on PR #15's final revision `247cc8d` (run 48949794295), on the integration push and on PR #16 (runs 48950567473, 48950599969; same tree): backend **880 passed, 1 skipped**; one head `c3e7a9d5f1b4`; fresh upgrade + `alembic check` clean; frontend **224 passed**; build pass. The first CI run failed one test (`test_concurrent_settlements_and_bill_cancel`: its reconcile helper applied the active-bill rule to a bill the cancel had won); fixed in the test only, with exact allocation / posting counts for every race outcome. Owner's database migrated after a verified backup; reconciliation and a read-only smoke test passed | GitHub Actions; owner's database (migration only, no test data) |
| **Sales enhancements ERP-DEV-065–076** (`feature/sales-enhancements`, 2026-12-12; CI green on PR #19 and on release PR #20 — backend tests and migrations, frontend tests and build) | Module tests of the affected modules (every `test_purchase*`, `test_purchases`, `test_gm_*`, `test_non_tag_entry_validation`, `test_receipt*`, `test_dealer*`, `test_inventory*`, `test_piece_*`, `test_tagging*`, `test_sales*` incl. the new `test_sales_enhancements.py` (7) and `test_sales_enhancements_migration.py`, `test_dashboard`, `test_qa_regressions`, `test_duplicate_invoice`, `test_employees`): **711 passed, 4 failed, 1 skipped**. Two failures were this change: `test_piece_charges.py` (expected the superseded pricing; updated to ERP-DEV-068) and the test employee lacking a joining date (fixed); both re-run green. Two are **pre-existing order dependencies** of that custom file order, reproduced on the unchanged `f714e62` in a temporary worktree (`test_purchases.py::test_receipt_no_is_the_reference`: fixed invoice `INV-CHANGED` collides; `test_employees.py::test_second_employee_sequence_increments`: employees created by `test_qa_regressions` first); both pass in CI's alphabetical order. **Fixed as ERP-DEV-078** (tests only): the first came from the file being collected twice (`tests/test_purchase*.py tests/test_purchases.py`) with a fixed invoice number on a shared dealer, now unique; the second assumed the global employee sequence started at 1, now checks that two employees get consecutive numbers. Re-run in the failing orders: `test_qa_regressions` → `test_duplicate_invoice` → `test_employees` → `test_purchases` ×2 = 65 passed; `test_purchase*.py test_purchases.py` = 313 passed. Frontend **230 passed**; type-check and build pass. Migration: fresh-database template, upgrade / guarded downgrade / downgrade / re-upgrade (migration test); on a scratch copy of the owner's database: upgrade, `alembic check` clean, 44 tables identical apart from the new columns and the revision row, integrity and foreign keys clean, single head `d8e2f4a6b1c3`. Scratch walkthrough (in-process API on that copy): historical bills unchanged; Bill % 2 % on 600.00 → 12.00 shared 6.00 / 6.00; own-product exchange 294.00 × 90 % = 264.60, piece back in stock, original bill locked; edit added a piece at 160 (Rate/g 148.00) keeping the other line and the header rate 156.50; exchange bill cancelled → piece sold again; Dealer Transaction row at its own rate 150 (header 156.50); dealer balance = Σ remaining, customer balances = Σ ledger, piece status = active lines, bill markup = Σ line markups  Visual QA (2026-12-12, isolated API :8001 + frontend :5174 on a migrated scratch copy, QA-only users): Credit Days ↔ Credit Date both ways; auto Sale Wastage 20 % on a Silver Articles tagging; purity-point price 70+10+20 → 156.50/g, 1,715.00; Employee required and changed by Edit Bill; Edit Bill only on active bills; Bill % 2 shared 34.30 / 6.00; edit added a piece at 160 → 1,750.00 with the other lines unchanged; invoice prints one rate line per rate; Purchase ID link; Our Product lookup (sold for 1,680.70) → 90 % = 1,512.63, same Tag Number back in stock, "Taken back" in Sold Items, original bill cancel / item removal / discount change refused, resale, then exchange-bill cancel refused; Dealer Transaction rows at 150 and 160 → 460.00; dashboard exchange card now reports own products apart and reconciles; a user without `sale:edit` / `sale:view_cost` / `purchase:read` sees no Edit Bill, no cost or markup, and a plain Purchase ID (API 403 on edit and cancel) | macOS, scratch databases only |
| **Code optimisation ERP-DEV-059–064** (`chore/code-optimization`, 2026-12-13, uncommitted at the time) | CI on `71c9ead` had failed with 8 tests: its run started at 00:36 IST while the machine date was still the previous UTC day, and some tests and the tagging / enrolment dates used the machine date instead of the shop's business date. After the fix, the whole backend suite with the machine clock forced behind IST (`TZ=Etc/GMT+12`): **915 passed, 1 skipped**; `test_inventory.py` + `test_inventory_edit.py` after the last change 39 passed; frontend **231 passed**, type-check and build pass. Old and new code return byte-identical responses on the benchmark database (Dealer outstanding, inventory export page, customers, dealers). **Then** (2026-12-13/14, independent venv and `node_modules` in the worktree, upgraded dependencies): auth, RBAC, uploads, employees, sales, dashboard and type-ahead tests **132 passed** (also 132 passed in a trial venv with FastAPI 0.133.0, Starlette 1.3.1 and Pillow 13.0.0, not adopted); ERP-DEV-082 dashboard tests 12 passed; `test_business_date.py` 4 passed with `TZ=Etc/GMT+12`; frontend **231 passed**, type-check and build pass, initial JavaScript 1,342 kB (gzip 424 kB). Browser QA on scratch servers (ports 8001 / 5174, copy of the benchmark database): login, protected routes and return after sign-in, 21 lazy routes, direct access and refresh, Sales list / bill / invoice, Dealer Transaction view, Excel export, Dashboard markup shown for Admin and hidden for an `inventory:read` user without `sale:view_cost` | Worktree, scratch databases |
| **Security remediation ERP-DEV-016** (`chore/code-optimization`, 2026-12-15) | Pillow 13, FastAPI 0.133, Starlette 1.3.1, pytest 9 in the worktree's own venv: targeted backend tests **205 passed** (auth, uploads, employees, errors, sales, dashboard, type-ahead, dates, list paging, purchase lifecycle and terminal state, inventory, Dealer Transactions); OpenAPI and runtime responses compared old vs new; the owner's 2 stored images decode. Frontend **235 passed** (3 new navigation-guard tests), type-check and build pass, initial JavaScript 1,342 kB (gzip 424 kB). Browser re-check on scratch servers: backslash and slash-run links stay in the app, return to the requested page after sign-in, JPEG / PNG / WebP upload, download and range, invalid image refused, invoice. Full backend suite: CI on the PR | Worktree, scratch databases |
| **Release CI and owner smoke test** (2026-12-15) | CI on PR #23 (`6af17a7` merged with `71c9ead`, started 01:03 IST while UTC was still the previous day), on release PR #24 and on the integration branch `2729b3a`: backend **919 passed, 1 skipped**, one Alembic head, a fresh database upgrades and matches the models; frontend **235 passed**, type-check and build pass. After synchronising the owner's application: read-only smoke test with the owner signed in passed (login, Dashboard with Expected MC Markup for Admin, Purchases 5, Inventory 18 in stock, Sales 5 bills and all 5 invoices, Add Sale context dated 2026-12-15 (shop date, UTC still 2026-12-14), Sold Items 6, Pending Payments 2, Dealer Transactions 5 and dealer outstanding, customers, dealers, rates, unknown route, 401 without a token); customer balance −2,395.95 and dealer balance 5,675.00 / 5.000 g unchanged. The markup-hidden case is not shown on the owner's database (its only user is Admin); covered by `test_dashboard.py` and the scratch browser QA | Owner's database (read-only) |
| **Purchase Return ERP-DEV-085** (`feature/purchase-return`, 2026-12-16, uncommitted) | Affected modules (28 files: dealer transactions, dealer ledger and balance, dealer sale settlement, inventory, costing, editing, tagging ×4, purchases ×6, sales ×4, dashboard, permissions, GM limit, `test_purchase_returns.py` 27, `test_purchase_return_migration.py` 2, sales-enhancements migration): backend **417 passed, 1 skipped**; frontend **240 passed** (5 new `returnRules`); type-check + build pass; single head `a9c4e6f8b2d5`; `alembic check` clean; upgrade → downgrade → upgrade on a scratch copy of the owner's database with unchanged row counts. Manual QA on a scratch database (API :8001, UI :5174): multi-dealer scan with ✓ / ✗, lot return of untagged goods, Metal + Value and Value with an agreed amount, preview, submit, Print All, list totals, edit (dealer lock, new version), Receive on the note then remark-only, cancel restoring stock, cost and balances; ledger reconciled. **2026-12-17** (terminology, historical-purchase receivable, races, Transactions tab): 9 files (`test_purchase_returns.py` 31, `test_purchase_return_migration.py`, `test_dealer_ledger_history.py` 5, dealer ledger / current balance / sale settlement / transactions / dealers, `test_sales.py`) **140 passed**; frontend **243 passed**; build pass; one head. Manual QA on the scratch database: Transactions tab totals and running balances reconcile to the Current Balance, type filter keeps complete-ledger balances, Reset; Purchase ID Return → Entire Purchase selects every returnable item and D2 still refuses Pure Weight. **2026-12-17 review** (restored-piece re-sequencing fix, amended-Receive release, type + period closing): `test_purchase_returns.py` 33 + `test_dealer_ledger_history.py` 5 = **38 passed**. Full regression: CI on the PR |
| **Old Silver Process ERP-DEV-087** (`feature/old-silver-process`, 2026-12-17, uncommitted) | `test_old_silver_process.py` **13 passed** (statuses, uniqueness and release, idempotent create, melting add / reverse, exact receipt allocation, close-line remainder, void reopen, no cancel / no Purchase Return once tagged, dealer metal atomic with remark-only no-op, Pay refused without stock, unsafe Receive cancel refused, historical transactions never move metal, opening once, adjustments, permissions, dashboard); migration test 1 passed; affected modules (33 files) **382 passed, 1 skipped**; frontend **250 passed** (4 new `oldSilverRules`); type-check + build pass; single head `e7b3d9f1a5c8`; upgrade → downgrade → upgrade on a scratch copy of the owner's database. Manual QA on that copy (API :8002, UI :5175): melt → process (4.350 g of 5.000 g = 87 %, loss 0.650 g) → stock 4.350 g → cancel (stock 0, item released) → retag through a receipt: two 2.500 g pieces at 352.13 + 352.12 of 704.25, receipt Completed and not cancellable, piece view without dealer, dashboard card. Test databases seed 100,000 g of stock (`tests/_metal_stock.py`) so existing metal-paying tests keep passing |
| **Reporting and Expenses ERP-DEV-088** (`feature/reporting-expenses`, 2026-12-18) | `test_expenses.py` **14 passed**, `test_reports.py` **6 passed**, migration tests + `test_dealer_transactions.py` **31 passed**, `test_permission_errors.py` + dashboard **15 passed**; one Alembic head `c4f8a2e6d9b1`. Frontend `npm test` **256 passed**, `npm run build` passed. Scratch copy of the owner's database: upgrade → downgrade → upgrade OK, 50 existing tables identical, permissions 51 → 57; browser check of Expenses (split payment, mismatch refusal, edit history) and all five reports; dealer ledger matched Dealer Details for every dealer; P&L matched the bills table. Full backend suite on `263d77b` (2026-12-19, macOS): **996 passed, 1 skipped**. CI on PR #31: backend tests and migrations, frontend tests and build all passed | Pending: owner review and merge; owner's database not migrated |
| **Reporting Phase 2 ERP-DEV-089** (`feature/reporting-phase2`, 2026-12-19, uncommitted) | `test_reports_phase2.py` **8 passed** (Day Book sources, payment dates, refunds, cancelled expenses, cash filter and per-source permission; customer outstanding vs ledger and ageing; dealer payable / receivable apart and open items reconciling with the balance; stock vs dashboard, cost hidden without `sale:view_cost`, sold pieces leaving stock; bill rows vs Sales report, Employee Sales and P&L monthly totals reconciling, no division by zero; purchase rows vs report; Shop Metal closing and Old Silver Register reconciling; every new endpoint refused without permission). With `test_reports.py`, `test_expenses.py`, `test_dashboard.py`, `test_permission_errors.py`, `test_dealer_transactions.py` and the migration test: **65 passed**; one Alembic head `c4f8a2e6d9b1` (no migration). Frontend `npm test` **258 passed** (`reportRules.test.ts`: Yesterday / This week / Custom, chart bars), `npm run build` passed. Manual QA on a scratch copy (API :8001, web :5174): every report endpoint 200; all 12 report pages and the Expenses list load without errors; Day Book, P&L and Stock figures match the backend checks. Full backend suite **1004 passed, 1 skipped** (2026-12-19; the first run found two test-only issues, fixed: a Cash and Carry purchase showed outstanding 0.00 instead of none, and the reconciliation check now covers the test's own dealers) |
| **Owner's review ERP-DEV-091** (`feature/reporting-phase2`, 2026-12-20, uncommitted) | Full backend suite **1010 passed, 1 skipped** (6:26); `npm test` **263 passed** (new `printDocument.test.ts`, Return/Exchange label); `npm run build` passed. Checked in the browser on a fresh scratch database (seed login): expense form (Subcategory required), Action menu (View / Edit / Cancel), Settings menu, PDF document of the Expenses list, report print header, Credit details tab. Dealer Ledger Account (point 7): `test_reports.py` **7 passed** (statement brought forward → closing, matches Dealer Details, next period starts from the closing, 422 / 403); `npm test` **267 passed** (`ledgerStatement.test.ts`); page and printed document checked in the browser on the scratch database. Not checked: the printed page on paper, the owner's data |
| **Owner's second review ERP-DEV-091** (`feature/reporting-phase2`, 2026-12-20, uncommitted) | Full backend suite **1022 passed, 1 skipped** (7:06; new `test_list_sorting.py`: every list screen column sorts both ways on the server, cost columns refused without `sale:view_cost`, balance and count sorts follow the values); `npm test` **271 passed** (new `tableSort.test.ts`); `npm run build` passed. Browser check on a scratch database: Expenses (Date Entered first, sort, gear menu), Dealer list (gear menu, sortable headers), Day Book (report sort over all rows), Stock Purity tab (Product type column). Not checked: the owner's data, large lists (sorting a report reads every matching row). |
| **Server-side sorting ERP-DEV-091** (`feature/reporting-phase2`, 2026-12-20, uncommitted) | Targeted: affected modules (reports, reports phase 2, expenses, old silver process, dealer ledger and history, customers, dealers, employees, inventory, purchase returns, list sorting) **287 passed, 1 skipped**; `test_list_sorting.py` 28 passed (every paged report and list column sorts both ways on the server; report cost columns refused without `sale:view_cost`; sorted pages cover every row once with empties last and unchanged totals; dealer ledger sort keeps each entry's running balance, brought forward, totals and closing). `npm test` **271 passed**; `npm run build` passed. Synthetic data (5,000 expenses, isolated scratch database): sorted page 34–54 ms vs 617 ms to read every row as before; 100 pages of 50 sorted by Bill No: every row once, empties last. Full regression: CI. |
| **Dealer bill credit ERP-DEV-090** (`feature/reporting-phase2`, 2026-12-19) | `test_dealer_bill_credit.py` **2 passed** (cancelled bill credit 203.16 listed, Receive / over-credit / other dealer / no-credit refused, paid in money then metal, amend and cancel bring it back; exchange excess credit settleable, bill cancel and amount-changing edit refused while settled); `test_dealer_bill_credit_migration.py` **1 passed** (upgrade keeps rows, checks accept `sale_credit` only with its bill, downgrade refused while used, down → up); `test_reports_phase2.py` now requires Unexplained 0 for **every** dealer. Migration tests **4 passed**; one Alembic head `b6d2e8f4a1c7`; scratch copy of the QA database upgrade → downgrade → upgrade OK (integrity ok, no FK violations, allocations unchanged). Frontend `npm test` **259 passed**, `npm run build` passed. Full backend suite **1007 passed, 1 skipped** (2026-12-19, macOS); dealer / report files rerun after a final cleanup: **40 passed** | Pending: owner review; owner database not migrated |
| **WhatsApp PR #48 CI ERP-DEV-097** (`feature/whatsapp-integration` at `511cedb`, 2026-12-23) | GitHub Actions: Detect code changes, **Backend tests and migrations** (9 min), **Frontend tests and build**, **Tag printing on PostgreSQL** (with the WhatsApp test files added to that step) all **passed**; the PR merges cleanly. This is the commit's full release-level result (CLAUDE.md §12) | CI |
| **WhatsApp phase 6 checkpoint ERP-DEV-097** (`feature/whatsapp-integration` at `ea22747`, 2026-12-23) | Full backend suite **1731 passed, 4 skipped** (24 min 57 s; the 4 skips are PostgreSQL-only tests: row locks and TRUNCATE, run in CI; no WhatsApp test skipped, the real-Chromium render tests ran); `npm test` **405 passed**; `npm run build` passed; `alembic heads` one head (`e5a2c8f1d7b3`); integration branch unchanged since `15fe655` (nothing to merge). PostgreSQL run: in CI at the pull request | This PC |
| **WhatsApp phase 5 ERP-DEV-097** (`feature/whatsapp-integration`, `9f48ddf`, 2026-12-23) | `test_whatsapp_send.py` **21 passed** (3 new: History list, filter, sort, counts, period 422, rights 403; sent PDF, rights, 410 after 90 days, 404 before rendering; bill changed since sent); `npm test` **405 passed** (`whatsappSendRules.test.ts` 4 new); type-check clean. Browser walkthrough on a throw-away database in the scratchpad with a local fake Meta and real Chromium: send with the pre-ticked mobile (saved), the bill tag and Send again, an invalid number, a refused number (131026 shown), Change number and send (PDF reused), `?whatsapp=1` opening and not opening, resend view, WhatsApp History with filter. Nothing sent outside the PC. Full regression not run (phase 6 checkpoint) | This PC |
| **WhatsApp phase 4b ERP-DEV-097** (`feature/whatsapp-integration`, `eb09dfe`, 2026-12-23) | `test_whatsapp_webhook.py` **7 passed** (off = 404; handshake; unsigned / wrong signature / altered body 403; over 1 MB 413; forward-only statuses and replays kept once; out-of-order reports; late failure 131026; unknown message, other business number, incoming messages, unreadable body); all seven WhatsApp test files together: **87 passed**. Reports signed in the test with a test secret; nothing sent. PostgreSQL run: in CI only. Full regression not run (phase 6 checkpoint) | This PC |
| **WhatsApp phase 4 ERP-DEV-097** (`feature/whatsapp-integration`, `02ac477`, 2026-12-23) | `test_whatsapp_send.py` **18 passed** (Meta via `httpx.MockTransport`, fake renderer: happy path and request body, idempotency and one in flight, refusals, number sources and saving, upload retries, 7 send outcomes, not-sent and throttled repeats, acknowledged retry, cancel / switch-off after the request, render failures, crash recovery, expired upload); all WhatsApp test files together with `test_customers.py` and `test_customer_mobile.py`: **113 passed**. No real message sent. PostgreSQL run: in CI only. Frontend unchanged. Full regression not run (phase 6 checkpoint) | This PC |
| **WhatsApp phase 3 ERP-DEV-097** (`feature/whatsapp-integration`, `b0cef74`, 2026-12-23) | `test_whatsapp_render.py` **11 passed** (tickets, endpoint, revisions, expiry, request gate, output checks; 2 drive real headless Chromium against a local stand-in page); all WhatsApp backend tests **59 passed**; `npm test` **401 passed**; `npm run build` passed. Manual: throw-away copy of the scratch database, own API 8012 + Vite 5185: bills S2627-00005 and S2627-00001 rendered to one-page A4 PDFs (~70 KB, 3–7 s); the API log shows only the two `POST /api/whatsapp/render` calls. PostgreSQL run of the render tests: in CI only. Full regression not run (phase 6 checkpoint) | This PC |
| **WhatsApp phase 2 ERP-DEV-097** (`feature/whatsapp-integration`, `aacef3d`, 2026-12-23) | `test_whatsapp_numbers.py` **6** + `test_whatsapp_settings.py` **19**: **25 passed**; `npm test` **401 passed** (new `whatsappNumberRules.test.ts`); `npm run build` passed; browser check on a throw-away database (Add Customer → number saved after creation; profile change with history; New Customer dialog on Add Sale refuses a foreign mobile as "Same as mobile", records No WhatsApp, Add Sale picks the customer; field and profile tab shown with WhatsApp not configured). No migration. Full regression not run (phase 6 checkpoint) | This PC |
| **WhatsApp phase 1 ERP-DEV-097** (`feature/whatsapp-integration`, `5f99a6f`, 2026-12-22) | `test_whatsapp_phone.py` 23, `test_whatsapp_settings.py` 19 (Meta replaced by `httpx.MockTransport`), `test_whatsapp_migration.py` 3: **45 passed**; `test_repairs_tray_migration.py` + `test_product_orders_migration.py` **3 passed** (head check now names the current head); `alembic heads` one head, upgrade → downgrade → upgrade and `alembic check` clean on a throw-away file; `npm test` **397 passed**; `npm run build` passed; Settings screen checked in the browser on a throw-away database. Full regression not run (at the phase 6 checkpoint) | This PC |
| **PR #41, integration branch → `master`** (`a7b0121`, 2026-12-22; GitHub Actions, automated only) | Backend **1621 passed, 4 skipped** (the four need PostgreSQL); PostgreSQL job **338 passed, 1 skipped** (a SQLite-only test); frontend tests and production build passed; exactly one Alembic head, `b3f9d1e7c5a2`. The same results on PR #35 and on the integration branch push. Automated results are not physical acceptance: Tag Printing P6 and coupon printing on paper are not tested |
| **Coupon Code joined with Product Orders ERP-DEV-094** (`feature/coupon-code`, merge of the integration branch `13e38fd`, 2026-12-22) | Full backend suite (103 files, seven parallel parts): **1620 passed, 1 failed, 4 skipped**; the failure was the Product Orders migration test expecting its own revision as the head, updated for the merge revision `b3f9d1e7c5a2`, then `test_product_orders_migration.py` and `test_coupons_migration.py` 3 passed. New `test_never_on_a_product_order_bill`. Frontend 375 passed, build passed. One Alembic head; empty database upgraded and equal to the models; a database at `a8d3f6c1e9b5` (the shop's) upgrades to the head; a copy of the test copy stepped back past the merge and forward. Browser, scratch server: Add Sale shows the coupon entry, an order's delivery page does not; Product Orders opens. The four skips need PostgreSQL. |
| **Coupon Code phase 14 ERP-DEV-094**, the owner's trial (test copy, `0ca296e`, 2026-12-22) | Done by the owner in the browser, then compared with the saved records (read only): lot `CL003` 100 generated, 40 printed, 60 cancelled; coupon 1 used on `S2627-00004` (3,450 − 500, total 3,038.50), refused on a second bill, bill cancelled with ₹2,000 refunded, used again on `S2627-00005` (12,400 − 500, total 12,257.00). Lot, bills, ledger, item stock and both uses (first reversed) agree; no full code in the audit log. One difference from the steps: `S2627-00005` was saved unpaid instead of paid in full, and its 12,257.00 is on the customer's balance. The payment part of the form is unchanged by this module; coupon bills 2, 3 and 4 kept their payments. Not checked: paper. |
| **Coupon Code phase 13 ERP-DEV-094** (`feature/coupon-code`, `9f06e63`, 2026-12-22) | **Full backend suite 1582 passed, 4 skipped** (all 101 files, seven parallel parts with their own SQLite files, 9:24); the four skips need PostgreSQL. New `test_coupons_journey.py` 6: 100 generated, 40 printed, 60 cancelled, one used, refused, bill cancelled, used again, with counts, bill, ledger and reports checked at every step; both halves of an edited lot; a reprinted coupon; three cases of two people at the same moment. One Alembic head `d4b8f1c6a3e9`; an empty database upgrades to it and equals the models. Frontend unchanged since `6d9dcbf` (359 passed, build passed there). **GitHub, PR #35 at `cd41e53`: all checks green.** First PostgreSQL run of the coupon module: both migrations upgrade an empty database and equal the models; 337 passed, 1 skipped (a test of the SQLite write lock). Full suite there 1582 passed, 4 skipped; frontend tests and build passed. |
| **Coupon Code phase 12 ERP-DEV-094** (`feature/coupon-code`, 2026-12-22; read only, no migration, no Sales or Reports change) | New `test_coupons_reports.py` 7 (the report equals the coupons of a mixed lot counted one by one; paging, sorting, totals; bills, customers and codes hidden without permission; query count does not grow); `test_coupons.py` 40, `test_coupons_redemption.py` 35, `test_coupons_printing.py` 18, `test_coupons_schema.py` 2, `test_permission_errors.py` 7, `test_smoke.py` 7: **116 passed** (SQLite). `npm test` **359 passed**; `npm run build` passed. Browser check on a scratch database as Admin and with `coupon:read` only; Excel download run. Not run: PostgreSQL, the full backend suite, PDF and paper. |
| **Coupon Code phase 11 ERP-DEV-094** (`feature/coupon-code`, 2026-12-21; no migration, no Sales or frontend change) | `test_coupons_redemption.py` 35 (new: refused codes recorded; every action recorded, no full code in the audit log), `test_coupons.py` 40 (new: no address left out of the refusal test; Employee role has none of the nine), `test_coupons_printing.py` 18, `test_coupons_schema.py` 2, `test_permission_errors.py` 7, `test_smoke.py` 7: **109 passed** (SQLite). Browser check on a scratch database with two limited users. Not run: PostgreSQL, the full backend suite, the frontend suite (no frontend file changed). |
| **Coupon Code phase 10 ERP-DEV-094** (`feature/coupon-code`, 2026-12-21; no migration, no Sales server change) | `test_coupons_redemption.py` 33 (new: who sees the bill's coupon; every report figure moves as for the same discounts typed by hand), `test_coupons.py` 39, `test_coupons_printing.py` 18, `test_coupons_schema.py` 2, `test_permission_errors.py` 7, `test_smoke.py` 7: **106 passed** (SQLite). `npm test` **358 passed**; `npm run build` passed. 24 invoice variants without a coupon rendered before and after: identical. Browser check on a scratch database (saved bill, invoice, cancelled, line-discount and plain bills). The Sales server suites were not repeated: no Sales server file changed since the phase 9 run. **Not run**: PostgreSQL, the full backend suite, printing on paper |
| **Coupon Code phase 9 ERP-DEV-094** (`feature/coupon-code`, 2026-12-21) | Coupons: `test_coupons_redemption.py` 31, `test_coupons.py` 39, `test_coupons_printing.py` 18, `test_coupons_schema.py` 2, `test_coupons_migration.py` 2: **92 passed** (SQLite). Sales regression (sales ×5, dealer sale settlement, dealer bill credit, dashboard, reports ×2, list sorting): **139 passed**. Permissions, smoke, old silver, dealer transactions and ledger, inventory edit, expenses, customers: **107 passed**. The other 15 migration files: **30 passed**. Before / after recording of 42 answers and stored rows and 850 SQL statements of bills without coupons: identical but for one coupon read on two line-discount operations. `npm test` **357 passed**; `npm run build` passed; one head `d4b8f1c6a3e9`. Browser check on a scratch database (apply, refusals, save, plain bill, cancel). **Not run**: PostgreSQL (CI only), the full backend suite |
| **Coupon Code phases 1–8 ERP-DEV-094** (`feature/coupon-code`, 2026-12-21) | `test_coupons.py` 39, `test_coupons_printing.py` 18, `test_coupons_schema.py` 2, `test_coupons_migration.py` 1: **60 passed** (SQLite). Related: every other migration test, `test_sales.py`, `test_list_sorting.py` **105 passed**; `test_tag_print_config.py`, `test_permission_errors.py`, `test_smoke.py` **66 passed, 1 skipped**. `npm test` **354 passed**; `npm run build` passed; one head `a7e2c9f4b1d6`. Browser check on a new scratch database (API :8001, web :5174) with the print dialog stubbed. **Not run**: PostgreSQL (CI only), the full backend suite, printing on paper |
| **Owner's manual acceptance** | **Passed** in all scenarios (2026-12-13) | Owner, on the released application |

No backend test may be skipped in CI (`backend/ci/expected_skips.json` is empty). Any skip or failure is new and must be investigated.

## 2. Backend tests (`backend/tests/`)

- **Framework:** pytest + pytest-asyncio (`pytest.ini`: `asyncio_mode = auto`, session-scoped event loop). There are no
  separate unit and integration folders. Most tests are **API-level integration tests** that call the real FastAPI app
  through `httpx` (fixture `client`) and sign in as the seeded admin (fixture `admin_token`). A few call service functions
  directly.
- **`admin_token`** comes from one real login per session, reused by every test that only acts as the admin, and
  renewed after half the token lifetime (2026-12-12). Every other user logs in inside its own test, and the
  authentication and RBAC tests call `/api/auth/login` themselves.
- **Isolation (`conftest.py`, `_pg_target.py`):** every run makes **databases of its own** on the test server (§4), with random names, and removes
  them at the end, so runs at the same time never meet. `STORAGE_DIR` is a temporary folder. The schema is created and the seed run once
  per session. The run stops when its address is that of an ERP. Your databases and uploads are never touched.
- **Short codes** and other unique values come from `_unique.uniq()`, a counter that cannot repeat. Random short codes
  used to clash now and then.
- **Helpers:** `_idem.py` (a fresh `Idempotency-Key` per tagging call), `_nontag.py` (valid Non-Tag Entry references),
  `_required.py` (mandatory master fields), `_pg_target.py` (the test server and its safety gate), `migration_db.py` (Alembic runs
  and per-test databases for the migration tests, see §5), `_clock.py` (a fixed day and hour for tests that would differ after midnight).
- **Coverage map:** which test file covers which rule is listed per rule in [BUSINESS_RULES.md](BUSINESS_RULES.md), and for
  purchases in [PURCHASE_MODULE.md §11](PURCHASE_MODULE.md#11-tests).
- **Concurrency tests** (`test_purchase_concurrency.py`, `test_inventory_void_concurrency.py`, the race tests in
  `test_duplicate_invoice.py`, `test_gm_weight_limit.py`, `test_daily_base_rate.py`) run real parallel requests. Some include a
  "control" test that removes the lock to prove the race is real. A control test is **expected** to show the anomaly.

## 3. Frontend tests (`frontend/tests/`)

Node's built-in runner. `npm test` (`tests/run.mjs`) compiles `tests/` with `tests/tsconfig.json` into `.test-build/` and runs
**every** `*.test.ts` and `*.test.tsx` it finds, so a new file needs no registration. It fails if a file runs no test or a
test is skipped. The tests cover the **pure rule modules** (no browser, hardly any React rendering).

When a backend rule is mirrored in the frontend (e.g. `purchaseRules.ts`), test both sides with the same example numbers.

## 4. PostgreSQL, everywhere the same (owner 2026-12-30)

The ERP, every test, GitHub and the server package run on **PostgreSQL 17.12** with the same settings of a new database (UTF-8, built-in locale
`C.UTF-8`). The version stands in one place, `backend/app/core/postgres.py`; `test_postgres_version.py` compares the GitHub files and the
server package with it, and an ERP does not start on another main version.

**Once on each computer** ([LOCAL_DEVELOPMENT_SETUP.md §1](LOCAL_DEVELOPMENT_SETUP.md#1-prerequisites)): `python -m tools.database setup-tests` makes the
user and the database of the tests and writes their address into `backend/tests.env` (ignored by Git). After that `pytest` needs nothing more.
Instead of the file, two variables can be set; the guard refuses everything that is not clearly a test database:

| Variable | Meaning |
|---|---|
| `TEST_POSTGRES_URL` | `postgresql+asyncpg://…` of a **dedicated, throw-away** database with `test` in its name |
| `TEST_POSTGRES_CONFIRM_WIPE` | Must equal that database's name (explicit consent to wipe it) |
| `TEST_POSTGRES_ALLOWED_HOSTS` | Comma-separated hosts allowed besides the loopback |

SQL in a test: `NOT is_deleted`, not `is_deleted = 0`; a date, not a text; a saved JSON value read through its model, not as text. A list
that must have an order says so (`ORDER BY …, id`).

**What became of the SQLite tests.** All 133 migration tests run on PostgreSQL under their old names, with their cases and assertions. Three changes:

| Before | Now |
|---|---|
| `test_tag_print_requests::test_a_real_sqlite_lock_timeout_records_nothing_and_the_key_stays_usable` | Retired: SQLite's own lock. The same situation with a row really locked by somebody else: `test_a_real_lock_timeout_records_nothing_and_the_key_stays_usable` |
| `test_ci_tools::test_every_simultaneous_test_also_runs_on_postgresql` | Retired with the hand-kept list it guarded. `test_every_test_runs_on_postgresql`: one suite, no list, no skip |
| `test_branches_migration::test_the_same_as_the_models_and_every_protection_is_back` | `test_every_protection_is_still_there`; the comparison with the models is in `test_an_empty_database_gets_its_branch_from_the_setup` |
| `test_release_check::test_a_missing_or_damaged_database_fails` | Two tests: `test_a_missing_database_fails`, `test_a_damaged_backup_is_refused` |

New: `test_database_setup.py`, `test_postgres_version.py`, `test_sqlite_move.py` (temporary, with the tool it tests:
[DATABASE_AND_MIGRATIONS.md §9](DATABASE_AND_MIGRATIONS.md#9-moving-an-erp-from-sqlite-to-postgresql-temporary)).

## 5. Migration testing

For a new migration ([DATABASE_AND_MIGRATIONS.md §8](DATABASE_AND_MIGRATIONS.md#8-safe-migration-practice)):
1. `alembic heads`: exactly one head.
2. On a **new scratch database** (set `DATABASE_URL` for the command only): `upgrade head` → `check` → `downgrade -1` →
   `upgrade head`.
3. On a **copy** of your own development database (never the original): `upgrade head` and confirm the existing rows are
   unchanged, especially historical purchases.
4. Run the full backend suite.
5. A **data** migration also needs a reconciliation on a populated scratch copy (before/after snapshots of row counts,
   totals, ledger sums per dealer, payments and every copied reference; upgrade → downgrade → upgrade again; `python -m qa.db_audit`). `backend/tests/test_receipt_migration.py` runs `f6d2b8e4a7c1` up, down and up
   on its own database inside the suite.

**Migration tests in the suite** (`test_*migration*.py`, the migration tests in `test_customer_mobile.py`) start from
`tests/migration_db.database_at(revision)`: each test gets its own copy of a template database. The templates
are built once per session, by a real `alembic upgrade` of an empty database through `TEMPLATE_REVISIONS` (oldest first)
in one Alembic subprocess. Each test then runs its own upgrade, downgrade and upgrade again in subprocesses. A new
migration test that starts from another revision adds it to `TEMPLATE_REVISIONS`.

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
  cancellations of many records, scripts), test against a **copy**: make a backup and restore it into a scratch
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
| `backend/qa/db_audit.py` | Read-only integrity audit of a database (`QA_DB` = its address) | Historical; still uses the old 0.050 g tagging tolerance (GM-012 is now zero tolerance) |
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
| Integration checkpoint (before merging a PR, after a merge that resolved code conflicts) | Full backend suite, `npm test`, `npm run build`: **by CI**, locally only in the cases below |

**Who runs the full regression** (owner 2026-12-25; in force from the day branch protection is on for the integration
branch, [DEVELOPMENT_WORKFLOW.md §8.1](DEVELOPMENT_WORKFLOW.md); until then the earlier rule holds): CI runs it on every
code PR and the merge waits for it, so it is not repeated locally. Locally, run the targeted tests of the table. A
broader local run is still made for financial calculations, migrations, security or permission changes, locks and
transactions, changes that cross several modules, and when GitHub CI is not available.

`npm run build` already runs the TypeScript check (`tsc --noEmit`), so a separate type-check is not needed.
Do not restart the API or the frontend between checks unless the code they serve has changed. A green CI run on a
commit counts as its integration checkpoint result. Before adding a test, check whether an existing test can be
extended or parametrised. Batch related changes before testing.

**Low-risk maintenance (no separate approval needed, owner 2026-12-12):** remove confirmed exact duplicates and unused
helpers or fixtures; consolidate tests of an identical scenario at the same layer; parametrise repetitive tests;
remove tests of functionality whose removal is a documented owner decision; make setup cheaper, create less test data,
drop redundant requests; move genuinely shared helpers into common modules; make assertions exact. Do not force
deletions to lower the count, and keep opposite-outcome, boundary and negative cases even when their setup looks alike.
The same rule tested at another layer (frontend mirror, service, API) is not duplication.

**Protected coverage (never removed or weakened without the owner's approval):** purchase and sales calculations;
dealer and customer ledgers; GST, discounts and rounding; Purchase Value allocation; inventory quantities and weights;
Tag Number generation and immutability; purchase amendments; payments, refunds and settlements; sale edit and
cancellation; restoring the original inventory; authentication and RBAC; cost visibility; migrations; audit history;
regression tests of past bugs; concurrency; idempotency; atomic transactions and rollback; boundary and negative cases.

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
on the screen: the API still accepts it. *Resolved 2026-12-12 (owner approval): a direct entry now ignores H/M and
stores 0, and that test (and `test_money_rounding.py::test_non_tag_money_inputs_are_normalised`) checks it.* The other H/M tests already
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
2. ~~The PostgreSQL row-lock test is skipped everywhere~~: runs in CI since 2026-12-25 (§4).
3. Migration tests check one revision at a time. Upgrading the owner's current revision to the head is checked only
   by the manual reconciliation on a scratch copy.

**Recommendations, for approval, in order of gain over risk.** None of them removes coverage. Status after the
optimisation of 2026-12-12 (§11): 1, 2, 3 and 4 done; 5 partly done (migration helpers); 6 assessed in §12 and
kept in the backlog.
1. Make the admin token session-scoped: tokens last 60 minutes, and no test changes the admin's login. Expected
   saving about 40 s (about 13 %).
2. Migrate one template database per session for the migration tests, and copy it for each test. About 20 s.
3. Make the 4 several-codes assertions check one exact code and the field.
4. Owner decision on the H/M direct-entry test (above).
5. Move shared helpers into `tests/_*.py` modules, in a separate PR with no change in behaviour.
6. Before any parallel run: give each worker its own database file and seed. `pytest-xdist` is not added now.

Expected result of 1–2: about 5 min 20 s → about 4 min 20 s.

## 11. Test optimisation results (2026-12-12, branch `chore/development-optimization`)

Same Mac, one process, `pytest -q -p no:cacheprovider --durations=0`, compared with the §10 baseline (`e60353d`).
In this run the owner's API and frontend dev servers were running; in the baseline they were not confirmed to be.

| | Baseline (`e60353d`) | After | Change |
|---|---|---|---|
| Backend result | 858 passed, 1 skipped | 858 passed, 1 skipped | No test added or removed |
| pytest time | 313.5 s | 279.9 s | −33.6 s (−10.7 %) |
| Wall time | 5 min 19 s | 4 min 45 s | −34 s |
| Fixture setup (sum) | 53 s | 3.6 s | −49 s |
| Test bodies (sum) | 255 s | 271.7 s | +17 s (no test body changed except the 4 assertions; most likely machine load) |
| Migration tests (7, call + setup) | ≈ 37 s | 24.7 s | −12 s |
| Frontend | 221 passed, 10 s; build 19 s | unchanged (no frontend change; CI on `56fa370`: 221 passed, build passed) | — |

Targeted before/after pairs (each run twice, same conditions):
- Sales, dealer ledger, Phase 3 tagging and purchases (76 tests): 29.6 / 30.2 s → 28.3 / 28.2 s (one login per test removed).
- The 5 files with migration tests (32 tests): 37.9 / 38.1 s → 27.0 / 26.5 s (templates and token).

What changed:
1. `admin_token`: one real login per session, renewed after half the token lifetime (§2).
2. Migration tests: per-test copies of template databases built once (`tests/migration_db.py`, §5). The helpers
   `_alembic` and `_insert` that three files imported from `test_receipt_migration.py`, and the two other copies of
   `_alembic`, are now in that module.
3. Exact assertions: a sold piece's edit and void → 409 with the exact message; a too-heavy multi-tag → 409
   `tag_weight_exceeded`; a tagging retry → 201 (the original status) with `Idempotent-Replayed: true`, which the first
   call does not carry; a path-like document id → 404 (the encoded slashes are decoded before routing, so no route
   matches). No API inconsistency was found.

No test was removed, merged or parametrised: the audit found no exact duplicate, and the two near-similar pairs test
opposite outcomes. Afterwards, on the owner's approval, a direct entry ignores H/M (decision G): the H/M assertions
of `test_create_inventory_computes_weights` and `test_non_tag_money_inputs_are_normalised` now expect 0, and the
inventory, tagging, edit and H/M test files pass (181 passed, 1 skipped).

Remaining opportunities: the seven migration tests still start 2–3 Alembic subprocesses each (≈ 1.2 s per process
start); `test_list_filters_and_paging::…beyond_2000` creates 2,000+ rows (3 s); 38 files still import helpers from
other test files (move them into `tests/_*.py` modules when those files are next changed); parallel runs (§12).

## 12. Parallel testing assessment (2026-12-12, recommendation only)

**Superseded 2026-12-25** (owner approval): CI runs the suite in parallel groups, each a separate process with its own
database, without a new dependency ([DEVELOPMENT_WORKFLOW.md §8](DEVELOPMENT_WORKFLOW.md)). `pytest-xdist` is still not used.

`pytest-xdist` is not installed and not proposed for now. What a parallel run would need:

- **Database isolation.** All tests share one SQLite file with a fixed name (`<TMPDIR>/silvix_test.db`, removed and
  rebuilt at start by `conftest.py`). Two workers would delete and overwrite each other's database. Each worker needs
  its own file (for example suffixed with `PYTEST_XDIST_WORKER`), its own `create_all` and its own seed. The optional
  PostgreSQL run would need one database per worker, or stays serial.
- **Shared rows.** Some tests change shared master rows for a moment (a sale tax made inactive, a day's silver rate
  inserted) or depend on shop-wide counters (Receipt No, Bill No). That is safe inside one process but not across
  workers on one database. Per-worker databases remove the problem.
- **Global state.** Per process only: the cached admin token, the migration template folder (`mkdtemp`) and the
  upload folder (`mkdtemp`). None is shared between processes.
- **Fixture dependencies.** `_prepare_db` (session, autouse) and the session event loop work per worker unchanged.
  No test depends on another test's order.
- **Timing-sensitive tests.** The concurrency races (`test_purchase_concurrency.py`, `test_inventory_void_concurrency.py`,
  `test_daily_base_rate.py` with separate processes) may run slower or flake under CPU contention. Run them in one
  worker group (`--dist loadgroup`) or serially.
- **Expected benefit.** The Mac has 8 logical cores (4 performance cores). With 4 workers the suite could take about
  1.5–2 minutes instead of about 5, plus a few seconds of schema and seed per worker. Measure before adopting.

Owner decision 2026-12-12: not now; revisit when test time becomes a real bottleneck in development or CI. Proposal
for that time (needs the owner's approval: a new dependency and a test-architecture change): add `pytest-xdist`
to the development requirements, give each worker its own SQLite file, keep the concurrency files in one group, run
the suite three times with `-n 4` to check for flakiness, and keep CI serial until the results are stable.

## 13. Parallel CI: measured results (2026-12-25)

Same code (PR #64, `8879c59`), GitHub runners. "Time" is from the first job's start to the last job's end.

| | Time | Runner minutes | Backend | PostgreSQL | Frontend |
|---|---|---|---|---|---|
| Earlier workflow | 11 min 32 s | 21.0 | 1,936 passed, 4 skipped | 513 passed, 3 skipped | 443 passed |
| Parallel, trial 1 | 4 min 41 s | 27.6 | the same | the same | the same |
| Parallel, trial 2 | 4 min 54 s | 27.4 | the same | the same | the same |
| Parallel, trial 3 | 4 min 56 s | 24.6 | the same | the same | the same |

The three trials ran the same tests with the same result, compared test by test; the earlier workflow reports counts only,
and those agree. So the wait is about 58 % shorter, for 17–31 % more runner time (free for a public repository).

With the 45 tests added to PostgreSQL (PR #65, `99033c7`): 5 min 31 s, 28.5 runner minutes, PostgreSQL 565 passed, 3 skipped.

**The gate stops what it must** (PR #66, eight runs with one deliberate fault each, closed without merging): a failing
test, a cancelled run, a test file given to no group, a deleted test file, a file given to every group, a report not
handed in, a run killed half-way and the PostgreSQL groups skipped. All eight were blocked. In four of them every other job was
green, so only the gate noticed.
