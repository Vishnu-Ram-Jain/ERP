# Silvix — Clean Database + Business-User UAT Report

**Date:** 04-10-2026 · **Build under test:** `f35b362` (setup) + UAT fixes (this commit) · **Database:** fresh UAT database
**Roles used:** Admin, Store Manager (authorised employee), Purchase Clerk (employee), Sales Executive (employee), Auditor (read-only), anonymous, deactivated user, deactivated employee, employee holding *user:manage*

---

## 0. Set-up performed

| Step | What was done | Evidence |
|---|---|---|
| Checkpoint | Git tag `qa-baseline-2026-09-30` on the fixed QA baseline (`cb95286`); setup committed as `f35b362` | `git tag -n` |
| Old DB preserved | Old development DB moved, unchanged, to `backups/silvix-legacy-dev-2026-10-04-original.db`; an integrity-checked copy is in `backups/silvix-2026-10-04-pre-uat-legacy-dev.db`. Earlier backups kept. Reference/debug only. | `pragma integrity_check = ok` |
| Fresh DB | New `backend/silvix.db` built by `alembic upgrade head` + `python -m app.seed`. No transaction/test data copied. | 0 purchases/products/customers/dealers/employees after seed |
| Seeded (masters only) | 32 permissions, 2 roles (Admin, Employee), branch, admin login, 12 product types, 10 purities, 6 metal standards, 6 categories, **2 subcategories + 2 specifications** (new in seed — tagging can't run without a subcategory's tag prefix), 9 labels, 79 lookup values, 21 taxes, 11 sections, 6 HSN codes | `qa/uat_db_audit.txt` |
| Business decision 1 — voided tags | Implemented: status **VOIDED** + voided by / date-time / reason; searchable in Find the Asset; Tag Details read-only; never stock; Tag Number never reused | migration `c5f3a7d9e2b1`; UAT IN22–IN26, UI-12 |
| Business decision 2 — Reports To | Left optional (no change); verified on create and edit | EM01, EM05 |
| Business decision 3 — Family Details | Searched UI, API, schema and migrations: **no Family Details implementation exists**, so nothing was removed. (The only "Family" text is an unrelated *Referred By* lookup value.) | code search |
| Business decision 5 — Touch in % | Unchanged | — |

UAT data now in the fresh DB: one purchase entered entirely through the UI (M2627RMO0001, Sri Lakshmi Silver Works, 10 anklets), plus two scripted business runs (`EE74`, `1ABF`) with realistic names. **Before go-live**, rebuild a fresh DB the same way (one command each) so these UAT records don't become live data.

---

## 1. Overall UAT result

**PASS with open business decisions.** Every requested workflow works end to end on the fresh database, for every role. All confirmed bugs found during UAT were fixed, regression-tested and re-verified. Nothing critical is open.

| Measure | First UAT run | After fixes |
|---|---|---|
| Scripted business checks (API, 5 roles) | 141: 130 PASS · **11 FAIL** | 141: **132 PASS · 0 FAIL** · 4 GAP · 5 QUESTION |
| UI walkthrough scenarios (browser, Admin / Clerk / Auditor) | 27: 20 PASS · **7 FAIL** | 27: **25 PASS** · 2 open UX issues (U1, U2) |
| Backend automated tests | 101 | **108 passed** (+7 new regression tests) |
| Frontend typecheck / production build | clean | **clean** |
| DB integrity audit (read-only, 57 checks) | — | **54 PASS · 0 FAIL · 3 WARN** (all explained, §7) |

*GAP* = no rule is defined in the spec, so it's reported, not invented. *QUESTION* = current behaviour works but needs your business decision.

## 2. Module-wise result

| Module | Checks (API + UI) | Result | Notes |
|---|---|---|---|
| Purchase | 33 + 9 UI | **PASS** | Draft → edit → post → receipt → locked → amend → history → cancel all verified, including bypass attempts. 1 question (future dates). |
| Inventory / Tagging | 35 + 8 UI | **PASS** | Classification always comes from the purchase; Total/Tagged/Pending correct; over-tagging blocked. Fixed: MC pre-fill bug, Floor. 1 question (weight overage). |
| Find the Asset (voided tags) | incl. above + 2 UI | **PASS** | VOIDED with who/when/why, read-only, never stock, never reused. |
| Purchase ↔ Inventory relationship | 14 | **PASS** | Purchase ID, Purchase Item IDs and every piece's `purchase_item_id` unchanged through amendment and cancellation. |
| Customer | 20 + 3 UI | **PASS** | Fixed: negative referral numbers, CSV S.No. 3 gaps (formats), 2 questions. |
| Dealer | 12 + 2 UI | **PASS** (ledger missing) | Balances never move with purchases — see §5 for the full list of what's missing. 1 question (inactive dealer). |
| Employee | 15 | **PASS** | Reports To optional. Salary and Bank hidden without the sensitive permissions. |
| RBAC / Permissions | 12 + 5 UI | **PASS after fixes** | Fixed 3 security defects: user-manager escalation, deactivated employee kept their login, Admin self-lockout. |

## 3. Issues by severity

| # | Severity | Category | Issue | Status |
|---|---|---|---|---|
| B1 | **High** | Confirmed bug (security) | User data (name, void reason, …) was written unescaped into the Asset PDF and list Print windows (same-origin) → stored XSS could steal a session | **Fixed** |
| B2 | **High** | Confirmed bug (security) | An employee holding only *user:manage* could make themselves Admin, create new Admin logins, or grant themselves any permission | **Fixed** |
| B3 | **High** | Confirmed bug (security) | Deactivating an **employee** left their login working (token, refresh and fresh login all accepted) | **Fixed** |
| B4 | **High** | Confirmed bug (data) | Tagging dialog copied the purchase line's **flat lot MC** into every piece as a **per-gram** MC (₹1,500 /gm → Net MC ₹37,650 on a 25 g anklet), unnoticed unless the user read the column | **Fixed** |
| B5 | **High** | Confirmed bug (audit trail) | All timestamps displayed **5 h 30 m behind** (UTC shown as IST): Posted at, change history, voided at, updated at | **Fixed** |
| B6 | Medium | Confirmed bug (RBAC) | An Admin could deactivate their own login (or demote the last Admin) → shop locked out | **Fixed** |
| B7 | Medium | Confirmed bug (data) | Tagged pieces had blank **Floor** (not taken from the purchase section's floor), and a section amendment didn't move the floor | **Fixed** (2 pre-fix UAT pieces left as-is, see §7) |
| B8 | Low | Confirmed bug (backend bypass) | Customer referral count/points/value: UI blocks negatives, API accepted them | **Fixed** |
| B9 | Low | Confirmed bug (UI) | Opening a posted purchase briefly showed **Draft** mode with *Save & Post* while loading | **Fixed** |
| B10 | Low | Confirmed bug (UI) | CSV export / Print: S.No column empty | **Fixed** |
| Q1 | **High** | Business question | Tagged **weight** may exceed purchased weight (soft warning, shown only after saving). UAT: 350 g tagged on a 300 g line was accepted. | Open — your decision |
| U1 | Medium | UX | Amendment: Pcs box silently snaps up to the tagged qty (typed 1 → saved 2, no message) | Open |
| U2 | Medium | UX | Menus show modules the user can't access (Clerk sees Customer / HR); those pages show an empty "No data" list instead of "no access" — staff may think there are no customers | Open |
| U3 | Medium | UX | *Save & Post* has no confirmation, although posting is irreversible (issues Receipt No, locks) | Open |
| Q2–Q9 | Medium/Low | Business questions | See §6 | Open |
| G1–G9 | — | Requirement gaps | See §5 | Open |
| U4–U7 | Low | UX | Read-only view leaves one % box editable (can't be saved); purchase list summary includes drafts; inventory list still shows L.Wt; weight warning only after save | Open |

## 4. Bugs fixed (each: regression test → backend tests → typecheck/build → UAT re-run → DB audit)

| # | Fix | Files | Regression test / re-verification |
|---|---|---|---|
| B1 | Shared `escapeHtml` for every value written into print windows | `frontend/src/core/html.ts`, `DataTable.tsx`, `AssetDetails.tsx` | typecheck/build; print output reviewed |
| B2 | Non-Admins can only grant permissions they hold, never the Admin role, and can't edit an Admin's account | `app/rbac/service.py`, `app/rbac/router.py` | `test_user_manager_cannot_escalate_to_admin`; UAT RB08, RB09 now PASS |
| B3 | Sign-in (access token, refresh, login) requires the linked employee to be active and not deleted; re-activating the employee restores it | `app/auth/deps.py` (`can_sign_in`), `app/auth/router.py` | `test_deactivating_employee_blocks_their_login`; UAT RB11 |
| B4 | Piece defaults copy a rate only when its unit means the same for one piece (MC only if `/gm`; wastage only `%`, `/gm` or `/pcs`; piece rate only if per piece); lot totals are left for the user. Receipt API now exposes `piece_rate_units`. | `ReceiptTaggingPage.tsx`, `inventory/tagging.py`, `inventory/schemas.py`, `inventory/api.ts` | `test_receipt_lines_expose_rate_units_for_piece_defaults`; UI re-run shows MC 0 instead of 1,500 /gm |
| B5 | `UTCDateTime` column type: stored UTC, always returned timezone-aware (SQLite returned naive values) | `app/common/types.py` + 4 models | `test_api_timestamps_carry_a_utc_offset`; UI now shows 20:08 IST for a 14:38 UTC post |
| B6 | Can't deactivate or re-role your own login; can't deactivate or demote the last active Admin | `app/rbac/service.py` | `test_admin_cannot_lock_themselves_out`; UAT RB12 |
| B7 | Floor = section's floor at tagging; section amendment carries the floor too | `inventory/tagging.py`, `purchases/lifecycle.py` | `test_tagged_piece_floor_follows_its_section`; UAT IN06 |
| B8 | `ge=0` on referral count/points/value | `customers/schemas.py` | `test_customer_referral_numbers_cannot_be_negative`; UAT CU13 |
| B9 | Purchase form waits for the record before choosing Draft / Amend / View | `PurchaseFormPage.tsx` | UI sampled every 100 ms for 4 s: only "Amend Purchase" rendered |
| B10 | Export / print use a computed column's text (S.No) | `DataTable.tsx` | UI: CSV rows "1","2","3"… |
| — | Voided-tag decision (feature per your decision #1) | migration `c5f3a7d9e2b1`, inventory model/service/router/schemas, `AssetDetails.tsx` | `test_voided_tag_is_traceable_read_only_and_never_reused`; UAT IN22–IN26 |

The QA harness itself was corrected (counted honestly): IN21/AM07 now compare against the state before the action, and two checks returning a text value were mis-labelled — both were passes.

## 5. Remaining requirement gaps

| # | Gap | Notes |
|---|---|---|
| **G1** | **Dealer Ledger does not exist** (documented only — not built) | **Missing today:** (1) no dealer transaction/ledger table; (2) posting a purchase changes no dealer balance — UAT DL07: credit/debit value & metal identical before, after posting a ₹ purchase, and after cancelling it; (3) Credit/Debit Value & Metal on the dealer are opening figures only, with no as-of date; (4) the purchase form's *Bal Value* / *Curr. Txn* figures are calculated on screen only, never stored; (5) no metal (pure-weight) liability for Metal purchases; (6) amendments that change bill value or pure weight produce no adjustment entry; a dealer change via amendment doesn't move the liability from dealer A to B; (7) cancellation produces no reversal entry; (8) no payments or receipts against a dealer; the *Dealer Transaction* menu has no data behind it; (9) Credit Days / Credit Date are stored but there's no due tracking or ageing; (10) TDS / TCS computed on the purchase aren't recorded anywhere; (11) no running-balance statement, opening/closing balance report or reconciliation. |
| G2 | Lists: no column-filter UI, no row checkboxes, no direct PDF export; export includes loaded rows only | Carried over from QA |
| G3 | Customer *User Account* row action missing | Carried over |
| G4 | Customer field formats undefined: mobile accepted `98abc`, pincode `5000`, DOB in the future (UAT CU04–CU06) | Needs a rule from you (10-digit mobile? 6-digit pincode? no future DOB/anniversary?) |
| G5 | Inventory list *Specification* column missing | Carried over |
| G6 | Dealer form requires State and District on screen, but the spec doesn't mark them mandatory | Carried over |
| G7 | Customer aggregates (No of Sales, Sales Value, Last Purchase/Visit, Txn/Credit/Debit Value) are placeholders (0) until Sales exists | Expected |
| G8 | No screen to list voided tags (they are searchable by Tag Number only) | Not requested — future option |
| G9 | Touch in % not applied in Pure Wt calculation | Waiting for your specification (unchanged, as instructed) |

## 6. Remaining business decisions

| # | Question | Current behaviour (evidence) | Recommendation |
|---|---|---|---|
| **Q1** | May tagged **gross weight** exceed the purchased weight? | Allowed with a warning after saving (IN10: 350 g tagged on 300 g). Piece count is hard-blocked. | Hard-block above purchased + 0.050 g tolerance (correct the purchase via amendment first); or keep the warning but show it **before** saving |
| Q2 | Allow future-dated purchases? | Posted with transaction date +30 days (PU10) | Block dates after today |
| Q3 | Allow new purchases from an **inactive** dealer? | Allowed (DL08) | Block for inactive dealers |
| Q4 | Must a customer's mobile be unique? | Duplicates allowed (CU07) | Warn on duplicate, allow with confirmation |
| Q5 | Should referral count/points update automatically when a referred customer is added? | Manual fields; referrer's count stays 0 (CU12) | Decide with the Sales / loyalty rules |
| Q6 | Weight rounding: banker's (22.6625 → 22.662) or half-up (→ 22.663)? | Banker's (Python default) | Half-up is the usual trade convention |
| Q7 | Should **draft** purchases count in the purchase-list totals? | Included (only cancelled excluded) | Exclude drafts, or show them separately |
| Q8 | Who may manage users? | Now: Admin fully; a *user:manage* employee only within their own permissions | Confirm this is what you want |
| Q9 | Touch in % calculation | Unchanged | Provide spec |
| — | Family Details | Removed from scope; never existed in code | Closed |

## 7. Database integrity result (read-only audit after UAT)

`python -m qa.db_audit silvix.db` → **57 checks: 54 PASS, 0 FAIL, 3 WARN** (full output: `backend/qa/uat_db_audit.txt`).

| Requested check | Result |
|---|---|
| No duplicate tags (case-insensitive, incl. voided) | PASS |
| No duplicate receipts | PASS |
| No orphan relationships (Purchase → Item → Inventory, change log, audit actors) | PASS |
| Tagged quantity ≤ purchased quantity (per line, live stock) | PASS |
| Tagged weight ≤ purchased weight + tolerance | PASS (the Q1 overage was later absorbed when that purchase was amended to 350 g) |
| No invalid status combinations (draft/posted/cancelled; in_stock/reversed/voided) | PASS |
| Voided tags traceable (status voided ⇔ removed from stock; who/when present; reason present) | PASS |
| No voided tag reused | PASS |
| Purchase / Item / Inventory classification consistency | PASS |
| Stored arithmetic (N.Wt, Pure.Wt, H/M with tax; header totals) | PASS |
| At least one active Admin | PASS |

WARN (explained, no data changed):
1. **Floor ≠ section floor — 2 pieces** (ANK-925-000001/3): tagged in the UI walkthrough *before* fix B7. UAT data only, left untouched per your no-automatic-data-change rule.
2. **Voided piece keeps an as-of-void dealer copy — 2 pieces**: by design, amendments update live pieces only; Find the Asset shows the current purchase values (AM06).
3. **Active login whose employee is inactive — 2 "leaver" test logins**: blocked at sign-in by fix B3; the login record itself is left as it was.

## 8. Recommended next step

1. **Your decisions on Q1 (weight overage), Q2 (future dates) and Q3 (inactive dealers).** They are small rule changes that protect purchase and stock integrity, and they should be settled before money starts moving through the system.
2. Then build the **Dealer Ledger** (G1). Every later money/metal module (Payments, Dealer Transactions, Sales settlement, reports) depends on purchase posting, amendment and cancellation writing ledger entries. G1 is the exact scope list.
3. Rebuild a fresh database before real data entry: `alembic upgrade head` + `python -m app.seed` on an empty file.

---

## Appendix A — UI walkthrough (browser, fresh DB)

| ID | Requirement | Scenario | Role | Expected | Actual | Result |
|---|---|---|---|---|---|---|
| UI-01 | Dealer mandatory fields | Save empty dealer form | Admin | Field errors | Name, Type, Short Code, Product Type, Contact, State, District flagged | PASS |
| UI-02 | Create dealer | Fill and save | Admin | Unique ID issued | MDLR000001, enrolment date defaulted to today, view page complete | PASS |
| UI-03 | Purchase auto-population | Pick dealer / product type | Admin | Short code and dates filled; HSN and subcategory filtered | Short code SLSW; both dates today; HSN list = Silver only; subcategory list = ANKLETS only | PASS |
| UI-04 | Line maths | 10 pcs, 250 g, 92.5 %, ₹95/g, MC ₹1,500 flat | Admin | Pure 231.250; subtotal 23,468.75 | Exact | PASS |
| UI-05 | Save draft | Save Draft | Admin | Draft in list, receipt "on posting" | As expected | PASS |
| UI-06 | Timestamps | List *Updated At* / *Posted on* | Admin | IST | 14:37 shown at 20:07 IST | **FAIL → fixed (B5)**, re-test PASS |
| UI-07 | Post | Save & Post | Admin | Receipt No issued, locked | "Posted — Receipt No M2627RMO0001. The purchase is now locked." | PASS (U3: no confirmation) |
| UI-08 | Posted screen | Open posted purchase | Admin | Amend mode, never draft | Briefly rendered *Edit Draft* + *Save & Post* | **FAIL → fixed (B9)**, re-test PASS |
| UI-09 | Receipt load | Type receipt in lower case | Admin | Loads; 10/0/10, 250/0/250 | As expected | PASS |
| UI-10 | Product Details auto-filled from purchase | Open tag dialog | Admin | Silver / ANKLETS / Silver Anklet / 92.5 / Anklet Section, read-only | As expected; Weight Details = agreed 10 fields | PASS |
| UI-11 | Piece defaults | Inspect piece MC | Admin | Not ₹1,500 /gm | MC 1,500 /gm → Net MC 37,650 | **FAIL → fixed (B4)**, re-test MC 0 PASS |
| UI-12 | Invalid tagging | Save & Tag with blank G.Wt | Admin | Blocked | "Each piece needs a Gross Weight > 0." | PASS |
| UI-13 | Tag 3 pieces | 24.5 / 25.1 / 26 g, MC 6/gm, H/M 45 + 18 % | Admin | Tags issued; counts 3/7; Net MC 147; H/M 53.10 | ANK-925-000001…3; 75.6 g / 174.4 g pending; values exact | PASS |
| UI-14 | Floor | Inventory list | Admin | Ground Floor | Blank | **FAIL → fixed (B7)**, re-test (UAT IN06) PASS |
| UI-15 | Void requires reason | Void without reason | Admin | Blocked | "Enter a reason (min 5 characters)." | PASS |
| UI-16 | Void | Void ANK-925-000002 with reason | Admin | Leaves stock list | Removed; consequences explained in dialog | PASS |
| UI-17 | Find voided tag | Search `ank-925-000002` | Admin | VOIDED, who/when/why, read-only | VOIDED · Administrator · 04-10-2026 20:15 · reason; full purchase trace; only the search box editable | PASS |
| UI-18 | Locked fields on tagged line | Amend screen | Admin | Category, Subcategory, Purity locked | As expected; Section/Pcs/Gross editable | PASS |
| UI-19 | Amendment reason | Save without reason | Admin | Blocked | "Enter the reason for this amendment…" | PASS |
| UI-20 | Pcs below tagged | Type 1 (2 tagged) | Admin | Clear error | Silently saved 2 | **FAIL (UX U1 — open)** |
| UI-21 | Change history | Open drawer after 2 amendments | Admin | Field, old → new, reason, user, IST time, amendment no. | A1/A2 rows, invoice and qty changes, recomputed totals | PASS |
| UI-22 | Clerk: posted purchase | Open | Purchase Clerk | Read-only view | "Purchase M2627RMO0001", only Back / History | PASS (U5: one % box editable, can't be saved) |
| UI-23 | Clerk: draft | Open | Purchase Clerk | Save Draft only | No Save & Post | PASS |
| UI-24 | Clerk: action menus | Purchase / inventory rows | Purchase Clerk | No Post / Amend / Cancel / Delete / Void | View, History, Edit Draft; inventory View Asset only | PASS |
| UI-25 | Clerk: modules without permission | Open Customers | Purchase Clerk | Hidden or "no access" | Menu shown; empty "No data" | **FAIL (UX U2 — open)** |
| UI-26 | Auditor read-only | All lists and row menus | Auditor | No add/edit/delete/void | Only View / Profile / History / Referral Details | PASS |
| UI-27 | Customer list & export | Columns, CSV | Admin | 30 spec columns; CSV complete | 32 columns; CSV S.No blank | **FAIL → fixed (B10)**, re-test PASS |

## Appendix B — Scripted business UAT matrix (API, run `1ABF`, after fixes)

Script: `backend/qa/uat.py` (drives the real HTTP API as each role; reads the DB read-only). First run `EE74` before fixes: 11 FAIL (IN10, IN21, AM07, CU04, CU05, CU06, CU13, RB08, RB09, RB11, RB12) → fixed or reclassified as GAP/QUESTION as described above.

| ID | Module | Requirement | Scenario | Role | Expected | Actual | Result | Severity | Evidence | Recommended action |
|---|---|---|---|---|---|---|---|---|---|---|
| PU01 | Purchase | Purchase is created as a Draft | Clerk saves a new purchase | Purchase Clerk | 201, status draft, no Receipt No | 201 status=draft receipt=None | PASS | — | POST /purchases -> 201  | None |
| PU02 | Purchase | Draft is freely editable | Clerk edits invoice and qty on the draft | Purchase Clerk | 200, qty 12, same line id | 200 pcs=12 | PASS | — | PUT /purchases/14 -> 200  | None |
| PU03 | Purchase | Only authorised users post | Clerk (no purchase:post) posts via API | Purchase Clerk | 403 | 403 You do not have permission to perform this action | PASS | — | POST /purchases/14/post -> 403 You do not have permission to perform this action | None |
| PU04 | Purchase | Read-only user cannot post | Auditor posts via API | Auditor (read-only) | 403 | 403 You do not have permission to perform this action | PASS | — | POST /purchases/14/post -> 403 You do not have permission to perform this action | None |
| PU05 | Purchase | Mandatory header fields enforced at posting | post draft without Invoice No / Credit Date | Store Manager | 422 naming the missing fields | 422 Cannot post this purchase: Purchase Invoice No is required; Credit Date is required. | PASS | — | POST /purchases/15/post -> 422 Cannot post this purchase: Purchase Invoice No is required; Credit Date is required. | None |
| PU06.1 | Purchase | Invalid line rejected (at save or post) | line with purity 0 | Store Manager | 422 at posting | 422 Cannot post this purchase: Line 1: Purity % is required. | PASS | — | POST /purchases/{id}/post -> 422 Cannot post this purchase: Line 1: Purity % is required. | None |
| PU06.2 | Purchase | Invalid line rejected (at save or post) | line with pcs 0 | Store Manager | 422 at posting | 422 Cannot post this purchase: Line 1: Qty (Pcs) must be greater than 0. | PASS | — | POST /purchases/{id}/post -> 422 Cannot post this purchase: Line 1: Qty (Pcs) must be greater than 0. | None |
| PU06.3 | Purchase | Invalid line rejected (at save or post) | line with gross 0 | Store Manager | 422 at posting | 422 Cannot post this purchase: Line 1: Gross Wt must be greater than 0. | PASS | — | POST /purchases/{id}/post -> 422 Cannot post this purchase: Line 1: Gross Wt must be greater than 0. | None |
| PU06.4 | Purchase | Invalid line rejected (at save or post) | line with toe-ring subcategory under ANKLETS | Store Manager | 422 | 422 Row 1: Subcategory 'Silver Toe Ring' does not belong to the selected Category. | PASS | — | POST /purchases -> 422 Row 1: Subcategory 'Silver Toe Ring' does not belong to the selected Category. | None |
| PU06.5 | Purchase | Invalid line rejected (at save or post) | line with Silver Articles HSN on a Silver purchase | Store Manager | 422 at posting | 422 Cannot post this purchase: Line 1: HSN does not belong to the selected Product Type. | PASS | — | POST /purchases/{id}/post -> 422 Cannot post this purchase: Line 1: HSN does not belong to the selected Product Type. | None |
| PU07.1 | Purchase | Out-of-range numbers rejected on save | negative pcs | Purchase Clerk | 422 | 422 Input should be greater than or equal to 0 | PASS | — | POST /purchases -> 422 Input should be greater than or equal to 0 | None |
| PU07.2 | Purchase | Out-of-range numbers rejected on save | negative gross | Purchase Clerk | 422 | 422 Input should be greater than or equal to 0 | PASS | — | POST /purchases -> 422 Input should be greater than or equal to 0 | None |
| PU07.3 | Purchase | Out-of-range numbers rejected on save | purity 120 | Purchase Clerk | 422 | 422 Input should be less than or equal to 100 | PASS | — | POST /purchases -> 422 Input should be less than or equal to 100 | None |
| PU08 | Purchase | Invalid dates rejected | transaction date 30-Feb | Purchase Clerk | 422 | 422 Input should be a valid date or datetime, day value is outside expected range | PASS | — | POST /purchases -> 422 Input should be a valid date or datetime, day value is outside expected range | None |
| PU09 | Purchase | Space-only Invoice No not accepted | invoice '   ' then post | Store Manager | 422 (on save or post) | 422 Cannot post this purchase: Purchase Invoice No is required. | PASS | — | POST /purchases/{id}/post -> 422 Cannot post this purchase: Purchase Invoice No is required. | None |
| PU10 | Purchase | Future-dated purchase (business question) | transaction date +30 days, post | Store Manager | documented behaviour | accepted: 200  | QUESTION | Medium | POST /purchases/{id}/post -> 200  | Business decision: should a future transaction date be allowed? |
| PU11 | Purchase | Posting generates Receipt No M{FY}RMO#### | Store Manager posts | Store Manager | 200, M2627RMO####, status posted | 200 M2627RMO0008 posted | PASS | — | POST /purchases/14/post -> 200  | None |
| PU12 | Purchase | A posted purchase can't be posted twice | post again | Store Manager | 409 | 409 Purchase is already posted as M2627RMO0008. | PASS | — | POST /purchases/14/post -> 409 Purchase is already posted as M2627RMO0008. | None |
| PU13 | Purchase | Posted purchase is locked for normal edit | Clerk PUT on posted purchase (API bypass) | Purchase Clerk | 409 | 409 Purchase M2627RMO0008 is posted and locked. Only an authorised user can amend it. | PASS | — | PUT /purchases/14 -> 409 Purchase M2627RMO0008 is posted and locked. Only an authorised user can amend it. | None |
| PU14 | Purchase | Amendment needs purchase:amend | Clerk amends via API | Purchase Clerk | 403 | 403 You do not have permission to perform this action | PASS | — | PUT /purchases/14/amend -> 403 You do not have permission to perform this action | None |
| PU15 | Purchase | Amendment needs a reason | amend with empty reason | Store Manager | 422 | 422 String should have at least 5 characters | PASS | — | PUT /purchases/14/amend -> 422 String should have at least 5 characters | None |
| PU16 | Purchase | Amendment reason can't be spaces | reason = spaces | Store Manager | 422 | 422 String should have at least 5 characters | PASS | — | PUT /purchases/14/amend -> 422 String should have at least 5 characters | None |
| PU17 | Purchase | No-op amendment rejected (nothing changed) | amend with no changes | Store Manager | 422 | 422 No changes to amend. | PASS | — | PUT /purchases/14/amend -> 422 No changes to amend. | None |
| PU18 | Purchase | Product Type never changes after posting | amend product type | Store Manager | 422/409 | 409 Product Type cannot be changed after posting. If it is wrong, delete the purchase (only possible while nothing is tagged) and enter it again. | PASS | — | PUT /purchases/14/amend -> 409 Product Type cannot be changed after posting. If it is wrong, delete the purchase (only possible while nothing is tagged) and enter it again. | None |
| PU19 | Purchase | Posted purchase can't be deleted (use Cancel) | Admin DELETE posted | Admin | 409 | 409 Purchase M2627RMO0008 is posted and cannot be deleted. Use Cancel Purchase — it keeps the record and reverses any tagged inventory. | PASS | — | DELETE /purchases/14 -> 409 Purchase M2627RMO0008 is posted and cannot be deleted. Use Cancel Purchase — it keeps the record and reverses any tagged inventory. | None |
| IN01 | Inventory/Tagging | Receipt shows Purchased/Tagged/Pending | load receipt after posting | Purchase Clerk | 12 / 0 / 12 pcs, 300 g pending | 12/0/12 g=300.000 | PASS | — | GET /inventory/receipt/M2627RMO0008 | None |
| IN02 | Inventory/Tagging | Receipt lookup is case-insensitive | lower-case receipt | Purchase Clerk | 200 | 200  | PASS | — | GET /inventory/receipt/<lower> -> 200  | None |
| IN03 | Inventory/Tagging | Clerk tags pieces from a posted receipt | tag 4 pieces | Purchase Clerk | 201, 4 tags | 201 ['ANK-925-000010', 'ANK-925-000011', 'ANK-925-000012', 'ANK-925-000013'] | PASS | — | POST /inventory/tag -> 201  | None |
| IN04 | Inventory/Tagging | Automatic Tag Number = prefix-purity-serial | inspect tag numbers | Purchase Clerk | ANK-925-###### | ['ANK-925-000010', 'ANK-925-000011', 'ANK-925-000012', 'ANK-925-000013'] | PASS | — | tag result | None |
| IN05 | Inventory/Tagging | Classification comes from the purchase line, never the client | client sends Silver Articles / Toe Ring / 70 / Necklace Section | Purchase Clerk | stored = Silver / ANKLETS / Silver Anklet / 92.5 / Anklet Section | stored=(12, 7, 3, 3, 8) expected=(12, 7, 3, 3, 8) | PASS | — | products.id=10 (DB read-only) | None |
| IN06 | Inventory/Tagging | Floor derived from the purchase section | tagged piece floor | Purchase Clerk | Ground Floor (from Anklet Section) | Ground Floor | PASS | — | GET /inventory/asset/ANK-925-000010 | None |
| IN07 | Inventory/Tagging | Counts update after tagging | re-load receipt | Purchase Clerk | 12 / 4 / 8, 100 g tagged | 12/4/8 tagged_g=100.000 | PASS | — | GET /inventory/receipt/M2627RMO0008 | None |
| IN08.1 | Inventory/Tagging | Invalid weight details rejected by the server | gross 0 | Purchase Clerk | 422 | 422 Input should be greater than 0 | PASS | — | POST /inventory/tag -> 422 Input should be greater than 0 | None |
| IN08.2 | Inventory/Tagging | Invalid weight details rejected by the server | gross negative | Purchase Clerk | 422 | 422 Input should be greater than 0 | PASS | — | POST /inventory/tag -> 422 Input should be greater than 0 | None |
| IN08.3 | Inventory/Tagging | Invalid weight details rejected by the server | MC negative | Purchase Clerk | 422 | 422 Input should be greater than or equal to 0 | PASS | — | POST /inventory/tag -> 422 Input should be greater than or equal to 0 | None |
| IN08.4 | Inventory/Tagging | Invalid weight details rejected by the server | MC type '/kg' | Purchase Clerk | 422 | 422 Input should be '/gm' or '/pcs' | PASS | — | POST /inventory/tag -> 422 Input should be '/gm' or '/pcs' | None |
| IN08.5 | Inventory/Tagging | Invalid weight details rejected by the server | wastage type 'flat' | Purchase Clerk | 422 | 422 Input should be '%', '/gm' or '/pcs' | PASS | — | POST /inventory/tag -> 422 Input should be '%', '/gm' or '/pcs' | None |
| IN08.6 | Inventory/Tagging | Invalid weight details rejected by the server | H/M tax 150% | Purchase Clerk | 422 | 422 Input should be less than or equal to 100 | PASS | — | POST /inventory/tag -> 422 Input should be less than or equal to 100 | None |
| IN08.7 | Inventory/Tagging | Invalid weight details rejected by the server | H/M tax -5% | Purchase Clerk | 422 | 422 Input should be greater than or equal to 0 | PASS | — | POST /inventory/tag -> 422 Input should be greater than or equal to 0 | None |
| IN08.8 | Inventory/Tagging | Invalid weight details rejected by the server | H/M charge negative | Purchase Clerk | 422 | 422 Input should be greater than or equal to 0 | PASS | — | POST /inventory/tag -> 422 Input should be greater than or equal to 0 | None |
| IN08.9 | Inventory/Tagging | Invalid weight details rejected by the server | piece rate negative | Purchase Clerk | 422 | 422 Input should be greater than or equal to 0 | PASS | — | POST /inventory/tag -> 422 Input should be greater than or equal to 0 | None |
| IN09 | Inventory/Tagging | Over-tagging blocked | tag 9 pieces when 8 pending | Purchase Clerk | 409/422 | 409 Only 8 piece(s) pending for this line; cannot tag 9. | PASS | — | POST /inventory/tag -> 409 Only 8 piece(s) pending for this line; cannot tag 9. | None |
| IN10 | Inventory/Tagging | Tagged weight above pending weight (current rule: soft warning, not a block) | one piece of 250 g when 200 g pending | Purchase Clerk | business decision: block, or allow with warning | 201  warnings=['Tagged gross weight 350.000g now exceeds the purchased 300.000g for this line.'] | QUESTION | High | POST /inventory/tag -> 201  | Decide: hard-block tagged G.Wt > purchased G.Wt (+tolerance), or keep the warning |
| IN11 | Inventory/Tagging | Tagging needs inventory:create | Sales Executive tags via API | Sales Executive | 403 | 403 You do not have permission to perform this action | PASS | — | POST /inventory/tag -> 403 You do not have permission to perform this action | None |
| IN12 | Inventory/Tagging | Unknown receipt rejected | tag against M2627RMO9999 | Purchase Clerk | 404 | 404 No purchase found for Receipt No 'M2627RMO9999' | PASS | — | POST /inventory/tag -> 404 No purchase found for Receipt No 'M2627RMO9999' | None |
| IN13 | Inventory/Tagging | Line must belong to the receipt | receipt A + line id from receipt B | Purchase Clerk | 404/422 | 422 That purchase line does not belong to this receipt. | PASS | — | POST /inventory/tag -> 422 That purchase line does not belong to this receipt. | None |
| IN14 | Inventory/Tagging | Drafts can't be tagged (no Receipt No yet) | look up a draft | Purchase Clerk | 404 | 404 No purchase found for Receipt No 'NONE' | PASS | — | GET /inventory/receipt/<draft> -> 404 No purchase found for Receipt No 'NONE' | None |
| IN15.PUT | Inventory/Tagging | Tagged inventory is read-only at the backend | Admin PUT on a tagged piece | Admin | 409 | 409 Inventory item ANK-925-000010 is tagged and read-only; it cannot be edited. Purchase details change only through an authorised purchase amendment; a piece tagged wrongly must be voided and tagged again. | PASS | — | PUT /inventory/10 -> 409 Inventory item ANK-925-000010 is tagged and read-only; it cannot be edited. Purchase details change only through an authorised purchase amendment; a piece tagged wrongly must be voided and tagged again. | None |
| IN15.PATCH | Inventory/Tagging | Tagged inventory is read-only at the backend | Admin PATCH on a tagged piece | Admin | 409 | 409 Inventory item ANK-925-000010 is tagged and read-only; it cannot be edited. Purchase details change only through an authorised purchase amendment; a piece tagged wrongly must be voided and tagged again. | PASS | — | PATCH /inventory/10 -> 409 Inventory item ANK-925-000010 is tagged and read-only; it cannot be edited. Purchase details change only through an authorised purchase amendment; a piece tagged wrongly must be voided and tagged again. | None |
| IN16 | Inventory/Tagging | Tagged piece media read-only | Admin uploads an image | Admin | 409 | 409 Inventory item ANK-925-000010 is tagged and read-only; it cannot be changed. Purchase details change only through an authorised purchase amendment; a piece tagged wrongly must be voided and tagged again. | PASS | — | POST /inventory/10/image -> 409 Inventory item ANK-925-000010 is tagged and read-only; it cannot be changed. Purchase details change only through an authorised purchase amendment; a piece tagged wrongly must be voided and tagged again. | None |
| IN17 | Inventory/Tagging | Void needs inventory:delete | Clerk voids via API | Purchase Clerk | 403 | 403 You do not have permission to perform this action | PASS | — | DELETE /inventory/10 -> 403 You do not have permission to perform this action | None |
| IN18 | Inventory/Tagging | Void needs a reason | void without reason | Store Manager | 422 | 422 A reason (at least 5 characters) is required to void an inventory item. | PASS | — | DELETE /inventory/10 -> 422 A reason (at least 5 characters) is required to void an inventory item. | None |
| IN19 | Inventory/Tagging | Void reason can't be spaces | reason = 6 spaces | Store Manager | 422 | 422 A reason (at least 5 characters) is required to void an inventory item. | PASS | — | DELETE /inventory/10 -> 422 A reason (at least 5 characters) is required to void an inventory item. | None |
| IN20 | Inventory/Tagging | Authorised void | Store Manager voids one tag with reason | Store Manager | 204 | 204  | PASS | — | DELETE /inventory/10 -> 204  | None |
| IN21 | Inventory/Tagging | Void returns the piece to Pending | re-load receipt | Store Manager | tagged 4, pending 8 | 4/8 | PASS | — | GET /inventory/receipt/M2627RMO0008 | None |
| IN22 | Inventory/Tagging | Voided tag searchable in Find the Asset, status VOIDED + who/when/why | Sales Executive searches the voided tag | Sales Executive | 200, voided, reason/by/at present | 200 voided by=Ravi Kumar 1ABF at=2026-10-04T14:58:57.514506Z reason=Stone missing - sent back to karigar | PASS | — | GET /inventory/asset/ANK-925-000010 -> 200  | None |
| IN23 | Inventory/Tagging | Voided tag never active stock | inventory list (default and status=voided) | Admin | not listed as stock | default=0 status=voided=0 | PASS | — | GET /inventory?search=ANK-925-000010 | None |
| IN24 | Inventory/Tagging | Voided tag is terminal (no re-void, no reactivation) | void again; PUT status=in_stock | Admin | 409, 409 | 409 Inventory item ANK-925-000010 is 'voided' and cannot be voided. \| 409 Inventory item ANK-925-000010 is tagged and read-only; it cannot be edited. Purchase details change only through an authorised purchase amendment; a piece tagged wrongly must be voided and tagged again. | PASS | — | DELETE/PUT /inventory/10 -> 409 Inventory item ANK-925-000010 is tagged and read-only; it cannot be edited. Purchase details change only through an authorised purchase amendment; a piece tagged wrongly must be voided and tagged again. | None |
| IN25 | Inventory/Tagging | Voided Tag Number never reused | direct entry with the voided tag (both cases) | Admin | 409, 409 | 409 Tag number 'ANK-925-000010' is already in use \| 409 Tag number 'ank-925-000010' is already in use | PASS | — | POST /inventory -> 409 Tag number 'ANK-925-000010' is already in use | None |
| IN26 | Inventory/Tagging | Re-tagging the returned piece issues a NEW tag | tag 1 more piece | Purchase Clerk | 201, new tag != voided tag | 201  new=ANK-925-000015 | PASS | — | POST /inventory/tag -> 201  | None |
| AM01.1 | Purchase+Inventory | Amendment constraints on tagged lines | category on tagged line | Store Manager | 409/422 | 409 Line 1: Category cannot change — 5 piece(s) are already tagged from this line (their Tag Numbers and purity depend on it). | PASS | — | PUT /purchases/14/amend -> 409 Line 1: Category cannot change — 5 piece(s) are already tagged from this line (their Tag Numbers and purity depend on it). | None |
| AM01.2 | Purchase+Inventory | Amendment constraints on tagged lines | purity on tagged line | Store Manager | 409/422 | 409 Line 1: Purity cannot change — 5 piece(s) are already tagged from this line (their Tag Numbers and purity depend on it). | PASS | — | PUT /purchases/14/amend -> 409 Line 1: Purity cannot change — 5 piece(s) are already tagged from this line (their Tag Numbers and purity depend on it). | None |
| AM01.3 | Purchase+Inventory | Amendment constraints on tagged lines | pcs below tagged (4 live) | Store Manager | 409/422 | 409 Line 1: Purchased Qty 2 would be less than the 5 piece(s) already tagged. Purchased Qty must be >= Tagged Qty. | PASS | — | PUT /purchases/14/amend -> 409 Line 1: Purchased Qty 2 would be less than the 5 piece(s) already tagged. Purchased Qty must be >= Tagged Qty. | None |
| AM01.4 | Purchase+Inventory | Amendment constraints on tagged lines | gross below tagged gross (100 g) | Store Manager | 409/422 | 409 Line 1: Gross Wt 50 would be less than the 350.000g already tagged from this line. | PASS | — | PUT /purchases/14/amend -> 409 Line 1: Gross Wt 50 would be less than the 350.000g already tagged from this line. | None |
| AM01.5 | Purchase+Inventory | Amendment constraints on tagged lines | remove the tagged line | Store Manager | 409/422 | 409 Line 1 cannot be removed — 5 piece(s) are already tagged from it. Only untagged lines can be removed. | PASS | — | PUT /purchases/14/amend -> 409 Line 1 cannot be removed — 5 piece(s) are already tagged from it. Only untagged lines can be removed. | None |
| AM01.6 | Purchase+Inventory | Amendment constraints on tagged lines | transaction date into next FY | Store Manager | 409/422 | 409 Transaction Date must stay in financial year 2627 — Receipt No M2627RMO0008 was issued in that year. | PASS | — | PUT /purchases/14/amend -> 409 Transaction Date must stay in financial year 2627 — Receipt No M2627RMO0008 was issued in that year. | None |
| AM02 | Purchase+Inventory | Authorised amendment saves | change invoice, dealer, qty 12→14, gross 300→350, section | Store Manager | 200 | 200  | PASS | — | PUT /purchases/14/amend -> 200  | None |
| AM03 | Purchase+Inventory | Purchase ID and Purchase Item IDs unchanged | compare ids before/after | Store Manager | purchase 14, line 14 | purchase 14, lines [14] | PASS | — | GET /purchases/14 | None |
| AM04 | Purchase+Inventory | Inventory keeps pointing to the same purchase_item_id | products of the line before/after | Store Manager | same products, same line id | before={10: 14, 11: 14, 12: 14, 13: 14, 14: 14, 15: 14} after={10: 14, 11: 14, 12: 14, 13: 14, 14: 14, 15: 14} | PASS | — | products table (read-only) | None |
| AM05 | Purchase+Inventory | Dealer / Invoice / Section changes carried to tagged pieces | inspect live pieces | Store Manager | all live pieces updated | [{'tag_number': 'ANK-925-000011', 'dealer_id': 5, 'purchase_order_number': 'BAL/1ABF/1-R', 'section_id': 3, 'floor_id': 71, 'status': 'in_stock'}, {'tag_number': 'ANK-925-000012', 'dealer_id': 5, 'purchase_order_number': 'BAL/1ABF/1-R', 'section_id': 3, 'floor_id': 71, 'status': 'in_stock'}] | PASS | — | products table (read-only) | None |
| AM06 | Purchase+Inventory | Voided piece history stays traceable after amendment | voided tag detail | Admin | still voided; shows current purchase (dealer/invoice) via its purchase line | status=voided dealer=Venkateswara Silver 1ABF po=BAL/1ABF/1-R stored_po=BAL/1ABF/1A | PASS | — | GET /inventory/asset/ANK-925-000010 | None |
| AM07 | Purchase+Inventory | Receipt reflects amended totals | re-load receipt | Store Manager | 14 total / 5 tagged / 9 pending | 14/5/9 | PASS | — | GET /inventory/receipt/M2627RMO0008 | None |
| AM08 | Purchase+Inventory | Audit trail: field, old, new, user, time, reason | history as Auditor | Auditor (read-only) | Invoice No, Dealer, Qty, Gross, Section rows; all with user/time/reason | 200 fields=['Dealer', 'Gross Wt', 'Invoice No', 'Qty (Pcs)', 'Section'] complete=True | PASS | — | GET /purchases/14/history -> 200 [{"id":29,"amendment_no":1,"change_type":"update","purchase_item_id":null,"line_no":null,"field":"Invoice No","old_value | None |
| AM09 | Purchase+Inventory | Read-only user can't amend | Auditor amends via API | Auditor (read-only) | 403 | 403 You do not have permission to perform this action | PASS | — | PUT /purchases/14/amend -> 403 You do not have permission to perform this action | None |
| CA01 | Purchase | Cancel needs purchase:cancel | Clerk cancels via API | Purchase Clerk | 403 | 403 You do not have permission to perform this action | PASS | — | POST /purchases/14/cancel -> 403 You do not have permission to perform this action | None |
| CA02 | Purchase | Cancel needs a reason | cancel with empty reason | Store Manager | 422 | 422 String should have at least 5 characters | PASS | — | POST /purchases/14/cancel -> 422 String should have at least 5 characters | None |
| CA03 | Purchase | Authorised cancellation | Store Manager cancels with reason | Store Manager | 200, status cancelled | 200 cancelled | PASS | — | POST /purchases/14/cancel -> 200  | None |
| CA04 | Purchase | Cancellation reverses in-stock tags; voided stay voided | piece statuses after cancel | Store Manager | in-stock → reversed; voided unchanged | {'ANK-925-000010': 'voided', 'ANK-925-000011': 'reversed', 'ANK-925-000012': 'reversed', 'ANK-925-000013': 'reversed', 'ANK-925-000014': 'reversed', 'ANK-925-000015': 'reversed'} | PASS | — | products table (read-only) | None |
| CA05 | Purchase | Cancelled purchase is immutable | Admin: amend / cancel again / tag / delete | Admin | all 409 (or 422) | [409, 409, 422, 409] | PASS | — | PUT amend, POST cancel, POST tag, DELETE | None |
| CA06 | Purchase | Cancelled purchase stays viewable with who/when/why | Auditor opens it | Auditor (read-only) | status cancelled, reason, cancelled_by, receipt kept | cancelled M2627RMO0008 by=Ravi Kumar 1ABF reason=Lot returned - quality rejected | PASS | — | GET /purchases/14 | None |
| CA07 | Purchase | Reversed pieces stay findable and traceable | Find the Asset on a reversed tag | Sales Executive | status reversed with receipt | reversed M2627RMO0008 | PASS | — | GET /inventory/asset/ANK-925-000011 | None |
| CA08 | Purchase | Cancelled purchase visible in list but excluded from totals | purchase list + summary | Admin | listed with status cancelled | rows=['cancelled'] | PASS | — | GET /purchases?search=M2627RMO0008 | None |
| CU01 | Customer | Create customer with mandatory fields | Sales Executive adds a walk-in customer | Sales Executive | 201 + unique code | 201 MCUST000008 | PASS | — | POST /customers -> 201  | None |
| CU02.1 | Customer | Mandatory: Name, Mobile, Address, Pincode (missing and spaces) | name missing / spaces | Sales Executive | 422, 422 | 422, 422 | PASS | — | POST /customers -> 422 String should have at least 1 character | None |
| CU02.2 | Customer | Mandatory: Name, Mobile, Address, Pincode (missing and spaces) | mobile missing / spaces | Sales Executive | 422, 422 | 422, 422 | PASS | — | POST /customers -> 422 String should have at least 1 character | None |
| CU02.3 | Customer | Mandatory: Name, Mobile, Address, Pincode (missing and spaces) | address missing / spaces | Sales Executive | 422, 422 | 422, 422 | PASS | — | POST /customers -> 422 String should have at least 1 character | None |
| CU02.4 | Customer | Mandatory: Name, Mobile, Address, Pincode (missing and spaces) | pincode missing / spaces | Sales Executive | 422, 422 | 422, 422 | PASS | — | POST /customers -> 422 String should have at least 1 character | None |
| CU03 | Customer | Invalid date rejected | DOB 30-Feb | Sales Executive | 422 | 422 Input should be a valid date or datetime, day value is outside expected range | PASS | — | POST /customers -> 422 Input should be a valid date or datetime, day value is outside expected range | None |
| CU04 | Customer | Future date of birth | DOB in the future | Sales Executive | 422 | 201  | GAP | Low | POST /customers -> 201  | Reject DOB/anniversary after today |
| CU05 | Customer | Mobile number format | mobile '98abc' | Sales Executive | 422 | 201  | GAP | Medium | POST /customers -> 201  | Validate mobile as 10 digits (business to confirm format) |
| CU06 | Customer | Pincode format | pincode '5000' | Sales Executive | 422 | 201  | GAP | Low | POST /customers -> 201  | Validate 6-digit Indian pincode |
| CU07 | Customer | Duplicate mobile (business question) | second customer with the same mobile | Sales Executive | documented behaviour | accepted (duplicate allowed): 201  | QUESTION | Medium | POST /customers -> 201  | Business decision: should mobile be unique per customer? |
| CU08 | Customer | Search by Name / Mobile / Customer ID | search each | Sales Executive | found by each | {'name': True, 'mobile': True, 'code': True} | PASS | — | GET /customers?search=... | None |
| CU09 | Customer | Open customer details | GET detail | Sales Executive | 200 with address & DOB | 200 Plot 12, Pipeline Rd, Manikonda 1988-03-12 | PASS | — | GET /customers/8 -> 200  | None |
| CU10 | Customer | Edit customer | change address | Sales Executive | 200, new address | 200 Flat 3B, Lanco Hills, Manikonda | PASS | — | PUT /customers/8 -> 200  | None |
| CU11 | Customer | Referral information captured | new customer referred by an existing one | Sales Executive | referral details saved | 201 {'referred_by': {'id': 53, 'label': 'Existing Customer'}, 'referrer_name': 'Lakshmi Reddy 1ABF', 'referrer_mobile': '9849011111', 'referral_count': 0, 'referral_points': '0.00', 'referral_value': '0.00'} | PASS | — | POST /customers -> 201  | None |
| CU12 | Customer | Referrer's referral count (business question) | referrer after the referral | Sales Executive | documented behaviour | referral_count=0 | QUESTION | Low | GET /customers/8 | Business decision: should referral count/points update automatically? |
| CU13 | Customer | Referral numbers can't be negative | referral_count -3, points -50 | Sales Executive | 422 | 422 Input should be greater than or equal to 0; Input should be greater than or equal to 0 | PASS | — | POST /customers -> 422 Input should be greater than or equal to 0; Input should be greater than or equal to 0 | None |
| CU14 | Customer | Deactivate customer | set inactive | Sales Executive | 200, inactive | 200 False | PASS | — | PATCH /customers/8/active -> 200  | None |
| CU15 | Customer | Delete needs customer:delete | Sales Executive deletes via API | Sales Executive | 403 | 403 You do not have permission to perform this action | PASS | — | DELETE /customers/8 -> 403 You do not have permission to perform this action | None |
| CU16 | Customer | Read-only user can view, not change | Auditor create / edit | Auditor (read-only) | 403, 403 | 403, 403 | PASS | — | POST/PUT /customers | None |
| CU17 | Customer | List exposes the spec columns | list row keys | Sales Executive | none missing | none | PASS | — | GET /customers | None |
| DL01.1 | Dealer | Dealer mandatory fields | missing name | Admin | 422 | 422 Field required | PASS | — | POST /dealers -> 422 Field required | None |
| DL01.2 | Dealer | Dealer mandatory fields | missing short_code | Admin | 422 | 422 Field required | PASS | — | POST /dealers -> 422 Field required | None |
| DL01.3 | Dealer | Dealer mandatory fields | missing type_id | Admin | 422 | 422 Field required | PASS | — | POST /dealers -> 422 Field required | None |
| DL01.4 | Dealer | Dealer mandatory fields | missing metal_type_id | Admin | 422 | 422 Field required | PASS | — | POST /dealers -> 422 Field required | None |
| DL01.5 | Dealer | Dealer mandatory fields | missing contact_number | Admin | 422 | 422 Field required | PASS | — | POST /dealers -> 422 Field required | None |
| DL02 | Dealer | Space-only dealer name rejected | name = spaces | Admin | 422 | 422 String should have at least 1 character | PASS | — | POST /dealers -> 422 String should have at least 1 character | None |
| DL03 | Dealer | Short code unique (case-insensitive) | reuse short code in lower case | Admin | 409 | 409 Short code 'bal1abf' is already in use | PASS | — | POST /dealers -> 409 Short code 'bal1abf' is already in use | None |
| DL04 | Dealer | Edit dealer | change contact number | Admin | 200 | 200 | PASS | — | PUT /dealers/4 -> 200  | None |
| DL05 | Dealer | Dealer search and filters | search by name/short code; filter type+metal | Purchase Clerk | found; filter 200 | {'name': True, 'short_code': True} filter=200 | PASS | — | GET /dealers?search=… / ?type_id&metal_type_id | None |
| DL06 | Dealer | Dealer create needs dealer:create | Clerk creates a dealer via API | Purchase Clerk | 403 | 403 You do not have permission to perform this action | PASS | — | POST /dealers -> 403 You do not have permission to perform this action | None |
| DL07 | Dealer | Dealer balance after purchase / cancellation (ledger gap — documented) | post a ₹ purchase then cancel it; re-read dealer balances | Admin | documented behaviour | before={'credit_value': '0.00', 'debit_value': '0.00', 'credit_metal': '0.000', 'debit_metal': '0.000'} after_post={'credit_value': '0.00', 'debit_value': '0.00', 'credit_metal': '0.000', 'debit_metal': '0.000'} after_cancel={'credit_value': '0.00', 'debit_value': '0.00', 'credit_metal': '0.000', 'debit_metal': '0.000'} | GAP | High | GET /dealers/5 | Dealer Ledger (next phase) — balances are opening values only |
| DL08 | Dealer | Inactive dealer used on a new purchase (business question) | deactivate dealer, then post a purchase | Store Manager | documented behaviour | accepted: 200  | QUESTION | Medium | POST /purchases/{id}/post -> 200  | Business decision: block new purchases from inactive dealers? |
| EM01 | Employee | Create employee; Reports To optional | no Reports To | Admin | 201 + code | 201 M1026emp013 | PASS | — | POST /employees -> 201  | None |
| EM02.1 | Employee | Employee mandatory fields | missing dob | Admin | 422 | 422 Field required | PASS | — | POST /employees -> 422 Field required | None |
| EM02.2 | Employee | Employee mandatory fields | missing doj | Admin | 422 | 422 Field required | PASS | — | POST /employees -> 422 Field required | None |
| EM02.3 | Employee | Employee mandatory fields | missing department_id | Admin | 422 | 422 Field required | PASS | — | POST /employees -> 422 Field required | None |
| EM02.4 | Employee | Employee mandatory fields | missing designation_id | Admin | 422 | 422 Field required | PASS | — | POST /employees -> 422 Field required | None |
| EM02.5 | Employee | Employee mandatory fields | missing work_shift_id | Admin | 422 | 422 Field required | PASS | — | POST /employees -> 422 Field required | None |
| EM02.6 | Employee | Employee mandatory fields | missing address1 | Admin | 422 | 422 Field required | PASS | — | POST /employees -> 422 Field required | None |
| EM02.7 | Employee | Employee mandatory fields | missing pincode | Admin | 422 | 422 Field required | PASS | — | POST /employees -> 422 Field required | None |
| EM02.8 | Employee | Employee mandatory fields | missing state | Admin | 422 | 422 Field required | PASS | — | POST /employees -> 422 Field required | None |
| EM02.9 | Employee | Employee mandatory fields | missing district | Admin | 422 | 422 Field required | PASS | — | POST /employees -> 422 Field required | None |
| EM03 | Employee | Space-only name rejected | name = spaces | Admin | 422 | 422 String should have at least 1 character | PASS | — | POST /employees -> 422 String should have at least 1 character | None |
| EM04 | Employee | Invalid date rejected | DOJ month 13 | Admin | 422 | 422 Input should be a valid date or datetime, month value is outside expected range of 1-12 | PASS | — | POST /employees -> 422 Input should be a valid date or datetime, month value is outside expected range of 1-12 | None |
| EM05 | Employee | Edit employee without Reports To | rename, Reports To empty | Admin | 200 | 200 | PASS | — | PUT /employees/13 -> 200  | None |
| EM06 | Employee | Can't report to self | Reports To = self | Admin | 422 | 422 An employee cannot report to themselves | PASS | — | PUT /employees/13 -> 422 An employee cannot report to themselves | None |
| EM07 | Employee | Salary/Bank hidden without the sensitive permissions | Auditor (all :read, no salary/bank perms) | Auditor (read-only) | bank & salary hidden | bank=None salary=None | PASS | — | GET /employees/9 | None |
| RB01 | RBAC | Login required | no token | Anonymous | 401 | 401 Not authenticated | PASS | — | GET /purchases | None |
| RB02 | RBAC | Tampered token rejected | modified JWT signature | Anonymous | 401 | 401 Could not validate credentials | PASS | — | GET /purchases | None |
| RB03 | RBAC | Refresh token can't be used as access token | refresh token as bearer | Auditor | 401 | 401 Could not validate credentials | PASS | — | GET /purchases | None |
| RB04 | RBAC | Read-only user: every write is 403 | Auditor tries writes across modules | Auditor (read-only) | all 403 | {'POST /purchases': 403, 'POST /inventory/tag': 403, 'DELETE /inventory/{id}': 403, 'POST /dealers': 403, 'POST /employees': 403, 'POST /rbac/users': 403, 'POST /product-categories': 403} | PASS | — | see codes | None |
| RB05 | RBAC | Read-only user can read every module | Auditor GET lists | Auditor (read-only) | all 200 | {'/purchases': 200, '/inventory': 200, '/customers': 200, '/dealers': 200, '/employees': 200} | PASS | — | see codes | None |
| RB06 | RBAC | Users only reach granted modules | Sales Executive opens purchases/dealers/employees/users | Sales Executive | all 403 | {'/purchases': 403, '/dealers': 403, '/employees': 403, '/rbac/users': 403} | PASS | — | see codes | None |
| RB07 | RBAC | No self-escalation | Sales Exec grants self permissions / Admin role | Sales Executive | 403, 403 | 403, 403 | PASS | — | PUT /rbac/users/13 -> 403 You do not have permission to perform this action | None |
| RB08 | RBAC | user:manage holder can't make themselves Admin (escalation) | user:manage sets own role = Admin | Employee with user:manage | 403/422 — or business accepts user:manage as Admin-equivalent | 403 Only an Admin can assign the Admin role. -> now superuser=False | PASS | — | PUT /rbac/users/15 -> 403 Only an Admin can assign the Admin role. | None |
| RB09 | RBAC | user:manage holder can't create an Admin login | create new user with Admin role | Employee with user:manage | 403/422 | 403 Only an Admin can assign the Admin role. | PASS | — | POST /rbac/users -> 403 Only an Admin can assign the Admin role. | None |
| RB10 | RBAC | Deactivated login loses access immediately | existing token, refresh, fresh login | Deactivated user | 401 / 401 / 401(or 403) | [401, 401, 403] | PASS | — | GET /customers, POST refresh/login | None |
| RB11 | RBAC | Deactivating the EMPLOYEE also blocks their login | employee record set inactive | Deactivated employee | 401 / login refused | [401, 403] | PASS | — | GET /customers, POST /auth/login | None |
| RB12 | RBAC | An Admin can't lock themselves out | an Admin deactivates their own login | Admin | 409/422 | 422 You cannot deactivate your own login or change your own role. -> own /me afterwards=200 | PASS | — | PUT /rbac/users/{self} | None |
