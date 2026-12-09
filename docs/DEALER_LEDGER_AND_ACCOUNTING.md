# Dealer Ledger and Accounting

How Silvix tracks what the shop owes its dealers (suppliers), in money and in metal. This was verified against
`backend/app/modules/dealers/ledger.py`, `backend/app/modules/purchases/service.py` (`_cr_dr`, `dealer_balance`,
`post_purchase`, `amend_purchase`, `cancel_purchase`) and `backend/tests/test_dealer_ledger.py`.

| Part | Status |
|---|---|
| Opening balance on the dealer master; append-only ledger; purchase posting, amendment, cancellation, dealer change; Dealer CR/DR display | **Implemented** (owner "Option B", decided 2026-12-04). Owner manual test **Pending** |
| Dealer Transaction screen (payments/receipts that clear balances) | **Future scope**. Not designed, not built |
| Importing the old ERP's dealer balances | **Future scope** |
| Enforcing the dealer's Min/Max Credit Value | **Not implemented**: the fields are stored on the dealer master, and nothing checks them |

## 1. Sign convention (owner-confirmed 2026-12-04)

| Sign | Meaning | Displayed as |
|---|---|---|
| **+ (Credit)** | The shop **owes** the dealer | `1,234.50 Cr` |
| **− (Debit)** | The dealer **owes** the shop | `1,234.50 Dr` |
| 0 | Nothing outstanding | `0.00` / `0.000` |

The same sign applies to value (INR, 2 dp) and to metal (grams of pure silver, 3 dp). Value and metal are **separate
balances**: metal is never converted to money, and money is never converted to metal. Display:
`frontend/src/features/purchases/purchaseRules.ts` `crDr()`.

## 2. Opening balance vs ledger

```mermaid
flowchart LR
    M["Dealer master (dealers table)<br/>credit_value / debit_value<br/>credit_metal / debit_metal"] -->|opening = credit − debit| B((Balance))
    E["dealer_ledger_entries<br/>append-only, signed value + metal"] -->|Σ entries| B
    P[Posted Credit purchase<br/>calc_version = 2] -->|post / amend / reversal| E
    F[Future: Dealer Transaction screen] -.->|own source_type| E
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

## 7. Future: Dealer Transaction screen (boundaries)

**Future scope**: not designed, not approved, not built. The menu item opens `ComingSoonPage`. What the current design already
fixes for it (`ledger.py` module docstring, owner instruction of 2026-12-04):

- It will **clear** outstanding balances by **appending** its own ledger entries with its own `source_type` (not
  `"purchase"`). It must never edit or delete purchase entries, and never write to the dealer master opening fields.
- It must use the same sign convention (§1) and keep value and metal separate, unless the owner approves a metal↔money
  conversion rule.
- `ledger.balance` already sums all entries regardless of `source_type`, so its entries will show up in Dealer CR/DR
  automatically. `Previous` excludes only `source_type = "purchase"` entries of the purchase being viewed.
- Still to decide with the owner: payment modes, partial settlement, settlement against a specific purchase or against the
  running balance, receipts from the dealer (Debit balances), metal settlement, TDS deposit tracking, reports/statements,
  permissions, and whether opening balances are locked after import.

## 8. Tests

`backend/tests/test_dealer_ledger.py`: Credit adds value and metal to the opening balance · Cash and Carry leaves nothing ·
each adjust type → value/metal/both · outstanding value is Net Payable after tax and TDS · refused/failed posting writes
nothing · cancellation reversal · amendment reversal + replacement · amendment to another dealer · switching Credit ↔ Cash
and Carry · balance reconstruction · historical purchases never enter the ledger.
`backend/tests/test_dealer_current_balance.py`: zero balance · opening only (positive and negative) · Credit post, amend and
cancel move the Current Balance · Cash and Carry leaves it unchanged · list totals cover every filtered dealer · the list
reads balances with one grouped query (query count checked).
Frontend `frontend/tests/purchaseRules.test.ts` covers the `Cr`/`Dr` display; `frontend/tests/dealerBalance.test.ts` the
Current Balance text and colour.
