# Savings Scheme (owner-approved 2026-12-23)

The module doc: what is built and the rules the code enforces. The approved design and its worked examples are in
[SAVINGS_SCHEME_DESIGN.md](SAVINGS_SCHEME_DESIGN.md) (R1) and [SAVINGS_SCHEME_DESIGN_R2.md](SAVINGS_SCHEME_DESIGN_R2.md)
(R2, with the final decision table P1–P12). Code: `backend/app/modules/schemes/`, `frontend/src/features/schemes/`.
Built in four batches on `feature/savings-scheme`; **released to production on 2026-12-24** (PR #50 → integration `9745e67`;
release PR #53 → `master` `95316f5`; shop database migrated to `b8e4d1f6a3c7` the same day).

## 1. Concepts

| Term | Meaning |
|---|---|
| Scheme Type | Template: Money or Weight, months, instalment range, bonus, lateness rule, Adjustment Type, purity table, purchase-wastage option, refund policy, status |
| Chit | One customer's enrolment. **Chit ID = Group Code + 4 digits** (9,999 per group). Every financial term is **copied** at enrolment and never changes |
| Receipt | One payment, `M2627CPY####`; several whole instalments per receipt. Weight: grams = round3(₹ ÷ the day's 99.9 rate), half-up, once per receipt (P5) |
| Disbursement | The closure of a chit, `M2627DISB####` (Dis. ID). Keeps what is left in three parts used in order **offer → bonus → principal**, plus the cost basis of the principal |
| Chit (mode) | The non-cash payment mode of a scheme on a bill or an order advance, linked to the Dis. ID |

Collections are **money held for the customer** (a liability), never revenue; saved grams are an entitlement, never
Shop Metal Stock; nothing of the scheme enters the general Customer Ledger.

## 2. Adjustment Types (P1, P2, P3, P12)

| Type | Scheme | On a bill |
|---|---|---|
| INR | Money | Plain payment of ₹ |
| WEIGHT | Weight | Plain payment: grams × the bill's rate |
| NO_WA_MC | Money | Wastage and MC waived on the covered metal, **before GST**; then the payment |
| NO_WT_WA_MC | Weight | The same, the covered metal limited to the grams held |

Coverage is in fine grams (net × purity ÷ 100). The purity table may still charge % or ₹/g on covered metal. Purchase
wastage is configurable per type and waived on the covered portion only. The waiver is a **line discount**
(`discount_type = "scheme"`), so it is a Sales discount once and never a scheme cost.

## 3. Payments, corrections, Day Book

* Entry kinds: **current** (Day Book on the payment date), **late** (received earlier, Day Book on the entry date,
  marked), **imported** (old-system history, never in the Day Book). Backdating and import need their permissions.
* Corrections are **versions** (`scheme_payment_versions`); a void cancels a receipt entered by mistake (no refund).
  Refused once the chit is closed.
* Day Book source "Savings scheme": collections, refunds. Closure, disbursement, Chit on a bill, transfer to an order
  and their reversals are **not money** and never appear.

## 4. Closure (Batch B)

* Type is found, not chosen: **Maturity** when every instalment is paid and the maturity date is reached; else Early.
* Bonus only at a maturity closure that met the lateness rule. Offer (₹, reason, `scheme:offer`) only at maturity.
* **Early closure (P4)**: the original money principal as ₹ purchase credit; no bonus, offer or waiver; a Weight chit
  does not keep its grams.
* Weight at maturity: basis WEIGHT (grams) or INR at the customer's request (valued at the closing rate).
* Closure cancel only while unused (`scheme:close_cancel`); the Dis. ID is never reused.
* **Refund** (exception, the type must allow it, `scheme:refund`): unused principal only; a Weight refund pays the
  **cost basis** (P10); bonus and offer left are forfeited. Day Book money out.
* **Matured but unclosed (P11)**: closure is manual; the liability report shows principal + earned bonus.

## 5. Use on a sales bill (Batch C)

* Customer bills only; the chit's customer must be the bill's. **Repair bills and repair orders never** (P9),
  frontend and backend.
* Quote = the real Sales save run without saving (`sales.service._create(quote=True)`), so the preview equals the save;
  no second pricing engine. The save repeats `expected_amount` / `expected_waiver` and is refused if they changed.
* Partial Weight use: grams used = round3(₹ ÷ R); the rounding difference (bound R × 0.0005 + 0.005) is **stored**
  on the use with the grams, waiver, covered grams and per-line working (P6).
* A waiver bill refuses Bill % / Final Amount discounts, a manual discount on a covered line and a coupon (coupon rule
  7); manual line discounts on other lines are allowed (P8).
* **Edit** (owner-approved 2026-12-23, A1 and B1): the existing Sale Edit; no cancel and rebill. When the goods or
  discount change, in one transaction: the use is returned exactly (stored ₹, grams, offer / bonus / principal, cost,
  rounding, waiver), then reapplied to the edited bill. Kept lines keep their saved prices; added lines follow the
  Sale Edit rules (the edit's Silver Rate). Grams are converted at the **original bill's rate** (A1). **Settlement priority**
  (owner-confirmed 2026-12-23): money already paid stays on the bill first, up to what is left to pay; the scheme
  pays only the rest, at most its **original amount** and the balance (B1). So a lower bill returns the scheme to the
  disbursement first and refunds (or credits) money only above the new bill; a higher bill never raises the scheme
  (the rest is due). Example: ₹4,904.14 paid ₹3,000 scheme + ₹1,904.14 cash, edited to ₹1,763.88: scheme ₹0 (₹3,000
  back), cash kept ₹1,763.88, refund ₹140.26. The waiver is worked out again under the chit's own terms (purity
  table, purchase-wastage choice): the lines covered before (from their stored figures; a line the cashier left
  uncovered stays uncovered) and added calculated lines with no discount of their own, within the grams the scheme
  amount pays for; with money kept first, that can lower the waiver (the largest cover still paid for is used).
  The scheme part is never refunded as money or turned into Customer Balance. Bill No kept; the edit event and the
  audit carry the scheme before and after; the reversal and the new use are dated the edit day. A details-only edit
  leaves the use as it is. A Product Order bill (its scheme is a transfer on the order) may not bring its advance
  below the transfer. **Cancel** returns the stored grams, ₹, waiver, rounding and parts exactly.

## 6. Product Orders (Batch C)

* **Transfer from Scheme**: New orders of the same customer only; mode Chit; reduces the disbursement in the same
  transaction. Shown apart from money advances ("of which savings scheme"). **Return** per transfer while open.
* Order cancellation refunds the money part only; the scheme part returns to its disbursement.
* Delivery: the scheme part is applied first; a transfer larger than the delivery bill must be returned first.
  Delivery-bill cancellation returns the transfer. The Chit is not used directly on an order's delivery bill.

## 7. Reports, statement, dashboard, P&L (Batch D)

Reports → **Savings Scheme** (`report:scheme`), on the shared report kit (presets, server sorting and paging,
Excel page / all, PDF, branded print): Scheme Collections · Active Schemes · Pending Instalments · Maturity Due ·
Scheme Closures · Disbursement Register · Unused Disbursements · Gift Register · Employee Performance ·
**Scheme Liability** (as of a date, rebuilt from history: the payment version known by that day, voids made by
then, closures and their cancellations, entries dated by then; grams valued at that day's 99.9 rate).
Liability = principal + earned bonus + offer − used + returned − refunded. Endpoints `GET /reports/scheme/*`.

* **Customer Details → Savings Scheme** (`scheme:read`): the customer's chits and one statement (money really
  received / paid out apart from what each chit is owed in ₹ and grams). `GET /schemes/customers/{id}/statement`.
* **Dashboard → Savings Scheme** (`scheme:read`): ten cards (active, today's and period collections, pending dues,
  maturing in 30 days, matured not closed, unused disbursements, money held, weight held, pending gifts), each
  opening its report (or the chit list without `report:scheme`). `GET /schemes/dashboard`.
* **Profit & Loss (P7)**: three scheme lines kept apart and taken from the net profit (and from each month of the
  trend): benefits (bonus + offer at closure, less cancelled closures and forfeits), Weight rate difference at use
  (value of the principal grams used at the use's rate − ₹ collected; a gain is negative), stored rounding.
  Product cost stays in gross profit as for any bill. A transfer to an order is a use: its rate difference is
  recognised at the transfer.

* **Gifts** (GST Phase 1B): one gift register for schemes and sale bills. A gift is a gift item (Settings → GST → Gift items), a
  tagged silver piece from stock, or free text as before. A tagged piece leaves the stock as Gifted and its Purchase Value is
  the P&L line Gifts given; a cancelled gift returns it.

## 8. Permissions (none given to the Employee role automatically)

`scheme:read`, `scheme_type:manage`, `scheme:enrol`, `scheme:update`, `scheme:due_update`, `scheme:cancel`,
`scheme:collect`, `scheme:backdate`, `scheme:import`, `scheme:rate_override`, `scheme:payment_edit`,
`scheme:payment_cancel`, `scheme_gift:issue`, `scheme_gift:cancel`, `scheme:close`, `scheme:offer`,
`scheme:close_cancel`, `scheme:refund`, `report:scheme`. Using a disbursement needs `sale:create` (bill) or
`order:update` (transfer); seeing a customer's open disbursements needs any of `scheme:read`, `sale:create`,
`order:update`. Every check is on the server.

## 9. Schema

Migrations (additive, reversible; applied to the shop database on 2026-12-24; chain `c4e7a1d9b2f6` → `e5a2c8f1d7b3` (WhatsApp) → `e5b9c2d7f1a4`
→ `f7d3a8c5e2b9` → `b8e4d1f6a3c7`, re-parented after WhatsApp on 2026-12-23): `e5b9c2d7f1a4` (Batch A), `f7d3a8c5e2b9` (Batch B),
`b8e4d1f6a3c7` (Batch C: `sales.scheme_paid`, `product_order_payments.disbursement_entry_id`, rounding / waiver /
covered grams / details on entries; downgrade refused once a scheme was used). Batch D adds no migration
(`report:scheme` is added by the permission seed). Lock order: purchase → sale bill → product order → chit →
disbursement → branch → party.

## 10. Known limitations

* Grams are valued in ₹ only on a day with a 99.9 rate entered (liability as of a date, transfers, Weight bills,
  dashboard weight value); without one the grams are shown and the ₹ value is blank.
* The passbook prints the current version of a corrected receipt (the receipt reprint shows "Corrected, version n").
* **Show Silver Rate on Savings Scheme Prints** (Bill Print Configuration, owner 2026-12-24; on by default,
  independent of the invoice setting): off, the receipt and passbook lose the Rate column and the disbursement its
  Closing rate row; grams and amounts stay. The print responses carry `show_rate`; saved rates and staff screens are
  unaffected.
* Excel exports carry the rows, without a totals row (as every report export); totals are on screen, PDF and print.

## 11. Acceptance scenarios (scratch dataset, 2026-12-23)

Built through the API only (no direct inserts): 6 scheme types (MS11 INR, MW06 / MP06 NO_WA_MC with purchase wastage
charged / waived, WS11 WEIGHT, WW06 / WN06 NO_WT_WA_MC waived / charged), 14 chits. Open each from Savings Scheme → Chits.

| Customer | Scenario | What to check |
|---|---|---|
| Lakshmi | Imported history, maturity + bonus + offer ₹500, partial INR use ₹3,000 on a bill | Unused ₹21,500; no imported receipt in the Day Book |
| Ravi | Pending dues, 2-instalment receipt, corrected receipt (v2), voided receipt, gift cancelled, credibility poor | Pending Instalments; receipt reprints show "Corrected" / "VOID" |
| Sita | NO_WA_MC with the purity table (80 %: 2 % + ₹5); bill cancelled and rebilled | Disbursement back exactly after the cancel |
| Anil / Kiran / Padma | Purchase wastage waived (MP06, WW06: waiver 350.50) vs charged (WN06: 320.40) on the same ring | Bill line discount "scheme" |
| Priya | WEIGHT, partial use 23.440 g, rounding 0.04 stored | Statement and liability: 101.187 g owed |
| Kiran | Details-only edit (the scheme use stays as it is) | Bill edit |
| Suresh | Weight → Product Order transfer ₹3,000, delivery; a second order's transfer returned by cancellation | Rate difference once, at the transfer |
| Meena | Early closure: ₹4,500 credit, no bonus; Repair order transfer / bill refused | P4, P9 |
| Gopal / Hari | Refunds: money (bonus ₹3,000 + offer ₹300 forfeited); weight at cost basis ₹11,000 (bonus 6.924 g forfeited) | Voucher shows the refund; Day Book money out |
| Latha | Closure cancelled, closed again (new Dis. ID) | Closures report: 1 cancelled |
| Vani / Ramesh | Maturing in 10 days with a due open; matured but not closed (earned bonus in the liability) | Maturity Due; Liability "matured" |

Sale Edit of scheme bills (owner 2026-12-23) was run on a copy of this dataset: Lakshmi (INR, ₹4,904.14 = scheme
₹3,000 + cash ₹1,904.14; anklet taken off, bill ₹1,763.88: scheme ₹0, all ₹3,000 back as offer ₹500 + bonus ₹2,000 +
principal ₹500, cash kept ₹1,763.88, refund ₹140.26), Priya (WEIGHT;
ring taken off: 11.720 g at ₹150.50; ring added at ₹152.00: scheme not raised, the rest due), Kiran (ring added with 0
discount: partial waiver ₹9.59 within the unchanged 9.527 g), Padma (piece replaced: same figures; then cancelled:
disbursement back to its opening balance). Every disbursement reconciled; Day Book moved only by the money refund;
liability up by exactly what was returned; P&L scheme lines equal the open uses.

## 12. Out of scope

SMS / WhatsApp, reminders, scheduler, mobile payments, interest, metal-rate range, diamonds, Zone, QR, passbook
continuation, the Zinger data import (separate approval), GST filing and the statutory treatment of scheme
receipts and refunds (accountant).
