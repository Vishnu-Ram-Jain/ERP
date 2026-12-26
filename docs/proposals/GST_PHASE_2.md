# GST Phase 2: detailed design

**Approved by the owner on 2026-12-26 ("Final Design Approval and Start Changes"), the four decisions, the six amendments and
twelve technical safeguards included.** This is the approved design text; every figure, name and number in it is invented. Where a
safeguard of the approval is stricter than this text, the safeguard counts ([GST_MODULE.md](../GST_MODULE.md) §7 lists them, what
was built and where it differs). Merge, release, shop database and GST start date each need their own approval.

## 1. Summary

Phase 2 follows every rupee of GST the shop pays to a supplier until it is claimed, reversed or added to cost. It then completes the GSTR-3B.

**How it works, in five rules**

1. **Recording GST never claims it.** A credit starts as pending. A person confirms it only after it is found in the uploaded GSTR-2B.
2. **A claim exists only when GSTR-3B is recorded as filed.** Until then the ERP shows a proposal.
3. **Every amount sits in one place.** Recorded GST always equals pending + eligible + claimed + blocked + reversed + reduced by credit notes.
4. **GST that cannot be claimed becomes a cost once.** It is kept beside the Purchase Value, never inside it, so returns and dealer balances stay right.
5. **Filed months never change.** A correction is a new entry in an open month.

**What changes in the shop’s figures**

| Figure | Today | After Phase 2 |
| --- | --- | --- |
| Dealer balance | Includes the supplier’s GST | Same. It falls by the returned goods’ GST when the dealer’s credit note is recorded |
| Cost of a piece | Purchase Value without GST | Same, plus a separate “GST in cost” when the GST cannot be claimed |
| Expenses in Profit & Loss | Full amount paid | Full amount less the GST that can be claimed |
| Sold bills | Frozen | Still frozen. Later unclaimable GST is a separate line in the month it becomes known |
| Day Book | No GST payments | GST paid to the government, shown once |

**Status:** the owner accepted all four Phase 2 decisions, and then the design with six amendments, on 26 December 2026. The amendments are now in this document (sections 5, 6, 10, 12, 14 and 16). Two confirmations are open: the interest method (point 22, GST consultant) and the GSTR-3B table for manual credit note reversals (point 23, accountant). They do not block development. They block finalising a return that has such a case.

Plan: four batches, each with one migration and one pull request, and one release to the shop.

## 2. Scope and baseline

The base is integration commit `9313833` with one database head, `f1a6d3c8e5b7`. All 38 Phase 0 decisions, D1–D5 and the Cash & Carry silver rule stand unchanged.

**In Phase 2**

- Credit register for purchases, silver received, expenses, direct purchases, supplier notes and reverse charge
- GSTR-2B upload, matching and manual decisions
- 180-day rule, and the rule for dealers who do not file
- GST part of Purchase Returns
- Unclaimable GST in cost and profit
- Complete GSTR-3B, dashboard and accountant pack

**Not in Phase 2**

- Job work, imports, Input Service Distributor credit, e-invoicing and e-way bills
- Any connection to the GST portal, filing or payment by the ERP
- Backfilling of existing sample records

**What the merged code gives us to build on**

| Already there | Used in Phase 2 for |
| --- | --- |
| GST rate, split and supplier GSTIN saved on each purchase | Register amounts |
| `dealer_transaction_gst`: GST and supplier invoice of silver received | Register amounts |
| `dealer_transaction_allocations`: what each settlement paid on each purchase | 180-day rule. No second payment table |
| `purchase_return_applications` and the dealer ledger | GST part of a return |
| `purchase_return_credit_notes`: today a record only | The supplier note, extended |
| Self-Invoice series and `gst_options` with dates | Reverse charge |
| Months, filings with frozen copies, exceptions, statutory answers | GSTR-3B and the locks |

**Two gaps found while reading the code**

1. Dealer Transactions refuse advances. That is an approved rule and stays.
2. There is no entry to set off what a dealer owes us against what we owe the dealer. Decision 4 adds one.

## 3. ITC register and states

The register holds one row per supplier document. Its GST is divided by amount, because one invoice can be partly claimed and partly blocked.

### What enters the register

| Source | Row is created when |
| --- | --- |
| Purchase from a dealer | It is posted |
| Silver received from a dealer | The Receive transaction is saved with its GST |
| Expense or direct purchase with a GST bill | The bill details are saved |
| Supplier credit or debit note | The note is recorded |
| Reverse charge | The Self-Invoice, or the supplier’s reverse charge invoice, is recorded |

A purchase without GST makes no row. Gifts make no row of their own: they change the row of the goods given away.

### The states

| State | Meaning | Who or what moves it |
| --- | --- | --- |
| GST recorded | The full GST of the document | Program, from the source record |
| Pending verification | Not yet proved | Program |
| Eligible | Found in GSTR-2B and confirmed | A person with the credit permission |
| Claimed | Inside a filed GSTR-3B | Recording GSTR-3B as filed |
| Blocked / ineligible | Can never be claimed; becomes cost | A person, with a reason. Gifts: the program |
| Temporarily reversed | Given back for now | 180 days, dealer has not filed, or a mistake found |
| Permanently reversed | Given back for good; becomes cost | A person, with a reason. Gifts: the program |
| Reclaimed | Claimed again after the cause is cured | A person confirms; filing completes it |

Reclaimed GST counts as claimed again, and the register keeps showing that it was reclaimed.

A supplier’s credit note lowers the amount in whichever state it is. That part is shown as “reduced by credit notes”.

### What must be true before a credit can be eligible

1. The shop’s and the supplier’s GSTIN, the invoice number and date are present.
2. The supplier is a regular taxpayer.
3. The goods are posted as received, or the service is recorded as an expense.
4. The document is in an uploaded GSTR-2B with “ITC available”.
5. It is not in a blocked category.
6. The time limit has not passed: 30 November after the financial year, or the annual return if earlier.
7. The returned part of the goods is held back until the supplier’s credit note is settled.

A passed check only makes the row “ready to confirm”. The program never confirms by itself. If the ERP and GSTR-2B differ, the lower tax is claimed and the rest stays pending.

### Tracing and history

- Each row opens its purchase, settlement, expense, note or Self-Invoice, and the GSTR-2B line matched to it.
- Every movement is a new line with amount, month, reason, person and time. Nothing is edited or deleted.
- If a purchase is amended before the claim, its row follows. After the claim, the difference becomes an exception to decide.

## 4. GSTR-2B upload and matching

An authorised person downloads the file from the portal and uploads it. The ERP compares it with the register and never changes a purchase.

### File format: what I could verify

| Point | Finding | Source |
| --- | --- | --- |
| Formats | The portal gives the full detail as JSON or Excel. The PDF is a summary only | [GST portal manual](https://tutorial.gst.gov.in/userguide/returns/Manual_gstr2b.htm) (official) |
| Over 1,000 documents | Details are only in the downloaded file | Same |
| Tables | Invoices, credit and debit notes, their amendments, reversed and rejected credit, ISD, imports, e-commerce | Same |
| JSON fields | Supplier GSTIN, name, filing date and period; invoice number, date, value, place, reverse charge, credit available and reason; taxable value and each tax | Two published samples agree: [an API provider](https://developer.sandbox.co.in/api-reference/gst/compliance/endpoints/taxpayer/gstr-2b/document) and [an open-source GST program](https://github.com/resilient-tech/india-compliance/blob/develop/india_compliance/gst_india/data/test_gstr_2b_v4_0.json) |
| Large files | May come in several parts | Same |

There are two layouts. Files from before late 2024 also hold the tax per item. Since then each document has only its totals, as the [official change notice](https://developer.gst.gov.in/pages/apiportal/data/ReleaseNotes/CR25787_Rel_Notes_G2B.pdf) of 30 August 2024 says. The newer layout also has a list of rejected documents. The open-source program reads a file downloaded from the portal in this same layout. I found no official public list of the fields.

**Proposal:** build the JSON upload from this published layout, with invented test data. Both layouts are read. Excel is not needed. The first file the shop uploads is also the final check: if the portal’s file differs, the ERP refuses it, saves nothing and says which part it did not know.

### Upload steps

1. Choose the month and the file, or all its parts.
2. The ERP checks it. Nothing is saved yet.
3. A preview shows documents and tax per table, new and changed documents, and anything unknown.
4. Confirm. The file’s documents are saved and matched.

### What is refused

- A file of another GSTIN or another month
- The same file again (its fingerprint is compared)
- A file with a missing part, an unknown structure or totals that do not add up. A file is taken whole or not at all

A newer file for the same month replaces the earlier one. The earlier one is kept. Decisions on unchanged documents carry over; changed or missing documents are listed. After GSTR-3B is recorded, a newer file changes nothing in that month: differences go to the next open month.

### Matching rules

Invoice numbers are compared without spaces, dashes, slashes, capital letters or leading zeros. The original number is always shown.

| Result | Rule | What happens |
| --- | --- | --- |
| Exact | Same GSTIN, document type, number, date; taxable value and each tax within ₹1 | Linked. Still needs confirming as eligible |
| Amount difference | Same GSTIN, type and number; amounts differ | Linked and listed. Lower tax can be claimed |
| Probable | Same GSTIN and amounts, but number or date differs; or another GSTIN of the same PAN | Suggested only. A person accepts or refuses, with a reason |
| Only in GSTR-2B | No ERP document | Listed as “missing in the ERP”: enter it, or mark “not ours” |
| Only in the ERP | Not in any uploaded file | Stays pending and is checked again with every later file |
| Duplicate | Two lines or two ERP documents for one invoice | Both held until decided |
| Amended | The supplier changed an earlier invoice or note | Linked to the original; the difference is shown |
| Later month | An earlier ERP invoice appears later | Linked. Claimed in the later month |

Together, all ERP documents linked to one GSTR-2B line can never claim more than that line’s tax.

### Manual decisions

Link, unlink, accept a difference, mark “not ours”, or hold for later. Each needs a reason of at least 5 characters and is kept in the history.

The portal’s Invoice Management System lets the shop accept, reject or keep a document pending. The ERP only suggests the action beside each line, because the accountant acts on the portal.

### Summary

Counts and tax by result, by supplier and by month. Every number opens its list.

## 5. The 180-day rule

If a dealer’s invoice is not fully paid within 180 days, the unpaid share of its claimed GST is given back. It is claimed again when the dealer is paid.

### How the unpaid share is found

The ERP reads the existing open balance of each purchase. No payment is stored twice.

> **Unpaid share** = unpaid amount ÷ invoice value of the goods kept, both including GST
>
> **Reversal** = claimed GST of the goods kept × unpaid share, for each tax, rounded to the paisa

| Case | How it counts |
| --- | --- |
| Invoice date | Day 0. The last day is invoice date + 180. If the date is missing, the purchase is listed and nothing is guessed |
| Money paid | On the date of the Dealer Transaction, for the purchase it was allocated to |
| Silver given against money owed | The rupee value settled, by the Metal Invoice at the day’s rate |
| Bill settled in grams | Share of the grams still open × the invoice value of that silver. Today’s rate is never used |
| Set-off with the dealer | Counts on the date of the Adjust entry (decision 4), with both documents named |
| Advance paid earlier | New advances stay refused. An old amount the dealer owes us, for example from Zinger, counts once it is set off |
| Returned goods | Taken out of both sides. Their GST follows the credit note (section 6) |
| Cash & Carry | Paid on the day; never listed unless something stays open |
| Payment changed or cancelled | The share is worked out again. In an open month the proposal changes; after filing, a new entry goes to an open month |
| Reverse charge | Outside this rule |

### Steps

1. The dashboard warns 60, 30 and 7 days before the last day, with the GST at risk.
2. After the last day, the ERP proposes a temporary reversal in the next month’s GSTR-3B.
3. A person reviews and confirms it. GSTR-3B cannot be recorded while a due reversal is undecided.
4. When the dealer is paid, fully or partly, the ERP proposes the reclaim for that month, in the same proportion.
5. The reclaim can never exceed what was reversed. The yearly time limit does not apply to it.

GST that was never claimed is not reversed. It simply cannot be claimed until the unpaid share is paid.

### Interest

The ERP calculates the interest; a person reviews it before it enters GSTR-3B.

The rate is 18% a year, by days ÷ 365, from a dated setting. There are two readings of the law, so the method is also a dated setting:

|  | Method A, conservative | Method B |
| --- | --- | --- |
| Section 50 | (1) | (3) |
| Interest is due | Always | Only on the parts of the credit actually used |
| Runs from | The day the credit was claimed | The day each part was used |
| Runs to | The day it is reversed | The day it is reversed |

- The setting starts empty. The Admin enters the method after the GST consultant confirms it, with that person’s name and the date.
- Until then the screen shows both amounts for comparison. Neither enters GSTR-3B, and a return with such a case cannot be finalised (section 10).

### Method B: credit used in parts

1. **Source:** the portal’s Electronic Credit Ledger. The Admin enters every credit and debit from the claim day to the reversal day, with the balance per tax.
2. **Comparison:** after each entry, the ERP compares the total balance of IGST, CGST and SGST with the credit to be reversed. Cess is not counted.
3. **Used part:** when the balance is lower, the difference is used. Each new low adds a further part with its own start date.
4. **Start date:** for use through a return, its due date or filing date, whichever is earlier. For any other use, the day of the debit.
5. **Interest:** worked out for each part up to the reversal day and rounded to the paisa.
6. **Several credits to be reversed** are compared with the balance together, so one balance never covers two of them.

**Missing data is never zero.** The ledger must run from the claim day to the reversal day without a missing month, and each balance must follow from the one before. Otherwise the screen shows “Use not known”, without an amount. ₹0 appears only when the complete ledger proves it. Method A does not need this data.

These steps follow [Rule 88B(3)](https://www.cggst.com/uploads/document/1754119329-rule-88b.pdf) and [Circular 192/04/2023](https://www.gstcouncil.gov.in/sites/default/files/2024-06/circular-cgst-192.pdf). The consultant should also confirm two points:

- The circular’s answer on the total balance is given for IGST credit. The ERP uses it for CGST and SGST credit too.
- A part once used stays used until the reversal, even if the balance rises again.

The screen shows the working. The amount enters GSTR-3B only after the review is recorded. Interest is not refunded when the credit is reclaimed.

### Dealer who does not file (Rule 37A)

If a dealer reported the invoice but did not file its own GSTR-3B by 30 September after the year, the claimed credit is reversed by 30 November. It is reclaimed when the dealer files.

GSTR-2B does not show whether the dealer filed GSTR-3B. The ERP therefore lists each dealer with claimed credit every September. The accountant checks them on the portal, and the Admin records “filed” or “not filed” (point 24, answered).

### What the law says, and what is open

- Rule 37 asks for a reversal in proportion to the unpaid amount, in the return for the period after the 180 days. It allows the reclaim without a time limit ([rule text with notes](https://taxguru.in/goods-and-service-tax/reversal-itc-overview-amendment-rule-37-cgst-rules.html), [2026 explanation](https://legaldev.in/blog/input-tax-credit-reversal-rule-37)). This agrees with your accountant.
- The month is settled: the 180 days end on 28 September, so the reversal is in the October return. The interest method is not: since October 2022 the rule names section 50 without saying which part ([November 2026 article](https://taxguru.in/goods-and-service-tax/gst-rule-37-interest-itc-reversal-non-payment-180-days.html)). See point 22.
- Payment in silver or by set-off is not named in the rule. One West Bengal ruling is reported to accept set-off, but it binds only that jeweller. The answer received is that both count as payment (point 21), so the ERP counts them and keeps the documents linked as proof.

## 6. Purchase Returns and supplier credit notes

The return takes the goods off the dealer’s balance. The dealer’s GST credit note takes the GST off. Each happens once.

### Your approved example

| Step | Dealer Ledger entry | Balance we owe | Credit register |
| --- | --- | --- | --- |
| Purchase ₹1,00,000 + GST ₹3,000 | + ₹1,03,000 | ₹1,03,000 | ₹3,000 pending |
| Goods returned, ₹1,00,000 | − ₹1,00,000 | ₹3,000 | ₹3,000 held, “waiting for credit note” |
| Dealer’s credit note recorded, GST ₹3,000 | − ₹3,000 | ₹0 | See below |

### Two separate effects of the credit note

**A. Dealer’s account (money).** One new ledger entry for the GST of the note, source “Purchase Return”, linked to the note. It first reduces the purchase the goods came from. If that purchase is already paid, the dealer owes us the amount on the return, and it is received by a normal Dealer Transaction.

**B. Input credit (tax).**

| State of the invoice’s credit | What the credit note does |
| --- | --- |
| Not claimed yet | Reduces the pending amount. Only the rest can be claimed |
| Claimed earlier | Reverses the credit in the month the note is **received**, without waiting for GSTR-2B |
| Partly claimed | Reduces the claimed part of the returned goods first, then the pending part |
| Already reversed or added to cost | No second reversal. The amount moves to “reduced by credit notes” and can no longer be reclaimed. A cost entry of the returned goods is taken back |

The value of the goods on the note moves nothing. The return already did that.

### Which month: received or shown in GSTR-2B

The month of receipt decides (point 23). The ERP uses the “received on” date, which each note already has.

| Case | What happens |
| --- | --- |
| Received in October and in October’s GSTR-2B | One reduction, in 4(A)(5) of October, as the portal does |
| Received in October, but only in November’s GSTR-2B | Reversed by hand in October. In November the reduction is **₹0** |
| In GSTR-2B before the note reached us | The portal reduces the credit in that month. The ERP follows, and lists the missing note |

### No credit is reversed twice

The 180-day rule, the dealer’s credit note and GSTR-2B can all reduce the same credit. The ERP therefore keeps one account per invoice:

1. All reversals of an invoice together never exceed the credit claimed on it.
2. A credit note counts once for each invoice, whether the note or its GSTR-2B line comes first.
3. A note first uses the part already reversed under the 180-day rule. This lowers the amount that can be reclaimed, without a new reversal. Only the rest is reversed from the claimed credit.
4. The unpaid share is then worked out again on the goods kept.
5. A reclaim is never more than what is still temporarily reversed.
6. When GSTR-2B shows the note, the ERP says how much is already reversed and how much to declare on the portal: only the rest, or ₹0. The Invoice Management System allows this since October 2025 ([GSTN advisory](<https://www.mahagst.gov.in/public/uploads/gstnadvisory/1760528794_371%20Advisory%20New%20Changes%20in%20Invoice%20Management%20System%20(IMS).pdf>)). If the portal still lowers the credit, the return cannot be finalised until that is corrected.

Example: bill of ₹1,00,000 + ₹3,000 GST, credit claimed. After the 180-day reversal, goods of ₹40,000 go back with a credit note for ₹1,200 GST:

| Paid by the last day | Reversed by the 180-day rule | Used by the note | New reversal | Can still be reclaimed |
| --- | --- | --- | --- | --- |
| ₹0 | ₹3,000 | ₹1,200 | ₹0 | ₹1,800 |
| ₹41,200 | ₹1,800 | ₹1,200 | ₹0 | ₹600 |
| ₹92,700 | ₹300 | ₹300 | ₹900 | ₹0 |

### Which table of GSTR-3B

- **The note is in the same month’s GSTR-2B:** a regular adjustment in 4(A)(5).
- **The note is reversed by hand before GSTR-2B shows it:** the table is not fixed in the program. GST Settings has “Table for manual credit note reversals”, empty until the accountant confirms it (point 23). Until then the amount stands on its own line, “Table awaiting confirmation”, and the return cannot be finalised.

The month of a GSTR-2B is its tax month: October’s file is made on 14 November, and November’s on 14 December.

### Rules

- **Internal note and GST document stay apart.** Our Purchase Return Note keeps its number and print. The dealer’s credit note has its own number, date and GSTIN, and is shown beside it as “dealer’s GST document”.
- **Partial returns:** the GST waiting is the returned lines’ share, by each purchase’s saved rate.
- **Several notes:** each posts only its own GST. The return shows expected, received and still waiting.
- **More GST than expected:** refused without a reason. With a reason it is saved and listed.
- **Same note twice:** refused for the same dealer, number and financial year, on any return.
- **Matching:** the note is matched with GSTR-2B like an invoice. A note in GSTR-2B with no return in the ERP is listed at once, because the portal lowers the credit.
- **Correction:** a note is never edited. It is cancelled with a reason, which reverses its ledger entry, and entered again. If its month is filed, the credit change goes to an open month.
- **Order of cancelling:** a return cannot be cancelled while it has an active credit note. A note cannot be cancelled if its amount was already settled with the dealer.
- **Waiting list:** returns without a note, by age and amount.

### Notes without a return

- **Dealer lowers the price:** the purchase is changed by the existing Purchase Amendment, which already corrects balance and cost. The credit note is linked as the GST document and moves no money.
- **Dealer raises the price (debit note):** the same, in the other direction.

In both cases the register keeps the original invoice and the note as two documents, as GSTR-2B shows them. Their sum equals the amended purchase.

Since 1 October 2025 a dealer may lower its own tax only if the buyer reverses the credit ([article on section 34](https://taxguru.in/goods-and-service-tax/post-sale-discounts-credit-notes-section-15-3-november-2026-gst-amendments.html)). Reversing in the month of receipt is your **conservative accounting policy**. It is not a deadline that the law states, and the screen and the accountant pack say so. A dealer’s note without GST changes no credit.

## 7. Unclaimable GST: effect on cost and profit

GST that can never be claimed is added to cost once, in a separate “GST in cost” figure. The Purchase Value itself never changes.

Why separate: Purchase Value has no GST today and is the default value of a Purchase Return. If GST were put inside it, a return would take the GST off the dealer twice.

### Which GST becomes cost

| Case | Treatment |
| --- | --- |
| Gifts bought as gifts | Blocked in full when the bill is entered |
| Tagged piece given as a gift | Its share of the purchase GST is permanently reversed |
| Personal or non-business expense | Blocked in full |
| Other blocked categories: food, staff travel, motor vehicles, building work, club fees | Blocked. The list has reasons, and the person can override with a reason |
| Partly business, partly personal | The person enters the business share; the rest is blocked |
| Composition dealer | A bill of supply shows no GST. Nothing to claim, nothing to add |
| Unregistered dealer | No GST may be charged. If a bill shows it, it is blocked and listed |
| Pending until the time limit passes | Listed 60 days before. After the limit a person confirms it as cost |
| Temporarily reversed | **Not** a cost. It can still be reclaimed |

### Where the cost goes

The amount is shared over the purchase lines by their tax, then over the pieces by the same weight rule as Purchase Value, exact to the paisa.

| Where the goods are when it becomes known | Effect |
| --- | --- |
| Piece in stock | “GST in cost” of that piece rises |
| Not tagged yet | Waits on the purchase line and passes to the pieces when tagged |
| Already sold | The old bill stays frozen. The amount goes to the Profit & Loss line “GST not recoverable” in the month it becomes known |
| Given as a gift | Gifts Given, in that month |
| Returned to the dealer | Nothing. The credit note settles it |
| Shop Metal Stock (silver received) | The stock is kept in grams without a rupee value, so its valuation cannot change. The amount goes to “GST not recoverable” |
| Expense | Stays in, or returns to, the expense’s own category |

If the decision is later reversed, the opposite entry goes to the same place. If a sold piece comes back to stock, its amount in “GST not recoverable” is not moved again.

### Example: ₹1,00,000 + GST ₹3,000, ten equal pieces

The GST becomes unclaimable after four pieces were sold.

|  | Pieces | Purchase Value | GST in cost | Profit & Loss now |
| --- | --- | --- | --- | --- |
| In stock | 6 | ₹60,000 | ₹1,800 | ₹0 |
| Sold earlier | 4 | ₹40,000 (bills unchanged) | – | ₹1,200, “GST not recoverable” |
| **Total** | 10 | ₹1,00,000 | ₹1,800 | ₹1,200 |

When one of the six is sold, its bill saves cost ₹10,000 + ₹300. The dealer balance does not move at any point.

**Markup:** on a new bill, markup is worked out on Purchase Value + GST in cost, here ₹10,300. For a piece without GST in cost it is the same as today. Only people with the cost permission see it.

### Exact change in Profit & Loss

One month with the same transactions, before and after:

| Line | Today | Phase 2 | Difference in profit |
| --- | --- | --- | --- |
| Net sales | 5,00,000 | 5,00,000 | 0 |
| Purchase Value of goods sold | −3,80,000 | −3,80,000 | 0 |
| GST in cost of goods sold (one piece above) | – | −300 | −300 |
| **Gross profit** | **1,20,000** | **1,19,700** | **−300** |
| GST not recoverable (four pieces above) | – | −1,200 | −1,200 |
| Expenses (₹50,000 + claimable GST ₹9,000) | −59,000 | −50,000 | +9,000 |
| Gifts Given (piece ₹1,800 + its GST ₹54) | −1,800 | −1,854 | −54 |
| **Net profit** | **59,200** | **66,646** | **+7,446** |

The ₹9,000 is the main change: today the ERP counts it as a cost although the government gives it back as credit. The owner accepted this as decision 1.

GST interest and late fee become their own Profit & Loss line. Output GST, claimed credit and GST paid to the government are never income or cost.

### What stays the same

- Saved bills, posted purchases, Purchase Value and markup of old bills
- Purchase Return values and dealer balances
- Records from before the release: they get no GST in cost
- Pieces whose cost is unknown stay “unknown”. GST alone never makes a cost

## 8. GST on expenses and direct purchases

The existing screens get one optional block, “GST bill”. Left empty, the entry works exactly as today.

### The GST bill block

| Field | Rule |
| --- | --- |
| Supplier name and GSTIN | GSTIN optional. Its format, check digit and state are verified |
| Invoice number and date | Required once a GST amount is entered. Not in the future |
| Taxable value, rate, CGST / SGST / IGST, round-off | Local or other-state follows the supplier’s state. The parts must equal the bill total |
| HSN or service code | Optional, from the GST code list |
| Claimable? | Yes, no or partly, with a reason. Proposed from the category, for example “Gifts” = no |
| Reverse charge | Off. Only for the cases in section 9 |
| Status | Read-only: pending, eligible, claimed and the GSTR-2B result |

- The same supplier and invoice number is refused twice in a financial year.
- With a GST amount but no GSTIN, the bill is saved and marked “cannot be claimed: no GSTIN”.

### Expenses

- Amount, category, payment modes, attachment, edit reason and history stay as they are.
- The Day Book still shows the full amount paid.
- Profit & Loss shows the amount less the claimable GST (decision 1).
- An edit before the claim updates the register. After the claim, the GST fields are locked and a change is made as a register correction.

### Direct purchases

| Where | Change |
| --- | --- |
| Pieces bought directly for a Product Order | Today the payment must equal the pieces’ cost. With a GST bill it must equal cost + GST + round-off. The pieces’ cost stays without GST |
| Non-Tag Entry | The GST bill can be attached. This screen records no payment today and still will not, so the date the supplier was paid is typed. Until then the 180-day check lists it |
| Gifts bought for stock | Entered as an expense, as today. The GST bill is marked as gift and blocked |
| Old silver from customers | No change. A consumer charges no GST |

## 9. Reverse charge

Under reverse charge the supplier charges no GST and the shop pays it to the government. It is never applied just because a supplier is unregistered.

### When it can apply

| Case | Finding | Setting |
| --- | --- | --- |
| Silver from an unregistered dealer | No rule found that covers this shop. Phase 0 result unchanged | Off |
| **Shop rent from a landlord without GST** | Applies to a registered tenant since 10 October 2024, at 18% ([article with the notification](https://taxguru.in/goods-and-service-tax/reverse-charge-commercial-property-rent-unregistered-persons.html)) | Off until the owner enters it |
| Goods transport by road | On the [list of 2017](https://taxguru.in/goods-and-service-tax/cgst-services-under-reverse-charge-mechanism.html); later changes not checked | Off until the owner enters it |
| Advocate’s fee | Same list; same limit | Off until the owner enters it |
| Security guards | Not on the 2017 list. I could not verify a later addition | Off until the owner enters it |
| Job work | Outside this phase | Off |

Each case is a separate dated setting in the existing GST options, with its service code and rate by date. The owner enters these details later in GST Settings (point 25). Nothing is filled in or switched on by the program, and a case cannot be switched on without its code and rate.

### How one entry flows

1. The expense is entered with “Reverse charge” and the case. The supplier is paid the amount without GST.
2. **Document:** for an unregistered supplier the ERP issues a Self-Invoice in the existing SI series, dated the same day. The law allows 30 days from receipt. A registered supplier, such as an advocate, gives an own invoice, and no Self-Invoice is made.
3. **Liability:** the tax goes to GSTR-3B table 3.1(d), in the month of payment.
4. **Payment:** it is paid in cash in the following month, with that month’s return. Example: rent paid in October goes in the October return, and its GST is paid in November. The proposal never uses credit for it.
5. **Credit:** if the service is for the business, the same tax becomes eligible and enters table 4(A)(3). If not, it is blocked and becomes cost.

A register line links expense, document, liability, payment and credit. The credit is never proposed for more than the liability recorded.

The e-invoicing rule for reverse charge from 1 January 2027 concerns larger businesses ([article](https://taxguru.in/goods-and-service-tax/gst-invoicing-rcm-invoices-1-january-2027.html)). It does not concern the shop.

## 10. Complete GSTR-3B

The ERP prepares the return, the accountant files it on the portal, and the ERP then records what was filed. The ERP never files and never pays.

### Three figures, always side by side

| Column | Comes from |
| --- | --- |
| Calculated | ERP documents and the credit register |
| Portal | Typed from the portal: GSTR-2B totals, credit ledger, cash ledger, reversal and reclaim statement |
| Filed | The figures actually submitted, with the reference number and date |

Any difference needs an explanation before the filing can be recorded.

### Where each amount goes

| Table | Content |
| --- | --- |
| 3.1(a) | Outward supplies, as today, from GSTR-1 and 1A |
| 3.1(d) | Reverse charge liability |
| 3.2 | Sales to consumers of other states, as today |
| 4(A)(3) | Reverse charge credit |
| 4(A)(5) | All other credit of the month in GSTR-2B, less supplier credit notes in the same GSTR-2B that were not reversed earlier, plus reclaims |
| 4(B)(1) | Blocked credit and permanent reversals, including gifts |
| 4(B)(2) | Temporary reversals: 180 days, dealer not filed, goods not received, mistakes |
| Table awaiting confirmation | Credit notes reversed before GSTR-2B shows them (point 23). It lowers the net credit shown, but a return with an amount here cannot be finalised |
| 4(C) | Net credit = 4(A) − 4(B) |
| 4(D)(1) | Reclaimed credit, shown for information |
| 4(D)(2) | Credit lost by the time limit or the place of supply |
| 5.1 | Interest and late fee |
| 6.1 | Payment by credit and by cash |

This follows [Circular 170/02/2022](https://cbic-gst.gov.in/pdf/Circular-170-02-2022-GST.pdf). Blocked credit must first be shown in 4(A) and then taken out in 4(B)(1), not left out silently.

The temporary reversals also feed the portal’s reversal and reclaim statement. The ERP keeps the same running balance and never proposes a reclaim above it.

### Using the credit

1. Integrated tax credit pays integrated tax first, then central and state tax in any split.
2. It must be used up before central or state credit is used.
3. Central credit pays central tax, then integrated tax. State credit pays state tax, then integrated tax.
4. Central credit never pays state tax, and state credit never pays central tax.
5. Reverse charge, interest and late fee are paid in cash.

The ERP proposes the split with the least cash. The Admin can change it within these rules. Sources: [Circular 98/17/2019](https://gstcouncil.gov.in/sites/default/files/2024-06/circular-98-17-2019-gst.pdf) and the [GSTN advisory of February 2026](https://taxguru.in/goods-and-service-tax/update-advisory-interest-collection-related-enhancements-gstr-3b.html), which lets central and state credit pay integrated tax in any order.

### Interest and late fee

- **Late payment:** (net tax − lowest cash balance since the due date) × days ÷ 365 × rate. The portal fills this in and does not allow less.
- **Reversed credit:** as in section 5.
- **Late fee:** estimated from dated settings. The portal’s figure is typed and wins.

### When a month may be called “ready”

All of these must be true:

1. The month is reviewed and GSTR-1 is recorded.
2. GSTR-2B of the month is uploaded, and every line has a decision.
3. No eligible, blocked, reversal or reclaim proposal is undecided.
4. Reverse charge documents exist for every such entry.
5. Opening balances agree with the previous month’s closing, or the difference is explained.
6. Calculated and portal figures agree, or the difference is explained.
7. Every confirmation and ledger entry needed for a case in the month is recorded (see below).

Otherwise it shows “Not ready” with the open points. No person can override this label. A return that was really filed can still be recorded with a reason, and the open points are frozen with it. The three cases below have no such exception.

### Missing confirmations block the return

| Missing | Returns that cannot be finalised |
| --- | --- |
| Interest method (point 22) | Those with interest on a 180-day reversal |
| Complete Electronic Credit Ledger, when method B is confirmed | The same |
| Table for manual credit note reversals (point 23) | Those with such a reversal |

- A blocked GSTR-3B can be seen, checked and downloaded, marked “Provisional”. It cannot be marked ready or recorded as filed, not even by the Admin or with a reason.
- Returns without such a case are not blocked. Billing, purchases, dealer work and GSTR-1 go on as normal.
- The block ends when the confirmation is entered in GST Settings, with who confirmed it and when. The amounts are then worked out again. Filed returns do not change.

### Recording the filing

In one step the ERP saves the frozen copy, writes the claims, reversals and reclaims, and locks the month. The frozen copy cannot be changed, even by the Admin.

Corrections of sales keep the existing GSTR-1A and later-month routes. Corrections of credit are new register entries in the next open month.

### GST payments

The challan is recorded with date, amounts per tax, interest, late fee and mode. It appears in the Day Book as “GST paid” (decision 3).

### Portal rules that may change

Sales figures in table 3 are locked on the portal since 2025. Articles disagree on whether table 4 was locked in July 2026; the [later review](https://tickmarks.in/gstr-3b-changes.html) found no official notice. The ERP works in both cases, because it compares and does not file.

## 11. Screens, dashboard and accountant pack

The existing GST pages are extended. No parallel set of screens is built.

### Screens

| Screen | What is added |
| --- | --- |
| GST → Overview | The cards listed below |
| GST → Registers | Tab “Input credit”: every document, its amounts by state, and its history |
| GST → Reconciliation | Tab “GSTR-2B”: upload, preview, results and decisions side by side |
| GST → Reconciliation | Tab “Unpaid 180 days”: last day, unpaid share, GST at risk, interest |
| GST → Returns | Full GSTR-3B: calculated, portal, filed; credit use; open points |
| GST → Months | GST payments, portal balances and Electronic Credit Ledger entries of the month |
| GST → Settings | Reverse charge cases, interest method, table for manual credit note reversals, interest and late fee rates, matching tolerance, blocked reasons |
| Purchase, Dealer Transaction | A small card: credit state, GSTR-2B result, last day of the 180 days |
| Purchase Return | The dealer’s credit note card shows the ledger entry and what is still waiting |
| Expenses, Product Order tagging, Non-Tag Entry | The “GST bill” block |
| Dealer Transactions | “Adjust” (decision 4) |
| Profit & Loss | The new lines of section 7, each with a list behind it |

### Dashboard cards

Credit pending · not matched with GSTR-2B · eligible · claimed this month · blocked · 180-day reversals due in 60 days · reversed and waiting for reclaim · dealer credit notes waiting · output GST · net GST payable · months not filed · open exceptions.

Each card opens its filtered list. Filters: month, financial year, dealer, state, source and result.

### Accountant pack

The existing Excel pack gains these sheets: Input credit register, GSTR-2B reconciliation, 180 days, Reversals and reclaims, Supplier notes, Blocked GST, Reverse charge, GSTR-3B and Credit use. Each register also has Excel, PDF and print.

The Accountant stays read-only, except for uploading the GSTR-2B file (decision 2). Piece costs, “GST in cost” per piece, markup and gift costs stay hidden without the cost permission, on screen and in every download. The Blocked GST sheet then shows the GST only.

## 12. Database design

Ten new tables and a few columns. Payments, dealer balances, stock and sales are not copied anywhere.

Money is `Numeric(14,2)`, rates `Numeric(6,3)`, months `String(7)` as `YYYY-MM`. “Heads” means the three columns `cgst`, `sgst`, `igst`, not null, default 0. Every table has `id`, `created_at` and `created_by`.

### New tables

| Table | Main columns | Uniqueness and checks | Why it is needed |
| --- | --- | --- | --- |
| `gstr2b_imports` | `period`, `version`, `sha256` (64), `file_key`, `format` default `json`, `parts`, `generated_on` null, `document_count`, `totals` JSON, `status` current / superseded | Unique `sha256`; one `current` per `period` | One uploaded file |
| `gstr2b_documents` | `import_id` FK, `line_no`, `section`, `list` available / unavailable / rejected / reversed, `doc_type` INV / CN / DN, `supplier_gstin`, `supplier_name`, `doc_no`, `doc_key`, `doc_date`, `value`, `place_of_supply`, `reverse_charge`, `taxable`, heads, `cess`, `reason_code`, `original_no`, `original_date`, `supplier_filed_on`, `supplier_period`, `portal_action` | Unique `import_id + line_no`; no update or delete | What the portal said |
| `supplier_bills` | `kind` expense / order / stock, `expense_id` FK, `acquisition_id` FK, `version`, `supplier_name`, `supplier_gstin`, `state_code`, `invoice_no`, `invoice_date`, `fy`, `hsn_code`, `taxable`, `rate`, heads, `round_off`, `total`, `claim` yes / no / part, claimable heads, `reason`, `reverse_charge_case`, `paid_on`, `status` | One active bill per expense and per acquisition; active `supplier_gstin + lower(invoice_no) + fy` unique when the GSTIN is filled; CGST and SGST equal and never with IGST | GST of a bill that is not a dealer purchase |
| `itc_documents` | One of `purchase_id`, `dealer_transaction_id`, `supplier_bill_id`, `credit_note_id`, `gst_document_id`; `doc_type`, `supplier_gstin`, `supplier_name`, `doc_no`, `doc_key`, `doc_date`, `fy`, `route` other / reverse_charge, `taxable`, heads, `last_day_180` null, `claim_limit` null, `before_erp` default false, `status`, `version` | Exactly one source; one active row per source | The register row |
| `itc_entries` | `document_id` FK, `period`, `from_state` null, `to_state`, `cause`, heads, `credit_note_id` FK null, `report_table` null until confirmed, `reason`, `calculation` JSON, `interest_proposed`, `interest`, `filing_id` FK null, `reverses_id` FK null, `status` planned / posted / withdrawn | Heads ≥ 0 with at least one above 0; one entry in force per credit note, document and `from_state`; only `status`, `filing_id`, `report_table` and the reviewed interest may change, until posted; no delete | Every movement between states, and the audit history |
| `itc_matches` | `gstr2b_document_id` FK, `itc_document_id` FK null, `decision` linked / not_ours / hold, `result`, difference in taxable and heads, `reason`, `status` active / undone | One active match per ERP document; no delete | Links and manual decisions |
| `gst_cost_entries` | `itc_entry_id` FK, `place` piece / line / sold / gift / metal / expense, one matching FK, `entry_date`, `amount` signed, `reverses_id` null | No update or delete; the sum per document equals its unclaimable GST | Proves the cost is added once |
| `gst_portal_balances` | `period`, `ledger` credit / cash / reclaim / reverse_charge, `kind` opening / closing, heads, `version`, `reason` | One current row per period, ledger and kind | Portal figures, typed |
| gst_credit_ledger_entries | entry_date, line_no, reference, kind credit / debit, return_period null, amount and balance per tax, status active / corrected, reason | Unique active entry_date + line_no; balances ≥ 0; no delete, a correction is a new row | Shows when and how much credit was used, for method B |
| `gst_payments` | `period`, `paid_on`, heads, `interest`, `late_fee`, `mode`, `reference`, `status`, `cancel_reason`, `idempotency_key` | Amounts ≥ 0, total above 0; unique key | GST paid; source for the Day Book |

Every foreign key uses the default restriction: a referenced row cannot be deleted.

**Indexes besides the unique ones:** `gstr2b_documents (supplier_gstin, doc_key)`; `itc_documents (supplier_gstin, doc_key)`, `(last_day_180)`, `(claim_limit)`; `itc_entries (document_id)`, `(period, status)`; `gst_cost_entries (product_id)`, `(entry_date)`; `gst_payments (paid_on)`.

### Changed tables

| Table | Change | Default |
| --- | --- | --- |
| `products` | `gst_cost`; `supplier_bill_id` FK for Non-Tag Entry | 0; null |
| `sale_items`, `sales`, `scheme_gift_issues` | `gst_cost`, saved with the bill or gift | 0 |
| `purchase_return_credit_notes` | `kind` CN / DN, `dealer_id`, `fy`, `purchase_id` FK; `purchase_return_id` may be empty when `purchase_id` is filled | `CN`; filled from the return |
| `purchase_return_applications` | `credit_note_id` FK: this row is the GST part | null = goods, as today |
| `dealer_transactions` | `direction` also allows `adjust` | – |
| `gst_options` | New dated keys only, no new column | Off, or as approved |

`gst_period_filings` needs no new column: its frozen figures hold the full GSTR-3B.

### How the states are kept

- A new document starts with one entry: nothing → pending.
- Each later entry moves an amount from one state to another. The amount in a state is the sum of its entries.
- So the total always equals the recorded GST, and a double claim is impossible.
- Claims, reversals and reclaims are `planned` until the filing is recorded, then `posted`.
- One GSTR-2B line can never have more claimed than its tax. This is checked under the lock.
- The limits of section 6 are checked under the same lock: reversals up to the credit claimed, one use of each credit note per invoice, and reclaims up to the amount still temporarily reversed.

### Locks

The approved order stays. The credit document is added after the GST month and before the number series:

purchase → sale bill → product order → chit → disbursement → purchase return → branch → dealer / customer → shop metal stock → GST month → **credit document** → number series.

### Migrations

- Four migrations, one per batch, after `f1a6d3c8e5b7`, always with one head.
- They only add, except for two relaxed rules: `purchase_return_id` may be empty, and `direction` also accepts `adjust`.
- No row is created for existing purchases, expenses or returns. The start list (section 15) lets the Admin add an older unpaid invoice as “claimed before the ERP”.
- **Going back:** a downgrade is refused while Phase 2 records exist, because a credit note or cost entry would lose its other half. It checks the tables themselves, never the audit log. Before first use it goes back cleanly.
- Database triggers protect the unchangeable tables on SQLite and PostgreSQL, by the existing helper.

## 13. Permissions

Two new permissions, `gst:itc` and `gst:import_2b`. All others exist already and keep their meaning.

| Action | Permission | Admin | Accountant | Employee |
| --- | --- | --- | --- | --- |
| See registers, reconciliation, 180 days, GSTR-3B | `gst:read` | Yes | Yes | No |
| Download, PDF, print, pack | `gst:export` | Yes | Yes | No |
| Upload GSTR-2B | `gst:import_2b` (new) | Yes | Yes (decision 2) | No |
| Link, unlink, “not ours”, hold | `gst:itc` (new) | Yes | No | No |
| Confirm eligible, block, reverse, reclaim, interest | `gst:itc` (new) | Yes | No | No |
| Portal balances, credit ledger entries, GST payment, record GSTR-3B | `gst:close` | Yes | No | No |
| Reverse charge cases, rates, tolerance, confirmed interest method and credit note table | `gst:settings` | Yes | No | No |
| GST bill on an expense | `expense:create`, `expense:edit` | Yes | No | As given today |
| GST bill on order pieces or Non-Tag Entry | The screen’s own permission | Yes | No | As given today |
| Dealer credit note on a return | `purchase_return:update` | Yes | No | As given today |
| Adjust a dealer’s accounts | `dealer_transaction:create` | Yes | No | As given today |
| Piece cost, “GST in cost”, markup, gift cost | `sale:view_cost` | Yes | No | As given today |
| Profit & Loss | `report:profit_loss` | Yes | No | As given today |

The server checks each permission. Hiding a button is only a convenience. No existing role loses or gains anything else.

## 14. Worked examples

All names and figures are invented. Purchases are at 3%, local, so half is CGST and half SGST. “Balance” is what we owe the dealer.

### Example 1. Fully matched invoice

Purchase on 5 October 2027: ₹1,00,000 + ₹3,000.

| Step | Balance | Stock cost | Credit | GSTR-3B |
| --- | --- | --- | --- | --- |
| Purchase posted | ₹1,03,000 | ₹1,00,000 | ₹3,000 pending | – |
| October GSTR-2B: exact match | No change | No change | Ready to confirm | – |
| Admin confirms | No change | No change | ₹3,000 eligible | Proposed in October |
| October return recorded as filed | No change | No change | ₹3,000 claimed | 4(A)(5) ₹3,000 |

### Example 2. Invoice missing from GSTR-2B

The same purchase, but the dealer files late.

- **October:** “Only in the ERP”. ₹3,000 stays pending and nothing is claimed. Balance and cost do not change.
- **December:** the invoice appears in the December file. It is matched, confirmed and claimed in December.
- If it had not appeared before the time limit, it would become cost as in example 9.

### Example 3. Partial payment and proportional reversal

Invoice of 1 April 2027: ₹50,000 + ₹1,500 = ₹51,500. The credit was claimed in the April return, filed on 20 May. ₹30,900 is paid on 15 May.

| Step | Result |
| --- | --- |
| Last day | 28 September 2027 |
| Still open | ₹20,600 ÷ ₹51,500 = 40% |
| Reversal | 40% of ₹1,500 = **₹600** (₹300 + ₹300), October return, 4(B)(2) |
| Interest, method A (conservative) | ₹600 × 18% × 184 ÷ 365 = **₹54.44** (claimed 20 May, reversed 20 November) |
| Interest, method B, if the credit was never used | ₹0, only if the complete credit ledger proves it |
| Balance, stock, cost | No change. The reversal is not a cost |

**Method B, credit used in parts:** the same ₹600, with returns filed on the due date:

| Date | Total credit balance | Newly used | Days to 20 November | Interest at 18% |
| --- | --- | --- | --- | --- |
| 20 May (claimed) | ₹600 or more | ₹0 |  |  |
| 20 July | ₹400 | ₹200 | 123 | ₹12.13 |
| 20 September | ₹100 | ₹300 | 61 | ₹9.02 |
| 20 November (reversed) |  |  |  | **₹21.15** |

The last ₹100 was never used, so it carries no interest. If the entries of July are missing, the result is “Use not known”, not ₹0 and not ₹9.02.

### Example 4. Later payment and reclaim

- The remaining ₹20,600 is paid on 10 December. Balance: ₹0.
- The December return reclaims ₹600 in 4(A)(5) and shows it in 4(D)(1). The interest is not returned.
- If only ₹10,300 were paid, ₹300 would be reclaimed and ₹300 would stay reversed.

**Nothing paid in 180 days:** on a bill of ₹1,03,000 the full ₹3,000 is reversed. A payment of ₹61,800 reclaims ₹1,800. The last ₹41,200 reclaims ₹1,200.

### Example 5. Dealer settled in silver

Bill ₹1,00,000 + ₹3,000. We give 400 g of fine silver at ₹150.

| Effect | Amount |
| --- | --- |
| Metal Invoice | ₹60,000 + GST ₹1,800 = ₹61,800 |
| Balance | ₹1,03,000 − ₹61,800 = ₹41,200 |
| Shop Metal Stock | −400 g |
| Our output GST | ₹1,800 in 3.1(a) |
| Our credit on the purchase | ₹3,000, unchanged. The two are never netted in the register |
| Paid share for the 180 days | ₹61,800 ÷ ₹1,03,000 = 60%. At the last day 40% = ₹1,200 is at risk |

### Example 6. Supplier credit note for a lower price

The dealer lowers the making charge by ₹5,000 + ₹150 GST.

1. The purchase is amended to ₹95,000 + ₹2,850. The balance falls by ₹5,150 to ₹97,850, and the cost follows the existing amendment rules.
2. The dealer’s credit note is linked to the purchase. It moves no money.
3. Register: invoice ₹3,000, note −₹150 in the month it is received, net ₹2,850. The total agrees with GSTR-2B.

### Example 7. Partial Purchase Return

Bill ₹1,00,000 + ₹3,000, already claimed. Goods of ₹40,000 go back.

| Step | Balance | Stock cost | Credit |
| --- | --- | --- | --- |
| Return saved | ₹63,000 | −₹40,000 | ₹1,200 “waiting for credit note” |
| First note, GST ₹800 | ₹62,200 | No change | −₹800 in the month the note is received |
| Second note, GST ₹400 | ₹61,800 | No change | −₹400. Claimed credit left: ₹1,800 |

**Month:** the first note is received in October but is only in November’s GSTR-2B. October: ₹800 is reversed, on the line “Table awaiting confirmation” until point 23 is confirmed. November: ₹0, declared on the portal as already reversed. In total ₹800, once.

**Together with the 180-day rule:** another bill of ₹1,00,000 + ₹3,000 was not paid at all, so ₹3,000 is temporarily reversed. Then goods of ₹40,000 go back, with a credit note for ₹1,200 GST. Nothing more is reversed. ₹1,200 can no longer be reclaimed, and ₹1,800 can be reclaimed when the remaining ₹61,800 is paid.

### Example 8. Gifts

**Tagged piece from stock**, Purchase Value ₹1,800, its GST ₹54 claimed earlier:

- 4(B)(1): ₹54. Gifts Given: ₹1,800 + ₹54 = ₹1,854. The dealer’s balance does not change.

**Gifts bought as gifts**, ₹2,000 + 18% ₹360, entered as an expense:

- Day Book ₹2,360. Expense ₹2,360, because nothing can be claimed.
- If it is in GSTR-2B: ₹360 in 4(A)(5) and ₹360 in 4(B)(1), net ₹0.
- When a gift is handed over later, no further cost is booked.

### Example 9. Unclaimable GST in stock cost

Two pieces bought for ₹20,000 + ₹600. One was sold. The invoice never reached GSTR-2B and the time limit passed.

- Piece in stock: Purchase Value ₹10,000, GST in cost ₹300.
- Sold piece: its bill stays as saved. Profit & Loss shows ₹300 as “GST not recoverable” this month.
- Dealer balance: no change. 3B: nothing, as the credit was never claimed.

### Example 10. Expense with GST

Packing material ₹10,000 + 18% ₹1,800, paid by UPI.

- Day Book: ₹11,800. Profit & Loss: ₹10,000.
- Credit ₹1,800 pending, then claimed after the match.
- If it can never be claimed, ₹1,800 is added to the same expense category in the month that is decided.

### Example 11. Silver received from a dealer

The dealer owes us ₹97,850 and gives 500 g of fine silver at ₹190, with an invoice of ₹95,000 + ₹2,850.

- Dealer owes: ₹0. Shop Metal Stock: +500 g.
- Credit ₹2,850 pending, then claimed after the match. The balance does not move again.
- If it can never be claimed: ₹2,850 goes to “GST not recoverable”. Balance and grams stay the same.

### Example 12. Reverse charge on rent

Rent ₹20,000 to a landlord without GST, only if this setting is switched on.

| Effect | Amount |
| --- | --- |
| Paid to the landlord, Day Book and Profit & Loss | ₹20,000 |
| Self-Invoice | ₹20,000, GST 18% = ₹3,600 |
| 3.1(d), paid in cash to the government | ₹1,800 + ₹1,800 |
| 4(A)(3), credit of the same month | ₹1,800 + ₹1,800 |
| Lasting cost of the GST | ₹0, because the credit is usable for other tax |

### Example 13. A complete GSTR-3B

Amounts in ₹.

| Line | Taxable | IGST | CGST | SGST |
| --- | --- | --- | --- | --- |
| Sales | 10,00,000 | 0 | 15,000 | 15,000 |
| Metal Invoice | 60,000 | 0 | 900 | 900 |
| Our Credit Notes | −20,000 | 0 | −300 | −300 |
| **3.1(a) Outward** | **10,40,000** | **0** | **15,600** | **15,600** |
| **3.1(d) Reverse charge, rent** | **20,000** | **0** | **1,800** | **1,800** |
| **4(A)(3) Reverse charge credit** |  | **0** | **1,800** | **1,800** |
| Purchases, local 5,00,000 |  | 0 | 7,500 | 7,500 |
| Purchases, other state 2,00,000 |  | 6,000 | 0 | 0 |
| Expense 10,000 at 18% |  | 0 | 900 | 900 |
| Gifts bought 2,000 at 18% |  | 0 | 180 | 180 |
| Supplier credit note −1,00,000, received and in GSTR-2B in October |  | 0 | −1,500 | −1,500 |
| **4(A)(5) Other credit** |  | **6,000** | **7,080** | **7,080** |
| 4(B)(1) Gifts: 180 + 27 |  | 0 | −207 | −207 |
| 4(B)(2) 180 days |  | 0 | −300 | −300 |
| **4(C) Net credit** |  | **6,000** | **8,373** | **8,373** |

| Payment | IGST | CGST | SGST |
| --- | --- | --- | --- |
| Opening credit | 0 | 1,000 | 1,000 |
| Credit available | 6,000 | 9,373 | 9,373 |
| Tax on sales | 0 | 15,600 | 15,600 |
| Paid with IGST credit | 6,000 used | 3,000 | 3,000 |
| Paid with own credit | – | 9,373 | 9,373 |
| **Cash for sales** | 0 | **3,227** | **3,227** |
| **Cash for reverse charge** | 0 | **1,800** | **1,800** |

Cash tax: ₹10,054. With interest of ₹54.44 from example 3, if method A is confirmed: **₹10,108.44**. Closing credit: ₹0. Until the method is confirmed, this return stays “Provisional”.

**Portal check:** suppose the portal’s 4(A)(5) is ₹300 higher. The ERP finds one invoice that is only in GSTR-2B. The month stays “Not ready” until the invoice is entered, held or marked “not ours”.

### Example 14. Correction after filing

In the filed October return, ₹1,800 was claimed on an expense of ₹10,000. In December it turns out to be personal.

- October’s frozen return does not change.
- December: ₹1,800 permanently reversed in 4(B)(1). The interest is calculated and reviewed.
- Profit & Loss of December: ₹1,800 more in that expense category. The Day Book does not change.
- The history shows October claim, December reversal, person and reason.

A wrong sale in a filed month keeps the existing GSTR-1A or later-month correction.

## 15. Statutory points

The existing 20 points stay as they are. Phase 2 adds five. I did not repeat anything your accountant already answered.

### The 20 existing points

- **Still open, unchanged:** 5 before the shop release, 12 before the start date. 3 are recorded only.
- **Points 11 and 12** (Metal Invoice and silver received) decide the source amounts of the credit register.
- None of the 20 is answered by Phase 2, and none is treated as confirmed.

### Five new points for the accountant

Each is needed before the first GSTR-3B that contains such a case. None blocks development.

| No. | Question | Answer, or what the ERP does until answered |
| --- | --- | --- |
| 21 | Does a dealer’s bill count as paid for the 180 days when it is settled in silver with a Metal Invoice, or by set-off? | **Answered: yes** (received through the owner, 26 December 2026). Both count as paid. The documents stay linked as proof |
| 22 | 180-day reversal: is it the return of the month after the last day? From which day and on which amount is interest due? | **Month answered:** the next month’s return, in 4(B)(2), at 18% a year (received through the owner, 26 December 2026). **Still open:** interest method A or B, from the GST consultant. Both are built. Until confirmed, a return with such interest cannot be finalised |
| 23 | A dealer’s credit note reaches us before GSTR-2B shows it. In which month is the credit reduced? | **Month answered:** the month the note is received, as a conservative accounting policy (received through the owner, 26 December 2026). **Still open:** the GSTR-3B table for a note reversed before GSTR-2B shows it. Until confirmed, a return with such a reversal cannot be finalised |
| 24 | How will the shop know that a dealer has filed GSTR-3B, for Rule 37A? | **Answered: yes** (received through the owner, 26 December 2026). The accountant checks on the portal every year. The ERP gives the list in September, and the Admin records the result |
| 25 | Which reverse charge cases apply: rent, goods transport, advocate, security guards? With which code, rate and month? | **Decided by the owner, 26 December 2026:** the owner enters the cases, codes and rates later in GST Settings. The GST is paid in the next month. All are off until then |

### Rules used, and how sure they are

| Rule | Source read | Certainty |
| --- | --- | --- |
| Tables 4(A) to 4(D) of GSTR-3B | Official circular 170/02/2022 | Read in full |
| Order of using credit | Official circular 98/17/2019 and GSTN advisory of February 2026 | Read in full |
| Interest formula for a late return | GSTN advisory of January 2026 | Read in full. The rate comes from articles |
| Rule 37: share, month, reclaim | Rule text quoted in articles | The official page did not open |
| Rule 37A dates | [Article quoting the rule](https://taxguru.in/goods-and-service-tax/cgst-rule-37a-reversal-re-availing-input-tax-credit.html) | Not checked against the official text |
| Time limit of 30 November | [Article of November 2026](https://www.caclubindia.com/articles/gst-updates-itc-reversal-deadline-by-30-november-2026-56732.asp) | Same |
| Gifts blocked | Your Phase 0 decision; [article of October 2026](https://taxguru.in/goods-and-service-tax/57th-gst-council-free-samples-itc-section-17-5-eligibility-practical-impact.html) | The Council proposed easing it for free samples only. Not law when the article was written |
| Late fee | Articles | The portal’s figure is used |
| Used credit: amount and date (method B) | Text of Rule 88B(3) and official circular 192/04/2023 | Read in full. Whether it applies to a 180-day reversal is point 22 |

Rates, day limits and dates are dated settings, not fixed in the program. The official text of the rules marked “not checked” is to be read again before that batch is built.

### Balances to enter before the start date

These come from the portal or the accountant and are typed once, in GST Settings:

1. Electronic credit ledger and cash ledger, per tax
2. Balance of the reversal and reclaim statement, and of the reverse charge statement
3. Dealer invoices still unpaid on the start date, marked “claimed before the ERP” or “not claimed”
4. For those “claimed before the ERP”: the claim date and, only if method B is confirmed, the credit ledger entries since then

## 16. Batches, tests and release

Four batches, each one migration and one pull request into the integration branch. Nothing is released to the shop until all four are complete.

| Batch | Contents | Depends on |
| --- | --- | --- |
| **1. Register and GSTR-2B** | GST bill on expenses and direct purchases; credit register and states; upload, matching and decisions; reverse charge cases | Nothing |
| **2. Dealers** | 180-day rule and reclaim; credit ledger entries and both interest methods; Rule 37A list; credit notes with their ledger entry and the one-reversal limits; notes without a return; Adjust entry | Batch 1 |
| **3. Cost and profit** | GST in cost; Profit & Loss lines; gifts; expenses without claimable GST | Batches 1 and 2 |
| **4. GSTR-3B** | Portal balances; credit use; interest and late fee; GST payments and Day Book; ready check; block for missing confirmations; frozen filing; dashboard and accountant pack | Batches 1 to 3 |

The file reader is built from the published layout (section 4). No new dependency is needed.

### Main tests

| Area | What is proved |
| --- | --- |
| States | The amounts always add up to the recorded GST; no double claim after any order of events |
| GSTR-2B | Every result of section 4; same file, other GSTIN, missing part and unknown structure refused; a purchase is never changed |
| 180 days | Examples 3, 4 and 5 to the paisa; gram settlement; returns; cancelled and changed payments; missing invoice date |
| Returns | Your ₹1,00,000 + ₹3,000 example; several notes; cancelling; ledger equals the sum of open items; a note received a month before GSTR-2B shows it is reversed once; a note after a 180-day reversal reverses only what was not reversed before |
| Cost | Section 7 line by line; pieces add up exactly; old bills unchanged; no second cost for gifts |
| Expenses | An entry without a GST bill behaves as today; Day Book unchanged |
| GSTR-3B | Example 13 to the paisa; the credit order, also with randomly chosen amounts; “ready” refused for each open point |
| Filing | The frozen copy cannot be changed; later corrections go to an open month |
| Permissions | Each action allowed and refused; no cost figure for the Accountant in any download |

### Automated tests for the six amendments

| Amendment | Test cases |
| --- | --- |
| 1. Interest methods | Method A gives ₹54.44. Method B gives ₹21.15 for two parts, and ₹54.44 when all is used at once. ₹0 only with a complete ledger that proves it. Late return counted from its due date, early return from its filing date, other debit from its day. Balance rising again; two credits against one balance; cess left out |
| 1. Missing data | Missing month, wrong balance or no entries give “Use not known”, never ₹0 |
| 2. Table | Same-month note in 4(A)(5). Manual reversal without a table until the setting is filled, then in the confirmed table. Filed returns unchanged |
| 3. One reversal only | 180-day rule, note and GSTR-2B in every order, with full and part amounts. Same note sent twice or at the same moment. Reversals never above the claim |
| 4. Reclaim after a note | The three rows of the table in section 6. Payment after the note; note after a part reclaim; note cancelled; reclaim above the limit refused |
| 5. Month of receipt | Received in October, in GSTR-2B in November: October once, November ₹0. The policy wording is on the screen and in the pack |
| 6. Block | Each missing confirmation blocks only the affected return, also for the Admin and with a reason. Other returns, billing and GSTR-1 work. The block ends when the confirmation is entered |

A random test mixes purchases, payments, returns, notes, gifts and filings over several months. After every step it checks register, ledger, cost and GSTR-3B against each other.

**On PostgreSQL as well:** all four migrations, two people confirming or claiming the same credit, a payment during a filing, two credit notes at once, two uploads at once, and the full reconciliation. They are listed in `backend/ci/postgres_tests.txt`.

### How it is checked

- While building: only the tests of the changed module.
- Before each pull request: the full local run, because branch protection is not on yet.
- On GitHub: the full gate of PRs #64, #65 and #67. A green result is not repeated on the same commit.
- All existing business-rule tests stay.
- Test data is invented. No GSTR-2B file of the shop ever enters the repository, which is public.

### Release

1. The accountant answers the 5 points needed before the shop release.
2. Branch protection is settled, or you confirm releasing without it.
3. Backup, upgrade and rollback are rehearsed on a scratch copy.
4. Your approval for `master`, then for the live database.
5. The GST start date stays empty until your separate approval.

Phase 1 can be released without waiting for Phase 2. In that case dealer credit notes recorded meanwhile are listed after the Phase 2 upgrade, and each GST amount is taken off the balance only when a person confirms it.

## 17. Decisions and approval

The owner accepted all four decisions on 26 December 2026. They are not to be asked again.

| No. | Decision | What it means |
| --- | --- | --- |
| 1 | GST on an expense is kept out of cost from the first day | An expense of ₹10,000 + GST ₹1,800 costs ₹10,000 in Profit & Loss. If the GST can never be claimed, ₹1,800 is added in the month that is decided |
| 2 | The Accountant may upload the GSTR-2B file, and nothing more | The Admin decides every match and claim |
| 3 | GST paid to the government appears in the Day Book as “GST paid” | Money out, not an expense. Only interest and late fee reach Profit & Loss |
| 4 | Dealer Transactions gets an “Adjust” entry | It sets off what a dealer owes us against what we owe that dealer: equal amounts on both sides, no cash, no silver, total balance unchanged. Advances stay refused |

A set-off counts as payment for the 180 days (point 21, answered).

### What your approval covers

The owner’s final approval of this design with “Start changes” allows the four batches, their migrations on scratch databases, commits, pushes and pull requests. Merging, releasing, the live database and the start date each stay a separate approval.
