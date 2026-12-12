# Silvix ERP — Comprehensive QA Report

Run id **MANUAL-QA-AUTO-20261130-QA1** · executed 2026-11-30 · branch `master` @ `5f1bbb3` (clean; no application code changed) · database `backend/silvix.db` (development, dummy data) at Alembic head `a9d4e1c7f3b2`.

## 1. Summary

| Metric | Value |
|---|---|
| Test cases generated | **233** |
| Executed (PASS + FAIL) | **220** |
| PASS | 201 |
| FAIL | 19 |
| BLOCKED | 7 |
| NOT RUN | 4 |
| SKIPPED | 2 |
| Pass rate among executed | **91.4%** |

### Module results

| Module | Total | PASS | FAIL | BLOCKED | NOT RUN | SKIPPED |
|---|---|---|---|---|---|---|
| A. Purchase creation and validation | 37 | 35 | 1 | 1 | 0 | 0 |
| B. Purchase calculations and tax | 16 | 10 | 4 | 2 | 0 | 0 |
| C. Piece-based tagging | 29 | 27 | 2 | 0 | 0 | 0 |
| D. gm-based tagging regression | 14 | 13 | 0 | 1 | 0 | 0 |
| E. Idempotency and concurrency | 33 | 31 | 0 | 1 | 1 | 0 |
| E2. Additional concurrency (automated) | 3 | 3 | 0 | 0 | 0 | 0 |
| F. Purchase amendments and lifecycle | 26 | 26 | 0 | 0 | 0 | 0 |
| G. Inventory list and asset details | 19 | 16 | 0 | 2 | 1 | 0 |
| H. Non-Tag Entry regression | 13 | 3 | 10 | 0 | 0 | 0 |
| H2. Legacy compatibility | 3 | 3 | 0 | 0 | 0 | 0 |
| I. Authorization and security | 12 | 11 | 0 | 0 | 1 | 0 |
| I2. Frontend/backend contract | 1 | 0 | 1 | 0 | 0 | 0 |
| J. Silver rates | 10 | 8 | 0 | 0 | 1 | 1 |
| K. Database and migration integrity | 13 | 12 | 1 | 0 | 0 | 0 |
| L. Automated suites | 4 | 3 | 0 | 0 | 0 | 1 |

### Critical and high-severity defects

- **No Critical defects.** Piece tagging, idempotency (incl. real concurrent requests), amendments, cancellation and data integrity behaved correctly in every executed case.
- **DEF-01 (High, pre-existing)** — Non-Tag Entry has **no** required-field validation in the form or the API (NT-001 … NT-010).

All defects (details in §9): DEF-01 High · DEF-02 Medium (money rounds half-even, not half-up) · DEF-03 Medium (>2-dp rates stored raw / value drifts) · DEF-04 Medium (tagging dialog turns 0 into 1 and tags it) · DEF-05 Low (unknown references -> generic 409) · DEF-06 Low (403 body not in the app envelope the UI expects).

### Other results

- **Automated suites:** backend pytest 353 passed, 1 skipped (PostgreSQL-only); frontend 41/41; typecheck clean.
- **Live API campaign:** 151 scripted cases against the running backend (incl. 5 genuinely parallel scenarios).
- **Browser:** 31 end-to-end cases in the in-app browser: 22 PASS, 3 FAIL, 3 BLOCKED (clarification), 3 NOT RUN.
- **Database:** integrity, FKs, uniqueness, reconciliation all clean; one FAIL (DB-013) caused by DEF-03.
- **Business-rule clarifications needed:** see every BLOCKED row (PUR-029, CALC-015, CALC-016, INV-012, INV-015, GM-012, IDEM-024B).

## 2. Environment and method

- Backend http://127.0.0.1:8000 (uvicorn --reload, committed code) and frontend http://localhost:5173 (Vite) — the existing dev servers; no other backend was started.
- **Live API** (`qa/reports/harness/live_api_campaign.py`): HTTP against the running backend with QA users of each permission profile; every outcome verified with **read-only** SQLite queries (products, inventory_tag_requests, audit_logs, purchase_change_logs). Concurrency cases used `asyncio.gather` over real HTTP connections; overlap was measured.
- **Isolated** (`qa/reports/harness/isolated_campaign.py`): the app in-process on a throw-away **copy** of silvix.db (scratchpad), for the restart simulation (two separate Python processes), DB tampering (undetermined conflict) and Non-Tag server validation (to avoid junk rows in the dev DB).
- **Browser:** the desktop app's built-in browser, signed in as `dev_admin`, against the same backend/DB; DOM state, network calls and DB rows checked after each step. Dropped responses were simulated by patching XMLHttpRequest **after** the server replied; storage failure by exhausting the sessionStorage quota.
- **Automated:** existing pytest suite (temp SQLite, never silvix.db) and frontend node tests.
- Money expectations use 2 dp **ROUND_HALF_UP** as instructed.

## 3. Test results

Status legend: PASS / FAIL / BLOCKED / NOT RUN / SKIPPED. Every case has its own row.

### A. Purchase creation and validation

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| PUR-001 | Purchase (Live API) | Create a new gm purchase (draft) | QA dealer/category; gm line 2 pcs 10.000 g 92.5% | 201; status draft; no Receipt No; line transaction_type 'gm'; values computed server-side | HTTP 201 code=None msg=None; status=draft receipt=None tt=gm pure_wt=9.250 | PASS | purchase id 27 |  |
| PUR-002 | Purchase (Live API) | Create a new Piece purchase (draft) | Piece line 4 pcs @ 250 | 201; line transaction_type 'piece'; Tot P.Rate 1000.00; no weight figures | HTTP 201 code=None msg=None; tt=piece tot_piece_rate=1000.00 sub_total=1000.00 pure=0.000 | PASS | purchase id 28 |  |
| PUR-003 | Purchase (Live API) | Mixed Piece + gm rows in one purchase | 1 Piece row (3 @ 100) + 1 gm row | 201; each row keeps its own Transaction Type and pricing method | HTTP 201 code=None msg=None; row1 piece tpr=300.00; row2 gm pure=4.625 | PASS | purchase id 29 |  |
| PUR-004 | Purchase (Live API) | Default Transaction Type of a new row (omitted in request) | gm-style row without transaction_type | New line saved as 'gm' (never legacy) | HTTP 201 code=None msg=None; transaction_type=gm | PASS | purchase id 30 |  |
| PUR-005 | Purchase (Live API) | Piece row rejects every weight-based input (8 fields, one request each) | Piece row 2 @ 100 plus one weight input | 422 'Invalid pricing ... cannot be used on a Piece row' for each; nothing saved | gross_wt:422; net_wt:422; purity:422; misc_cost:422; wastage:422; touch_pct:422; mc_value:422; rate_per_gram:422 | PASS | http log P005-* |  |
| PUR-006 | Purchase (Live API) | gm row rejects a Piece Rate | gm row with piece_rate 50 | 422 'Piece Rate cannot be used on a gm row' | HTTP 422 code=validation_error msg=Invalid pricing: Line 1: Piece Rate cannot be used on a gm row (it is priced by weight). | PASS | http log P006 |  |
| PUR-007 | Purchase (Live API) | Piece row with PR Units 'gm' is rejected | Piece row, piece_rate_units='gm' | 422 'PR Units must be Piece on a Piece row' | HTTP 422 code=validation_error msg=Invalid pricing: Line 1: PR Units must be Piece on a Piece row. | PASS | http log P007 |  |
| PUR-008 | Purchase (Live API) | Unsupported Transaction Type value | transaction_type='kg' | 422 request validation; nothing saved | HTTP 422 code=None msg=body.items.0.transaction_type: Input should be 'piece' or 'gm' | PASS | http log P008 |  |
| PUR-009 | Purchase (Live API) | Missing quantity on a Piece row: draft allowed, posting refused | Piece row with pcs omitted (defaults 0) @ 100 | Draft 201; post 422 'Qty (Pcs) must be greater than 0' | draft 201; post HTTP 422 code=validation_error msg=Cannot post this purchase: Line 1: Qty (Pcs) must be greater than 0. | PASS | purchase id 31 |  |
| PUR-010 | Purchase (Live API) | Negative and fractional quantity | pcs=-1 / pcs=1.5 | 422 for both (pcs >= 0, integer) | -1 -> HTTP 422 code=None msg=body.items.0.pcs: Input should be greater than or equal to 0; 1.5 -> HTTP 422 code=None msg=body.items.0.pcs: Input should be a valid integer, got a number with a fractional part | PASS | http log P010a/b |  |
| PUR-011 | Purchase (Live API) | Missing / zero Piece Rate: draft allowed, posting refused | Piece row 3 pcs, piece_rate 0 | Draft 201; post 422 'Piece Rate must be greater than 0 on a Piece row' | draft 201; post HTTP 422 code=validation_error msg=Cannot post this purchase: Line 1: Piece Rate must be greater than 0 on a Piece row. | PASS | purchase id 32 |  |
| PUR-012 | Purchase (Live API) | Negative Piece Rate | piece_rate=-10 | 422; nothing saved | HTTP 422 code=None msg=body.items.0.piece_rate: Input should be greater than or equal to 0 | PASS | http log P012 |  |
| PUR-013 | Purchase (Live API) | Invalid gm weights: zero, negative, non-numeric Gross Wt | gm row gross 0 (draft then post) / -5 / 'abc' | gross 0: draft ok, post 422 'Gross Wt must be greater than 0'; -5 and 'abc': 422 | 0 -> draft 201, post HTTP 422 code=validation_error msg=Cannot post this purchase: Line 1: Gross Wt must be greater than 0.; -5 -> 422; abc -> 422 | PASS | purchase id 33 |  |
| PUR-014 | Purchase (Live API) | Net Wt greater than Gross Wt | gm row gross 5, net 6 | Posting refused 422 'Net Wt cannot be more than Gross Wt' | draft 201; post HTTP 422 code=validation_error msg=Cannot post this purchase: Line 1: Net Wt cannot be more than Gross Wt. | PASS | purchase id 34 |  |
| PUR-015 | Purchase (Live API) | Invalid Purity: >100 and 0 on a gm row | purity 100.5 / purity 0 | 100.5 -> 422 at save; 0 -> post 422 'Purity % is required' | 100.5 -> 422; 0 -> draft 201, post HTTP 422 code=validation_error msg=Cannot post this purchase: Line 1: Purity % is required. | PASS | purchase id 35 |  |
| PUR-016 | Purchase (Live API) | Invalid product metadata: Subcategory not under the Category | Bangles category + Anklet subcategory | 422 'Subcategory ... does not belong to the selected Category' | HTTP 422 code=validation_error msg=Row 1: Subcategory 'Anklet MANUAL-QA-AUTO-20261130-QA1' does not belong to the selected Category. | PASS | http log P016 |  |
| PUR-017 | Purchase (Live API) | Non-existent Category id on a line | category_id=999999 | Rejected with a 4xx validation/not-found error; nothing saved | HTTP 409 code=conflict msg=This conflicts with an existing record. Please refresh and try again. | PASS | http log P017; purchase id None | Rejected (FK enforced, nothing saved) but with a generic 409 'conflicts with an existing record' — see PUR-032 / DEF-05. |
| PUR-018 | Purchase (Live API) | Non-existent Dealer id | dealer_id=999999 on draft and on posting | Rejected with a 4xx error (at save or at posting) | save HTTP 409 code=conflict msg=This conflicts with an existing record. Please refresh and try again.; post - | PASS | purchase id None | Rejected (FK enforced, nothing saved) but with a generic 409 'conflicts with an existing record' — see PUR-032 / DEF-05. |
| PUR-019 | Purchase (Live API) | Non-existent Tax id on a line | tax_id=999999 | Rejected with a 4xx error | HTTP 409 code=conflict msg=This conflicts with an existing record. Please refresh and try again. | PASS | purchase id None | Rejected (FK enforced, nothing saved) but with a generic 409 'conflicts with an existing record' — see PUR-032 / DEF-05. |
| PUR-020 | Purchase (Live API) | Draft edit: switch a row Piece -> gm and back; line id preserved; recalculated | Draft with Piece row 2 @ 100 | PUT 200 each time; same line id; values follow the new type | ->gm 200 id=39 sub=740.00; ->piece 200 id=39 sub=300.00 | PASS | purchase id 36, line 39 |  |
| PUR-021 | Purchase (Live API) | Draft switch to gm without clearing Piece Rate is refused | Draft Piece row; PUT tt=gm keeping piece_rate 100 | 422 'Piece Rate cannot be used on a gm row'; draft unchanged | HTTP 422 code=validation_error msg=Invalid pricing: Line 1: Piece Rate cannot be used on a gm row (it is priced by weight).; stored tt=piece | PASS | purchase id 37 |  |
| PUR-022 | Purchase (Live API) | Post a draft | Valid Piece purchase draft | 200; status posted; Receipt No M<FY>RMO#### issued; posted_by set; change log 'post' | HTTP 200 code=None msg=None; receipt=M2627RMO0013; status=posted; posted_by=Development Admin | PASS | purchase id 38 |  |
| PUR-023 | Purchase (Live API) | Post an already-posted purchase | PUR-022 purchase | 409 'already posted'; Receipt No unchanged | HTTP 409 code=conflict msg=Purchase is already posted as M2627RMO0013.; receipt still M2627RMO0013 | PASS | purchase id 38 |  |
| PUR-024 | Purchase (Live API) | Direct edit (PUT) and delete of a posted purchase | PUR-022 purchase | PUT 409 (posted & locked); DELETE 409 (use Cancel) | PUT HTTP 409 code=conflict msg=Purchase M2627RMO0013 is posted and locked. Only an authorised user can amend it.; DELETE HTTP 409 code=conflict msg=Purchase M2627RMO0013 is posted and cannot be deleted. Use Cancel Purchase — it keeps the record and reverses any tagged inventory. | PASS | purchase id 38 |  |
| PUR-025 | Purchase (Live API) | Delete a draft | Fresh draft | 204; then GET 404; soft-deleted in DB (is_deleted=1) | DELETE 204; GET 404; is_deleted=1 | PASS | purchase id 39 |  |
| PUR-026 | Purchase (Live API) | Posting validation lists missing header fields | Draft without dealer, invoice, credit date | 422 listing Dealer, Purchase Invoice No and Credit Date problems; still a draft | HTTP 422 code=validation_error msg=Cannot post this purchase: Dealer is required; Purchase Invoice No is required; Credit Date is required. | PASS | purchase id 40 |  |
| PUR-027 | Purchase (Live API) | Txn Adjust Type 'Bill Value' and 'Bill Value With Tax' for both Txn Types and both Business Models | 8 combinations (Value/Metal x Credit/Cash and Carry x 2 adjust types), each posted | All 8 save (201) and post (200); the value is stored | Value/Credit/Bill Value:201/200; Value/Credit/Bill Value With Tax:201/200; Value/Cash and Carry/Bill Value:201/200; Value/Cash and Carry/Bill Value With Tax:201/200; Metal/Credit/Bill Value:201/200; Metal/Credit/Bill Value With Tax:201/200; Metal/Cash and Carry/Bill Value:201/200; Metal/Cash and Carry/Bill Value With Tax:201/200 | PASS | http log P027-* |  |
| PUR-028 | Purchase (Live API) | Txn Adjust Type not offered for the Txn Type | txn_type Value + 'Pure Wt' | 422 'Txn Adjust Type ... is not available for Txn Type Value' | HTTP 422 code=validation_error msg=Invalid pricing: Txn Adjust Type 'Pure Wt' is not available for Txn Type Value. | PASS | http log P028 |  |
| PUR-029 | Purchase (Live API) | Duplicate dealer invoice number | Two purchases, same QA dealer, Invoice No MANUAL-QA-AUTO-20261130-QA1-P029 | Undefined — no uniqueness rule exists for dealer invoice numbers (code or docs) | Both saved and posted: 200 M2627RMO0022 / 200 M2627RMO0023 (duplicates allowed) | **BLOCKED** | purchase ids 49, 50 | BLOCKED — BUSINESS RULE CLARIFICATION REQUIRED: should one dealer's invoice number be accepted twice? |
| PUR-030 | Purchase (Live API) | Operations on a cancelled purchase | Posted purchase cancelled with a reason | PUT, post, amend, delete and a second cancel all 409; record kept | cancel/PUT/post/amend/delete/cancel2 = [200, 409, 409, 409, 409, 409] | PASS | purchase id 51 M2627RMO0024 |  |
| PUR-031 | Purchase (Live API) | Concurrent posting issues distinct sequential Receipt Nos | 3 drafts posted simultaneously (true parallel HTTP) | 3 x 200; 3 different Receipt Nos; no duplicate in DB | statuses [200, 200, 200]; receipts ['M2627RMO0027', 'M2627RMO0026', 'M2627RMO0025']; duplicate receipt groups in DB=0; wall 0.47s | PASS | purchase ids [52, 53, 54] |  |
| PUR-032 | Purchase (Live API) | Meaningful error for unknown references (dealer / category / tax id) | dealer_id / category_id / tax_id = 999999 | 422 / 404 naming the unknown reference | 409 code=conflict 'This conflicts with an existing record. Please refresh and try again.' for all three | **FAIL** | PUR-017/018/019 responses in live_api_http_log_QA1.sanitized.jsonl | DEF-05 (Low). Data is safe (FK refused the insert); the message misleads the user. |
| E2E-001 | Purchase (Browser E2E) | Create & post the Bangles Piece purchase through the form | dev_admin; QA dealer A; Silver; Bangles QA category/subcategory; Silver Section; Qty 4, Piece Rate 250 | Posted with a Receipt No; line piece 4 x 250 = 1000; bill 1000; total 1000 | Posted as M2627RMO0037 (purchase 79, line 93): transaction_type piece, pcs 4, piece_rate 250, PR units flat(Piece), gross/purity 0, tot_piece_rate 1000, bill_value 1000, total 1000 | PASS | DB purchases id 79 / purchase_items 93 |  |
| E2E-002 | Purchase (Browser E2E) | Default Transaction Type of a new row is gm, with Piece Rate/PR Units disabled | Add Purchase form | Row Transaction Type 'gm'; Piece Rate & PR Units disabled; weight inputs enabled | Row shows 'gm'; Piece Rate and PR Units disabled; Gross/Net/Purity/MC/Rate enabled (Wastage disabled for Calc Type 'Touch in %') | PASS | DOM state captured during the run |  |
| E2E-003 | Purchase (Browser E2E) | Switching the row to Piece enables/disables the right fields and computes Tot P.Rate | Row switched to Piece; Pcs 4; Piece Rate 250 | Weight, purity, misc, calc type, wastage, touch, MC and rate/gm disabled; Piece Rate & PR Units enabled; Tot P.Rate 1000.00 | All weight-based inputs disabled (shown as '—' where derived); Piece Rate/PR Units enabled; Tot P.Rate 1000.00, Sub Total 1000.00, Summary Piece Rate 1000.00 | PASS | DOM state captured |  |
| E2E-004 | Purchase (Browser E2E) | Txn Adjust Type options include Bill Value / Bill Value With Tax for both Txn Types | Metal then Value | Metal: 5 Pure-Wt options + Bill Value + Bill Value With Tax; Value: Bill Value, Bill Value With Tax, Direct Receipt In Value | Exactly as expected; saved Value + 'Bill Value With Tax' (stored in DB) | PASS | DOM dropdown lists; DB purchase 79 |  |
| E2E-005 | Purchase (Browser E2E) | Empty purchase form cannot be posted | Fresh Add Purchase form | Blocked with a validation message; no write request | Blocked with 'Select a dealer'; 0 non-GET requests | PASS | XHR log in page | Only the first missing field is reported per click (UX note). |

### B. Purchase calculations and tax

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| CALC-001 | Purchase calc (Live API) | Piece value = Quantity x Piece Rate (acceptance figures) | Piece row 4 @ 250, no tax, Net Weight & Value, rate 0 | Line Tot P.Rate 1000.00, sub_total 1000.00; header tot_piece_rate, bill_value and total_with_tax 1000.00 | line tpr/sub, header tpr/bill/total = ['1000.00', '1000.00', '1000.00', '1000.00', '1000.00'] | PASS | purchase id 55 |  |
| CALC-002 | Purchase calc (Live API) | Multiple Piece rows incl. tiny and large rates | 3 @ 199.99, 7 @ 0.01, 1 @ 100000 | 599.97, 0.07, 100000.00; header Tot P.Rate 100600.04 | lines ['599.97', '0.07', '100000.00']; header 100600.04 | PASS | purchase id 56 |  |
| CALC-003 | Purchase calc (Live API) | Multiple gm rows (touch, wastage 'Both', MC flat and /gm, line tax 1.5%) vs reference | Row1: 10 g 92.5% MC 50 flat @100, tax 1.5%; Row2: 5.555 g touch 91.6 wastage 2% Both MC 12/gm @100 | Each derived figure equals the reference calculation with money rounded half-up to 2 dp | row1.tax_val: expected 14.63 got 14.62; row1.total_with_tax: expected 989.63 got 989.62 \| row1 {'pure_wt': '9.250', 'mc_amt': '50.00', 'sub_total': '975.00', 'tax_val': '14.62', 'total_with_tax': '989.62'} row2 {'pure_wt': '5.199', 'mc_amt': '66.66', 'sub_total': '586.61', 'tax_val': '0.00', 'total_with_tax': '586.61'} | **FAIL** | purchase id 57 | DEF-02 (Medium): 975.00 x 1.5% = 14.625 rounds to 14.62 (half-even) instead of 14.63 (half-up). |
| CALC-004 | Purchase calc (Live API) | Mixed Piece + gm header totals (Net Weight & Value, current rate 80) | Piece 2 @ 300 + gm 10 g (MC 40 flat) | bill_value = total net (10.000) x 80 + charges (600 + 40) = 1440.00; total 1440.00 | net=10.000 bill=1440.00 total=1440.00 tpr=600.00 mc=40.00 | PASS | purchase id 58 |  |
| CALC-005 | Purchase calc (Live API) | Line tax on a Piece row (tax-exclusive line tax) | Piece 4 @ 250, line tax IGST 3% (id 13) | tax_val 30.00, total_with_tax 1030.00 (line); header tax_amount 30.00, total 1030.00 | line tax 30.00 total 1030.00; header tax 30.00 total 1030.00 | PASS | purchase id 59 |  |
| CALC-006 | Purchase calc (Live API) | Header Tax Details on bill value | Piece 4 @ 250 (no line tax), header tax_detail_id 13 (3%) | tax_amount = 1000 x 3% = 30.00; total 1030.00 | tax 30.00 total 1030.00 | PASS | purchase id 60 |  |
| CALC-007 | Purchase calc (Live API) | Rounding: half-up at an exact half paisa (Piece line) | Piece 1 @ 3.00, line tax 1.5% -> 0.045 | tax_val 0.05 and total 3.05 (ROUND_HALF_UP) | tax_val=0.04 total_with_tax=3.04 header tax=0.04 | **FAIL** | purchase id 61 | DEF-02 (Medium): service._q() quantizes with Python's default ROUND_HALF_EVEN. |
| CALC-008 | Purchase calc (Live API) | Rounding: half-up at an exact half paisa (header Tax Details) | Piece 1 @ 3.00, header tax 1.5% (id 2) | tax_amount 0.05; total 3.05 | tax_amount=0.04 total=3.04 | **FAIL** | purchase id 62 | DEF-02 (Medium): same rounding defect on the header tax. |
| CALC-009 | Purchase calc (Live API) | Piece Rate with more than 2 decimals stays consistent | Piece 2 @ 10.125 (draft), then re-saved unchanged | Either rejected, or rounded once (half-up 10.13 -> 20.26) and identical after an unchanged re-save | create: piece_rate=10.12 tpr=20.25; GET: piece_rate=10.12 tpr=20.25; unchanged re-save: piece_rate=10.12 tpr=20.24 | **FAIL** | purchase id 63 | DEF-03 (Medium): 10.125 is stored raw (SQLite REAL) but read back as 10.12; the line value is first computed from the unrounded input (20.25) and becomes 20.24 after an unchanged re-save; DB-013 confirms the inconsistency. |
| CALC-010 | Purchase calc (Live API) | Zero and invalid monetary inputs | Piece rate 0 (draft) / 'abc' / negative hallmark / TDS slab 101 | 0: draft 201 with zero totals; 'abc', -1 hallmark, 101% TDS: 422 | 0->201 total 0.00; abc->422; hm -1->422; tds 101->422 | PASS | purchase id 64 |  |
| CALC-011 | Purchase calc (Live API) | Editing rates after saving a draft recalculates | Draft Piece 4 @ 250 -> PUT 4 @ 275 | Line and header become 1100.00 | HTTP 200 code=None msg=None; line 1100.00 header 1100.00 | PASS | purchase id 65 |  |
| CALC-012 | Purchase calc (Live API) | Header extras: hallmark + H/M tax, TCS, round-off, TDS -> pay amount | Piece 10 @ 100 (1000); HM 100 @ 18%; TCS 5; round -0.5; TDS 1000 @ 1% | hm_tax_with_charge 118.00; total 1000+118+5-0.5 = 1122.50; tds 10.00; pay 1112.50 | hm=118.00 total=1122.50 tds=10.00 pay=1112.50 | PASS | purchase id 66 |  |
| CALC-013 | Purchase calc (Live API) | 'Bill Value' / 'Bill Value With Tax' adjust types do not change any figure | Same purchase saved with '', 'Bill Value', 'Bill Value With Tax' (line tax 3%) | Identical bill_value / tax / total for all three (documented: recorded only) | (bill, tax, total) per adjust type: [('1000.00', '30.00', '1030.00'), ('1000.00', '30.00', '1030.00'), ('1000.00', '30.00', '1030.00')] | PASS | http log C013* |  |
| CALC-014 | Purchase calc (Live API) | Purchase list summary reconciles with the purchases (cancelled excluded) | All QA purchases of this run (search by run id) | summary.total_with_tax == sum of non-cancelled rows' total_with_tax | rows=41 total=41 summary=114145.09 recomputed=114145.09 | PASS | GET /purchases?search=<run> |  |
| CALC-015 | Purchase calc (Code inspection) | Tax-inclusive purchase pricing | — | Undefined — the purchase module only implements tax-exclusive line tax and header Tax Details on bill value | No tax-inclusive mode exists in the API or the form | **BLOCKED** | pricing.py / service._compute_header | BLOCKED — BUSINESS RULE CLARIFICATION REQUIRED: is a tax-inclusive rate entry needed, and how should it be split? |
| CALC-016 | Purchase calc (Live API) | Weight rounding convention at an exact half milligram | 4.5 g x 92.5% = 4.1625 g | Not defined (the approved convention covers money only) | Stored/returned 4.162 (half-even); a half-up rule would give 4.163 | **BLOCKED** | INV-004 evidence | BLOCKED — BUSINESS RULE CLARIFICATION REQUIRED: should weights also round half-up? |

### C. Piece-based tagging

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| TAG-001 | Piece tagging (Live API) | Receipt Number loads the correct purchase and Piece line metadata | Posted QA Bangles purchase 4 @ 250 (M2627RMO0028) | GET /inventory/receipt: same purchase id, line transaction_type 'piece', Bangles category/subcategory, total 4, pending 4, line value 1000.00 | HTTP 200 code=None msg=None; purchase 70 tt=piece cat=Bangles MANUAL-QA-AUTO-20261130-QA1 total=4 pending=4 value=1000.00 | PASS | receipt M2627RMO0028 |  |
| TAG-002 | Piece tagging (Live API) | Receipt lookup is case- and whitespace-insensitive | '  m2627rmo0028  ' | 200, same purchase | HTTP 200 code=None msg=None | PASS | receipt M2627RMO0028 |  |
| TAG-003 | Piece tagging (Live API) | Tag 2 pieces (no weight/purity needed) | Acceptance line, pending 4 | 201; 2 assets; pending 2; no weights; purity none | HTTP 201 code=None msg=None; created ['QBQA1-PC-000025', 'QBQA1-PC-000026']; pending 2; DB live pieces 2 | PASS | key qa-QA1-t-501f5139ea01 |  |
| TAG-004 | Piece tagging (Live API) | Tag the remaining 2 pieces | pending 2 | 201; 2 more assets; tagged 4; pending 0 | HTTP 201 code=None msg=None; created ['QBQA1-PC-000027', 'QBQA1-PC-000028']; tagged 4 pending 0 | PASS | key qa-QA1-t-2c8dc53ed785 |  |
| TAG-005 | Piece tagging (Live API) | Exactly 4 individual assets with unique Tag Numbers ([Sub]-PC-[Serial]) | after TAG-003/004 | 4 live products on the line; 4 distinct tags; each matches QB<run>-PC-NNNNNN | tags ['QBQA1-PC-000025', 'QBQA1-PC-000026', 'QBQA1-PC-000027', 'QBQA1-PC-000028'] | PASS | DB products where purchase_item_id=77 |  |
| TAG-006 | Piece tagging (Live API) | Every asset keeps Piece Rate 250, links to the row and receipt, has no weight/purity | 4 assets | pcs=1, pcs_rate=250.00, total_amount=250.00, purchase_rate 0, gross/net/pure 0, purity_id NULL, transaction_type 'piece', receipt_number = receipt, purchase_item_id = line | 4 assets checked; mismatching: none; sample pcs_rate=250 purchase_rate=0 | PASS | DB products line 77 |  |
| TAG-007 | Piece tagging (Live API) | Purchase total stays 1000 after tagging; sum of asset values = line value | acceptance purchase | purchase total_with_tax 1000.00 unchanged; sum(total_amount of 4 assets) = 1000.00 | purchase total 1000.00; line tagged 4 pending 0; sum assets 1000 | PASS | purchase 70 |  |
| TAG-008 | Piece tagging (Live API) | Each tagging is audited once with its key | after TAG-003/004 | 2 'tag' audit rows for the line, listing the created tags | 2 tag audit rows: [['QBQA1-PC-000025', 'QBQA1-PC-000026'], ['QBQA1-PC-000027', 'QBQA1-PC-000028']] | PASS | audit_logs |  |
| TAG-009 | Piece tagging (Live API) | Tag a single piece | Piece line 5 @ 120.50 (M2627RMO0029) | 201; 1 asset with pcs_rate 120.50; pending 4 | HTTP 201 code=None msg=None; [{'id': 29, 'tag_number': 'QBQA1-PC-000029', 'transaction_type': 'piece', 'gross_wt': '0', 'net_wt': '0', 'pcs_rate': '120.50'}]; pending 4 | PASS | key qa-QA1-t-0ed28a06aea4 |  |
| TAG-010 | Piece tagging (Live API) | Quantity 0, negative and fractional are rejected | pending 4 | 422 for 0, -1 and 1.5; nothing created; no key recorded | (qty, status, key records) [(0, 422, 0), (-1, 422, 0), (1.5, 422, 0)]; live pieces 1->1 | PASS | http log |  |
| TAG-011 | Piece tagging (Live API) | Tag more than the pending quantity | pending 4; request 5 | 409 'Only 4 piece(s) pending'; nothing created; details.idempotency_checked true; key not consumed | HTTP 409 code=conflict msg=Only 4 piece(s) pending for this line; cannot tag 5.; details={'idempotency_checked': True}; key records 0 | PASS | key qa-QA1-t-c30c52f67f9d |  |
| TAG-012 | Piece tagging (Live API) | Piece line given weight items instead of a quantity | items=[{gross_wt: 5}] | 422 'priced per piece: give the number of pieces' | HTTP 422 code=validation_error msg=Line 1 is priced per piece (Transaction Type: Piece): give the number of pieces to tag, without weight details. | PASS | key qa-QA1-t-81a3316891db |  |
| TAG-013 | Piece tagging (Live API) | Piece line request with neither quantity nor items | {receipt, line} only | 422 'enter how many pieces to tag' | HTTP 422 code=validation_error msg=Line 1 is priced per piece: enter how many pieces to tag. | PASS | key qa-QA1-t-43a9d8ee5c4f |  |
| TAG-014 | Piece tagging (Live API) | Tag all remaining pieces at once | pending 4 | 201; 4 assets; pending 0 | HTTP 201 code=None msg=None; pending 0 | PASS | key qa-QA1-t-6c2f80797350 |  |
| TAG-015 | Piece tagging (Live API) | Tag an already fully tagged line | pending 0 | 409 'Only 0 piece(s) pending'; nothing created | HTTP 409 code=conflict msg=Only 0 piece(s) pending for this line; cannot tag 1.; live pieces 5 | PASS | key qa-QA1-t-09fddc9f355d |  |
| TAG-016 | Piece tagging (Live API) | Retry after a successful tagging (same key, same body) | TAG-014 request | 201 with Idempotent-Replayed: true; same 4 tags; no new assets; one key record; one audit row | HTTP 201 code=None msg=None; replayed=true; same tags=True; live pieces 5; records 1; audits 1 | PASS | key qa-QA1-t-6c2f80797350 |  |
| TAG-017 | Piece tagging (Live API) | Client-sent classification is ignored (derived from the purchase line) | gm line of same receipt; request adds category_id/purity of another type | 201; asset gets the LINE's category/subcategory/purity | HTTP 201 code=None msg=None; stored cat=10 sub=6 purity_id=3 | PASS | product 34 |  |
| TAG-018 | Piece tagging (Live API) | Void one tagged Piece asset: pending goes back up | fully tagged Piece line (5/5) | DELETE with reason 204; status voided; line tagged 4 / pending 1; void audit row | DELETE 204; status=voided deleted=1; tagged 4 pending 1; void audits 1 | PASS | product 29 |  |
| TAG-019 | Piece tagging (Live API) | Retag after voiding: new unique tag, voided tag never reused | pending 1 after TAG-018 | 201; new Tag Number different from every earlier tag; voided tag still resolves (status voided) | HTTP 201 code=None msg=None; new QBQA1-PC-000035; voided QBQA1-PC-000029 -> GET asset 200 status voided | PASS | key qa-QA1-t-7b29ffd8163b |  |
| TAG-020 | Piece tagging (Live API) | Cancel the originating purchase: live pieces reversed, voided stays voided | M2627RMO0029 with 5 live pieces + 1 voided | cancel 200; all 6 live pieces (5 Piece + 1 gm) reversed (keep tag + link); voided piece unchanged; 6 'reverse' change-log rows | cancel HTTP 200 code=None msg=None; statuses {'reversed': 6, 'voided': 1}; reverse log rows 6 | PASS | purchase 71 |  |
| TAG-021 | Piece tagging (Live API) | Tagging from a cancelled receipt | TAG-020 purchase | 422 'is cancelled; only posted purchases can be tagged'; nothing created | HTTP 422 code=validation_error msg=Purchase 'M2627RMO0029' is cancelled; only posted purchases can be tagged. | PASS | key qa-QA1-t-f932fb75e3dc |  |
| TAG-022 | Piece tagging (Live API) | Unknown receipt and draft purchase | receipt 'NOPE-123' | 404 not_found for status and tag; no key recorded | GET HTTP 404 code=not_found msg=No purchase found for Receipt No 'NOPE-123'; POST HTTP 404 code=not_found msg=No purchase found for Receipt No 'NOPE-123' details={} | PASS | key qa-QA1-t-6a62daae326d |  |
| TAG-023 | Piece tagging (Live API) | Purchase line from another receipt | acceptance receipt + edge purchase line id | 422 'That purchase line does not belong to this receipt' | HTTP 422 code=validation_error msg=That purchase line does not belong to this receipt. | PASS | key qa-QA1-t-16be86bb9b04 |  |
| E2E-006 | Piece tagging (Browser E2E) | Receipt loads in the tagging page with Piece line metadata | M2627RMO0037 | Dealer, invoice, type, date; line Txn Type Piece, Qty 4, Piece Rate 250, Line Value 1,000.00, G.Wt '—', Pending 4 | As expected: Txn Type Piece, Qty 4, Piece Rate 250.00, Line Value 1,000.00, G.Wt '—', Tagged 0, Pending 4 | PASS | Screenshot during run / page text |  |
| E2E-007 | Piece tagging (Browser E2E) | Piece tagging dialog needs no weight or purity | Tag on the Piece line | Product details read-only (type/category/subcategory/section); Purity 'Not applicable'; only 'Pieces to tag'; Piece Rate & values shown | As expected: Purity 'Not applicable', Piece Rate ₹250.00, value of pieces, purchase line value ₹1,000.00 (unchanged) | PASS | Screenshot during run |  |
| E2E-008 | Piece tagging (Browser E2E) | Attempt to tag zero pieces in the dialog | Pending 4; type 0 in 'Pieces to tag'; click Save & Tag | Error 'Enter 1 to 4 piece(s)'; nothing tagged | The field silently became 1 on blur and 1 piece (QBQA1-PC-000065) was TAGGED; no error shown | **FAIL** | DB product 65 / key 4ddb5b31-…; dialog value read before/after blur | DEF-04 (Medium). |
| E2E-009 | Piece tagging (Browser E2E) | Quantity above pending in the dialog | Pending 3; type 9; leave the field | Error message; value not silently changed | Field silently reverted to 1 ('Tagging now: 1'); no message | **FAIL** | Dialog state read during run | DEF-04 (Medium): out-of-range input is coerced instead of rejected. |
| E2E-010 | Piece tagging (Browser E2E) | Acceptance through the UI: tag 2, then the remaining 2 (fresh receipt) | M2627RMO0038 Piece 4 x 250 | 'Tagged 2' -> counts 4/2/2; 'Tagged 2' -> 4/4/0; Tag disabled; 4 unique assets | Messages 'Tagged 2 piece(s). Tags: QBQA1-PC-000069, -070' then '-071, -072'; counts 4/2/2 then 4/4/0; Tag button disabled; DB 4 in-stock pieces, 2 keys | PASS | evidence/browser_db_verification.json, browser_fixtures.json |  |
| E2E-011 | Piece tagging (Browser E2E) | Acceptance receipt ends with exactly 4 assets, 250 each, total 1000 unchanged | M2627RMO0037 after the browser run | 4 assets, unique PC tags, pcs_rate 250, purchase total 1000 | 4 in-stock assets QBQA1-PC-000065..068, all 250, purity null, gross 0; purchase total 1000.00 | PASS | evidence/browser_db_verification.json, browser_fixtures.json | Reached via 1 + 1 + 2 taggings because of DEF-04 (E2E-008). |

### D. gm-based tagging regression

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| GM-001 | gm tagging (Live API) | Standard gm tagging: 2 pieces with different weights | gm line 3 pcs 30 g 92.5% (M2627RMO0030) | 201; 2 assets; net = gross; pure = gross x 0.925; purity master 92.5; tag QK<run>-925-NNNNNN; transaction_type gm | HTTP 201 code=None msg=None; rows [('QKQA1-925-000036', 10, 10, 9.25, 3, 'gm', 50), ('QKQA1-925-000037', 12.345, 12.345, 11.419, 3, 'gm', 0)]; pending 1 pending_g 7.655 | PASS | key qa-QA1-t-cc0f371c100a |  |
| GM-002 | gm tagging (Live API) | Pending gross weight after partial tagging | after GM-001 | pending_g_wt = 30.000 - 22.345 = 7.655 | tagged_g 22.345 pending_g 7.655 | PASS | receipt M2627RMO0030 |  |
| GM-003 | gm tagging (Live API) | Missing / zero / negative / non-numeric piece Gross Wt | gm line pending 1 | 422 for each; nothing created | statuses [422, 422, 422, 422]; live pieces 2 | PASS | http log |  |
| GM-004 | gm tagging (Live API) | Overweight beyond the 0.050 g tolerance is a soft warning | pending 7.655 g; tag 1 piece of 8.000 g | 201; piece created; warnings[] says tagged weight 30.345g exceeds 30.000g | HTTP 201 code=None msg=None; warnings ['Tagged gross weight 30.345g now exceeds the purchased 30.000g for this line.'] | PASS | key qa-QA1-t-e280fcc9ef4c |  |
| GM-005 | gm tagging (Live API) | More weight items than pending pieces | gm line fully tagged (3/3) | 409 'Only 0 piece(s) pending' | HTTP 409 code=conflict msg=Only 0 piece(s) pending for this line; cannot tag 1. | PASS | key qa-QA1-t-42ab0a36b281 |  |
| GM-006 | gm tagging (Live API) | Purity lookup: line purity not in the Purity master | gm line purity 91.6 (no master row for Silver) | 422 'purity 91.6% is not in the Purity master'; nothing created; refusal carries idempotency_checked | HTTP 422 code=validation_error msg=Line 2: purity 91.6% is not in the Purity master for this product type, so its pieces can't get a valid Tag Number. Add it under Products → Meta Data → Purity (or correct the purchase line) before tagging.; details {'idempotency_checked': True} | PASS | key qa-QA1-t-cacbdc36bccc |  |
| GM-007 | gm tagging (Live API) | gm line given a quantity instead of weights | gm line | 422 'priced by weight: enter each piece's weight details' | HTTP 422 code=validation_error msg=Line 2 is priced by weight: enter each piece's weight details instead of a quantity. | PASS | key qa-QA1-t-2818096ac341 |  |
| GM-008 | gm tagging (Live API) | gm line with an empty items list | gm line | 422 'Enter at least one piece to tag' | HTTP 422 code=validation_error msg=Enter at least one piece to tag. | PASS | key qa-QA1-t-aed6af706119 |  |
| GM-009 | gm tagging (Live API) | Mixed receipt: Piece row tagged by quantity in the same receipt | row 3 Piece 2 @ 75 | 201; 2 piece assets (PC tags, rate 75); gm rows unaffected | HTTP 201 code=None msg=None; ['QBQA1-PC-000039', 'QBQA1-PC-000040'] | PASS | key qa-QA1-t-f5dd3be15546 |  |
| GM-010 | gm tagging (Live API) | gm void and retag | gm line fully tagged | void 204 -> pending 1 & pending_g up by that weight; retag 1 piece 201 with a new tag | void 204; after void pending 1 tagged_g 22.345; retag HTTP 201 code=None msg=None | PASS | product 38 |  |
| GM-011 | gm tagging (Live API) | Purchase-to-inventory traceability (asset detail overlay) | a gm asset of this receipt | GET /inventory/{id}: purchase_id, purchase_line_no 1, receipt_number, dealer, invoice (purchase_order_number) all from the purchase | purchase_id 72 line 1 receipt M2627RMO0030 dealer {'id': 7, 'name': 'MANUAL-QA-AUTO-20261130-QA1 Dealer A'} invoice MANUAL-QA-AUTO-20261130-QA1-G-MIX | PASS | product 36 |  |
| E2E-014 | gm tagging (Browser E2E) | gm dialog requires a weight per piece | M2627RMO0043 gm line 2 pcs / 12 g; Save with empty weights | Message; no request | 'Each piece needs a Gross Weight > 0.'; 0 POSTs | PASS | XHR counter |  |
| E2E-015 | gm tagging (Browser E2E) | gm tagging with overweight warning on a mixed receipt | 6.000 g + 6.100 g (> 12.000 g) | 2 assets with 92.5 purity tags; soft warning; Piece row of the same receipt unaffected | 'Tagged 2 piece(s). Tags: QKQA1-925-000078, -079' + warning 'Tagged gross weight 12.100g now exceeds the purchased 12.000g'; Piece row still 0/2 | PASS | evidence/browser_db_verification.json, browser_fixtures.json | Pending G.Wt then shows -0.100 (see GM-012). |
| GM-012 | gm tagging (Browser E2E) | Pending G.Wt after an overweight tagging | E2E-015 | Not defined | Pending G.Wt shows -0.100 | **BLOCKED** | page text | BLOCKED — BUSINESS RULE CLARIFICATION REQUIRED: show negative pending weight or 0 with an 'over by' note? |

### E. Idempotency and concurrency

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| IDEM-001 | Idempotency (Live API) | Same key + same payload submitted twice (sequential) | Piece line 40 @ 100 (M2627RMO0031) | 1st 201 (not replayed); 2nd 201 with Idempotent-Replayed: true and identical body; 2 assets total; 1 key record; 1 audit row | 1st 201 replayed=None; 2nd 201 replayed=true; bodies equal=True; assets 2; records 1; audits 1 | PASS | key qa-QA1-k1-0d5804a8cbb9 |  |
| IDEM-002 | Idempotency (Live API) | Same key + different quantity (same user, same line) | IDEM-001 key; quantity 3 | 409 idempotency_conflict; resolution recorded_for_this_line with the recorded result; tagging_performed false; still 2 assets | HTTP 409 code=idempotency_conflict msg=This request key was already used for a different version of a tagging request on this receipt line, and that tagging is recorded. Nothing new was tagged. Its recorded result is returned with this answer.; resolution recorded_for_this_line; recorded tags ['QBQA1-PC-000042', 'QBQA1-PC-000043']; assets 2 | PASS | key qa-QA1-k1-0d5804a8cbb9 |  |
| IDEM-003 | Idempotency (Live API) | Same key + different purchase line | IDEM-001 key on line 2 | 409 idempotency_conflict, resolution not_this_operation; line 2 untouched | HTTP 409 code=idempotency_conflict msg=This request key belongs to a different tagging operation. Nothing was tagged by this request, and no tagging was ever recorded under this key for this receipt line.; details {'tagging_performed': False, 'resolution': 'not_this_operation'} | PASS | key qa-QA1-k1-0d5804a8cbb9 |  |
| IDEM-004 | Idempotency (Live API) | Same key + same payload from a different user | IDEM-001 key, user creator2 | 409 not_this_operation; no recorded result disclosed; nothing tagged | HTTP 409 code=idempotency_conflict msg=This request key belongs to a different tagging operation. Nothing was tagged by this request, and no tagging was ever recorded under this key for this receipt line.; details {'tagging_performed': False, 'resolution': 'not_this_operation'} | PASS | key qa-QA1-k1-0d5804a8cbb9 |  |
| IDEM-005 | Idempotency (Live concurrent API) | Five simultaneous requests with the same key (true parallel HTTP) | Piece line; quantity 1; 5 concurrent POSTs | Exactly 1 asset created; all 5 answers 201 with the same tag; 4 replayed; 1 key record | statuses [201, 201, 201, 201, 201]; distinct tag sets {('QBQA1-PC-000044',)}; replayed 4; assets 2->3; records 1; all requests in flight together=True | PASS | key qa-QA1-conc-866a2470b829 |  |
| IDEM-006 | Idempotency (Live concurrent API) | Two different keys racing for the final pending quantity (parallel) | line 2 (3 pcs): tag 1, then 2 keys each ask for the last 2 at once | Exactly one 201 and one 409 'Only 0 piece(s) pending'; line ends at 3/3, never 5 | statuses [201, 409]; messages ['Only 0 piece(s) pending for this line; cannot tag 2.', '']; line 2 live pieces 3; records 0+1 | PASS | keys qa-QA1-racea-782f4adafb48, qa-QA1-raceb-23f382ecad25 |  |
| IDEM-007 | Idempotency (Live API (simulated loss)) | Server commits but the response is lost; client retries with the same key | Client sends, discards the answer (simulated loss after commit), retries | Retry 201 replayed with the original tags; only 1 asset added | assets 3->4 (first, answer dropped) -> 4 after retry; retry 201 replayed=true | PASS | key qa-QA1-lost-674e38f1e716 | Simulated: the client ignores the committed answer (network loss after commit). |
| IDEM-008 | Idempotency (Live API) | Server never receives the first attempt; retry is processed as new | 1st attempt sent to a closed port (connection refused), retry to the real server with the same key | 1st attempt: connection error, nothing recorded; retry 201 NOT replayed; 1 asset added | 1st: ConnectError (ConnectError); records after 1st 0; retry 201 replayed=None; assets 4->5 | PASS | key qa-QA1-never-c328ebdafbb8 |  |
| IDEM-011 | Idempotency (Live API) | Malformed Idempotency-Key values | keys: 'short', 'has space key', 129 chars, 'bad/slash1', non-ASCII, empty | 422 validation_error for each; nothing created; nothing recorded | [('short', 422, 'validation_error'), ('has space ke', 422, 'validation_error'), ('xxxxxxxxxxxx', 422, 'validation_error'), ('bad/slash1', 422, 'validation_error'), ('ключ-ключ-кл', 'client refused: UnicodeEncodeError', None), ('', 422, 'validation_error')]; assets 5->5 | PASS | http log | Non-ASCII keys cannot be sent as an HTTP header by the client (rejected before sending). |
| IDEM-012 | Idempotency (Live API) | Missing Idempotency-Key header | POST /inventory/tag without the header | 422 'Idempotency-Key header is required'; nothing created | HTTP 422 code=validation_error msg=An Idempotency-Key header is required: generate one per tagging operation and send the same key again only when retrying that operation. | PASS | http log |  |
| IDEM-013 | Idempotency (Live API) | Idempotency conflict leaves no trace | IDEM-002/003/004 conflicts | Still exactly 1 record for the key; no additional audit rows; line counts unchanged | records 1; audits 1 | PASS | key qa-QA1-k1-0d5804a8cbb9 |  |
| IDEM-015 | Idempotency (Live API) | Status lookup of an existing request (own key) | IDEM-001 key, same user | 200 status 'recorded', receipt, line id and the original result | HTTP 200 code=None msg=None; recorded line 83 created 2 | PASS | key qa-QA1-k1-0d5804a8cbb9 |  |
| IDEM-016 | Idempotency (Live API) | Status lookup of another user's request | IDEM-001 key, user creator2; compare with a never-used key | 404 not_found, details.recorded false — identical to a never-used key (no disclosure) | other user's key: HTTP 404 code=not_found msg=No completed tagging is recorded under this request key for you. {'recorded': False}; unused key: HTTP 404 code=not_found msg=No completed tagging is recorded under this request key for you.; identical=True | PASS | key qa-QA1-k1-0d5804a8cbb9 |  |
| IDEM-017 | Idempotency (Live API) | Permission revoked after a committed request whose answer was lost | creator tags (answer dropped); admin removes inventory:create; creator retries same key; then status lookup | Retry 403 permission_denied WITHOUT idempotency_checked (stays unresolved); status lookup 200 'recorded' (inventory:read); asset count +1 only | retry HTTP 403 code=None msg=You do not have permission to perform this action details=None; status lookup 200 recorded; assets 5->6 | PASS | key qa-QA1-perm-4c33983e941d |  |
| IDEM-018 | Idempotency (Live API) | Permission restored, then the same request is retried | after IDEM-017; admin restores inventory:create | 201 replayed (Idempotent-Replayed: true), same tag as recorded; no new asset | HTTP 201 code=None msg=None replayed=true; same as recorded=True; assets 6->6 | PASS | key qa-QA1-perm-4c33983e941d |  |
| IDEM-025 | Idempotency (Live API) | Retry with extra undeclared fields / different key order counts as the same request | IDEM-001 key; body re-ordered + 'category_id' added | 201 replayed (fingerprint covers declared fields only); no new asset | HTTP 201 code=None msg=None replayed=true; assets 6->6 | PASS | key qa-QA1-k1-0d5804a8cbb9 |  |
| IDEM-026 | Idempotency (Live API) | Keys are case-sensitive (opaque) | upper-case variant of IDEM-001 key, same body | Treated as a different key: processed as a new tagging (201, not replayed) | HTTP 201 code=None msg=None replayed=None; assets 6->8 | PASS | key QA-QA1-K1-0D5804A8CBB9 | Documented: keys are client-generated and opaque; case differences make a new key. |
| IDEM-027 | Idempotency (Live API) | Refusals before the key check carry no idempotency_checked marker; after it they do | unknown receipt (before lock) vs over-quantity (after lock) | 404 without marker; 409 with details.idempotency_checked = true | before lock: HTTP 404 code=not_found msg=No purchase found for Receipt No 'NOPE-XYZ' {}; after lock: HTTP 409 code=conflict msg=Only 0 piece(s) pending for this line; cannot tag 1. {'idempotency_checked': True} | PASS | http log |  |
| IDEM-028 | Idempotency (Live API) | A refused request does not consume its key | key used for an over-quantity request (409), then for a valid request | First 409 (no record); second with same key but valid body 201 processed new | 1st HTTP 409 code=conflict msg=Only 32 piece(s) pending for this line; cannot tag 999.; 2nd 201 replayed=None; records 1 | PASS | key qa-QA1-reuse-051a823747f6 |  |
| IDEM-010 | Idempotency (Isolated (2 processes)) | Retry after a backend restart | Throw-away copy of silvix.db; process A tags 2 pieces (key K); a NEW Python process B (restarted app) retries K | 201 replayed with the identical body; still 2 assets; 1 key record | Process 24960 tagged ['BANG-PC-000065', 'BANG-PC-000066']; process 27804: 201 replayed=true same_body=True; assets 2; records 1 | PASS | evidence/isolated_phase1.json, isolated_phase2.json | The running dev backend was not restarted (instruction). Restart simulated by a fresh interpreter on a DB copy. |
| IDEM-014 | Idempotency (Isolated) | Conflict with an undetermined outcome (record without a stored result) | DB COPY: a key row for this user/line with response NULL (tampered on the copy only) | 409 idempotency_conflict, resolution 'undetermined', tagging_performed false | 409 idempotency_conflict resolution=undetermined tagging_performed=False | PASS | evidence/isolated_phase1.json | Cannot occur through the API; injected on the isolated copy. |
| IDEM-009 | Idempotency (Browser E2E) | Retry after a browser reload (server committed, answer lost) | M2627RMO0039; XHR patched so the app sees a network error after the server answered 201 | Operation kept in sessionStorage; after reload a banner lists it; 'Retry the same tagging' replays; no duplicates | Server 201 (tags 073-075); UI: 'did not confirm … Retry the same tagging'; after reload banner 'Unconfirmed tagging … 3 piece(s)'; Retry -> 'This tagging had already been saved — nothing was tagged twice. Tags: QBQA1-PC-000073, 074, 075'; sessionStorage emptied; DB 3 pieces, 1 key | PASS | evidence/browser_db_verification.json, browser_fixtures.json |  |
| IDEM-019 | Idempotency (Browser E2E) | sessionStorage unusable on page load | sessionStorage filled to quota, page reloaded | Tagging disabled with an explanation; Tag buttons disabled | Banner 'Tagging is disabled in this browser window…'; Tag disabled on M2627RMO0040 | PASS | page text | Simulated by exhausting the storage quota. |
| IDEM-020 | Idempotency (Browser E2E) | sessionStorage becomes unusable while the dialog is open | Dialog open, then storage filled; Save & Tag | Refused before sending; nothing tagged | 0 POST /inventory/tag; message 'Tagging is disabled…'; no entry stored; line still 0 tagged | PASS | XHR counter, DB line 96 |  |
| IDEM-021 | Idempotency (Browser E2E) | Corrupted stored operation | Entry v1:19:M2627RMO0042:99 = '{this is not json' | Kept unchanged, never sent, line blocked | Line shows 'Resolve'; dialog 'saved data is damaged … never sent again … no usable request key'; only Close; no POST; entry unchanged | PASS | XHR log, sessionStorage |  |
| IDEM-022 | Idempotency (Browser E2E) | Old / unsupported operation format | Entry with version 2 and a never-used key | Blocked; Check status -> not recorded -> explicit clear | Blocked ('saved by a different version'); Check status -> 'Nothing was saved under this request…'; 'I have checked the counts — clear it' -> cleared; Tag re-enabled | PASS | page messages |  |
| IDEM-023 | Idempotency (Browser E2E) | Fingerprint mismatch (and its key WAS committed) | Entry whose fingerprint ≠ payload; key committed for this line via API | Blocked; Check status finds the recorded tagging and settles it | Blocked ('no longer matches its own check value'); Check status -> 'This tagging had been saved — nothing was tagged twice. Tags: QBQA1-PC-000076'; entry removed | PASS | page messages, DB line 99 |  |
| IDEM-024 | Idempotency (Browser E2E) | Unresolvable operation with no valid key (safety) | Corrupt entry without a key; plus an entry that cannot be attributed to any line | Never sent, never deleted, tagging blocked | Corrupt: line blocked, only Close. Unattributable: every Tag button disabled with 'continue in a new browser tab' | PASS | page text |  |
| IDEM-024B | Idempotency (Browser E2E) | Recovery path for an operation that has no usable key | As IDEM-024 | Not defined by the business rules | Only recovery is to confirm counts with an administrator and continue in a new tab (data kept in the old tab) | **BLOCKED** | UI texts | BLOCKED — BUSINESS RULE CLARIFICATION REQUIRED: is 'use a new tab' an acceptable recovery, or should an admin-confirmed discard exist? |
| IDEM-014-UI | Idempotency (Browser E2E) | Idempotency conflict + acknowledgement in the UI | Valid stored op for line 97 using a key already committed on line 98 (same user) | Retry -> 'belongs to a different tagging', marked; acknowledgement clears it; nothing tagged on line 97 | Exactly so: message, conflict mark stored, 'I have checked the counts — start a new tagging' -> 'Counts confirmed…'; line 97 still 0 tagged, line 98 1 | PASS | evidence/browser_db_verification.json, browser_fixtures.json |  |
| IDEM-017-UI | Idempotency (Browser E2E) | Permission revoked mid-operation — browser flow | Would need signing in as a QA user in the browser | Op kept; status check recovers | Not executed in the browser | **NOT RUN** | — | The browser profile shares its login (localStorage) with your open tab; signing in as a QA user would replace your session. Covered by API IDEM-017/018 and frontend unit tests 28-30. |
| IDEM-029 | Idempotency (Backend automated (pytest)) | Unique key index is the final guard against a racing duplicate | Isolated pytest DB | Test passes | Passed | PASS | pytest test_tagging_hardening::test_unique_key_index_is_the_final_guard |  |
| IDEM-030 | Idempotency (Backend automated (pytest)) | Conflict found under the purchase lock is rolled back | Isolated pytest DB | Test passes | Passed | PASS | pytest test_tagging_hardening::test_conflict_found_under_the_lock_is_rolled_back |  |

### E2. Additional concurrency (automated)

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| CONC-001 | Concurrency (Backend automated (pytest)) | Concurrent piece tagging is serialised and never exceeds quantity (in-process) | Isolated pytest DB | Test passes | Passed | PASS | pytest test_piece_tagging::test_concurrent_tagging_is_serialised_and_never_exceeds_the_quantity |  |
| CONC-002 | Concurrency (Backend automated (pytest)) | Concurrent void vs cancel / amendment (SQLite) | Isolated pytest DB | Test passes | Passed | PASS | pytest test_inventory_void_concurrency (7 passed) |  |
| CONC-003 | Concurrency (Backend automated (pytest)) | Concurrent purchase posting/amendment | Isolated pytest DB | Test passes | Passed | PASS | pytest test_purchase_concurrency (8 passed) |  |

### F. Purchase amendments and lifecycle

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| LIFE-001 | Amend/lifecycle (Live API) | Amendment needs a reason (5-500 chars after trimming) | Posted M2627RMO0032 | no reason 422; '  abc  ' 422; nothing changed | no reason 422; short 422 | PASS | purchase 74 |  |
| LIFE-002 | Amend/lifecycle (Live API) | Amendment with no changes | unchanged body + reason | 422 'No changes to amend.' | HTTP 422 code=validation_error msg=No changes to amend. | PASS | purchase 74 |  |
| LIFE-003 | Amend/lifecycle (Live API) | Switch a tagged Piece row to gm | line 1 has 3 tagged pieces | 409 'Transaction Type cannot change — 3 piece(s) are already tagged' | HTTP 409 code=conflict msg=Line 1: Transaction Type cannot change — 3 piece(s) are already tagged from this line (their Tag Numbers and purity depend on it). | PASS | line 86 |  |
| LIFE-004 | Amend/lifecycle (Live API) | Switch a tagged gm row to Piece | line 2 has 1 tagged piece | 409 'Transaction Type cannot change' | HTTP 409 code=conflict msg=Line 2: Transaction Type cannot change — 1 piece(s) are already tagged from this line (their Tag Numbers and purity depend on it). | PASS | line 87 |  |
| LIFE-005 | Amend/lifecycle (Live API) | Switch an UNTAGGED posted row Piece -> gm | line 3 (Piece, 0 tagged) | 200; line becomes gm; change log row for Transaction Type with old 'Piece'/new 'gm' and the reason | HTTP 200 code=None msg=None; logs [('transaction_type', 'Piece', 'gm', 'MANUAL-QA-AUTO-20261130-QA1 amendment')] | PASS | line 88 |  |
| LIFE-006 | Amend/lifecycle (Live API) | Change Category on a tagged line | line 1 tagged | 409 'Category cannot change' | HTTP 409 code=conflict msg=Line 1: Category cannot change — 3 piece(s) are already tagged from this line (their Tag Numbers and purity depend on it). | PASS | line 86 |  |
| LIFE-007 | Amend/lifecycle (Live API) | Piece Rate amendment propagates to in-stock pieces only; voided keeps its rate | line 1: 3 tagged; void 1; amend rate 250 -> 275 | 200; 2 in-stock pieces pcs_rate/total 275; voided piece still 250; 2 'purchase_rate_amend' audits; line value 4x275=1100 | HTTP 200 code=None msg=None; pieces [(54, 'voided', 250, 250), (55, 'in_stock', 275, 275), (56, 'in_stock', 275, 275)]; rate audits 2; line value 1100.00 | PASS | line 86 |  |
| LIFE-008 | Amend/lifecycle (Live API) | Quantity below the active tagged quantity | line 1: 2 live tagged (1 voided) | pcs 1 -> 409 'must be >= Tagged Qty' | HTTP 409 code=conflict msg=Line 1: Purchased Qty 1 would be less than the 2 piece(s) already tagged. Purchased Qty must be >= Tagged Qty. | PASS | line 86 |  |
| LIFE-009 | Amend/lifecycle (Live API) | Quantity equal to the active tagged quantity (after voiding) | line 1: 2 live tagged; pcs 4 -> 2 | 200; Purchased 2 = Tagged 2; Pending 0; line value 2 x 275 = 550 | HTTP 200 code=None msg=None; pcs 2 tagged 2 pending 0 value 550.00 | PASS | line 86 |  |
| LIFE-010 | Amend/lifecycle (Live API) | gm Gross Wt below the weight already tagged | line 2: 9.000 g tagged; gross 20 -> 8 | 409 'Gross Wt 8 would be less than the 9.000g already tagged' | HTTP 409 code=conflict msg=Line 2: Gross Wt 8.000 would be less than the 9.000g already tagged from this line. | PASS | line 87 |  |
| LIFE-011 | Amend/lifecycle (Live API) | Dealer amendment carries to live pieces only | dealer A -> B; line 1 has 2 live + 1 voided | 200; live pieces dealer B; voided piece keeps dealer A; change log dealer old/new | HTTP 200 code=None msg=None; pieces (status, dealer) [('voided', 7), ('in_stock', 8), ('in_stock', 8), ('in_stock', 8)] | PASS | purchase 74 |  |
| LIFE-012 | Amend/lifecycle (Live API) | Section amendment moves live pieces (and floor) | line 1 section 3 -> 9 | 200; live pieces section 9 (+ its floor); voided piece keeps section 3 | HTTP 200 code=None msg=None; pieces [('voided', 3, 71), ('in_stock', 9, 71), ('in_stock', 9, 71)] | PASS | line 86 |  |
| LIFE-013 | Amend/lifecycle (Live API) | Product Type change after posting | posted purchase | 409 'cannot be changed after posting' | HTTP 409 code=conflict msg=Product Type cannot be changed after posting. If it is wrong, delete the purchase (only possible while nothing is tagged) and enter it again. | PASS | purchase 74 |  |
| LIFE-014 | Amend/lifecycle (Live API) | Transaction Date moved to another financial year | date -> 2025-03-31 | 409 'must stay in financial year 2627' | HTTP 409 code=conflict msg=Transaction Date must stay in financial year 2627 — Receipt No M2627RMO0032 was issued in that year. | PASS | purchase 74 |  |
| LIFE-015 | Amend/lifecycle (Live API) | Remove a tagged line | drop line 1 from the amendment | 409 'cannot be removed — pieces are already tagged' | HTTP 409 code=conflict msg=Line 1 cannot be removed — 2 piece(s) are already tagged from it. Only untagged lines can be removed. | PASS | line 86 |  |
| LIFE-016 | Amend/lifecycle (Live API) | Amendment that would break a posting rule (R6) | line 3 (gm) purity -> 0 | 422 'Cannot amend this purchase: ... Purity % is required' | HTTP 422 code=validation_error msg=Cannot amend this purchase: Line 3: Purity % is required. | PASS | line 88 |  |
| LIFE-017 | Amend/lifecycle (Live API) | Unauthorised amendment and cancellation | user without purchase:amend / purchase:cancel | 403 for both; purchase unchanged | amend 403; cancel 403 | PASS | purchase 74 |  |
| LIFE-018 | Amend/lifecycle (Live API) | Audit history is complete and ordered | after LIFE-005..012 | GET history: post (amendment 0) + one amendment_no per successful amendment (5), each with reason and old/new values; refused attempts leave no rows | amendment numbers [0, 1, 2, 3, 4, 5]; rows 24; piece-rate row [('250', '275'), ('10', '0')] | PASS | purchase 74 history |  |
| LIFE-019 | Amend/lifecycle (Live API) | Historical values are not silently rewritten | after amendments | Change log keeps old values; voided piece keeps rate 250, dealer A, section 3; tag audits unchanged | voided piece (250, 7, 3, 'voided') | PASS | product 54 |  |
| LIFE-020 | Amend/lifecycle (Live API) | Cancel a Piece purchase | life purchase (Piece + gm, live + voided pieces) | 200 cancelled; live pieces reversed; voided unchanged; 'cancel' + 'reverse' log rows; excluded from list totals | HTTP 200 code=None msg=None; product statuses {'reversed': 3, 'voided': 1} | PASS | purchase 74 |  |
| LIFE-021 | Amend/lifecycle (Live API) | Cancel a gm-only purchase with tagged pieces | new gm purchase, 1 piece tagged | 200 cancelled; piece reversed | HTTP 200 code=None msg=None; piece reversed | PASS | purchase 75 M2627RMO0033 |  |
| LIFE-022 | Amend/lifecycle (Live API) | Cancellation reason validation | posted purchase; reason 'abc' | 422; still posted | HTTP 422 code=None msg=body.reason: String should have at least 5 characters | PASS | purchase 76 |  |
| LIFE-023 | Amend/lifecycle (Live concurrent API) | Concurrent tagging and quantity amendment never over-tag (parallel) | Piece line 4, 2 tagged; at once: tag 2 more AND amend pcs 4 -> 2 | Exactly one succeeds; final tagged <= purchased; pending >= 0 | tag 409, amend 200; final pcs 2 tagged 2 pending 0 | PASS | purchase 77 key qa-QA1-cc-24afdb3ecd4c |  |
| LIFE-024 | Amend/lifecycle (Backend automated (pytest)) | Piece-rate amendment never rewrites a non-in-stock (e.g. sold) piece | Isolated pytest DB | Test passes | Passed | PASS | pytest test_tagging_hardening::test_rate_amendment_never_rewrites_a_sold_piece |  |
| LIFE-025 | Amend/lifecycle (Backend automated (pytest)) | gm-line rate amendments do not touch pieces | Isolated pytest DB | Test passes | Passed | PASS | pytest test_tagging_hardening::test_gm_line_rate_amendments_do_not_touch_pieces |  |
| LIFE-026 | Amend/lifecycle (Backend automated (pytest)) | Qty amendment waits for a running tagging (and vice versa) — engineered interleaving | Isolated pytest DB | Test passes | Passed | PASS | pytest test_tagging_hardening::test_qty_amendment_waits_for_a_running_tagging / test_tagging_waits_for_a_running_qty_amendment |  |

### G. Inventory list and asset details

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| INV-001 | Inventory (Live API) | Piece asset fields in the inventory list | acceptance assets (search by receipt) | transaction_type 'piece', pcs_rate 250.00, purchase_rate 0, weights 0, purity null | 4 rows; sample {'tag_number': 'QBQA1-PC-000025', 'transaction_type': 'piece', 'pcs_rate': '250.00', 'purchase_rate': '0.00', 'gross_wt': '0.000', 'purity': None} | PASS | GET /inventory?search=<receipt> |  |
| INV-002 | Inventory (Live API) | gm asset fields | gm assets of the G-MIX receipt | transaction_type 'gm', weights > 0, purity label 92.5 | 3 gm rows; sample {'tag_number': 'QKQA1-925-000036', 'gross_wt': '10.000', 'net_wt': '10.000', 'pure_wt': '9.250', 'purity': {'id': 3, 'label': '92.5'}} | PASS | GET /inventory |  |
| INV-003 | Inventory (Live API) | Legacy inventory with empty Transaction Type (read-only check of existing rows) | existing non-QA products | Listed with transaction_type null; detail loads 200 | product 16: HTTP 200 code=None msg=None tt=None purchase_rate=0.00 | PASS | product 16 (read only) |  |
| INV-004 | Inventory (Live API) | Non-Tag Entry asset via API (valid) | QA name, Silver / QA category / sub / purity 92.5 / section 8, gross 4.5 | 201; auto tag; transaction_type null; no receipt; net 4.500 (pure weight per the code's 3-dp quantize) | HTTP 201 code=None msg=None; tag QKQA1-925-000061 tt None net 4.500 pure 4.162 | PASS | product 61 | Pure Wt 4.5 x 92.5% = 4.1625 is stored as 4.162 (half-even). Weight rounding convention is not defined — see CALC-016. |
| INV-005 | Inventory (Live API) | Non-Tag Entry cannot claim a Receipt Number | receipt_number set | 422 'Receipt Number cannot be entered on a direct entry' | HTTP 422 code=validation_error msg=Receipt Number cannot be entered on a direct entry. Items received on a purchase must be tagged from the receipt (Products → Add). | PASS | http log |  |
| INV-006 | Inventory (Live API) | Find the Asset by tag (case-insensitive) | a piece tag in lower case | 200 with that asset; transaction_type piece | HTTP 200 code=None msg=None; QBQA1-PC-000025 | PASS | tag QBQA1-PC-000025 |  |
| INV-007 | Inventory (Live API) | Piece asset detail links to purchase row and receipt | acceptance asset | purchase_id, purchase_line_no 1, receipt_number, purchase_date, dealer from the purchase | purchase 70 line 1 receipt M2627RMO0028 date 2026-11-30 dealer {'id': 7, 'name': 'MANUAL-QA-AUTO-20261130-QA1 Dealer A'} | PASS | product 25 |  |
| INV-008 | Inventory (Live API) | Void validation: reason required; second void refused | an acceptance asset is NOT voided; use a G-MIX piece | reason '' -> 422; reason 'abc' -> 422; valid -> 204; second void -> 409 | statuses [422, 422, 204, 409] | PASS | product 62 |  |
| INV-009 | Inventory (Live API) | Invalid asset access | ids 999999999, 'abc'; tag 'NO-SUCH-TAG' | 404, 422, 404 | 404, 422, 404 | PASS | http log |  |
| INV-010 | Inventory (Live API) | Tagged inventory is read-only | Tagged piece QBQA1-PC-000025; Admin user (inventory:update) | PUT 409, PATCH 409, POST image 409 | Admin: PUT 409, PATCH 409, POST image 409 ('...is tagged and read-only'); row unchanged (updated_at 2026-11-30 10:23:35) | PASS | evidence/inv010_admin_rerun.json | First run used the QA creator, who lacks inventory:update, and correctly got 403 (recorded as SEC-011). Re-run as Admin. |
| INV-011 | Inventory (Live API) | Search, filters and status filter | QA run data | f_tag_number exact tag -> 1 row; search by run name prefix finds the Non-Tag item; status=reversed lists reversed QA pieces; default list excludes reversed/voided | by tag 1; by name 1; reversed 6; default(in_stock) 0 | PASS | GET /inventory |  |
| INV-012 | Inventory (Live API) | Voided pieces in the inventory list (status=voided) | QA voided pieces exist | Not defined: docs state voided pieces are reachable via Find the Asset and GET /inventory/{id} | status=voided returns 0 rows (the list always excludes soft-deleted rows) | **BLOCKED** | GET /inventory?status=voided | BLOCKED — BUSINESS RULE CLARIFICATION REQUIRED: should the list offer voided pieces? |
| INV-013 | Inventory (Live API) | List summary totals match the rows | search by acceptance receipt | summary.count 4, total_pcs 4, total_amount 1000.00 | summary {'count': 4, 'total_pcs': 4, 'total_gross_wt': '0.000', 'total_net_wt': '0.000', 'total_pure_wt': '0.000', 'total_amount': '1000.00'} | PASS | GET /inventory |  |
| INV-014 | Inventory (Live API) | No duplicate Tag Numbers across all inventory (DB) | whole products table | 0 duplicate tag_number groups | 0 duplicate groups | PASS | DB |  |
| E2E-012 | Inventory (Browser E2E) | Inventory list display by transaction type | Inventory List page | Piece: Txn 'Piece', Purchase Rate '250.00 / piece', weights '—'; gm: weights & purity; legacy: Txn '—' | Piece rows '250.00 / piece', weights '—', purity '—'; gm rows 10.000/12.345 g, purity 92.5; legacy SSS-999-* rows Txn '—' | PASS | DOM table extract |  |
| E2E-013 | Inventory (Browser E2E) | Asset details of a Piece asset | /products/products/inventory/65/view | Transaction Type Piece; Purity 'Not applicable'; weights '—'; Purchase Rate 250 per piece; purchase linkage | As expected incl. Receipt M2627RMO0037, Line 1, dealer, invoice, purchase date; Total ₹250.00 | PASS | Page text |  |
| E2E-016 | Inventory (Browser E2E) | Void Tag from the inventory list | QBQA1-PC-000080 (QA) | Empty reason refused; valid reason voids; leaves in-stock list | 'Enter a reason (min 5 characters).' then 'Tag QBQA1-PC-000080 voided'; DB status voided; line pending back to 1 | PASS | evidence/browser_db_verification.json, browser_fixtures.json |  |
| INV-016 | Inventory (Browser E2E) | Export (inventory Excel export, asset 'Export PDF') | Inventory List / Asset page | File generated with correct columns | Not executed | **NOT RUN** | — | Requires downloading files through the browser; needs your permission. Export column mapping inspected in code (InventoryListPage exportValue uses purchaseRateDisplay). |
| INV-015 | Inventory (Browser E2E) | Purchase Rate of receipt-tagged gm assets | gm assets QKQA1-925-* | Not defined | purchase_rate is never set by gm tagging, so the list shows 0.00 | **BLOCKED** | E2E-012 extract | BLOCKED — BUSINESS RULE CLARIFICATION REQUIRED: should gm assets carry a purchase rate (e.g. the line's Rate/Grm)? |

### H. Non-Tag Entry regression

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| NT-002 | Non-Tag Entry (Isolated API) | API enforces: Product Type required | POST /inventory on the isolated DB copy (Admin) | 422 validation error; nothing created | 201 created; net_wt=4.000 gross_wt=4.000 | **FAIL** | evidence/isolated_phase1.json | DEF-01 (High): no server-side validation of the Non-Tag Entry rules. |
| NT-003 | Non-Tag Entry (Isolated API) | API enforces: Category required | POST /inventory on the isolated DB copy (Admin) | 422 validation error; nothing created | 201 created; net_wt=4.000 gross_wt=4.000 | **FAIL** | evidence/isolated_phase1.json | DEF-01 (High): no server-side validation of the Non-Tag Entry rules. |
| NT-004 | Non-Tag Entry (Isolated API) | API enforces: Subcategory required | POST /inventory on the isolated DB copy (Admin) | 422 validation error; nothing created | 201 created; net_wt=4.000 gross_wt=4.000 | **FAIL** | evidence/isolated_phase1.json | DEF-01 (High): no server-side validation of the Non-Tag Entry rules. |
| NT-005 | Non-Tag Entry (Isolated API) | API enforces: Purity required | POST /inventory on the isolated DB copy (Admin) | 422 validation error; nothing created | 201 created; net_wt=4.000 gross_wt=4.000 | **FAIL** | evidence/isolated_phase1.json | DEF-01 (High): no server-side validation of the Non-Tag Entry rules. |
| NT-006 | Non-Tag Entry (Isolated API) | API enforces: Section required | POST /inventory on the isolated DB copy (Admin) | 422 validation error; nothing created | 201 created; net_wt=4.000 gross_wt=4.000 | **FAIL** | evidence/isolated_phase1.json | DEF-01 (High): no server-side validation of the Non-Tag Entry rules. |
| NT-007 | Non-Tag Entry (Isolated API) | API enforces: Gross Weight > 0 (zero) | POST /inventory on the isolated DB copy (Admin) | 422 validation error; nothing created | 201 created; net_wt=0.000 gross_wt=0 | **FAIL** | evidence/isolated_phase1.json | DEF-01 (High): no server-side validation of the Non-Tag Entry rules. |
| NT-008 | Non-Tag Entry (Isolated API) | API enforces: Gross Weight > 0 (negative) | POST /inventory on the isolated DB copy (Admin) | 422 validation error; nothing created | 201 created; net_wt=-2.000 gross_wt=-2 | **FAIL** | evidence/isolated_phase1.json | DEF-01 (High): no server-side validation of the Non-Tag Entry rules. |
| NT-009 | Non-Tag Entry (Isolated API) | API enforces: Net Weight validation (Less Wt > Gross Wt) | POST /inventory on the isolated DB copy (Admin) | 422 validation error; nothing created | 201 created; net_wt=-1.000 gross_wt=4.000 | **FAIL** | evidence/isolated_phase1.json | DEF-01 (High): no server-side validation of the Non-Tag Entry rules. |
| NT-010 | Non-Tag Entry (Isolated API) | API enforces: Completely empty request | POST /inventory on the isolated DB copy (Admin) | 422 validation error; nothing created | 201 created; net_wt=0.000 gross_wt=0 | **FAIL** | evidence/isolated_phase1.json | DEF-01 (High): no server-side validation of the Non-Tag Entry rules. |
| NT-011 | Non-Tag Entry (Isolated API) | Dealer and Product Label are optional | Valid item without dealer / label | 201 | 201 | PASS | evidence/isolated_phase1.json |  |
| NT-012 | Non-Tag Entry (Isolated API) | Unknown Purity id rejected | purity_id 999999 | 4xx, nothing created | 409 'This conflicts with an existing record. Please refresh and try again.' | PASS | evidence/isolated_phase1.json | Generic 409 message — DEF-05 (Low). |
| NT-001 | Non-Tag Entry (Browser E2E) | Non-Tag Entry form enforces required fields | Empty Non-Tag Entry form; click Save | Errors for Product Type, Category, Subcategory, Purity, Section, Gross Wt; nothing saved | Saved immediately: 'Product added — tag ITM-NA-000082' (product 82: no type, category, purity, section; gross 0) | **FAIL** | browser_db_verification.json (nontag_82) | DEF-01 (High). The created record (id 82, name 'Item') was not cleaned up. |
| NT-013 | Non-Tag Entry (Live API + Browser) | Non-Tag item creation & display (valid) | INV-004 item (QA name) | Listed with Txn Type '—', legacy purchase-rate display | Listed; Txn Type '—' | PASS | INV-004, E2E-012 |  |

### H2. Legacy compatibility

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| LEG-001 | Legacy (Backend automated (pytest)) | Legacy line (NULL type) keeps the combined calculation until converted | Isolated pytest DB | Test passes | Passed | PASS | pytest test_purchase_transaction_type::test_legacy_line_keeps_the_combined_calculation_until_converted |  |
| LEG-002 | Legacy (Backend automated (pytest)) | Legacy line is tagged by weight and its assets keep an empty type | Isolated pytest DB | Test passes | Passed | PASS | pytest test_tagging_hardening::test_legacy_line_is_tagged_by_weight_and_keeps_an_empty_type |  |
| LEG-003 | Legacy (Backend automated (pytest)) | Non-Tag Entry assets keep working with no transaction type | Isolated pytest DB | Test passes | Passed | PASS | pytest test_tagging_hardening::test_non_tag_entry_assets_keep_working_with_no_transaction_type |  |

### I. Authorization and security

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| SEC-001 | Security (Live API) | Unauthenticated access | no token | 401 on receipt, tag, tag-requests, inventory list, purchases | [401, 401, 401, 401, 401] | PASS | http log |  |
| SEC-002 | Security (Live API) | Tampered / garbage bearer token | token with altered signature | 401 | [401, 401] | PASS | http log |  |
| SEC-003 | Security (Live API) | Admin (superuser) can perform every tagging operation | dev_admin | receipt 200, tag 201, status 200 | 200, 201, 200 | PASS | key qa-QA1-t-a330d53998d1 |  |
| SEC-004 | Security (Live API) | User with inventory:read only | reader | receipt 200; tag 403; status lookup (own, none) 404; void 403; create purchase 403; Non-Tag create 403 | [200, 403, 404, 403, 403, 403] | PASS | http log |  |
| SEC-005 | Security (Live API) | User without inventory permissions | noinv (purchase:read only) | receipt 403; inventory list 403; tag 403; status 403; asset 403 | [403, 403, 403, 403, 403] | PASS | http log |  |
| SEC-006 | Security (Live API) | User without product_meta:read can still tag via API (classification is server-derived) | nometa (inventory:create, no product_meta:read) | receipt 200; tag 201; category list 403 | 200, 201, 403 | PASS | key qa-QA1-t-761c8039767a |  |
| SEC-007 | Security (Live API) | Tampered request keys in the status path | '../../etc/passwd', "x' OR '1'='1", 300 chars | 422 / 404, never 200 or 500 | [404, 422, 422] | PASS | http log |  |
| SEC-008 | Security (Live API) | Non-admin cannot manage users | creator (no user:manage) | GET/POST /rbac/users 403 | [403, 403] | PASS | http log |  |
| SEC-009 | Security (Live API) | Deactivated user: token refused on next request and login refused | QA 'inactive' user logs in, admin deactivates | after deactivation: request 401; login 401/403 | before 200; after 401; login 403 | PASS | user 26 |  |
| SEC-010 | Security (Live API) | Unauthorised receipt and asset access by a non-inventory user is not disclosed | noinv | 403 without purchase or tag details in the body | HTTP 403 code=None msg=You do not have permission to perform this action | PASS | http log |  |
| SEC-011 | Security (Live API) | User without inventory:update cannot reach the edit endpoints | QA creator (no inventory:update) | 403 on PUT / PATCH / image | 403, 403, 403 | PASS | live_api_http_log_QA1.sanitized.jsonl (INV-010 first run) |  |
| SEC-012 | Security (Browser E2E) | UI for a user without product_meta:read | nometa user in the browser | Tagging page usable or clearly refused | Not executed in the browser | **NOT RUN** | — | Same login-sharing reason as IDEM-017-UI. API part passes (SEC-006): the page also loads purities/sections/lookups, whose behaviour without product_meta:read was not observed. |

### I2. Frontend/backend contract

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| XC-001 | Contract (API + code inspection) | First-attempt 403 (no inventory:create) is recognised as a definitive refusal by the UI | Real backend 403 body vs frontend classifier | 403 body uses the app envelope {code:'permission_denied', message} as the frontend and its unit test 29 expect | Real body is FastAPI's {'detail': 'You do not have permission…'} (require_permission raises HTTPException) -> classified 'uncertain'; the line stays blocked until Check status + acknowledgement | **FAIL** | live_api_http_log_QA1.sanitized.jsonl (IDEM-017 retry), tagOperations.ts classifyFailure | DEF-06 (Low): fail-safe, but users without permission get a blocked line instead of a clear refusal. |

### J. Silver rates

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| RATE-001 | Silver rates (Live API) | Lower purities derive from the 99.9 base (preview, nothing saved) | base 250 | 99.9 = 250.00 (not x0.999); 92.5 = 231.25; 80 = 200.00; 65 = 162.50; daily_rates row count unchanged | HTTP 200 [{'rate_group_id': 8, 'group_name': 'Silver Articles', 'purity_id': 8, 'purity_value': '90.000', 'purity_label': '90', 'rate_date': '2026-11-30', 'rate_per_gram': '225.00', 'unit': '1/gm', 'online_rat; silver [(99.9, '250.00'), (96.8, '242.00'), (92.5, '231.25'), (90.0, '225.00'), (80.0, '200.00'), (70.0, '175.00'), (65.0, '162.50')] | PASS | POST /metal-rates/daily/preview |  |
| RATE-002 | Silver rates (Live API) | Calculated rates round half-up to 2 dp | base 250.10 | 65% -> 162.565 -> 162.57; 92.5% -> 231.3425 -> 231.34 | 65 -> 162.57; 92.5 -> 231.34 | PASS | preview |  |
| RATE-003 | Silver rates (Live API) | Invalid base rates rejected | 0, -1, 'abc', missing | 422 each | [422, 422, 422, 422] | PASS | preview |  |
| RATE-004 | Silver rates (Live API) | Only rate managers may preview/set rates | reader (no metal_rate:manage) | preview 403; PUT 403 | [403, 403] | PASS | http log |  |
| RATE-005 | Silver rates (Backend automated (pytest)) | Same purity + date is unique; repeated/concurrent saves never duplicate rows | Isolated pytest DB | Test passes | Passed | PASS | pytest test_daily_base_rate::test_repeated_and_concurrent_saves_never_duplicate_rows, test_simultaneous_first_saves_are_serialised, test_first_saves_from_separate_processes_are_serialised |  |
| RATE-006 | Silver rates (Backend automated (pytest)) | IST business date is 'today' | Isolated pytest DB | Test passes | Passed | PASS | pytest test_daily_base_rate::test_today_is_the_configured_business_date |  |
| RATE-007 | Silver rates (Backend automated (pytest)) | Updating today's rate never alters history; correcting a past date changes only that date | Isolated pytest DB | Test passes | Passed | PASS | pytest test_daily_base_rate::test_updating_todays_rate_never_alters_history, test_correcting_a_past_date_changes_only_that_date |  |
| RATE-008 | Silver rates (Backend automated (pytest)) | Saving requires an active 99.9 purity; failed save rolls back completely | Isolated pytest DB | Test passes | Passed | PASS | pytest test_daily_base_rate::test_saving_requires_an_active_99_9_purity, test_a_failed_save_rolls_back_completely |  |
| RATE-009 | Silver rates (—) | Save a real daily base rate on the dev DB | dev DB | — | Not executed | **SKIPPED** | — | Saving a rate would overwrite today's non-QA rate records (rates have no QA marker). Covered by RATE-005..008 (pytest) and the read-only previews RATE-001..004. |
| RATE-010 | Silver rates (—) | Purchases keep their own rate snapshot when the daily rate changes | — | Purchase current_rate unchanged | Not executed live | **NOT RUN** | service docstring (metal_rates/service.py) | Would require changing a daily rate on the dev DB (see RATE-009). Code inspection: rate saves never touch purchases. |

### K. Database and migration integrity

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| DB-001 | Database (DB check (read-only)) | Alembic revision is the expected head | Final state of backend/silvix.db (read-only) | a9d4e1c7f3b2 (head) | ['a9d4e1c7f3b2 (head)'] | PASS | evidence/db_integrity_final.json |  |
| DB-002 | Database (DB check (read-only)) | Model / schema consistency (alembic check) | Final state of backend/silvix.db (read-only) | No new upgrade operations | ['No new upgrade operations detected.'] | PASS | evidence/db_integrity_final.json |  |
| DB-003 | Database (DB check (read-only)) | SQLite integrity_check | Final state of backend/silvix.db (read-only) | ok | ok | PASS | evidence/db_integrity_final.json |  |
| DB-004 | Database (DB check (read-only)) | Foreign key integrity | Final state of backend/silvix.db (read-only) | 0 violations | 0 violations | PASS | evidence/db_integrity_final.json |  |
| DB-005 | Database (DB check (read-only)) | No duplicate Tag Numbers (case-insensitive) | Final state of backend/silvix.db (read-only) | 0 | 0 | PASS | evidence/db_integrity_final.json |  |
| DB-006 | Database (DB check (read-only)) | No orphan inventory (missing purchase line / receipt text without line / receipt mismatch) | Final state of backend/silvix.db (read-only) | 0 / 0 / 0 | 0 / 0 / 0 | PASS | evidence/db_integrity_final.json |  |
| DB-007 | Database (DB check (read-only)) | No line over-tagged (live pieces <= Purchased Qty) | Final state of backend/silvix.db (read-only) | 0 | 0 | PASS | evidence/db_integrity_final.json |  |
| DB-008 | Database (DB check (read-only)) | In-stock pieces only on posted purchases; reversed only on cancelled | Final state of backend/silvix.db (read-only) | no in_stock on non-posted | status pairs [['in_stock', 'posted', 52], ['reversed', 'cancelled', 20], ['voided', 'cancelled', 4], ['voided', 'posted', 4]] | PASS | evidence/db_integrity_final.json |  |
| DB-009 | Database (DB check (read-only)) | Piece assets have no purity/weight, pcs 1, PC tag; asset type = line type | Final state of backend/silvix.db (read-only) | 0 / 0 | 0 / 0 | PASS | evidence/db_integrity_final.json |  |
| DB-010 | Database (DB check (read-only)) | In-stock Piece assets carry their line's current Piece Rate | Final state of backend/silvix.db (read-only) | 0 mismatches | 0 | PASS | evidence/db_integrity_final.json |  |
| DB-011 | Database (DB check (read-only)) | Idempotency keys unique; every record's tags exist on its line; exactly one 'tag' audit per key | Final state of backend/silvix.db (read-only) | 0 / 0 | 36 records; dup 0; problems 0 | PASS | evidence/db_integrity_final.json |  |
| DB-012 | Database (DB check (read-only)) | Purchase header totals reconcile with active lines (pcs, weights, Tot P.Rate) | Final state of backend/silvix.db (read-only) | 0 mismatches | 0 | PASS | evidence/db_integrity_final.json |  |
| DB-013 | Database (DB check (read-only)) | Piece line value = Qty x Piece Rate for every Piece line | Final DB | 0 mismatches | 1 mismatch: purchase/line/pcs/stored rate/stored value [[63, 70, 2, 10.125, 20.24]] | **FAIL** | evidence/db_integrity_final.json | DEF-03 (Medium) — the QA CALC-009 line (10.125 stored raw, value 20.24). |

### L. Automated suites

| Test ID | Module | Scenario | Preconditions | Expected result | Actual result | Status | Evidence | Notes |
|---|---|---|---|---|---|---|---|---|
| AUTO-001 | Automated (Automated) | Backend pytest suite (isolated temp SQLite) | 353 tests | All pass | 353 passed, 1 skipped (238.8 s) | PASS | evidence/backend_pytest_output.txt, backend_pytest_junit.xml |  |
| AUTO-002 | Automated (Automated) | PostgreSQL row-lock void/cancel concurrency test | Needs TEST_POSTGRES_URL | Runs on PostgreSQL | Skipped by the suite | **SKIPPED** | backend_pytest_output.txt | No PostgreSQL test server configured. |
| AUTO-003 | Automated (Automated) | Frontend unit tests (tagOperations, assetDisplay) | npm test (Node 22.20) | All pass | 41/41 pass | PASS | evidence/frontend_npm_test_output.txt |  |
| AUTO-004 | Automated (Automated) | Frontend typecheck | tsc --noEmit | No errors | exit 0 | PASS | evidence/frontend_typecheck_output.txt |  |

## 4. Automated test suite results

| Suite | Result | Evidence |
|---|---|---|
| Backend pytest (all 23 files, isolated temp SQLite) | 353 passed, 1 skipped (`test_inventory_void_concurrency.py:278` needs PostgreSQL) — 238.8 s | evidence/backend_pytest_output.txt, backend_pytest_junit.xml |
| Frontend `npm test` (tagOperations 37, assetDisplay 4) | 41 / 41 pass | evidence/frontend_npm_test_output.txt |
| Frontend `tsc --noEmit -p tsconfig.json` | exit 0 | evidence/frontend_typecheck_output.txt |

Note: an existing unit test passing was never used as the only proof for a workflow; UI/API cases above were executed separately.

## 5. Browser test results

31 browser cases: 22 PASS, 3 FAIL, 3 BLOCKED, 3 NOT RUN. FAILs: E2E-008, E2E-009 (DEF-04), NT-001 (DEF-01).

Environment notes (not application defects): the browser pane was hidden, so the page ran as a background page and dialog close animations sometimes lagged — results were read from the DOM/DB, not from screenshots; uvicorn's `--reload` restarted the backend once when a harness `.py` file was saved under `backend/` (afterwards all scripts were kept in the scratchpad). No request was in flight that mattered; the DB was unaffected.

## 6. Database integrity results

Read-only checks on the final state (evidence/db_integrity_final.json): Alembic `a9d4e1c7f3b2 (head)`, `alembic check` clean, `integrity_check` ok, 0 FK violations, 0 duplicate tags, 0 orphans, 0 over-tagged lines, 0 in-stock pieces on non-posted purchases, piece assets well-formed, in-stock piece rates equal their line, 36 idempotency records each with exactly one audit row and existing tags, headers reconcile with lines. **One FAIL:** DB-013 (DEF-03). No pre-existing (non-QA) product or purchase row changed during the campaign (verified by updated_at). No migrations were run or downgraded.

## 7. Created MANUAL-QA records (not cleaned up)

All in `backend/silvix.db`, run id `MANUAL-QA-AUTO-20261130-QA1`:

| Kind | Identifiers |
|---|---|
| Users (Employee role, direct permissions) | ids 20–26: qaqa1_creator, qaqa1_creator2, qaqa1_reader, qaqa1_noinv, qaqa1_nometa, qaqa1_noamend, qaqa1_inactive (deactivated by SEC-009). Passwords: `backend/backups/qa_users_QA1.txt` (git-ignored) |
| Dealers | ids 7, 8 — 'MANUAL-QA-AUTO-20261130-QA1 Dealer A/B' (QAQA1A, QAQA1B) |
| Product categories / subcategories | categories 9 'Bangles MANUAL-QA-AUTO-20261130-QA1', 10 'Anklets MANUAL-QA-AUTO-20261130-QA1'; subcategories 5 'Bangle …' (prefix QBQA1), 6 'Anklet …' (prefix QKQA1) |
| Purchases | ids 27–87 (61; invoice numbers 'MANUAL-QA-AUTO-20261130-QA1-…'; #40 has an empty invoice by design, remark = run id): 29 posted, 4 cancelled, 28 drafts (1 soft-deleted). Receipt Nos M2627RMO0013 – M2627RMO0045 |
| Inventory items | ids 25–82 (58): tags QBQA1-PC-000025…, QKQA1-925-…, Non-Tag 'MANUAL-QA-AUTO-20261130-QA1 NonTag' (id 61) — 43 in stock, 10 reversed, 5 voided. **id 82 'Item' (tag ITM-NA-000082) is an empty Non-Tag item created by NT-001 — it has no QA label** |
| Idempotency records | 36 rows in inventory_tag_requests (keys `qa-QA1-…`, browser UUID keys, `qa-QA1-browser-…`) |
| Browser acceptance purchase | purchase 79 / receipt M2627RMO0037 (Bangles 4 x 250), assets QBQA1-PC-000065…068 |
| Browser fixtures | purchases 80–87 / receipts M2627RMO0038–0045 (evidence/browser_fixtures.json) |
| Isolated copy (not the dev DB) | scratchpad `iso/silvix_iso_copy.db` with its own 'MANUAL-QA-AUTO-20261130-ISO' rows |

Also added (before this campaign, during the setup you requested): dev user `dev_admin`, backup `backend/backups/silvix_pre_tagging_migrations_20261127-220737.db`.

## 8. Known limitations of this campaign

- The dev backend was not restarted (instruction); restart recovery was proven with two separate processes on a DB copy (IDEM-010).
- SQLite serialises writers; true row-level locking (PostgreSQL) was not tested (AUTO-002 skipped).
- Browser flows needing another user's login (IDEM-017-UI, SEC-012) were not run to avoid replacing your session in the shared browser profile; file downloads (INV-016) were not run.
- Daily silver rates were not saved on the dev DB (non-QA data); rate behaviour is covered by pytest and read-only previews.
- 'Server commits but response is lost' is simulated (client discards / XHR patched after the real 201) — the server-side commit itself is real.
- Pre-existing known items still apply: `qa/uat.py` syntax error; `Idempotent-Replayed` not exposed cross-origin; sessionStorage recovery is per tab.

## 9. Defects

### DEF-01 — Non-Tag Entry has no required-field validation (UI or API) (High)

- **Failing tests:** NT-001 … NT-010
- **Reproduction:** 1) Products → Non-Tag Entry, leave every field empty, click Save. 2) Or POST /api/inventory with {} or gross_wt -2.
- **Expected:** Product Type, Category, Subcategory, Purity, Section required; Gross Wt > 0; Net Wt not negative — refused with field errors / 422.
- **Actual:** The form saves at once ('Product added — tag ITM-NA-000082'); the API returns 201 for every variant, including net_wt -2.000 and -1.000.
- **Endpoint / component:** `frontend/src/features/inventory/InventoryFormPage.tsx` (no `rules`), `backend/app/modules/inventory/service.create_product` / `schemas.ProductBase` (no constraints).
- **Database impact:** Unclassified, zero- or negative-weight stock rows enter live inventory and inventory totals. Dev DB now has product 82 (empty).
- **Suggested fix:** Pre-existing (file unchanged since the baseline). The rules in the campaign brief are not in code or docs — confirm them, then enforce in ProductCreate (Field(gt=0), required ids, less_wt <= gross_wt) and mirror in the form with Form.Item rules.

### DEF-02 — Purchase money rounding is half-even, not the approved half-up (Medium)

- **Failing tests:** CALC-003, CALC-007, CALC-008
- **Reproduction:** Create a draft: Piece 1 @ 3.00 with line tax 1.5% (or header Tax Details 1.5%).
- **Expected:** tax 0.045 -> 0.05; total 3.05 (ROUND_HALF_UP).
- **Actual:** tax 0.04; total 3.04. Also 975.00 x 1.5% -> 14.62 instead of 14.63.
- **Endpoint / component:** `backend/app/modules/purchases/service.py::_q` (`Decimal.quantize(q)` without `rounding=`); same pattern in inventory/tagging `_q`.
- **Database impact:** Paise-level differences on every exact-half value (line tax, header tax, totals, pay amount). Stored values of existing purchases would change on their next recompute.
- **Suggested fix:** Quantize with `rounding=ROUND_HALF_UP` (as metal_rates/service.py already does); add tests at exact halves.

### DEF-03 — Money inputs with more than 2 decimals are accepted, stored raw and later re-rounded (Medium)

- **Failing tests:** CALC-009, DB-013
- **Reproduction:** Save a draft with Piece 2 @ 10.125; GET it; re-save it unchanged.
- **Expected:** Either 422, or one consistent 2-dp value (10.13 -> 20.26) everywhere.
- **Actual:** Response shows piece_rate 10.12 but Tot P.Rate 20.25; after an unchanged re-save Tot P.Rate becomes 20.24; DB keeps 10.125. Tagged pieces would get 10.12 each (sum ≠ line value).
- **Endpoint / component:** `purchases/schemas.PurchaseItemBase` (Decimal without decimal_places), `purchases/service._compute_*`, SQLite NUMERIC storage.
- **Database impact:** Line/header values can drift on re-save; asset values can stop adding up to the line value.
- **Suggested fix:** Validate `decimal_places=2` (422) or quantize inputs half-up before computing and storing.

### DEF-04 — Tagging dialog coerces invalid 'Pieces to tag' instead of rejecting it — 0 tags 1 piece (Medium)

- **Failing tests:** E2E-008, E2E-009
- **Reproduction:** Open Tag on a Piece line (pending 4), type 0 in 'Pieces to tag', click Save & Tag.
- **Expected:** Error 'Enter 1 to 4 piece(s)'; nothing tagged.
- **Actual:** InputNumber (min 1) turns 0 into 1 on blur, and Save tags 1 piece (QBQA1-PC-000065). Typing above pending silently reverts.
- **Endpoint / component:** `frontend/src/features/inventory/ReceiptTaggingPage.tsx` (InputNumber min/max + qty state; the `qty < 1` check never sees 0).
- **Database impact:** Unintended asset created (recoverable only by voiding).
- **Suggested fix:** Keep the raw entry (no min clamp, or `onChange` without coercion), validate on Save and show the existing message; consider a confirm step.

### DEF-05 — Unknown dealer / category / tax / purity ids return a generic 409 (Low)

- **Failing tests:** PUR-032, NT-012
- **Reproduction:** POST /api/purchases with dealer_id 999999 (or category_id / tax_id).
- **Expected:** 422/404 naming the unknown reference.
- **Actual:** 409 'This conflicts with an existing record. Please refresh and try again.'
- **Endpoint / component:** `app/main.py` integrity_error_handler; no existence checks in purchase/inventory services.
- **Database impact:** None (insert refused by FK); misleading message.
- **Suggested fix:** Validate referenced ids in the services and return a 422 with the field name.

### DEF-06 — 403 from the tag endpoint is not in the application error envelope (Low)

- **Failing tests:** XC-001
- **Reproduction:** As a user without inventory:create, tag in the UI (or POST /inventory/tag).
- **Expected:** {code:'permission_denied', message, details} — what tagOperations.classifyFailure and unit test 29 expect.
- **Actual:** {'detail': 'You do not have permission to perform this action'} (FastAPI HTTPException) -> treated as 'uncertain': the line stays blocked until Check status + acknowledgement.
- **Endpoint / component:** `backend/app/auth/deps.require_permission` vs `frontend/src/features/inventory/tagOperations.ts`.
- **Database impact:** None (fail-safe); poorer UX for users without permission.
- **Suggested fix:** Raise PermissionDeniedError (app envelope) in require_permission, or add an HTTPException handler that emits the envelope; make the unit test use the real body.

## 10. Observations (not counted as defects)

- Pending G.Wt shows a negative value after an overweight tagging (GM-012, clarification).
- Receipt-tagged gm assets have purchase_rate 0, so the list shows 0.00 (INV-015, clarification).
- The 'Unconfirmed tagging' banner always says 'Retrying is safe', also for unreadable entries that cannot be retried (the dialog explains correctly).
- The purchase form reports only the first missing field per Save click.
- `PUT /inventory/{id}` checks permission before the read-only rule, so users without inventory:update get 403 rather than 409 (correct order).

## 11. Recommended next actions

1. Decide the Non-Tag Entry rules (DEF-01) and enforce them server-side first; decide what to do with product 82.
2. Switch purchase money quantization to ROUND_HALF_UP (DEF-02) and validate 2-dp money inputs (DEF-03) — fix together, then re-run CALC-003/007/008/009 and DB-013.
3. Fix the tagging-dialog quantity coercion (DEF-04).
4. Return the app error envelope for permission failures and meaningful 422s for unknown references (DEF-05, DEF-06).
5. Answer the BLOCKED clarifications (PUR-029, CALC-015, CALC-016, INV-012, INV-015, GM-012, IDEM-024B).
6. Optionally: run AUTO-002 on a PostgreSQL test DB; run IDEM-017-UI / SEC-012 in a separate browser profile; approve export downloads for INV-016.

## Appendix — evidence files

`backend/qa/reports/evidence/`: live_api_results.json, live_api_http_log_QA1.sanitized.jsonl (every request/response), live_state_QA1 (inside results), isolated_phase1.json, isolated_phase2.json, inv010_admin_rerun.json, browser_fixtures.json, browser_db_verification.json, db_integrity_after_api.json, db_integrity_final.json, backend_pytest_output.txt, backend_pytest_junit.xml, frontend_npm_test_output.txt, frontend_typecheck_output.txt, openapi_snapshot.json. Harnesses: `backend/qa/reports/harness/`. Nothing here is committed.
