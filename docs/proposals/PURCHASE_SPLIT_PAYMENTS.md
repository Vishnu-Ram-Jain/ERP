# Proposal: Split payments for Cash and Carry purchases (Change 2)

**Status:** **Implemented** on `feature/friend-development` (2026-12-08, not merged), after the product owner approved this
design and the open decisions: an optional Reference per payment (≤ 60 characters); the Payment Mode a client sends for Cash
and Carry is ignored (derived from the payments); a valid recorded single mode is pre-filled on amendment, a recorded
"Credit" or blank must be re-entered; "Credit" stays offered for Credit purchases only. The current behaviour is described in
[PURCHASE_MODULE.md](../PURCHASE_MODULE.md) (Split payments) and [DECISION_LOG.md](../DECISION_LOG.md); this file is kept as
the design record. Written 2026-12-08 against `feature/friend-development` (Alembic head then `c7e2f4a9b1d5`; now
`d4b8e2f6a1c3`).

## 1. What the shop asked for

A Cash and Carry bill can be paid with more than one mode. Example: Net Payable 15,000.00 = 5,000.00 Cash + 10,000.00 UPI.
The purchase form replaces the single Payment Mode dropdown (for Cash and Carry only) with a Payments section. The user picks a
mode, enters its amount, and keeps adding modes until the payments add up to Net Payable.

### Agreed business rules (owner-reviewed functional proposal)

| # | Rule |
|---|---|
| B1 | Split payments apply **only to Cash and Carry**. Credit purchases keep today's behaviour (optional single Payment Mode). |
| B2 | Cash and Carry payment modes: **Cash, Bank Transfer, UPI, Cheque**. "Credit" is not a payment method and cannot be chosen. |
| B3 | Each mode at most **once** per purchase. |
| B4 | To post or amend, every payment amount must be **> 0**, and the payments must add up **exactly** to Net Payable (after TDS). Under- and over-payment are refused. |
| B5 | A draft may be saved incomplete (no rows, amounts that do not add up, a 0 amount). |
| B6 | Net Payable 0 (a Cash and Carry purchase settled only in metal, or with TDS equal to the settlement) needs **no** payment rows. |
| B7 | Amendments are validated the same way, and payment changes are written to the existing amendment history with the reason. |
| B8 | No change to dealer ledger accounting: Cash and Carry still posts no ledger entry. |

### Investigation: can Net Payable be negative?

**Not on a posted or amended purchase under current rules.** Net Payable is the monetary settlement minus TDS
(`pay_amount = total_with_tax − tds_amount`). Two existing posting rules, also re-checked on every amendment, stop it going
below zero:
- `posted_state_problems`: "The monetary settlement cannot be negative" refuses a negative Total Cost + Tax + TCS + Round
  Off. A large negative Round Off is caught here.
- `tds_problems`: TDS more than the monetary settlement is refused, and any TDS without a monetary settlement is refused.

Historical purchases (`calc_version` NULL) are refused with "Pay Amount cannot be negative" when amended.

**Only a draft** can hold a negative Net Payable, because drafts may be incomplete. Payments are not validated on drafts, and
such a draft cannot be posted anyway. The design still refuses posting defensively if Net Payable < 0.

**The owner's database cannot be checked from here.** Rows posted before these checks existed could in theory hold a
negative `pay_amount`. Query §9 counts them. If it finds any Cash and Carry rows with a negative Net Payable, owner guidance
is needed on how to treat them. Until then such a purchase cannot be amended (R6 already refuses it), so no payment rows could
be added to it.

## 2. Worked example

Bill Value With Tax, Cash and Carry. Total Cost 14,563.11 + Tax 436.89 = Monetary Settlement 15,000.00; TDS 0. So
**Net Payable 15,000.00**.

| Step | Payments entered | Total Paid | Shown | Save & Post |
|---|---|---|---|---|
| 1 | — | 0.00 | Remaining 15,000.00 | Refused: "Payments total 0.00 but Net Payable is 15,000.00: 15,000.00 still to be paid" |
| 2 | Cash (amount defaults to 15,000.00), edited to 5,000.00 | 5,000.00 | Remaining 10,000.00 | Refused (10,000.00 still to be paid) |
| 3 | + UPI (defaults to the remaining 10,000.00) | 15,000.00 | Remaining 0.00 ✓ | **Posts** |
| 3b | UPI typed as 11,000.00 instead | 16,000.00 | **Overpaid 1,000.00** (red) | Refused: "…: 1,000.00 overpaid" |
| 4 | After posting, an amendment adds 1,500.00 TDS. Net Payable becomes 13,500.00 | 15,000.00 (unchanged; never overwritten) | Overpaid 1,500.00 | Save Amendment refused until the payments are corrected, e.g. UPI 8,500.00 |

## 3. Database: `purchase_payments` (new table)

| Column | Type | Rules |
|---|---|---|
| `id` | INTEGER PK | Stable row id, never reused |
| `purchase_id` | INTEGER NOT NULL, FK → `purchases.id` | Indexed. No cascade delete: purchases are never hard-deleted |
| `line_no` | INTEGER NOT NULL | Display order (1, 2, …), assigned on insert, never renumbered |
| `mode` | VARCHAR(30) NOT NULL | One of Cash / Bank Transfer / UPI / Cheque (checked by the application, not a DB CHECK, so the list can change without a migration) |
| `amount` | NUMERIC(14,2) NOT NULL DEFAULT 0 | Same precision as every money column. CHECK `amount >= 0`. "> 0" is a posting rule (B4), so drafts can hold 0 |
| `created_at`, `updated_at` | timestamps (`TimestampMixin`) | |
| `created_by`, `updated_by` | INTEGER NULL (`AuditMixin`) | |
| `is_deleted`, `deleted_at` | soft delete (`SoftDeleteMixin`) | Rows are never hard-deleted |

**Indexes and constraints:**
- `ix_purchase_payments_purchase_id` on (`purchase_id`).
- `ux_purchase_payments_active_mode`: a partial unique index on (`purchase_id`, `mode`) WHERE `is_deleted = 0`. It is the
  database safety net for B3, works on SQLite and PostgreSQL (`sqlite_where` / `postgresql_where`), and lets a removed mode be
  added again later.
- `ck_purchase_payments_amount_not_negative`: CHECK (`amount >= 0`).

**Decimal precision:** amounts are `Decimal`, 2 dp, ROUND_HALF_UP, rounded where entered (`app/common/money.money`,
`frontend/src/core/money.ts`), like every other money input. Totals are sums of the stored 2-dp amounts, so "equals Net
Payable" is an exact Decimal comparison with no tolerance.

**ORM:** a `PurchasePayment` model in `purchases/models.py`. `Purchase.payments` uses the relationship style of `items`
(cascade "save-update, merge", no delete-orphan, ordered by `line_no`) and an `active_payments` property.

## 4. Row identity and amendment behaviour

**Rows are identified by their mode** within a purchase, because each mode appears at most once. On every save (draft, amend)
the server reconciles the sent list against the stored active rows:

| Sent vs stored | Effect |
|---|---|
| Mode stored and sent, amount differs | Update `amount` in place (same id) |
| Mode sent, not stored | Insert a new row (next `line_no`) |
| Mode stored, not sent | Soft-delete the row |
| Same mode twice in the request | 422 "UPI is listed twice: each payment mode can be used once" |

This mirrors the "never delete and recreate" rule for lines. Keying by mode also makes a swap (Cash 5,000 / UPI 10,000 →
Cash 10,000 / UPI 5,000) a pair of in-place updates, so it can never trip the unique index mid-update. Changing a row's mode in
the form is saved as "remove the old mode, add the new one" and logged that way. The response returns each row's `id` for
display and history.

## 5. API contract

### Request: create, update (draft) and amend

New optional field on `PurchaseBase` (`schemas.py`):

```json
"payments": [
  {"mode": "Cash", "amount": "5000.00"},
  {"mode": "UPI",  "amount": "10000.00"}
]
```

- `payments` omitted (`null`): stored payments are **kept unchanged**. This keeps older clients and the QA scripts in
  `backend/qa/` working, since they resubmit `payment_mode` and know nothing about payments.
- `payments: []`: removes every payment (for example a Cash and Carry draft switched to Credit).
- **On every save:**
  - Mode must be one of the four. An unknown mode or "Credit" gives a field-specific 422.
  - Amount must be ≥ 0 and is rounded to the paisa.
  - No duplicate modes.
  - Payments on a **Credit** purchase are refused with 422 "Payments can be recorded only for Cash and Carry purchases". They
    are never silently dropped.

### Response: `PurchaseDetail` (additive fields only)

```json
"payments": [
  {"id": 11, "line_no": 1, "mode": "Cash", "amount": "5000.00"},
  {"id": 12, "line_no": 2, "mode": "UPI",  "amount": "10000.00"}
],
"payments_total": "15000.00",
"payment_balance": "0.00",
"payment_status": "complete",
"recorded_payment_mode": null
```

- **`payment_balance`** = Net Payable − Total Paid. Positive means still to pay; negative means overpaid.
- **`payment_status`** is one of:
  - `not_applicable` (Credit);
  - `not_required` (Cash and Carry with Net Payable 0 and no rows);
  - `incomplete` (underpaid);
  - `overpaid`;
  - `complete`.
- **`recorded_payment_mode`** carries a historical single Payment Mode that has no payment rows (see §7). It is display
  only.

### `payment_mode` column compatibility

- **Kept as is.** No column change.
- **Credit purchases:** they keep writing and reading it exactly as today (B1).
- **Cash and Carry purchases saved after this change:**
  - the server **derives** it from the payment rows: the single mode (e.g. "UPI"), "Split" for two or more, or "" for none;
  - a value sent by the client is ignored for Cash and Carry (documented in the schema). The list page, exports, QA scripts
    and any future report that reads `payment_mode` still get a meaningful value;
  - "Split" fits the existing 30 characters.
- **Alternative for the owner to choose:** refuse a sent `payment_mode` that disagrees with the rows, instead of ignoring it.
  The recommendation is to ignore it: the form stops sending it for Cash and Carry, and refusing would break the QA scripts
  that resubmit a detail.

### Other endpoints

- **List** (`GET /api/purchases`): the list row has no payment field today. The proposal adds an optional `payment_mode`
  column (the derived summary) to the Purchase List, hidden by default and exportable. It needs no join, because the summary
  is stored.
- **History:** payment changes appear in the existing history endpoint and the History drawer (§8).

## 6. Validation and where it lives

| Check | When | Where (backend, authoritative) | Frontend mirror |
|---|---|---|---|
| Mode in the list, no duplicates, amount ≥ 0, only on Cash and Carry | Every save | `lifecycle.reconcile_payments` (called next to `reconcile`) | `purchaseRules.paymentRowProblems` |
| Every amount > 0; Σ amounts = Net Payable; Net Payable 0 → no rows; Net Payable < 0 → refused | Post and every amendment (R6) | `lifecycle.payment_problems`, added to `posted_state_problems` in place of today's `payment_mode_problems` for Cash and Carry | `purchaseRules.paymentProblems` (+ `paymentBalance`) |
| Credit purchase | — | Unchanged: Payment Mode optional | Unchanged |

The rules run on the in-memory state after the figures are recomputed (`_recompute`), so they compare against the final Net
Payable of that save. That is the same path that makes R6 safe for lines.

**Messages:**
- "Payments total 5,000.00 but Net Payable is 15,000.00: 10,000.00 still to be paid"
- "…: 1,000.00 overpaid"
- "Payment 2 (UPI): amount must be greater than 0"
- "No payments are needed: Net Payable is 0.00. Remove the payment rows"

## 7. Historical and existing purchases (no data is rewritten or invented)

The migration creates an empty table. **No backfill**: no payment row is ever fabricated. Each existing Cash and Carry case
is handled as follows:

| Existing purchase | View (read-only) | Amendment |
|---|---|---|
| Valid single mode (Cash / Bank Transfer / UPI / Cheque) and Net Payable > 0 | Payments section shows "Recorded before split payments: **UPI**, Net Payable 15,000.00", from `recorded_payment_mode`, not a stored payment row | The form **pre-fills** one editable row (that mode, amount = Net Payable), labelled "carried over from the recorded Payment Mode". It is written as a real payment row only when the user saves the amendment (with its reason, logged as "Payments: added UPI 15,000.00"). It can be changed before saving |
| Mode missing ("" or blank): Cash and Carry posted before the 2026-12-06 rule | "Payment mode not recorded" | No pre-fill. The user must enter the payments to save any amendment (R6) |
| Mode "Credit" on a Cash and Carry purchase | "Recorded as 'Credit' (not a Cash and Carry payment mode)" | No pre-fill (we cannot know how it was paid). The user enters the real payments to amend. **Owner question:** were these really Credit purchases entered with the wrong Business Model? |
| Net Payable 0 (metal only) with any recorded mode | Shows the recorded mode; "No payment needed" | Nothing required; no rows may be added |
| Negative Net Payable (not expected, see §1) | As recorded | Amendment already refused by R6; owner guidance needed |
| Historical calculation (`calc_version` NULL) | Same as the rows above, using its stored Net Payable (payments are not a calculation input, so its original calculation is untouched) | Same as the rows above |
| Credit purchases (any) | Unchanged: the single Payment Mode | Unchanged |
| Cancelled purchases | Shown as recorded | Cancelled is terminal; no change |

## 8. Transactions, concurrency and audit

- **Atomicity:** payments are reconciled in the same session and transaction as the purchase and its lines. Validation (R6)
  runs before any change log, audit, inventory or ledger write. Any refusal rolls the whole save back, payments included.
- **Concurrency:**
  - draft updates and amendments already take the purchase row lock first (`lifecycle.load(..., for_update=True)`);
  - payments are children of the purchase, so they are protected by that same lock;
  - no new lock is added and the lock order (purchase → branch → dealer) does not change;
  - the partial unique index stops two active rows with one mode even if a code path missed the check.
  - As with lines today, two users amending from the same stale form are serialised (the second save wins, and both are in
    the history). Optimistic versioning (a `version` column / `If-Match`) is outside this change and would be a separate
    proposal.
- **Audit history:**
  - **Amendments:** `write_log` records each payment change under the amendment's `amendment_no` and reason:
    - `change_type` "add_payment" / "remove_payment" / "update", `field` "payment:UPI", old and new amounts;
    - for example "Payments: UPI 10,000.00 → 8,500.00".
  - **Posting:** the posting audit record (`record_audit`, action "post") includes the payment rows.
  - **Drafts:** draft saves are not field-logged, the same as today.
  - The History drawer shows these rows without changes, because it renders `field` / `old_value` / `new_value`.

## 9. Read-only check of the owner's data (before approval)

Run on the owner's database (read-only: `sqlite3 -readonly backend/silvix.db`). It changes nothing:

```sql
SELECT business_model,
       COALESCE(NULLIF(TRIM(payment_mode), ''), '(none)')                AS payment_mode,
       status,
       CASE WHEN calc_version = 2 THEN 'current rules' ELSE 'historical' END AS calculation,
       COUNT(*)                                                          AS purchases,
       SUM(CASE WHEN pay_amount < 0 THEN 1 ELSE 0 END)                   AS negative_net_payable,
       SUM(CASE WHEN pay_amount = 0 THEN 1 ELSE 0 END)                   AS zero_net_payable
FROM purchases
WHERE is_deleted = 0
GROUP BY 1, 2, 3, 4
ORDER BY 1, 2, 3, 4;
```

It sizes each case in §7: Cash and Carry rows with "(none)", with "Credit", with Net Payable 0, and any negative Net Payable.

## 10. Migration (after owner approval only)

- **New revision** (e.g. `d4b8e2f6a1c3_purchase_payments`), `down_revision = "c7e2f4a9b1d5"`, keeping a single head.
- **`upgrade()`:**
  - `op.create_table("purchase_payments", …)` with the columns, FK, CHECK and both indexes in §3;
  - the partial unique index uses `sqlite_where=sa.text("is_deleted = 0")` and
    `postgresql_where=sa.text("is_deleted = false")`.
  - **Additive only:** no existing table or row is touched, and there is no backfill.
- **`downgrade()`:** drop both indexes, then the table. Downgrading **deletes every payment row** recorded since the upgrade,
  so it is for development only. Production would need an export first.
- **Checks:**
  - `alembic upgrade head`, `alembic downgrade -1` and `upgrade head` again, on a **scratch copy**, never on a developer's
    database;
  - `alembic heads` prints exactly one head;
  - the full backend suite on its throw-away database;
  - the optional PostgreSQL run, where available.

## 11. User interface

The Payments section replaces the Payment Mode dropdown **only while the Business Model is Cash and Carry**.

```
Payments *                                   Net Payable    15,000.00
 Mode            Amount (₹)
 [ Cash      ▾]  [   5,000.00 ]   ✕         Total Paid     15,000.00
 [ UPI       ▾]  [  10,000.00 ]   ✕         Remaining           0.00 ✓
 [ + Add Payment ]
```

- **Rows and modes:**
  - **Add Payment** adds a row. It is enabled while something remains to be paid and an unused mode is left.
  - Each row's dropdown lists only modes not used by another row (B3).
  - **✕** removes a row.
- **Amounts:**
  - choosing a mode fills the amount with the **remaining** payable (or 0.00 when nothing remains), and the user can edit it;
  - amounts use `InputNumber` with `precision={2}`, `min={0}`, rounded half-up like other money inputs.
- **Net Payable changes:**
  - Net Payable is the live settlement figure; Total Paid and Remaining / **Overpaid** (in red) recalculate on every change;
  - entered amounts are **never** changed automatically.
- **Inline messages:**
  - under the section: under/over-payment, a 0 amount, duplicates;
  - the same lines appear in the existing "This purchase cannot be posted yet" box;
  - Save & Post / Save Amendment are refused while a payment problem remains, like the required line fields in Change 1.
- **Credit ↔ Cash and Carry:**
  - **Credit → Cash and Carry:** the Payments section appears, empty. A Credit purchase's single Payment Mode is not carried
    into it.
  - **Cash and Carry → Credit with payments entered:** a confirm dialog says "Switching to Credit removes the payments
    entered (Cash 5,000.00, UPI 10,000.00)". If the user confirms, the payments are cleared and the Credit Payment Mode
    dropdown returns. If they cancel, the Business Model stays Cash and Carry.
  - The form sends `payments: []` for Credit, so incompatible data is never saved, and the server refuses payments on Credit
    anyway.
- **Read-only view** (posted purchase without amend permission, or cancelled): a small table (Mode, Amount) with Total Paid,
  or the historical text from §7.
- **Purchase List:** an optional "Payment" column showing the summary (`payment_mode`), hidden by default.

## 12. Impact

| Area | Impact |
|---|---|
| Calculations, settlement, tax, TDS, rounding | None. Payments read Net Payable and never change it |
| Dealer ledger, Dealer CR/DR card | None (Cash and Carry posts no ledger entry; Credit unchanged) |
| Inventory, tagging | None |
| Purchase API | Additive fields; `payments: null` keeps old clients working; `payment_mode` derived for Cash and Carry |
| Purchase List / export | Optional column only |
| Reports | None exist yet. A future cash book or day book should read `purchase_payments` (per mode), not `payment_mode` |
| QA scripts (`backend/qa/*`) | Keep working (they send `payment_mode`, which is ignored for Cash and Carry; omitted `payments` keeps rows) |
| Change 2026-12-06 (Payment Mode required for Cash and Carry) | Replaced for Cash and Carry by B4/B6 (`payment_problems`); its tests are rewritten for payments |

## 13. Tests to add (with the implementation)

**Backend** (new file `test_purchase_payments.py`):
- **Saving:** draft saves with no / partial / zero rows; payments refused on Credit; unknown mode and "Credit" refused;
  duplicate mode refused.
- **Posting:** under-, over- and exact payment; a 0 amount refused at posting; Net Payable 0 with and without rows; a
  defensive negative case; a direct API post.
- **Amendment:**
  - reconciliation by mode (update in place, add, soft delete, swap);
  - an amendment that changes Net Payable is refused until payments match;
  - Cash and Carry → Credit with and without `payments: []`;
  - change-log rows and reason;
  - nothing written on refusal (`_snapshot` unchanged);
  - the ledger is unchanged for Cash and Carry.
- **Historical records:** `recorded_payment_mode` for valid, missing and "Credit" historical modes; no rows created by
  viewing.
- **Database:** the partial unique index (a soft-deleted mode can be added again); `payment_mode` derived summary.
- **Migration:** upgrade/downgrade on a scratch database.

**Frontend** (`purchaseRules.test.ts`):
- `paymentBalance`, `paymentProblems`, `paymentRowProblems`;
- the default amount = remaining;
- available modes exclude used ones;
- no automatic overwrite when Net Payable changes;
- Credit → Cash and Carry transitions.

**Manual** (scratch database): the steps in §2 plus the transitions in §11.

## 14. Decisions needed from the owner

1. **Approve the new table and migration** (§3, §10). No implementation starts before this.
2. `payment_mode` for Cash and Carry: **derive** it from the rows and ignore a sent value (recommended), or refuse a
   disagreeing value (§5)?
3. Historical single mode: **pre-fill one editable row on amendment** (recommended, §7)?
4. Historical Cash and Carry rows with **no mode** or **"Credit"**: require the real payments on the next amendment
   (recommended)? Should the "Credit" ones be reviewed as possibly wrong Business Models? Run §9 first.
5. Should each payment also record a **reference** (UPI transaction id, cheque number) and/or a **payment date**
   (post-dated cheques)? Adding them now is one more nullable column each in the same migration; adding them later needs
   another migration.
6. Credit purchases keep their optional single Payment Mode (B1). Confirm that the Payment Mode option "Credit" stays for
   Credit purchases (it is only removed for Cash and Carry).
