# Reporting and Expenses (Phase 1 ERP-DEV-088, Phase 2 ERP-DEV-089)

Owner approval 2026-12-18 (plan, four-table migration, permissions, seven decisions with clarifications).
Migration `c4f8a2e6d9b1`. Code: `backend/app/modules/expenses/`, `backend/app/modules/reports/`,
`frontend/src/features/expenses/`, `frontend/src/features/reports/`. Tests: `test_expenses.py`, `test_reports.py`,
`test_reporting_expenses_migration.py`, `expenseRules.test.ts`, `reportRules.test.ts`.

Phase 2 and the Phase 1 corrections (owner's consolidated specification, 2026-12-19): **no schema change, no new
permission**. Code: `reports/daybook.py`, `outstanding.py`, `stock.py`, `details.py`, `registers.py`,
`frontend/src/features/reports/ReportsPhase2Pages.tsx`, `reportKit.tsx`. Tests: `test_reports_phase2.py`.

## 1. Menus and permissions

| Menu | Screen | Permission (backend-enforced; exports come from the same API responses) |
|---|---|---|
| Expenses | Expenses (list, Add / Edit / Cancel, receipt) | list and detail `expense:read`; add `expense:create`; edit `expense:edit`; cancel `expense:cancel`; receipt upload `expense:create` or `expense:edit` |
| Expenses | Expense Categories (categories, subcategories) | read: any expense permission; add / edit / deactivate `expense_meta:manage` |
| Reports → Financial | Profit & Loss | `report:profit_loss` (it contains purchase cost) |
| Reports → Financial | Day Book | each **source** needs its own read permission: sales `sale:read`, Dealer Transactions `dealer_transaction:read`, Cash and Carry purchases `purchase:read`, expenses `expense:read`; any one opens the report, the others are left out of rows and totals and named on screen |
| Reports → Financial | Expense Report | `expense:read` |
| Reports → Sales | Sales Report (summary + bill rows) | `sale:read`; Purchase Value and markup columns / totals only with `sale:view_cost` |
| Reports → Sales | Employee Sales | `sale:read`; gross profit only with `sale:view_cost` |
| Reports → Sales | Customer Outstanding | `sale:read` |
| Reports → Purchase and Dealer | Purchase Report (summary + purchase rows) | `purchase:read`; the Purchase Returns tab only with `purchase_return:read` |
| Reports → Purchase and Dealer | Dealer Ledger, Dealer Outstanding | `dealer:read` |
| Reports → Inventory | Stock Report, Stock Ageing | `inventory:read`; values and markup only with `sale:view_cost` |
| Reports → Inventory | Old Silver Register | `old_silver:read`; exchange values and receipt costs only with `sale:view_cost` |
| Reports → Inventory | Shop Metal Stock Report | `shop_metal:read` |

The Expenses menu has Expenses, Expense Category and Expense Subcategory (the configuration page's two tabs).

Default categories (owner 2026-12-20, `app/seed.py` `EXPENSE_CATEGORIES`): Establishment, Employee Expenses, Marketing,
Operational Expenses, Maintenance, Professional Fees, IT Expenses, Bank Charges, Miscellaneous, each with its
subcategories. The seed adds only names that are missing (any case) and never changes or reactivates existing ones.
The six new permissions are Admin-only by default (`python -m app.seed` adds them).

## 2. Expense rules (backend `expenses/service.py`, mirrored in `expenseRules.ts`)

- An expense is an operating cost: **positive and fully paid** when entered. Payments: 1–6 rows, modes Cash, UPI,
  Debit Card, Credit Card, Bank Transfer, Cheque, each mode once, each > 0, an optional reference; their sum equals the
  amount **exactly** (2 dp, ROUND_HALF_UP). No dues, no GST / ITC (pending the auditor); the supplier bill no is kept.
- Category required and active; subcategory **required** (owner 2026-12-20, ERP-DEV-091; older expenses without one
  must get one when edited), must belong to the category and be active. An expense keeps an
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

Period: From ≤ To ≤ today, at most 366 days (the dashboard's check). Presets: Today, Yesterday, This week (Monday to
today, the dashboard's week), This month, Last month, This FY; any other range shows as Custom. Default This month;
Day Book defaults to Today. Outstanding and stock reports are the **current position** (no as-of date: the ledgers can
be rebuilt for a past date, open items and stock status cannot).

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
  - Gross profit = Σ (taxable value − Purchase Value − GST in cost) of complete-cost bills; margin = gross profit / their net sales.
  - Net profit = gross profit − GST not recoverable − GST interest and late fee (of returns filed in the period) − active expenses dated in the period (by category) − gifts given − scheme
    costs. Expenses are without the GST that can still be claimed (GST Phase 2, [GST_MODULE.md §7.4](GST_MODULE.md)); a list shows
    every amount of GST in the figures.
  - Exchange (old silver and own products) reduces what the customer pays, not the sales; the silver is stock under
    the approved stock rules. Own-product take-backs in the period are disclosed (count and value), not income or loss.
  - Out of scope (stated on the page): a money value for melting loss, stock valuation adjustments, opening / closing
    stock, depreciation, statutory accounts. Edits and cancellations of earlier bills change those earlier periods.

Worked example (test `test_profit_and_loss`): bills A (cost 600), B (cost unknown), C (first sale of a piece, cost
1,135.32), D (exchange bill selling a piece costing 1,500 and taking C's piece back), E (C's piece sold again). Net
sales = A+B+C+D+E; known-cost bills A, C, D; gross profit = (A+C+D) − 3,235.32; B ("Cost unknown") and E
(ERP-DEV-077) are listed; an expense of 250 reduces net profit by 250; cancelling A removes 600 of cost.

Phase 1 additions (2026-12-19): the Sales report takes the bill filters below and adds pieces, gross sales, Customer
Balance used, payments / refunds / net payments, customer and dealer-sale outstanding on these bills, pending delivery,
and breakdowns by customer vs dealer, product type, subcategory and section (from the bills' active items: line value
after line discounts, before bill discounts, excluding GST; a bill with items in several groups is in each). Purchase
report: totals of every matching purchase (pcs, MC, GST, Cash and Carry vs Credit), by month, product type, category
and subcategory (from active lines; line value only for settlement-rule purchases). Dealer Ledger: a dealer filter and
the **current** balance (opening + whole ledger) beside the period closing; one dealer's entries with running balances
are Dealer Details → Transactions. Expense report: % of total, by Paid To, a link to the Expenses list with the period
and category. Profit & Loss: gross sales and discounts above net sales, **operating margin = net operating profit /
known-cost net sales** (none when there are no known-cost sales), a monthly trend (same rules per month), and gross
profit by item category on known-cost bills (line value − Purchase Value; bill discounts are not spread, stated on
screen).

## 4. Excel, print and paged detail

Summary tables download Excel from what is shown. Detail tables (bills, purchases, returns, Day Book entries,
outstanding customers / bills, stock pieces, exchange items, metal movements) are paged on the server (50 / 200 / 500 /
1,000 / 2,000) with the column chooser, Download Page / Download All (every matching row, page by page, the same
filters) and Print. Totals always cover every matching row, not the page. Charts are CSS bars (no chart library).

## 5. Phase 2 reports (ERP-DEV-089, owner 2026-12-19)

- **Sale bill filters** (Sales report, bill rows, Employee Sales): customer vs dealer, customer, dealer, employee (or
  Unassigned), product type, category, subcategory, section, payment status, delivery status, active / cancelled,
  bill no, tag, search. Item filters keep the bills that have such an active item.
- **Day Book**: money by the date it moved. In: sale payments, customer collections, exchange payouts returned
  (`paid_back`), Dealer Transaction **Receive** money. Out: customer refunds, exchange excess paid out, Dealer
  Transaction **Pay** money (current version of active transactions), Cash and Carry purchase payments (posted, by
  transaction date), expense payments (current version of active expenses), GST paid to the government (`gst:read`). Customer Balance, exchange, metal and
  credit purchases are not money and are not listed. Filters: source, mode, in / out, search. Totals by mode and by
  source; with mode Cash the net is the **net cash movement** (no opening cash: no cash balance is recorded).
- **Customer Outstanding**: receivable = Σ amount due of active customer bills; credit = net ledger balance +
  receivable, shown only when > 0 (the Customer Balance the shop holds); the two are never netted. A negative credit
  means the ledger and the bills disagree and the customer is flagged. Ageing by due date: Not yet due, 1–30, 31–60,
  61–90, over 90 days overdue, No due date. A bills tab lists every bill due with its bucket.
- **Dealer Outstanding**: per dealer, the ledger balance (value and metal) and the open items of the Dealer
  Transaction screen (opening, credit purchases, dealer sale bills) with original, settled, returned and remaining;
  due date = purchase credit date / bill due date. Payable (+Cr) and receivable (−Dr) are totalled apart; the net is
  shown separately. **Unexplained** = balance − Σ remaining (should be 0; flagged when not).
- **Stock**: pieces `in_stock` now (the dashboard's count and weights), source = own product taken back /
  old-silver retag / purchase / non-tag. **Recorded value** = Σ Purchase Value > 0; pieces without one are counted as
  cost unknown, never valued at 0. Indicative metal value at today's rate per purity and expected markup are the
  dashboard's rules. Separate components, never added to the pieces: purchase pieces / weight not yet tagged (less
  untagged returns), open receipt weight not yet tagged, old silver awaiting processing, melting pending, Shop Metal
  balance. Groups by product type, category, subcategory, section, purity, dealer, source.
- **Stock Ageing**: age = today − inward date (purchase transaction date, old-silver receipt date, or the date a piece
  was taken back into stock); buckets 0–30, 31–60, 61–90, 91–180, 181–365, over 365 days, unknown age; overall and by
  category, with % of pieces.
- **Old Silver Register**: exchange items of active bills dated in the period (own products and other old silver),
  status (awaiting, in a receipt, processed, back in stock) and receipt / melting reference; receipts with tagged and
  pending weight and allocated / remaining cost; meltings with recovered pure weight and loss.
- **Shop Metal Stock Report**: brought forward, in, out, adjustments, closing (pure grams) and every movement with a
  running balance over all movements (stated when a source filter is applied).
- **Employee Sales**: by the employee saved on each bill (Unassigned when none): bills, items, gross sales,
  discount, net sales, bill total, average bill (net sales / bills), weights, items removed in edits; gross profit
  only for bills whose every item has a known cost (the P&L rule).

## 5.1 Savings Scheme reports and P&L lines (owner 2026-12-23)

Reports → Savings Scheme (`report:scheme`, `GET /reports/scheme/*`): Collections, Active Schemes, Pending
Instalments, Maturity Due, Closures, Disbursement Register, Unused Disbursements, Gift Register, Employee
Performance, Scheme Liability (as of a date). Profit & Loss: scheme benefits, Weight rate difference and rounding,
each shown apart and taken from the net profit and the monthly trend; collections are never revenue. Detail:
[SAVINGS_SCHEME.md §7](SAVINGS_SCHEME.md).

**Gifts given** (GST Phase 1B, owner 2026-12-26, D3): silver pieces from stock given away, at Purchase Value, on the day given, as
their own line below the expenses and in the monthly trend. A piece without a Purchase Value makes the profit incomplete, with a
warning. Bought gift articles are expenses already and are not counted again.

**Stock lost in transfer** (ERP-DEV-099, owner 2026-12-28): goods written off on the way between two branches, at their cost and on
the day of the write-off, as their own line after Gifts given; a loss taken back is a minus on its own day. Pure silver has no rupee
value in the ERP and is lost in grams only. GST of lost goods that cannot be claimed is part of the line. The line is shown only
when there is such a loss.

**By branch:** which branch each figure belongs to, and the report *For other branches*, are in [INSTANCES_AND_BRANCHES](INSTANCES_AND_BRANCHES.md) §8.

## 6. Limitations and open points

- **Repair bills** (ERP-DEV-095): the Amount Charged excluding GST is revenue with no cost of goods; the Sales report bill
  rows have a Repair charge column (total in the totals row); category-type breakdowns show it as **"Repair Services"**
  (no category, piece or stock). Day Book names repair advances "Repair advance" (once, when received; applying them to
  the bill adds no receipt).
- **Expense Remarks** (spec §4) is not a separate field: it needs a migration (owner approval). Description is used.
- P&L treats a Purchase Value of 0 as unknown (the approved rule), so a genuinely free item cannot be told apart.
- Day Book has no opening / closing cash: the balance of a drawer is the Cash Book ([INSTANCES_AND_BRANCHES](INSTANCES_AND_BRANCHES.md) §6); Day Book money includes exchange payouts and
  payouts returned, which the dashboard's Payments by mode leaves out.
- Outstanding and stock are current-position reports; GST reports are Phase 1B of the GST module (ERP-DEV-080, [GST_MODULE.md](GST_MODULE.md)).
- **Owner's review 2026-12-20 (ERP-DEV-091)**, no schema change:
  - **Printed reports**: every Print and PDF carries the shop header (name, address, GSTIN of Bill Print
    Configuration, `GET /reports/shop-header`, any signed-in user; `has_logo` and `GET /reports/shop-header/logo` give the invoice logo, image only, to receipts and vouchers), the title, the period or filters and the print
    time (`core/printDocument.ts`, `core/printWindow.ts`). **PDF** = the same document saved from the browser's print
    dialog ("Save as PDF"; owner's choice, no PDF library). Every Excel download (report sections, paged tables,
    Expenses, Rate History) has a PDF beside it.
  - Stock: the Purity group has a **Product type** column (two types can share 92.5); Known / Recorded value read
    **Purchase value**; a piece retagged from old silver shows **Exchange** for its dealer (Inventory, Asset details,
    Stock report and its Dealer group; the piece keeps no dealer). A returned shop piece (own-product exchange) goes
    back to stock as the same piece and keeps its own dealer.
  - Old Silver Register receipts: Cost → **Exchange value**, Pending → **Tag pending**, Allocated → **Tagged value**,
    Remaining → **Untagged value**.
  - Purchase Report: Purchase value / Gross value → **Purchase Value with MC** (the figure is unchanged).
  - Customer Outstanding: with "Customers with credit", the second tab is **Credit details**: the open (not reversed)
    credit entries of the customers holding credit (exchange credit, kept on cancel / edit, Customer Balance used)
    (`GET /reports/customer-outstanding/credits`, `sale:read`).
  - Expenses list: **Date Entered** (first) and **Expense Date** columns; a gear menu (View, Edit, Cancel) on each row.
  - **Sorting on every table** (owner's second review, same day): a header click sorts any column, both ways,
    empty cells last. Every server-paged table sorts **on the server** (owner's implementation review, same day):
    lists, report detail tables, the dealer Transactions tab, Expenses, Shop Metal Stock and the Old Silver lists.
    The server filters, sorts, then pages, with a unique tie-break, so pages and Download All cover every row once in
    order (`common/list_query`; standard in ARCHITECTURE §6). Purchase Value, Markup, Purchase MC and Exchange value
    sort only for `sale:view_cost`. Totals, running balances (dealer ledger, Shop Metal) and stored balances are
    computed apart from the sort. Exception: Purchase report "Outstanding value / metal" (from the Dealer Transaction
    outstanding service) reads the matching purchases to sort (backlog ERP-DEV-092).
    Small tables and report summaries that hold all their rows sort in place (`components/SortableTable.tsx`).
    Data-entry grids and the Ledger Account statement keep the document's order.
  - **Row actions = a gear** at the far left of each row (the first column, kept in view) (header: a gear in place of "Action"; `components/RowActions`)
    on every list, Expenses, the product masters, expense categories and the Old Silver lists.
  - Retagged old silver shows **Exchange** as its dealer; Purchase report label **Purchase Value with MC**.
  - Menu: Rates (Silver Rate) and HR (Employee Details) moved under **Settings**; routes and permissions unchanged.
  - **Dealer Ledger Account** (point 7, Reports → Purchase and Dealer, `dealer:read`; owner's example: a vendor's
    statement): one dealer, one financial year (1 April to 31 March; the current one to today), opening balance
    brought forward from earlier years, every ledger entry with To (Debit) / By (Credit), Vch Type (Purchase,
    Receipt / Payment for Dealer Transactions, Sales, Purchase Return) and Vch No., column totals, the closing balance
    on the side that balances the account, grand totals; metal (pure g) in its own columns when the dealer has any.
    Same entries and posting dates as Dealer Details → Transactions (`reports/statement.py` over `dealers/history.py`;
    information rows left out). Print, PDF and Excel; each Dealer Ledger row links to it.
- **Dealer Outstanding, bill credit** (ERP-DEV-090, owner 2026-12-19): credit a dealer sale bill left the dealer
  (money kept on a cancelled bill, an exchange excess kept as credit) is an open item ("Credit from bill …", column
  **Bill credit**), so Unexplained is 0 for every dealer
  ([DEALER_LEDGER_AND_ACCOUNTING.md §7.1](DEALER_LEDGER_AND_ACCOUNTING.md)).
