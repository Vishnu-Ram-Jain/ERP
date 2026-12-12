# Dealer Transactions (ERP-DEV-034): technical design

**Status: approved and implemented, 2026-12-09.** The owner approved D-A to D-D as recommended ("Approve D-A to D-D"; §9).
Branch: `feature/dealer-transactions`, from the Phase 3 baseline
`073575a` (PR #4, still open), separate from `feature/inventory-improvements`. Purchase Return is out of scope.

## 1. What already exists (verified in the code)

| Part | Where | Used as is |
|---|---|---|
| Dealer ledger: append-only, signed (+ Cr = shop owes dealer, − Dr = dealer owes shop), value (2 dp) and metal (pure g, 3 dp) kept apart; `balance = opening (dealer master) + Σ entries`, never stored | `dealers/ledger.py`, table `dealer_ledger_entries` | Yes. New entries use their own `source_type` |
| What a purchase leaves outstanding: only posted **Credit** purchases under the settlement rules; drafts, cancelled, Cash and Carry and historical purchases leave nothing | `ledger.outstanding_for`, `purchase_movement` | Yes: a purchase's original liability = its open purchase entries |
| Opening balance: dealer master Credit − Debit (value and metal, each Cr or Dr) | `ledger.opening_of` | Yes |
| Payment modes Cash / Bank Transfer / UPI / Cheque, reference ≤ 60 characters, split rows | `pricing.PAYMENT_MODES`, `purchase_payments` | Same rules (no new modes) |
| Row locks (`lock_row`, purchase → branch → dealer), Idempotency-Key, audit log, DataTable / Filters / Excel, type-ahead | `common/locking.py`, inventory tagging, `audit`, `core/listState`, `core/typeAhead` | Reused |
| Daily rate of purity 99.9 | `metal_rates` (`daily_rates`) | Default conversion rate |

## 2. Tables (additive migration, one new head)

### 2.1 `dealer_transactions`: one row per transaction (the header)

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `txn_no` | varchar(40) unique, not null | Transaction ID (§3); issued on save, never changes; kept when cancelled |
| `dealer_id` | FK `dealers.id`, not null, index | Cannot change after saving (cancel and record again) |
| `txn_date` | date, not null, index | Default today |
| `direction` | varchar(10) `pay` / `receive`, CHECK | `pay`: the shop pays money or gives metal (settles Cr liabilities). `receive`: the shop receives money or metal (settles Dr liabilities). Chosen by the user, never inferred from the payment mode |
| `status` | varchar(12) `active` / `cancelled`, CHECK, index | |
| `version` | int, not null, default 1 | The current version; each amendment adds 1 |
| `conversion_rate` | numeric(12,2) null, CHECK > 0 | ₹ per gram (§5); required when any conversion is used; stored per version on the allocations too (§2.2) so history keeps every rate |
| `remark` | text | |
| `idempotency_key` | varchar(128) unique, null | Create requests (§7) |
| `request_hash` | varchar(64) | Same key with a different request → refused |
| `cancel_reason`, `cancelled_at`, `cancelled_by` | | |
| created / updated by / at, soft-delete columns | existing mixins | Never hard-deleted |

### 2.2 `dealer_transaction_allocations`: what is settled, per liability and version

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `transaction_id` | FK, not null, index | |
| `version` | int, not null | Rows of older versions are kept (history); only `version = header.version` of an `active` header counts |
| `target` | varchar(10) `opening` / `purchase`, CHECK | |
| `purchase_id` | FK `purchases.id`, null, index | Required when `target = purchase`, null for `opening` (CHECK) |
| `value_by_money` | numeric(14,2) ≥ 0 | Monetary liability (₹) settled with money |
| `value_by_metal` | numeric(14,2) ≥ 0 | Monetary liability (₹) settled with metal |
| `metal_by_metal` | numeric(12,3) ≥ 0 | Metal liability (g) settled with metal |
| `metal_by_money` | numeric(12,3) ≥ 0 | Metal liability (g) settled with money |
| `conversion_rate` | numeric(12,2) null | The rate this version used (copied from the header) |
| `ledger_entry_id` | FK `dealer_ledger_entries.id`, null | The entry this allocation posted (links ledger ↔ allocation) |

Index `(transaction_id, version)`; index `(purchase_id)` for "settled so far" per purchase.

### 2.3 `dealer_transaction_exchanges`: what actually changed hands, per version

| Column | Type | Notes |
|---|---|---|
| `id`, `transaction_id`, `version` | | As above |
| `kind` | `money` / `metal`, CHECK | |
| `mode`, `amount`, `reference` | varchar(30), numeric(14,2) > 0, varchar(60) | Money rows: one per mode, like purchase payments |
| `gross_wt`, `purity_pct`, `pure_wt` | numeric(12,3) > 0, numeric(6,3) 0–100, numeric(12,3) | Metal rows: `pure_wt = gross × purity ÷ 100`, 3 dp ROUND_HALF_UP |

**No change to existing tables.** Ledger entries reuse `dealer_ledger_entries`: `source_type = "dealer_txn"`,
`source_id` = transaction id, `source_ref` = Transaction ID, `amendment_no` = version, operations `dt_post`, `dt_amend`,
`dt_amend_rev`, `dt_cancel_rev` (the column is 20 characters), `reverses_id` for reversals. The three tables are enough;
no fourth table is needed.

## 3. Transaction ID (proposal, D-A)

`DT` + financial year + the dealer's 3-letter code + one shop-wide counter per FY, for example **`DT2627AMA0001`**. This is
the Purchase ID rule (`purchases/receipts.py`: `fy_code`, `dealer_code`) with the prefix `DT` and its own counter, issued
under the branch lock, unique, never reused, kept when cancelled.

## 4. Outstanding rows (read, never stored)

For a dealer, one row for the **opening balance** and one per **posted Credit purchase** with something outstanding:

| Figure | Opening row | Purchase row |
|---|---|---|
| Original liability (value, metal) | dealer master Credit − Debit | the purchase's open purchase entries (`purchase_movement`), i.e. its Net Payable and Settlement Pure Wt as posted or amended |
| Settled | Σ active allocations to `opening` (value = by money + by metal; metal = by metal + by money), signed by direction | Σ active allocations to that purchase |
| Remaining | original − settled | original − settled |

Rows are listed oldest first: opening, then purchases by Transaction Date, then id. **Oldest First** fills the amount the
user enters (₹ and/or g) into the rows in that order and shows the allocation for review before saving; nothing is
settled that is not on screen. The dealer's Current Balance (opening + all ledger entries) is shown above the rows and
always equals Σ remaining (a reconciliation test checks this).

## 5. Settlement arithmetic

Per allocation, with conversion rate R (₹ per gram):

- Ledger movement (signed toward zero): `pay`: value −(by money + by metal), metal −(by metal + by money);
  `receive`: the same amounts with + (a Dr balance moves up to zero).
- Money that changes hands = Σ value_by_money + Σ round2(metal_by_money × R).
- Pure metal that changes hands = Σ metal_by_metal + Σ round3(value_by_metal ÷ R).
- Rounding: money 2 dp, weight 3 dp, ROUND_HALF_UP, rounded where produced (per allocation).
- The money rows must add up exactly to the money that changes hands; the metal rows' `pure_wt` must add up exactly to the
  pure metal that changes hands.

**Worked example** (owner's): outstanding 1,257.50 Cr / 9.250 g Cr; `pay`, one allocation: value_by_money 1,000.00,
metal_by_metal 5.000, metal_by_money 2.000 at R = 95.00.
Money = 1,000.00 + 2.000 × 95.00 = **1,190.00** (Cash). Pure metal = **5.000 g** (e.g. 5.005 g of 99.9 → 5.000 g pure).
Ledger: value **−1,000.00**, metal **−7.000**. Remaining **257.50 Cr / 2.250 g Cr**.

## 6. Validation (backend authoritative, mirrored in the form)

1. Dealer exists; at least one allocation with an amount > 0; every amount ≥ 0.
2. Direction: `pay` settles only Cr components, `receive` only Dr components; purchases are always Cr.
3. No over-settlement: for each row and component, settled so far + this allocation ≤ original (no sign flip, no
   advances).
4. Conversion used (value_by_metal or metal_by_money > 0): R > 0 required; default today's 99.9 rate; if today has no
   rate, the user must enter one.
5. Money rows: known mode, amount > 0, one row per mode, reference ≤ 60; total = money that changes hands. Metal rows:
   gross > 0, purity 0 < p ≤ 100; Σ pure = metal that changes hands.
6. Refused requests write nothing (one 422 with field errors).

## 7. Concurrency, atomicity, idempotency

- Lock order: every purchase allocated (ascending id) → branch (for the counter) → dealer, then re-read and re-check
  rows 3 and 4 above **inside** the transaction. Purchase amendment and cancellation lock the purchase first, so they
  serialise with any settlement that touches it.
- Header, allocations, exchanges, ledger entries and the audit entry commit together or not at all.
- Create needs an `Idempotency-Key` (as tagging): a retry returns the original transaction; the same key with a different
  request is refused. Amend and cancel send the expected `version` and are refused if it changed.

## 8. Amend, cancel and the purchase / opening safeguards

- **Amend** (reason required): appends `dt_amend_rev` reversals of the version's open entries and `dt_amend` entries for
  the new allocations; the new version's allocations and exchanges are new rows (old rows kept); validation as on create,
  excluding the old version's settlements. **Cancel** (reason required): `dt_cancel_rev` reversals; status cancelled;
  cannot be cancelled again or amended. Both audited (`dealer_transaction` entries).
- **Purchase amendment**: allowed if, after it, each settled component ≤ the purchase's new liability; refused otherwise
  ("correct or cancel settlement DT… first"). An increase simply adds outstanding. **Cancellation**, **dealer change** and
  **Business Model change** are refused while active allocations exist. Purchases without settlements are unaffected.
- **Dealer opening balance** (dealer master edit): refused when it would make the opening smaller than what is settled
  against it, or flip its Cr/Dr side, while active opening allocations exist; increases are allowed.

## 9. Decisions needed before building

| # | Question | Recommendation |
|---|---|---|
| D-A | Transaction ID format | `DT2627AMA0001` (§3) |
| D-B | Purity basis of the conversion rate. Ledger metal is **pure grams** (purchase Settlement Pure Wt = weight × purity %), and purchases value pure grams at the typed Rate/Grm. Is today's 99.9 rate applied to a pure gram as it is (A), or adjusted to 100 % (rate ÷ 0.999) (B)? | **A**: 1 ledger gram × the 99.9 rate, the same way purchases apply Rate/Grm to pure weight; physical metal counts gross × purity % |
| D-C | One direction per transaction. A dealer whose opening value is Cr and opening metal is Dr is settled in two transactions (one `pay`, one `receive`) | One direction per transaction |
| D-D | Opening balance safeguard | As in §8 |

## 10. API, permissions, screens

- `GET /api/dealer-transactions/outstanding?dealer_id=` · `GET /api/dealer-transactions` (filters: date range, dealer,
  Transaction ID, status; paging; totals over all filtered rows; Excel via the shared export) · `GET /{id}` (all versions)
  · `POST` (Idempotency-Key) · `PUT /{id}` (amend: version + reason) · `POST /{id}/cancel` (reason).
- Permissions: `dealer_transaction:read`, `:create`, `:update`, `:cancel` (seeded in `rbac/permissions.py`; Admin has all;
  employees only when granted).
- Screens: Dealer Transaction page with **Add Transaction** (and Purchase Return shown as not yet available) and the
  transaction history (DataTable, Filters, Excel, visible-column preferences); Add / Edit form: dealer type-ahead (name or
  contact number), balance cards, outstanding rows with Settle, Oldest First, review, payment section; details screen with
  every version, allocation, payment and conversion rate.

## 11. Migration and downgrade

Additive: three new tables, indexes and CHECK constraints; existing tables, purchases and ledger entries untouched.
**Downgrade** deletes the `dealer_txn` ledger entries (otherwise balances would keep movements without their source) and
drops the three tables: **every dealer transaction recorded after the upgrade is lost**. Applying it to the owner's
database needs the separate approval and checks of the owner's §6 (dry run, upgrade/downgrade/re-upgrade, reconciliation,
backup).
