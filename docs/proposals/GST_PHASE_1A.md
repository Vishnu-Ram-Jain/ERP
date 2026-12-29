# GST Phase 1A: technical plan and database design

> Design record of 2026-12-25. **Changed on 2026-12-27** ([GST_MODULE.md §7.8](../GST_MODULE.md)): silver jewellery is **7113** (4 digits), not
> 711311; the category alone decides the code, without a fallback to the product type; the Missing details tab is gone.

**Design approved by the owner on 2026-12-25 with six safeguards (below); built on the same branch.** Branch
`feature/gst-foundation`, from the integration branch `895e6e7` (still its latest commit); migration head `b8e4d1f6a3c7`. Scope:
[GST_MODULE.md](../GST_MODULE.md) §2. Commit, pull request and merge into the integration branch: approved 2026-12-26. Release, shop database, Zinger import and Phase 1B
each need their own approval.

**The owner's safeguards and where each is met**

| Safeguard | Met by |
|---|---|
| 1. Historical dummy transactions are never reconstructed, backfilled or corrected | The migration writes no bill, purchase, ledger or stock row (`test_gst_migration.py`) |
| 2. An old purchase without a saved rate asks for the tax; no rate is inferred | `purchases/gst_snapshot.py`; the amend form clears the tax and refuses to save until it is chosen |
| 3. The existing invoice copy keeps the supplier details; no new column without approval | Kept in the bill's existing `seller` JSON copy; no column added |
| 4. Rollback does not depend on audit records | The original values are constants in the migration file, and each switched-off row carries its own note (§1.9) |
| 5. An unverified statutory date is not recorded as a fact | `statutory_from` of 9987 stays empty; the screen shows "Not confirmed" |
| 6. Codes, rates and requirements are confirmed before production | **Open: a condition of the production release (§7)** |

**Existing data is dummy data** (owner, 2026-12-25). It is kept as it is and never repaired: no backfill, no reconstructed tax. The design
serves real data, from the Zinger import onwards. Migration and recovery safeguards are not relaxed.

## 1. Database design (approved 2026-12-25)

One additive migration after `b8e4d1f6a3c7`: **3 new tables, 20 new columns on 6 existing tables, and the master-data corrections in
§1.5**. Nothing is dropped, renamed or retyped, no table is rebuilt, and no bill, purchase, ledger or stock figure is written.

Money is `NUMERIC(14,2)`, rates `NUMERIC(6,3)`. New tables also have `id`, `created_at`, `updated_at` (set by the database), `created_by`,
`updated_by` (user id, may be empty). "Empty" means NULL.

### 1.1 New table `gst_registrations`: the shop's registration, by date

| Column | Type | Empty? | Default | Rule |
|---|---|---|---|---|
| `legal_name`, `trade_name` | String(150) | No | none | not blank |
| `gstin` | String(15) | No | none | format, check character and state code checked |
| `address` | Text | No | none | not blank |
| `pincode` | String(6) | No | none | 6 digits |
| `state_code` | String(2) | No | none | first two digits of the GSTIN |
| `registration_type` | String(20) | No | `regular` | `regular`, `composition` |
| `registered_on` | Date | No | none | effective date on the certificate |
| `filing_frequency` | String(10) | No | `monthly` | `monthly`, `quarterly` |
| `status` | String(12) | No | `active` | `active`, `suspended`, `cancelled` |
| `valid_from` | Date | No | none | these details apply from this date |
| `valid_to` | Date | Yes | empty | empty = current; not before `valid_from` |
| `change_reason` | Text | No | `''` | the ERP requires it on every change |

- **Indexes:** unique `valid_from`; unique "only one current row".
- **One registration per date.** Overlapping periods are refused under the branch lock, so two changes at once cannot both pass.
- Rows are never deleted. Every change is in the audit log with old and new values. **Starts empty**; you type the details in Settings.

### 1.2 New table `gst_rates`: HSN / SAC reference, by date

| Column | Type | Empty? | Default | Rule |
|---|---|---|---|---|
| `code` | String(8) | No | none | 4, 6 or 8 digits |
| `variant` | String(30) | No | `''` | lets one code have two uses later (9988 making / job work) |
| `kind` | String(3) | No | none | `HSN`, `SAC` |
| `description` | String(200) | No | none | |
| `unit_code` | String(10) | No | `''` | set only when every sale is by weight; blank = decided by the line (§1.5) |
| `treatment` | String(12) | No | `taxable` | `taxable`, `nil`, `exempt`, `non_gst`; the last three need rate 0 |
| `rate` | Rate | No | none | total GST %, 0 to 100 |
| `valid_from` | Date | No | none | **ERP reference start** |
| `valid_to` | Date | Yes | empty | not before `valid_from` |
| `statutory_from` | Date | Yes | empty | **date the cited notification took effect** (new in this version) |
| `reference` | String(200) | No | `''` | notification |

- **Indexes:** unique (`code`, `variant`, `valid_from`); unique "one current row per code and variant", whatever its treatment.
- Overlapping periods of one code and variant are refused under the branch lock.
- A saved code, rate and start date never change. A new rate is a new row and the old one gets an end date.

### 1.3 New table `import_records`: where an imported record came from

| Column | Type | Empty? | Default | Rule |
|---|---|---|---|---|
| `source_system` | String(20) | No | none | `zinger` |
| `entity_type` | String(30) | No | none | tax document: `sale`, `purchase`, `purchase_return`, `credit_note`, `debit_note`; other: `customer`, `dealer`, `product`, `product_order`, … |
| `entity_id` | Integer | No | none | the ERP record's id |
| `source_ref` | String(80) | No | none | the old system's own id; not blank |
| `source_doc_no` | String(60) | No | `''` | original number, unchanged |
| `source_doc_date` | Date | Yes | empty | original date, unchanged |
| `batch` | String(40) | No | none | which import run |
| `gst_status` | String(20) | No | none | tax document: `review`, `reported_elsewhere`, `reportable`; anything else: only `not_applicable` |
| `note` | Text | No | `''` | the ERP requires it for `reported_elsewhere` |

- **Indexes:** unique (`source_system`, `entity_type`, `source_ref`); unique (`entity_type`, `entity_id`) for tax documents; plain
  (`entity_type`, `entity_id`); plain (`source_doc_no`). **Starts empty.** Rules in §1.8.

### 1.4 The 20 new columns (names and types unchanged)

| Table | Column | Type | Empty? | Default | Meaning when not filled |
|---|---|---|---|---|---|
| `customers` (2) | `state_code` | String(2) | Yes | empty | not recorded |
| | `gst_reg_type` | String(20) | Yes | empty | **not recorded**; `unregistered` is a confirmed answer |
| `dealers` (2) | `state_code` | String(2) | Yes | empty | not recorded; listed as incomplete |
| | `gst_reg_type` | String(20) | Yes | empty | **not recorded**; `unregistered` is a confirmed answer |
| `purchases` (11) | `supplier_invoice_date` | Date | Yes | empty | not recorded |
| | `supplier_gstin` | String(15) | No | `''` | none recorded at posting |
| | `supplier_state_code` | String(2) | No | `''` | none recorded at posting |
| | `supplier_reg_type` | String(20) | No | `''` | none recorded at posting |
| | `cgst_rate`, `sgst_rate`, `igst_rate` | Rate | Yes | empty | not available |
| | `cgst`, `sgst`, `igst` | Money | Yes | empty | not available |
| | `tax_source` | String(12) | No | `''` | `''` = split not available (§1.7) |
| `taxes` (3) | `valid_from`, `valid_to` | Date | Yes | empty | always valid, as now |
| | `note` | String(200) | No | `''` | why a row was switched off |
| `hsn_codes` (1) | `note` | String(200) | No | `''` | why a row was switched off |
| `product_categories` (1) | `hsn_id` → `hsn_codes.id` | Integer | Yes | empty | use the product type's code, as now |

- `tax_source` allows `''`, `saved`, `amended`, `imported` and `derived` (database check). `gst_reg_type` allows `unregistered`, `regular`,
  `composition`, checked by the ERP so that a later type needs no schema change. No new index on these tables.
- Reused: supplier invoice number (`invoice_no`), taxable value (`tax_base`), tax basis (`tax_basis`), total GST (`tax_amount`).

### 1.5 Classification

**Reference codes added to `gst_rates`** (all `taxable`; `valid_from` 22-09-2025)

| Code | For | Unit | Rate | `statutory_from`, notification |
|---|---|---|---|---|
| 711311 | Silver jewellery and its parts | by line | 3 % | 22-09-2025, 9/2025 |
| 7114 | Silver articles, utensils, idols, photo frames | by line | 3 % | 22-09-2025, 9/2025 |
| 7118 | Silver coins | by line | 3 % | 22-09-2025, 9/2025 |
| 7106 | Silver bars, bullion, refined silver | GMS | 3 % | 22-09-2025, 9/2025 |
| 7112 | Unrefined scrap and melting waste | GMS | 3 % | 22-09-2025, 9/2025 |
| 9987 (SAC) | Repair services | none | 18 % | left empty until the accountant confirms it (safeguard 5); 11/2017, entry 25 |

- **Length.** The GST portal asks for 4 digits up to ₹5 crore turnover. 711311 is a valid longer code and stays.
- **71069100 is replaced by 7106.** The official 2024 tariff list has no 71069100: it is split into 71069110, 71069190 and others.
- **Unit.** A piece sold by weight reports GMS; a piece sold by the piece without a weight (the photo frames) reports PCS. The bill line already
  holds which one it is, so no column is needed. The portal's own unit list is checked when the return is built (1B).
- 3 % is not new on 22-09-2025: these headings were already at 3 % in the July 2017 rate booklet. The date is that of the notification now in force.

**Final category mapping** (all 7 categories; every category gets its own code)

| Category | Subcategory | Today | **New** | Pieces | Why |
|---|---|---|---|---|---|
| BAR SILVER | Bar Silver | 711311 | **7106** | 0 | bars |
| SILVER COIN | Coins | 711311 | **7118** | 7 | coins |
| SILVER PHOTO FRAME | Silver Photo Frame | 711311 | **7114** | 2 | articles |
| AGARBATHI STANDS | Agarbathi Stands | 711311 (1), 71061000 (5) | **7114** | 6 | articles |
| LINKS | Slink | 711311 (22), 71061000 (2) | **711311** | 24 | jewellery and parts |
| HOOKS | none | 711311 | **711311** | 0 | jewellery parts |
| Rings | Silver Ring | 711311 | **711311** | 1 | jewellery |

**Rule, in the one function every bill, bill edit and order delivery uses:** the category's own code; if it has none, the product type's code.
A piece filed under the wrong product type therefore still gets the right code. New categories should be given a code; the category screen asks for it.

**Product types** (fallback only). Two are in use: Silver → 711311 and Silver Articles → 7114. The other ten are deleted types.

**`hsn_codes` rows:** switched off: 71061000 (Receipt), 71069100, 000000, 71131910. Already off: 71061000 (Issue). Added: 7114 (type
Silver Articles), 7106 and 7118 (no product type; with type Silver they would become the code of all jewellery). One row per code; the draft had 7114 twice.

**Effect:** the ERP refuses to bill a piece that has no code. The switched-off gold and gift codes belong to deleted product types with no stock, so nothing sold today is
affected.

**Purchases** suggest the category's code on the line, and the user can change it. The product-type check accepts the category's own code. A purchase
still does not need a code to be posted; a missing one is listed.

**Repair bills** print no code today. New ones print 9987 on the repair line, saved with the bill; older ones do not change.

**`taxes` rows switched off (15):** Gift Articles CGST 14, SGST 14 · Gift Articles_Others IGST 28 · Gift_Articles_Others IGST 28 · Stone CGST 0.75 · Stone_Others
IGST 1.5 · Karigar CGST 1.5, SGST 1.5, IGST 3 · Accessories CGST 9, SGST 9 · Accessories_Others IGST 18 · Expense CGST 1.5, SGST 1.5, IGST 3.
**Kept (9):** Purchase, Sale, Sale_Others, Repair, Repair_Others. No workflow needs the 15: the full backend suite ran with them off (1,957 passed;
the 2 failures need a browser tool this computer does not have).

Saved bills hold their own copy of the code, and saved purchases point to rows that are never deleted, so no master change alters a posted document.

### 1.6 The two masters

| | Tax Master (`taxes`) | GST Rates (`gst_rates`) |
|---|---|---|
| Purpose | **Calculates** the GST on bills and purchases, as today | **States** the legal rate of each code, with dates and the notification |
| Used by | Sales, purchases, repairs | Code lists, the comparison below; returns in 1B |
| Change | New dated row; the old one gets an end date | The same |

- **Comparison** in Settings → GST: for each code in use, Sale (CGST + SGST and IGST), Purchase and Repair rates are compared with the reference for the
  same date. A difference is listed, never corrected by itself.
- A switched-off or out-of-date tax row cannot be picked for a new purchase, on the screen or through the API (today it can).
- A row used by a purchase cannot be deleted, and its type, rate and purpose cannot be changed. The screens offer "switch off".
- **Phase 1B:** the rate comes from the code and the date in `gst_rates`, the Tax Master keeps the split, and an unresolved difference stops an affected
  return from being marked ready.

### 1.7 Purchase tax snapshot

**Saved at posting and never re-read from a master:** supplier invoice number and date; supplier GSTIN, state and type; taxable value and basis; the three rates; CGST, SGST, IGST;
total GST; `tax_source`. A later change to the dealer or the Tax Master does not reach a posted purchase.

| `tax_source` | Meaning | Written in 1A |
|---|---|---|
| `saved` | Calculated by the ERP at posting | Yes |
| `amended` | Tax changed by an amendment; the original is in the history | Yes |
| `imported` | Exactly as Zinger gave it | By the import |
| `''` | No split available: total only, shown as "Split not available" | Existing rows only |
| `derived` | Worked out by the ERP | No, reserved |

"Verified against the supplier's document" is a separate fact, recorded in Phase 2. No label above claims it.

**Rounding, unchanged:** each part is rounded by itself (Decimal, ROUND_HALF_UP), and the total is the sum of the parts, so they always agree.

| Case | Taxable | Parts | Total |
|---|---|---|---|
| New local purchase, 1.5 % + 1.5 % | 975.00 | 14.625 → 14.63 and 14.63 | **29.26** |
| New other-state purchase, 3 % | 975.00 | IGST 29.25 | **29.25** |
| First one again, after the Tax Master changes to 2.5 % | 975.00 | 14.63 and 14.63 | **29.26** |
| Same purchase amended to 1,000.00 | 1,000.00 | 15.00 and 15.00, still 1.5 % | **30.00** |
| Zinger gives 14.63 + 14.62 | 975.00 | 14.63 and 14.62, kept as given | **29.25** |
| Zinger gives only the total | 975.00 | empty, flagged; **not** split | **29.25** |
| Zinger gives 14.63 + 14.63 and total 29.25 | 975.00 | kept as given, flagged "does not add up" | **29.25** |

The paisa between the first two rows is correct rounding, not an error. A paisa's difference from the supplier's paper is compared in Phase 2.

**Amendment**

- It uses the saved rate. Another rate applies only if the user picks another tax row.
- When the tax changes, the source becomes `amended`. The old and new rates, parts, total, source and supplier details are written to the purchase's
  change history, and posting writes the original to the audit log. So a new rate never erases where the first figure came from. An imported purchase also keeps its import record.
- Supplier details are refreshed from the dealer only when the user asks for it in the amendment. It is logged too.
- An existing dummy purchase keeps its total. If its tax is changed by an amendment, it is saved as `amended` from then on.

### 1.8 Zinger import safeguards

**Identity.** Zinger's own id, number and date are kept. Without an id, one is built from document type, number and date. An id, once used, is
refused in any later batch; one ERP document cannot have two ids; two old customers can be joined into one ERP customer. The same number
under two ids goes to `review`.

**Existence.** One column cannot point to several tables, so the ERP checks in the same transaction that the record exists, and a check lists any that
do not. The ERP never deletes business records.

**The status belongs to a document**, never to a customer, dealer, order or piece; the database refuses it there.

| Scenario | Treatment |
|---|---|
| Imported invoice already reported through Zinger | Left out, never reported twice |
| Imported invoice marked reportable | Included in its period |
| Imported invoice awaiting classification | Affected return cannot be marked ready |
| New invoice to an imported customer | Reported normally |
| New purchase from an imported dealer | Reported normally |
| Final invoice of an imported open order | Reported normally |
| New credit or debit note against an imported invoice | Reported by itself, quoting the original Zinger number and date |

**Protection, in the backend and in Phase 1A.** Sale Edit, sale cancel, purchase amend, purchase cancel, purchase return amend and cancel refuse an imported document
that is `reported_elsewhere` or still in `review`. The check is inside these functions, after the row lock, so no screen or API call can go around it, and previews show the
reason. Collecting money, delivery and a new purchase return stay possible. Phase 1B replaces the refusal with the proper note.

**No recalculation.** Imported amounts, codes and GST are stored as given and never replaced by master values. Missing or inconsistent ones are listed for review.
Changing a status needs `gst:settings` and a reason, and is audited.

### 1.9 Migration and rollback

**Upgrade** (only in an approved release; the application stopped, a verified backup taken with `release_check`)

1. **Check first, change nothing.** Each row in §1.5 must be found exactly once with the expected code, rate and purpose. A missing, renamed, duplicated
   or different row **stops the migration** with a list. A row already in its final state is reported and kept. An empty database (new installation) is accepted: the seed carries the new lists.
2. Add the tables and columns, in place.
3. Make the corrections. For every row changed or added, write an audit-log entry with its complete **before** and **after**.
4. `release_check reconcile` compares every table with the backup. It gets one addition: a release names the tables whose rows it corrects (here `taxes`,
   `hsn_codes`), and those are compared with the audit entries: `reconcile --corrected taxes hsn_codes`. Any other difference is still a failure. After a rollback and a second
   release the entries of a row must follow on from one another.

**Downgrade**

1. **Check first.** It is refused, with counts and before anything changes, if there is a registration, an import record, a customer or dealer GST detail, a purchase with a `tax_source`, a
   supplier detail, a purchase line on a new code, or a rate, tax row, code or category link that differs from the recorded "after" (someone's own entry).
2. Otherwise each corrected row gets back its exact "before", the added rows, columns and tables go. The "before" values are constants in the migration file and a row it switched off is
   recognised by its own note, so rollback works even if audit records were removed (safeguard 4). A row that was already off stays off.

**Restore** is the way back after use or after a failed upgrade: the backup together with the previous code version, then integrity, counts and totals. It needs its own
approval, and everything entered after the backup is lost. Backups are never deleted.

Tried on a scratch SQLite copy: the 20 columns go on and come off in place, with every old value identical.

## 2. Other rules

- **Registration on bills.** Once a registration is current, each new bill saves the brand name as now, plus the registered trade name, legal name, address, GSTIN and state code. A bill
  date without an active registration is refused. Before the first registration everything works as today. Later changes never reach a saved bill.
- **Invoice.** Brand, logo, heading and spacing stay as they are in every format, plain paper included. The registered name and address print beside the GSTIN in all formats,
  and "For …" at the signature names the registered trade name. WhatsApp uses the digital copy. Bill Print Configuration keeps the brand details editable; only its GSTIN becomes read-only.
- **GSTIN.** A new or changed one must have the right format, check character and state code, for the shop, customers and dealers. An old value that is not being changed never blocks a save.
- **Incomplete dealer.** A GST purchase saves with the approved warning ("credit pending"). The report lists dealers without a type or state, and registered ones without a GSTIN. A
  confirmed unregistered dealer without a GSTIN is complete.
- **Lock.** Registration, rate and tax changes take the branch lock, so a rate cannot change in the middle of saving a bill.

## 3. Permissions

| Permission | Allows | Admin | Employee |
|---|---|---|---|
| `gst:read` (new) | See Settings → GST and the missing-details lists | Yes | No |
| `gst:settings` (new) | Change registration, rates, HSN and tax rows, import status | Yes | No |

Changing HSN and tax rows moves from `product_meta:manage` to `gst:settings`. Only the Admin can do it today, so nobody loses access. No Accountant role yet (1B).

## 4. Screens and files

| Screen | Change |
|---|---|
| **Settings → GST** (new) | Registration (with history) · Codes and rates (with the comparison) · Tax rates · Missing details |
| HSN Code, Category | Code from the reference list, switch off instead of delete; the category's code |
| Dealer, Customer | GST registration type (customer: only with a GSTIN); "GST details missing" filter on dealers |
| Purchase | Supplier Invoice Date, suggested code, warning, saved tax and its source |
| Invoice | §2 |

Backend: new `app/modules/gst/`, `app/common/gst_states.py` and the migration; changes in `common/gstin.py`, `taxes/`, `hsn_codes/`, `product_categories/`, `customers/`, `dealers/`, `purchases/`,
`purchase_returns/`, `sales/`, the receipts' shop details (`orders/`, `schemes/`, `reports/`), `rbac/permissions.py`, `seed.py`, `tools/release_check.py`. Frontend: new `features/gst/`; the screens above.

## 5. Sequence and tests

| Step (one commit each, when commits are approved) | Tests |
|---|---|
| 1. Cancelled-invoice print fix (done) | 3 tests, checked on A4 |
| 2. Documents (done, plus this file) | links |
| 3. Models, migration, masters, category codes | migration tests below; mapping table row by row; coins, frames and jewellery side by side; used rows locked; posted documents unchanged |
| 4. Registration, invoice | one registration per date, two changes at once, old bill unchanged, all formats |
| 5. Customers, dealers | check character, state, "not recorded" against "unregistered", missing list |
| 6. Purchase tax | the §1.7 table row by row, history keeps the original, dealer balance unchanged |
| 7. Import records and protection | duplicates across batches; each of the six protected actions refused; the §1.8 table as far as 1A goes |
| 8. Full local regression, then a browser check on a scratch copy | backend, `npm test`, build |

- **Migration tests:** SQLite and PostgreSQL upgrade; schema drift (`alembic check`); upgrade → downgrade → upgrade; links between tables; records and totals
  unchanged; stop on an unexpected row; exact "before" restored; downgrade refused after use; backup restored and reconciled.
- **PostgreSQL** is not installed on this computer. Those tests run in the project's CI, which starts only on a pull request, so they need your approval to commit, push and open one.
- Existing helpers are reused (`migration_db.py`, the sales and purchase fixtures). The eight test uses of a made-up GSTIN with a wrong check character get a valid made-up one. No tests for
  repairing dummy data. No existing coverage is removed. The full local run stays until branch protection is on.

Not in Phase 1A: everything the owner listed for later phases ([GST_MODULE.md](../GST_MODULE.md) §2).

## 6. Sources

| Fact | Source read |
|---|---|
| 3 % for 7106, 7112, 7113, 7114, 7118 from 22-09-2025 | [Notification 9/2025-Integrated Tax (Rate)](https://courier.cbic.gov.in/ECCS/advisory/2025/NOTIFICATION%20NO.%209_2025-INTEGRATED%20TAX%20(RATE)%20-1759486719.pdf); [consolidated chart to 31-03-2026](https://comtax.wb.gov.in/GST/GST_PPU/CONSOLIDATED%20GST%20RATE%20CHART%20OF%20GOODS_20260416.pdf) |
| 3 % since July 2017 | [CBIC rate booklet, 03-07-2017](https://cbic-gst.gov.in/pdf/goods-rates-booklet-03July2017.pdf) |
| 711311, 71181000 / 71189000 exist; 71069100 does not | [DGFT Trade Notice 11/2024-25](https://content.dgft.gov.in/Website/dgftprod/f6d9d4ad-5eda-411b-be3d-508cd1013618/Trade%20Notice%2011%20-%20ITC(HS)%20based%20Export%20Policy.pdf) (an export-policy list, August 2024) |
| 4 digits up to ₹5 crore | [GST portal advisory, 25-04-2025](https://tutorial.gst.gov.in/downloads/news/updated_advisory_hsn_table12_25042025.pdf) |
| 9987 at 9 % + 9 % from 01-07-2017 | [Notification 11/2017-Central Tax (Rate), as amended to 01-04-2019](https://www.gstcouncil.gov.in/sites/default/files/2024-02/11-rate_notification-cgst-01.04.2019.pdf) |

**Not verified:** later 2026 changes to goods, changes to 9987 after April 2019, and the portal's unit list (§7).

## 7. Conditions of the production release

**Phase 1A is not released to the shop until every line below is confirmed** (owner, 2026-12-25 and 2026-12-26). They do not
hold up development or the merge into the integration branch. Each answer is recorded here with its date and who gave it.

| # | To confirm, with the accountant | In the code today | State |
|---|---|---|---|
| 1 | The six codes: 711311 jewellery, 7114 articles, 7118 coins, 7106 bars and bullion, 7112 unrefined scrap, 9987 repair service | The same six (§1.5) | **Open** |
| 2 | The rates: 3 % for the five goods codes, 18 % for repairs, and no later 2026 change to the goods | 3 % and 18 % | **Open** |
| 3 | The current entry for 9987 after April 2019, and the date it applies from | No date is stated; the screen shows "Not confirmed" | **Open** |
| 4 | The portal's unit list (`GMS` for bullion and scrap) | `GMS` for 7106 and 7112, none for the others | **Open** |
| 5 | The compulsory invoice fields that apply to the shop's bills, and that what Phase 1A prints (registered trade name, GSTIN, address, the customer's State when it is filled in) is enough until 1B | As described | **Open** |

A different answer to lines 1–4 is a correction in Settings → GST or in the migration before the release, approved by the owner;
line 5 may bring a 1B item forward.
