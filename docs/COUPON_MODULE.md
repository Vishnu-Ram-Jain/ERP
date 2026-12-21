# Coupon Code (ERP-DEV-093)

Owner approval 2026-12-21: plan revision 4, decisions A to H, and **implementation of phases 1 to 8 only** (rules, module,
schema, migration, settings, generation, printing, cancelling and editing). Phase 9 onwards (coupons on sales bills,
invoice, reports) needs a separate owner approval. In phases 1 to 8 **no Sales file is touched**.

Code: `backend/app/modules/coupons/`, `frontend/src/features/coupons/`. Migration `a7e2c9f4b1d6`.
Tests: `test_coupons.py` (format, design, lots, permissions), `test_coupons_printing.py` (printing, cancelling, editing), `test_coupons_schema.py`,
`test_coupons_migration.py`, `couponRules.test.ts`.

## 1. Rules

| # | Rule | Decided by |
|---|---|---|
| 1 | A coupon is a free promotional discount in ₹. It is not a sold voucher and has no weight / gram form | Owner |
| 2 | On a bill it comes off **before GST**: 5,000 − 500 = 4,500 taxable, GST 3 % = 135, customer pays 4,635. Never a payment, never in the Day Book or payment totals | Accountant, confirmed by the owner 2026-12-21 (coupons only: ERP-DEV-050 and ERP-DEV-080 stay open) |
| 3 | Cancelled coupons are kept as void records; nothing is deleted | Owner |
| 4 | Entered in Sales → Payments, shown in Sales → Totals above the taxable value and on the invoice (phase 9–10) | Owner |
| 5 | Usable only after a person confirms it was printed. A browser cannot prove that paper came out | Owner |
| 6 | Refused when its amount is equal to or above the bill's Subtotal (before GST and old silver) | Owner |
| 7 | One coupon per bill, never with another discount or Final Amount | Owner |
| 8 | Refused when old silver is worth more than the bill after the coupon | Owner |
| 9 | Any retail customer holding it. Not dealers, not B2B bills | Owner (C) |
| 10 | A complete bill cancellation restores it if still in date; use and reversal stay on record | Owner |
| 11 | A partial return does not restore it; the refund uses the discounted value; no claw-back below the minimum bill | Owner (E) |
| 12 | Today **and** the bill date must be in the validity period | Owner (D) |

Rules 4 and 6 to 12 take effect in phase 9. **Existing Sales behaviour must not change**; the only Sales changes agreed for
later phases are listed file by file in the plan (decisions A and B).

### Accepted defaults (decision F)

Start = creation date or later; expiry must be chosen, valid to the end of that day (business timezone) · fixed ₹ amount
only · minimum bill optional · A4, 8 coupons (2 × 4) · code `SLV` + 8 random characters in groups of 4, without 0 O 1 I L ·
cancelling a printed coupon has its own permission and needs a reason · 1–1,000 coupons in a lot, 1–200 in one print · no
limit per customer.

## 2. Permissions (Admin only at release, decision H)

| Code | Allows |
|---|---|
| `coupon:read` | Lots, counts and coupons; codes partly hidden |
| `coupon:generate` | Create a lot |
| `coupon:print` | Print, reprint, say what came out; see full codes |
| `coupon:edit` | Change the terms of unprinted coupons, and the office note |
| `coupon:cancel` | Cancel the remaining unprinted coupons |
| `coupon:cancel_printed` | Cancel one printed coupon |
| `coupon_history:read` | Who did what to a coupon (later: bills and customers) |
| `coupon_settings:manage` | Change the code format |
| `coupon:redeem` | Phase 9, not created yet |

The printed design needs the existing `print_settings:manage`.

## 3. Tables (migration 1; additive, no existing table changes)

`coupon_format_versions`, `coupon_lots`, `coupon_lot_terms`, `coupons`, `coupon_print_requests`, `coupon_print_items`.
`coupon_redemptions` comes with migration 2 in phase 9.

- Counts and the states Expired / Valid are always worked out from the coupons, never stored.
- Enforced by the database (triggers and checks): no row of these tables can be deleted; format versions and terms never
  change; a coupon's lot, serial and code never change; its terms change only while unprinted; a cancelled coupon never
  changes; a print answer is recorded once; one open print request per coupon; every code is unique for ever.
- The printed design is a `coupon` row of the existing `print_settings` table, read and saved by the coupon module.
  The shop name and logo come from the Bill Print Configuration.

## 4. Workflow

1. **Generate**: all coupons of a lot and their codes are saved together or not at all. The same `Idempotency-Key`
   returns the same lot. Codes come from a secure random source. A format is refused when it leaves fewer than one
   million combinations for each code issued.
2. **Print** N of the remaining: the next N coupons are reserved for one print request and shown in a new tab. Print
   records the handover once, then opens the browser's print dialog. Nothing counts as printed yet.
3. **What came out of the printer?** All, some (mark the failed ones) or none. Printed ones become valid; the others go
   back to Remaining with the same code. Until someone answers, those coupons cannot be used, cancelled or printed again.
   A request whose dialog never opened can only be answered "none".
4. **Reprint**: same code, reason required. It does not change the counts.
5. **Cancel remaining**: every unprinted coupon of the lot becomes void. Refused while a print has no answer; a request
   whose dialog never opened is closed first, in the same save.
6. **Cancel a printed coupon**: one at a time, with a reason.
7. **Edit terms**: adds a new terms version for the unprinted coupons only. Printed coupons keep theirs, because their
   paper cannot change. Refused while a print has no answer. The quantity and the codes never change.

Lock order: branch (new lot number) or lot, then coupons. Print, edit and cancel all lock the lot first.
Audit: every action writes `audit_logs`; full codes are never written there.
