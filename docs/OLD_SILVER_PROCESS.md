# Old Silver Process, Melting and Shop Metal Stock (ERP-DEV-087)

Owner answers and approval: 2026-12-17 ([DECISION_LOG.md](DECISION_LOG.md), ERP-DEV-087). Code:
`backend/app/modules/old_silver/`, `backend/app/modules/metal_stock/`, `frontend/src/features/oldSilver/`.
Migration `e7b3d9f1a5c8`. Tests: `test_old_silver_process.py`, `test_old_silver_process_migration.py`,
`frontend/tests/oldSilverRules.test.ts`.

## 1. Screens and permissions

| Screen | Path | Permission |
|---|---|---|
| Old Silver Process (Exchange Items, Melting, Old Silver Receipts) | `/sales/old-silver-process` | `old_silver:read`; actions `old_silver:process` |
| Old Silver Receipt (tag pieces, close a line, cancel) | `/sales/old-silver-process/receipts/:id` | as above |
| Shop Metal Stock (balance, movements; menu **Settings → Stock** since 2026-12-22) | `/sales/shop-metal-stock` | `shop_metal:read`; opening and adjustments `shop_metal:adjust` |
| Dashboard: exchange process breakdown, Shop Metal Stock card | `/` | `sale:read`; card `shop_metal:read` |

The four permissions are Admin-only by default. Values (exchange value, Purchase Value) are sent only with `sale:view_cost`.

## 2. Exchange items and statuses

Exchange rows of active bills that are **not our product** (own products go back to stock at sale time) are listed by
bill date. Item status: `received` = **Awaiting Processing**; `processing` = **Processing Pending** (in an active Melting
entry or receipt); `processed` = **Processed** (melting confirmed, or every receipt line done). A bill whose exchange item
is no longer `received` cannot be cancelled (existing rule). An item can be in only one active entry (partial unique
index on the active line); cancelling an entry releases its items to Awaiting Processing, and the entry is kept as history.

## 3. Melting

1. Select items → **Melt selected**: entry `ML<fy>-nnnn`, status Pending, totals of the items (Gross Wt is the basis).
2. **Process**: enter the **Recovered Pure Weight** (authoritative; Melting % = round3(pure × 100 / gross)) or the
   Melting % (pure = round3(gross × % / 100)); half-up; 0 < pure ≤ gross. Loss = gross − pure, shown in grams.
   Example: gross 5.000 g, recovered 4.350 g → 87.000 %, loss 0.650 g.
3. Processing adds the recovered pure weight to the Shop Metal Stock in the same transaction; items → Processed.
4. Cancel: a Pending entry at any time; a Processed entry only if taking its metal back leaves the stock ≥ 0 (a reversal
   movement is written). Reason required.

## 4. Old Silver Receipt (retagging)

1. Select items → **Retag selected**: receipt `OS<fy>-nnnn`, one line per item, with the original bill reference.
2. **Tag pieces** per line: gross weight per piece (≤ what is left on the line), Sale MC (/gm; 0 only with a Sale Value),
   optional Sale Value, Category / Subcategory (default from the item) and Section. Purity comes from the item and must
   exist in the Purity master for the product type (the Tag Number needs it); otherwise the request is refused with a
   message to add it under Products → Master Data → Purity. Idempotency-Key per request.
3. Pieces: `products.old_silver_line_id` set, Purchase ID = the receipt number, no dealer, no purchase line, purchase rate =
   the exchange rate per gram, MC and wastage 0. They can never be returned to a dealer (Purchase Return refuses them).
4. **Costing** reuses the exact allocation (`inventory/costing.py`): an open line gives each piece
   `PV_i = round2(S × W≤i / L) − round2(S × W<i / L)` with S = the item's exchange value and L = its gross weight.
   Example: 704.25 over 5.000 g, two 2.500 g pieces → 352.13 + 352.12. **Close line** (reason, at least one piece) when
   the rest will not be tagged: the in-stock pieces then share S minus the kept values of sold or fixed pieces. A void
   on a closed line re-shares; a void on an open line reopens the receipt.
5. A line is done when closed or fully tagged; when all lines are done the receipt is Completed and its items Processed.
6. Cancel: only while none of its pieces is tagged (voided pieces do not count); items are released.

## 5. Shop Metal Stock

- One balance in **pure grams (100 %)**, no FIFO; `shop_metal_stock` single row (lock target, taken last) and
  append-only `shop_metal_movements` (signed pure weight, gross and purity kept, `balance_after`, `reverses_id`, reason,
  user). The balance can never go below 0: any write that would make it negative is refused and nothing is saved.
- **Activation** = the time of the migration (`activated_at`). Opening stock is set once (Admin, reason), then audited
  additions / reductions (pure, or gross + purity → pure round3 half-up).
- **Dealer Transactions** created after activation move metal atomically with the ledger: Pay metal → −pure (refused when
  the stock is short), Receive metal → +pure. An edit that leaves the metal rows unchanged (remark-only, financial-only)
  moves nothing; a metal change reverses the open movements and posts the new ones; a cancel reverses them (refused if a
  received metal has already left the stock). Cash conversions are not metal. Transactions created before activation never
  move metal, also when edited or cancelled; a real physical difference is entered as an adjustment.
- Sources: Opening, Adjustment, Melting, Dealer Transaction. The movements list filters by source and date.
