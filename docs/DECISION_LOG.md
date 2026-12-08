# Decision Log

Owner decisions in chronological order. **ID** is the identifier the project actually used (QA finding codes such as
`PUR-029`, or the `R…` stabilisation items). `—` means the decision never had an ID, so none is invented here. Dates are the
owner's local date (IST) of the instruction. Commits refer to `feature/purchase-settlement-manual-qa`.

Status: **Implemented** · **Superseded** (replaced by a later decision) · **Pending** (approved, not done) · **Open** (not
decided yet) · **Future scope**.

To add a decision: append a row (never rewrite an old one; mark it Superseded and point to the new row), and update
[PROJECT_STATUS.md](PROJECT_STATUS.md) and the module doc in the same pull request.

## 1. Foundations (before 2026-09-30)

| Date | ID | Decision | Reasoning | Status | Where / tests |
|---|---|---|---|---|---|
| ≤ 2026-09 | — | Locked decisions: Ant Design; SQLite for development, PostgreSQL-capable code; soft delete everywhere; single branch Manikonda (`M`); Admin + employees only log in; INR money `NUMERIC(14,2)`, weights `NUMERIC(12,3)` g; Admin + Employee roles with per-user permissions | Owner's initial brief | Implemented (except production PostgreSQL/Docker hosting: **Future scope**) | [history §2](history/ARCHITECTURE_PLAN_AND_PHASES.md) |
| ≤ 2026-09 | — | Daily rate entered manually per purity | Initial brief | **Superseded** (2026-11-18 single base rate) | — |
| 2026-09-25 | — | Dealer simplification: Lot Details removed; the purchase **Receipt No** is the reference for tagging | Remove unnecessary complexity | Implemented | history §11.9 |
| 2026-09-25 | — | Receipt-based inventory tagging: one asset per physical piece, auto Tag Number; tagged qty ≤ purchased qty | Traceability | Implemented | `inventory/tagging.py`; `test_tagging.py` |
| 2026-09-25 | — | Tagged inventory is **read-only**; wrong pieces are voided with a reason | Inventory derives from purchases | Implemented | `inventory/service.py`; `test_inventory.py` |
| 2026-09-29 | — | Purchase lifecycle: draft → posted (Receipt No, locked) → controlled amendment with reason and field audit; cancellation instead of deletion; stable line ids | Posted purchases are accounting records | Implemented | `purchases/lifecycle.py`; `test_purchase_lifecycle.py`; history §11.13–11.14 |

## 2. QA, UAT and stabilisation (2026-09-30 to 2026-11-19)

| Date | ID | Decision | Reasoning | Status | Where / tests |
|---|---|---|---|---|---|
| 2026-09-30 | — | QA phase: fix verified integrity, concurrency and validation defects | Testing before new features | Implemented (`cb95286`) | — |
| 2026-10-04 | — | Clean database + UAT; voided tags stay traceable; fresh-database seed | UAT on clean data | Implemented (`f35b362`, `e90e5a3`) | `backend/app/seed.py` |
| 2026-11-13 | R4 | Secure file uploads: private storage, content validation, authenticated access | P0 security finding | Implemented (`3a3d03f`) | `app/core/uploads.py`; `test_uploads.py` |
| 2026-11-13 | — | Upgrade Vite to 6.4.6 and harden the development server (binds 127.0.0.1) | P0 security finding | Implemented (`476afc4`) | `frontend/vite.config.ts` |
| 2026-11-16 | R1 / R2 | A cancelled purchase is terminal: it cannot be edited (R1) or posted (R2). Row locks for the purchase lifecycle and inventory | Data integrity under concurrency | Implemented (`5d7de18`) | `test_purchase_terminal_state.py`, `test_purchase_concurrency.py` |
| 2026-11-16 | R6 | Amendments are validated with the same rules as posting | A posted purchase must always be valid | Implemented (`55cde7a`) | `test_purchase_amendment_validation.py` |
| 2026-11-16 | — | Money: 2 dp ROUND_HALF_UP (₹10.125 → ₹10.13). Not automatically applied to weights, purity or rates | Owner-approved currency convention | Implemented (`1938ad3`, 2026-12-01) | `app/common/money.py`; `test_money_rounding.py` |
| 2026-11-17 | — | Tag printing on a TVS LP 46 NEO printer (Print Tag action) | Owner request: design proposal only | **Future scope** (nothing implemented) | — |
| 2026-11-18 | — | One daily 99.9 base rate; all other purities derived (base × purity / 100, half-up 2 dp); history never altered | Simpler daily entry | Implemented (`db1c67f`) | `metal_rates/service.py`; `test_daily_base_rate.py` |
| 2026-11-19 | — | Amendment and cancellation reasons: 5–500 characters after trimming | Meaningful audit reasons | Implemented (`f3d5b83`) | `test_purchase_reason_validation.py` |
| 2026-11-19 | — | Horizontal mega-menu navigation; menu items follow permissions | UX | Implemented (`9b7b0ae`) | `frontend/src/components/navigation/` |

## 3. Piece purchases and tagging safeguards (2026-11-24 to 2026-11-26)

| Date | ID | Decision | Reasoning | Status | Where / tests |
|---|---|---|---|---|---|
| 2026-11-24 | — | Each purchase line has a Transaction Type: **Piece** (Pcs × Piece Rate, no weights) or **gm** (weight calculation). Older lines stay legacy until converted | Articles bought per piece | Implemented (`758c1f3`, `8f89905`, `be3c475`) | `test_purchase_transaction_type.py` |
| 2026-11-25 | — | Piece lines are tagged by quantity only; mixed receipts are tagged per line type | Owner's finalised requirements | Implemented | `test_piece_tagging.py` |
| 2026-11-25 | — | Tagging requests carry an `Idempotency-Key`; a retry never tags twice; failed saves and page reloads are recoverable | A lost response must not duplicate stock | Implemented | `test_tagging_hardening.py` |
| 2026-11-26 | — | Rate amendments re-rate only `in_stock` pieces. A future Sales module must move sold pieces out of `in_stock` | Never rewrite a sold piece | Implemented; Sales part is **Future scope** | `lifecycle.RERATE_STATUSES`; [BUSINESS_RULES.md §9](BUSINESS_RULES.md#9-inventory-and-tagging) |

## 4. QA campaign and the 2026-12-01 decisions

| Date | ID | Decision | Reasoning | Status | Where / tests |
|---|---|---|---|---|---|
| 2026-11-30 | — | QA Sprint 1: Non-Tag Entry rules, money-input normalisation, master-reference validation (field-specific 422), `permission_denied` envelope for every 403, strict tag quantity | QA findings | Implemented (`8c8f0df`, `1938ad3`, `d2f651d`) | `test_non_tag_entry_validation.py`, `test_reference_validation.py`, `test_permission_errors.py` |
| 2026-12-01 | PUR-029 | Reject a duplicate Purchase Invoice No for the same dealer (trimmed, case-insensitive; drafts and posted; cancelled/deleted release it) under the dealer-row lock | Prevent double entry of a supplier invoice | Implemented (`78e49cc`) | `lifecycle.ensure_invoice_unique`; `test_duplicate_invoice.py` |
| 2026-12-01 | PUR-029 (index) | Add a partial unique database index as the final guard | Safety net | **Pending**: deferred to the clean-database reset | design in history §12.1 |
| 2026-12-01 | INV-015 | A gm asset stores its line's Rate/Grm as Purchase Rate and shows its unit; in-stock assets are re-rated on amendment | Correct inventory valuation | Implemented (`082773f`) | `test_gm_purchase_rate.py` |
| 2026-12-01 | GM-012 | Block overweight tagging with zero tolerance | Tagged weight can never exceed purchased weight | Implemented (`c476413`) | `test_gm_weight_limit.py` |
| 2026-12-01 | — | Development database holds dummy data only. **One full reset** (rebuild from migrations + seed, then a test dataset created through the API), with `SECRET_KEY` rotation during the reset | A clean, consistent dummy database | **Pending** (not executed) | history §12.3 |
| 2026-12-01 | — | Prepare a reproducible test-dataset script under `backend/qa/`, shown to the owner before it is ever run | Reproducible test data | **Pending**: a draft exists only in the owner's local working tree (not published, never run, written before the settlement rules) | — |
| 2026-12-01 | DB-014 | Old QA record with a pre-fix money value: cleanup authorised, done by the reset | — | **Pending** (with the reset) | history §12.2 |
| 2026-12-01 | CALC-015 | Tax-inclusive purchase entry | — | **Open** | — |
| 2026-12-01 | CALC-016 | Weight rounding convention | — | Resolved **for purchases only** on 2026-12-04 (below); inventory still uses Decimal's default rounding | — |
| 2026-12-01 | INV-012 | Voided assets in the Inventory List | — | **Open** | — |
| 2026-12-01 | IDEM-024B | Recovery of an unreadable tagging operation without a usable key | — | **Open** | — |
| 2026-12-02 | — | Pause the dataset work and manually test the latest implementation first | — | Done | — |

## 5. Purchase settlement rules and dealer ledger (2026-12-03 to 2026-12-04)

| Date | ID | Decision | Reasoning | Status | Where / tests |
|---|---|---|---|---|---|
| 2026-12-03 | — | **Cash and Carry**: Cr.Days and Credit Date disabled; stale credit values never stored | No credit period | Implemented (`d949667`) | `schemas._cash_and_carry_has_no_credit`; `test_purchase_header_rules.py` |
| 2026-12-03 | — | Withdraw "Pure Wt With Mc&Tax" and "Pure Wt Mc Add.ch & Tax" from new choices; keep historical records readable | Owner simplification | Implemented | `pricing.LEGACY_ADJUST_TYPES` |
| 2026-12-03 | — | Charges As Wt: charges ÷ rate (₹400 ÷ ₹161 ≈ 2.484 g) added to Pure Wt | Owner rule | Implemented (refined 2026-12-04: per line, own rate) | `test_purchase_settlement.py::test_charges_as_weight_owner_example` |
| 2026-12-03 | — | Pure Wt With Mc(Value): MC = sum of positive non-metal components **including Tax** | — | **Superseded** 2026-12-04: money = Piece Value + Other Charges; tax is purchase-level and added once | — |
| 2026-12-03 | — | Bill Value / Charges section takes no part in calculations; Hallmark Charge, H/M Tax and Current Rate excluded; the rate comes from the line's Rate/Grm | Owner instruction | Implemented | `lifecycle.prepare_inputs`; `::test_bill_value_section_takes_no_part` |
| 2026-12-03 | — | The Summary section is the source of purchase totals, with a new **Total Cost (Value)** | One calculation path | Implemented | `service._compute_settlement` |
| 2026-12-03 | — | Credit purchases add their outstanding metal/value to the dealer; Cash and Carry adds nothing; show the dealer's balance on a new purchase. **Dealer Transaction screen not built** | Track dealer balances | Implemented; screen **Future scope** | [DEALER_LEDGER_AND_ACCOUNTING.md](DEALER_LEDGER_AND_ACCOUNTING.md) |
| 2026-12-04 | — | Tax moves to purchase level: no line tax; Tax Basis **Whole Purchase** / **Other Charges Only**; Tax Type IGST / CGST + SGST; applied once | Avoid double tax | Implemented | `test_purchase_settlement.py` tax tests |
| 2026-12-04 | — | Pure Wt with non-zero charges: **block posting** (owner option C) | Never silently drop charges | Implemented | `::test_pure_wt_refuses_other_charges` |
| 2026-12-04 | — | Remove "Direct Receipt In Value" from new choices | Owner simplification | Implemented | `test_purchase_header_rules.py` |
| 2026-12-04 | — | Charges As Wt: per gm line at that line's Rate/Grm, 3 dp half-up, then summed; refuse Piece lines; tax stays money | Owner rule | Implemented | `::test_charges_as_weight_*` |
| 2026-12-04 | — | Remove Hallmark Charge, H/M Tax (%), H/M Tax Value, H/M Tax with Charge from active use; keep history | Owner instruction | Implemented | `::test_all_four_hallmark_fields_take_no_part_in_new_purchases` |
| 2026-12-04 | — | Round Off only when there is a monetary settlement; applied once | Nothing to round on metal-only | Implemented | `::test_round_off_needs_a_monetary_settlement` |
| 2026-12-04 | — | Sign convention: Credit = shop owes dealer; Debit = dealer owes shop | Owner confirmation | Implemented | `dealers/ledger.py` |
| 2026-12-04 | — | Historical purchases stay out of the ledger; old-ERP balances arrive as **imported opening balances** (dealer master fields) | No double counting | Implemented; import **Future scope** | `::test_historical_purchases_never_enter_the_ledger` |
| 2026-12-04 | — | **Option B**: append-only dealer ledger with reversals (cancel) and reversal + replacement (amend, dealer change); never overwrite opening balances; same transaction as the purchase | Auditability and reconstruction | Implemented | `test_dealer_ledger.py` |
| 2026-12-04 | — | Settlement mapping per Txn Adjust Type; separate Summary figures (Gross Value, Total Cost, Tax, TCS, TDS, Round Off, Net Payable, Settlement Pure Wt); blank type draft-only | Never double-count | Implemented | `pricing.SETTLEMENT`; `::test_settlement_by_adjust_type` |
| 2026-12-04 | CALC-016 (purchases) | Weights: 3 dp ROUND_HALF_UP, identical in frontend, database and ledger; historical purchases keep their rounding | Owner-approved rule | Implemented | `pricing.round_weight`; `::test_halfway_weights_round_half_up_and_are_identical_everywhere` |
| 2026-12-04 | — | **Piece Value** (Piece Rate × Pcs) is separate from MC and Other Charges; settled in money under MC(Value); excluded from "Other Charges Only" tax | Tot P.Rate is product value, not a charge | Implemented | `::test_pure_wt_with_mc_value_settles_piece_value_in_money_separately` |
| 2026-12-04 | — | Stone Cost: keep the column and history; no input; refuse non-zero on new purchases | Owner instruction | Implemented | `::test_stone_cost_is_refused_on_new_purchases` |
| 2026-12-04 | — | Only `Purchase`-purpose tax rows; CGST rate = SGST rate; enforced on the backend; dropdowns filtered | Owner instruction | Implemented | `test_purchase_tax_master_and_tds.py` |
| 2026-12-04 | — | TDS only from the monetary settlement; Net Payable = Monetary Settlement − TDS; never negative; never reduces metal | Owner accounting rule | Implemented | `test_purchase_tax_master_and_tds.py::test_tds_*` |
| 2026-12-04 | — | Metal Value = stored rounded Pure Wt × the line's own Rate/Grm (never averaged) | Match what the user sees | Implemented | `::test_metal_value_uses_the_stored_rounded_pure_weight` |
| 2026-12-04 | — | Update the local dataset test to discover the Alembic head dynamically | Stale hard-coded head | Done in the owner's local working tree only (the test is not published) | — |
| 2026-12-05 | — | Publish to a **private** GitHub repository on `feature/purchase-settlement-manual-qa`; leave `master` as the README-only commit; never publish `.env`, databases, backups, QA evidence or the dataset | Collaboration with a second developer | Done (`d949667`) | [DEVELOPMENT_WORKFLOW.md](DEVELOPMENT_WORKFLOW.md) |
| 2026-12-05 | — | Write complete project documentation for new developers and new Claude sessions | Handover | This pull request | `CLAUDE.md`, `docs/` |
| 2026-12-06 | — | **Cash and Carry requires a Payment Mode** ("Payment Mode is required for Cash and Carry purchases"): enforced when posting (also by a direct API call) and on every amendment; a draft may still be saved without one (like other required fields). Credit keeps it optional. Dropdown options unchanged; no default; no schema change | Record how a Cash and Carry purchase was paid | Owner confirmed 2026-12-08. **Superseded the same day by split payments** (below): a Cash and Carry purchase is now settled by its payment rows, not by a single Payment Mode | `lifecycle.payment_problems` (replaces `payment_mode_problems`) |
| 2026-12-08 | — | **Received Metal Details: Category, Subcategory and Section are required on every line** to post or amend (also by a direct API call); the Subcategory must belong to the Category; a draft may be saved incomplete. A Category with no subcategories gets a message pointing to Products > Master Data > Subcategory (no master data is created). **Exception:** a historical tagged line whose Category/Subcategory is missing, unchanged and locked by tagging (and the Category/Subcategory match of such a line) is not reported; Section is never locked and is always required. No calculation, ledger or inventory change; no schema change | Every tagged piece already needs all three; complete purchase lines | Implemented on `feature/friend-development` (not merged). Owner confirmed 2026-12-08 | `lifecycle.line_classification_problems`; `PurchaseFormPage`; `purchaseRules.lineClassificationProblems`; `test_purchase_line_classification.py` |

| 2026-12-08 | — | **Roles.** The product owner gives the approvals required by CLAUDE.md §6 (business rules, schema, migrations) and works on `feature/friend-development`; Vishnu (repository owner) is the developer. A separate developer approval is not needed for those changes | Owner statement | Recorded | — |
| 2026-12-08 | — | **Split payments for Cash and Carry.** A Cash and Carry purchase records one payment row per mode used: Cash, Bank Transfer, UPI or Cheque ("Credit" is not offered), each mode at most once, with an optional reference (≤ 60 characters). To post or amend, every amount must be > 0 and the total must equal Net Payable (after TDS) exactly; under- and over-payment are refused. Net Payable 0.00 needs no payment row. A draft may be incomplete. `purchases.payment_mode` of a Cash and Carry purchase is derived (its one mode, "Split", or blank); a sent value is ignored. Switching to Credit needs the payments removed explicitly (the form asks first). A purchase recorded earlier with a single mode keeps it unchanged; on amendment a valid recorded mode is pre-filled for the full Net Payable, "Credit" or blank must be re-entered. Payment changes go into the amendment history. Credit purchases unchanged (optional single mode, "Credit" still offered). No dealer ledger change. New table `purchase_payments` (additive migration `d4b8e2f6a1c3`) | The shop takes part payments in several modes; replaces the single-mode rule of 2026-12-06 | Implemented on `feature/friend-development` (not merged) | `lifecycle.reconcile_payments`, `lifecycle.payment_problems`; `purchaseRules.paymentProblems`; `test_purchase_payments.py`; design in [proposals/PURCHASE_SPLIT_PAYMENTS.md](proposals/PURCHASE_SPLIT_PAYMENTS.md) |

Code comments in `purchases/pricing.py` date some line-figure rules "2026-12-05". That is when they were implemented (after
midnight IST). The owner's instruction is dated 2026-12-04.

## 6. Open questions to raise with the owner

These are not decisions. They are gaps found while writing this documentation:
- Should the dealer opening-balance fields be locked (or audited separately) after the old-ERP import? Today they are freely
  editable with `dealer:update`.
- Should Min/Max Credit Value be enforced at posting?
- Should inventory (tagging) weights also use 3 dp ROUND_HALF_UP (CALC-016 for inventory)?
- The design of the Dealer Transaction screen ([DEALER_LEDGER_AND_ACCOUNTING.md §7](DEALER_LEDGER_AND_ACCOUNTING.md#7-future-dealer-transaction-screen-boundaries)).
