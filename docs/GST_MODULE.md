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
| **1A Foundation** | Registration settings; HSN / SAC and dated rates; customer and dealer GST details; purchase tax saved on the purchase; markers for imported records; cancelled-invoice print fix; documents corrected | **Built and merged into the integration branch 2026-12-26 (PR #68). Not released: five statutory confirmations come first** ([design](proposals/GST_PHASE_1A.md), §7) |
| **Zinger import** (planned January 2027) | The old ERP's data (§5) | Own approval |
| **1B Documents and returns** | Credit / debit notes, fresh invoices, old silver purchase vouchers, dealer metal tax invoices, self-invoices, exact reprints; periods; registers; GSTR-1, provisional GSTR-3B; Accountant role; gifts register | [Design](proposals/GST_PHASE_1B.md) approved 2026-12-26, "Start changes". Built in three batches (§6), pull requests open; **merge, release and start date each wait for the owner** |
| **2 Input tax credit** | Credit on purchases and expenses, GSTR-2B upload, GST on purchase returns, the complete liability | Own design approval |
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
| Mandatory invoice fields (decision 9) | 1A prints the registered trade name, GSTIN and address; the rest in 1B |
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

### 6.2 Choices made while building

1. The month table and its lock came in migration 1, not 3, so a month can never close under a document being written.
2. One bill change can give at most one document of each kind, and a repeated request none. Only when part of a bill is past
   30 November of the next financial year are there two Credit Notes: one with GST effect, one without.
3. Paisa: a bill's GST is worked out on the whole bill, a note's on its own lines. A difference of up to ₹1.00 is settled
   inside the notes and never stops a bill. The documents of a bill always add up to the bill, to the paisa.
4. The ₹50,000 address rule stops a **new** consumer bill only. An edit that crosses it is saved.
5. Items with different GST rates on one bill are refused with "make a separate bill". A code missing in the rate list is not refused.
6. The daily cash limit follows its own option and date, not the register's.
