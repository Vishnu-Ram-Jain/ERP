# Reporting and Expenses (Phase 1, ERP-DEV-088)

Owner approval 2026-12-18 (plan, four-table migration, permissions, seven decisions with clarifications).
Migration `c4f8a2e6d9b1`. Code: `backend/app/modules/expenses/`, `backend/app/modules/reports/`,
`frontend/src/features/expenses/`, `frontend/src/features/reports/`. Tests: `test_expenses.py`, `test_reports.py`,
`test_reporting_expenses_migration.py`, `expenseRules.test.ts`, `reportRules.test.ts`.

## 1. Menus and permissions

| Menu | Screen | Permission (backend-enforced; exports come from the same API responses) |
|---|---|---|
| Expenses | Expenses (list, Add / Edit / Cancel, receipt) | list and detail `expense:read`; add `expense:create`; edit `expense:edit`; cancel `expense:cancel`; receipt upload `expense:create` or `expense:edit` |
| Expenses | Expense Categories (categories, subcategories) | read: any expense permission; add / edit / deactivate `expense_meta:manage` |
| Reports | Sales Report | `sale:read` |
| Reports | Purchase Report | `purchase:read`; the Purchase Returns section only with `purchase_return:read` |
| Reports | Dealer Ledger | `dealer:read` |
| Reports | Expense Report | `expense:read` |
| Reports | Profit & Loss | `report:profit_loss` (it contains purchase cost) |
| Reports | Day Book | "Coming soon": first Phase 2 report, needs its own approval |

The six new permissions are Admin-only by default (`python -m app.seed` adds them).

## 2. Expense rules (backend `expenses/service.py`, mirrored in `expenseRules.ts`)

- An expense is an operating cost: **positive and fully paid** when entered. Payments: 1–6 rows, modes Cash, UPI,
  Debit Card, Credit Card, Bank Transfer, Cheque, each mode once, each > 0, an optional reference; their sum equals the
  amount **exactly** (2 dp, ROUND_HALF_UP). No dues, no GST / ITC (pending the auditor); the supplier bill no is kept.
- Category required and active; subcategory optional, must belong to the category and be active. An expense keeps an
  inactive category / subcategory it already uses. Categories and subcategories are deactivated, never deleted; a
  subcategory in use cannot move to another category. Names are unique (any case; subcategories within a category).
- Expense date: not after the shop's business date. Number `EXP` + FY + `-` + 5 digits (e.g. `EXP2627-00001`),
  allocated under the branch lock; never reused.
- `Idempotency-Key` required on Add: a retry returns the same expense (200); the same key with another body is 409.
- Edit: the current `version` and a reason (≥ 5 characters); version + 1, the new version's payments are new rows
  (earlier versions' rows kept). "Nothing was changed" is refused. Cancel: version and reason; the row is kept and
  counts in no total. Cancelled expenses cannot be edited or get a receipt. Every change is in the audit log, shown
  as the expense's history (field-by-field before → after).
- Receipt: one image (re-encoded) or PDF through the existing secure upload; replacing one needs a reason.
- Purchases, Dealer Transactions (dealer settlements) and customer refunds are **never** entered as expenses.

## 3. Reports (backend `reports/service.py`)

Period: From ≤ To ≤ today, at most 366 days (the dashboard's check). Presets: Today, This month, Last month, This FY.

- **Sales**: revenue of active bills **by bill date** (their current figures after any edit; a cancelled bill counts
  nothing): bills, subtotal, discount, net sales excluding GST, CGST / SGST / IGST, bill total, exchange applied, net
  payable; by day or month; by category; by employee. **Collections** are a separate section: money received and
  refunded by **payment date** on any bill, by mode (the dashboard's calculation).
- **Purchases**: posted purchases by transaction date (the dashboard's figures): totals, by business model, by dealer,
  daily. Historical purchases are counted and weighed but not valued. **Purchase Returns** are shown separately
  (active notes by return date: pieces, weights, original Purchase Value, value and metal the dealer owes); never netted.
- **Dealer Ledger**: every dealer with a balance or entries: brought forward, period Dr / Cr and closing for value and
  metal, from the same ledger, posting dates and signs as Dealer Details → Transactions (+ Cr = the shop owes).
- **Expenses**: active expenses by expense date: by category and subcategory, by month, by payment mode.
- **Profit & Loss** (management report, not statutory):
  - Net sales = Σ taxable value (excluding GST) of active bills dated in the period.
  - A bill is **complete-cost** when every active item has a recorded Purchase Value > 0 and no item was taken back
    earlier as our own product (ERP-DEV-077: its cost is still from its first purchase). Other bills are listed with
    their affected items and reasons, **left out of the profit and never costed at 0**, with an incomplete-profit
    warning.
  - Gross profit = Σ (taxable value − Purchase Value) of complete-cost bills; margin = gross profit / their net sales.
  - Net profit = gross profit − active expenses dated in the period (by category).
  - Exchange (old silver and own products) reduces what the customer pays, not the sales; the silver is stock under
    the approved stock rules. Own-product take-backs in the period are disclosed (count and value), not income or loss.
  - Out of scope (stated on the page): a money value for melting loss, stock valuation adjustments, opening / closing
    stock, depreciation, statutory accounts. Edits and cancellations of earlier bills change those earlier periods.

Worked example (test `test_profit_and_loss`): bills A (cost 600), B (cost unknown), C (first sale of a piece, cost
1,135.32), D (exchange bill selling a piece costing 1,500 and taking C's piece back), E (C's piece sold again). Net
sales = A+B+C+D+E; known-cost bills A, C, D; gross profit = (A+C+D) − 3,235.32; B ("Cost unknown") and E
(ERP-DEV-077) are listed; an expense of 250 reduces net profit by 250; cancelling A removes 600 of cost.

## 4. Excel

Every report section and the Expenses list ("Download Page" / "Download All", the list's filters) download Excel
through the existing `listExport` helpers, from data the API already authorised.
