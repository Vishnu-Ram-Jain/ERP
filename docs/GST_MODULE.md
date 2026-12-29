# GST module (ERP-DEV-080)

What the GST module covers, in which phase, and the owner's decisions behind it. The statutory reading and the worked
examples are in the owner's Phase 0 report (kept outside this public repository, like the registration certificate,
returns and real invoices). **Never write the shop's GSTIN, legal name or registered address in this repository**: they
are entered in Settings → GST and live only in the database.

## 1. Two layers

- **Operational**: bills, purchases, orders, payments, ledgers and stock, exactly as today.
- **Tax documents** (Phase 1B): linked to them and never changed once issued. They post nothing to a ledger, stock, the Day
  Book, coupons or schemes.

A setting never decides whether tax is legally due. Where the accountant's guidance and the law can be read differently,
the screen shows it to the accountant.

## 2. Phases

| Phase | Contents | State |
|---|---|---|
| **1A Foundation** | Registration settings; HSN / SAC and dated rates; customer and dealer GST details; purchase tax saved on the purchase; markers for imported records; cancelled-invoice print fix; documents corrected | **Built and merged into the integration branch 2026-12-26 (PR #68). Not released**; its five confirmations (points 13–17) were answered on 2026-12-27 (§7.6) ([design](proposals/GST_PHASE_1A.md), §7) |
| **Zinger import** (planned January 2027) | The old ERP's data (§5) | Own approval |
| **1B Documents and returns** | Credit / debit notes, fresh invoices, old silver purchase vouchers, dealer metal tax invoices, self-invoices, exact reprints; periods; registers; GSTR-1, provisional GSTR-3B; Accountant role; gifts register | [Design](proposals/GST_PHASE_1B.md) approved 2026-12-26, "Start changes". Built in three batches (§6) and merged into the integration branch 2026-12-26 (PRs #69–#71); **release and start date each wait for the owner** |
| **2 Input tax credit** | Credit on purchases and expenses, GSTR-2B upload, GST on purchase returns, the complete liability | [Design](proposals/GST_PHASE_2.md) approved 2026-12-26, "Start changes". Built in four batches (§7) and merged into the integration branch 2026-12-27 (PRs #72–#74, #79); **release and start date each wait for the owner**. Final enhancements (§7.7): merged 2026-12-27 (PR #80). Points 26 and 27 are settled (§7.6) |
| **Job Work** | Silver sent to smiths: challans, returns, scrap, making charge | Deferred; setting starts Off |

## 3. ERP-DEV-050, 080 and 096: where each recorded item went

ERP-DEV-050 was named by the owner without a recorded definition and was closed into this module on 2026-12-25. Every item of
the ERP-DEV-080 scope of 2026-12-12 has a place:

| Recorded item | Phase |
|---|---|
| Credit notes; debit notes or supplementary invoices; GST on bill changes and cancellations | 1B |
| Original invoice references; separate document numbers; unchangeable invoice and tax copies | 1B (markers for old-ERP invoices: 1A) |
| Monthly B2B and B2C reporting; CGST / SGST / IGST reconciliation; GSTR-1 and GSTR-3B support | 1B; GSTR-3B is provisional until 2 |
| Filing periods and protection of filed months | 1B |
| Old silver from customers and own-product exchange | 1B |
| Purchase GST and input tax credit reports | 1A saves each purchase's tax; reports and credit in 2 |
| Mandatory invoice fields (decision 9) | 1A prints the registered trade name, GSTIN and address (since 2026-12-29 the issuing branch's address, [INSTANCES_AND_BRANCHES.md](INSTANCES_AND_BRANCHES.md) §4); the rest in 1B |
| ERP-DEV-096: GST on order and repair advances | Decided: only on the final bill. Monthly report of advances open across months: 1B |

## 4. Owner decisions (2026-12-25)

**Bills.** Editable or cancellable within their month, with version history; no reason question on cancel. After the month
ends, Sale Edit and Cancel issue a credit note, debit note or new invoice. A bill date in an earlier month is refused, on
the screen and the server; 1B designs a controlled correction for a genuinely omitted sale. Items with different GST rates:
a warning and a separate bill. Local or IGST by the place-of-supply rule; a wrong tax type is corrected with a reason.
Own-product exchange is a buyback. A scheme amount is a payment. The logo and branding stay; the registered trade name, GSTIN and address print on invoices.

**Numbers (1B).** `CN2627-00001`, `DN2627-00001`, `PV2627-00001`, `MI2627-00001`, `SI2627-00001`; the sales series stays.

**Periods (1B).** Open → Month-end freeze → Reviewed → GSTR-1 filed → GSTR-1A corrections → GSTR-3B filed. Only the Admin
marks a month filed. The register starts on the first day of a month, after the import and 1B.

**Purchases and dealers.** Each purchase keeps its own rate and split; amendments use them. A dealer without GST details:
warn, save, credit pending; never blocked. Silver given to a dealer against a bill is a supply with its own tax invoice, by a
dated setting; the ledger entries come to the owner before 1B is built. Dealer credit notes, claimable and unclaimable GST: phase 2.

**Gifts (1B).** One gift record, separate from the invoice, with the article's own code and rate; stock changes come to the owner first.

**Cash limit.** ₹2 lakh cash and PAN rules are a separate small Sales project, each with its own switch.

**Out of scope.** E-way bills; the shop's own past filings; imitation jewellery.

## 5. What the Zinger import needs from this module

1. Phase 1A released first, so state, GSTIN and registration type are filled once. Dealer GST details come **with** the import.
2. Every imported record gets a marker with Zinger's own id, document number and date (`import_records`, Phase 1A).
3. Nothing imported is recalculated. Sales and purchases from before the register starts, already reported, never enter a return.
   A later credit note against one of them **can** be reportable: it keeps the original Zinger invoice number and date,
   and is not left out automatically. The exact handling is agreed with the accountant before 1B is switched on.
4. Documents dated before the registration's effective date are listed for review before the import is accepted.
5. Zinger item names are mapped to the checked HSN list first. No code `000000`, and no `71061000` for articles.
6. Phase 1A makes the backend refuse to edit or cancel an imported document that is already reported, or not yet classified, until 1B can
   issue the proper note.
7. To settle in the import's own design: an ERP sale line needs a stock item and a bill number of at most 20 characters, so how old
   bills are stored (full bills, or a register of old invoices) is a decision of that project.

## 6. Phase 1B as built

Rules, worked examples and the statutory list: [GST_PHASE_1B.md](proposals/GST_PHASE_1B.md). **Nothing below happens before the
register's start date** (Settings → GST → Register and options), which is not set.

### 6.1 Batch 1: tax documents of a bill (migration `d6e3b9f2a5c1`)

| Part | Where |
|---|---|
| Difference between a bill and its documents, as pure functions | `gst/notes.py` |
| Issue, revise, cancel, link, number; saved snapshot and its images | `gst/documents.py` |
| What a bill change issues; tax type, address and cash checks | `gst/sale_documents.py`, `gst/supply.py`, `sales/correct.py` |
| Months: a month is locked (`gst_periods` row) before a document is written into it | `gst/periods.py` |
| Dated options; list, print, address added later, "Sent" tick | `gst/options.py`, `gst/document_views.py` |
| Triggers: an issued document, its lines and links never change or go | `gst/triggers.py` |

- **One code path.** The preview in Edit and Cancel runs the same function as the save, so the amounts shown are the amounts issued.
- **Lock order**: ... branch → dealer / customer → Shop Metal Stock → **GST month → number series**.
- **Prints** come from the saved copy, with the logo, heading and watermark of that day. Only a cancellation, a later revision or
  an address added later is shown on top. The WhatsApp PDF uses the same copy. The **Bill Statement** is the bill as it is now.
- **`gst:correct`** (Admin): tax type, buyer's GSTIN or name, HSN code. Another customer is not a correction: cancel and rebill.

### 6.2 Batch 2: dealers and gifts (migration `e9b5c2d7f4a6`)

| Part | Where |
|---|---|
| Silver given / received: value, GST, Metal Invoice, one ledger line, open GST | `gst/metal.py`, `dealer_transactions/service.py` |
| Silver given on a Cash and Carry purchase | `purchases/silver.py`, `features/purchases/SilverGiven.tsx` |
| Self-Invoice (reverse charge purchases) | `gst/self_invoice.py`, `purchases/lifecycle.py` |
| The dealer's credit note for a Purchase Return: a reference, no posting | `purchase_returns/credit_notes.py` |
| Gift items, gifts of a bill or a chit, tagged pieces | `schemes/gifts.py` |

- **Silver given** (option "two sales" on): value = grams settled with grams × that day's ERP 99.9 rate + rupees settled with
  silver. Its GST is one dealer ledger line (`dt_gst`) against the money still open, the rest stays owed by the dealer. The
  silver itself settles and leaves the Shop Metal Stock once, as before. An older purchase paid in silver after the start is included.
- **Silver received**: the full invoice value counts at once. The GST is recorded as input credit **not decided yet**: not claimed,
  not a cost. Phase 2 will change only that mark, never the ledger or stock. Tolerance ₹1.00 per tax; the dealer's invoice
  number may come later. A dealer without GSTIN, or under composition, has no GST line.
- **Silver given on a Cash and Carry purchase** (owner 2026-12-26, option 1; `purchases/silver.py`): entered on the purchase when
  it is posted or amended. **Net Payable = the dealer's invoice with GST − our Metal Invoice with GST**; the payments equal it.
  Example: 12,000 + 360 = 12,360; 100 g × ₹100 = 10,000 + 300 = 10,300; paid 2,060, nothing stays open. More silver than the
  invoice: Net Payable 0, the dealer owes the rest (received later by a Dealer Transaction, never refunded automatically).
  The silver is **one Dealer Transaction owned by the purchase** (Idempotency-Key `purchase:<id>:<n>`), written in the same
  save: one stock movement, one Metal Invoice, one ledger set. It is changed or cancelled only with its purchase, by the
  same document rules (revision in the month; Credit or Debit Note later). No new table or column. The two GST amounts stay
  separate; neither is a final GST liability (Phase 2). Applies only while the register and "two sales" are in force on the
  purchase's date, and follows the setting saved with the purchase; otherwise Cash and Carry works as before.
- Purchases that settle grams while two sales is on tax the whole purchase. The Metal Invoice code is chosen on each entry; 7106 is filled in first.
- **Gifts** never appear on an invoice and post no sale. A tagged piece moves in stock → Gifted (and back when taken back). Its
  Purchase Value is the Profit & Loss line **Gifts given**, once; bought gift articles are in expenses already.

### 6.3 Batch 3: months, registers, returns (migration `f1a6d3c8e5b7`)

| Part | Where |
|---|---|
| Month status, review, recorded returns (ARN, portal totals, the ERP's figures of that moment) | `gst/months.py`, `gst/return_models.py` |
| GSTR-1 tables, HSN, documents issued, provisional GSTR-3B | `gst/returns.py` (pure), `gst/registers.py` |
| Corrections of a filed return; a sale missed in its month | `gst/corrections.py`, `sales/service.create_missed` |
| Ten checks and the open lines (three kinds, §7.9) | `gst/reconcile.py`, `pointHelp.ts` |
| Accountant pack (one workbook) | `gst/pack.py`, `frontend/src/features/gst/pack.ts` |
| Screens: GST → Overview, Registers, Returns, Reconciliation, Periods | `frontend/src/features/gst/` |

- **Status**: Running → Ended (by date) → Reviewed → GSTR-1 filed → Filed (GSTR-3B). Review needs every check to agree and no
  line that must be put right or still needs a reason (§7.9). Months are recorded in order. **The ERP files nothing**: it records what the accountant filed.
- **A document counts once per return type**: GSTR-1 (or its GSTR-1A / later amendment) and GSTR-3B each have their own rows in
  `gst_filing_documents`. A recorded return, its figures and its documents never change; the database refuses it.
- **Portal and ERP figures are kept side by side.** Other figures, left-out documents and open points need a reason; they stay
  open and follow into the next month until they are reported or a reason is written after the filing.
- **Corrections**: before GSTR-3B is recorded → GSTR-1A of the same month (a wrong GSTIN: a later GSTR-1); after → amendment in a
  later GSTR-1. The bill and its documents stay as issued.
- **Missed sale** (`gst:close`; Add Sale from GST Periods): dated today, real date and reason on the invoice, reported this month, shown
  in Reconciliation. A forgotten delivery of a Product Order or repair is entered the same way, from the order's delivery screen;
  its real date is not before the day the order was taken.
- **GSTR-3B is provisional**: purchase credit, expenses and gift reversals are listed as "not settled"; no payable amount is shown.
- **Permissions**: `gst:export` (Excel, PDF, print, pack) and `gst:close` (review, record returns, answers, missed sale) are new.
  Role **Accountant** = `gst:read` + `gst:export`: changes nothing, sees no piece cost, markup, gift cost or phone number.

### 6.4 Choices made while building

1. The month table and its lock came in migration 1, not 3, so a month can never close under a document being written.
2. One bill change can give at most one document of each kind, and a repeated request none. Only when part of a bill is past
   30 November of the next financial year are there two Credit Notes: one with GST effect, one without.
3. Paisa: a bill's GST is worked out on the whole bill, a note's on its own lines. A difference of up to ₹1.00 is settled
   inside the notes and never stops a bill. The documents of a bill always add up to the bill, to the paisa.
4. The ₹50,000 address rule applies to every invoice issued to a consumer: a new bill, an edit that makes it that large, or a
   correction from a business to a consumer invoice. The invoice then takes the customer's address of that day. A Credit or
   Debit Note alone is never stopped; it carries the warning. An added item of another GST rate is refused like on a new bill.
5. Items with different GST rates on one bill are refused with "make a separate bill". A code missing in the rate list is not refused.
6. The daily cash limit follows its own option and date, not the register's.
7. A gift belongs to its bill's history but is not a revision of the invoice. When the bill is cancelled the gift stays
   recorded until it is taken back.
8. A Purchase Return cannot be cancelled while a dealer's credit note is recorded against it.
9. The GST of a silver entry cannot be taken back while a later payment settles it: cancel that payment first.
10. A month may be recorded as filed without a review, with a reason: the portal's facts are recorded even when the ERP is not ready.
11. Reasons are stored as notes (`gst_exception_notes`): the newest counts, older ones are kept.

## 7. Phase 2 as built

Design, worked examples and sources: [GST_PHASE_2.md](proposals/GST_PHASE_2.md). Nothing below happens before the register's start
date, and no earlier purchase, expense or return gets a credit record.

### 7.1 The owner's safeguards (2026-12-26)

1. **Reverse charge**: the month of the tax follows the time-of-supply rules, not simply the payment date. Tax recorded, tax
   paid, credit eligible and credit claimed are separate. Its credit never depends on a GSTR-2B line. Every case is off until entered.
2. **Several reasons** can hold one credit at once. Ending one frees nothing another still holds. The same GST is never reversed twice.
3. The interest method (A) and the table of a credit note reversed by hand (4(A)(5)) are answered (accountant, 2026-12-27) and no
   setting any more. **Undecided 180-day cases** still block the GSTR-3B that needs them, for the Admin too. Missing credit ledger data is "not known", never zero.
4. **180 days**: by invoice and by the payments up to that date, not today's balance. New advances stay refused.
5. **A supplier's credit note** moves the balance once and the credit once, whichever of the return, the amendment, the note and
   the GSTR-2B comes first. Filed months are not rewritten.
6. **GSTR-2B**: original numbers are kept; another GSTIN of the same PAN is never accepted by itself; a file is taken whole or not
   at all. **The reader must be proved with a sanitised real portal file before the release.** Real files never enter this repository.
7. **GST in cost** stays beside the Purchase Value, never inside it. Each piece carries its cost and its GST exactly once.
8. **GST payments**: money leaving the shop is in the Day Book once; using a balance on the portal is not a payment.
9. **GSTR-3B**: calculated, portal and filed figures stay apart; opening balances are neither new credit nor payments.

### 7.2 Batch 1: input credit register and GSTR-2B (migration `b7d2f4a9c6e1`)

| Part | Where |
|---|---|
| GST bill of an expense, of pieces bought for an order, of a Non-Tag Entry | `itc/bills.py`, `inventory/gst_bill.py`, `features/gst/GstBillFields.tsx` |
| One credit record per supplier document; every movement is a line; reasons that hold credit | `itc/engine.py`, `itc/register.py` |
| Reverse charge on expenses: the month of the tax, the Self-Invoice | `itc/reverse_charge.py` |
| The portal's file (both layouts), its checks, versions | `itc/gstr2b_file.py`, `itc/imports.py` |
| Matching, joining by hand, "not ours", hold | `itc/matching.py` |
| Confirm, take back, block, reverse | `itc/decisions.py` |
| Screens: GST → Registers → Input credit; GST → Reconciliation → GSTR-2B; a small card on the purchase, silver received and bill | `itc/views.py`, `features/gst/Credit*.tsx`, `Gstr2bTab.tsx` |

- **Recorded GST = pending + eligible + claimed + blocked + reversed + reduced**, for each of CGST, SGST and IGST. A confirmed credit is
  planned for a month and becomes claimed when that month's GSTR-3B is recorded; until then it can be taken back.
- **The limit is the supplier's figure.** All records joined with one GSTR-2B line never take more than that line. Ours 360, the
  portal 350: 350 is confirmed with a reason, 10 waits.
- **A changed or cancelled purchase or expense** takes its record along while nothing is filed. After the claim the expense's GST is
  locked, and the difference of a purchase is listed "To decide".
- **Confirming many at once** takes only records that agree with the GSTR-2B. A difference is confirmed one by one.
- **Permissions**: `gst:itc` (Admin) decides; `gst:import_2b` (Admin and Accountant) checks and saves a file, nothing more.
- **Lock order**: … → GST month → **credit record** → number series.
- **Differences from the design**: a Self-Invoice may belong to an expense (`gst_documents.supplier_bill_id`); reverse charge cases are
  services, so they are entered on expenses only; a piece without an Inward Date takes the day it was entered.

### 7.3 Batch 2: dealers, 180 days, credit notes (migration `d3f8b1c6a4e2`)

| Part | Where |
|---|---|
| Adjust entry of Dealer Transactions (set-off) | `dealer_transactions/{guards,service}.py`, `settlementRules.ts`, `txnReceipt.ts` |
| What is unpaid of an invoice on a day, from its own settlements and returns | `itc/payments.py` |
| Reversal and reclaim: the proposal, the decision, the reasons | `itc/unpaid.py`, `itc/engine.py` |
| Interest by methods A and B; the portal's credit ledger lines | `itc/interest.py`, `itc/credit_ledger.py` |
| The dealer's credit and debit notes: balance, credit register, GSTR-2B | `purchase_returns/{credit_notes,dealer_notes}.py`, `itc/notes.py` |
| What keeps a GSTR-3B from being recorded | `itc/filing.py`, called by `gst/months.py` |
| Yearly check of the suppliers' own returns (Rule 37A) | `itc/supplier_filing.py` |
| Purchases from before the register, added by hand | `itc/start_list.py` |
| Screens: Reconciliation → Unpaid after 180 days, Suppliers' returns, Credit Ledger | `features/gst/UnpaidTab.tsx` |

- **Unpaid share.** GST given back = GST in play × unpaid ÷ value of the goods kept, on the 180th day, for each tax. Money, silver,
  a set-off and goods sent back count, each on its own date. A bill settled in grams counts by the share of grams still open. A
  payment after the last day changes nothing of the reversal; it is claimed again in the month it is made.
- **Nothing is decided by the program.** It proposes; the Admin confirms the amount shown. If a payment changes meanwhile the
  confirmation is refused. Until the reversal is decided the GSTR-3B of that month cannot be recorded.
- **Several reasons.** Only the largest amount any reason holds is given back. Ending one gives back only what no other holds.
- **Interest.** Both methods are always shown. Without the credit ledger lines, method B says "not known". The method, and the
  table for a note reversed by hand, are entered under Settings → GST → Options with who confirmed them and when.
- **A dealer's credit note for returned goods** takes its GST off the purchases the goods came from; what is already paid becomes
  owed by the dealer on the return. Several notes may cover one return. **For a changed price** the purchase is amended first, and
  the note only becomes its GST document. In both cases the credit falls in the month the note is received; the GSTR-2B line, when it
  comes, is matched and lowers nothing again. A note number is used once per dealer and financial year.
- **Notes recorded under Phase 1B** moved no balance. They stay marked "Not on the balance" until a person takes the GST off.
- **Not covered**: invoices inside an opening balance of the old ERP cannot be followed one by one.

### 7.4 Batch 3: GST in cost and in the Profit & Loss (migration `a9e4c2f7d5b1`)

| Part | Where |
|---|---|
| One record for each part of GST that became a cost: where it lies, and on which day | `itc/cost.py`, table `gst_cost_entries` |
| Sharing over purchase lines and pieces, exact to the paisa (the weight rule of the Purchase Value) | `itc/cost.py`, `inventory/costing.py` |
| A piece given away: its GST is blocked or given back | `itc/gifts.py`, called by `schemes/gifts.py` |
| Profit & Loss lines and the list behind them | `reports/gst_costs.py`, `reports/service.py` |

- **The Purchase Value never changes.** GST that can never be claimed is a separate amount, `gst_cost`, on the piece; a bill and a
  gift save it when the piece leaves. Dealer balances and saved bills are not touched.
- **Each rupee once.** For every credit record: Σ its cost entries = its blocked + permanently reversed GST. GST given back for a
  time (180 days, a supplier who did not file) is never a cost.
- **Where it goes**: a piece in stock carries its share; goods not tagged yet keep it on the purchase line until they are tagged; for
  a piece already sold, and for silver received, it is "GST not recoverable" on the day it becomes known; a gift's share is in Gifts
  Given; an expense's in its own category. The dealer's credit note takes the share of the returned pieces away.
- **Claimable after all**: taken off what was already a cost of a month first, then off the pieces. When the bill of a sold piece saved
  the amount, the bill stays and "GST not recoverable" shows a minus.
- **A gift that comes back** before its return is recorded: nothing happened. After it: the reversal stays and the GST lies on the piece.
- **Markup** = line value − (Purchase Value + GST in cost). Seen only with `sale:view_cost`.
- **Expenses** in the Profit & Loss leave out GST that can still be claimed. The Day Book and the Expense Report show the full payment.
- Not in stock reports: the stock value stays the Purchase Value. Shop Metal Stock keeps grams only.

### 7.5 Batch 4: the complete GSTR-3B, the cards, the accountant pack (migration `c8d2f5a1e7b4`)

| Part | Where |
|---|---|
| Table 4 from the credit register, and why it differs from the GSTR-2B | `itc/table4.py` |
| How credit pays the tax; interest and late fee of a late return | `gst/credit_use.py` |
| The return: calculated, portal, filed; its open points; the recording | `gst/gstr3b.py`, `gst/months.py` |
| Balances of the portal (four statements, opening and closing) and GST payments | `gst/portal.py`, tables `gst_portal_balances`, `gst_payments` |
| Cards of the Overview; ten more sheets in the accountant pack | `gst/dashboard.py`, `gst/pack.py` |
| Screens | `features/gst/{Gstr3bTab,Filing3bForm,GstCards}.tsx`, rules in `gstr3bRules.ts` |

- **Three figures side by side** for each table and each tax: calculated, portal, filed. A difference stays visible after the filing.
- **Ready to file** only when nothing "Must be put right" is left and every "Needs your reason" has one. It is recorded all the same with
  a reason, except for the confirmations that nobody can skip (7.1 no. 3): undecided 180-day cases.
- **Table 4.** 4(A) shows the credit of the GSTR-2B in full. What can never be claimed goes out in 4(B)(1), what only waits in
  4(B)(2), and comes back in 4(A)(5) and 4(D)(1). Credit the portal calls time-barred or not available is in 4(D)(2) only.
- **Credit pays** IGST first with IGST credit, then with the shop's CGST and SGST credit for their own tax. CGST never pays SGST. Reverse charge,
  interest and late fee are always paid in cash. Of all allowed ways the program proposes the one that needs the least cash.
- **Late filing.** Interest = tax not already in the cash ledger × rate × days late ÷ 365; the rate and the fees are options with a date.
  Without them the ERP says "not known" and the portal's figure is typed.
- **Opening balances** are copied from the portal and are never new credit or a payment. A balance is changed by a new version with a reason.
- **GST payments** are money that left the shop: once in the Day Book as "GST paid", never an expense, never on a dealer's
  balance. Interest and late fee come into the Profit & Loss from the recorded return, on the day it was filed, also when an older
  cash balance paid them.
- **Recording** stops when the credit changed since the form was opened. A recorded return never changes; a mistake goes into a later
  month. Returns recorded before this batch keep their sales part only.
- **Accountant**: reads everything here, enters nothing.

### 7.6 Still open before the release

**Register points 26 and 27 were settled on 2026-12-27.** The accountant's answers are kept outside the ERP; since
2026-12-28 it has no screen for them (§7.9).

- **Point 26** (accountant, passed on by the owner): the GST of a missed sale stays out of the ordinary interest of the late return, and
  the cash counts for the missed sale first when credit pays a part. As built.
- **Point 27** (published law, on the owner's instruction, not an accountant's answer): the highest late fees of §7.7. Read in the
  official text of Notification 19/2021 (central fee) and in the ICAI handbook of December 2025 on tgct.gov.in (central and State
  together); Telangana's own order was not found. Nil means that no tax is payable, so a return that credit pays in full is not nil.
- **Coming law, not built**: the CGST (Amendment) Bill 2026, clause 13, would drop the late fee when a GSTR-3B is filed by the end of
  the month it is due in, for turnover up to ₹5 crore. Reported as passed by the Lok Sabha on 2026-12-24, proposed from 1 April 2027,
  not law yet. Check it before that day.

| Open | Who |
|---|---|
| The GSTR-2B reader proved with a sanitised real portal file | shop, accountant |
| Point 15: the exact entry of repairs under 9987 and its date; shown as “not verified” until entered, which blocks nothing | owner, accountant |
| Codes, rates and dates of each reverse charge case | shop, accountant |
| Rules 36, 37 and 37A were read in official summaries, not in the full official text | accountant to confirm |
| The start date, and the release to `master` and the shop database | owner, separate approval |

### 7.7 Final enhancements (owner 2026-12-27, after the accountant's answers; `feature/gst-final-enhancements`, PR #80)

| Change | Rule | Where |
|---|---|---|
| **Interest of a missed sale** | Whole GST of the sale × rate × days ÷ 365, one rounding, then divided over its taxes. Days run from the day after the due date (the 20th) of the sale's own month to the day its tax was paid; also when credit pays the GST. **The payment day is not the filing day**: it is entered when the return is recorded (`tax_paid_on`, compulsory with a missed sale, from the first day of the return's month to the filing day; the day the ledger was debited, not the day of a challan). Until then the likely filing day stands in, and the screen says so. Rate: the late-interest option, else 18%. In table 5.1 with its working; frozen with the return. Only an invoice of a missed sale entered in that month counts, never a later correction of it | `gst/gstr3b.py`, `Gstr3bTab.tsx` |
| **No day twice** | When the return itself is late, the GST of its missed sales is taken out of the cash tax before the ordinary late interest, which runs to the filing day. An invoice of a missed sale belongs to one month only, so no second return charges it. When credit pays a part of the return, the cash left counts for the missed sale first (register, point 26: confirmed) | `gst/gstr3b.py` |
| **Code of silver given** | 7106 or 7112, chosen on the Dealer Transaction or on the Cash and Carry purchase; first filled with 7106 (pick 7112 for scrap), afterwards from the saved entry. One code for one entry. A changed code issues the Metal Invoice again: a revision in its month, a credit note and a new invoice after it | `gst/metal.py`, `SilverCodeSelect.tsx` |
| **180-day interest adjusted** | `gst:itc` (Admin) enters another amount with a reason. Calculated, adjusted, difference, working, method, filing day, person and time stay in the audit history (`adjust_interest`), and the first two and the reason in the recorded return. Another filing day asks for a new review. Other causes than the 180 days: only the two worked out results | `itc/filing.py`, `UnpaidTab.tsx` |
| **Highest late fee by turnover** | Days × fee for a day, up to the highest fee; half CGST, half SGST. **Nil return** = no tax to pay before credit is used: a return that credit pays in full is not nil. A nil return has its own fee for a day and its own highest fee. Otherwise the highest fee follows the turnover group of the financial year before the return's (`turnover_band`, "2526@small"; only the group is stored, never the turnover), used for the returns of the next year only. No group, or no amount for it: the highest fee is not known, nothing is assumed, and the return keeps an open point. `late_fee_cap` keeps limiting the fee as before in that case, and is the highest fee above ₹5 crore. Settings start on a date, older values stay, and a recorded return keeps its working (`late_fee_work`) | `gst/gstr3b.py` (`late_fee`), `gst/options.py`, `OptionsTab.tsx`; migration `e4a7c1d9f2b8` |

**The law applies until another amount is saved** (owner 2026-12-27; `options.LEGAL`, branch `feature/gst-late-fee-by-law`): ₹50 a day,
₹20 a day for a nil return, 18% interest a year and the highest fees below. A value saved in Settings → GST → Register and options wins
from its date, also a 0. The turnover group has no such value: without it the highest fee stays an open point and ₹10,000 (or the saved
`late_fee_cap`) limits the fee. Reference: Notification 19/2021 – Central Tax, section 47 above ₹5 crore, an equal State fee (point 27).

| Return | Setting | Central | With State |
|---|---|---|---|
| No tax to pay | `late_fee_cap_nil` | ₹250 | ₹500 |
| Turnover up to ₹1.5 crore | `late_fee_cap_small` | ₹1,000 | ₹2,000 |
| Above ₹1.5 crore, up to ₹5 crore | `late_fee_cap_medium` | ₹2,500 | ₹5,000 |
| Above ₹5 crore | `late_fee_cap` | ₹5,000 | ₹10,000 |

Examples at ₹50 a day (₹20 for a nil return), turnover up to ₹1.5 crore: 5 days late **₹250**; 50 days ₹2,500, limited to **₹2,000**;
a nil return 30 days late ₹600, limited to **₹500**.

Worked example: GST ₹300 of an April sale was due on 20 May and is paid on 18 June: 29 days, 300 × 18% × 29 ÷ 365 = **₹4.29**. Paid on 10 June and
filed on 18 June: 21 days, **₹3.11**.

### 7.8 One HSN list and simpler settings (owner 2026-12-27; `feature/gst-settings-simplification`)

| Change | Rule | Where |
|---|---|---|
| **One HSN list** | Settings → GST → Codes and rates and Products → HSN show the same list. The code, description, unit and rates by date are in `gst_rates`; `hsn_codes` is only the row a category and a purchase line point to. New codes have 4 digits (accountant, 2026-12-25); a new installation starts with 7113 | `hsn_codes/service.py`, `gst/service.py`, `HsnList.tsx` |
| **The category decides** | Every category has a code (compulsory for a new one, `gst:settings`). Purchase lines, stock, bills and gift items follow it; there is no choice on the line and no code of the product type any more. A posted line keeps its code until its category changes | `purchases/lifecycle.py`, `lineHsnCode` |
| **Changing a wrong code** | Preview, reason, one transaction, nothing or all; for the whole code or for one category. Refused when the GST rate differs. Categories, stock, open orders, drafts and gift items get the right code. A posted purchase is amended: code only, saved tax unchanged, with its change history. Bills of the running month get a new invoice revision. Named in the preview and left as they are: bills of earlier months, purchases of a reviewed or filed month, those whose Self-Invoice belongs to a month that has ended, lines with goods on a purchase return, and imported documents. The wrong code is switched off, never deleted | `hsn_codes/correct.py` |
| **New GST rate** | Entered once with its first day for all silver goods, or for repairs: every code with the present rate and the tax rows follow. One code can still have a rate of its own (Rates by date); rates, variants and treatments by date stay | `gst/rate_change.py` |
| **Switches** | A change applies at once; there is no day to enter. The history shows who, the exact time, before, after and the reason. A start saved earlier for a later day is shown and can be called off. Only the law's amounts may start on a later day | `gst/options.py`, `OptionsTab.tsx` |
| **Register switched off** | Superuser only, with a warning and a reason. Bills print with GST as usual; the ERP keeps no document of them. Nothing is left out silently: Overview counts them, the checks name them, and a month cannot be reviewed until each bill has its invoice or an explanation. Silver given to dealers is recorded without GST and listed. Purchase GST is still recorded, issued documents keep following the normal rules, and reviewed or filed months stay locked | `gst/options.py`, `gst/reconcile.py`, `gst/months.py` |
| **Register switched on again** | The bills without an invoice are shown first. One step makes them: the bill's own number and date, the real time of issue, never a second one. `GET /gst/excluded` keeps the list of everything that was left out, with who, when and what became of it | `gst/missed_invoices.py`, `MissedInvoices.tsx` |
| **Removed settings** | Code of Metal Invoices, job work, the method of the 180-day interest (always A at 18%, B for information; the Admin's adjustment stays), the table of a note reversed by hand (always 4(A)(5)). Old rows stay in `gst_options` and are not read | `options.RETIRED` |
| **Missing details** | No tab of its own. GST → Overview lists dealers, purchases and imports with missing details, also before the register starts; the filter of the dealer list stays | `MissingDetails.tsx` |

Migration `f5b8d2a6c3e1` adds the missing rows of the HSN list and one unique index; no table, no column and no existing row changes. The
columns `product_type_id`, `hsn_type`, `tax_id` and `tax_pct` of `hsn_codes` stay in the database and are read by nothing.

### 7.9 Three kinds of open lines; the register's first day; codes by category (owner 2026-12-28; `feature/gst-review-simplification`)

**GST → Reconciliation → Open lines** (and the lines of a GSTR-3B) has three kinds. Each line has a short title and an ⓘ that says what
happened and what to do (`pointHelp.ts`; a test compares its codes with the server's).

| Kind | Holds up the month | Lines |
|---|---|---|
| **Must be put right** | until corrected; a reason does not settle it | a check that differs, missing HSN code or GSTIN, an open correction, an earlier filed month that no longer agrees; in GSTR-3B: GSTR-1, GSTR-2B, undecided credit, cash and the like |
| **Needs your reason** | until a reason is written (one for several lines is possible) | a bill or dealer silver without its GST invoice, a consumer total below zero, Self-Invoices and a Self-Invoice that differs, GSTR-3B different from GSTR-1, GSTR-3B differences |
| **To know** | no | everything the accountant answered (below), and reminders |

- **No accountant section.** "For the Accountant", its answers and `gst/statutory.py` are gone, also from Overview, Periods and the
  Excel pack. An answer that was saved before stays readable on its line and counts as a reason.
- **What the accountant answered** is now only shown: an invoice revised in its month keeps its number; cancelling is enough after goods
  came back in the month; a counter sale to a customer of another State has CGST + SGST; no GST on a repair advance; a credit note without
  address is allowed; a missed sale counts in the present month; notes on bills from before the register are reported by the accountant;
  silver for an older purchase gets its Metal Invoice; silver for returned goods comes with the dealer's own invoice.
- **Still to ask before filing**: how Self-Invoices go into Table 13. They exist only with reverse charge, and need a reason.
- **Carried lines.** What a GSTR-1 was filed with open follows into the later months until a reason is written **after** that filing.
  Lines that are only to know are not carried. What must be put right stays so in its own month, whatever was written.

**The register's first day.** Registers, checks, open lines and missing details count purchases, silver, returns, advances and gifts from
the first day of the register, also inside a month. Not touched: opening balances, the records themselves, and what the owner added by
hand to the input credit register from before that day; these still count. A dealer's credit note received on or after that day is listed,
also for goods sent back before it. (`registers.since`, `registers.counted`, `purchases/gst_snapshot.incomplete`)

**A changed HSN code follows the category.** One wrong code may have served several categories. Each old line gets the code its own
category has now; the entered code goes only to the categories that had the wrong one. When a category has no usable code, or one with
another GST rate, the line is named in the preview ("Please check these") and left as it is, and the wrong code stays switched on, so the
change can be repeated. A category without any wrong line never changes. Everything of §7.8 stays: preview, reason, audit, saved tax,
earlier and filed months. Records corrected before 2026-12-28 are not corrected again (sample data). (`hsn_codes/correct.py`)

**The official date of 9987** is not verified: Settings shows "not verified" in grey, no return or bill uses that date, and it stays empty
until somebody has read it in the notification. No migration, no new permission.
