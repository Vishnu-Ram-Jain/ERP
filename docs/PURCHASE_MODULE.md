# Purchase Module (Dealer → Purchase)

Current behaviour of the purchase module, verified against the code on `feature/purchase-settlement-manual-qa` (`d949667`).
Every number in the worked examples was produced by the backend functions themselves
(`service._compute_item` / `service._compute_settlement`).

**Status:** Implemented and covered by automated tests. **The owner's manual testing of the settlement rules is Pending**
(checklist in §12).

**Wording (Phase 3, 2026-12-09):** screens and messages call the Receipt No the **Purchase ID** (and the earlier number
"Earlier Purchase ID"). This document keeps "Receipt No" because the column (`receipt_no`) and the API are unchanged.

## 1. Where things are

| Concern | Backend | Frontend |
|---|---|---|
| API | `backend/app/modules/purchases/router.py` | `frontend/src/features/purchases/api.ts` |
| Request/response shapes, input normalisation | `schemas.py` (`PurchaseBase`, `PurchaseItemBase`, `PurchaseDetail`, `DealerCrDr`) | `api.ts` types |
| Line and header calculations | `service.py`: `_compute_item`, `_compute_piece_item`, `_compute_settlement`, `_compute_header_legacy` | `PurchaseFormPage.tsx` `calcItem`; `purchaseRules.ts` `settle` |
| Pricing selectors, settlement mapping, tax constants, weight rounding | `pricing.py` | `purchaseRules.ts` |
| Lifecycle, field rules, validations, change log | `lifecycle.py` | `purchaseRules.ts` (`settlementProblems`, `tdsProblems`, `taxRowProblems`) |
| Dealer ledger | `backend/app/modules/dealers/ledger.py` | Dealer CR/DR card in `PurchaseFormPage.tsx` |
| Pages | — | `PurchaseListPage.tsx` (`/dealers-purchase`), `PurchaseFormPage.tsx` (`/dealers-purchase/add`, `/dealers-purchase/:id/edit`), `PurchaseHistoryDrawer.tsx`, `cancelPurchase.tsx` |
| Migration | `backend/alembic/versions/c7e2f4a9b1d5_purchase_settlement_dealer_ledger.py` | — |

Endpoints (all under `/api/purchases`):

| Method and path | Permission | Purpose |
|---|---|---|
| `GET ""` | `purchase:read` | List with page totals. Filters: `f_receipt_no`, `f_invoice_no`, `f_dealer`, `f_status` |
| `GET /{id}` · `GET /{id}/history` | `purchase:read` | Detail (recomputed figures, Dealer CR/DR, tax lines) · change log |
| `GET /dealer/{dealer_id}/balance` | `purchase:read` | Dealer's current position (opening + ledger), for a new purchase |
| `POST ""` | `purchase:create` | Create a **draft** (no Receipt No) |
| `PUT /{id}` | `purchase:update` | Edit a draft |
| `POST /{id}/post` | `purchase:post` | Draft → posted: validate, issue Receipt No, write the ledger entry |
| `PUT /{id}/amend` | `purchase:amend` | Amend a posted purchase (needs `reason`, 5–500 characters after trimming) |
| `POST /{id}/cancel` | `purchase:cancel` | Cancel a posted purchase (needs `reason`) |
| `DELETE /{id}` | `purchase:delete` | Soft-delete a **draft** only |
| `POST/GET /{id}/image` | update/amend · read | Bill image upload/download (API only; the form has no upload control today) |

## 2. Two calculations: settlement rules vs historical

| | Settlement rules | Historical |
|---|---|---|
| Marker | `purchases.calc_version = 2` | `calc_version IS NULL` |
| Which purchases | Every purchase created or saved as a draft since 2026-12-04 | Purchases posted before the migration `c7e2f4a9b1d5` |
| Line tax | None (refused) | Kept as recorded |
| Bill Value / Charges section (Bill Value By, Hallmark, H/M Tax, Current Rate) | Not used. Hallmark, H/M Tax and Current Rate must be 0 | Kept and frozen as recorded |
| Tax | Purchase-level (Tax Basis + Tax Type + rows) | Original: Tax Details rate on the Bill Value, or the sum of line taxes |
| Weight rounding | 3 dp ROUND_HALF_UP | 3 dp ROUND_HALF_EVEN (original) |
| Metal value | Stored (rounded) Pure Wt × Rate/Grm | Unrounded pure weight × Rate/Grm, inside the line Sub Total |
| Dealer ledger | Credit purchases post entries | Never |
| On amendment | Recomputed with the settlement rules | Recomputed with its **original** calculation |
| Form | Settlement strip, purchase-level Tax | Info banner "Historical purchase", read-only Bill Value / Charges card, read-only line tax columns |

A **historical draft** (`calc_version NULL`, status draft) switches to the settlement rules the next time it is saved.
Posting it unsaved is refused with "it was saved before the current purchase rules. Open it, review the figures and save it,
then post." (`lifecycle.validate_for_posting`). The form shows a historical draft under the current rules
(`legacy = calc_version == null && status !== "draft"`).

## 3. Form layout (PurchaseFormPage)

1. **Purchase Header**: Receipt No (read-only, after posting) · Dealer\* · Dealer Short Code (read-only) · Product Type\*
   (locked after posting) · Received Type\* (Direct Purchase / Wornout / Approval / Job Work) · Purchase Invoice No\* ·
   Txn Type (switch: Metal / Value) · Txn Adjust Type · Business Model\* (Cash and Carry / Credit) · Cr.Days\* · Credit Date\*
   · Transaction Date\*.
2. **Received Metal Details** (line grid, §4). Below it the **Summary** strip (Pieces, Tagged when posted, G.Wt, N.Wt,
   Pure Wt) and, for settlement-rule purchases, the **Settlement** strip (§6). A warning box lists the reasons the purchase
   cannot be posted yet (frontend mirror; the server decides).
3. **Bill Value / Charges (historical)**: shown read-only, only for historical purchases.
4. **Tax / Payment**: Tax Basis ("Tax on Whole Purchase" / "Tax Only on Other Charges") · Tax Type (IGST / CGST + SGST) ·
   Tax Details (IGST row or CGST row) · Tax Details (SGST) · Tax (component amounts) · Tax Base · Monetary Settlement ·
   Round Off (0 or more, deducted; §8) · TCS Collected · Payment Mode (disabled for Credit: "Not applicable for Credit") ·
   Remark · **Payments** (Cash and Carry only, see below).
5. **TDS Details**: TDS Applicable Amt (entered by the user; nothing pre-fills it) · Slab in % · TDS Amount · Net Payable.
6. **Dealer CR/DR Details**: Opening Value/Metal · Previous Value/Metal · Curr. Txn Value/Metal · Added to Balance / Added
   Metal · Bal Value / Bal Metal (see [DEALER_LEDGER_AND_ACCOUNTING.md §6](DEALER_LEDGER_AND_ACCOUNTING.md#6-dealer-crdr-details-on-the-purchase-form)).
7. **Reason for amendment** (amend mode only) and the buttons: Save Draft · Save & Post (`purchase:post`) · Save Amendment ·
   Cancel Purchase (`purchase:cancel`). A successful Save Amendment returns to the Purchase List, which keeps its filters,
   sort, page, page size and columns (ERP-DEV-013).

**Receipt No (ERP-DEV-006, owner 2026-12-09).** Issued at posting: `Y` + financial year + dealer code + counter, e.g.
`Y2627AMA0001` (`instance/numbers.py`; another branch or instance: [INSTANCES_AND_BRANCHES](INSTANCES_AND_BRANCHES.md) §2):

| Part | Rule | Example |
|---|---|---|
| `Y` | Fixed prefix | `Y` |
| Financial year | April–March of the **Transaction Date**: 2026-04-01 … 2027-03-31 → `2627`; 2026-03-31 → `2526` | `2627` |
| Dealer code | First three **letters** A–Z of the dealer's Short Code, upper case (digits, spaces and symbols skipped), padded with `X`; `XXX` without letters | `Amar` → `AMA`, `x-y 1` → `XYX`, `Ra` → `RAX`, `123` → `XXX` |
| Counter | One running counter per branch and financial year (not per dealer), kept in `number_series`; 4 digits, widening to 5 after 9999 (never truncated) | `0001` |

Cancelled purchases keep their numbers, which are never reused. The number never changes after posting (a later dealer
change on amendment does not renumber). Concurrent posts are serialised by the branch row and the series row, and the unique index on
`receipt_no` is the last guard. Numbers issued in the earlier format (`M2627RMO0001`) were renumbered by migration
`f6d2b8e4a7c1` (see [DATABASE_AND_MIGRATIONS.md](DATABASE_AND_MIGRATIONS.md)); the earlier number is kept in
`original_receipt_no`, shown on the form as "Earlier Receipt No" and in the list ("was …", plus an optional column), and is
still found by the list search, the Receipt No filter, the Inventory Receipt No filter and Receipt Tagging.

**Txn Type and Txn Adjust Type.** Txn Type **Value** offers *Bill Value* and *Bill Value With Tax*. Txn Type **Metal** offers
*Pure Wt*, *Pure Wt With Mc(Value)*, *Pure Wt With Charges As Wt*, *Bill Value*, *Bill Value With Tax*. These are the exact
stored strings (`pricing.ADJUST_TYPES_BY_TXN_TYPE`). The Business Model does not change the options.

**Withdrawn types** (`pricing.LEGACY_ADJUST_TYPES`): `Direct Receipt In Value` (Value), `Pure Wt With Mc&Tax` and
`Pure Wt Mc Add.ch & Tax` (Metal). The owner referred to the last two as "Pure Wt with MC and Tax" and "Pure Wt with MC
Additional TX". They are never offered for a new choice. A purchase that already holds one keeps it (shown as
"… (no longer offered)"), but under the settlement rules it cannot be **posted** with it, because it has no settlement mapping.

**Cash and Carry** (`schemas.PurchaseBase._cash_and_carry_has_no_credit`, `purchaseRules.creditFields`): Cr.Days and Credit
Date are disabled. On every save (create, draft edit, amendment) the server stores Cr.Days = 0 and Credit Date = Transaction
Date, whatever was sent. If the user switches back to Credit, the form restores the values typed earlier.

**Credit Days ↔ Credit Date** (ERP-DEV-065, 2026-12-12; `lifecycle.validate_credit_terms`, `purchaseRules.creditDateFor` /
`creditDaysFor`): on a Credit purchase Credit Date = Transaction Date + Cr.Days (calendar days). Cr.Days is a whole number
≥ 0; Credit Date is never before the Transaction Date; typing either fills the other; changing the Transaction Date keeps
the days and moves the Credit Date. The server refuses terms that disagree (field error on `cr_days` or `credit_date`) on
create, draft edit and amendment; a saved purchase whose terms already disagree is accepted unchanged until one of the
three fields is edited. Saved purchases are never recalculated.

**Auto Sale Wastage at tagging** (ERP-DEV-066, `inventory/charges.default_sale_wastage`): for Product Type Silver Articles
with a % purchase wastage > 0, a new piece's Sale Wastage defaults to max(0, 100 − purity − purchase wastage) % (e.g. purity
70, wastage 10 % → 20 %), editable; otherwise 0. Existing pieces are unchanged.

**Split payments for Cash and Carry** (2026-12-08; table `purchase_payments`; `lifecycle.reconcile_payments`,
`lifecycle.payment_problems`, `purchaseRules.paymentProblems`). For Cash and Carry the single Payment Mode dropdown is
replaced by a **Payments** section: rows of Payment Mode (Cash, Bank Transfer, UPI, Cheque; a mode already used is not
offered again), Amount (2 decimals) and an optional Reference (UTR / UPI ref / cheque no, ≤ 60 characters), with Add Payment
and Remove Payment. Below it: Net Payable, Total Paid, Remaining (or **Overpaid**, in red) and the derived Payment Mode.

- Choosing a mode fills an **empty** amount with what the other rows leave unpaid; the user may edit it. An entered amount is
  never changed automatically, also when Net Payable changes (the balance is recalculated instead).
- **Posting and amending** need every amount > 0 and the total equal to Net Payable (after TDS) exactly:
  "Payments total 5000.00 but Net Payable is 15000.00: 10000.00 still to be paid" / "… 500.00 overpaid".
  "Payment 2 (UPI): amount must be greater than 0". Net Payable 0.00 needs no row: "No payments are needed: Net Payable is
  0.00. Remove the payment rows". The server enforces it in `posted_state_problems`; the form refuses Save & Post and Save
  Amendment and keeps every input. A **draft** may be saved incomplete. A row with an amount but no mode blocks every save.
- `purchases.payment_mode` of a Cash and Carry purchase is **derived**: its one mode, "Split" for two or more, or blank. A
  value sent by a client is ignored. The Purchase List shows it in an optional **Payment Mode** column.
- **API:** `payments: [{mode, amount, reference}]` on create, draft edit and amendment. Omitted = keep the stored rows; `[]` =
  remove them. Rows are matched by mode: updated in place, added (next `line_no`), or soft-deleted; never recreated. The
  detail returns `payments`, `payments_total`, `payment_balance`, `payment_status` (`not_applicable`, `not_required`,
  `complete`, `incomplete`, `overpaid`) and `recorded_payment_mode`.
- **Credit** (ERP-DEV-007/008, owner 2026-12-09): no Payment Mode and no payments. "Credit" is not a Payment Mode option any
  more; the field is disabled and saved blank on every save, post and amendment, whatever a client sends (`lifecycle.
  prepare_payment_inputs`, `service.post_purchase`). An older Credit purchase that recorded a mode shows it read-only until
  it is amended, which clears it (logged as "Payment Mode" in the history). Switching a purchase with
  payments to Credit asks for confirmation in the form and then sends `payments: []`; without it the server refuses
  ("remove the payments … before switching to Credit"). Switching to Cash and Carry starts with one empty payment row.
- **Recorded before split payments**: a Cash and Carry purchase posted with a single Payment Mode and no payment rows keeps it
  (`recorded_payment_mode`). The form shows a notice; on amendment a valid recorded mode is pre-filled for the full Net
  Payable, to be checked; a recorded "Credit" or blank must be entered again. Nothing is migrated.
- **Amendments** log every payment change with the reason: `Payment (UPI)` 10000.00 → 9000.00 (`update`), added
  (`add_payment`, e.g. "Bank Transfer 700.00 (ref NEFT 9921)"), removed (`remove_payment`), reference changes, and the
  derived Payment Mode.
- **Cancellation** keeps the payment rows. **No dealer ledger effect**: Cash and Carry still posts no entry.
- **Silver given, while silver settlement counts as two sales** (GST, owner 2026-12-26): a **Silver given to the dealer** section
  above the payments. `Net Payable = max(0, invoice total − Metal Invoice total)`, invoice total = Gross Value + Tax + TCS −
  Round Off − TDS for every Txn Adjust Type (`pricing.invoice_total`, `silver.set_net_payable`; mirror `invoiceTotal`,
  `netAfterSilver`). So without silver the **whole** invoice is paid in money. `silver: [{gross_wt, purity_pct}]` is sent to
  post and amend (amend: omitted = keep, `[]` = take off); `POST /purchases/silver-preview` shows the Metal Invoice first.
  `silver_hsn` (7106 or 7112) is its code; omitted = the saved code, else 7106.
  A draft does not store it. Its value is grams × the ERP's 99.9 rate of the purchase date, kept by later corrections.
  The dealer and Business Model cannot change while silver is on the purchase. Rules: [GST_MODULE.md §6.2](GST_MODULE.md).

## 4. Received Metal Details (lines)

Each line has a **Transaction Type**:

| Type | Enabled inputs | Disabled (greyed) |
|---|---|---|
| **gm** (default for new rows) | Gross Wt\*, Net Wt, Purity%\*, Misc Cost, Calc Type, Wastage, Wst Type, Touch%, MC Value, MC Units, Rate/Grm | Piece Rate, PR Units (fixed "Piece"), Tot P.Rate |
| **Piece** | Pcs\*, Piece Rate (PR Units fixed "Piece") | every weight, purity, wastage, touch, MC, Misc and Rate/Grm input |
| **Legacy** (`NULL`, only on lines saved before Transaction Type existed) | the original combined inputs, including PR Units Piece/gm | — (choose Piece or gm to convert the line) |

Always available: Category\*, Subcategory\* (must belong to the Category),
Section\*, Pcs\*, Remark. Wastage/Wst Type are disabled when Calc Type = "Touch in %". Touch% is disabled when Calc Type = "Wastage".
After a piece is tagged from a line, its Category, Subcategory and Transaction Type are locked (Purity can be corrected, §9.1), Pcs cannot go below
the tagged quantity, and Gross Wt cannot go below the tagged gross weight. **There is no Stone Cost input**: the column holds
historical values only.

**Category, Subcategory and Section are required** (`lifecycle.line_classification_problems`,
`purchaseRules.lineClassificationProblems`). A draft may be saved without them, but Save & Post and Save Amendment are refused
until every line has all three, with a Subcategory that belongs to its Category: the form lists each problem ("Row 2:
Subcategory is required") and outlines the empty cells; the server refuses the same ("Line 2: Subcategory is required"),
also on a direct API call. Changing the Category clears a Subcategory that does not belong to it. When a Category has no
subcategories, the Subcategory cell says "None set up" and the message points to **Products > Master Data > Subcategory**;
nothing is created automatically. **Exception for historical tagged lines:** a line's Category and Subcategory are locked once
pieces are tagged, so a tagged line posted before this rule without one can never be completed. That missing, unchanged,
locked field (and the Category/Subcategory match of such a line) is not reported, so the purchase can still be amended. Section
is never locked and is always required; new and untagged lines get no exception.

The server refuses conflicting inputs on every save (`pricing.line_pricing_problems`). A Piece row may not carry any weight
input or a PR Units other than per piece. A gm row may not carry a Piece Rate.

### 4.1 Line formulas (`service._compute_item`)

gm and legacy lines:

| Figure | Formula |
|---|---|
| Net | Net Wt, or Gross Wt when Net Wt is blank or 0 |
| Tot Wst | Wst Type `%`: Net × Wastage / 100 · `/gm`: Net × Wastage · `/pcs`: Pcs × Wastage · `flat`: Wastage |
| Fineness | Touch% when Calc Type is "Touch in %" or "Both" **and** Touch% > 0; otherwise Purity% |
| **Pure Wt** | Net × Fineness / 100 + (Tot Wst when Calc Type is "Wastage" or "Both"). Stored at 3 dp: ROUND_HALF_UP (settlement) / HALF_EVEN (historical) |
| MC Amt, MC/Grm | MC Units `gm`: MC/Grm = MC Value; MC Amt = MC Value × Net. MC Units `flat`: MC Amt = MC Value; MC/Grm = MC Value / Net |
| Tot P.Rate | gm line: 0. Legacy line: Piece Rate × Pcs (PR Units Piece) or Piece Rate × Net (PR Units gm) |
| **Metal Value (MV)** | settlement: money(stored Pure Wt × Rate/Grm) |
| **Sub Total** | settlement: MV + MC Amt + Tot P.Rate + Misc + Stone · historical: money(unrounded Pure × Rate/Grm + MC Amt + Tot P.Rate + Misc + Stone) |
| Line tax | settlement: none · historical: money(Sub Total × line tax rate / 100); Total + Tax = Sub Total + Tax |

Piece lines (`_compute_piece_item`): **Tot P.Rate = Piece Value = money(Piece Rate × Pcs)**; Sub Total = Tot P.Rate (+ Stone
Cost on historical lines). Weight figures are 0.

All money is rounded to the paisa (ROUND_HALF_UP) where it is produced (`app/common/money.py`).

**Example: gm line.** Gross 10.000, Net blank, Purity 92.5, Calc Type "Touch in %" with Touch 0 (so Purity is used), MC Value
20 with MC Units gm, Misc 50, Rate/Grm 161. Net 10.000 → Pure Wt 9.250 → MV 9.250 × 161 = **1489.25**; MC Amt 20 × 10 =
**200.00**; Sub Total 1489.25 + 200.00 + 50.00 = **1739.25**.

**Example: rounding.** Gross 4.5, Purity 92.5, Rate/Grm 161 → 4.1625 → stored **4.163** (half-up) → MV 4.163 × 161 =
**670.24** (the unrounded weight would give 670.16).

**Example: wastage.** Net 10, Purity 92.5, Calc Type Both, Touch 93, Wastage 2 % → Tot Wst 0.200; Pure Wt = 10 × 93 % + 0.200
= **9.500**; at 160/g MV = **1520.00**.

**Example: Piece line.** Pcs 4, Piece Rate 250 → Piece Value **1000.00**.

### 4.2 Rate/Grm (ERP-DEV-009/010, owner 2026-12-09)

- In the grid, **Rate/Grm sits right after Pcs**.
- To **post or amend**, every gm line needs Rate/Grm **> 0** ("Line N: Rate/Grm is required on a weight line (enter a
  value greater than 0)"), and **all gm lines must have the same Rate/Grm** ("All weight lines must have the same Rate/Grm
  (line 1 161.00, line 3 162.00): enter one Rate/Grm for the purchase, or record lines at another rate in a separate
  purchase"). Piece lines have no Rate/Grm. A draft may be saved incomplete. A negative rate is refused on every save.
- Checked by `lifecycle.rate_per_gram_problems` (inside `posted_state_problems`, settlement-rule purchases only); mirrored by
  `purchaseRules.ratePerGramProblems`, which also outlines the offending cells in red. Historical purchases are not checked.
- The Purchase List shows the purchase's **Metal Rate** right after Product Type: the shared Rate/Grm
  (`models.Purchase.metal_rate`); a historical purchase shows its Current Rate; "—" when there is none (Piece lines only,
  or lines saved without a rate before this rule).

## 5. Settlement (header) formulas (`service._compute_settlement`)

| Summary field | Stored in | Formula |
|---|---|---|
| Pure Wt | `pure_wt` | round_weight(Σ line Pure Wt) |
| Metal Value | `metal_value` | Σ line MV (all gm lines share one Rate/Grm, ERP-DEV-010; the value is never averaged) |
| MC Value | `mc_amt` | Σ MC Amt |
| Piece Value | `tot_piece_rate` | Σ Tot P.Rate. **Not a charge** |
| Misc Cost | `misc_cost` | Σ Misc |
| Stone Cost (historical) | `stone_cost` | Σ Stone (0 on new purchases; the form shows it only when it is not 0) |
| Other Charges | `other_charges` | MC Value + Misc Cost + Stone Cost |
| Gross Value | `gross_value` | Metal Value + Piece Value + Other Charges |
| Charges as Wt | `charges_wt` (+ per line) | Only for *Pure Wt With Charges As Wt*: Σ over gm lines of round_weight(line Other Charges / line Rate/Grm) |
| Settlement Pure Wt | `settle_pure_wt`, `curr_txn_metal` | By Txn Adjust Type (§7) |
| Total Cost (Value) | `total_cost_value` | By Txn Adjust Type: the **monetary part of the settlement** (§7) |
| Tax Base | `tax_base` | Whole Purchase: Gross Value · Other Charges Only: Other Charges · no basis: 0 |
| Tax | `tax_amount` | Only when the tax selection is complete: Σ over components money(Tax Base × rate / 100). CGST + SGST = two components, each rounded separately |
| TCS | `tcs_collected` | Entered |
| Round Off | `round_off` | Entered as 0 or more; allowed only with a monetary settlement (§8) |
| Monetary Settlement | `total_with_tax` | Total Cost + Tax + TCS **−** Round Off |
| TDS | `tds_amount` | money(TDS Applicable Amt × Slab % / 100) |
| Net Payable | `pay_amount`, `curr_txn_value` | Monetary Settlement − TDS |

"Has a monetary settlement" (`pricing.has_monetary_settlement`) means Total Cost + Tax + TCS ≠ 0. It decides whether Round
Off and TDS are allowed.

## 6. Tax Details

- **Basis**: `Whole Purchase` (taxes Metal Value + Piece Value + Other Charges) or `Other Charges Only` (taxes MC + Misc
  (+ Stone); excludes metal and Piece Value).
- **Type**: `IGST` → one IGST row in `tax_detail_id`. `CGST + SGST` → CGST row in `tax_detail_id`, SGST row in
  `tax_detail_sgst_id`.
- **Rules** (`lifecycle.tax_selection_problems`, checked on every save, including draft edits and amendments):
  - each row must be the right component for the type (IGST, or CGST and SGST);
  - each row's `purpose` must be exactly `Purchase`;
  - an SGST row is allowed only with CGST + SGST;
  - the CGST and SGST rates must be numerically equal;
  - a Tax Details row without a Tax Type is refused;
  - at posting, a started selection must be complete (basis, type and rows), or cleared.
- **Form**: the dropdowns list only `Purchase` rows of the right component. The SGST list shows only rows at the chosen CGST
  rate. Choosing CGST pre-selects the matching SGST when exactly one exists (`purchaseRules.matchingSgst`). A saved draft
  holding an invalid row shows it marked "(not a Purchase tax)" or "(does not match)" so it can be replaced.
- **Seeded Purchase rows**: `IGST - 3 (Purchase)`, `CGST - 1.5 (Purchase)`, `SGST - 1.5 (Purchase)` (`backend/app/seed.py`).
  The tax master is read, never changed, by the purchase module.
- **Dates** (GST Phase 1A): a chosen row must be switched on and apply on the **Supplier Invoice Date** (optional; the
  Transaction Date when empty). The supplier's date cannot be in the future.
- **The purchase's own GST** (`gst_snapshot.py`): posting saves the rates, the parts, the source and the supplier's GSTIN,
  State and type. Amending without touching the tax uses these, even when the row is later switched off or its rate changes.
  "Take the dealer's present GSTIN…" (`refresh_supplier`) or another dealer updates the supplier details. The first
  figures stay in the Change History.
- **Posted before Phase 1A**: "GST split not available". Its amendment clears the tax and must choose it again
  (`tax_selected`); a historical purchase confirms the shown tax instead. Nothing is filled in or inferred.
- **Incomplete dealer**: "Credit pending" is shown and the purchase is saved.
- **HSN**: shown, not chosen: the code of the category (`lifecycle.follow_category_codes`; owner 2026-12-27). A posted line keeps its code until its category changes.
- Tax is calculated **once**, at purchase level. Tax is never converted to weight. Under *Charges As Wt* it stays money.
- **Reverse charge** (GST Phase 1B, off by default in Settings → GST): the purchase is ticked by the user, its tax is not owed to
  the dealer, and posting it issues a **Self-Invoice**.
- **Silver settled as two sales** (GST Phase 1B): the types that settle grams use Tax Basis *Whole Purchase*, because the dealer's
  invoice covers the whole supply ([GST_MODULE.md §6.2](GST_MODULE.md)).
- *Bill Value* may not carry any tax. *Bill Value With Tax* requires a complete selection. The other types may carry tax
  (it becomes money to settle).

## 7. Txn Adjust Types: settlement mapping and worked examples

`pricing.SETTLEMENT` gives (metal, money) per type:

| Txn Adjust Type | Settlement Pure Wt (metal) | Total Cost (money) | Extra posting rules |
|---|---|---|---|
| **Pure Wt** | Pure Wt | 0 | Refused if MC Value, Piece Value, Misc or Stone is non-zero (nothing is silently dropped) |
| **Pure Wt With Mc(Value)** | Pure Wt | Piece Value + Other Charges | — |
| **Pure Wt With Charges As Wt** | Pure Wt + Charges as Wt | 0 | Refused if any line is not gm (Piece and legacy lines). Every gm line needs Rate/Grm > 0 anyway (§4.2) |
| **Bill Value** | 0 | Gross Value | Refused if any tax is selected |
| **Bill Value With Tax** | 0 | Gross Value | Tax Details required |
| *(blank)* | — | — | Allowed on drafts; posting refused ("Txn Adjust Type is required to post") |
| withdrawn types | — | — | Readable; posting refused under the settlement rules |

The examples below use **line G** (gm line from §4.1: Pure 9.250, MV 1489.25, MC 200.00, Misc 50.00, Rate/Grm 161) and
**line P** (Piece line: 4 × 250 = 1000.00). No TCS or TDS unless stated.

### 7.1 Pure Wt
Line G without MC or Misc (Gross 10, Purity 92.5, Rate 161): Settlement Pure Wt **9.250 g**, Total Cost **0.00**, Net
Payable **0.00**. Metal Value 1489.25 is shown for information only.
With line G as given (MC 200, Misc 50), posting is **refused**: "Pure Wt settles metal only, but this purchase has non-metal
values that would not be settled (MC Value 200.00, Misc Cost 50.00). Choose Pure Wt With Mc(Value) (paid in money) or Pure Wt
With Charges As Wt (charges converted to weight)". With a Piece line, the message names Piece Value and does not suggest
Charges As Wt.

### 7.2 Pure Wt With Mc(Value)
Lines G + P, Tax Basis "Other Charges Only", IGST 3 %:
Pure 9.250 · Metal Value 1489.25 · MC 200.00 · Piece Value 1000.00 · Misc 50.00 · Other Charges 250.00 · Gross Value 2739.25
→ Settlement Pure Wt **9.250 g** · Total Cost = 1000.00 + 250.00 = **1250.00** · Tax Base 250.00 · Tax **7.50** · Monetary
Settlement **1257.50** · Net Payable **1257.50**. The MC is paid in money and never converted to weight. Piece Value is
settled in money but kept apart from the charges.

### 7.3 Pure Wt With Charges As Wt
Line G alone: charges 250.00 / 161 = 1.55279… → **1.553 g**. Settlement Pure Wt 9.250 + 1.553 = **10.803 g**. Total Cost
**0.00**.
The owner's example: charges 400 / Rate 161 = 2.48447… → **2.484 g**.
Each gm line converts at the purchase's one Rate/Grm (§4.2). The per-line results are rounded (3 dp half-up) and then summed. If tax is
selected, it stays money (e.g. "Other Charges Only" IGST 3 % on 250.00 → Tax 7.50, Net Payable 7.50) and is not converted.
Adding line P is refused: "Pure Wt With Charges As Wt cannot include Piece lines (line 2) …".

### 7.4 Bill Value
Lines G + P, Round Off 0.25 (deducted): Settlement Pure Wt **0**, Total Cost = Gross Value **2739.25**, Monetary Settlement
**2739.00**, Net Payable **2739.00**. Selecting any tax is refused ("Bill Value does not carry purchase tax: choose Bill Value
With Tax, or clear Tax Details").

### 7.5 Bill Value With Tax
Lines G + P, Tax Basis "Whole Purchase", CGST 1.5 % + SGST 1.5 %, Round Off 0.43 (deducted), TDS Applicable 2739.25 at 0.1 %:
Total Cost **2739.25** · Tax Base 2739.25 · CGST 41.09 + SGST 41.09 = Tax **82.18** · Monetary Settlement 2739.25 + 82.18 −
0.43 = **2821.00** · TDS money(2739.25 × 0.1 %) = **2.74** · Net Payable **2818.26**. Without complete Tax Details, posting is
refused.

## 8. TDS and Round Off

- `Available Monetary Settlement = Total Cost + Tax + TCS − Round Off`; `TDS = TDS Applicable Amt × Slab / 100`;
  `Net Payable = Available Monetary Settlement − TDS` (owner decisions 2026-12-04 and, for the Round Off sign, 2026-12-09).
- TDS is never taken from metal. It must be 0 when there is no monetary settlement. It may equal the settlement (Net Payable
  0.00), but posting is refused when it is greater (`lifecycle.tds_problems`).
- Round Off must be 0 unless there is a monetary settlement. The form disables the input in that case and sends 0.
- **Round Off is entered as 0 or more and deducted (ERP-DEV-005, owner 2026-12-09).** Example: Total Cost 15,000.43, Round
  Off 0.43 → Monetary Settlement **15,000.00**. A negative value is refused ("Round Off cannot be negative (…): it is deducted from
  …"), except the value the purchase already holds: before this rule Round Off was added, and migration `e5c1a7d3f9b2`
  flipped the stored sign of every settlement-rule purchase so that no total changed; a purchase whose Round Off had
  increased its total therefore holds a negative value, which is kept while unchanged. The Round Off may not make the
  settlement negative. Read-only purchases show the field disabled. Historical purchases keep adding Round Off (their
  original calculation).

## 9. Lifecycle and validation

```mermaid
stateDiagram-v2
    [*] --> draft: POST /purchases (purchase:create)
    draft --> draft: PUT /purchases/{id} (purchase:update)
    draft --> deleted: DELETE (purchase:delete, soft)
    draft --> posted: POST /{id}/post (purchase:post) — Receipt No issued, ledger entry if Credit
    posted --> posted: PUT /{id}/amend (purchase:amend + reason) — change log, ledger reversal + replacement
    posted --> cancelled: POST /{id}/cancel (purchase:cancel + reason) — tagged pieces reversed, ledger reversed
    cancelled --> [*]
```

**Purchase Return guards** (ERP-DEV-085): while an active return holds goods of a posted purchase, the amendment cannot
change its dealer or Business Model and the lines involved accept only a remark change; the purchase cannot be cancelled
until those returns are (`purchase_returns.service.guard_purchase_amendment` / `guard_purchase_cancel`).

**On every save** (create, draft edit, amendment), in this order (`service.create_purchase` / `update_draft` /
`amend_purchase`):
1. Status check (`lifecycle.ensure_can`; allow-list per action).
2. `lifecycle.prepare_inputs`. Settlement rules: Hallmark Charge, H/M Tax %, Current Rate must be 0; no line tax; Stone Cost
   must be 0. Historical: the original inputs are frozen.
3. Master references exist and are not deleted (`validate_master_references`). Subcategory belongs to Category
   (`validate_classification`).
4. `lifecycle.reconcile`: lines are matched by id (updated in place; new lines appended with the next `line_no`; omitted
   lines soft-deleted). Posted-purchase field rules apply (below).
5. `validate_pricing` (line pricing problems; Txn Adjust Type offered for the Txn Type; a withdrawn type only if it was
   already held). `validate_tax_selection`.
6. Recompute all figures (`_recompute`). Then PUR-029: the Dealer + Invoice No pair must be unique among this dealer's draft
   and posted purchases (trimmed, case-insensitive), checked under the dealer-row lock (409 `duplicate_invoice`).

**Posting** (`posted_state_problems` + `settlement_problems` + tax rules), also re-checked on every amendment (R6):
- Dealer, Product Type, Purchase Invoice No, Transaction Date and Credit Date are required, plus at least one line.
- Per line: Pcs > 0; Piece → Piece Rate > 0; gm/legacy → Gross Wt > 0 and Purity > 0; Net ≤ Gross; Purity ≤ 100;
  supported Calc Type / Wst Type / MC Units / PR Units; the Category must have an HSN code; Category, Subcategory (belonging
  to the Category) and Section required, except a missing locked field of a tagged line (§4).
- Rate/Grm (§4.2): every gm line > 0 and one Rate/Grm for all gm lines.
- Txn Adjust Type rules (§7), tax completeness (§6), Round Off and TDS (§8). The monetary settlement may not be negative.

**Posted purchase: field rules** (`lifecycle.HEADER_LOCKED`, `LINE_IDENTITY`, `reconcile`):

| Field | Rule |
|---|---|
| Receipt No, Branch, Status, line ids | Never editable |
| Product Type | Never editable after posting |
| Line Category, Subcategory, Transaction Type | Locked once any piece is tagged from the line |
| Line Purity of a tagged line | A **purity correction** (owner 2026-12-12, §9.1): the purchase figures stay at the billed purity; the pieces still in stock take the new purity |
| Line Pcs / Gross Wt | Not below the tagged quantity / tagged gross weight |
| Remove a line | Only if nothing is tagged from it (soft delete) |
| Transaction Date | Must stay in the Receipt No's financial year |
| Dealer, Invoice No, Section, Piece Rate (Piece lines), Rate/Grm (gm lines) | Propagated to tagged pieces that still hold the old value / are still `in_stock` (`propagate_to_inventory`, `_rerate_pieces`, `_rerate_weight_assets`). A piece whose Piece Rate was edited to another value keeps it; the form warns before saving an amendment that changes the Piece Rate of a Piece line with tagged pieces (ERP-DEV-033 3d) |
| Everything else | Amendable with a reason; figures recomputed; changes logged field by field (`purchase_change_logs`, including `recompute` rows for derived totals) |

**Cancellation** (`service.cancel_purchase`): only posted purchases. It is refused if any tagged piece is no longer `in_stock`.
Every tagged piece moves `in_stock → reversed`. The purchase becomes `cancelled` (terminal), is excluded from list totals,
and its open ledger entries are reversed.

**Settled purchases (ERP-DEV-034)**: while a Dealer Transaction settles part of a purchase, the purchase cannot be cancelled,
cannot change dealer or Business Model, and cannot be amended to leave less outstanding (Net Payable or Settlement Pure Wt)
than is already settled; increases are allowed. Edit or cancel the settlement first
([DEALER_LEDGER_AND_ACCOUNTING.md §7](DEALER_LEDGER_AND_ACCOUNTING.md#7-dealer-transactions-settling-balances-erp-dev-034)).

### 9.1 Purity correction on a tagged line (owner decision 2026-12-12)

The purity of a posted line can be changed in an amendment even after pieces are tagged from it, including when some
are sold. It is an **inventory-only correction**:

- the purchase keeps calculating from the purity the dealer billed, stored on the line as `billed_purity` (first
  correction: the old purity; NULL = the same as Purity; correcting back to the billed purity clears it). Pure Wt, Sub
  Total, settlement, Purchase Value and the dealer balance do not move, also on later amendments
  (`service._compute_item`: fineness = Touch% when used, else `billed_purity` if set, else Purity%);
- every piece of the line still `in_stock` takes the new Purity row and Pure Wt = Net Wt × new purity / 100 (3 dp, as in
  tagging), with one audit entry `purchase_purity_amend` per piece (its Change History); sold, voided and reversed
  pieces keep theirs; **Tag Numbers never change** (a piece tagged `-925-` keeps it after a correction to 80);
- pieces tagged later use the corrected purity;
- the new purity must exist in the Purity master of the purchase's Product Type (else 422, nothing saved);
- the change log shows `Purity` old → new and `Billed Purity (used for the purchase figures)`, with the reason.

On an untagged line a Purity change is an ordinary change: the line is recalculated from it.

**Example.** Line 10 g, Purity 92.5, Calc Type Wastage (no touch), Rate/Grm 100: Pure Wt 9.250, metal 925.00. Pieces of
4 g and 3 g tagged. Amend Purity → 80: the purchase still shows Pure Wt 9.250 and the same totals and dealer balance;
the line shows Purity 80, Billed Purity 92.5; the 4 g piece goes 3.700 → 3.200 g pure, the 3 g piece 2.775 → 2.400 g
(a sold 3 g piece would keep 2.775). A later amendment of Gross/Net to 12 g still calculates at 92.5 → Pure Wt 11.100.

Code: `lifecycle._purity_change`, `validate_purity_corrections`, `_correct_purity`; frontend
`purchaseRules.calculationPurity` / `isPurityCorrection` (form shows "Billed 92.5" under the Purity cell). Migration
`a4c8e2f6b9d1`. Tests: `test_purchase_purity_correction.py`, `test_purchase_purity_migration.py`,
`purchaseRules.test.ts`.

## 10. Dealer ledger effect (summary)

When a purchase under the settlement rules is posted with Business Model **Credit**, one ledger entry is appended:
`value = Net Payable`, `metal = Settlement Pure Wt`. Cash and Carry appends nothing (exception: silver given under two sales). Amendments append a reversal and a
replacement only when the outstanding figures or the dealer change. Cancellation appends reversals. Historical purchases never
post entries. Full details and examples: [DEALER_LEDGER_AND_ACCOUNTING.md](DEALER_LEDGER_AND_ACCOUNTING.md).
A Purchase Return debits the dealer against the purchase its goods came from, never more than the purchase still has
open ([PURCHASE_RETURN_MODULE.md](PURCHASE_RETURN_MODULE.md)).

### 10.1 A price changed after the purchase (GST Phase 2)

Amend the purchase to the new price, then add the dealer's credit or debit note on the purchase page ("Dealer's note for the changed
price"). The amendment changes balance and cost; the note is only its GST document and is refused when it is for more GST than the
amendments changed. While a note is linked the purchase is not cancelled and keeps its dealer. [GST_MODULE.md §7.3](GST_MODULE.md).

## 11. Tests

| Area | Backend (`backend/tests/`) | Frontend (`frontend/tests/`) |
|---|---|---|
| Settlement mapping, tax basis/type, line-tax refusal, Pure Wt / Charges As Wt rules, hallmark fields, Bill Value section, Round Off, Summary separation, weight rounding, metal value from the rounded weight, historical compatibility | `test_purchase_settlement.py` (32 tests) | `purchaseRules.test.ts` |
| Purchase-purpose tax rows, CGST = SGST, TDS limits | `test_purchase_tax_master_and_tds.py` (10) | `purchaseRules.test.ts` |
| Dealer ledger | `test_dealer_ledger.py` (14) | `purchaseRules.test.ts` (Cr/Dr display) |
| Cash and Carry (credit period, payments required), Credit saves a blank Payment Mode, withdrawn adjust types | `test_purchase_header_rules.py` | `purchaseRules.test.ts` |
| Cash and Carry silver under two sales (Net Payable, excess, stock, amendments, cancellation, same-time saves, rollback, setting off) | `test_gst_cash_carry_silver.py` (23) | `purchaseRules.test.ts` |
| Rate/Grm required and shared by every gm line; Metal Rate in the list | `test_purchase_rate_per_gram.py` (7) | `purchaseRules.test.ts` |
| Receipt No format, shared counter, FY boundaries, old numbers searchable; renumbering migration | `test_receipt_numbers.py` (10), `test_receipt_migration.py` (1) | — |
| Purchase List filters (AND, dates, wildcards), totals over all filtered rows, page sizes, reading every page | `test_list_filters_and_paging.py` | `listState.test.ts`, `xlsxExport.test.ts` |
| Cash and Carry split payments (drafts, posting, amounts, modes, Net Payable 0, TDS, Credit switch, reconciliation by mode, amendments and history, recorded single mode, cancellation) | `test_purchase_payments.py` (24) | `purchaseRules.test.ts` |
| Transaction Type (Piece/gm/legacy) | `test_purchase_transaction_type.py` (22) | — |
| Required line Category / Subcategory / Section, historical tagged-line exception | `test_purchase_line_classification.py` (17) | `purchaseRules.test.ts` |
| Lifecycle, amendment field rules, terminal state, reasons, R6 | `test_purchase_lifecycle.py`, `test_purchase_amendment_validation.py`, `test_purchase_terminal_state.py`, `test_purchase_reason_validation.py` | — |
| Concurrency | `test_purchase_concurrency.py`, `test_inventory_void_concurrency.py` | — |
| Duplicate invoice (PUR-029) | `test_duplicate_invoice.py` | `failedDialog.test.ts`, `failedDialogContent.test.tsx` |
| Money rounding | `test_money_rounding.py` | `money.test.ts` |
| Basic CRUD, references, QA regressions | `test_purchases.py`, `test_reference_validation.py`, `test_qa_regressions.py` | — |

## 12. Manual testing checklist

Run it on your own development database, or on a **copy** of it. A fresh database has no dealers or purchases. First
create a dealer (Dealer → Dealer Details → Add) and, for the CR/DR checks, give it an opening Credit/Debit value or metal.

| # | Scenario | Expected |
|---|---|---|
| 1 | New purchase, gm line: Gross 4.5, Purity 92.5, Rate/Grm 161 | Pure Wt 4.163, Sub Total 670.24 |
| 2 | gm + Piece lines, Pure Wt With Mc(Value) | Piece Value shown separately from MC Value, Misc Cost and Other Charges; Total Cost = Piece Value + Other Charges |
| 3 | Pure Wt with MC or Misc | Warning names them and suggests MC(Value) or Charges As Wt; Save & Post refused |
| 4 | Pure Wt with a Piece line | Warning names Piece Value and does not suggest Charges As Wt |
| 5 | Charges As Wt | A Piece line is refused; Chg Wt column = Other Charges ÷ that line's Rate/Grm (e.g. 400 ÷ 161 = 2.484) |
| 6 | Bill Value / Bill Value With Tax | Total Cost = Gross Value; With Tax requires Tax Details; Bill Value refuses any tax |
| 7 | Tax | Only Purchase rows listed; CGST 1.5 pre-selects SGST 1.5; Whole Purchase vs Other Charges Only changes Tax Base (metal and Piece Value excluded) |
| 8 | TDS | Equal to the Monetary Settlement → posts with Net Payable 0.00; above it → warning and posting refused; any TDS on Pure Wt / Charges As Wt with no money → refused |
| 9 | Cash and Carry | Cr.Days / Credit Date disabled; the Payment Mode dropdown is replaced by the Payments section; Save Draft works without payments, Save & Post and Save Amendment are refused while the payments do not equal Net Payable; after posting, the dealer's Bal Value/Metal does not change |
| 10 | Credit: post → amend → cancel | Each step moves Bal Value / Bal Metal; changing the dealer on an amendment moves the balance between dealers; cancel returns it to the previous balance |
| 11 | Hallmark / Current Rate | Not editable on new purchases; the API refuses non-zero values |
| 12 | Duplicate invoice for the same dealer | Failed dialog "<invoice> - Invoice Already Generated. Try Another"; a different dealer accepts it |
| 13 | Historical purchase (owner's database only) | Original Summary and the read-only Bill Value card; no ledger effect |
| 14 | Historical draft (owner's database only) | Saving it applies the current rules; posting before saving is refused |
| 15 | Required line fields | Headers show "Category \*", "Subcategory \*", "Section \*"; Save Draft works with empty cells; Save & Post / Save Amendment are refused, the warning lists "Row N: … is required" and the empty cells are outlined in red; changing the Category clears a Subcategory of another Category; a Category with no subcategories shows "None set up" and points to Products > Master Data > Subcategory |
| 17 | Round Off (ERP-DEV-005) | Total Cost 15000.43, Round Off 0.43 → Monetary Settlement 15000.00; −0.43 is refused; on a posted purchase opened read-only the field is disabled |
| 18 | Credit Payment Mode (ERP-DEV-007/008) | Business Model Credit → Payment Mode disabled "Not applicable for Credit"; no "Credit" option for Cash and Carry payments; after posting the list shows no Payment Mode |
| 19 | Rate/Grm (ERP-DEV-009/010) | Rate/Grm is right after Pcs; a gm line with Rate/Grm 0 → Save & Post refused (cell outlined red); two gm lines at 161 and 162 → refused ("All weight lines must have the same Rate/Grm …"); the list's Metal Rate column (after Product Type) shows 161.00 |
| 20 | Receipt No (ERP-DEV-006) | Posting gives `Y` + FY + 3 letters of the Short Code + 4 digits, continuing the shop-wide counter; searching an earlier `M…` number still finds the renumbered purchase |
| 21 | Purchase List (ERP-DEV-012/013/015) | Filters panel: From/To date, Receipt No, Dealer Name, Short Code, Contact, Product Type, Invoice No, Status; Search applies (AND), Reset clears; From after To is refused; page sizes 50–2000; open a purchase and come back → filters, sort, page, size and hidden columns kept; Save Amendment returns to the same list; Download Page / Download All give `.xlsx` files with only the visible columns |
| 16 | Split payments (Cash and Carry, Net Payable 15000.00) | Add Payment, choose Cash → amount 15000.00; change it to 5000 → Remaining 10000.00; Add Payment: Cash is not offered, choose UPI → 10000.00, Payment Mode "Split"; UPI 10500 → "Overpaid 500.00" in red and Save & Post refused, Save Draft works; correct it and post → the list shows "Split"; amend the amounts → the Change History lists "Payment (Cash)" and "Payment (UPI)"; switching to Credit asks for confirmation ("Keep Cash and Carry" changes nothing) |

## 13. Known edge cases and limitations

- **Historical draft holding Stone Cost**: saving it under the settlement rules is refused ("Stone Cost is no longer used"),
  and there is no input to clear it. The owner's database had 0 such rows when this was implemented.
- **Pure Wt with only tax or TCS**: allowed. Tax/TCS then becomes the monetary settlement (Round Off and TDS become allowed).
- **Withdrawn Txn Adjust Type on a settlement-rule purchase**: it can be kept and edited as a draft, but cannot be posted.
- **Opening balance fields** on the dealer master stay editable through the Dealer form (`dealer:update`), and the
  reconstructed balance uses them directly. There is no separate opening-balance workflow (see the ledger doc).
- **The bill image** can be uploaded only through the API; the form has no control for it.
- **CALC-015** (tax-inclusive purchase entry) is still an open owner decision. Today all amounts are entered tax-exclusive.
- **Inventory weights** (tagging) still use Decimal's default half-even rounding. The 3 dp half-up rule applies only to
  purchase figures under the settlement rules.
- The frontend recalculates figures for display. If the server rejects or adjusts anything, the saved purchase (server
  figures) is the truth.
