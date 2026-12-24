# Coupon Code (ERP-DEV-094)

Numbered ERP-DEV-093 until 2026-12-22, when Product Orders was released under that number.

Owner approval 2026-12-21: plan revision 4, decisions A to H; phases 1 to 8 (rules, module, schema, migration, settings,
generation, printing, cancelling and editing); then, after the owner's manual test of those, **phase 9** (coupons on new
sales bills), **phase 10** (the coupon named on the saved bill and the invoice), **phase 11** (permissions and audit),
**phase 12** (reports and search) and **phase 13** (full testing, on SQLite and PostgreSQL).
**Phase 14**: the owner's trial on the test copy passed (2026-12-22).

**Where it is (2026-12-22):** **released to production** with ERP-DEV-095 (owner's approval of the combined release;
release PR #45, `master` `53a7209`). Code: PR #35 → integration `a7b0121`, PR #41 → `master` `7ccbdc1`. The shop database
was upgraded through `a7e2c9f4b1d6` and `d4b8f1c6a3e9` after a verified backup ([PROJECT_STATUS](PROJECT_STATUS.md));
the nine coupon permissions were added by the seed's permission step and given to no role (Admin only, decision H).
Still to validate: printing on paper (dimensions, readability, cut lines); only screens and records were tested.

Code: `backend/app/modules/coupons/`, `frontend/src/features/coupons/`. Migrations `a7e2c9f4b1d6`, `d4b8f1c6a3e9` (phase 9), joined to Product Orders by the merge revision `b3f9d1e7c5a2`.
Tests: `test_coupons.py` (format, design, lots, permissions), `test_coupons_printing.py` (printing, cancelling, editing),
`test_coupons_redemption.py` (use on a bill), `test_coupons_reports.py` (finding, report, redemptions), `test_coupons_journey.py` (a lot from start to end, people working at once), `test_coupons_schema.py`, `test_coupons_migration.py`, `couponRules.test.ts`.

## 1. Rules

| # | Rule | Decided by |
|---|---|---|
| 1 | A coupon is a free promotional discount in ₹. It is not a sold voucher and has no weight / gram form | Owner |
| 2 | On a bill it comes off **before GST**: 5,000 − 500 = 4,500 taxable, GST 3 % = 135, customer pays 4,635. Never a payment, never in the Day Book or payment totals | Accountant, confirmed by the owner 2026-12-21 (coupons only: ERP-DEV-050 and ERP-DEV-080 stay open) |
| 3 | Cancelled coupons are kept as void records; nothing is deleted | Owner |
| 4 | Entered in Sales → Payments, shown in Sales → Totals above the taxable value and on the invoice | Owner |
| 5 | Usable only after a person confirms it was printed. A browser cannot prove that paper came out | Owner |
| 6 | Refused when its amount is equal to or above the bill's Subtotal (before GST and old silver) | Owner |
| 7 | One coupon per bill, never with another discount or Final Amount | Owner |
| 8 | Refused when old silver is worth more than the bill after the coupon | Owner |
| 9 | Any retail customer holding it. Not dealers, not B2B bills | Owner (C) |
| 10 | A complete bill cancellation restores it if still in date; use and reversal stay on record | Owner |
| 11 | A partial return does not restore it; the refund uses the discounted value; no claw-back below the minimum bill | Owner (E) |
| 12 | Today **and** the bill date must be in the validity period | Owner (D) |
| 13 | Never on a Product Order bill, which takes no discounts | Owner 2026-12-22 |

**Existing Sales behaviour must not change.** Only the Sales files of decisions A and B are touched (§5).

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
| `coupon_history:read` | Who did what to a coupon, its bills and customers, and refused attempts |
| `coupon_settings:manage` | Change the code format |
| `coupon:redeem` | Use a coupon on a new sales bill (also needs `sale:create`) |

The printed design needs the existing `print_settings:manage`. Every address checks its permission on the server; a test fails
if a new address is added without one. Employees get these one by one in the user access screen.

## 3. Tables (additive, no existing table changes)

`coupon_format_versions`, `coupon_lots`, `coupon_lot_terms`, `coupons`, `coupon_print_requests`, `coupon_print_items`.
`coupon_redemptions` (migration 2): one row per use, with the coupon, bill, amount, Subtotal, customer, employee, who and
when; a cancellation fills in its reversal once.

- Counts and the states Expired / Valid are always worked out from the coupons, never stored.
- Enforced by the database (triggers and checks): no row of these tables can be deleted; format versions and terms never
  change; a coupon's lot, serial and code never change; its terms change only while unprinted; a cancelled coupon never
  changes; a print answer is recorded once; one open print request per coupon; every code is unique for ever; one open
  use per coupon and per bill; a use never changes except for its one reversal.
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
Audit: every action writes `audit_logs` with the user and time; full codes are never written there (lot number and coupon
number instead). **Refused codes** are recorded as `coupon.refused`, from Apply and from Save: an unknown code with only its
last two characters, a coupon that cannot be used (used, cancelled, expired, not printed, outside its dates) with the reason,
also shown in its History. A refusal because of the bill (amount, B2B, dealer, other discount, old silver) says nothing
about the code and is not recorded. Attempts are not limited: guessing is impractical, at least a million combinations for
each code issued.

## 5. Use on a sales bill (phases 9 and 10)

- **Entry**: Add Sale → Payments, the Coupon Code line. Apply asks `POST /api/coupons/check`; nothing is reserved. Totals
  shows "Less: Coupon". Typed payment amounts are never changed. Save waits while the coupon no longer fits the bill.
- **Save**: `POST /api/coupons/bills` with the code and the ordinary body of `POST /api/sales`. In one transaction: lock the
  coupon's lot, check everything again, share the amount over the items by Sale Value (`pricing.allocate`), let Sales save
  the bill with those shares as line discounts, then record the use. Any failure saves nothing. The same
  `Idempotency-Key` returns the same bill. A bill without a coupon still goes to `POST /api/sales`.
- **Two people at once**: the second waits for the lot lock, then is told which bill used the coupon. A unique index of the
  database refuses a second use even if the program missed it.
- **Complete cancellation** of the bill records the reversal in the same save. The coupon is Valid again if still in date;
  otherwise it stays Expired. A **partial return** keeps the coupon used and refunds the discounted value
  (the 2,000 item of the example: bill 2,781, refund 1,854).
- **Edit Bill**: the coupon's shares stay. An item added to such a bill cannot have its own discount.
- A used coupon cannot be cancelled or reprinted.

The Sales changes (decision A), all without effect on other bills:

| File | Change |
|---|---|
| `sales/service.py` `create`, `_create` | optional `before_commit` step, run just before the one commit; not given by `POST /api/sales` |
| `sales/cancel.py` | calls `coupons/hooks.release` before its commit |
| `sales/edit.py` `additions` | refuses a discounted added item on a bill with a coupon |
| `AddSalePage.tsx` | the coupon line, "Less: Coupon", and saving through the coupon address when a coupon is applied |

Bills whose discount mode is not "line" never read a coupon table; an ordinary line-discount bill costs one small read on
cancellation, and on adding a discounted item.

Names (decision B, display only): "Less: Coupon SLV-…" replaces "Line discounts" on the new and the saved bill
(`AddSalePage.tsx`, `SaleViewPage.tsx`) and "Less: Discount" on the invoice (`SalePrintPage.tsx`, `InvoiceDocument.tsx`). The
code comes from `GET /api/coupons/by-bill/{sale_id}`, for whoever may see the bill, asked only for bills with line discounts.
After a cancellation the coupon may work again, so only holders of `coupon:print` still see its whole code. If the code
cannot be loaded, the invoice says "Discount" and the page warns (not printed). The item table and Edit Bill still say
"line discount" for each share, as agreed. Reports count the coupon with the other discounts; the Day Book shows only the
money received.

## 6. Reports and search (phase 12, read only)

`reports.py`, `CouponReportPages.tsx`; three pages with the table, Excel, PDF and print of the Reports pages. The
existing reports are unchanged. Menus (owner 2026-12-24): **Reports → Coupons → Coupon Report**; **Settings → Coupons →
Coupon Code** and **Coupon Redemptions**; **Find Coupon** is a popup on those two screens. The paths and permissions are
unchanged; the old `/utility/coupons/find` link opens the popup (`?find=1`) on Coupon Code, or on Coupon Redemptions for
a user with `coupon_history:read` only. The Utility menu is removed.

| Page | Address | Permission | Shows |
|---|---|---|---|
| Find Coupon | `GET /coupons/find` | any lot permission or `coupon_history:read` | The coupon with a typed code, or a lot's coupons; one coupon also with its whole history |
| Coupon Report | `GET /coupons/report` | any lot permission | Per lot, or per day of generation |
| Coupon Redemptions | `GET /coupons/redemptions` | `coupon_history:read` | Every use by the day it was used: bill, customer, who sold, who entered, any reversal |

- **Find** needs the whole code (dashes, spaces and capitals do not matter) or the exact lot number. Part of a code finds
  nothing: it would let someone who may not see codes work them out. Without `coupon_history:read` the bill, customer and
  employee are not sent at all.
- **Report**: the coupons of the lots **generated in the period, as they stand today**. A coupon has one status, so Unprinted +
  Print Not Confirmed + Printed Not Used + Redeemed + Expired + Cancelled = Generated. Expired and Cancelled include coupons
  that were never printed; Printed in All counts every confirmed print. Discount Given leaves out reversed uses.
- Periods follow the Reports pages: at most 366 days, not after today. Totals cover every matching row, not only the page.
