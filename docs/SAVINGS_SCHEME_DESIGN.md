# Savings Scheme — consolidated design for approval (draft, 2026-12-23)

Status: **design only**. No code, migration, database change or commit until the Product Owner approves it.
Reviewed against the released code (`master` `b8a94e3`): `sales/pricing.py`, `sales/service.py`, `edit.py`, `cancel.py`,
`orders/models.py`, `orders/service.py`, `orders/billing.py`, `reports/daybook.py`, `common/locking.py`, the numbering
helpers, `features/dashboard/DashboardPage.tsx` and the reporting kit. All figures below were computed with the
released `sales/pricing.py` functions.

Out of this release (owner): SMS, WhatsApp, reminders, the scheduler, mobile payments, interest-based schemes, the
metal-rate range, diamond adjustment, Zone/County and the QR print.

---------------------------------------------------------------------------------------------------------------------

## 1. Concepts and the three balances

| Term | Meaning |
|---|---|
| **Scheme Type** | The template: Money or Weight, months, min–max instalment, bonus rule, Adjustment Type, refund policy |
| **Chit** | One customer's enrolment (`WS50002`), with the terms copied from the type on the day of enrolment |
| **Payment** | One instalment received (`receipt`); a Weight chit converts it to grams at the payment's rate |
| **Disbursement** | Created when a chit is closed (`dis. ID`); it holds the value the customer can use |
| **Use** | One utilisation of a disbursement on a sales bill or a Product Order, or its reversal |

Every chit keeps **principal**, **bonus**, **offer**, **used**, **refunded** and **available** separately, in ₹ and (for
Weight chits) in grams. Identity, checked by tests and by the Scheme Liability report:

    available = principal + bonus + offer − used + reversed − refunded      (₹ and grams, each)

Scheme money is **a liability, never revenue**; it is not Customer Credit (it cannot be spent with the existing
"Customer Balance" mode) and never touches Shop Metal Stock (saved grams are a promise, not metal held).

## 2. Scheme Type (Admin)

| Field | Rule |
|---|---|
| Name, Group Code | Group Code unique (MS5, WS11); it starts every Chit No |
| Kind | Money or Weight |
| Months | 1–60 |
| Min / Max instalment | e.g. ₹1,000 – ₹5,00,000; each chit fixes its own instalment in this range |
| Bonus | None, **flat** (₹ for Money, grams for Weight), **% of principal**, or **N instalments** (Money: N × instalment; Weight: average grams per instalment × N) |
| Bonus lateness rule | "Flexible" (default: dues may be paid late) or "each due within X days of its due date" |
| Adjustment Type | INR, WEIGHT, NO_WA_MC, NO_WT_WA_MC (§6) |
| Purity table | For the two NO_ types: per purity, the wastage and MC **still charged** to scheme customers (default 0 = fully waived), each flat or % |
| Refund policy | Off by default; when on, refunds of available principal are possible with `scheme:refund` (§9) |
| Status | Draft, Active, Stopped. Money terms lock once a chit uses the type; change = stop it and create a new type |

## 3. Chit lifecycle, dues and maturity

**Dates.** Enrolment date E, N months. Due *n* falls on E + (n − 1) months; the **maturity date** M = E + N months
(calendar months; a day missing in a month falls on its last day, e.g. 31-01 + 1 month = 28/29-02).
Example (screenshot WS50002): E 16-11-2026, N 5 → dues 16-11, 16-12, 16-01, 16-02, 16-03; M **16-04-2027**.

**Instalments are fixed.** A payment is one or more whole instalments.

* **Advance instalments**: allowed up to N in total. Paying all N early does **not** move M.
* **Missed instalments**: the due stays open ("Overdue n") and can be paid later; M does not move.
* **Due number** is derived: the k-th active payment settles due k. Cancelling a payment renumbers the later ones;
  receipts keep their numbers. "Update Due No" (Admin) corrects the starting due of imported chits, with a reason.

**Two separate conditions:**

| Condition | Meaning |
|---|---|
| **Instalments complete** | N instalments paid (active payments) |
| **Maturity reached** | today ≥ M |

**Bonus eligibility** = instalments complete **and** maturity reached **and** the type's lateness rule is met. A chit
closed before both conditions is an **early closure**: principal only — no bonus, no offer.

**Statuses** (owner's list, with closure and use kept apart):

| Chit status | When | Shown with |
|---|---|---|
| **Active** | open | "Fully paid – awaiting maturity", "Overdue n", "Maturity reached – n dues open" |
| **Matured** | both conditions met, not yet closed | bonus amount due |
| **Completed** | closed, disbursement unused | closure type Maturity / Early, Dis. ID |
| **Partially Used** | closed, disbursement partly used | available balance |
| **Used** | closed, nothing available | the bills / Order IDs |
| Cancelled | enrolled by mistake, no active payment (Admin, reason) | — |

Closure type (Maturity / Early) and the disbursement's use are separate fields; reopening is possible only by cancelling
an **unused** disbursement (§9).

## 4. Payments

Add Payment: due number (3/5), amount (fixed instalment × number of dues), payment date, mode (the existing money
modes), reference, agent (employee), counter no, collection type, remarks; for Weight: rate and grams.

* **Rate** defaults to the day's 99.9 rate (`daily_rates`); grams = round3(amount ÷ rate), ROUND_HALF_UP.
  Changing the rate needs `scheme:rate_override` (decision D10).
* **Receipt** A4 (print settings and branding of the existing receipts), "Not a tax invoice"; **Passbook** = A4
  statement of all payments with running totals.
* **Gear menu** on each payment: View, Print Receipt, Edit, Cancel.
  * **Edit, non-financial** (agent, counter, collection type, remarks): in place, audited.
  * **Edit, financial** (date, mode, rate, grams, amount): recorded as a cancellation of the old payment plus a new
    payment in one transaction; the old receipt shows "Replaced by …".
  * **Cancel**: reason required; the payment stays visible as Cancelled; accumulated grams, dues and balances are
    recalculated from active payments. Day Book: a same-day cancellation removes the receipt from that day's money; a
    later one is a money-out row "Scheme payment reversed" on the cancellation date (the original day stays as it was).
  * Refused once the chit is closed: cancel the (unused) disbursement first.

**Entry kinds** (kept on every payment, with entry date and user):

| Kind | What | Day Book | Grams |
|---|---|---|---|
| **Current** | received today | money in on the payment date | computed |
| **Late entry** | received on an earlier date, entered now (`scheme:backdate`) | money in on the **entry** date, marked "entered later" (owner decision D) | computed at the recorded rate |
| **Imported** | Zinger history / opening balance (`scheme:import`, separate approval for any real migration) | **never** | **recorded grams kept as given** (e.g. 11.235) |

Original payment date, entry date, rate, grams and the Zinger receipt reference are preserved; reports can filter by
kind. No Zinger data is migrated without a separate approval.

**Example — Weight chit, ₹2,000 × 5, bonus flat 1.000 g**

| Due | Date | Rate | Grams | Total |
|---|---|---|---|---|
| 1 | 16-11-2026 | 178.00 | 11.236 | 11.236 |
| 2 | 16-12-2026 | 168.00 | 11.905 | 23.141 |
| 3 | 16-01-2027 | 155.00 | 12.903 | 36.044 |
| 4 | 16-02-2027 | 160.00 | 12.500 | 48.544 |
| 5 | 16-03-2027 | 165.00 | 12.121 | 60.665 |

Closed on 16-04-2027 (both conditions met): principal ₹10,000 / 60.665 g + bonus 1.000 g = **61.665 g**.
Closed early after due 3: **36.044 g**, no bonus.
(The Zinger screenshots show 11.235 and 11.904: Zinger cuts the third decimal; Silvix rounds half-up, owner item 3.)

## 5. Closure and disbursement

Add Disbursement: date, closing basis, rate (Weight), offer amount (Admin, reason), disbursement type (Sale / New
Advance), employee. It creates **Dis. ID** and freezes the closing figures:

| Chit | Basis | Value held |
|---|---|---|
| Money | INR | ₹ principal + ₹ bonus + ₹ offer |
| Weight | Weight (default) | grams principal + grams bonus; offer in ₹ |
| Weight | INR (customer asks) | ₹ = round2(grams × closing-day rate) + offer; from then on a ₹ balance |

Consumption order inside a disbursement: **offer → bonus → principal** (decision D8), so what stays available is the
principal, which is the only part an authorised refund may return.

## 6. The four Adjustment Types on the Sales pricing architecture

### 6.1 What Sales does today (`sales/pricing.py`, unchanged)

For a calculated weight piece, with Silver Rate R (the 99.9 rate of the bill):

    pricing purity = purity + purchase wastage % + Sale Wastage %        (purity points)
    line rate      = round2(R × pricing purity / 100)
    wastage grams  = Net × v (/gm) | v (/pcs) | 0 (%)
    metal value    = round2((Net + wastage grams) × line rate)
    Sale MC        = round2(MC × Net) (/gm) | MC (/pcs) | round2(metal × % / 100) (%)
    Sale Value     = metal value + Sale MC

Fixed-value pieces (Sale Rate / Piece Price > 0) have no weight pricing. GST = round2(taxable × rate) per component,
after discounts. The order bill and the repair bill have their own rules (no discounts).

### 6.2 Proposed definitions (decision D1: confirm against how Zinger behaves)

The four types are a 2 × 2 grid: **what the saved value is measured in**, and **whether wastage and MC are waived**.

| Type | Value measured in | Wastage and MC on covered metal | On the bill |
|---|---|---|---|
| **INR** | ₹ | charged as normal | Chit payment, after GST |
| **WEIGHT** | grams, valued at the bill's R | charged as normal | Chit payment = round2(grams × R), after GST |
| **NO_WA_MC** | ₹ | waived (purity table) | waiver before GST + Chit payment after GST |
| **NO_WT_WA_MC** | grams | waived (purity table) | waiver before GST + Chit payment after GST |

Definitions for the two waiver types, per covered calculated line *i*:

    base fine grams  b_i  = round3(Net_i × purity_i / 100)
    covered grams    c_i  = min(grams left, b_i)                       (NO_WT_WA_MC)
                     c_i  = min(b_i, round3(₹ left / R))                (NO_WA_MC)
    k_i              = c_i / b_i
    SW_i             = metal value − metal value with Sale Wastage 0   (the Sale Wastage part, any type)
    waiver_i         = round2(k_i × (SW_i + Sale MC_i − table charge))  (pre-GST line discount "Scheme benefit")
    credit_i         = min(round2(c_i × R), Sale Value_i − waiver_i)    (Chit payment, after GST)

* **No double adjustment**: grams pay only for the metal (credit_i), wastage and MC are only waived (waiver_i), and
  credit_i is capped at what is left of the line, so a line is never paid twice; the grams consumed are exactly c_i.
* Purchase wastage % stays charged (it is part of the piece's price, D3). GST on the covered metal is paid by the
  customer, because the credit is applied after GST (D4, same as order advances).
* Lines are covered in bill order; the cashier can untick a line (D5). Fixed-value pieces, Piece lines, order bills
  and repair bills get **no waiver**: the chit can still pay them as a plain Chit payment (₹, or grams × R).
* A bill with a waiver carries no other discount and no coupon (D15); INR and WEIGHT chits combine with any discount.

### 6.3 Worked bill (R = ₹150.50; GST 1.5 % + 1.5 %)

| Line | Piece | Line rate | Metal | Sale MC | Sale Value | b | SW |
|---|---|---|---|---|---|---|---|
| Ring | 10.000 g, 92.5, Sale Wastage 8 %, MC ₹20/gm | 151.25 | 1,512.50 | 200.00 | 1,712.50 | 9.250 | 120.40 |
| Chain | 20.000 g, 92.5, Sale Wastage 0.05 /gm (1.000 g), MC 5 % | 139.21 | 2,923.41 | 146.17 | 3,069.58 | 18.500 | 139.21 |
| Idol | Fixed Sale Value | — | — | — | 3,000.00 | — | — |

Without a chit: taxable 7,782.08, GST 233.46, **bill total 8,015.54**.

| Type | Chit holds | Waiver (pre-GST) | Bill total | Chit pays | Customer pays | Left on Dis. ID |
|---|---|---|---|---|---|---|
| **INR** | ₹11,000 | — | 8,015.54 | 8,015.54 | 0.00 | ₹2,984.46 → Partially Used |
| **WEIGHT** | 24.139 g | — | 8,015.54 | 3,632.92 (24.139 × 150.50) | 4,382.62 | 0 → Used |
| **NO_WA_MC** | ₹4,000 | Ring 320.40 (9.250 g), Chain 267.30 (17.328 g) | 7,410.22 | 4,000.00 (3,999.96 metal + 0.04 plain) | 3,410.22 | 0 → Used |
| **NO_WT_WA_MC** | 24.139 g | Ring 320.40 (9.250 g), Chain 229.68 (14.889 g) | 7,448.96 | 3,632.89 (1,392.10 + 2,240.79) | 3,816.07 | 0 → Used |

Ring under the waiver types: Sale Value 1,712.50 − waiver 320.40 = 1,392.10, so its credit is capped at 1,392.10
(not 9.250 × 150.50 = 1,392.13): the paisa difference never becomes a second adjustment.

**Partial use (WEIGHT)**: 24.139 g on a ₹2,000 bill → grams used round3(2,000 ÷ 150.50) = 13.289 g, left **10.850 g**;
a later bill at R 160.00 values them at ₹1,736.00. When the chit's whole value is ≤ the bill, all grams are used (no
rounding remainder is left behind).

**Bill edit**: the old use is reversed and the new one recorded in one transaction under the disbursement lock (e.g.
removing the Chain from the NO_WT_WA_MC bill: back 14.889 g, its waiver disappears). **Bill cancel**: every use of the
bill is reversed, the grams / ₹ and their offer/bonus/principal split return exactly, never as cash or Customer Credit.

## 7. Sales integration (reuse, no parallel billing)

* New payment mode **Chit** in Add Payment, with the Dis. ID; like "Customer Balance" it is not money received, so the
  Day Book leaves it out (today's filter `P.mode != CUSTOMER_BALANCE` becomes "not a non-money mode").
* Validation under lock: customer of the bill = customer of the chit; ₹ ≤ available and ≤ Net Payable (no excess, no
  change, no refund through a bill); grams ≤ available.
* The waiver is a line discount with a new type **Scheme benefit**; GST, invoice printing ("Less: Scheme benefit",
  "Paid by Chit WS50002 / Dis. ID"), Sales Edit and Sales Cancel use the existing code paths.
* Transaction history: `scheme_disbursement_uses` keeps one row per use and per reversal, linked to the sale event.
* Concurrency: lock the disbursement row (`lock_row`) before reading its balance; same `Idempotency-Key` as the bill.

## 8. Product Order integration (reuse the advance mechanism)

* Disbursement type **New Advance**: choose an open order of **the same customer**; it becomes a
  `product_order_payments` advance with mode **Chit** and the Dis. ID. No Day Book receipt (the money was counted at
  each instalment).
* Order receipts and screens show **"Scheme transfer (Dis. ID …)"** apart from money advances.
* Order cancellation: the scheme-funded part returns to its disbursement automatically (not refunded, not Customer
  Credit); money advances follow the existing refund / credit choice. Delivery: the transfer is applied like any
  advance; a later cancellation of the delivery bill returns it to the disbursement (today's
  `cancel._paid_by_mode` refunds an advance "by its modes": the Chit part is routed back instead).

## 9. Closure safeguards and refund exceptions

| Situation | Treatment |
|---|---|
| Unused disbursement entered wrongly | Cancel it (Admin, `scheme:close_cancel`, reason, audited); the chit returns to Active/Matured; close again |
| Partially used disbursement | Cannot be cancelled; keeps being used; no expiry (D14) |
| Refund request | Only if the scheme type's refund policy is on and the user has `scheme:refund`: refunds **available principal** only (bonus and offer forfeited), Day Book money out, reason, receipt |
| Early closure | principal only; no bonus, no offer |

The no-refund rule is a **setting on the scheme type** (off by default), not hard-coded, pending the compliance review.

## 10. Gifts and credibility

* **Gift Issue**: item, quantity, issue date, employee, remarks, status Issued / Cancelled (reason, audited). No gift
  inventory.
* **Credibility**: Good / Neutral / Poor on the chit, history of changes.

## 11. Reports (existing report kit: server sorting, filters, Excel, PDF, print, shop branding)

Collections · Active Schemes · Pending Instalments · Maturity (due / reached / not closed) · Closures · Disbursements ·
Unused Balances · Gift Register · Employee Performance (enrolments, collections by agent) · **Scheme Liability** (as of
a date, per chit: principal ₹/g, bonus earned, offer, used, refunded, available; weight valued at that day's rate).

Day Book gets the source **"Savings scheme"** (payments, reversals, refunds; `scheme:read`).
P&L: collections never appear; waivers appear as Sales discounts; bonus and offer used on bills are shown as
"Savings scheme benefits" (decision D12).

## 12. Dashboard

A **Savings Scheme** tab next to Summary / Orders (`scheme:read`), clickable cards opening the filtered list: active
chits · collections (today / period, ₹ and g) · pending dues · maturing in 30 days / matured not closed · unused
disbursements · accumulated money and weight held · pending gifts.

## 13. Proposed schema (one additive, reversible migration)

| Table | Main columns |
|---|---|
| `scheme_types` | name, group_code (unique), kind, months, min_due, max_due, bonus_type, bonus_value, bonus_late_days, adjustment_type, refund_allowed, status, audit |
| `scheme_type_adjustments` | scheme_type_id, purity_id, wastage_charge, wastage_charge_type, mc_charge, mc_charge_type |
| `scheme_chits` | chit_no (unique), scheme_type_id, customer_id, **terms copy** (kind, months, instalment, bonus, adjustment, refund), enrol_date, maturity_date, employee_id, collection_type, enrolment_type, credibility, status, closure_type, audit |
| `scheme_events` | chit_id, event_no, kind, event_date, idempotency_key (unique), request_hash, reason, details JSON, created_by/at (as `product_order_events`) |
| `scheme_payments` | chit_id, event_id, receipt_no (unique), entry_kind, payment_date, entered_on, amount, rate, grams, mode, reference, agent_id, counter_no, collection_type, remarks, status, cancel_event_id, replaced_by_id, source_ref |
| `scheme_gift_issues` | chit_id, item, quantity, issue_date, employee_id, remarks, status, cancel_event_id |
| `scheme_disbursements` | dis_no (unique), chit_id, customer_id, closure_type, basis, adjustment_type, closing_rate, principal ₹/g, bonus ₹/g, offer ₹, used ₹/g, refunded ₹, status, cancel fields, audit |
| `scheme_disbursement_uses` | disbursement_id, kind (use / reversal / refund), sale_id + sale_event_id or order_id + order_event_id, amount, grams, rate, offer/bonus/principal split, reversal_of_id, created_by/at |
| `sale_payments` | + `disbursement_id` (nullable FK) |
| `product_order_payments` | + `disbursement_id` (nullable FK) |
| `sale_items` | + `scheme_covered_grams` (nullable); discount type value "scheme" |

Numeric(14,2) money, Numeric(12,3) grams; check constraints on kinds, statuses and positive amounts; a unique index so
one payment event cannot post twice. **Numbering** (decision D11): Chit No = group code + 4-digit serial (owner);
receipts `CP2627-00001`, disbursements `CD2627-00001` (Silvix pattern of `S2627-…`, `O2627-…`), with the Zinger
reference kept on imported rows.

**Permissions**: `scheme:read`, `scheme:enrol`, `scheme:collect`, `scheme_gift:issue` (Admin and employees, ticked per
user); `scheme_type:manage`, `scheme:payment_edit`, `scheme:payment_cancel`, `scheme:backdate`, `scheme:import`,
`scheme:rate_override`, `scheme:close`, `scheme:close_cancel`, `scheme:refund`, `scheme_gift:cancel`, `report:scheme`
(Admin). Added to the catalog and seeded by the targeted permission seed.

**Lock order**: purchase → sale bill → product order → **chit → disbursement** → branch → dealer
(`common/locking.lock_row`, works on SQLite and PostgreSQL). Idempotency-Key on enrol, payment, payment edit/cancel,
closure, gift issue, refund and every bill/order that uses a chit.

## 14. Integration impact (files)

Backend: new `modules/schemes/` (models, schemas, service, payments, closure, uses, reports, router);
`sales/service.py` (Chit mode, scheme-benefit line discount), `sales/pricing.py` (pure `scheme_cover()` function),
`sales/edit.py`, `sales/cancel.py`, `orders/service.py`, `orders/billing.py`, `reports/daybook.py` (new source; Chit
excluded from Sales and Orders money), `reports/service.py` (P&L line), `customers/` (Savings tab on the customer page),
`coupons/` (no coupon with a waiver), `rbac` catalog, `print_settings`.
Frontend: `features/schemes/` (pages, api, `schemeRules.ts` mirroring the pure functions), Add Sale / Sale View / Sale
Print, order screens and receipt, Dashboard tab, `navConfig.tsx` (Savings Scheme after Sales).
Docs: `SAVINGS_SCHEME.md` (this design, final), DECISION_LOG, PROJECT_STATUS, BUSINESS_RULES, SALES_MODULE,
PRODUCT_ORDERS, DATABASE_AND_MIGRATIONS.

## 15. Tests

Backend, per rule: maturity and due dates (month ends), advance and missed dues, bonus eligibility (each condition and
the lateness rule), early closure, grams rounding, imported grams kept, payment edit/cancel with recalculation and Day
Book reversal, closure blocked edits, the four adjustment types on the worked bill (exact figures above), fixed-value /
Piece / order / repair bills, partial use, offer→bonus→principal split, bill edit and cancel reversals, order transfer,
order cancel and delivered-bill cancel returns, refund exception on/off, over-use and **two concurrent uses** of one
disbursement, idempotent replays, permissions, migration up → down → up and `alembic check`.
End-to-end reconciliation: a period with enrolments, payments, reversals, closures, sales and orders where Day Book
scheme money = Σ current + late payments − reversals − refunds; Σ Chit on bills = Σ uses to sales; Σ Chit advances =
Σ uses to orders; liability report = principal + bonus + offer − used + reversed − refunded; Sales revenue and Shop
Metal Stock unchanged by collections. Frontend: `schemeRules.ts` mirrors (dates, grams, the four types, the worked bill).

## 16. Decisions needed from the Product Owner

| # | Decision | Proposed |
|---|---|---|
| D1 | Meaning of the four Adjustment Types | The 2 × 2 grid of §6.2; please confirm with a Zinger example of a NO_WT_WA_MC bill |
| D2 | Purity table | Wastage and MC still charged on covered grams; 0 = fully waived |
| D3 | Purchase wastage % on covered grams | Still charged |
| D4 | GST on the covered metal | Paid by the customer (chit applied after GST) |
| D5 | Which lines are covered | Bill order; cashier can untick |
| D6 | Weight bonus | Flat grams, % of grams, or N instalments × average grams |
| D7 | Bonus lateness | "Flexible" by default; a per-type "within X days" option |
| D8 | Consumption order | Offer → bonus → principal |
| D9 | Offer at early closure | Not allowed |
| D10 | Changing the rate at payment | Admin only (`scheme:rate_override`) |
| D11 | Numbering | Chit = group code + 4 digits; receipts `CP2627-00001`; disbursements `CD2627-00001` |
| D12 | P&L | Bonus and offer used shown as "Savings scheme benefits"; waivers as Sales discounts |
| D13 | Late entries | Day Book on the entry date, marked "entered later" (already agreed) |
| D14 | Disbursement expiry | None |
| D15 | Waiver with other discounts / coupons | Not on the same bill |
| D16 | Chit on order and repair bills | Plain Chit payment only, no waiver |
