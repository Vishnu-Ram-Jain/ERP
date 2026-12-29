# Dealer Ledger and Accounting

How Silvix tracks what the shop owes its dealers (suppliers), in money and in metal. This was verified against
`backend/app/modules/dealers/ledger.py`, `backend/app/modules/purchases/service.py` (`_cr_dr`, `dealer_balance`,
`post_purchase`, `amend_purchase`, `cancel_purchase`) and `backend/tests/test_dealer_ledger.py`.

| Part | Status |
|---|---|
| Opening balance on the dealer master; append-only ledger; purchase posting, amendment, cancellation, dealer change; Dealer CR/DR display | **Implemented** (owner "Option B", decided 2026-12-04). Owner manual test **Pending** |
| Dealer Transaction screen (payments/receipts that clear balances, ERP-DEV-034) | **Implemented** (2026-12-09, merged in PR #6; owner's database migrated), §7. Owner manual test **Pending** |
| Importing the old ERP's dealer balances | **Future scope** |
| Enforcing the dealer's Min/Max Credit Value | **Not implemented**: the fields are stored on the dealer master, and nothing checks them |

## 1. Sign convention (owner-confirmed 2026-12-04)

| Sign | Meaning | Displayed as |
|---|---|---|
| **+ (Credit)** | The shop **owes** the dealer | `1,234.50 Cr` |
| **− (Debit)** | The dealer **owes** the shop | `1,234.50 Dr` |
| 0 | Nothing outstanding | `0.00` / `0.000` |

The same sign applies to value (INR, 2 dp) and to metal (grams of pure silver, 3 dp). Value and metal are **separate
balances**: a balance of metal is never converted into a balance of money, or the reverse. The only conversion is inside a
Dealer Transaction settlement, at the rate the user confirms (§7). Display:
`frontend/src/features/purchases/purchaseRules.ts` `crDr()`.

## 2. Opening balance vs ledger

```mermaid
flowchart LR
    M["Dealer master (dealers table)<br/>credit_value / debit_value<br/>credit_metal / debit_metal"] -->|opening = credit − debit| B((Balance))
    E["dealer_ledger_entries<br/>append-only, signed value + metal"] -->|Σ entries| B
    P[Posted Credit purchase<br/>calc_version = 2] -->|post / amend / reversal| E
    F["Dealer Transaction (ERP-DEV-034)"] -->|"source_type dealer_txn"| E
    S["Dealer sale bill (Sales Stage 3)"] -->|"source_type sale (Dr: amount due)"| E
```

- **Opening position** = the dealer master's Credit − Debit, for value and for metal (`ledger.opening_of`). These four fields
  hold the balance brought over from the old ERP. The Dealer form shows them as "Cr/Dr" plus an amount, so one side of each
  pair is 0. Since 2026-12-09 (ERP-DEV-011) they are labelled **Opening Balance** (form, list and profile).
- **Ledger** = the table `dealer_ledger_entries` (migration `c7e2f4a9b1d5`). Rows are only ever **appended**. No code
  updates or deletes them.
- **Balance** = opening + Σ ledger entries (`ledger.balance`). It is **reconstructed** on every read and never stored.
- Posting **never writes to the dealer master**, so the opening balance is never overwritten and never counted twice.
- **Current Balance (ERP-DEV-011, owner 2026-12-09)**: the reconstructed balance is shown on the **Dealer List** (columns
  "Current Balance (Value)" and "Current Balance (Metal)") and on the dealer profile's **Credit / Debit** tab, as
  `1,234.50 Cr` / `1,234.50 Dr` / `0.00` (metal `… gm`). The list reads the ledger sums of all dealers on the page with
  **one grouped query** (`ledger.balances_for`; no query per dealer), and its totals strip sums Current Balance and the
  opening fields over **every dealer matching the filters** (`ledger.ledger_total`, `PagedDealers.totals`). The API returns
  `balance_value` and `balance_metal` on `GET /api/dealers` rows and `GET /api/dealers/{id}`. Posting, amending or
  cancelling a purchase refreshes these screens. Display helper: `frontend/src/features/dealers/balance.ts`.

> **Limitation:** the opening fields are ordinary dealer master fields. Anyone with `dealer:update` can still edit them in
> Dealer Details, and the balance changes immediately. There is no separate opening-balance workflow and no lock. Whether to
> lock them after the old-ERP import is an open question for the owner.

### Ledger entry columns

| Column | Meaning |
|---|---|
| `dealer_id` | The dealer whose balance moves |
| `entry_date` | The purchase's Transaction Date |
| `source_type`, `source_id`, `source_ref` | `"purchase"`, the purchase id, its Receipt No |
| `operation` | `post` · `amend` (replacement) · `amend_reversal` · `cancel_reversal` |
| `amendment_no` | Links to `purchase_change_logs.amendment_no` for amendments and cancellations |
| `value`, `metal` | Signed movement (+ Credit / − Debit) |
| `reverses_id` | For a reversal: the entry it cancels out |
| `narration`, `created_by`, `created_at` | e.g. "Credit purchase M2627RMO0001 (Pure Wt With Mc(Value))" / "Reversal of post entry #12 (…)" |

## 3. What a purchase leaves outstanding

`ledger.outstanding_for(purchase)`:

| Condition | Value added | Metal added |
|---|---|---|
| `calc_version = 2` **and** status `posted` **and** Business Model **Credit** **and** a dealer is set | **Net Payable** (`pay_amount`) | **Settlement Pure Wt** (`settle_pure_wt`) |
| `calc_version = 2`, posted, **Cash and Carry** with silver settlement as two sales (`pricing.two_sales`, owner 2026-12-26) | dealer's invoice with GST − Net Payable: the part its silver settles (0 without silver) | 0 |
| Anything else: Cash and Carry, draft, cancelled, historical (`calc_version NULL`) | 0 | 0 |

By Txn Adjust Type (formulas in [PURCHASE_MODULE.md §5–§7](PURCHASE_MODULE.md#5-settlement-header-formulas-service_compute_settlement)):

| Txn Adjust Type | Value (Credit) | Metal (Credit) |
|---|---|---|
| Pure Wt | Net Payable (0 unless tax/TCS was added) | Pure Wt |
| Pure Wt With Mc(Value) | Net Payable = Piece Value + Other Charges + Tax + TCS − Round Off − TDS | Pure Wt |
| Pure Wt With Charges As Wt | Net Payable (only tax/TCS, if any) | Pure Wt + Charges as Wt |
| Bill Value | Net Payable = Gross Value + TCS − Round Off − TDS | 0 |
| Bill Value With Tax | Net Payable = Gross Value + Tax + TCS − Round Off − TDS | 0 |

Round Off is entered as 0 or more and **deducted** (ERP-DEV-005, 2026-12-09). Migration `e5c1a7d3f9b2` flipped the stored
sign on settlement-rule purchases, so no Net Payable and **no ledger entry changed**. The entries' `source_ref` (the Receipt
No) was rewritten to the new format by `f6d2b8e4a7c1`; their values were not touched.

**TDS**: the value posted is Net Payable, which is **after** TDS. The TDS is deducted from what the shop pays the dealer (and
is due to the tax department instead). TDS never reduces metal.

A Credit purchase whose Net Payable and Settlement Pure Wt are both 0 writes **no** entry.

## 4. Posting, amendment, cancellation: `ledger.sync_purchase`

`sync_purchase` brings the ledger in line with the purchase's current state, only by **appending** entries:

1. Find the purchase's *open* entries: those that are neither reversals nor already reversed.
2. Compute the target: `(dealer, value, metal)` from `outstanding_for`, or nothing if both are 0.
3. If the open entries already equal the target, write nothing. This makes the function **idempotent**: an amendment that
   changes only, say, the Remark writes no ledger rows.
4. Otherwise, append a **reversal** (negated value and metal, `reverses_id` set) for every open entry. Then, if there is a
   target, append **one** new entry (`post` when posting, `amend` otherwise).

It runs inside the same database transaction as the purchase change (`post_purchase` / `amend_purchase` /
`cancel_purchase`), so the purchase and its ledger entries commit or roll back together. A posting that is refused or fails
writes no entry (`test_refused_or_failed_posting_writes_no_ledger_entry`).

| Event | Ledger rows appended |
|---|---|
| Post a Credit purchase | 1 × `post` |
| Post a Cash and Carry purchase | none |
| Post a Cash and Carry purchase with silver (two sales) | 1 × `post` (10,300) + its silver entry's `dt_post` (−10,000) and `dt_gst` (−300) |
| Amend with no change to dealer, Net Payable or Settlement Pure Wt | none |
| Amend that changes Net Payable or Settlement Pure Wt | `amend_reversal` of the open entry + 1 × `amend` |
| Amend to another dealer | `amend_reversal` on the **old** dealer + `amend` on the **new** dealer |
| Amend Credit → Cash and Carry | `amend_reversal` only |
| Amend Cash and Carry → Credit | 1 × `amend` |
| Cancel | `cancel_reversal` of every open entry |
| Any historical purchase (post / amend / cancel) | none, ever |

### 4.1 Worked example

Dealer D, opening on the master: Credit Value 5000.00, Debit Metal 2.000 → opening **+5000.00 / −2.000**
(shown `5000.00 Cr` / `2.000 Dr`).

| Step | Purchase (Credit, Pure Wt With Mc(Value)) | Entries appended | D balance value | D balance metal |
|---|---|---|---|---|
| 0 | — | — | 5000.00 Cr | 2.000 Dr |
| 1 | Post: Net Payable 1257.50, Settlement Pure 9.250 (example 7.2 in the purchase doc) | `post` +1257.50 / +9.250 | 6257.50 Cr | 7.250 Cr |
| 2 | Amend: Misc 50 → 100 → Net Payable 1309.00, Pure 9.250 | `amend_reversal` −1257.50 / −9.250; `amend` +1309.00 / +9.250 | 6309.00 Cr | 7.250 Cr |
| 3 | Cancel | `cancel_reversal` −1309.00 / −9.250 | 5000.00 Cr | 2.000 Dr |

**Dealer change**: if step 2 had changed the dealer from D to E instead, D would get `amend_reversal` −1257.50 / −9.250
(back to 5000.00 Cr / 2.000 Dr), and E would get `amend` +1257.50 / +9.250.

**Cash and Carry**: the same purchase posted as Cash and Carry appends nothing. D's balance stays 5000.00 Cr / 2.000 Dr.

## 5. Historical purchases

Purchases posted before the settlement rules (`calc_version NULL`) **never** enter the ledger, whether posted, amended or
cancelled. Their effect on dealer balances is expected to arrive as part of the imported opening balances
(`test_historical_purchases_never_enter_the_ledger`). The Dealer CR/DR card of a historical purchase shows "Added to
Balance" = 0 and a note that the purchase is not part of the ledger (`DealerCrDr.in_ledger = false`).

## 6. Dealer CR/DR Details on the purchase form

`service._cr_dr` (saved purchase) and `service.dealer_balance` (new purchase, `GET /api/purchases/dealer/{id}/balance`,
permission `purchase:read`):

| Field | Formula |
|---|---|
| Opening Value / Metal | Dealer master Credit − Debit |
| Previous Value / Metal | Opening + Σ ledger entries of the dealer, **excluding** this purchase's own entries |
| Curr. Txn Value / Metal | This purchase's Net Payable / Settlement Pure Wt (shown for Cash and Carry too, for information) |
| Added to Balance / Added Metal | Historical: 0 · Draft: `ledger.would_leave` (preview of a Credit posting, nothing written) · Posted/cancelled: what the ledger currently holds for this purchase and this dealer (`purchase_movement`; 0 after cancellation) |
| Bal Value / Bal Metal | Previous + Added |

For a new (unsaved) purchase, the form shows the dealer's current position (Previous = Bal = opening + ledger) as soon as a
dealer is chosen. While typing, it previews Added from the figures on screen.

## 7. Dealer Transactions: settling balances (ERP-DEV-034)

**Implemented** (merged 2026-12-09 in PR #6; owner specification and decisions D6–D10 and D-A–D-D of 2026-12-09;
design: [proposals/DEALER_TRANSACTIONS_DESIGN.md](proposals/DEALER_TRANSACTIONS_DESIGN.md)). Code:
`backend/app/modules/dealer_transactions/` (`service.py`, `guards.py`), screen Dealer → Dealer Transaction. Purchase Return notes are settled here by **Receive** (§7.2).

- **What can be settled**: the dealer's opening balance (master Credit − Debit) and each posted **Credit** purchase under the
  settlement rules that still has something outstanding. Drafts, cancelled, Cash and Carry and historical purchases leave
  nothing and are not listed (a Cash and Carry purchase whose silver was worth more than its invoice is listed as a Debit,
  settled by a Receive). A purchase's original amount is what its open purchase entries hold (Net Payable, Settlement
  Pure Wt, as posted or amended). Rows are listed oldest first: opening, then purchases by date, then id.
- **Direction** (chosen by the user, never from the payment mode; one per transaction, D-C): **Pay** settles Credit (+)
  balances, **Receive** settles Debit (−) balances. Settling moves the balance toward zero; never past it (no advances).
- **Per row**, value (₹) and metal (pure g) are settled separately, each with money or with metal: `value_by_money`,
  `value_by_metal`, `metal_by_metal`, `metal_by_money`. Partial and full settlement. **Oldest First** fills an amount into
  the oldest rows for review; nothing is saved until the user saves.
- **A Silver Rate per row** (ERP-DEV-076, 2026-12-12, supersedes one rate per transaction): each opening, purchase and
  sale-bill row may carry its own rate (`allocations[].conversion_rate`; default R below; a typed rate is kept); it is
  stored on the allocation (existing column), the money / metal needed is summed row by row, an edit loads the saved
  rates. Example: 2 g by money at 100 + 1.5 g by money at 120 = 380.00 paid.
- **Conversion rate R** (₹ per ledger gram, D-B): defaults to the day's 99.9 rate applied as it is (the same way a purchase
  applies Rate/Grm to pure weight), editable, > 0, stored with the transaction and never recalculated; required when there
  is no 99.9 rate for the date. Metal settled with money costs `round2(g × R)`; value settled with metal costs
  `round3(₹ ÷ R)` pure grams; ROUND_HALF_UP per row. This conversion happens only inside a settlement; balances stay
  separate.
- **What changes hands** must match exactly: money rows (Cash / Bank Transfer / UPI / Cheque, one per mode, reference ≤ 60)
  add up to the money; metal rows (gross × purity ÷ 100 = pure, 3 dp) add up to the pure metal. A new metal row starts at purity 100
  (editable; ERP-DEV-035).
- **No TDS at settlement** (D9): TDS is deducted on the purchase only.
- **Ledger**: every allocation appends one entry, `source_type = "dealer_txn"`, `source_id` = transaction id,
  `source_ref` = Transaction ID, operation `dt_post`; the allocation stores the entry id. An **edit** (reason required,
  version + 1) appends `dt_amend_rev` reversals of the open entries and `dt_amend` entries of the new version; a **cancel**
  (reason required, final) appends `dt_cancel_rev` reversals. Earlier versions' rows are kept.
- **Transaction ID** (D-A): `DT` + FY + the dealer's 3-letter code + one counter per branch and FY, e.g. `DT2627AMA0001`;
  kept when cancelled.
- **Safeguards** (`guards.py`, rule L, D-D): while active settlements exist, a purchase cannot be amended below what is
  settled (value or metal), cannot change dealer or Business Model, and cannot be cancelled; the dealer's opening balance
  cannot be reduced below what is settled against it or change side. Increases are allowed. The refusal names the
  transactions; nothing is reallocated silently.
- **Concurrency**: locks purchases (ascending id) → sale bills (ascending id) → branch (numbering) → dealer, then
  re-reads and re-validates; a create needs an `Idempotency-Key`; an edit or cancel sends the version it changes (409 if
  it changed).

### 7.1 Dealer sale bills (Stage 5, ERP-DEV-042, owner 2026-12-12)

A dealer bill with an amount due posts a money **Debit** (`source_type "sale"`, operation `sale_due`, −amount due). A
**Receive** settles it like any Debit row: allocation `target = "sale"` with `sale_id` (migration `c3e7a9d5f1b4`; a
check allows exactly one source id per target), its own `dt_post` Credit (+) linked by `ledger_entry_id`. Money or metal
at the conversion rate; never Pay, never metal owed, never more than due. The bill must be an active bill of the same
dealer.

- **Row on the Receive screen**: original = −(Net Payable − money paid at the counter, net of refunds); settled = the
  active allocations; remaining = −(amount due). Shown as "Sale Bill" with Bill Date, Due Date, Net Payable and paid.
- **`sales.dealer_settled`** = Σ (₹ by money + ₹ by metal) of the bill's active allocations, recomputed from the
  allocations after every create, edit and cancel touching the bill (`dealer_transactions/sale_bills.py::refresh`), and
  the bill's amount due and payment status with it. It can never exceed what the bill owes (the save is refused).
- **Reconciliation**: the bill's open dealer-ledger effect (its `sale` entries + its settlement entries and their
  reversals) = −(amount due); the dealer balance = opening + Σ entries = Σ remaining of the listed rows.
- **Safeguards**: a bill edit below `dealer_settled` and a bill cancellation while settled are refused, naming the
  transactions. An allowed edit re-posts the balance due including what is settled (`(edited, before Dealer
  Transaction settlements)`).
- **Example** (`test_dealer_sale_settlement.py`): bill 1,203.16, 203.16 paid → Dr 1,000.00. Receive 400 by UPI → bill
  due 600.00 (partly paid), balance −600.00; Receive 600 → paid, balance 0.00. Edit of the first Receive moving 250 to
  another bill: `dt_amend_rev` −400, `dt_amend` +700 and +250; cancel: `dt_cancel_rev`, the amounts due come back.
- **Bill credit** (ERP-DEV-090, owner 2026-12-19, migration `b6d2e8f4a1c7`): a bill can leave the dealer a **Credit**
  — money paid on a bill cancelled with "keep as credit" (`cancel_credit`), or an exchange excess kept as credit
  (`exchange_credit`). Row "Credit from bill …" (target `sale_credit`, `sale_id`): original = Σ the bill's own `sale`
  ledger entries − the bill's row above (−amount due before settlements; 0 for a cancelled bill), i.e. whatever the bill
  posted beyond its amount due; a normal bill gives 0 and no row. Only a **Pay** settles it (money or metal, never more
  than the credit); `dealer_settled` is not touched. While a Pay settles it, the bill cannot be cancelled and an edit that
  changes its Net Payable or exchange excess is refused, naming the transactions. Example
  (`test_dealer_bill_credit.py`): bill 1,203.16, 203.16 paid, cancelled keeping credit → +203.16 Cr; Pay 103.16 cash and
  100.00 in metal (1.000 g at 100/g) → 0.00.

Worked example (owner's, `test_dealer_transactions.py::test_worked_example`): outstanding 1,257.50 Cr / 9.250 g Cr; Pay
1,000 cash, 5 g of metal and 2 g paid in cash at 95/g → money 1,190.00, metal 5.000 g pure, ledger −1,000.00 / −7.000 g,
remaining 257.50 Cr / 2.250 g Cr.

### 7.2 Purchase Return (ERP-DEV-085, owner 2026-12-16)

Module: [PURCHASE_RETURN_MODULE.md](PURCHASE_RETURN_MODULE.md). A return note debits the ledger (`source_type
'purchase_return'`; `pr_post`, `pr_amend_rev` / `pr_amend`, `pr_cancel_rev`). Each item's debit is applied first to its own
purchase's outstanding, money and metal separately; the excess is owed by the dealer **on the note**
(`purchase_return_applications`, target `return`). The opening balance is never reduced (D3) and nothing is netted with
other purchases (D4). In Add Transaction a purchase is shown net of its returns ("Returned ₹… / … g") and a note with
something owed is a **Purchase Return** row that only a **Receive** settles (allocation `purchase_return_id`); once a
Receive settles it, the note can no longer be edited (except its remark) or cancelled. A later Pay on the purchase does not
block reversing a return.

Worked example (scratch QA): ₹90.00 Cr / 13.875 g Cr on one purchase; Value return of a 5 g piece at an agreed ₹400 →
₹90.00 against the purchase, ₹310.00 owed on the note, balance ₹310.00 Dr / 13.875 g Cr; Receive ₹310 → ₹0.00 / 13.875 g Cr.

### 7.2a Payment Voucher / Receipt (owner 2026-12-22)

`/dealers-transaction/:id/print` (`DealerVoucherPage`, rules in `txnReceipt.ts`): **Payment Voucher** for Pay, **Receipt**
for Receive; from the transaction page, the gear menu and after saving. A4, in the invoice's layout, with the shop header
(name, address, GSTIN and the invoice logo, from the read-only `GET /reports/shop-header` and `/reports/shop-header/logo`,
any signed-in user; the print settings themselves stay closed). Three parts: 1. money by mode;
2. metal handed over (gross, purity, pure); 3. what it settled per bill (value by money, value by metal, metal by metal,
metal by money, and the conversion rate where metal and money were converted). It prints the current version ("Version
n (amended; earlier versions reversed)") and a cancelled one with its reason and the CANCELLED watermark. Printing only
reads; it writes nothing.

### 7.2b GST on silver given or received (GST Phase 1B)

Only when Settings → GST has the register started and "Silver given to dealers as two sales" on. The metal settles exactly as
above; one more ledger line, `dt_gst` "GST on Metal Invoice" (Debit) or "GST on dealer's invoice" (Credit), carries the GST. It
settles the money open on the same rows (`value_by_gst`); what is left over is its own open item, target `metal_gst`, settled
with Receive or Pay money. Edit and cancel reverse it with the rest; it cannot be taken back while a later transaction settles it.

Worked example: purchase ₹7,925.00 / 500 g Cr; Pay 500 g at ₹185 → Metal Invoice ₹92,500.00 + ₹2,775.00 GST → **₹5,150.00** Cr / 0 g.
Corrected to 400 g → ₹74,000.00 + ₹2,220.00 → ₹5,705.00 / 100 g Cr. Received 500 g at ₹190 against ₹1,00,000.00 Dr →
₹95,000.00 + ₹2,850.00 → **₹2,150.00 Dr**. Rules: [GST_MODULE.md §6.2](GST_MODULE.md).

### 7.2c Adjust: setting off both sides (GST Phase 2, owner 2026-12-26)

Type **Adjust** settles what the shop owes a dealer against what the dealer owes the shop. The rows carry the same rupees and the
same grams on both sides; no money or silver changes hands, nothing is converted, and **the total balance stays the same**. Never
more than is open on a row, so it creates no advance. A row whose value and metal lie on different sides is set off in two
entries. Two ledger lines per pair (Debit on the Credit row, Credit on the Debit row); edit and cancel as in §7. It prints as a
**Set-off Note**. For the 180-day rule it counts as payment on its date.

Example: purchase ₹20,600.00 Cr, opening ₹5,000.00 Dr → Adjust ₹5,000.00 → purchase ₹15,600.00 Cr, opening 0; total ₹15,600.00 Cr before and after.

### 7.2d The dealer's GST credit note (GST Phase 2)

A Purchase Return takes the goods off the balance without their GST. The dealer's credit note takes that GST off, once: first from
what is open on the purchases the goods came from, the rest as Debit on the return (settled by Receive or Adjust). Ledger operation
`pr_note`, reversed by `pr_note_rev`. A note for a changed price moves nothing: the amended purchase already has the new balance.
Rules: [GST_MODULE.md §7.3](GST_MODULE.md).

### 7.3 Dealer Details → Transactions: the ledger history (owner 2026-12-17)

A read-only statement of `dealer_ledger_entries` (`GET /api/dealers/{id}/ledger`, `dealer:read`; `dealers/history.py`,
`DealerTransactionsTab.tsx`). Nothing is written or recalculated.

- **Rows**: every entry of the dealer (purchases, Dealer Transactions, dealer sale bills, Purchase Returns), amendments and
  reversals included and labelled, in **posting order** (entry id). Posting date = the business date the entry was
  recorded; the document's own date (`entry_date`) is shown under it when different. Document numbers link to the
  document only for users who can read that module.
- **Running balance** = dealer master opening + every entry up to that row, value and metal separately, always over the
  **complete** ledger: a type filter, search or page hides rows, never movements.
- **Summary**: Opening (dealer master); Brought forward (opening + entries posted before From Date); Debits / Credits of
  the rows matching the filters; Period closing (every entry posted up to To Date: a past period need not equal today);
  Current Balance (`ledger.balance()`). Unfiltered, the last running balance equals the Current Balance.
- Filters: posting date From / To, document type; search on document number or narration; pages 50–2000; Excel page / all.
- Historical purchases (`calc_version` NULL) never posted to the ledger: their effect is inside the opening balance (§5).
- **Information rows** (owner 2026-12-17): the dealer's purchases with no ledger posting (Cash and Carry, paid at
  purchase; historical; and such purchases cancelled) are listed at their posting time, marked "No balance effect", with
  their Net Payable and the money paid at purchase. No Dr / Cr; the running balance is the previous row's; they never
  change the totals, brought forward, closing or Current Balance, and nothing is posted for them. They follow the type
  filter (Purchase), the search and the period, and count in the row total and the Excel.

Worked example (scratch QA dealer 794049): opening ₹500.00 Cr / 2.000 g Cr; purchases +₹1,200 / +18.5 g and +₹50 / +9.25 g
→ ₹1,750.00 Cr / 29.750 g Cr; return PR…0001 posted (−₹85 / −10.175 g) and cancelled (+₹85 / +10.175 g); return PR…0003
−₹1,200 (its purchase) and −₹940 (owed on the note) → ₹390.00 Dr / 29.750 g Cr = Current Balance. Totals: Cr ₹1,335.00 /
37.925 g, Dr ₹2,225.00 / 10.175 g; 500 + 1,335 − 2,225 = −390.

## 8. Tests

`backend/tests/test_dealer_ledger.py`: Credit adds value and metal to the opening balance · Cash and Carry leaves nothing ·
each adjust type → value/metal/both · outstanding value is Net Payable after tax and TDS · refused/failed posting writes
nothing · cancellation reversal · amendment reversal + replacement · amendment to another dealer · switching Credit ↔ Cash
and Carry · balance reconstruction · historical purchases never enter the ledger.
`backend/tests/test_dealer_ledger_history.py` (§7.3): every source with its labels, reversals pointing at their entry,
exact running balances, closing = Current Balance · type filter and one-row pages keep the complete-ledger balances ·
search · posting-date period with brought forward and a historical closing · refusals (date range, type, deleted dealer,
permission) · query count independent of the ledger size.
`backend/tests/test_dealer_current_balance.py`: zero balance · opening only (positive and negative) · Credit post, amend and
cancel move the Current Balance · Cash and Carry leaves it unchanged · list totals cover every filtered dealer · the list
reads balances with one grouped query (query count checked).
`backend/tests/test_dealer_transactions.py` (ERP-DEV-034): the worked example · Transaction ID · outstanding rows · partial
and full settlement · Pay / Receive · over-settlement and advances refused · money and metal must match · conversion and
rounding · default 99.9 rate · no TDS · idempotency · edit and cancel · purchase and opening-balance safeguards · permissions
· list filters and totals · concurrent settlements. `backend/tests/test_dealer_sale_settlement.py` (Stage 5): bill rows,
partial and full, money / metal / mixed across several targets, refusals (wrong dealer, customer or cancelled bill, Pay,
metal, advance) and atomic rollback, edit and cancel restoring amounts due, `dealer_settled` reconciliation, bill edit and
cancel safeguards, concurrency, idempotency, permissions, dashboard money attribution.
`backend/tests/test_purchase_returns.py` (ERP-DEV-085): methods, application to own purchases, no netting, Receive settles
and then blocks, a later Pay does not block, edit / cancel reversals, reconciliation.
Frontend `frontend/tests/settlementRules.test.ts` mirrors the rules; `returnRules.test.ts` the return methods.
Frontend `frontend/tests/purchaseRules.test.ts` covers the `Cr`/`Dr` display; `frontend/tests/dealerBalance.test.ts` the
Current Balance text and colour.
