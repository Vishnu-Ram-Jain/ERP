# GST Phase 1B: detailed design

> **Changed on 2026-12-28** ([GST_MODULE.md §7.9](../GST_MODULE.md)): the accountant's list of §7 is answered and no longer in the program;
> "Exceptions" is "Open lines" with three kinds, and nothing waits for a written position.
>
> Design record of 2026-12-26. **Changed on 2026-12-27** ([GST_MODULE.md §7.8](../GST_MODULE.md)): silver jewellery is **7113**, not 711311; options have no
> start day; the options `job_work` and `metal_invoice_hsn` are gone.

**Approved by the owner on 2026-12-26 ("Final Design Approval and Start Changes"), decisions D1 to D5 included.** This is the
approved design text; every figure and number in it is invented. What was built, and where it differs, is in
[GST_MODULE.md](../GST_MODULE.md) §6. Merge, release, shop database, GST start date and Phase 2 each need their own approval.

## Summary

Phase 1B keeps your bills working as they do today and adds unchangeable tax documents behind them. Until the month ends, an edit makes a new revision of the same invoice. After that, Sale Edit and Cancel issue the Credit Note, Debit Note or new invoice by themselves, with no new question for the cashier.

- **GST menu:** five screens for the Admin and the accountant, on the existing report parts.
- **Database:** fourteen new tables and some added columns. No old record is changed.
- **Silver given to dealers:** one Metal Invoice and one new ledger line. The approved example still ends at **₹5,150**.
- **Silver received from dealers:** the full invoice with GST counts in the dealer’s account at once. Input credit waits for Phase 2.
- **Returns:** GSTR-1 working paper with every figure open to its documents. GSTR-3B stays provisional until Phase 2.
- **Safety:** nothing starts until you approve a start date.

### What you should know first

- **The law and the approved workflow differ in some places.** The most important is revising an invoice in the same month after giving it to a business buyer. Section 7 has one list of twenty points, with what each one blocks.
- **A Credit Note to an ordinary customer needs their address,** whatever the amount. The note is issued anyway, with a warning, and the month waits for the accountant’s review.
- **The shop release waits** for the five open Phase 1A confirmations. The start date also waits for twelve more points.
- **Your five decisions are included.** No business decision is left open.


## 1. Functional scope

Phase 1B adds the tax document layer on top of the bills, purchases and dealer entries that Mayuri 360 already has. Staff keep working on the same screens. The ERP writes the tax documents behind them, keeps them unchanged, and prepares the monthly figures for the accountant.

### What Phase 1B delivers

| Area | Delivered |
| --- | --- |
| Tax documents | A saved copy of every invoice, with its revisions; Credit Notes, Debit Notes and new invoices after the month ends |
| Dealers | Metal Invoice when silver is given; dealer Credit Note details on Purchase Returns; Self-Invoice, kept off by its setting |
| Internal documents | Purchase Voucher for old silver; one gift record for sales and schemes |
| Months | Month end, review, filing records, GSTR-1A corrections and a permanent lock |
| Returns | GSTR-1 working paper with drill-down; provisional GSTR-3B; reconciliation; Excel pack for the accountant |
| Access | Accountant role that can only read and export |

### What stays outside

| Item | Where it belongs |
| --- | --- |
| Input tax credit, GSTR-2B matching, 180-day reversal, blocked credit accounting, complete GSTR-3B | Phase 2 |
| GST on purchase returns taken off the dealer balance | Phase 2 |
| Expenses with GST | Phase 2 |
| Job work challans | Deferred; the setting stays off |
| Filing on the GST Portal from the ERP | Not planned |
| Bills with two tax rates | Not planned; the ERP warns and staff make two bills |
| E-invoice and e-way bill | Not needed at the shop’s turnover, by your answers |

### What it builds on

Phase 1A is in the integration branch (`15aacac`, migration `c7f2a9e4d1b8`). Phase 1B reuses its registration by date, HSN and SAC rates by date, purchase tax snapshot, state codes and import status. It is not released to the shop yet.

### Nothing happens before the start date

All of this stays asleep until you approve a **GST register start date**, always the first day of a month. Bills dated before it get no tax document, and none is created for them later. Test transactions are never turned into tax history.

### Where each of the 38 decisions is used

| Decisions | Subject | Section |
| --- | --- | --- |
| 1, 3, 8, 9, 11, 27 | Two layers, month end, notes through Edit and Cancel, reprints, tax type | 3 |
| 2, 5, 7, 25, 26, 28 | Release plan, start date, clean-up, imported bills | 1, 8, 9 |
| 4, 14, 15, 38 | GSTIN, place of supply, mixed rates, trade name | 3 |
| 6, 29 to 31, 37 | Purchase tax, dealers without GSTIN, silver as two sales, settings | 3, 4 |
| 10 | Number formats | 3, 4 |
| 12, 13 | Admin and Accountant | 5 |
| 16 to 18 | Buyback, repair advances, scheme payments | 3, 6, 7 |
| 19 to 22 | Expenses, GSTR-2B, credit, return GST | Phase 2, not designed here |
| 23, 24 | Cash and PAN project, closed item | Separate; not reopened |
| 32, 33 | One gift record, tagged gifts | 3, 4, 6 |
| 34, 35 | Job work | Deferred |
| 36 | Earlier-month bill dates refused | 3 |

## 2. Screens and navigation

One new GST menu with five screens covers everything in your list. Employees do not see it. The screens reuse the existing report parts: period bar, filters, sorting, paging, totals, Excel, PDF and branded print.

### GST menu

| Screen | What is on it | Covers from your list |
| --- | --- | --- |
| **Overview** | This month and last month: status, sales tax, documents issued, open problems, next filing dates | GST dashboard |
| **Registers** | One screen with tabs (below) | All registers |
| **Returns** | Tabs: GSTR-1, GSTR-3B (provisional). Each figure opens its documents. Button: Accountant pack | GSTR-1, GSTR-3B, exports |
| **Reconciliation** | Tabs: Checks, Exceptions, For the Accountant | Reconciliation and exceptions |
| **Periods** | One row per month with its status, filing dates and references, corrections and history | Period management |

### Tabs of the Registers screen

| Tab | Rows come from | Main columns |
| --- | --- | --- |
| Sales | Issued invoices | Number, date, party, GSTIN, place of supply, taxable, CGST, SGST, IGST, total, bill |
| Credit Notes | Issued notes | Number, date, original invoice and date, reason, taxable, tax, reported month |
| Debit Notes | Issued notes | Same as Credit Notes |
| Metal Invoices | Issued to dealers for silver given | Number, dealer, GSTIN, grams, rate, taxable, tax, Dealer Transaction |
| Purchases | Posted purchases, using the tax saved on each, and silver received from dealers | Receipt No, dealer invoice no. and date, GSTIN, taxable, tax, warnings |
| Dealer Credit Notes | Details entered on Purchase Returns | Return no., dealer note no. and date, taxable, tax, waiting or received |
| Purchase Vouchers | Issued vouchers | Number, customer, weight, purity, value, bill, payout. Marked “internal document”. |
| HSN / SAC | Totals by code, business and consumer apart | Code, unit, quantity, rate, taxable, tax |
| Documents Issued | Each number series | First and last number, total, cancelled, net |

Self-Invoices appears as a tenth tab only while the reverse charge setting is on. Gifts stay in **Reports → Gift Register**, which will show sales gifts and scheme gifts together. The GST menu links to it, so there is one register and not two.

### Settings → GST

This page exists since Phase 1A. It gains three cards.

| Card | Content |
| --- | --- |
| GST options | Register start date, silver as two sales, reverse charge, job work, daily cash limit. Each shows its value, start date, reason and history. |
| Metal Invoice default | Code used for silver given to dealers: 7106 for bars and refined silver, 7112 for scrap |
| Gift items | Name, HSN, GST rate, usual cost, active or not. You enter these yourself. |

### Changes on screens staff already use

| Screen | Change | Extra step for staff? |
| --- | --- | --- |
| Add Sale | “How goods leave”: Collected (already chosen), Delivered by us, Courier. A delivery address and state are asked only for the last two. The tax type fills itself. | None for a counter sale |
| Add Sale | A consumer bill of ₹50,000 or more before GST needs the customer’s address and state | Only when they are missing |
| Add Sale, order bills | Only dates of the current month are accepted | None |
| Edit Bill, bill of an earlier month | Preview: “This will issue credit note CN2627-00012 for ₹2,060.00” | None; the same Save button |
| Edit Bill, business buyer, same month | Reminder to send the revised invoice, with a “Sent” tick | One tick, can be done later |
| Cancel Bill | One line saying what will happen. No new question. | None |
| Bill page | **Documents** list with print and PDF of each invoice, revision, note and voucher, plus the Bill Statement | None |
| Bill page, Admin | **Correct invoice**: tax type, buyer GSTIN or name, HSN; reason compulsory | Admin only |
| Bill page | **Record gift** | Only when a gift is given |
| Dealer Transaction, giving silver | Shows the Metal Invoice amount and its GST before saving; prints the invoice after | None |
| Dealer Transaction, receiving silver | Dealer’s invoice card: taxable value and GST, filled in by the ERP; invoice number and date | Check the filled-in GST; the number can be added later |
| Purchase | GST basis fixed to Whole Purchase for silver settlements while the setting is on | One choice fewer |
| Purchase Return | **Dealer credit note** card: number, date, taxable value, tax | Added when the note arrives |

The preview is worked out by the server with the same code that saves the document, so the amount shown is the amount issued. The number shown is the expected one; the final number is taken when the change is saved.

### Prints

| Print | Style |
| --- | --- |
| Tax invoice and its revisions | The approved A4, letterhead and digital PDF formats, unchanged. The copy label “Original for Recipient” is added. |
| Credit Note, Debit Note | Same branding; shows original invoice number and date, reason, and amounts |
| Metal Invoice, Self-Invoice | Same branding; grams, purity, rate, HSN |
| Purchase Voucher | Same branding; weights, purity, value, payout, declaration and customer signature |
| Bill Statement | One page: original invoice, each later document, and what the bill is worth today. Marked “Not a tax invoice”. |

### The accountant pack

One Excel file for a chosen month, with a sheet for each register, the GSTR-1 tables, the provisional GSTR-3B, the reconciliation and the open exceptions. Every sheet carries the month, its status and the time it was made. No customer phone number is included.

## 3. Business rules and transaction workflows

The bill stays the working record and may change. The tax documents record what was issued and never change. Every tax document is created inside the same save as the bill, purchase or dealer entry that caused it: both are saved, or neither is.

### 3.1 Which documents exist

| Code | Document | Number | Statutory? | Created by |
| --- | --- | --- | --- | --- |
| INV | Tax invoice | S2627-00001 (today’s bill number) | Yes | New bill, repair bill, order bill; new items added after the month ended |
| CN | Credit Note | CN2627-00001 | Yes | Edit or Cancel after the month ended |
| DN | Debit Note | DN2627-00001 | Yes | Price increase after the month ended |
| MI | Metal Invoice (a tax invoice to a dealer) | MI2627-00001 | Yes | Dealer Transaction that gives silver |
| SI | Self-Invoice | SI2627-00001 | Yes | Reverse charge purchase, only while the setting is on |
| PV | Purchase Voucher | PV2627-00001 | **No, internal** | Bill with old silver or a buyback |

Bill Statements, Dealer Transaction vouchers, Purchase Return Notes, scheme receipts and advance receipts are also internal. They stay as they are and never appear in GSTR-1.

### 3.2 Revisions of an invoice

- Saving a bill issues revision 1 of its invoice, with a complete copy of what was printed: seller, buyer, addresses, lines, tax, payments, print layout and wording.
- An edit in the same month issues revision 2 under the same number. Revision 1 is kept and marked “Superseded”. Only the latest revision is reported.
- A reprint uses the saved copy, never today’s settings. A new shop address, logo or print setting does not change an old invoice.
- Today the ERP deletes the old logo file when a new one is uploaded. From 1B, a logo or artwork used by any issued document is kept.
- An edit that changes only a payment, due date, remark or salesperson makes no revision.

### 3.3 Sale Edit and Cancel after the month has ended

The server compares each bill line before and after the change. Each bill line knows which invoice it was issued on.

*Diagram: Which tax document a bill change creates (bill change to tax document · 2 questions, 6 outcomes)*

Bill edited or cancelled\
Goods, value or tax changed?\
No tax document\
No\
Yes\
Has the month of the · line’s invoice ended?\
New revision · same number, or cancelled\
No\
Yes\
Credit Note · returned, removed, · reduced, bill cancelled\
Debit Note · price or making · raised\
New tax invoice · item added, · linked to the bill\
Credit Note + invoice · tax type, buyer or · HSN corrected

| What changed on the line | Its invoice is from this month | Its invoice is from an earlier month |
| --- | --- | --- |
| Item removed or genuinely returned | New revision | Credit Note |
| Price, making or value reduced; discount added | New revision | Credit Note |
| Price or making raised; discount reduced | New revision | Debit Note |
| New item added | New revision | New tax invoice linked to the same bill |
| Exchange inside the bill (one out, one in) | New revision | Credit Note and new tax invoice |
| Whole bill cancelled | Number cancelled and kept | Credit Note for everything still left |
| Tax type, buyer GSTIN or HSN corrected | New revision | Full Credit Note and new tax invoice |
| Payment, due date, remark, salesperson | Nothing | Nothing |

The detailed rules are:

1. One edit creates at most one Credit Note, one Debit Note and one new invoice.
2. A new invoice raised for an old bill takes the **next normal sale number**, for example S2627-00071. Its print says “Added to bill S2627-00040”. The bill keeps its own number and customer account.
3. If the added invoice is itself still in its own month, a later edit revises it instead of issuing a note.
4. Notes are never edited or cancelled. A mistake is corrected by the opposite note.
5. A Credit Note can never take a line below zero: original + Debit Notes − Credit Notes.
6. When a bill-level discount spreads differently after an item is removed, the small changes on untouched lines go into the same note as the main change. They never create a second note.
7. The tax on the notes is made to equal exactly the change in the bill’s tax. A leftover paisa goes to the largest line.
8. Existing limits stay: Product Order bills, coupons, scheme use, refunds and returned pieces follow today’s rules.
9. The month is decided by the server’s date in India at the time of saving, not by filing.

**Added invoices.** The added invoice belongs to the same bill. It is not a second sale: the Sales report still counts one bill, and stock, payment and ledger move only through the bill edit. Every invoice and note keeps the bill number and a link to the document it corrects or is added to.

**Credit or Debit Note without a customer address.** The note is still numbered, issued and printed, and Sale Edit, Cancel, return and refund carry on. The screen shows, without stopping anyone:

> ⚠️ Customer address is missing. Please update customer details for GST compliance.

- The printed note says “Address: not recorded”. The ERP never fills in an invented address.
- The note is always counted in its own month’s GST figures, and never moved to another month.
- It appears in the exceptions, and the month shows “Needs accountant review”.
- To resolve it, staff who may edit customers choose **Add address to this note**. This saves the customer’s address and adds a dated **details record** beside the note. The note’s number, date, amounts, month and original print stay as they were.
- A reprint gives the original note, with “Details added on …” printed below it.
- The month’s flag closes only when the details are added **and** the accountant has confirmed this procedure, or when the accountant’s written position on that note is recorded.

### 3.4 How payments behave

A tax document records the value of the goods. How the customer paid never changes it.

| Payment on the bill | On the invoice | When a Credit Note is issued |
| --- | --- | --- |
| Cash, UPI, card, bank | Payment, after GST | Refund or Customer Balance, as today |
| Coupon | Discount before GST | The refund uses the discounted value; the coupon is not restored on a part return |
| Order advance | Payment | As today, back to the customer or balance |
| Savings Scheme | Payment; full value taxed | Scheme use returned and reapplied by the existing rules |
| Old silver | Payment; Purchase Voucher issued | Old silver stays bought, unless the bill rules already return it |

The tax layer calls none of these modules. It makes no ledger entry, stock movement, Day Book entry, coupon use or scheme use. The one approved exception is the GST charged to a dealer on silver (3.9).

### 3.5 Genuine return, buyback and exchange

| Event | How staff enter it today | Documents |
| --- | --- | --- |
| Genuine return | Sale Edit or Cancel | As in 3.3 |
| Return and take another piece | Sale Edit | As in 3.3 |
| Shop buys back its own piece on a new bill | Own-product exchange | Purchase Voucher and the new bill’s invoice. No Credit Note. |
| Customer’s own old silver | Old Silver Exchange | Purchase Voucher and the new bill’s invoice |

The Purchase Voucher shows the full value of the old silver and any amount paid out. In the same month it is revised with the bill. Later changes make a new revision with the new date. It never affects GSTR-1. A bill is refused if it would take the customer’s old-silver cash for the day above the limit, while that setting is on.

### 3.6 Place of supply and tax type

| Sale | Tax | Rule saved on the invoice |
| --- | --- | --- |
| Consumer collects at the shop | CGST + SGST | `counter` |
| Consumer collects, address in another state | CGST + SGST, and listed for the accountant | `counter_other_state` |
| Shop delivers or couriers to another state | IGST | `delivered` |
| Registered buyer, our state | CGST + SGST | `registered` |
| Registered buyer, another state | IGST; state comes from the GSTIN | `registered` |
| Repair, customer’s state is ours or not recorded | CGST + SGST | `service` |
| Repair, customer’s state is another state | IGST | `service` |
| Silver to a dealer | By the dealer’s state | `dealer` |

Staff may still change the suggested tax type, with a reason. The change is saved with the user’s name and listed for the accountant. The bill total never changes when only the tax type changes; a one-paisa difference is shown as round-off.

### 3.7 Bill dates

| Date | Where it is kept | Can it be an earlier month? |
| --- | --- | --- |
| Transaction date | Bill, purchase, Dealer Transaction | Sales and silver given: no. Purchases: yes. |
| Document date | Tax document | No; always the day of issue |
| Entry date and time | Created time of each record | – |
| Accounting period | Month of the bill date, used by the Sales report and Profit & Loss | Unchanged |
| GST reporting period | Tax document, fixed when it is issued | No |

An earlier month is refused on the screen and by the server, on Add Sale, order bills, repair bills and any Dealer Transaction that gives silver. Within the current month, earlier days are allowed as today.

**A sale that was genuinely missed** needs a controlled route, because the law still requires it to be reported. The Admin uses “Record a missed sale” in Periods, enters the real sale date and a reason, and makes the bill. The bill and invoice carry **today’s** date and number, with “Date of supply” printed. It is reported in the current month and listed as an exception, because interest may be due. The accountant’s written instruction is needed to clear it.

### 3.8 Numbering

- One yearly series for each document. The year comes from the document date, April to March. On 1 April each series starts again at 00001.
- The number is taken at the end of the save, under a lock. If the save fails, the number is not used, so there are no gaps.
- The series row is locked last, after the existing order: purchase → sale bill → product order → chit → disbursement → branch → dealer or customer → shop metal stock → **period → series**.
- Sale numbers keep today’s generator under the branch lock. It will also count added invoices. Sale Edit does not take the branch lock today; it will when it may issue a new sale number.
- The database refuses the same number twice, whatever the program does.
- Each save has its existing `Idempotency-Key`. A repeated click returns the first result. A second guard allows one document of each type for one version of a bill.
- Cancelled numbers stay in the register, with the reason, user and time.

### 3.9 Silver given to a dealer: two supplies

This applies while “Silver settlement as two sales” is on. The dealer sells us goods, and we sell the dealer silver.

1. **Purchase.** For the three settlement types that owe grams, the GST basis is fixed to Whole Purchase. The dealer’s invoice shows GST on the full value.
2. **Pay metal.** The Dealer Transaction settles the grams and moves Shop Metal Stock, once, as today. In the same save it issues one Metal Invoice.
3. **Taxable value.** Grams settled against grams: pure grams × the ERP’s 99.9 rate for that day. Silver given for a rupee amount: that amount. If no rate exists for the day, the save is refused and asks for one.
4. **GST on the silver.** It is added as one separate dealer ledger line, marked “GST on Metal Invoice”. It reduces the money we owe the dealer. Grams are untouched.
5. **Which balance it uses.** The purchases settled in the same Dealer Transaction, up to the money we owe on them. The split is shown before saving. If the GST is more than that money, the rest stays as an open item, “GST on MI2627-00001”, that the dealer pays through Receive money.
6. **Change or cancel, same month.** The existing reversal and replacement entries run, including the GST line. The Metal Invoice gets a new revision or is cancelled.
7. **Change or cancel, later month.** The Dealer Transaction is corrected as today, and a Credit Note, Debit Note or new Metal Invoice explains the difference.
8. **Unregistered dealer.** The Metal Invoice is still issued and reported as a sale to an unregistered person.

The setting is saved on each purchase and each Dealer Transaction. Switching it later changes nothing already saved. Job work stays off and is not offered.

**Purchases made before the start date.** Silver given on or after the start date always gets a Metal Invoice, also when the purchase it settles is older. It uses the rate and GST of the day the silver is given, and shows the old purchase’s Receipt No. The old purchase itself is not changed and gets no tax document. The accountant confirms this before activation.

### 3.9a Silver received from a dealer

This is the dealer’s sale to us. The full invoice value, with GST, counts in the dealer’s account on the day the silver is received. Whether we may claim that GST is a separate question, answered in Phase 2. These rules start with “silver settlement as two sales”.

1. **Settlement.** Receive metal settles the dealer’s debt and adds the grams to Shop Metal Stock, once, as today.
2. **Dealer’s invoice.** In the same save, staff confirm the taxable value and GST from the dealer’s invoice. The ERP fills them in from the settled value and 3%. The invoice number and date can follow.
3. **Rupee settlement.** The taxable value must equal the value settled with silver. If the invoice differs, the rate is corrected first.
4. **Gram settlement.** The grams settle grams. The invoice’s taxable value is recorded only for its GST.
5. **Ledger.** The GST is posted as one separate line, “GST on dealer’s invoice”, on the same date. It first reduces what the dealer still owes on the rows settled in that entry. If it is more, the shop owes the rest as an open item, paid through Pay money.
6. **Stock value.** The silver is recorded at its value without GST. The ERP keeps Shop Metal Stock in grams, so this value is kept on the GST record for reference.
7. **Pending credit.** The GST is listed as “Input credit pending”. It is not shown as claimed, and not as a cost.
8. **No GST charged.** For a dealer without a GSTIN, no GST line is made.
9. **Same invoice twice.** A dealer’s invoice number already used in that financial year, on a purchase or another silver entry, is refused.
10. **Phase 2.** It may only mark this GST as claimed or not claimable. It cannot post to the dealer ledger or move silver again, because each silver entry has one GST record and one ledger line.

Changes and cancellations use today’s reversal entries, including the GST line. If the open GST item has already been paid, that payment must be cancelled first, as with other settlements.

### 3.10 Purchase returns

| Step | What the ERP records | Ledger |
| --- | --- | --- |
| Goods go back | Purchase Return, as today, linked to the purchase lines | As today, without GST |
| Waiting | Listed as “Waiting for dealer credit note”, with its age | None |
| Note arrives | Dealer’s note number, date, taxable value, CGST, SGST, IGST. A return may have more than one. | **None in 1B** |
| Phase 2 | Credit reversal and the dealer GST adjustment | Approved for Phase 2 |

Our Purchase Return Note stays an internal paper. The credit note of the dealer is the GST document. The amounts entered cannot exceed the returned value and tax of the purchase without a reason.

### 3.11 Gifts

There will be one gift record, linked to either a sale bill or a chit. It saves the item, HSN, quantity, cost, GST paid, recipient, employee and date.

| Gift | Stock | Invoice | GST |
| --- | --- | --- | --- |
| Bought as a gift | No stock movement; the shop keeps no gift stock count | Not printed | Its purchase GST is not claimed |
| Tagged piece from stock | The piece changes from In stock to **Gifted** in the same save, with its bill or chit | Not printed | Its purchase credit is listed for reversal in Phase 2 |

- A gifted piece cannot be sold, returned or voided. Cancelling the gift puts it back In stock.
- It is not a sale: no bill, no customer balance, no sales value.
- If the bill is cancelled, the gift stays recorded and is listed as an exception until staff mark it returned or kept.
- Scheme gifts keep their present rules and screens.

**Cost in Profit & Loss.** A new line, **Gifts given**, comes after Expenses.

| Gift | Where its cost appears | Why it is counted once |
| --- | --- | --- |
| Tagged piece, with a sale or a chit | Gifts given, at its Purchase Value, in the month it was given | It leaves stock in the same save, and is not a sold item |
| Bought as a gift | Expenses, when it was bought | The gift record shows the cost, but Gifts given leaves it out |
| Scheme bonus and offer | Scheme costs, as today | They are not gifts |

- The cost is saved on the gift record and does not change afterwards, as for a sold piece.
- A piece with an unknown cost makes the report “Incomplete”, as today. It is never taken as zero.
- Purchase GST on the gift is not added to this cost in 1B. That belongs to Phase 2.

### 3.12 Savings Scheme

No scheme calculation changes. The invoice shows the full value before payment. Bonus, offer and Weight gain are payments. Waived making and wastage are discounts before GST. Tagged weight above or below the scheme weight is charged or balanced by today’s rules, and the tax follows the bill lines.

### 3.13 Repair advances

The advance keeps its receipt and today’s validation. GST is charged once, on the full Amount Charged of the final bill, code 9987. For each month the ERP lists advances received in that month and not yet billed, with the tax inside them, as an open statutory exception (section 7).

### 3.14 Bills from before the register

| Bill | What happens on a later change |
| --- | --- |
| Imported from Zinger, status not reviewed | Refused, as Phase 1A does today |
| Imported, already reported elsewhere | The note carries the original Zinger number and date. It is held as an exception until the accountant confirms the handling. |
| Made in Mayuri 360 before the start date | Same as above, with its own bill number |

The difference is taken from the bill’s own saved lines at the time of the change. No old invoice is created to make this work.

### 3.15 Months and filing

A month closes by itself at midnight on its last day. Nobody has to press a button, so nobody can forget. Later steps are recorded by the Admin after the accountant has done them.

*Diagram: Life of a GST month (month lifecycle · 5 stages)*

Open · current month, · bills are revised\
Ended · by the date itself, · invoices frozen\
Reviewed · all checks clear · or explained\
GSTR-1 filed · figures and list · of documents saved\
GSTR-3B filed · locked for good\
can go back until GSTR-1 is filed\
GSTR-1A · once, before GSTR-3B\
Later months · notes or amendments

| Step | Who | What the ERP requires | What it blocks afterwards |
| --- | --- | --- | --- |
| Ended | Automatic | Nothing | Any new or changed invoice in that month |
| Reviewed | Admin | Every reconciliation check agrees; every exception is cleared or explained | Nothing; can go back with a reason |
| GSTR-1 filed | Admin | ARN, filing date and the totals shown on the portal | Going back; adding, removing or changing documents of that month |
| GSTR-1A filed | Admin | ARN, date and the corrections it contained. Once only. | A second GSTR-1A |
| GSTR-3B filed | Admin | ARN and filing date; GSTR-1 already filed; no GSTR-1A correction left open | Everything for that month, for good |

- Payments, deliveries, purchases, stock and dealer work are never stopped by a month’s status.
- If the return was in fact filed while an exception was open, the ERP must record the truth. It accepts the filing only with a reason, shows “Filed with open exceptions” and carries them into the next month.
- When GSTR-1 is recorded as filed, the ERP saves the figures and the exact list of documents and revisions. Documents left out must be named with a reason; none can be dropped silently.
- GSTR-1 is normally due on the 11th and GSTR-3B on the 20th. The Overview shows both and warns.

### 3.16 Correcting a filed return

The ERP’s documents are right, but the return was filed wrongly. This is different from changing a bill. The bill and its documents do not change; a **correction record** says what was filed, what is right and where it is corrected.

| When it is found | Route | Notes |
| --- | --- | --- |
| Before GSTR-1 is filed | Correct the portal draft | No record needed |
| After GSTR-1, before GSTR-3B | GSTR-1A of the same month | Once per month; it can add a missed document; the buyer’s GSTIN cannot be changed there |
| After GSTR-3B | Amendment in a later GSTR-1 (Tables 9A, 9C, 10) | The Admin picks the month; the tax difference shows there; interest is worked out by the accountant |
| Buyer’s GSTIN is wrong on the invoice itself | Correct invoice (3.3) | Credit Note and new invoice, as approved |

The GSTR-1A rules come from the [GST Portal’s GSTR-1A questions page](https://tutorial.gst.gov.in/userguide/returns/FAQs_Creation_of_Outward_Supplies_Return_in_GSTR-1A.htm). Sales tax in GSTR-3B can no longer be typed over since [July 2025](https://www.mahagst.gov.in/public/uploads/gstnadvisory/1760596521_352%20Advisory%20regarding%20non-editable%20of%20auto-populated%20liability%20in%20GSTR-3B.pdf), and the other-state part since [November 2025](https://www.mahagst.gov.in/public/uploads/gstnadvisory/1768891338_386%20Advisory%20on%20reporting%20values%20in%20Table%203.2%20of%20GSTR-3B.pdf). So a mistake in GSTR-1 must be fixed through GSTR-1A before GSTR-3B.

### 3.17 GSTR-1 working paper

Each issued document goes to exactly one place. The table numbers follow the [GST Portal’s GSTR-1 guide](https://tutorial.gst.gov.in/userguide/returns/Creation_of_Outward_Supplies_Return_in_GSTR-1.htm) and [its questions page](https://tutorial.gst.gov.in/userguide/returns/GSTR_1.htm).

| GSTR-1 table | What the ERP puts there |
| --- | --- |
| 4, business sales | Invoices to buyers with a GSTIN, and Metal Invoices to registered dealers |
| 5, large other-state consumer sales | IGST invoice above ₹1,00,000 to a buyer without a GSTIN |
| 7, other consumer sales | All other sales to buyers without a GSTIN, totalled by state and rate, **after** their Credit and Debit Notes |
| 8, nil, exempt, non-GST | Only if a code with such a treatment is ever sold |
| 9B, notes | Notes to buyers with a GSTIN; notes against table 5 invoices |
| 9A, 9C, 10, amendments | Correction records sent to this month (3.16) |
| 11, advances | Not filled. Repair advances are shown beside it as an open exception. |
| 12, HSN summary | By code, unit and rate, separately for business and consumer sales, after notes |
| 13, documents issued | First and last number, total and cancelled, for INV, CN and DN; MI as its own invoice series; SI when used |
| 6, 14, 15 | Not used: no exports or online marketplace sales |

A note against a consumer bill reduces Table 7 and is counted in Table 13, but is never also placed in Table 9B. That prevents counting it twice.

### 3.18 GSTR-3B working paper

The heading on screen, Excel and print is “Provisional working paper: not a return-ready liability”. It shows sales tax by CGST, SGST and IGST, and other-state consumer sales by state. It shows no “net tax payable”. Below, it lists what is missing, with the amount where known:

- GST on purchases and on silver received, recorded but not confirmed as credit
- purchase returns waiting for the dealer’s credit note
- credit to reverse on gifted pieces
- expenses with GST
- repair advances held over the month end
- silver given without a Metal Invoice, if the setting was off

This page can never become “Ready” in Phase 1B, because input credit belongs to Phase 2.

### 3.19 Reconciliation

| Check | Must be true |
| --- | --- |
| 1. Each bill | Invoices + Debit Notes − Credit Notes = the bill’s value today; zero if cancelled |
| 2. Each month | Documents of the month, by the filed list = GSTR-1 as filed + GSTR-1A + later amendments of that month |
| 3. All months | All documents to a date = all bills and Metal Invoices to that date |
| 4. HSN | HSN summary = register, to the paisa |
| 5. Numbers | No gap and no repeat in any series |
| 6. Tax | Tax on each document = value × rate, within rounding; lines add up to the total |
| 7. One month only | No document is reported in two months, and none is missing from its month |
| 8. Silver given and received | GST on each silver entry = its one dealer ledger line; its grams = one movement in Shop Metal Stock; each entry given has one Metal Invoice |
| 9. Purchases | Purchase Register = posted purchases with their saved tax + silver received from dealers |
| 10. Vouchers | Each Purchase Voucher = the old silver value on its bill |

The month view also explains why the Sales report and the filed return differ: *Sales report for November today = November filed + everything issued later against November bills*.

Each exception has a type. **Blocking** types stop “Reviewed”: any failed check, a missing HSN or GSTIN on a document, a correction not yet placed in a return. **Statutory** types also stop it until the accountant’s written position is recorded by the Admin, with name, date and reference; the amount stays visible in every later export. **Information** types only inform.

## 4. Database schema

The design adds fourteen tables and some columns to five existing tables. No existing value is changed. No migration will be written until you approve this section.

### Conventions

These are the ones the ERP already uses. Money is `Numeric(14,2)`, weight `Numeric(12,3)`, tax rate `Numeric(6,3)`. Every table has an integer `id`. “Audit columns” means `created_at`, `updated_at`, `created_by`, `updated_by`. NN means the column may not be empty. A month is saved as text, `2026-12`.

`id` is the primary key everywhere. FK means a foreign key; a record that another one refers to cannot be deleted. `created_by`, `updated_by` and similar user columns are plain integers, as in the rest of the ERP.

### Changes from the Phase 0 proposal

| Phase 0 | Now | Why |
| --- | --- | --- |
| `gst_tax_head_corrections` | One table `gst_corrections` | Missed sales, GSTR-1A and tax type corrections need the same fields |
| `gift_issues`, a new table | Columns on the existing gift table | One gift record, no copy to keep in step |
| `gst_period_snapshots` | `gst_period_filings` and `gst_filing_documents` | The database itself can then stop one document being filed twice |
| Credit note columns on returns | Table `purchase_return_credit_notes` | A dealer may send more than one note for a return |
| Reason on `sale_items` | Dropped | The saved invoice copy already answers it |

Your decisions D1 to D5 added two tables: `gst_document_details` for D4 and `dealer_transaction_gst` for D2 and D5. The second replaces three columns that were planned on existing dealer tables. D1 needs no change: `gst_document_links` already holds the links. D3 needs none either: the cost is on the gift record.

### Phase 1A parts that are reused

| Phase 1A part | Used in 1B for |
| --- | --- |
| `gst_registrations`, by date | The seller on every document |
| `gst_rates`, by date | HSN and SAC, rate, unit |
| Tax columns saved on `purchases` and purchase lines | Purchase Register; never recalculated |
| `import_records` and its GST status | Holding notes against Zinger bills |
| State codes and GSTIN checks | Place of supply |
| Settings → GST, `gst:read`, `gst:settings` | Same page and permissions |

None of these tables is changed.

### 4.1 `gst_options`: settings with start dates

| Column | Type | Rule |
| --- | --- | --- |
| option\_key | String(30) NN | `register`, `metal_two_supply`, `reverse_charge`, `job_work`, `cash_limit`, `metal_invoice_hsn` |
| value | String(40) NN | `on` / `off`, an amount, or a code |
| valid\_from | Date NN | First of a month for `register` and `metal_two_supply` |
| valid\_to | Date | Empty = current; not before valid\_from |
| reason | Text NN | Default empty; required by the server on a change |
| audit columns |  |  |

Unique: (option\_key, valid\_from); one current row for each option\_key. The table starts **empty**, so the release changes nothing until the Admin saves the options. The screen offers your approved starting positions: silver as two sales on, job work off, reverse charge off, cash limit on at ₹10,000.

### 4.2 `gst_document_series`: numbers

| Column | Type | Rule |
| --- | --- | --- |
| doc\_type | String(3) NN | `CN`, `DN`, `PV`, `MI`, `SI` |
| fy | String(4) NN | `2627` |
| last\_no | Integer NN, default 0 | 0 or more; the database refuses a lower value than before |

Unique: (doc\_type, fy).

### 4.3 `gst_documents`: every issued document and revision

| Column | Type | Rule |
| --- | --- | --- |
| doc\_type | String(3) NN | `INV`, `CN`, `DN`, `MI`, `SI`, `PV` |
| doc\_no | String(16) NN | Rule 46 allows 16 characters |
| revision\_no | Integer NN, default 1 | 1 or more |
| fy | String(4) NN |  |
| status | String(12) NN, default `issued` | `issued`, `superseded`, `cancelled` |
| statutory | Boolean NN | False only for `PV` |
| gst\_effective | Boolean NN, default true | False for a Credit Note after the legal time limit |
| document\_date, transaction\_date | Date NN |  |
| supply\_date | Date | Only for a missed sale |
| reporting\_period | String(7) | Empty only for `PV` |
| sale\_id, dealer\_transaction\_id, purchase\_id | Integer FK | Exactly one is filled |
| sale\_event\_id | Integer FK | The bill event that created it |
| source\_version | Integer NN, default 1 | Version of the dealer entry or purchase |
| party\_type, party\_id | String(10), Integer NN | `customer` or `dealer` |
| party\_name | String(200) NN | As issued |
| party\_gstin | String(15) NN, default empty |  |
| party\_address | Text NN, default empty |  |
| party\_state\_code | String(2) | Empty when not known |
| delivery\_mode | String(10) NN, default `collected` | `collected`, `delivered`, `courier` |
| delivery\_address, delivery\_state\_code | Text NN, String(2) |  |
| place\_of\_supply | String(2) | Empty only for `PV` |
| supply | String(5), empty only for PV | `intra`, `inter` |
| supply\_rule, supply\_reason | String(20) NN, Text NN | Section 3.6; the reason when staff changed it |
| reverse\_charge | Boolean NN, default false |  |
| taxable, cgst, sgst, igst, total | Numeric(14,2) NN | 0 or more |
| round\_off | Numeric(14,2) NN, default 0 |  |
| reason\_code, reason | String(20) NN, Text NN | For notes and corrections |
| snapshot | JSON NN | The full print copy |
| snapshot\_sha256 | String(64) NN | Shows at once if the copy was altered |
| layout\_version | Integer NN | Print layout used |
| created\_at, created\_by | NN |  |
| cancelled\_at, cancelled\_by, cancel\_reason | Empty until cancelled |  |
| sent\_at, sent\_by | Empty until the “Sent” tick |  |

**Unique:** (doc\_no, revision\_no); one `issued` row for each doc\_no; (sale\_event\_id, doc\_type, doc\_no); (dealer\_transaction\_id, source\_version, doc\_type); (purchase\_id, source\_version, doc\_type).\
**Checks:** the value lists above; `intra` has no IGST; `inter` has no CGST or SGST.\
**Indexes:** (reporting\_period, doc\_type), sale\_id, dealer\_transaction\_id, (party\_type, party\_id).

### 4.4 `gst_document_lines`

| Column | Type | Rule |
| --- | --- | --- |
| document\_id | FK NN | Unique with line\_no |
| line\_no | Integer NN |  |
| sale\_item\_id | FK | Bill line; empty for repair, silver and vouchers |
| original\_line\_id | FK to this table | The invoice line a note corrects |
| description | String(200) NN |  |
| hsn\_code, unit\_code | String(8) NN, String(10) NN | Code may be empty only on `PV` |
| quantity, pcs | Numeric(12,3) NN, Integer NN | 0 on a note that changes only the price |
| gross\_wt, net\_wt, purity | Numeric(12,3), Numeric(12,3), Numeric(6,3) | Empty when not by weight |
| tax\_rate | Numeric(6,3) NN |  |
| taxable, cgst, sgst, igst | Numeric(14,2) NN | The document total is checked by the server before saving |

### 4.5 `gst_document_links`

| Column | Type | Rule |
| --- | --- | --- |
| document\_id | FK NN | The note or added invoice |
| relation | String(10) NN | `adjusts`, `added_to`, `replaces` |
| related\_document\_id | FK | The original document, when it is in the register |
| original\_no, original\_date | String(60) NN, Date | Old number and date, for bills from before the register |

Check: either the link or the original number is given. Unique: (document\_id, relation, related\_document\_id).

### 4.6 `gst_periods`

| Column | Type | Rule |
| --- | --- | --- |
| period | String(7) NN | Unique |
| status | String(12) NN, default `open` | `open`, `reviewed`, `gstr1_filed`, `gstr3b_filed` |
| version | Integer NN, default 1 | Stops two people changing it at once |
| reviewed\_at, reviewed\_by, note | Date-time, Integer, Text NN |  |
| audit columns |  |  |

“Ended” is not saved. It follows from today’s date in India, so it can never be missed or undone.

### 4.7 `gst_period_filings` and `gst_filing_documents`

| Column of `gst_period_filings` | Type | Rule |
| --- | --- | --- |
| period\_id | FK NN | Unique with form |
| form | String(6) NN | `GSTR1`, `GSTR1A`, `GSTR3B` |
| arn, filed\_on | String(20) NN, Date NN | Portal reference and date |
| figures | JSON NN | What the ERP showed |
| portal\_totals | JSON NN | What was really filed, typed by the Admin |
| open\_exceptions, reason | JSON NN, Text NN | Reason required when any is open |
| created\_at, created\_by | NN |  |

| Column of `gst_filing_documents` | Type | Rule |
| --- | --- | --- |
| filing\_id, document\_id | FK NN | Unique together |
| included | Boolean NN | A document can be included in only one filing |
| return\_table | String(5) NN | For example `4A`, `7`, `9B` |
| left\_out\_reason | Text NN | Required when not included |

### 4.8 `gst_corrections`

| Column | Type | Rule |
| --- | --- | --- |
| kind | String(12) NN | `filed_wrong`, `missed_sale`, `tax_type` |
| period | String(7) NN | The month that was wrong |
| document\_id, sale\_id | FK | At least one |
| filed\_figures, correct\_figures | JSON NN |  |
| route | String(12) NN | `gstr1a`, `later_gstr1`, `current`, `credit_note` |
| target\_period | String(7) NN | Where it is reported |
| status | String(10) NN, default `open` | `open`, `reported`, `withdrawn` |
| reason, accountant\_reference | Text NN, String(200) NN |  |
| filing\_id | FK | Filled when reported |
| audit columns |  |  |

### 4.9 `gst_exception_notes`

| Column | Type | Rule |
| --- | --- | --- |
| period, code | String(7) NN, String(40) NN | Which month and which kind |
| entity\_type, entity\_id | String(30) NN, Integer | The bill, purchase or document |
| amount | Numeric(14,2) | At the time of the note |
| state | String(20) NN | `explained`, `accountant_position` |
| note | Text NN | Cannot be empty |
| given\_by, given\_on, reference | String(120) NN, Date, String(200) NN | Required for an accountant’s position |
| created\_at, created\_by | NN |  |

The exceptions themselves are worked out live and never stored, so a fixed problem disappears by itself. If the amount changes after a note, the exception opens again.

### 4.10 `gift_items`

| Column | Type | Rule |
| --- | --- | --- |
| name | String(120) NN | Unique, ignoring capitals |
| hsn\_code, gst\_rate | String(8) NN, Numeric(6,3) NN |  |
| usual\_cost | Numeric(14,2) | Shown only to holders of the cost permission |
| is\_active | Boolean NN, default true |  |
| audit columns |  |  |

### 4.11 `purchase_return_credit_notes`

| Column | Type | Rule |
| --- | --- | --- |
| purchase\_return\_id | FK NN |  |
| note\_no, note\_date, received\_on | String(60) NN, Date NN, Date NN | Active number unique for the return |
| taxable, cgst, sgst, igst | Numeric(14,2) NN | 0 or more |
| status | String(10) NN, default `active` | `active`, `cancelled` |
| reason, cancel\_reason, cancelled\_at, cancelled\_by |  |  |
| audit columns |  |  |

### 4.12 `gst_document_details`: customer details added later (D4)

| Column | Type | Rule |
| --- | --- | --- |
| document\_id | FK NN | The note or invoice; it is never changed itself |
| party\_address | Text NN | Cannot be empty |
| party\_state\_code | String(2) NN |  |
| previous\_address, previous\_state\_code | Text NN, String(2) | What was known before |
| reason | Text NN | Cannot be empty |
| created\_at, created\_by | NN |  |

Index: document\_id. Rows are only added; the newest one is printed below the original. It has no amount, number, date or month column, so it cannot change any of them.

### 4.13 `dealer_transaction_gst`: GST on silver given or received (D2, D5)

| Column | Type | Rule |
| --- | --- | --- |
| transaction\_id | FK NN | dealer\_transactions |
| version | Integer NN | Unique with transaction\_id: one GST record for each version |
| kind | String(8) NN | `given`, `received` |
| hsn\_code | String(8) NN |  |
| pure\_wt | Numeric(12,3) NN | Above 0; equals the metal that moved |
| rate\_per\_gram | Numeric(12,2) NN | Above 0 |
| tax\_rate | Numeric(6,3) NN | 0 to 100 |
| supply | String(5) NN | `intra`, `inter` |
| taxable, cgst, sgst, igst | Numeric(14,2) NN | 0 or more; same split rule as 4.3 |
| round\_off | Numeric(14,2) NN, default 0 | Between −1 and +1; only on `received`, as on the dealer’s invoice |
| supplier\_invoice\_no, supplier\_invoice\_date | String(60) NN default empty, Date | Only on `received` |
| ledger\_entry\_id | FK, unique | The one dealer ledger line; empty when GST is 0 |
| created\_at, created\_by | NN |  |

Index: supplier\_invoice\_no. A Metal Invoice is found through `gst_documents.dealer_transaction_id`. Phase 2 adds its own credit records that point here. Nothing for credit is built now.

### 4.14 Columns added to existing tables

| Table | Column | Type and default |
| --- | --- | --- |
| sales | buyer\_state\_code, delivery\_state\_code | String(2), may be empty |
| sales | delivery\_mode | String(10), may be empty: old bills say nothing |
| sales | delivery\_address, supply\_rule, supply\_reason | Text, String(20), Text; NN, default empty |
| sales | supply\_date | Date, may be empty |
| purchases | metal\_two\_supply | Boolean, may be empty = made before the setting |
| purchases | reverse\_charge | Boolean NN, default false |
| dealer\_transactions | metal\_two\_supply | Boolean, may be empty |
| dealer\_transaction\_allocations | value\_by\_gst | Numeric(14,2) NN, default 0, not negative: the part of the GST used on this row |
| dealer\_transaction\_allocations | gst\_txn\_id | FK to dealer\_transactions, indexed, may be empty: the silver entry whose open GST is settled |
| dealer\_transaction\_allocations | target | One more value, `metal_gst`; it needs gst\_txn\_id and no other source |
| scheme\_gift\_issues | chit\_id | May now be empty |
| scheme\_gift\_issues | sale\_id, gift\_item\_id, product\_id | FK, indexed, may be empty |
| scheme\_gift\_issues | hsn\_code, recipient\_name | String(8), String(200); NN, default empty |
| scheme\_gift\_issues | unit\_cost, gst\_rate, gst\_amount | Numeric(14,2), Numeric(6,3), Numeric(14,2); may be empty = not recorded |

Checks on `scheme_gift_issues`: exactly one of chit\_id and sale\_id; one issued gift for each product\_id. The product status **Gifted** is a new text value and needs no column. No database column is needed for customers or dealers.

### 4.15 What the database itself refuses

These are triggers for SQLite and PostgreSQL, built the way the WhatsApp module already does it.

| Table | Refused |
| --- | --- |
| gst\_documents | Any delete. Any change except: `issued` to `superseded` or `cancelled`, the cancellation fields, and the “Sent” tick. |
| gst\_documents | A new document in a month whose GSTR-1 is filed |
| gst\_document\_lines, gst\_document\_links | Any change or delete |
| gst\_period\_filings, gst\_filing\_documents, gst\_exception\_notes | Any change or delete |
| gst\_periods | Delete; moving back from `gstr1_filed`; any change after `gstr3b_filed` |
| gst\_document\_series | Delete; a lower last\_no |

Two more tables follow the same rule. `gst_document_details` refuses any change or delete. `dealer_transaction_gst` refuses deletes, and allows only the dealer’s invoice number and date to be filled in later.

**Two people at the same time.** Each save locks, in this order: purchase, sale bill, product order, chit, disbursement, branch, dealer or customer, shop metal stock, month, number series. Sale numbers are taken under the branch lock and look at both bills and issued invoices. If two saves still met, the unique rules refuse the second one and nothing of it is saved.

### 4.16 Audit history

`record_audit` is written for every option change, document issue and cancellation, override of the tax type, missed sale, correction, review, filing, exception note, added customer address, dealer invoice detail, dealer credit note, gift and export. Each entry has the user, time, and values before and after.

### 4.17 Migration and going back

| Migration | New tables | Columns and rules |
| --- | --- | --- |
| 1, Documents | gst\_options, gst\_document\_series, gst\_documents, gst\_document\_lines, gst\_document\_links, gst\_document\_details | sales; protection triggers |
| 2, Dealers and gifts | dealer\_transaction\_gst, gift\_items, purchase\_return\_credit\_notes | purchases, dealer\_transactions, dealer\_transaction\_allocations, scheme\_gift\_issues |
| 3, Months and returns | gst\_periods, gst\_period\_filings, gst\_filing\_documents, gst\_corrections, gst\_exception\_notes | Month-lock trigger on gst\_documents |

- **Three migrations**, one with each build batch (section 8), in one line after `c7f2a9e4d1b8`. There is always one head.
- They create tables and add columns. No bill, purchase, ledger or stock figure is updated, and no document is created for old records.
- On SQLite, two tables must be rebuilt to change a check: `dealer_transaction_allocations` and `scheme_gift_issues`. The migration counts the rows and compares their totals before and after, and stops on any difference.
- Going back is allowed only while no tax document, filing, sales gift or silver GST line exists. After the first one, the downgrade refuses. From then on, a problem is solved with a corrected version of the program, or with the backup taken before the release.
- Before release: upgrade, downgrade and upgrade again on a scratch copy, on SQLite and PostgreSQL.

## 5. Permission matrix

The Admin controls settings, corrections and filing. The Accountant can only read and export. No existing role gains a permission.

| Permission | Allows | Admin | Accountant (new role) | Employee |
| --- | --- | --- | --- | --- |
| `gst:read` (exists) | GST menu, Settings → GST for reading, print any tax document | Yes | Yes | No |
| `gst:export` (new) | Excel, PDF and the Accountant pack | Yes | Yes | No |
| `gst:close` (new) | Review a month, record filings, write exception notes, record a missed sale | Yes | No | No |
| `gst:correct` (new) | Correct invoice, GSTR-1A and later corrections | Yes | No | No |
| `gst:settings` (exists) | Registration, codes, rates, GST options, gift items | Yes | No | No |

### What each action needs

| Action | Permission used | New for staff? |
| --- | --- | --- |
| New bill, with its invoice and voucher | `sale:create`, as today | No |
| Edit or cancel, with its notes | `sale:edit`, `sale:cancel`, as today | No |
| Print invoice, notes and Bill Statement from a bill | `sale:read`, as today | No |
| Tick “Sent” for a business buyer’s revised invoice | `sale:edit` | No |
| Change the suggested tax type on a new bill | `sale:create`; listed for the accountant | No |
| Give silver to a dealer, with its Metal Invoice | The existing Dealer Transaction permission | No |
| Enter a dealer’s credit note | The existing Purchase Return permission | No |
| Record or cancel a gift, on a sale or a chit | `scheme_gift:issue`, `scheme_gift:cancel` | No; the Admin already chooses who has them |
| Receive silver from a dealer, with the dealer’s invoice and GST | The existing Dealer Transaction permission | No |
| Add a missing customer address to an issued note | customer:update, as today | No |
| See Gifts given in Profit & Loss | report:profit\_loss, as today | No |

### Limits of the Accountant role

- No access to create or change a bill, purchase, customer, dealer, payment, stock or setting.
- Purchase cost of a piece, markup and gift cost are not shown. The Purchase Register shows the dealer’s invoice value and tax, which a GST register needs.
- The accountant’s written positions are typed in by the Admin, with the accountant’s name and date, because the role is read-only.

The Phase 0 report suggested that the Accountant could mark a month reviewed. Your latest instruction makes the role read-only, so this moved to the Admin.

## 6. Worked examples

All figures and numbers are invented. Goods carry 3% GST (1.5% CGST + 1.5% SGST, or 3% IGST), repairs 18%. In every example, stock, customer balance and Day Book move once, through the screen staff already use.

### Example 1. Normal local sale

Metal ₹8,000 + making ₹1,500 − discount ₹500. The customer pays by UPI on 10 November.

| Part | Result |
| --- | --- |
| Bill | Taxable ₹9,000 + CGST ₹135 + SGST ₹135 = ₹9,270 |
| Tax document | S2627-00040, revision 1 |
| Ledger and stock | Piece sold; ₹9,270 received |
| Return | November, GSTR-1 Table 7, our state |

### Example 2. Business sale to another state

A registered buyer in Maharashtra buys goods for ₹50,000. Its state comes from the GSTIN.

| Part | Result |
| --- | --- |
| Bill | Taxable ₹50,000 + IGST ₹1,500 = ₹51,500 |
| Tax document | S2627-00041 with GSTIN, place of supply 27-Maharashtra |
| Ledger and stock | As any sale |
| Return | November, Table 4, invoice by invoice; HSN in the business part of Table 12 |

### Example 3. Sale Edit in the same month

Bill S2627-00042 of 5 November has taxable value ₹12,000, total ₹12,360. On 20 November the making charge is reduced by ₹1,500.

| Part | Result |
| --- | --- |
| Bill | Taxable ₹10,500 + GST ₹315 = ₹10,815 |
| Tax document | Same number, revision 2. Revision 1 stays readable, marked Superseded. No Credit Note. |
| Ledger and stock | ₹1,545 refunded or credited, as today |
| Return | November, only ₹10,500 / ₹315 |

### Example 4. Price reduced after the month

Bill S2627-00043 of November has taxable value ₹20,000, total ₹20,600. On 5 December the value is reduced by ₹2,000.

| Part | Result |
| --- | --- |
| Bill today | ₹18,000 + ₹540 = ₹18,540 |
| Tax documents | S2627-00043 unchanged at ₹20,600; **CN2627-00001** for ₹2,000 + ₹60 = ₹2,060 |
| Ledger and stock | ₹2,060 refunded or credited, once |
| Return | November stays ₹20,000 / ₹600. December: −₹2,000 / −₹60. |

### Example 5. Item added after the month

Bill S2627-00044 of November has taxable value ₹20,000. On 8 December the customer adds a piece of ₹3,000 to the same bill.

| Part | Result |
| --- | --- |
| Bill today | ₹23,000 + ₹690 = ₹23,690, still S2627-00044 |
| Tax documents | S2627-00044 unchanged; new invoice **S2627-00071** for ₹3,000 + ₹90 = ₹3,090, “Added to bill S2627-00044” |
| Ledger and stock | New piece sold; ₹3,090 collected or due |
| Return | December: ₹3,000 / ₹90 |

### Example 6. Partial and full cancellation

Bill S2627-00045 has items of ₹4,000 and ₹6,000: ₹10,000 + ₹300 = ₹10,300.

| Event | Documents | Return |
| --- | --- | --- |
| Cancelled in the same month | Number cancelled and kept | Counted as cancelled in Table 13; no value |
| Or: ₹4,000 item returned on 10 December | CN2627-00002: ₹4,000 + ₹120 = ₹4,120 | December −₹4,000 / −₹120 |
| Then the rest cancelled on 12 January | CN2627-00003: ₹6,000 + ₹180 = ₹6,180 | January −₹6,000 / −₹180 |

The two notes add up to ₹10,300, the whole invoice. Each piece returns to stock once, on its own day.

### Example 6a. Credit Note without a customer address (D4)

On 15 December a customer with no saved address returns a ₹2,000 item of a November bill.

| Date | What happens | December’s figures |
| --- | --- | --- |
| 15 Dec | CN2627-00005 for ₹2,000 + ₹60 = ₹2,060 is issued and printed; refund given; warning shown | −₹2,000 / −₹60 |
| 15 Dec | Listed as “Customer address missing”; December needs accountant review | Unchanged |
| 20 Dec | Staff add the address, with a reason. A details record is saved beside the note. | Unchanged |
| After | Same number, date, amount and month. The flag closes once the accountant has confirmed this procedure. | −₹2,000 / −₹60 |

### Example 7. Tax type corrected

A November bill of ₹10,000 was made with CGST + SGST, but the shop had couriered it to another state.

| When | Documents |
| --- | --- |
| Corrected in November | Revision 2 of the same invoice, with IGST ₹300 |
| Corrected in December | CN2627-00004: ₹10,000 + CGST ₹150 + SGST ₹150. New invoice S2627-00072: ₹10,000 + IGST ₹300. |

The customer still pays ₹10,300. No money or stock moves. December’s return shows both. A taxable value of ₹100.30 would give ₹1.50 + ₹1.50 or ₹3.01; the one paisa is shown as round-off, so the total stays ₹103.30.

### Example 8. Dealer paid in silver: the approved ₹5,150

A registered dealer in our state supplies articles with 500.000 g pure silver at ₹185 per gram (₹92,500) and charges of ₹5,000. The shop gives 500.000 g of its own silver on the day the ERP rate is also ₹185.

| Paper | Taxable | GST 3% | Total |
| --- | --- | --- | --- |
| Dealer’s tax invoice to us | ₹97,500 | ₹2,925 | ₹1,00,425 |
| Our Metal Invoice MI2627-00001 | ₹92,500 | ₹2,775 | ₹95,275 |
| Difference paid in money | ₹5,000 | ₹150 | **₹5,150** |

The dealer ledger shows it in four lines. Plus means we owe the dealer.

| Entry | Money | Pure silver | Balance after |
| --- | --- | --- | --- |
| Purchase posted (₹5,000 + ₹2,925) | +7,925.00 | +500.000 g | ₹7,925.00 and 500.000 g |
| Pay metal | 0.00 | −500.000 g | ₹7,925.00 and 0 g |
| **GST on Metal Invoice MI2627-00001 (new line)** | **−2,775.00** | 0 | **₹5,150.00** and 0 g |
| Pay money | −5,150.00 | 0 | 0 and 0 g |

- **Shop Metal Stock:** −500.000 g, once, from Pay metal. The Metal Invoice moves nothing.
- **Day Book:** ₹5,150 paid, once.
- **Return:** our ₹92,500 / ₹2,775 goes to Table 4 of the month the silver was given. The dealer’s ₹2,925 appears in the Purchase Register and as possible credit for Phase 2.
- **If the day’s rate differs** from the purchase rate, the Metal Invoice uses the day’s rate. The grams still settle exactly.

**Correction in the same month.** The silver was really 400.000 g. The Dealer Transaction is amended: today’s reversal lines run, then the new ones. MI2627-00001 revision 2 shows ₹74,000 + ₹2,220. The dealer balance before the money payment becomes ₹5,705.00 and 100.000 g.

**The same correction after the month.** MI2627-00001 stays. A Credit Note for ₹18,500 + ₹555 is issued in the current month. The ledger ends at the same ₹5,705.00 and 100.000 g.

### Example 8a. Silver given against an older purchase (D2)

A purchase of October, before the start date, still owes the dealer 100.000 g and ₹515. On 10 December, after the start date, the shop gives 100.000 g. The ERP rate that day is ₹190.

| Entry | Money | Pure silver | Balance after |
| --- | --- | --- | --- |
| Old purchase, unchanged | +515.00 | +100.000 g | ₹515.00 and 100.000 g |
| Pay metal | 0.00 | −100.000 g | ₹515.00 and 0 g |
| GST on Metal Invoice MI2627-00002 | −570.00 | 0 | **The dealer owes us ₹55.00** |
| Receive money | +55.00 | 0 | 0 |

- **Metal Invoice:** 100.000 × 190 = ₹19,000 + GST ₹570, showing the old purchase’s Receipt No.
- **Shop Metal Stock:** −100.000 g, once.
- **Return:** ₹19,000 / ₹570 in December. October is not touched.

### Example 8b. Silver received from a dealer (D5)

A registered dealer in our state owes the shop ₹1,00,000. On 12 December it gives 500.000 g of pure silver at ₹190.

| # | Step | Result |
| --- | --- | --- |
| 1 | Original balance | Dealer owes us ₹1,00,000.00 |
| 2 | Silver received | 500.000 g pure |
| 3 | Silver value | 500.000 × 190 = ₹95,000.00 |
| 4 | Taxable value on the dealer’s invoice | ₹95,000.00 |
| 5 | GST | CGST ₹1,425.00 + SGST ₹1,425.00 = ₹2,850.00 |
| 6 | Dealer’s invoice total | **₹97,850.00** |
| 7 | Stock | Shop Metal Stock +500.000 g, recorded at ₹95,000.00 without GST |
| 8 | Dealer ledger | ₹95,000.00 for the silver, and ₹2,850.00 as “GST on dealer’s invoice” |
| 9 | Balance left | Dealer owes us **₹2,150.00** |
| 10 | Input credit | ₹2,850.00 listed as pending; not claimed, not a cost |
| 11 | Phase 2 | Marks the ₹2,850.00 as claimed or not claimable. Ledger and stock do not move again. |

| Ledger entry | Money | Balance after |
| --- | --- | --- |
| Before |  | Dealer owes ₹1,00,000.00 |
| Receive metal, 500.000 g | +95,000.00 | Dealer owes ₹5,000.00 |
| GST on dealer’s invoice | +2,850.00 | Dealer owes ₹2,150.00 |
| Receive money, later | +2,150.00 | 0 |

**In Phase 2.** If the credit is allowed, ₹2,850 moves from pending to claimed. If it is not, ₹2,850 becomes a cost once, by your decision 21. The dealer’s balance stays the same both ways.

**If the dealer owed only ₹95,000.** After the silver the debt is zero, and the shop owes the dealer ₹2,850. It is an open item, paid through Pay money.

**If the dealer owed 100.000 g.** The grams settle exactly. The invoice shows ₹19,000 + ₹570, and the shop owes the dealer ₹570 in money.

**If the entry is corrected to 480.000 g.** The old lines are reversed. The new ones are ₹91,200.00 + ₹2,736.00, and the dealer owes ₹6,064.00. Shop Metal Stock ends at +480.000 g.

### Example 9. Old silver exchange

A new piece costs ₹10,000 + ₹300 = ₹10,300.

| Old silver value | Customer | Purchase Voucher PV2627-00001 |
| --- | --- | --- |
| ₹4,000 | Pays ₹6,300 | ₹4,000, internal |
| ₹12,000 | Receives ₹1,700 | ₹12,000, with the ₹1,700 payout and its mode |

GST on the sale is ₹300 both times. The old silver enters Old Silver as today. Cash paid out to one customer in a day may not exceed the ₹10,000 limit while that setting is on. UPI, bank and credit do not count.

### Example 10. Savings Scheme redemption

Silver value ₹10,000. The ₹1,500 making charge is waived. The chit is worth ₹6,500: ₹6,000 paid in and ₹500 bonus.

| Part | Result |
| --- | --- |
| Bill | ₹11,500 − ₹1,500 waived = taxable ₹10,000 + ₹300 = ₹10,300 |
| Paid by | Savings Scheme ₹6,500; customer ₹3,800 |
| Tax document | One invoice for ₹10,300, with the scheme shown as a payment |
| Scheme | Chit used once, by the existing entry; the ₹500 bonus goes to Profit & Loss as today |
| Return | ₹10,000 / ₹300, in the month of the bill |

### Example 11. Repair advance over two months

Amount Charged ₹1,000 + 18% = ₹1,180. The customer pays ₹300 on 25 November and ₹880 on 4 December.

| Month | Document | Return | Shown to the accountant |
| --- | --- | --- | --- |
| November | Advance receipt ₹300, internal | Nothing | “Repair advances held: ₹300, tax inside ₹45.76”, open statutory exception |
| December | Invoice for ₹1,000 + CGST ₹90 + SGST ₹90, code 9987 | ₹1,000 / ₹180 | November item closed by the invoice, difference in timing kept on record |

### Example 12. Tagged piece given as a gift

The shop holds three pieces: T-1001 at ₹1,800, T-1002 at ₹4,000 and T-1003 at ₹6,000. T-1002 is sold for ₹5,500 + GST ₹165. T-1001, a pendant, is given with that bill.

| Part | Result |
| --- | --- |
| Stock value before | 1,800 + 4,000 + 6,000 = ₹11,800 |
| T-1002 | In stock → Sold. Cost of goods sold ₹4,000. |
| T-1001 | In stock → **Gifted**. Gift record: tag, HSN 711311, cost ₹1,800, recipient, bill number. |
| Stock value after | ₹6,000, which is 11,800 − 4,000 − 1,800 |
| Invoice and customer balance | Only T-1002: ₹5,665. The gift is on neither. |
| Phase 2 | Purchase credit of about ₹54 (3% of ₹1,800) listed for reversal. Not in Profit & Loss in 1B. |

| Profit & Loss | ₹ |
| --- | --- |
| Net sales | 5,500 |
| Cost of goods sold | −4,000 |
| Gross profit | 1,500 |
| Expenses | 0 |
| **Gifts given** | **−1,800** |
| Net profit | **−300** |

Each rupee of cost is used once: ₹4,000 in cost of goods, ₹1,800 in Gifts given, ₹6,000 still in stock. No sale is made for the gift.

**The same piece given to a scheme member** gives the same result, linked to the chit. **A ₹300 box bought as a gift** is in Expenses from the day it was bought. It shows in the Gift Register but not in Gifts given. **If the gift is cancelled**, the piece is In stock again, stock value is ₹7,800 and Gifts given is 0.

### Example 13. GSTR-1A correction

Invoice S2627-00055 to a business is ₹40,000 + ₹1,200. On 11 December the accountant types ₹4,000 + ₹120 on the portal by mistake.

| Date | Step in the ERP | November as filed |
| --- | --- | --- |
| 11 Dec | GSTR-1 recorded with portal totals. The ERP shows ₹36,000 / ₹1,080 too little. | ₹4,000 / ₹120 for this invoice |
| 13 Dec | Admin opens a correction, route GSTR-1A | Correction open; GSTR-3B cannot be recorded |
| 14 Dec | Accountant files GSTR-1A; Admin records ARN | ₹40,000 / ₹1,200 |
| 19 Dec | GSTR-3B recorded | November locked for good |

The bill, invoice, ledger and stock never change. If the mistake is found on 5 January, the route is an amendment in Table 9A of a later GSTR-1.

### Example 14. Three months without counting twice

All figures are taxable values.

| Month | Documents | Return | GST |
| --- | --- | --- | --- |
| November | Bill A 10,000 + bill B 5,000 | ₹15,000 | ₹450 |
| December | Bill C 12,000 + item added to A 3,000 + Debit Note on B 500 − Credit Note on A 2,000 | ₹13,500 | ₹405 |
| January | Bill D 6,000 − Credit Note cancelling B 5,500 | ₹500 | ₹15 |
| **Total** |  | **₹29,000** | **₹870** |

| Check | Result |
| --- | --- |
| Bill A | 10,000 + 3,000 − 2,000 = ₹11,000 |
| Bill B | 5,000 + 500 − 5,500 = ₹0, cancelled |
| All bills today | 11,000 + 0 + 12,000 + 6,000 = **₹29,000**, equal to the three returns |
| November, Sales report today | 15,000 + 3,000 + 500 − 2,000 − 5,500 = ₹11,000, explained document by document |
| The wrong way | Bills today plus notes: 29,000 + 500 − 2,000 − 5,500 = ₹22,000. The ERP never does this. |

## 7. Statutory decision register and unresolved compliance exceptions

Twenty points are open or recorded, in one list. It joins the ten conflicts, the four portal points, the six new questions and the five from Phase 1A, without repeats, and adds one from D5. **None of them stops development.** Five stop the shop release, twelve stop only the start date and a month’s filing readiness, and three are only recorded.

I am not a tax adviser. The accountant should confirm every line here.

### 7.1 The one list

**Release** = the new program is installed in the shop. **Start** = the GST start date may be set. **Filing** = a month with such a case is not shown as ready until it is resolved or the accountant’s written position is recorded.

| # | Approved decision | Law or uncertainty, and what to ask | What the ERP does | Safeguard | Blocks |
| --- | --- | --- | --- | --- | --- |
| 1 | An issued invoice is revised under the same number until the month ends | The law corrects an issued invoice by a credit or debit note (s.34). [Rule 53](https://gstzen.in/a/revised-tax-invoice-and-credit-or-debit-notes-cgst-rule-53.html) names a “revised invoice” for the time before registration. **Ask:** is this acceptable, above all for business buyers? | Makes revision 2 under the same number | Every revision kept; revised business invoices listed one by one; reminder to send the new copy | Start, Filing |
| 2 | A bill cancelled in the same month cancels its number, even after delivery | Returned goods normally need a credit note. **Ask:** is cancelling enough after delivery? | Cancels and keeps the number | Listed, with “goods had been delivered” marked | Start, Filing |
| 3 | A counter sale to a consumer from another state is local | IGST s.10(1)(ca) points to the state on the invoice. **Ask:** written confirmation with the reason | CGST + SGST | Address printed; monthly list with value and tax | Start, Filing |
| 4 | No GST on a repair advance | Tax on a service advance is due when received (s.13(2)); Table 11 exists for it. **Ask:** written confirmation with the reason | GST only on the final bill | Monthly list of advances held, with the tax inside | Start, Filing |
| 5 | A Credit Note is issued even without a customer address (D4) | Rule 53(1A) asks for name, address and state of an unregistered customer on every note. **Ask:** may the address be added later by a details record, and what if the month is already filed? | Issues, numbers and prints the note; shows a warning | Always counted in its own month; listed; original never changed; no invented address | Start, Filing |
| 6 | Earlier-month sale dates are refused | A real missed sale must still be reported. **Ask:** in which table and month, and with what interest? | “Record a missed sale”, Admin only, dated today with the real supply date | Always listed as an exception | Start, Filing |
| 7 | A later Credit Note reduces the shop’s tax | Only until 30 November after the year. A consumer must really get the tax back; a business buyer must reverse the credit ([summary of s.34](https://studycaller.com/sections/gst/cgst-section-34-credit-and-debit-notes)). | Issues the note | Late notes marked “no tax effect”; business notes listed for the buyer’s reversal | Nothing, recorded |
| 8 | A wrong tax type is corrected by Credit Note and new invoice | A separate refund route exists (s.77); the two must not be mixed | Credit Note and new invoice only | The correction record says which route was used | Nothing, recorded |
| 9 | Scheme bonus, offer and Weight gain are payments | A discount on the invoice would lower the tax; the approved way pays more, not less | Full value taxed | None needed | Nothing, settled |
| 10 | Notes may be made against Zinger or pre-register bills | The return needs the original number, date and month. **Ask:** how should these be reported? | Carries the old number and date | Held until the accountant confirms | Start, Filing |
| 11 | Silver given is a Metal Invoice, also against older purchases (D2) | **Ask:** is the ERP’s 99.9 rate of the day the right value; is the code 7106 or 7112; is an invoice right when the old purchase was billed on charges only? | Invoice at the day’s rate, with 3% GST | Old purchase number shown; listed apart in the first months | Start, Filing |
| 12 | GST on silver received counts in the dealer’s account at once (D5) | A dealer may return silver against goods we sent back. **Ask:** is that the dealer’s invoice to us, or our Credit Note on the Metal Invoice? | Records the dealer’s invoice; credit stays pending | Silver received against a Purchase Return is listed | Start, Filing |
| 13 | Codes 711311, 7114, 7118, 7106, 7112, 9987 | **Ask:** are all six right for the shop’s goods? | Uses them from Settings → GST | Changed in Settings from a date | Release |
| 14 | 3% on goods, 18% on repairs | **Ask:** are the rates right, with no later 2026 change? | Uses them by date | Same | Release |
| 15 | Repairs under 9987 | **Ask:** the current entry after April 2019, and its date | Shows “Not confirmed” | No date is stated as fact | Release |
| 16 | Weights reported in grams | **Ask:** is GMS right for 7106 and 7112 on the portal? | Uses GMS | Unit kept in Settings | Release |
| 17 | Invoice layout as approved | **Ask:** does our print carry every compulsory field? | Prints seller, GSTIN, address, buyer, state, HSN, tax | A missing field is added before release | Release |
| 18 | Documents Issued is prepared | Not verified: the exact document types in Table 13, and the row for Self-Invoices. **Ask:** check on the portal | Lists each series | Marked “to check” in the pack | Start, Filing |
| 19 | Consumer sales are shown after notes | Not verified: whether Table 7 accepts a negative total. **Ask:** what to enter then? | Shows the true negative figure | Never changed to zero; listed | Start, Filing |
| 20 | HSN summary for business and consumer sales | Not verified: whether the consumer part is compulsory; published sources disagree | Prepares both parts | Nothing left out | Start, Filing |

### 7.2 What I verified for this design

| Point | Result | Source |
| --- | --- | --- |
| GSTR-1A | Same month only, once, before GSTR-3B; missed records may be added; buyer GSTIN cannot be changed | [GST Portal](https://tutorial.gst.gov.in/userguide/returns/FAQs_Creation_of_Outward_Supplies_Return_in_GSTR-1A.htm) |
| Sales tax in GSTR-3B | Not editable since July 2025; other-state part since November 2025 | [Advisory 1](https://www.mahagst.gov.in/public/uploads/gstnadvisory/1760596521_352%20Advisory%20regarding%20non-editable%20of%20auto-populated%20liability%20in%20GSTR-3B.pdf), [advisory 2](https://www.mahagst.gov.in/public/uploads/gstnadvisory/1768891338_386%20Advisory%20on%20reporting%20values%20in%20Table%203.2%20of%20GSTR-3B.pdf) |
| Large other-state consumer invoice | Above ₹1,00,000 since August 2024 | [GSTR-1 guide](https://tutorial.gst.gov.in/userguide/returns/Creation_of_Outward_Supplies_Return_in_GSTR-1.htm) |
| Small consumer sales | Reported after credit and debit notes | [GSTR-1 questions](https://tutorial.gst.gov.in/userguide/returns/GSTR_1.htm) |
| HSN summary | Business and consumer apart; code from a list; 4 digits up to ₹5 crore turnover | Same two pages |
| Documents issued (Table 13) | Required whenever sales are reported | Same page |
| Consumer bill of ₹50,000 or more | Name, address, delivery address and state needed; the limit is on the taxable value | [Rule 46 copy](https://gstzen.in/a/tax-invoice-cgst-rule-46.html) |
| Invoice copies | Goods: three marked copies; services: two | [Rule 48 copy](https://www.gstzen.in/a/manner-of-issuing-invoice-cgst-rule-48.html) |
| Changes from 1 November 2026 | A discount given after the sale can use a credit note without an earlier agreement, if the business buyer reverses the credit | [TaxGuru summary](https://taxguru.in/goods-and-service-tax/gst-amendments-effective-1-november-2026-discounts-credit-notes-refunds.html) |
| 1 January 2027 e-invoicing of reverse charge | Applies to businesses above the e-invoice limit; by your turnover answer the shop is below | [Taxonation summary](https://www.taxonation.ai/blog/gst-notifications-03-2026-04-2026-05-2026-central-tax-key-changes-changes-to-discounts-refunds-e-invoicing-and-registration-explained) |

The rule copies and the two summaries are not government pages. The official CBIC pages for these rules could not be opened from here.

Items 1 to 4 were already answered in principle. They stay here only because the law reads differently, so the accountant’s written position is needed. The other business rules are not asked again. Items 13 to 17 are the Phase 1A conditions in `docs/proposals/GST_PHASE_1A.md` §7.

## 8. Implementation sequence

Phase 1B would be built in three batches, each with one migration and one pull request, and released to the shop once. The start date stays empty throughout, so every batch can be merged without changing how the shop works.

| Batch | Contents | Needs |
| --- | --- | --- |
| **1. Documents** | GST options; number series; saved invoice copies and revisions; Credit Notes, Debit Notes and added invoices with their links (D1); missing-address warning and details record (D4); Correct invoice; place of supply; date and cash limits; Purchase Voucher; prints, Documents list and Bill Statement | Phase 1A |
| **2. Dealers and gifts** | Silver as two sales: Metal Invoice, also for older purchases (D2); silver received with its GST ledger line (D5); Purchase GST basis; dealer credit notes; Self-Invoice; gift items, one gift record, tagged gifts and the Gifts given line (D3) | Batch 1 |
| **3. Months and returns** | Periods, filing records and locks; Registers; GSTR-1; provisional GSTR-3B; reconciliation and exceptions; corrections and missed sale; Overview; Accountant role and pack | Batches 1 and 2 |

### Order inside batch 1

1. Tables, triggers and options.
2. The document service: one place that numbers, saves and checks every document. Nothing else may write these tables.
3. New bills and repair bills.
4. Edit and Cancel, with one calculation shared by the preview and the save.
5. Screens and prints.

### Code that changes

| Area | Change |
| --- | --- |
| `app/modules/gst/` | New files for documents, series, notes, periods, returns and reconciliation |
| `sales/service.py`, `edit.py`, `cancel.py` | One call to the document service just before the existing commit; branch lock added in Edit |
| `dealer_transactions/service.py` | Metal Invoice call; GST allocation and its ledger line |
| `purchases/`, `purchase_returns/`, `schemes/` | GST basis rule, dealer credit note card, gift fields |
| `inventory/` | Gifted status in stock checks, reports and history |
| `print_settings/` | Keeps artwork used by issued documents |
| Frontend | New `features/gst/` pages on the existing report kit; the existing invoice sheet reads the saved copy |

No new dependency is needed. No pricing, discount, coupon, scheme, refund or rounding code changes.

### Approvals

| When | What you approve |
| --- | --- |
| Now, once | This design and “Start changes”: all three batches, their migrations on scratch databases, commits, pushes and pull requests |
| Your choice in the same message | Whether each batch may be merged into the integration branch by itself, when the full local run and the strict CI gate are both green and nothing departs from this design |
| After batch 3 | Release to `master` and the shop, with the live database upgrade |
| Later | The start date |

I would stop in between only if the code shows something this design did not foresee, or a rule here turns out to need a change.

### Place in the roadmap

Building can start before the Zinger migration. The start date must come after it: dealer GSTINs, states and customer details come from that import.

## 9. Testing and release plan

Tax totals, numbering, locks and migrations are tested most heavily, because a mistake there reaches a filed return. All tests use invented data and scratch databases, never `silvix.db`.

### What is tested

| Area | Main tests |
| --- | --- |
| Documents | Every line of the table in 3.3; one edit giving a Credit Note, Debit Note and invoice together; notes never above the original; leftover paisa; added invoice revised in its own month |
| Added invoices (D1) | Next sale number with two users at once; links to the bill and original; still one sale, one stock movement, one payment, one ledger posting |
| Missing address (D4) | Note issued, printed and counted; Edit, Cancel and refund not blocked; details record changes no number, date, amount or month; still possible after filing |
| Payments | Notes on bills paid by cash, coupon, order advance, Savings Scheme and old silver; no second ledger, stock, Day Book, coupon or scheme entry |
| Saved copies | A reprint is identical after changing the address, logo, settings and rates; the database refuses changes and deletes |
| Numbers | Two users at once; a failed save leaves no gap; 31 March to 1 April; cancelled numbers |
| Dates | Midnight at month end, in India time; every screen and the server refuse an earlier month |
| Silver given (D2) | The ₹5,150 and ₹55 examples line by line; amend and cancel in the same and a later month; GST above the money owed; setting switched on and off |
| Silver received (D5) | The ₹2,150 example line by line; full settlement; gram settlement; dealer without GSTIN; same invoice twice refused; amend and cancel; balance equals the sum of its open items |
| Months | Every allowed and refused step; two Admins at once; nothing dropped from a filing silently |
| Returns | Each GSTR-1 table; consumer notes only once; the three-month example to the paisa; the wrong ₹22,000 result can never appear |
| Gifts (D3) | Tagged piece cannot be sold, returned or voided; cancelling restores it; stock value and Profit & Loss as in example 12; bought gifts and scheme costs not counted twice |
| Permissions | Each new permission allowed and refused; the Accountant cannot change anything or see cost |
| Before the start date | Bills, edits, purchases and dealer entries behave exactly as today |

All existing business-rule tests stay. A new test is added only for a rule that has none.

A random test also makes many edits, returns and cancellations over several months and checks after each step that all documents add up to all bills.

### Where tests run

- **While building:** only the tests of the changed module.
- **PostgreSQL:** number series, month locks, two edits at once, dealer silver and gifts of one piece, and all three migrations. They are listed in `backend/ci/postgres_tests.txt`.
- **Before each pull request:** full local run on SQLite, because branch protection is not on yet, plus the financial and migration rules of CLAUDE.md §12.
- **CI:** the full gate from PRs [#64](https://github.com/Vishnu-Ram-Jain/ERP/pull/64), [#65](https://github.com/Vishnu-Ram-Jain/ERP/pull/65) and [#67](https://github.com/Vishnu-Ram-Jain/ERP/pull/67). A green result is not repeated on the same commit.
- **Screens:** one manual walk of the 14 examples on a scratch copy at the end of batch 3.

### Release to the shop

1. Branch protection is settled, or you confirm releasing without it.
2. Phase 1A and 1B go to `master` in one release, after your approval.
3. The backup, upgrade and rollback are rehearsed on a scratch copy; bills, ledgers and stock must match before and after.
4. The live database is upgraded with a fresh backup, by the existing checklist.
5. The start date stays empty. The shop works as before.

### Turning GST on

| Condition | Who |
| --- | --- |
| Every item marked Release or Start in section 7.1 answered | Accountant, through you |
| Zinger import finished and its GST status reviewed | You and me |
| Registration, HSN clean-up and gift items entered in Settings | You |
| Dealer GSTINs and states complete, or the gaps accepted | You |
| The last filed months given to the ERP | You, asked once at that time |
| One full month prepared both ways, ERP and today’s method, on a scratch copy, with no unexplained difference | Accountant and me |
| Start date approved, first day of a month | You |

### If something goes wrong

Before the first tax document, the release can be undone fully. After it, numbers already given to customers cannot be taken back. The shop would then get a corrected version, and the GST screens would show the month as Provisional until it is fixed.

## 10. Your decisions D1 to D5

All five are decided and built into the sections above. No business decision is left open for Phase 1B.

| # | Decision | Where |
| --- | --- | --- |
| D1 | An added invoice takes the next normal sale number, linked to its bill and documents | 3.3, 3.8, 4.5, example 5 |
| D2 | Silver given from the start date gets a Metal Invoice, also for older purchases. The accountant confirms before activation. | 3.9, 4.13, example 8a |
| D3 | A tagged gift’s cost is a separate Gifts given line | 3.11, 4.14, example 12 |
| D4 | A Credit Note is issued without an address, with a warning, an exception and a later details record | 3.3, 4.12, example 6a |
| D5 | GST on silver received counts in the dealer’s account at once; input credit waits for Phase 2 | 3.9a, 4.13, example 8b |

### What your approval covers

- The database design in section 4, including the three migrations.
- The dealer ledger line “GST on Metal Invoice”, as shown in example 8, its twin “GST on dealer’s invoice”, as shown in example 8b, and the open item when GST is more than the money owed.
- The GST basis fixed to Whole Purchase for purchases that owe grams, while the setting is on.
- The Gifted stock status and the Gifts given line, as shown in example 12.
- The Accountant role, read and export only.
- “Record a missed sale”, Admin only.

It does not cover merging, releasing, upgrading the live database or choosing the start date. Those stay separate approvals.
