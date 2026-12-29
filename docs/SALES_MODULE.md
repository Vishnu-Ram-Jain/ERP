# Sales module (Stages 3–5: Sales core, Sold Items, Pending Payments, dealer sale settlement)

Owner approval: 2026-12-11 (Sales design, Stage 3 decisions 1–10, "Metal + Sale MC only" for decision 6).
Branch: `feature/sales-core` (built on Stage 2, `feature/inventory-cost-sale-price`). Migration `e3b9d5a7c2f4`.

The code is the source of truth: backend `backend/app/modules/sales/` (`pricing.py`, `service.py`, `cancel.py`,
`invoice.py`, `router.py`), `backend/app/modules/customers/ledger.py`, `backend/app/modules/print_settings/`;
frontend `frontend/src/features/sales/` (`saleRules.ts` mirrors `pricing.py`).

## 1. What a bill is

One row in `sales` per bill, one `sale_items` row per piece sold (one active line per piece: partial unique index
`uq_sale_items_active_product`), `old_silver_items` for the exchange, `sale_events` (sale, cancel; collection and
delivery are reserved for Stage 4), `sale_payments` (payments and refunds by mode).

* **Bill No** = `S` + FY (`2627` for Apr 2026–Mar 2027) + `-` + a shop-wide 5-digit counter per FY, never reused.
* **Party**: a customer or a dealer. Name, code, mobile, address and state are copied onto the bill.
* **B2B**: the buyer's GSTIN is required and format-checked (`app/common/gstin.py`); it is pre-filled from the
  customer's GSTIN (new optional field on the customer).
* **Seller** name, address and GSTIN are copied from the print settings onto the bill when it is saved
  (decision 3). A bill saved before the print settings are filled in keeps blank seller details.
* **Tax** (decision 2): intra-state = the Tax Master's active **CGST** and **SGST** rows with purpose "Sale";
  inter-state = the active **IGST** row with purpose "Sale_Others". Exactly one active row of each is required,
  otherwise the bill is refused. The rows and rates are copied onto the bill.
* **HSN**: the code of the piece's category (owner 2026-12-27, replaces decision 10). A piece whose category has none cannot be sold.
* A saved bill changes only through a **bill edit** (§5.1: take items off, add in-stock items, change a line's Sale MC or
  Sale Value, the employee, the discount, Due Date, Remark) or a cancellation (§5). The party never changes (cancel and
  rebill).
* **Coupons** (ERP-DEV-094): a bill with a coupon is saved through `POST /api/coupons/bills`, which calls the same `create`
  and stores the coupon as line discounts ([COUPON_MODULE](COUPON_MODULE.md) §5). Bills without one are unaffected.
* Everything is written in one transaction under the locks purchases → branch → party, with an
  **Idempotency-Key** (same key + same body = the same bill, `Idempotent-Replayed: true`; same key + another body
  = 409 `idempotency_conflict`).

## 2. Pricing a line (decision 6)

Money 2 dp, weights 3 dp, ROUND_HALF_UP, rounded where each figure is produced.

* **Fixed**: the piece's Sale Rate (weight piece) or Sale Piece Price (Piece line) > 0 is the whole Sale Value.
* **Calculated** (weight piece with Sale Rate 0), from the bill's **Silver Rate** (99.9, default = the bill
  date's rate, never an older day's; editable):
  * **purity points** (ERP-DEV-068, 2026-12-12) = purity + purchase wastage (if %) + Sale Wastage (if %); no cap at 100
  * line rate = round2(Silver Rate × purity points / 100)
  * wastage g = 0 (`%`: already in the points, never weight too) | Net × value (`/gm`) | value (`/pcs`), 3 dp
  * metal = round2((Net + wastage g) × line rate)
  * Sale MC = round2(Sale MC × Net) (`/gm`) | Sale MC (`/pcs`) | round2(metal × % / 100) (`%`)
  * **Sale Value = metal + Sale MC**. H/M charge, stone cost and Purchase MC are not part of it.
* A Piece-line piece without a Sale Piece Price, or a weight piece with no purity or Net Wt 0 and Sale Rate 0,
  cannot be priced and is refused.

* Each calculated line stores the `silver_rate` and `pricing_purity` it was priced at; the invoice prints the
  purchase purity. Lines saved before 2026-12-12 keep their figures (snapshot NULL).
* **Edited Sale MC / Sale Value** (owner 2026-12-24, D2–D4; `pricing.reprice`, mirror `saleRules.repriceLine`): anyone
  who can create (or edit) the bill may change a line's Sale MC or Sale Value (`SaleLineIn.sale_mc` / `sale_value`, one
  of the two), for that sale only. Calculated: the metal value stays; a new Sale MC (its MC type, ≥ 0) gives Sale Value =
  metal + MC by the formula above; a new Sale Value (≥ metal) gives MC = Sale Value − metal exactly, the Sale MC worked
  back: MC (`/pcs`), round2(MC / Net) (`/gm`), round2(MC × 100 / metal) (`%`). Fixed: the Sale Value only (> 0), no
  metal/MC breakdown. The line saves the edited `sale_mc`, `mc_value`, `sale_value`; the asset never changes. Below the
  Purchase Value is allowed; the warning is shown only with `sale:view_cost`. Refused on Product Order and Repair bills.
  Discounts (% again on the new value, ₹ as entered), coupon shares and the scheme waiver (its MC part is the revised
  MC) follow the edited value. The original and edited figures are kept in the sale event (`details.price_edits`) and
  the audit entry. Example (design piece): Sale MC 20 /gm → MC 120.00, Sale Value 1,198.12; Sale Value 1,200 → MC
  121.88, Sale MC 20.31 /gm (20.31 × 6 = 121.86, but the stored MC 121.88 and Sale Value 1,200.00 are what the invoice,
  coupons, scheme waiver, reports and cancellation use). In Sale Edit a line sent back with its saved Sale MC or Sale
  Value is no change (`edit._as_saved`), so the rounded Sale MC never re-prices it.

**Worked example** (design, wastage as weight): Net 6.000 g, purity 92.5, Sale Wastage 0.3 /pcs, Sale MC 15 /gm,
Silver Rate 185: line rate 171.13; wastage 0.300 g; metal 6.300 × 171.13 = 1,078.12; MC 90.00; **Sale Value 1,168.12**.

**Purity points** (owner's example): Silver Articles purity 70, purchase wastage 10 %, Sale Wastage 20 %, Net 10 g,
Silver Rate 156.50: points 100; Rate/g 156.50; metal 1,565.00. A 5 % Sale Wastage on a 92.5 piece at 185 (no
purchase wastage) gives 97.5 points, Rate/g 180.38, metal 1,803.80 on 10 g. A /gm Sale Wastage 0.05 on a purity-80
piece with purchase wastage 10 %: points 90, Rate/g 135.00 at 150, wastage 0.500 g, metal 10.5 × 135 = 1,417.50.

## 3. Discounts, GST, exchange (one discount mode per bill)

* **Per line**: every line has % or ₹ (0 allowed); the amount ≤ the line's Sale Value.
* **Bill %**: bill discount = round2(Subtotal × % / 100).
* **Shared over the lines** (ERP-DEV-074, 2026-12-12): a Bill % or Final Amount discount is allocated by Sale Value:
  share = round2(D × value / Σ values); the paisa difference goes to the largest line (first of equal ones); never
  negative or above the line's value; 0-value lines get nothing. Stored in `discount_amount` with `discount_type 'bill'`;
  line value = Sale Value − share; Σ line values = Taxable; markup per line net of its share; bill markup = Σ line
  markups. Example: 2 % of 1,168.12 + 500.00 = 33.36 → 23.36 and 10.00. Recomputed on every edit.
* **Final Amount** F (GST-inclusive): GST is worked back from F, so the bill ends exactly at F, with no round off:
  CGST = round2(F × c / (100 + c + s)), SGST likewise, IGST = round2(F × i / (100 + i)); Taxable = F − GST;
  discount = Subtotal − Taxable. F may not exceed the undiscounted bill total (no surcharge).
* GST otherwise: each component = round2(Taxable × rate / 100). Bill Total = Taxable + GST.
* **Old silver exchange**: net = gross − less; pure = round3(net × purity / 100); Rate/g default =
  round2(Silver Rate × purity / 100), editable; value = round2(net × Rate/g).
* Net Payable = max(Bill Total − Exchange, 0). An exchange worth more than the bill is the **exchange excess**.
  The user chooses (owner 2026-12-12): **credited** to the party's account (a ledger credit, the default) or
  **paid out now** by Cash, UPI or Bank Transfer (the amount is the whole excess; recorded as a `sale_payments`
  row of kind `payout`; no ledger credit). The exchange rows have no Item Type (removed 2026-12-12).

Worked examples (Subtotal 1,668.12 = the line above + a fixed 500.00 piece; exchange 10 g − 0.5 g at 80 % = 9.500 g
× 148.00 = 1,406.00; CGST + SGST 1.5 % each):

| Discount | Discount | Taxable | CGST = SGST | Bill Total | Net Payable |
|---|---|---|---|---|---|
| Bill 2 % | 33.36 | 1,634.76 | 24.52 | 1,683.80 | 277.80 |
| Final Amount 1,650 | 66.18 | 1,601.94 | 24.03 | 1,650.00 | 244.00 |
| Line 5 % on the first line | 58.41 | 1,609.71 | 24.15 | 1,658.01 | 252.01 |

## 4. Payments, balances and ledgers

* Modes: Cash, UPI, Debit Card, Credit Card, Bank Transfer, Cheque (each at most once per bill, reference
  optional) and, on customer bills only, **Customer Balance** (up to the customer's available credit).
* Paid + credit used ≤ Net Payable; the rest is **due** (`payment_status` paid / partly_paid / unpaid).
* **Due Date** (owner 2026-12-12): required when an amount is due; default the bill date + 30 days, editable,
  never before the bill date; empty when nothing is due. Shown on the bill, the Sales list and the invoice;
  Stage 4 uses it for overdue bills.
* **Customer financials** (customer list and profile, calculated live, owner 2026-12-12): No of Sales = active
  bills; Sales Value = Σ their Bill Totals; Last Purchase = the latest active bill date; Txn Value = money
  received − refunded − paid out + paid back (Customer Balance is not money); Credit Value / Debit Value = the
  customer-ledger balance when it is in the customer's / the shop's favour; Last Visit stays empty (no Visits
  module). They follow every sale and cancellation.
* **Customer ledger** (`customer_ledger_entries`, append-only; + Cr = the shop owes the customer, − Dr = the
  customer owes): sale due (−), exchange excess (+), customer balance used (−), cancellation reversal, money kept
  as credit (+). Balance = Σ entries. Shown on the customer profile (Balance History).
* **Dealer bills** post to the existing dealer ledger (`source_type = 'sale'`, money only, metal 0): the due
  amount as a Debit (the dealer owes the shop), an exchange excess as a Credit. Dealer Transactions do not
  settle sale entries yet (Stage 5).
* Purchase Value (Stage 2) is copied per line; **markup** = line value after discount − Purchase Value − GST in cost
  (0 before GST Phase 2; saved with the line)
  (Not Available when the cost is unknown); the bill's markup only when every line's cost is known
  (decision 7). Cost and markup are sent only to `sale:view_cost` holders and never appear on the invoice.

## 5. Cancellation (even after delivery)

`POST /sales/{id}/cancel` (`sale:cancel`, Idempotency-Key, reason 5–255):

* Delivered items must be confirmed back in the shop; old silver taken in must be confirmed returned; an
  exchange excess that was paid out must be confirmed paid back (`payout_returned`), recorded as a
  `sale_payments` row of kind `paid_back` in the same mode.
* Money paid (real modes) is **all refunded** (rows by mode adding up exactly to it) or **all kept as credit**
  (customer ledger, or dealer ledger for a dealer) (decision 8).
* Refused when: already cancelled; the old silver has been processed; a piece is no longer `sold`; the
  customer credit this bill created has since been spent; its invoice is being sent on WhatsApp at that moment
  (409, until Meta answers; ERP-DEV-097, WHATSAPP_MODULE §10).
* Warned (never refused) when a WhatsApp invoice of the bill is Not confirmed: WhatsApp may already have accepted
  it, so the customer may have received it (ERP-DEV-097).
* Effects: each piece goes `sold → in_stock` unchanged (same Tag Number, Purchase Value, every field; audited
  "returned_to_stock"); the lines stay on the bill, inactive, so the piece can be sold again; the bill's ledger
  entries are reversed; the exchange rows are marked cancelled; the bill keeps its number, marked CANCELLED.
* A sold piece is frozen: it cannot be edited, voided, re-rated or have its purchase cancelled.

## 5.1 Bill edit (owner decision 2026-12-12)

Owner 2026-12-24 (D4): an edit may also change a line's Sale MC or Sale Value (`SaleEditDraft.reprice`, and on added
lines), as in §2, from the line's own saved metal value and MC type; not on a Product Order or Repair bill or a line
taken back in an exchange. A scheme-funded bill reapplies its use as below: the waiver is worked out again with the
revised MC, and the scheme never pays more than before (a higher bill is paid in money or left due).

`POST /sales/{id}/edit-preview` (nothing saved) and `POST /sales/{id}/edit` (`sale:edit`, held by Admin;
Idempotency-Key; reason 5–255). Code `sales/edit.py`.

* **What can change**: take one or more items off (the bill keeps at least one); **add in-stock items** at today's rate
  (ERP-DEV-070) and **change the employee** (ERP-DEV-067), both 2026-12-12; edit a line's Sale MC or Sale Value (above;
  2026-12-24); re-set the bill discount
  (a line-discount bill stays line: each remaining line keeps its discount; otherwise none / bill % / Final
  Amount; a Final Amount is entered again for what remains), the Due Date and the Remark. A Product Order bill takes no
  other products and a Repair bill no items or discount. Never: changing the customer or dealer, the Silver Rate or the
  metal value of lines already on the bill, the GST rates, the exchange details, the Bill Date or the Bill No. This limited edit supersedes the earlier cancel-and-re-enter-only rule (owner
  2026-12-12); any other correction is still cancel and re-enter.
* **Recalculation** from the bill's own copies: the remaining lines keep their saved Sale Values; the bill's
  saved Silver Rate, GST rates and exchange are used; a bill % is applied to the new Subtotal; `pricing.totals`
  gives the new figures. Bill No unchanged.
* **Money**: Customer Balance used comes back first (its entry is re-posted smaller; a `refund` row with mode
  Customer Balance records it), then money: money paid above the new Net Payable is **refunded** (rows by mode,
  adding up exactly, none above what was paid in that mode) or **kept as credit** (`edit_credit`, Cr). A **new**
  exchange excess is kept as credit or paid out (Cash / UPI / Bank Transfer); an excess the bill already had
  keeps its settlement (credit grows; a cash payout pays the extra in the same mode). An excess paid out in cash
  can never shrink (refused).
* **Ledger**: when the bill's figures change, every open entry it posted (balance due, credit used, exchange
  credit) is reversed (`edit_reversal`) and the new figures are posted; money kept as credit stays. A remark-
  or due-date-only edit posts nothing.
* **Items taken off** go `sold → in_stock` unchanged (audited "returned_to_stock", "by bill edit"); a delivered
  item must be confirmed back in the shop (`items_returned`). The line stays on the bill, inactive ("Removed").
* **Refused** when: the bill is cancelled; every item would be taken off; a piece is no longer sold on this
  bill; nothing changes; the credit this bill created has been spent (as for cancellation).
* **Records**: history event `edit` with the reason, the items taken off and the old and new totals; audit
  `edit`; the reprinted invoice shows only the remaining items and **"Revised on <date>"**. If the bill is cancelled
  later, its cancelled invoice prints the same items (those on the bill when it was cancelled, as its totals count
  them), never the ones an edit took off (`invoice._printed_items`, fixed 2026-12-25).
* **GST (decided 2026-12-25, not built)**: a bill stays editable within its month; a change after the month ends will
  issue a credit note, a debit note or a new invoice (GST Phase 1B, [GST_MODULE.md](GST_MODULE.md)).

**Worked example** (the design bill: 6 g piece 1,168.12 + coin 500.00, 2 % discount, exchange 1,406.00,
UPI 200 paid; before: Bill Total 1,683.80, Net Payable 277.80, due 77.80). Take the coin off:

| | Value |
|---|---|
| Subtotal | 1,168.12 |
| 2 % discount | 23.36 |
| Taxable | 1,144.76 |
| CGST / SGST 1.5 % | 17.17 each |
| Bill Total | 1,179.10 |
| Less exchange | 1,406.00 |
| Net Payable | 0.00 |
| Exchange excess | 226.90 (new: credit or pay out) |
| UPI 200 paid | refunded, or kept as credit |

Customer balance: −77.80 before; after, +226.90 (refund the 200) or +426.90 (keep it as credit). Tests:
`test_sales_edit.py`; `saleRules.test.ts` (`editMoneySplit`, `editRefundProblems`).

## 6. Printing (decisions 3, 4, 5, 9)

* `GET /sales/{id}/invoice`: the customer-safe invoice (no cost field exists in it) + the current print settings.
* Amounts and seller details come from the bill's own copies; layout, columns and sections from the current
  settings. A cancelled bill prints with a CANCELLED mark; an edited bill prints its remaining items and
  "Revised on <date>" (§5.1).
* **Bill Print Configuration** (Settings menu, `print_settings:manage`): seller details, title, **A4 portrait only**
  (owner 2026-12-24: every document is A4 except Tag Printing; a stored "A5" reads as A4), header, terms, footer,
  signature label, logo; column order, headings and visibility (Description, HSN, Net Wt and Amount cannot be
  hidden; cost columns do not exist; an optional Qty column); sections. Saves are versioned (409 on a stale save).
* **Invoice formats** (owner 2026-12-24; presentation only, the same saved figures in the existing order): the Print
  page has **Print Invoice** and **Digital Copy (PDF)** (`?copy=digital`, saved with the browser's Save as PDF). One
  component, `InvoiceSheet`, draws three modes (`invoiceFormat.ts`, tested in `tests/invoiceFormat.test.ts`):
  * *Letterhead* (default, A. Physical print): for the pre-printed A4 sheet. Top 45 mm and bottom 30 mm left free
    (0–120 / 0–100 mm), left and right 12 mm (5–40 mm), on every page. No logo, seller heading, watermark, contact
    footer or Terms; the GSTIN prints. The screen shows the reserved bands; they never print.
  * *Plain paper* (letterhead off): the shop's logo, name, address and header text, and the Terms on a page of their
    own after the invoice.
  * *Digital* (B. Digital branding, C. Contact): gold heading (an uploaded heading image, else "SREE MAYURI /
    SILVER JEWELLERY / “Silver That Speaks”"), a pale watermark on every page (an uploaded watermark image, else
    the shop logo; opacity 3–40 %), the contact footer on every page, and the Terms on a page of their own. The
    Terms printed are always the current ones; the page carries no "as of" note (owner 2026-12-24).
  * Every mode: TAX INVOICE with a description from the bill (Sales and Purchase when old silver was taken; Repair
    Service), customer left and invoice no / date and saved time / GSTIN right, repeated table headings, rows and
    the totals block not split, "Page x of y", salesman / customer / "For <seller>" signatures, Place of Supply
    from the bill's supply kind and customer state, and the certification line.
  * Spacing, the same in every mode (`GAP_LINES`): one empty line above TAX INVOICE, two below it, two between the
    customer / invoice details and the items, two between the items and "Old silver received".
  * The closing block (amount in words, payments, totals, footer message, signatures, Place of Supply) ends at the
    bottom of the last invoice page, just above the reserved footer. It is never split: when it does not fit under the
    items it moves to the next page. `invoicePaging.ts` counts the pages and anchors it (again just before printing);
    its height stays reserved in the flow, so it cannot cover an item.
  * **Show Silver Rate on Invoices** (Sections, key `silver_rate`, owner 2026-12-24; on by default): prints the day's
    rate under the invoice details, always one line: the bill's own saved rate (`silverRateLine`, §7.1 072). Off: the line goes, with
    no gap, in every mode, the previews and WhatsApp. The old silver Rate column always prints; the item Rate column
    keeps its own column setting. **Show Silver Rate on Savings Scheme Prints** (`scheme_silver_rate`) is separate:
    [SAVINGS_SCHEME.md](SAVINGS_SCHEME.md). Print pages re-read their data when opened and on returning to the tab
    (`FRESH_PRINT`), so a print follows the last saved settings.
  * D. Terms: never filled in by the server. When empty, "Use the letterhead's Terms" puts the 7 standard terms
    (`catalog.STANDARD_TERMS`) in the form; they take effect only when saved (audited like any save). Numbered
    lines are headings, "•" lines bullets.
  * The heading and watermark images (`POST|GET|DELETE /print-settings/sale_invoice/artwork/{heading|watermark}`,
    manage to change, read to view) are stored with the safe image upload; their storage keys live in the settings
    JSON under `assets`, are never sent to or accepted from a client, and are kept by every save. No migration and
    no new permission.
* **GST registration** (GST Phase 1A, Settings → GST): once entered, every new bill copies the registered trade name, legal
  name, address, GSTIN and State beside the brand in `seller`; a bill date without an active registration is refused. In
  every format the brand heading stays, the trade name and the issuing branch's address (the registered one while the branch has none; owner 2026-12-29) print beside the GSTIN, and "For …" names the trade
  name. The GSTIN in Bill Print Configuration is then read-only. Saved bills keep their own copy.
* **HSN on a line**: the category's code (`hsn_codes.service.for_pieces`), saved with the bill; [GST_MODULE §7.8](GST_MODULE.md) corrects a wrong one.
  A repair bill saves and prints 9987.
* **Decision 9 (open):** before production use the accountant must confirm the mandatory customer invoice fields,
  the treatment of revised issued tax invoices, GST credit-note requirements, and the treatment of cancelled invoices
  and their financial adjustments. The "Revised on" invoice is not a confirmation of statutory compliance.
* **WhatsApp** (ERP-DEV-097, owner approval 2026-12-23): the saved bill shows Send to WhatsApp after Print, and Add Sale
  opens a saved bill with `?whatsapp=1` (the send dialog, when it can be sent). Nothing else in Sales changes; the
  invoice PDF is the same `InvoiceSheet` ([WHATSAPP_MODULE.md](WHATSAPP_MODULE.md) §9–§10c).

## 6.1 Tax documents (GST Phase 1B)

Before the GST register starts a bill prints as above. From its start date every bill also has its saved **tax invoice**: Print,
WhatsApp and the reprint show that copy, and **Tax documents** on the bill page lists every invoice, revision, Credit Note,
Debit Note and Purchase Voucher. Edit and Cancel first show what they will issue. A bill date in an earlier month is refused.
The tax type is filled in from the place of supply; another one needs a reason. Rules: [GST_MODULE](GST_MODULE.md) §6.

**Gifts given with this bill** (bill page, `scheme_gift:issue` / `scheme_gift:cancel`): recorded beside the bill, never on the invoice, and
no change to its amounts. A tagged piece must be in stock and not reserved; it becomes Gifted and can no longer be sold.

## 7. Endpoints

| Method | Path | Permission |
|---|---|---|
| GET | `/sales/context?bill_date=` (Silver Rate default, GST rates) | `sale:create` |
| GET | `/sales/sellable?tag=` | `sale:create` |
| GET | `/sales` (filters, summary over active bills) | `sale:read` |
| POST | `/sales` (Idempotency-Key) | `sale:create` |
| GET | `/sales/{id}`, `/sales/{id}/invoice` | `sale:read` or `sale:create` |
| GET / POST | `/sales/{id}/cancel-preview`, `/sales/{id}/cancel` | `sale:cancel` |
| POST | `/sales/{id}/edit-preview`, `/sales/{id}/edit` (Idempotency-Key) | `sale:edit` |
| GET | `/sales/{id}/documents` (tax documents); `/sales/{id}/invoice?statement=true` (Bill Statement) | as the bill |
| POST | `/sales/{id}/correct-preview`, `/sales/{id}/correct` (Idempotency-Key) | `gst:correct` |
| POST | `/sales/missed` (Idempotency-Key): a sale of an earlier month, dated today, with `supply_date` and `reason`; also an order's delivery (`order_id`) | `gst:close` |
| GET / POST | `/sales/{id}/gifts`; POST `/sales/{id}/gifts/{gift_id}/cancel` | as the bill; `scheme_gift:issue`; `scheme_gift:cancel` |
| GET | `/sales/items` (Sold Items; filters, summary over all matching items) | `sale:read` |
| GET | `/sales?pending=true&due_from=&due_to=&overdue=` (Pending Payments) | `sale:read` |
| POST | `/sales/{id}/collect` (Idempotency-Key) | `sale:collect` |
| POST | `/sales/deliver` (Idempotency-Key) | `sale:collect` |
| GET | `/sales/customer-balance/{id}` | `customer:read` or `sale:create` |
| GET | `/sales/customer-balance/{id}/history` | `customer:read` |
| GET / PUT | `/print-settings/sale_invoice` | read: `sale:read`, `sale:create` or `print_settings:manage`; PUT: `print_settings:manage` |
| GET / POST / DELETE | `/print-settings/sale_invoice/logo` | GET: read; POST / DELETE: `print_settings:manage` |

Dealer sale bills are settled through the existing Dealer Transaction endpoints (`dealer_transaction:*`, §10).
No permission was added in Stages 4–5.

## 7.1 Sales enhancements (ERP-DEV-065–076, owner approval 2026-12-12)

* **Employee** (067): every new bill names an active employee (`sales.employee_id`, `employee_name` as saved);
  changeable in Edit Bill (audited); on the bill, Sales list, Sold Items and the invoice ("Sales person"). Billed By
  stays the signed-in user. `GET /sales/context` lists the active employees of the chosen branch ([INSTANCES_AND_BRANCHES.md](INSTANCES_AND_BRANCHES.md) §3).
* **Edit Bill from the Sales list** (069): Action menu → Edit Bill (active bills, `sale:edit`).
* **Add items in Edit Bill** (070): `add_lines` (in-stock pieces by Tag Number, from `GET /sales/sellable`) and
  `silver_rate` (default today's 99.9 rate; required when a calculated piece is added; never an older day's) on
  `POST /sales/{id}/edit-preview` and `/edit`. New lines are priced like Add Sale and keep their own `silver_rate`;
  existing lines and the header rate do not change; the bill's saved GST rates apply; a Bill % is reapplied, a Final
  Amount must be entered again; on a line-discount bill each new line carries a line discount. The extra amount is
  outstanding; the ledger is reversed and reposted once; the pieces move `in_stock → sold` under the purchase and bill
  locks. The preview returns `added`, `silver_rate` and every line after the edit (`lines`). Invoice: only
  the bill's own rate is printed (072).
* **Own-product exchange** (075): `GET /sales/own-product?tag=` finds the piece's latest active, delivered sale line
  (404 unknown tag; 409 with the reason: in stock, already taken back, bill not active, not delivered, Net Wt 0). An
  exchange row `{own_product: true, tag_number, purity_pct}`: value = round2(V × purity / 100) where V = the line's
  value after discount, without GST (older Bill % / Final Amount bills: its share computed on the fly); Rate/g =
  round2(V / Net Wt), information only; pure = round3(Net × purity / 100). On save the same asset goes back to
  `in_stock` with its Tag Number and every field (Purchase Value kept); the row is `restocked` with `product_id`,
  `source_sale_item_id`, `source_value`; the source line becomes `exchanged` (stays active). While taken back the
  source bill cannot be cancelled, lose that item or change its value. Cancelling the exchange bill reverses it only
  while the piece is in stock (back to `sold`, row cancelled). Restocked rows are not unprocessed old silver on the
  dashboard; the Exchange card reports them apart ("Our products taken back", count and value), so old-silver value +
  own products = applied to bills + excess. Sold Items keeps the original sale, marked "Taken back"; a resale adds its own row.
* **Invoice** (072): "Silver rate: ₹…/g" (no "(99.9)"), always one: the rate saved on the bill when it was made (owner
  2026-12-24, superseding one line per rate on a revised bill). An item added by a later edit keeps its own saved rate
  and purity points, shown on the staff screens and not on the invoice. **Save message** (071): "The pieces are marked sold. A saved
  bill can be edited or cancelled from the Sales list."

## 7.2 Repair bills (ERP-DEV-095, owner 2026-12-22)

A bill for a Repair order ([PRODUCT_ORDERS.md §11](PRODUCT_ORDERS.md)) stores `sales.repair_charge` (Amount Charged) and no
lines: taxable = the charge, GST 18 % (tax purposes `Repair` / `Repair_Others`), totals through the same `pricing.totals`.
No discount, exchange or coupon. Purchase value 0, markup = taxable. The order's advance is applied after GST, as on any
order bill (`billing.settle`): it never reduces the taxable value; an excess is refunded or kept as Customer Credit. The invoice prints one service row. Edit and
cancellation follow §5–§5.1 unchanged.

## 7.4 Non-Tag Entry from Add Sale (owner 2026-12-24, D5)

Settings → Sales Configuration (`print_settings` row `sales_config`, `allow_non_tag_entry`, off by default; changed
with `print_settings:manage`). While on, Add Sale shows **Non-Tag Entry** beside the tag scan (not on order bills): the
standard Non-Tag Entry form in a popup. `POST /sales/non-tag-items` (`sale:create` and `inventory:create`, both checked
by the server, with the setting) creates the piece exactly as Non-Tag Entry does (`inventory.add_non_tag_product`: same
checks, Purchase Value, Tag Number, audit) and returns it as a sellable piece, which the page puts on the bill once.
`Idempotency-Key` per popup: a retry returns the same piece (replay from the audit entry `non_tag_from_sale`, one day;
the Tag Number counter lock serialises them). Opening or cancelling the popup creates nothing; a piece whose bill is
not saved stays in stock. The standalone Non-Tag Entry is unchanged.

**Replay limits.** The same key with another form, or from another user, is refused (409 `idempotency_conflict`, nothing saved). Keys are honoured for **one day** only (`REPLAY_WINDOW`): a copy of the same request sent later would create a second piece. Each popup gets a fresh key, so reopening the popup and saving again is a new piece by design. The protection lives in `audit_logs`, which nothing deletes today; any future audit retention or archiving must keep at least the last day of `non_tag_from_sale` rows. The check reads that day's rows (a handful a day; a dedicated table with a unique key would need a migration).

## 7.3 Savings scheme payments (owner 2026-12-23)

A customer bill may be paid from a closed scheme's disbursement (mode **Chit**, `SaleCreate.scheme`). Waiver types
waive wastage and MC on the covered lines before GST (line discount type `scheme`); the payment comes off after GST
(`sales.scheme_paid`). `POST /schemes/quote` runs the real save without saving, so the preview equals the save. A
waiver bill refuses Bill % / Final Amount discounts, a coupon and a manual discount on a covered line. Edit (owner
2026-12-23): Sale Edit returns the use exactly and reapplies it to the edited bill (original bill's rate; money paid stays first, the scheme pays
only the rest, at most its original amount; the scheme part never refunded as money or credit); cancel
returns the stored figures exactly. Not on repair or order bills. Invoice:
"Less: Chit (Dis. ID)". Detail: [SAVINGS_SCHEME.md §5](SAVINGS_SCHEME.md).

## 8. Not built

Old Silver Process (melting, retagging, Shop Metal Stock): [OLD_SILVER_PROCESS.md](OLD_SILVER_PROCESS.md).

Sale returns, estimation, customer opening balances, interest and reminders,
GST credit and debit notes (GST Phase 1B, [GST_MODULE.md](GST_MODULE.md)).

## 9. Stage 4 (owner approval 2026-12-12): Sold Items, Pending Payments, delivery, dashboard

**Sold Items (ERP-DEV-040)** — `sales/collection.py::sold_items`. One row per `sale_items` row that is active on an
active, non-deleted bill, from the bill's saved snapshot (Tag, Category, Subcategory, Purity, Net Wt, Sale Value,
line discount). A piece sold, returned (cancel or edit) and sold again shows only its current sale. Purchase Value
and Markup only for `sale:view_cost`; the summary's cost totals only when every cost is known. Filters: dates,
Bill No, party type and name, Tag, Category, Subcategory, payment status, delivery. Download Page / All (XLSX).

**Delivery** — `POST /sales/deliver` marks chosen undelivered items of one or more bills delivered (time, employee,
event `delivery` per bill with the tags, audit per piece). The bill's delivery status is derived from its items.
Delivery never changes an amount, and payment never needs delivery or the reverse.

**Pending Payments (ERP-DEV-041)** — active **customer** bills with `amount_due > 0` (dealer bills are settled in
Dealer Transactions). Overdue = Due Date before today with an amount due (highlighted; filter). The summary covers
every matching bill: Bill Total, exchange, Net Payable, paid (money), Customer Balance used, outstanding, overdue.

**Collect Payment** — `sales/collection.py::collect`. Modes Cash, UPI, Debit Card, Credit Card, Bank Transfer,
Cheque (no Customer Balance), each once, amount > 0, total ≤ the amount due, optional reference. Refused on cancelled
bills, dealer bills and bills with nothing due. One event `collection` per save (shown in the bill's history), one
`sale_payments` row per mode, one customer-ledger Credit `collection` (+). `amount_paid` grows; amount due and
status are recomputed; the Due Date is cleared when nothing is due. Optional delivery of chosen items in the same
transaction. Locks bill → customer; Idempotency-Key. A later cancel refunds or keeps as credit everything paid,
collections included; a bill edit re-posts the balance due before later collections, so the ledger stays equal to
−(amount due).

**Payment Receipt** (owner 2026-12-22) — `/sales/:id/receipt/:event` (`PaymentReceiptPage`, rules in
`paymentReceipt.ts`), offered after Save Collection and from **Receipt** in the bill's payment list. A4, in the invoice's
layout (seller copied on the bill, header text of the Bill Print Configuration, the shop logo). Not a tax invoice: it
refers to Tax Invoice `<bill no>`. Receipt No `<bill no>/R<event no>`. Its money figures — modes, received, balance
before and after, items delivered with it — are read from that collection's recorded event, so a reprint after later
payments, an edit or a cancellation prints the same figures; later events are listed under "Since this receipt", and a
cancelled bill prints the CANCELLED watermark. Not revised since the payment: one section with the bill's items (tag,
item, purity, net weight, amount, delivered now) and totals. Revised since: **A. Receipt details at the time of
payment** — the pieces and invoice total then, rebuilt from the edit events (each records the bill's figures before it
and the pieces removed and added; removed lines stay on the bill inactive), without per-line amounts, which a revision
can re-spread — and apart from it **B. Current invoice details** (today's lines, total and balance, "for reference
only"). If a revision did not record its pieces, part A shows no old invoice rather than a guess. No cost is shown. Printing only reads (`GET /sales/{id}`, `/sales/{id}/invoice`); it writes nothing.

**Dashboard (ERP-DEV-057 / 058)** — `dashboard/service.py`, `sale:read`. Bill figures: active bills dated in the
period (outstanding and pending delivery as they stand now). **Payments received** = money that changed hands in
the period by its own date: counter payments, collections and Dealer Transaction money on dealer bills (§10), less
refunds. GST paid is part of the money received (a payment of 1,030 on 1,000 + 30 GST counts 1,030). Never money:
Customer Balance, old silver, metal settlements. Exchange: received rows of active bills dated in the period;
applied to bills, excess credited and excess paid out shown separately.

## 10. Stage 5 (owner approval 2026-12-12): dealer sale settlement (ERP-DEV-042)

A dealer bill that leaves an amount due posts a money **Debit** to the dealer ledger (source `sale`). A **Receive**
Dealer Transaction settles it, partly or fully, with money and/or metal at the conversion rate (existing rules:
default 99.9 rate, metal purity default 100, 2 dp money / 3 dp metal). Never a Pay, never metal owed, never more
than is due, no advance, no automatic netting. Collect Payment stays refused on dealer bills.

* Receive lists the dealer's active bills with something due: Bill No, Bill Date, Due Date, Net Payable, paid at the
  counter, settled by transactions, outstanding (source shown as "Sale Bill").
* An allocation has `target = 'sale'` and `sale_id` (never a `purchase_id`); it posts its own Credit (`dealer_txn`),
  linked through `ledger_entry_id`. The bill must be an active bill of the same dealer.
* `sales.dealer_settled` = sum of (₹ by money + ₹ by metal) of the bill's **active** allocations (current version of
  active transactions). It is a maintained aggregate, recomputed from the allocations by
  `dealer_transactions/sale_bills.py::refresh` after every create, edit and cancel of a transaction touching the
  bill (audit `dealer_settlement` on the bill); never edited by a user.
* Amount due = Net Payable − money paid at the counter (net of refunds) − Customer Balance (0) − `dealer_settled`.
  Net Payable already has the exchange taken off. The Due Date is kept (a cancelled settlement brings the amount
  due back).
* Edit of a transaction = reversal + new version; cancel = reversal. Both refresh every bill of the old and new
  versions. Locks: purchases → sale bills → branch → dealer (a bill edit / cancel locks bill → dealer).
* A **bill edit** that would leave the Net Payable below `dealer_settled` and a **bill cancellation** while any active
  allocation exists are refused, naming the transactions: edit or cancel them first. Delivery alone never blocks a
  cancellation (delivered items are confirmed back as before). An allowed edit refunds counter money above what
  remains; the re-posted balance due includes what transactions settled, so the bill's ledger effect stays −(amount
  due).
* The bill page lists its active settlements (transaction, date, ₹ by money, ₹ by metal and rate).
* Dashboard: only the **₹ by money** of active sale allocations counts as money received, by transaction date. A bill
  owes no metal, so a sale allocation has no "metal bought with money"; a transaction's money rows equal the sum of
  its allocations' money parts, so what is attributed to bills never exceeds the money received. A cancelled
  transaction counts nothing; an edited one counts its current version.
