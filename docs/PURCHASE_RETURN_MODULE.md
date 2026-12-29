# Purchase Return Module (Dealer → Purchase Return)

Returning purchased goods to the dealer they were bought from, as a **Purchase Return Note** per dealer, with the dealer
ledger debited. Owner-approved design (decisions D1–D9, 2026-12-16): [DECISION_LOG.md](DECISION_LOG.md) (2026-12-16,
ERP-DEV-085). Not a GST document: GST credit / debit notes stay with ERP-DEV-080.

## 1. Where things are

| Layer | Files |
|---|---|
| Backend | `backend/app/modules/purchase_returns/`: `models.py` (4 tables), `schemas.py`, `settlement.py` (method rules, exact share), `lots.py` (untagged limits D7, proportional cost D5, snapshots), `queries.py`, `service.py` (plan, preview, create, amend, cancel, guards, list), `router.py` (`/api/purchase-returns`) |
| Touched elsewhere | `dealer_transactions` (Receive settles a note; outstanding rows), `inventory/costing.py` (`piece_values` merges untagged returns into a line's cost), `inventory/tagging.py` (returned goods never taggable), `purchases/service.py` (amend / cancel guards), `print_settings` (second document type `purchase_return`), `sales/cancel.py` (cost review) |
| Migration | `a9c4e6f8b2d5` (follows `d8e2f4a6b1c3`); permissions by `python -m app.seed` |
| Frontend | `frontend/src/features/purchaseReturns/`: `returnRules.ts` (mirror of `settlement.py` / `lots.py` limits), `api.ts`, `PurchaseReturnListPage`, `PurchaseReturnFormPage` (add / edit / remark-only), `PurchaseReturnViewPage`, `PurchaseReturnPrintPage` (one note, or Print All), `ReturnNoteDocument`, `ReturnPrintSettingsPage`; shared `components/PrintColumnsTable.tsx` |
| Screens | Dealer → Purchase Return (`/purchase-returns`), also from the Dealer Transaction list; Settings → Return Note Print Configuration (`/settings/return-print`) |
| Tests | `backend/tests/test_purchase_returns.py` (27), `test_purchase_return_migration.py` (2), `frontend/tests/returnRules.test.ts` (5) |

## 2. What can be returned

Screen terms (owner 2026-12-17): **Product Return** (scan Tag Numbers) and **Purchase ID Return** (open a purchase,
then **Entire Purchase**, which selects everything still returnable, or **Partial Purchase Return**). Internal names
(`lots.py`, `/lot`) are unchanged.

- **Tagged piece**: an `in_stock` piece of a posted purchase, scanned by Tag Number. It becomes `returned` (not sellable, not editable, not voidable) and comes back to `in_stock` if the return is
  cancelled or the piece is taken off by an edit. A piece is on at most one active return (partial unique index).
- **Untagged goods** (Purchase ID Return): pieces and grams of a purchase line not yet tagged, recorded **against the purchase
  line** (no artificial asset). They leave the line's pending figures for good: returned quantity and weight are never
  taggable (`tagging.py` counts them as used). Limits (D7): the quantity and grams cannot exceed what is untagged; 0
  pieces with grams left, or pieces left with no grams, are refused.
- Any mix: entire or partial purchases, untagged, partly tagged and fully tagged. Sold, voided, returned or other
  dealers' pieces are refused with the reason. **Historical purchases** (`calc_version` NULL, never in the ledger) can be
  returned: with no ledger outstanding to reduce, the whole debit is owed by the dealer on the note, and the opening
  balance is never reduced (D3; `test_historical_purchase_return_is_a_receivable_and_never_reduces_the_opening`).
- One submission may cover several dealers: **one note per dealer**, all saved together or none (one batch,
  `Idempotency-Key`).

## 3. Item figures (D1)

A tagged piece uses its **current physical weights** and its stored **Purchase Value**; its MC is its share of the line's
MC by weight. Untagged goods take the line's figures in proportion (grams on a weight line, pieces on a Piece line). The
purchase line's details (Purchase ID, line, Category, rates, purity, Txn Adjust Type) are frozen in the item's
`snapshot`.

**Cost of untagged goods (D5)**: proportional to the line's Sub Total over everything allocated on it; the return that
closes the line takes the exact remainder, so pieces + untagged returns = Sub Total to the paisa. Posted values are never
repriced: a remainder that differs from the proportional value by more than 0.01 × (n + 1) is recorded as
`cost_discrepancy` and reported. `costing.piece_values` places untagged returns in the line's allocation sequence, so a
piece tagged later never takes the same cost twice.

## 4. Settlement methods (one per dealer note)

| Method | Metal debited | Amount debited (default) |
|---|---|---|
| Gross Weight | gross g (treated as pure) | 0 |
| Pure Weight | pure g (MC not recovered) | 0 |
| Value | 0 | Purchase Value |
| Metal + Value, Gross or Pure basis | gross or pure g | Purchase MC (+ Purchase Value of weightless items) |

Owner's example (gross 20, pure 18.5, MC 200, Purchase Value 1,865): Gross −20 g · Pure −18.5 g · Value −1,865 ·
Gross + Value −20 g −200 · Pure + Value −18.5 g −200.

- **D2**: Gross and Pure are refused when a note has weightless (Piece-line) items; a mixed note uses Metal + Value, the
  weightless items' Purchase Value is in the default amount, and no MC is counted twice.
- **D6**: Value and Metal + Value take an **agreed amount** (default as above); a different amount needs a reason
  (≥ 5 characters) and is shared over the items exactly and deterministically (largest remainder, ties by item order).
- A **return reason** (≥ 5 characters) is required. **D9**: Return Date = the shop's business date, not editable.
- Numbering: `PR` + financial year + dealer short code + one counter per branch and year, e.g. `PR2627LDX0001`.

## 5. Dealer ledger (append-only; − Dr = the dealer owes)

Each item's debit is applied first to **its own purchase's** outstanding, money and metal separately (never beyond it);
the excess is a **receivable on the note** ("owed by the dealer"). **D3**: the opening balance is never reduced; **D4**: no
netting with other purchases. Entries: `source_type = 'purchase_return'`, operations `pr_post`, `pr_amend_rev` /
`pr_amend` (edit), `pr_cancel_rev` (cancel). Original purchase entries are never modified. Balance before and after are
stored on the note.

Worked example (scratch QA, 2026-12-16): dealer with ₹90.00 Cr / 13.875 g Cr on one purchase returns a 5 g piece by
Value at an agreed ₹400 (default ₹492.50, reason given): ₹90.00 reduces the purchase, ₹310.00 is owed on the note,
balance ₹310.00 Dr / 13.875 g Cr. A Dealer Transaction **Receive** of ₹310 against the note brings it to ₹0.00.
Every entry is listed on Dealer Details → **Transactions** ([DEALER_LEDGER_AND_ACCOUNTING §7.3](DEALER_LEDGER_AND_ACCOUNTING.md)).

## 6. Edit and cancel

- Edit (items, method, amount) and cancel need a reason and are allowed **until a Dealer Transaction Receive settles the
  note**; each is a reversal plus new entries (edit = new version). Dealer and Return ID never change. Pieces taken off go
  back to stock; untagged lines are re-costed.
- Once settled (partly or fully) only the **remark** may change (no new version), and the message names the blocking
  Dealer Transaction. Cancelling or editing that Receive releases the note.
- A later **Pay** on the purchase does not block editing or cancelling the return.
- Each dealer's note is edited or cancelled on its own.
- **Purchase guards**: while an active return holds goods of a purchase, its dealer and Business Model cannot change and
  the lines involved accept only a remark change; the purchase cannot be cancelled until the returns are.
- **Concurrency**: lock order purchases (ascending) → sale bills → purchase returns (ascending) → branch → dealers
  (ascending); product status changes are compare-and-set.

## 7. Dealer Transactions

The outstanding list shows each purchase net of its returns (sub-text "Returned ₹… / … g") and each note with money or
metal owed as a **Purchase Return** row (Receive only). A purchase with nothing left open is not listed.

## 8. Screens and print

- **List**: filters Date Range, Dealer, Short Code, Contact, Return ID, Purchase ID, Tag, Category, Subcategory, Method,
  Status; search, Reset, column choice, Excel (page / all), page sizes 50–2000; summary over **active** notes only;
  actions View, Print, Edit (Edit Remark when settled), Cancel.
- **Add**: Product Return (scan tags, ✓ / ✗ with the reason) or Purchase ID Return (Entire Purchase or Partial
  Purchase Return); items grouped by dealer with method, basis, agreed
  amount, reason, remark; untagged figures shown as estimates; **Next** shows the server's exact figures (preview);
  **Submit** with the return reason; then View, Print All, New Return.
- **Print** (D8): the note's frozen data with the current layout. Settings: columns (order, heading, shown; Tag, Pcs, Metal
  and Amount debited required), sections (company, dealer contact / address / GSTIN, adjustments, balance before / after,
  reason, remarks, signatures, footer), company details, title, A4 portrait (A4 only, owner 2026-12-24), logo, preview. Print All puts each
  dealer's note on its own page. Cancelled notes carry a CANCELLED mark; edited notes "Revised (version n)".

## 9. Permissions

`purchase_return:read`, `purchase_return:create`, `purchase_return:update`, `purchase_return:cancel` (Admin by role;
employees by grant). Return users see the cost (Purchase Value, MC) within this module only. The print layout needs
`print_settings:manage`; reading it for printing needs a `purchase_return` permission.

## 10. Limitations

- No GST credit / debit note (ERP-DEV-080).
- A historical purchase's return is never offset against the opening balance automatically (D3): it is a receivable on
  the note until a Dealer Transaction Receive settles it.
- A cost discrepancy (D5) is reported on the note, never corrected automatically.
- Cost re-sequencing (D5) uses the existing `costing.recalc_line` (in-stock pieces only, audited): on cancel and edit it
  covers the lines whose untagged goods changed **and** the lines of tagged pieces put back in stock; an edit's closing
  remainder counts a piece it restores at that re-sequenced value (2026-12-17).
