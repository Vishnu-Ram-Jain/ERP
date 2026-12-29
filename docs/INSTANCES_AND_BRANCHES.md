# Instances and branches (ERP-DEV-099)

Approved by the owner on 2026-12-28 (architecture, database design version 2, safeguards S1–S3). Built on the branch
`feature/multi-instance-multi-branch` in nine checkpoints and one pull request (PR #95, merged into the integration branch on
2026-12-29). Corrected after the owner's acceptance test (2026-12-29). Not released.

| Word | Meaning |
|---|---|
| Instance | A complete ERP of its own: own address, database, logins, files and settings. **Main** and **Secondary** share nothing |
| Branch | A shop inside one instance. Customers, dealers, prices and rules are shared; stock, cash and documents belong to a branch |

## 1. Who the instance is (`app/modules/instance/identity.py`)

- `INSTANCE_LETTER` (empty for Main, else B, C or D), `INSTANCE_NAME` and `INSTANCE_UID` are server settings. The setup
  (`python -m app.seed`) writes them once into `instance_identity`, with the range of Tag Numbers. The database refuses any
  later change.
- At every start the settings are compared with the database. On a difference **the ERP does not start**, so a backup of
  one instance restored into the other is never used by mistake.
- **A new ERP starts without product master data** (owner 2026-12-29): no product types, purities, metal standards, categories,
  subcategories, specifications, labels, sections, floors or weight ranges. The setup enters only HSN codes, GST rates, taxes,
  permissions, roles, the branch, the first login, general lookups and expense categories. An existing ERP keeps everything, and
  an update never brings back an entry that was renamed or removed. Empty lists say where the first entry is made.
- Extending a used-up range of Tag Numbers is a migration, never a setting.

| Instance | Letter | Tag Numbers (with check digit) |
|---|---|---|
| Main | none | 10000008 – 19999994 |
| Secondary | B | 20000006 – 29999992 |
| next two | C, D | 30000004 – 39999990, 40000002 – 49999998 |

A valid Tag Number of another range is answered with "belongs to the ERP with the letter B".

## 2. Numbers (`app/modules/instance/numbers.py`)

One row of `number_series` for each kind, branch and financial year. `issue` adds 1 in the caller's save, in one statement;
the row stays locked until the save ends. Two saves never get the same number, and a failed save gives its number back.
**It is the last lock of a save.** Customers, dealers, employees and coupon lots have one series for the whole instance.

| Number | Main, branch 01 | Main, branch 02 | Secondary, branch 01 |
|---|---|---|---|
| Bill and invoice | S2627-00001 | S2627-02-00001 | BS2627-00001 |
| Purchase, Dealer Transaction, Purchase Return | Y2627AMA0001, DT…, PR… | Y2627-02-AMA0001 | BY2627AMA0001 |
| Order, expense | O2627-00001, EXP… | O2627-02-00001 | BO2627-00001 |
| Melting, Old Silver Receipt | ML2627-0001, OS… | ML2627-02-0001 | BML2627-0001 |
| Credit / Debit Note, Metal Invoice, Purchase Voucher, Self-Invoice | CN2627-00001 … | CN2627-02-00001 | BCN2627-00001 |
| Stock Transfer, Cash Transfer | ST2627-00001, CT… | ST2627-02-00001 | BST2627-00001 |
| Scheme receipt, payout | M2627CPY0001, M…DISB… | M2627-02-CPY0001 | B2627CPY0001 |
| Customer, dealer, employee | MCUST000001, MDLR…, M0926emp001 | same series | BCUST000001 |
| Coupon lot, coupon code, Chit ID | CL001 | same series | B in front |

- The year is the financial year of the document's date (Indian time), never of the clock at the moment of saving. A document
  dated 31 March and saved on 1 April takes the next number of the old year.
- Tax documents and challans have at most 16 characters (the legal limit), so one branch can make 99,999 of a kind in a
  year; then the save is refused. Other numbers grow.
- Numbers issued before stay as they are. Migration `c1a7e4f9b2d6` starts each series from the highest number in use,
  cancelled documents and invoices added to older bills included.

## 3. Branches and who works where (`app/modules/branches/`)

**While one branch is in use, nothing is asked and nothing changes**: every login works there and the top bar shows its name.

- **Settings → Branches** (permission *Manage branches*): prepared → open → paused → closed. A prepared branch is only seen
  there, so its employees can be assigned first. A second branch opens only when every active login has a branch (its employee
  works in one) or the permission *All branches*. A new branch must be in the State of the GST registration.
- **Paused**: no new bill, order, purchase or chit; begun work can be finished (`service.new_work_id`). **Closed** (Admin
  only): refused while pieces, untagged goods, silver, old silver, open orders or repairs are there; afterwards nothing can be
  saved there. The only open branch can be neither. A branch is removed only when no record names it; its number is not reused.
- **Employees** have one branch, a default branch and any others (`employee_branches`; one taken away stays with
  `is_active` = no). Changing them needs *Manage branches*; whoever may add employees can add one to the branch they work in.
- **Employee lists** (owner 2026-12-29; `employees.service.working_in`): sales, orders, Savings Scheme and gifts offer and accept only
  the active employees who work in the chosen branch. A saved record keeps its employee. *Reports To* and report filters offer everybody.

**The branch of a request.** The browser sends `X-Branch` (an id, or `all`). `auth.deps.get_current_user` →
`branches.service.enter` compares it with the person's branches **at every request** and keeps the answer on the session. A
branch that is not theirs is a 403 with `details.branch = "not_allowed"`; the page then starts again in their own branch.
`GET /branches` and `/auth/*` always answer.

| Ask | For |
|---|---|
| `current_id(session)` | the branch in which this request saves; refused for `all` and for a closed branch |
| `new_work_id(session)` | the same for a new bill, order, purchase or chit; refused while paused |
| `seen(session)` | lists, figures, exports: the chosen branch, or all of the person's with `all` (permission *Consolidated reports*) |
| `own(session)` | opening one record: every branch of the person |

**The branch of a record** (`branches/stamp.py`). Nine money tables, both ledgers, the events of bills, orders and schemes,
gifts, GST documents and metal movements carry `branch_id` (`OfBranchMixin`). It is written when the row is saved: the branch
where the person works, never the one of the bill; for a reversal, the one of the entry it takes back. The database refuses a
later change. **A new table of this kind uses the mixin and joins the list in `stamp.py`; a test compares the two.** Without a
person (a job, the setup) the only branch is used; with two, the code must name it.

**Browser** (`frontend/src/core/branch.ts`). Each tab keeps its own branch, so a bill open in one tab never moves to the
branch chosen in another. The branch is part of every query's key: the figures of two branches never mix. A change starts the
page again and asks first on a form. *All branches* is offered only on the dashboard and in reports.

**Settings of the whole shop** (GST, HSN, rates) take the lock of every branch, lowest id first (`gst.lock_branch`); a bill
takes only its own.

## 4. What each person sees and may change

**One record** (`branches/guard.py`, asked once per request after the login). Every address with an id has a rule there: the
table and column that say whose record it is, or *shared*. **A new address without a rule stops with an error, and
`tests/test_branch_guard.py` fails.**

| The record belongs to | Reading | Changing |
|---|---|---|
| the branch the person works in | yes | yes |
| another branch of the person | yes | 409: "This belongs to X. Choose X at the top of the page to change it." |
| a branch that is not theirs | the same 404 as an id that does not exist | the same 404 |

A GST document also opens with *GST: read*, since the registration is one for all branches.

**Lists, look-ups, exports**: `branches.service.shown(session, column)` in the query. A row found some other way:
`known(session, row)`. Goods or documents of another branch named inside a form are refused with the branch's name when the
person also works there, and as unknown otherwise. **A piece of another branch is never sold, returned, tagged or linked: it
comes with a Stock Transfer first.**

**Shared by all branches**: customers, dealers, prices, rates, coupons, chits, GST registration and months. The balance history
of a customer or a dealer shows every branch's entries with date, number, amount and branch; a document of a branch that is not
the person's cannot be opened from there.

**Coupons** can be used at every branch, unless the lot was made "only at" the branch where it was generated.

**Printing.** Invoices, receipts, return notes and reports of a branch that has its own address (Settings → Branches) print that
address and phone; otherwise those of Bill Print Configuration. Name, brand and GSTIN are always the shop's. GST invoices, notes
and other GST documents print the registered trade name and GSTIN with the **issuing branch's address only**; a branch without an
address prints the registered one (owner 2026-12-29). A saved document keeps the address it was saved with. *Invoices are printed on* chooses letterhead or plain paper for one branch.


## 5. Stock Transfer (`app/modules/transfers/`)

The menu item *Products → Stock Transfer* is shown only while the shop has more than one branch. Permissions
`stock_transfer:read / request / dispatch / receive / call_back / settle`; the upgrade gives them to nobody (Admin has all).

| Step | What happens |
|---|---|
| Request | The receiving branch says what it needs. No stock changes. It stands under *To receive* there, as *Asked for* and then *Being prepared*, and under *To send* at the other branch. The number beside *To receive* counts only goods that were sent |
| Draft | The sender scans tags and picks untagged goods (the Purchase IDs with goods left at that branch are suggested), pure silver, old silver or a customer's repair item. No stock changes |
| Dispatch | Number `ST…`, challan, and the goods are *on the way*: in no branch's stock, not to be sold, returned, tagged or voided |
| Receive | Pieces are scanned; the rest is counted and weighed. What was not counted stays on the way |
| 1. Call back, 2. Take back | The other branch can no longer receive. The goods are stock of the sender again **only after they were counted there** |
| Settle (Admin) | *Accept scale difference*, *Write off as lost*, *Found again*, *Settle* a customer's lost item |

- **Origin never changes**: Purchase ID, line, dealer, cost, weight and Tag Number of a piece stay; the dealer's balance is not
  touched. `balances.py` counts one purchase line in every branch: pieces and grams bought = in stock + on the way + tagged +
  returned + lost + scale difference. A purchase line may not be amended below what is used in all branches, and a purchase is
  cancelled only when everything is back untagged.
- **Scales** (S1): limit 0.1 % of the weight sent, at least 0.050 g, at most 1.000 g; the measured weight is always kept on
  the event. Short: the measured weight becomes stock, the rest waits to be found, accepted (within the limit) or written off.
  Over within the limit: only the weight sent becomes stock. Over beyond the limit: refused.
- **Challan** (S2): a delivery challan without GST, two A4 copies, saved at the dispatch and never changed. Value (owner
  2026-12-29, replaces weight × rate): a **tagged piece** its Sale Value as on the Add Sale screen, before discount and GST, and refused
  when it cannot be priced; **untagged goods** pure weight with the purchase's wastage × the 99.9 rate of the day + their share of the
  purchase's making charge (100 g, 60 % + 5 %, 10 per gram, rate 155.60: 65 × 155.60 + 1,000 = 11,114.00); **old and pure silver**
  by purity only; goods without a weight the value typed by the sender. Never dealer or cost: the screen shows the purchase cost
  beside it, *not printed*. A challan already sent keeps its values.
- **Loss**: at the cost of the goods, on the sending branch, in Profit & Loss (*Stock lost in transfer*). *Found again* takes it back
  and the goods are on the way again, never directly in stock.
- **Customer's repair item** (S3): never stock and never a loss of stock. A lost one is closed with the compensation paid (an
  expense of the paying branch, category *Customer compensation*) or a reason why nothing was paid. Cancelling that expense opens it again.
- **Check stock** (`GET /api/stock-transfers/check`, Admin): compares every balance of all branches and lists only what is wrong.
- **Once only**: every step has an `Idempotency-Key`, the version of the transfer and its row lock; the locks are taken in the order
  of [ARCHITECTURE.md](ARCHITECTURE.md).

## 6. Cash Book and Cash Transfer (`app/modules/cash_book/`)

*Reports → Cash Book* is the drawer of **one branch**; *Reports → Cash Transfer* is shown only while the shop has more than one
branch. Permissions `cash_book:read / count / settle` and `cash_transfer:read / send / receive / call_back / settle`; the upgrade gives
them to nobody (Admin has all).

**Cash now = opening + received − paid ± other branches ± bank ± owner's money ± accepted differences** (`balance.py`). Received and
paid are read from the payments of every module, the same rows as the Day Book (`reports/daybook.py`), by the branch that took or paid
the money. Nothing is entered twice, and the cash of all branches is the cash of the Day Book. Only the mode *Cash* counts; the
other modes are listed beside it.

| Rule | |
|---|---|
| Opening | Entered once for each branch: the cash at the start of that day, before the first payment. Before it there is no balance. A correction is a reversal and a new entry with a reason |
| Below zero | A warning in the Cash Book and on the dashboard. Billing and payments are never stopped |
| Bank and owner's money | Entered by hand, never changed: *Take back* writes the opposite entry on the same day, with a reason |
| Count | Of today only. Expected, counted and difference are kept as they were; a difference needs a reason. The balance does not change |
| Accept a difference | Only the **newest** count, and **once** (unique index on the count). What was entered on a later day for the counted day is taken into account first. When anything else changed after the count, the drawer is counted again. Not in Profit & Loss |

**Cash Transfer** (number `CT…`): sent money leaves the drawer at once and is *on the way* until the other branch has counted it; a part
may arrive first. It is never cancelled: the sender calls it back, and it is in the drawer again only after it was counted there. What is
never found is closed as a cash difference with a reason, shown beside the Cash Book, not in it; *Found again* puts it back on the way. Cash
needs the opening cash of both branches and is refused when the drawer does not have it, on the day of the transfer and on every day
after it. A bank, UPI, card or cheque transfer goes the same way, needs a reference and never changes a drawer. The Day Book shows both
sides as *Money between branches*, so a transfer that arrived adds up to zero.

A branch is closed only when its drawer is at zero and no money is on the way.

## 7. Work across branches

One rule: **the sale stays with its bill's branch, the money with the branch that took it, the goods with the branch that holds
them.** Every such entry records the person and the branch where it was done; the record keeps its own branch. `test_across_branches.py`
has one test for each row.

| | At another branch |
|---|---|
| Collect the balance of a bill | Yes. Counted in the drawer of the branch that took it; the goods are handed over at the bill's branch. Person without the bill's branch: sees date, number, branch and amount (*Balance History* of the customer, or *Pending Payments → Collect a bill of any branch*), gets the receipt of that payment, cannot open the bill |
| Edit or cancel a bill | No. Only in the bill's branch, for Admin too |
| Exchange, buyback | Yes. All of it belongs to the branch of the new bill; an own piece taken back joins that branch's stock, and returns to its old branch when the exchange is cancelled |
| Order or repair: advance, cancellation with refund, delivery | Yes. The bill, the sale and the goods belong to the branch that delivers, each payment to the branch that took it; the order number stays. The piece or the item must be there (Stock Transfer first) |
| Order or repair: edit, start, tag, reserve, release | No. At the branch that booked it |
| Savings scheme: instalment, closure, payout, use on a bill | Yes. Receipt and payout numbers are those of the branch that did it |
| Dealer paid in money or silver; Purchase Return | Yes. One dealer balance, each entry with its branch; a piece is returned by the branch that holds it |
| Goods of another branch on a bill | No. Stock Transfer first |

*Product Orders → From other branches* lists the orders of other branches with a reserved piece, a repair item, a payment or a
delivery here (`orders/places.py`). *Inventory List → Other branches* (`stock:other_branches`, given to nobody by the upgrade) finds
a piece by tag or item and shows branch, weight, purity and whether it is free, never its cost (`inventory/elsewhere.py`). A bill of
another branch is refused for changes by `branches/guard.py`; the few allowed operations are named there (`everyone`, `anywhere`, `also`).

## 8. Reports, dashboard and Business Trends

Every figure uses `branches.seen` and the rule of §7. *All branches* needs `report:all_branches`. No calculation changed, and with one
branch every report looks as before. `test_branch_reports.py` proves for each report that the branches add up to All branches.

| Belongs to | Figures |
|---|---|
| The bill's branch | sales, discounts, GST, cost, profit, exchange, amounts due, ageing, employee sales |
| The branch that took or paid the money | Day Book, payments by mode, expenses, scheme receipts and refunds |
| The branch that holds or made the goods | stock, ageing, silver, purchases, returns, batches; goods lost on the way: the sender |
| The branch that enrolled the chit | active, pending and matured chits, liability. A closure's bonus: the branch that closed it |
| The whole shop, never divided | dealer balance and Dealer Outstanding, customer credit and net balance, interest and late fee of GSTR-3B (only in *All branches*; one branch says so on the Profit & Loss) |

- GST that became a cost follows its expense, gift, transfer or bill, else the supplier's document (`gst_costs._cost_branch`).
- The dealer ledger adds *Entries by branch*: parts of the one balance, not something to pay.
- A document of a branch that is not the person's is named, not linked.
- With several branches the title says the branch or *All branches*, on screen, in print, in the PDF and in Excel (`reportTitle`).
- Business Trends and Forecast & Suggestions keep their figures per set of branches (a new branch has a forecast once it has its own weeks); a customer is new only on the first bill at any branch.
- *Reports → For other branches* (`reports/across.py`): money and silver a branch **collected** or **paid** for another one, with totals
  for each pair. Nothing is posted between branches; a Cash Transfer settles it.
- *Stock Transfer → Check branches* (`stock_transfer:settle`): pieces, weight and cost of all branches, on the way and written off against
  the shop, each purchase against its goods, and the money of every payment mode. The dashboard runs it once a day for the same people and
  shows only a difference. It also warns when a drawer is below zero.
