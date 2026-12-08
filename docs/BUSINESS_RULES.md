# Business Rules

Every rule below is **Implemented** (in the code with automated tests) unless it is marked otherwise. Each table gives the
rule, why it exists (as the owner stated it, or as the code documents it), where it is implemented, and which tests cover it.
Purchase formulas and worked examples are in [PURCHASE_MODULE.md](PURCHASE_MODULE.md). The ledger is in
[DEALER_LEDGER_AND_ACCOUNTING.md](DEALER_LEDGER_AND_ACCOUNTING.md). Dated decisions are in [DECISION_LOG.md](DECISION_LOG.md).

Paths are abbreviated: `purchases/` = `backend/app/modules/purchases/`, `tests/` = `backend/tests/`,
`purchaseRules` = `frontend/src/features/purchases/purchaseRules.ts` (tests in `frontend/tests/purchaseRules.test.ts`).

## 1. Money, weights and units

| Rule | Why | Where | Tests |
|---|---|---|---|
| Money is `Decimal`, 2 dp, ROUND_HALF_UP, rounded where it is produced; never float | Paisa-exact totals that match on screen, in the API and in the database (QA finding CALC-016) | `backend/app/common/money.py`; `frontend/src/core/money.ts` | `tests/test_money_rounding.py`; `frontend/tests/money.test.ts` |
| Purchase weights (settlement rules): 3 dp ROUND_HALF_UP, the same rule everywhere (line pure weight, totals, converted charge weight, ledger metal) | Owner decision 2026-12-04: "0.0005 rounds up" | `purchases/pricing.round_weight`; `dealers/ledger.py` `_WT_Q`; `purchaseRules.roundWeight` | `test_purchase_settlement.py::test_halfway_weights_round_half_up_and_are_identical_everywhere`, `::test_converted_charge_weight_and_settlement_use_the_same_rule` |
| Historical purchases keep their original weight rounding (3 dp half-even) | Never change a recorded purchase | `service._q` (`ROUND_HALF_EVEN`), `service._compute_item(wt_rounding=…)`; `purchaseRules.roundWeightHalfEven` | `::test_historical_purchase_keeps_its_original_weight_rounding` |
| Metal Value = **stored, rounded** Pure Wt × the line's Rate/Grm | The value must match the weight the user sees (4.163 g × 161 = 670.24, not 670.16) | `service._compute_item` | `::test_metal_value_uses_the_stored_rounded_pure_weight` |
| Inventory (tagging) weights still use Decimal's default rounding | CALC-016 was resolved for purchases only | `inventory/service._q`, `inventory/tagging._q` | — (**known limitation**) |

## 2. Dealer and customer master

| Rule | Why | Where | Tests |
|---|---|---|---|
| Dealer Unique ID `MDLR000001` (branch code + `DLR` + 6 digits), generated | Old-ERP numbering | `modules/dealers/code_gen.py` | `test_dealers.py::test_create_dealer_generates_unique_id` |
| Dealer Short Code is entered by hand, at least 4 characters, unique (case-insensitive, deleted dealers included) | Used to identify the dealer quickly | `dealers/schemas.py`, `dealers/service._check_short_code_unique` | `::test_short_code_min_length`, `::test_short_code_unique` |
| Dealer opening balance = Credit/Debit Value and Credit/Debit Metal on the master (one side of each pair is 0) | Holds the balance brought over from the old ERP | `dealers/models.py`; `features/dealers/DealerFormPage.tsx` | `test_dealer_ledger.py::test_ledger_reconstructs_the_balance_from_opening_plus_entries` |
| Min/Max Credit Value are stored but **not enforced** | Not specified yet | `dealers/models.py` | — (**Future scope**) |
| Customer code `MCUST000001`; name, mobile, address and pincode are required | Owner specification (`requirements/Customer.md`) | `modules/customers/code_gen.py`, `customers/schemas.py` | `test_customers.py` |
| Customer sales figures read 0 until Sales exists | No sales data yet | `customers/schemas.py` (aggregates default to 0) | `test_customers.py` |
| Masters are soft-deleted, never hard-deleted | History and references must stay valid | `app/common/models.SoftDeleteMixin` and each service | `test_dealers.py::test_dealer_update_and_delete`, `test_customers.py::test_customer_update_and_delete` |

## 3. Purchase header and workflow

| Rule | Why | Where | Tests |
|---|---|---|---|
| A purchase is created as a **draft** without a Receipt No. Posting issues `M<FY>RMO<nnnn>` and locks it | Only completed purchases get a receipt; drafts can be incomplete | `service.create_purchase`, `service.post_purchase`, `_next_receipt_no` | `test_purchase_lifecycle.py::test_draft_has_no_receipt_and_edits_keep_line_ids`, `::test_post_requires_complete_purchase` |
| **Cash and Carry**: Cr.Days = 0 and Credit Date = Transaction Date, stored on every save whatever was sent | Owner 2026-12-03: Cash and Carry has no credit period | `schemas.PurchaseBase._cash_and_carry_has_no_credit`; `purchaseRules.creditFields` | `test_purchase_header_rules.py` (first 5 tests) |
| **Cash and Carry split payments**: one row per mode (Cash, Bank Transfer, UPI, Cheque; never "Credit"), each mode once, optional reference ≤ 60 characters, amounts ≥ 0 and rounded half-up to the paisa on every save. To **post or amend**: every amount > 0 and the total = Net Payable (after TDS) exactly; Net Payable 0.00 needs no row (and refuses one). A draft may be incomplete. Rows are matched by mode (updated in place, added, or soft-deleted; never recreated); `payments` omitted keeps them, `[]` removes them | Owner 2026-12-08 (replaces the single Payment Mode rule of 2026-12-06) | `lifecycle.reconcile_payments` (every save), `lifecycle.payment_problems` (in `posted_state_problems`); `purchaseRules.paymentProblems`, `paymentEntryProblems` | `test_purchase_payments.py` (24 tests); `test_purchase_header_rules.py::test_cash_and_carry_draft_saves_without_payments_but_cannot_post` and the next 5 tests; `test_purchases.py::test_direct_api_post_of_cash_and_carry_needs_payments`; `test_purchase_amendment_validation.py::test_amendment_to_cash_and_carry_*`, `::test_payments_of_a_cash_and_carry_purchase_must_still_match`; `purchaseRules.test.ts` |
| Cash and Carry **Payment Mode is derived** from the payments (its one mode, "Split", or blank); a sent value is ignored. Credit keeps an optional single Payment Mode ("Credit" still offered) and records no payments: switching to Credit needs the payments removed explicitly. A purchase recorded with a single mode before split payments keeps it (`recorded_payment_mode`); an amendment must enter its payments (a valid recorded mode is pre-filled by the form) | Owner 2026-12-08 | `lifecycle.prepare_payment_inputs`, `reconcile_payments`, `payment_state`; `purchaseRules.initialPayments` | `test_purchase_payments.py::test_single_payment_mode_is_the_summary`, `::test_credit_purchase_records_no_payments`, `::test_switching_a_draft_to_credit_needs_the_payments_removed`, `::test_purchase_recorded_with_a_single_payment_mode`; `test_dealer_ledger.py::test_switching_between_credit_and_cash_and_carry` |
| Business Model never changes a calculated figure; it only decides the ledger effect | Owner decision: settlement is decided by Txn Adjust Type | `service._compute_settlement`; `ledger.outstanding_for` | `::test_business_model_does_not_change_any_figure` |
| Txn Type **Value** offers Bill Value, Bill Value With Tax. **Metal** offers Pure Wt, Pure Wt With Mc(Value), Pure Wt With Charges As Wt, Bill Value, Bill Value With Tax | Owner specification | `pricing.ADJUST_TYPES_BY_TXN_TYPE`; `purchaseRules` | `test_purchase_transaction_type.py::test_every_offered_adjust_type_is_accepted`, `::test_adjust_type_outside_its_txn_type_is_rejected` |
| Withdrawn types (Direct Receipt In Value, Pure Wt With Mc&Tax, Pure Wt Mc Add.ch & Tax) are never offered for a new choice. A purchase holding one keeps it, but cannot post it under the settlement rules | Owner 2026-12-03/04: removed; historical records stay readable | `pricing.LEGACY_ADJUST_TYPES`, `lifecycle.validate_pricing`, `lifecycle.settlement_problems` | `test_purchase_header_rules.py::test_withdrawn_types_*`, `::test_a_draft_holding_a_withdrawn_type_is_kept_but_cannot_post`, `::test_historical_posted_purchase_with_a_withdrawn_type_stays_usable` |
| A blank Txn Adjust Type is allowed on a draft and refused at posting | Drafts may be incomplete | `lifecycle.settlement_problems` | `test_purchase_settlement.py::test_blank_adjust_type_is_draft_only` |
| **PUR-029**: Dealer + Purchase Invoice No is unique among the dealer's draft and posted purchases (trimmed, case-insensitive). Checked under the dealer-row lock on create, draft edit, posting and amendment. Cancelled and deleted purchases release it | The same supplier invoice must not be entered twice | `lifecycle.ensure_invoice_unique`; error code `duplicate_invoice` (409) | `test_duplicate_invoice.py` (14 tests) |
| The database unique index for PUR-029 | Final guard against races | — | **Pending**: deferred to the final clean-database step of the approved milestone. The application check is complete without it (design in [history doc §12.1](history/ARCHITECTURE_PLAN_AND_PHASES.md); status in [PROJECT_STATUS.md](PROJECT_STATUS.md)) |

## 4. Purchase lines: Pure Weight, making charges, Piece purchases

| Rule | Why | Where | Tests |
|---|---|---|---|
| Each line has a Transaction Type: **gm** (weight-based, the default) or **Piece** (Pcs × Piece Rate). Older lines may be **legacy** (`NULL`) and keep their combined calculation until converted | Owner Phase 18: articles bought per piece have no gram valuation | `pricing.py`, `service._compute_item` / `_compute_piece_item` | `test_purchase_transaction_type.py` |
| Piece line: Piece Value = Piece Rate × Pcs; weight inputs and per-gram PR Units are refused; posting needs Piece Rate > 0 | No gram-based valuation for a piece | `pricing.line_pricing_problems`, `lifecycle.posted_state_problems` | `::test_piece_row_*` |
| gm line: Piece Rate is refused | One pricing method per line | `pricing.line_pricing_problems` | `::test_gm_row_rejects_a_piece_rate` |
| Pure Wt = Net × fineness / 100 (+ wastage weight for Calc Type Wastage/Both); fineness = Touch% when used, otherwise Purity% | Original specification (`requirements/purchase.md`) | `service._compute_item` | `test_purchase_settlement.py`, `test_purchases.py` |
| MC (making charge): MC Units gm → MC Value × Net; flat → MC Value | Original specification | `service._compute_item` | `test_purchases.py`, `test_purchase_settlement.py` |
| Metal Value, Piece Value, MC Value and Other Charges are **separate** figures. Piece Value is **not** a charge. Other Charges = MC + Misc (+ historical Stone) | Owner 2026-12-04: never mix or double-count | `service._compute_settlement`; Summary strip in `PurchaseFormPage.tsx` | `test_purchase_settlement.py::test_summary_figures_are_separate_and_counted_once`, `::test_pure_wt_with_mc_value_settles_piece_value_in_money_separately` |
| Stone Cost is kept for history and refused when non-zero on a new purchase (no input on the form) | Owner 2026-12-04 | `lifecycle.prepare_inputs` | `::test_stone_cost_is_refused_on_new_purchases` |
| Net Wt ≤ Gross Wt; Purity ≤ 100; Pcs > 0; gm lines need Gross > 0 and Purity > 0; HSN must belong to the Product Type | Data integrity | `lifecycle.posted_state_problems` | `test_purchase_amendment_validation.py` |
| **Category, Subcategory and Section are required on every line** to post or amend (also through the API); the Subcategory must belong to the Category (its own, or one tied to no Category). A draft may be saved incomplete. A Category with no subcategories: the message points to Products > Master Data > Subcategory; nothing is created. **Exception:** on a line with tagged pieces, a missing Category/Subcategory (locked, so it can never be filled) and that line's Category/Subcategory match are not reported; Section is always required | Assigned 2026-12-08 (owner confirmation pending, see [DECISION_LOG.md](DECISION_LOG.md)); tagging already needs all three per piece | `lifecycle.line_classification_problems` (in `posted_state_problems`); `purchaseRules.lineClassificationProblems` | `test_purchase_line_classification.py` (17 tests: drafts, posting, several lines, direct API, a Category with no subcategories, Category/Subcategory mismatch, amendments, historical tagged lines); `purchaseRules.test.ts` |

## 5. Settlement and weight conversion

| Rule | Why | Where | Tests |
|---|---|---|---|
| The Txn Adjust Type decides what is settled in metal and what in money (mapping in [PURCHASE_MODULE.md §7](PURCHASE_MODULE.md#7-txn-adjust-types-settlement-mapping-and-worked-examples)) | Owner 2026-12-04 §11 | `pricing.SETTLEMENT`, `service._compute_settlement` | `test_purchase_settlement.py::test_settlement_by_adjust_type` |
| **Pure Wt** refuses posting when MC, Piece Value, Misc or Stone is non-zero | Nothing may be silently dropped | `lifecycle.settlement_problems` | `::test_pure_wt_refuses_other_charges` |
| **Pure Wt With Mc(Value)**: metal = Pure Wt; money = Piece Value + Other Charges. MC is never converted to weight or counted twice | Owner 2026-12-04 | `pricing.SETTLEMENT` | `::test_pure_wt_with_mc_value_keeps_charges_as_money` |
| **Charges As Wt**: each gm line's Other Charges ÷ **that line's own** Rate/Grm, rounded 3 dp half-up per line, then summed. Piece and legacy lines are refused. A line with charges needs Rate/Grm > 0. Tax stays money | Owner 2026-12-04 (example 400 ÷ 161 = 2.484 g); a Piece line has no rate to convert with | `service._compute_settlement`, `lifecycle.settlement_problems` | `::test_charges_as_weight_owner_example`, `::test_charges_as_weight_uses_each_lines_own_rate`, `::test_charges_as_weight_refuses_piece_lines_before_anything_is_created`, `::test_charges_as_weight_needs_a_positive_rate`, `::test_charges_as_weight_keeps_tax_separate_in_money` |
| **Bill Value / Bill Value With Tax**: no metal; money = Gross Value (+ tax for With Tax) | Owner 2026-12-04 | `pricing.SETTLEMENT` | `::test_settlement_by_adjust_type` |
| Hallmark Charge, H/M Tax, Current Rate and Bill Value By take **no part** in new purchases; non-zero values are refused. The rate is the line's Rate/Grm | Owner 2026-12-04 §A | `lifecycle.prepare_inputs` | `::test_hallmark_and_current_rate_are_refused`, `::test_all_four_hallmark_fields_take_no_part_in_new_purchases`, `::test_bill_value_section_takes_no_part` |

## 6. Tax, TCS, TDS and Round Off

| Rule | Why | Where | Tests |
|---|---|---|---|
| Tax is purchase-level only, applied once. Line tax is refused on new purchases | Owner 2026-12-04 §1 | `lifecycle.prepare_inputs`, `service._compute_settlement` | `test_purchase_settlement.py::test_line_level_tax_is_refused` |
| Tax Basis: **Whole Purchase** (Gross Value) or **Other Charges Only** (excludes metal and Piece Value) | Owner options A/B | `service._compute_settlement` (`pricing.TAX_BASIS_WHOLE` / `TAX_BASIS_CHARGES`) | `::test_tax_on_whole_purchase_igst`, `::test_tax_only_on_other_charges_excludes_metal_and_piece_value` |
| Tax Type IGST (one row) or CGST + SGST (two rows, each component rounded once) | GST rules | `pricing`, `service._compute_settlement` | `::test_cgst_plus_sgst_rounds_each_component_once`, `::test_tax_rows_must_match_the_tax_type` |
| Only tax rows with purpose `Purchase` are accepted; CGST rate must equal SGST rate. Checked on every save | Owner 2026-12-04 | `lifecycle.tax_selection_problems`; `purchaseRules.purchaseTaxOptions` / `matchingSgst` / `taxRowProblems` | `test_purchase_tax_master_and_tds.py` (first 5 tests) |
| An incomplete tax selection is allowed on a draft and blocks posting | Drafts may be incomplete | `lifecycle.tax_selection_problems(posting=True)` | `test_purchase_settlement.py::test_incomplete_tax_is_a_draft_only` |
| Bill Value refuses any tax; Bill Value With Tax requires a complete selection | Owner 2026-12-04 | `lifecycle.settlement_problems` | `::test_bill_value_does_not_carry_purchase_tax`, `::test_bill_value_with_tax_requires_tax_details` |
| TCS is entered and added to the monetary settlement | Original specification | `service._compute_settlement` | `test_money_rounding.py::test_tds_tcs_round_off_and_net_payable` |
| Round Off is allowed only with a monetary settlement | A metal-only settlement has nothing to round | `lifecycle.settlement_problems` | `test_purchase_settlement.py::test_round_off_needs_a_monetary_settlement` |
| TDS = Applicable × Slab / 100. It comes only out of money: 0 without a monetary settlement, never above it (equal → Net Payable 0.00). Net Payable = Monetary Settlement − TDS | Owner 2026-12-04 | `lifecycle.tds_problems`; `purchaseRules.tdsProblems` | `test_purchase_tax_master_and_tds.py::test_tds_*`, `::test_valid_monetary_tds_deduction` |
| The monetary settlement may not be negative | — | `lifecycle.posted_state_problems` | `test_purchase_amendment_validation.py::test_amendment_that_makes_the_payable_negative_is_rejected` |
| CALC-015: tax-inclusive purchase entry | — | — | **Pending owner decision** (all amounts are tax-exclusive today) |

## 7. Posting, amendment and cancellation

| Rule | Why | Where | Tests |
|---|---|---|---|
| Lifecycle draft → posted → cancelled. Cancelled is terminal for every operation | Posted purchases are accounting records | `lifecycle.ensure_can` (allow-list) | `test_purchase_terminal_state.py` |
| Drafts can be deleted (soft); posted purchases never | — | `service.delete_purchase` | `test_purchase_lifecycle.py::test_posted_purchase_is_never_deleted` |
| Amendment and cancellation need a reason of 5–500 characters (trimmed) and their own permissions (`purchase:amend`, `purchase:cancel`) | Accountability | `schemas.Reason` (5–500 characters after trimming) | `test_purchase_reason_validation.py`, `test_purchase_lifecycle.py::test_amend_requires_reason_and_a_change` |
| Every amendment is logged field by field (`purchase_change_logs`) with the reason | Audit | `lifecycle.reconcile`, `service.amend_purchase` | `test_purchase_lifecycle.py::test_amendment_is_field_audited_with_reason` |
| Amendments re-run all posting validations (R6) | A posted purchase must always be valid | `lifecycle.validate_for_posting` | `test_purchase_amendment_validation.py::test_posting_and_amendment_share_the_same_rules` |
| Lines are updated in place (stable ids), new lines appended, removed lines soft-deleted, and only if untagged | Tagged inventory points at line ids | `lifecycle.reconcile` | `test_purchase_lifecycle.py::test_amend_preserves_ids_and_tagged_links`, `::test_line_removal_is_soft_and_blocked_when_tagged` |
| Product Type is locked after posting. A tagged line's Category, Subcategory, Purity and Transaction Type are locked. Pcs/Gross cannot go below what is tagged. The Transaction Date stays in the receipt's financial year | Keep inventory and receipt numbering consistent | `lifecycle.HEADER_LOCKED`, `LINE_IDENTITY`, `reconcile` | `test_purchase_lifecycle.py` (identity/qty/gross/date tests) |
| Dealer, Invoice No and Section changes reach tagged pieces. Rate changes (Piece Rate / Rate/Grm) reach only `in_stock` pieces, with an audit entry per piece | Inventory shows the corrected values; sold or voided pieces must keep theirs | `lifecycle.propagate_to_inventory`, `_rerate_pieces`, `_rerate_weight_assets` (`RERATE_STATUSES`) | `test_purchase_lifecycle.py::test_dealer_and_invoice_amendment_reach_tagged_items`, `test_gm_purchase_rate.py`, `test_tagging_hardening.py::test_rate_amendment_*` |
| Cancellation is refused if a tagged piece is not `in_stock`; otherwise every tagged piece becomes `reversed` | Stock that has left cannot be un-purchased | `service.cancel_purchase` | `test_purchase_lifecycle.py::test_cancel_reverses_tagged_inventory`, `::test_cancel_blocked_when_stock_not_in_hand` |
| Writes that check quantities take row locks in the order purchase → branch → dealer | Prevent races and deadlocks | `app/common/locking.lock_row`, services | `test_purchase_concurrency.py`, `test_duplicate_invoice.py` race tests |

## 8. Dealer credit and debit

| Rule | Why | Where | Tests |
|---|---|---|---|
| + Credit = the shop owes the dealer; − Debit = the dealer owes the shop. Value and metal are separate balances | Owner 2026-12-04 | `dealers/ledger.py`; `purchaseRules.crDr` | `test_dealer_ledger.py`; `purchaseRules.test.ts` |
| Balance = opening (master) + Σ append-only ledger entries; posting never writes to the master | Owner Option B 2026-12-04: never overwrite or double-count imported balances | `ledger.balance` | `::test_ledger_reconstructs_the_balance_from_opening_plus_entries` |
| Only posted **Credit** purchases under the settlement rules add (Net Payable, Settlement Pure Wt). Cash and Carry adds nothing | Owner 2026-12-04 §C | `ledger.outstanding_for` | `::test_credit_purchase_adds_value_and_metal_to_the_opening_balance`, `::test_cash_and_carry_leaves_no_outstanding_balance`, `::test_adjust_type_decides_metal_value_or_both` |
| Cancellation appends reversals; an amendment appends reversal + replacement; a dealer change moves the balance | Append-only audit trail | `ledger.sync_purchase` | `::test_cancellation_appends_a_reversal`, `::test_amendment_appends_reversal_and_replacement`, `::test_amendment_to_another_dealer_moves_the_balance`, `::test_switching_between_credit_and_cash_and_carry` |
| TDS never changes Settlement Pure Wt or ledger metal | TDS is money only | `ledger.outstanding_for` | `test_purchase_tax_master_and_tds.py::test_tds_never_changes_settlement_pure_weight_or_ledger_metal` |
| Historical purchases never enter the ledger | Their balances arrive with the imported opening balance | `ledger.outstanding_for` (`calc_version != 2`) | `test_dealer_ledger.py::test_historical_purchases_never_enter_the_ledger` |

## 9. Inventory and tagging

| Rule | Why | Where | Tests |
|---|---|---|---|
| Tagging works per posted Receipt No. Each physical piece becomes one asset (pcs = 1) with a unique, auto-generated Tag Number linked to its purchase line | Every piece is traceable to its purchase | `modules/inventory/tagging.py` | `test_tagging.py`, `test_piece_tagging.py` |
| Tag Number = `[subcategory tag_prefix, or subcategory short_code, or the first 4 letters of the category](upper case, letters/digits only; `ITM` if none)-[purity label, `PC` for Piece assets, `NA` if none]-[asset id, 6 digits]`, e.g. `SILV-925-000042`. Unique by database constraint; voided tags are never reused | Unique physical labels | `inventory/service.build_tag_number` | `test_inventory.py::test_tag_number_unique` |
| Tagged Qty ≤ purchased Pcs; quantity is checked first | No phantom stock | `tagging._tag_items` (under the purchase lock) | `test_tagging.py::test_cannot_over_tag`, `test_piece_tagging.py::test_partial_tagging_and_over_tagging` |
| **GM-012**: tagged gross weight ≤ purchased Gross Wt, zero tolerance (compared at 3 stored decimals) | Owner decision: block overweight tagging | `tagging.check_weight_available` | `test_gm_weight_limit.py` |
| Piece lines are tagged by quantity only (no weight or purity); gm and legacy lines by weight | The line's Transaction Type decides | `tagging._tag_piece_line`, `_tag_items` | `test_piece_tagging.py::test_mixed_receipt_tags_each_line_by_its_own_type` |
| **INV-015**: a gm asset stores its line's Rate/Grm as its Purchase Rate | Owner decision | `tagging._tag_items`; `lifecycle._rerate_weight_assets` | `test_gm_purchase_rate.py` |
| Every tagging request needs an `Idempotency-Key`. A retry returns the original result; the same key with a different request is refused (`idempotency_conflict`) | A lost response must never tag twice | `tagging.tag_items`, table `inventory_tag_requests` | `test_tagging_hardening.py` |
| Tagged inventory is read-only. Wrong pieces are **voided** (reason ≥ 5 characters, only from `in_stock`), which releases the quantity/weight for re-tagging | Inventory is derived from purchases | `inventory/service.reject_update`, `delete_product` | `test_inventory.py::test_tagged_item_is_read_only`, `::test_void_requires_reason`, `test_gm_weight_limit.py::test_voided_asset_releases_its_weight` |
| Non-Tag Entry: a manually entered item without a receipt; it may not claim a Receipt No. Mandatory references, gross > 0, subcategory belongs to category | Items not bought through a purchase | `inventory/service.validate_non_tag_entry` | `test_non_tag_entry_validation.py`, `test_inventory.py::test_direct_entry_cannot_claim_a_receipt` |
| Asset statuses: `in_stock`, `reversed` (purchase cancelled), `voided` | — | `inventory/models.py` | `test_purchase_lifecycle.py`, `test_inventory.py` |
| **When Sales is built** it must: move a sold piece out of `in_stock` in the same transaction as the sale; keep its own copy of the sale value and the cost used; never add its sold status to `RERATE_STATUSES` | Otherwise a later purchase amendment would rewrite a sold piece's rate | `lifecycle.RERATE_STATUSES`; [history doc §11.16](history/ARCHITECTURE_PLAN_AND_PHASES.md) | `test_tagging_hardening.py::test_rate_amendment_never_rewrites_a_sold_piece` (simulated) — **Future scope** |
| INV-012 | — | — | **Pending owner decision** (see [DECISION_LOG.md](DECISION_LOG.md)) |

## 10. Metal rates and purity

| Rule | Why | Where | Tests |
|---|---|---|---|
| The Admin enters **one** rate per day: 99.9 silver per gram. Every other active purity = base × purity / 100, half-up to 2 dp; 99.9 = the base itself | Owner decision (commit `db1c67f`); per-purity manual entry was withdrawn | `modules/metal_rates/service.derive_rate` | `test_daily_base_rate.py` (19 tests) |
| Correcting a past date changes only that date; history is never altered | Rates are historical facts | `metal_rates/service.py` | `::test_updating_todays_rate_never_alters_history`, `::test_correcting_a_past_date_changes_only_that_date` |
| Setting rates needs `metal_rate:manage`; an active 99.9 purity must exist | — | `metal_rates/router.py` | `::test_only_rate_managers_can_set_or_preview`, `::test_saving_requires_an_active_99_9_purity` |
| The purchase line's Rate/Grm is entered on the line; it is **not** read from the daily rate | Owner 2026-12-04 §A | `PurchaseFormPage.tsx`, `service._compute_item` | `test_purchase_settlement.py::test_bill_value_section_takes_no_part` |

## 11. Permissions and validation

| Rule | Why | Where | Tests |
|---|---|---|---|
| 32 permission codes. Admin holds `*`. Employees start with none and get permissions per user | Shop owner controls access | `backend/app/rbac/permissions.py`, `backend/app/auth/deps.py` | `test_permission_errors.py`, `test_purchase_lifecycle.py::test_posted_is_locked_for_regular_employee` |
| The server checks every request; the UI only hides controls | The UI is not a security boundary | `require_permission` (`backend/app/auth/deps.py`) on every router | `test_permission_errors.py` |
| Refusals use one envelope `{code, message, details}`; all problems are reported together | Consistent client handling | `app/core/exceptions.py` | `test_permission_errors.py`, `test_purchase_amendment_validation.py::test_all_problems_are_reported_together` |
| Foreign-key ids must exist and not be deleted (field-specific 422) | No dangling references | `app/common/references.py` | `test_reference_validation.py` |
| A refused save changes nothing | Atomic writes | services (single transaction) | `test_duplicate_invoice.py::test_rejected_save_writes_nothing`, `test_purchase_amendment_validation.py::test_invalid_amendment_of_a_tagged_purchase_changes_nothing` |

## 12. Historical behaviour

| Rule | Why | Where | Tests |
|---|---|---|---|
| `calc_version NULL` purchases keep their original calculation (Bill Value By, hallmark, line tax, half-even weights), also when amended | Never change a recorded purchase | `service._recompute`, `_compute_header_legacy`; `lifecycle.prepare_inputs` (frozen inputs) | `test_purchase_settlement.py::test_historical_purchase_keeps_its_original_calculation_on_amendment` |
| A historical **draft** must be saved (which applies the settlement rules) before it can post | Drafts were never final | `lifecycle.validate_for_posting` | `::test_historical_draft_must_be_saved_under_the_rules_before_posting` |
| Historical rows are never migrated, recalculated or deleted. Migrations only add columns | Owner instruction | `alembic/versions/c7e2f4a9b1d5_*` | `alembic check` (see [DATABASE_AND_MIGRATIONS.md](DATABASE_AND_MIGRATIONS.md)) |
