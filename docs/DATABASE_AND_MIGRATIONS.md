# Database and Migrations — Silvix ERP

Verified 2026-12-05 against the code and a fresh `alembic upgrade head` (33 tables including `alembic_version`).

## 1. Technology and configuration

| Item | Value |
|---|---|
| ORM | SQLAlchemy 2.0, async (`backend/app/core/database.py`) |
| Database | **PostgreSQL 17** everywhere (`asyncpg`, `DATABASE_URL=postgresql+asyncpg://user:password@host:5432/name`): development, tests, GitHub and servers. One version, 17.12, and one set of settings for a new database: `backend/app/core/postgres.py`. SQLite is not supported since 2026-12-30 (§9) |
| Configuration | `DATABASE_URL` in `backend/.env` (git-ignored; template `backend/.env.example`). An environment variable overrides `.env` |
| Naming convention | `Base.metadata` names every index and constraint (`ix_…`, `uq_…`, `fk_…`, `pk_…`) so a migration can name them |
| Precision | Money `NUMERIC(14,2)`; weights `NUMERIC(12,3)`; percentages `NUMERIC(8,3)` (purchases) / `NUMERIC(6,3)` (purity, tax rate). The application rounds every value before storing it, so the database never has to |
| Timestamps | `UTCDateTime` (`app/common/types.py`): stored UTC, read back timezone-aware |

`*.db`, `backups/`, `backend/storage/` and `.env` are git-ignored. **Each developer has their own
database.** No database file, backup or business record is ever committed.

## 2. Common columns (mixins, `app/common/models.py`)

| Mixin | Columns |
|---|---|
| `PKMixin` | `id` integer PK |
| `TimestampMixin` | `created_at`, `updated_at` |
| `AuditMixin` | `created_by`, `updated_by` (user ids, no FK) |
| `SoftDeleteMixin` | `is_deleted`, `deleted_at`. Business rows are never hard-deleted |

## 3. Entities by module

| Module (owner) | Tables | Notes |
|---|---|---|
| rbac | `users`, `roles`, `permissions`, `role_permissions`, `user_permissions` | `users.employee_id` links a login to an employee (plain integer, no FK). Admin role `is_superuser` |
| auth | `login_sessions`, `user_second_step`, `login_attempts` | [LOGIN_SAFETY](LOGIN_SAFETY.md). Fingerprints only, never a token, code or typed name. Attempts are removed after 90 days (not business records) |
| audit | `audit_logs` | actor, action, `entity_type` + `entity_id` (no FK), before/after JSON |
| branches | `branches` | One row: Manikonda, code `M` |
| lookups | `lookup_items` | Generic dropdown values by `category` (department, designation, dealer type, floor, inward type, …). Unique (category, label) |
| geo | `pincode_cache` | Cached pincode lookups |
| employees | `employees`, `employee_bank`, `employee_salary`, `employee_documents` | `reports_to` → employees; bank and salary are 1:1 and separately permissioned |
| customers | `customers` | Code `MCUST000001`; lookup FKs |
| dealers | `dealers`, **`dealer_ledger_entries`** | `dealers.credit_value/debit_value/credit_metal/debit_metal` = the **imported opening balance**. The ledger is defined in `app/modules/dealers/ledger.py` |
| product_types | `product_types` | 12 metals/types (Silver, Silver Articles, Gold, …). Unique name |
| metal_rates | `purities`, `daily_rates` | `purities` → product_types (unique type+value); `daily_rates` unique (purity_id, rate_date) |
| product meta | `product_categories`, `product_subcategories`, `product_specifications`, `product_labels`, `product_sections`, `metal_standards`, `hsn_codes`, `taxes` | `hsn_codes` → product_types and → taxes; `product_sections.floor_id` → lookup; `taxes` has `tax_type` (IGST/CGST/SGST), `rate`, `purpose` |
| purchases | `purchases`, `purchase_items`, `purchase_change_logs`, `purchase_payments` | See §4 |
| inventory | `products`, `inventory_tag_requests` | `products.tag_number` unique; `products.purchase_item_id` → purchase_items; `inventory_tag_requests.idempotency_key` unique |
| purchase_returns | `purchase_return_batches`, `purchase_returns`, `purchase_return_items`, `purchase_return_applications` | One batch per submission (`idempotency_key` unique); one note per dealer (`return_no` unique, `status`, `version`, method, frozen `document`); items versioned (`is_current`), tagged → `products` or untagged → `purchase_items`, `snapshot` JSON; partial unique index `uq_purchase_return_items_current_product` (one current return per piece); applications split each version's debit between purchases and the note (`ledger_entry_id` → `dealer_ledger_entries`). [PURCHASE_RETURN_MODULE.md](PURCHASE_RETURN_MODULE.md) |

## 4. Purchase, inventory and ledger relationships

```mermaid
erDiagram
    dealers ||--o{ purchases : "dealer_id"
    dealers ||--o{ dealer_ledger_entries : "dealer_id"
    branches ||--o{ purchases : "branch_id"
    product_types ||--o{ purchases : "product_type_id"
    taxes ||--o{ purchases : "tax_detail_id / tax_detail_sgst_id"
    purchases ||--o{ purchase_items : "purchase_id"
    purchases ||--o{ purchase_change_logs : "purchase_id"
    purchases ||--o{ purchase_payments : "purchase_id"
    purchase_items ||--o{ products : "purchase_item_id"
    purchase_items ||--o{ inventory_tag_requests : "purchase_item_id"
    purchase_items }o--|| product_categories : "category_id"
    purchase_items }o--o| product_subcategories : "subcategory_id"
    purchase_items }o--o| product_sections : "section_id"
    purchase_items }o--o| hsn_codes : "hsn_id"
    purchase_items }o--o| taxes : "tax_id (historical line tax)"
    dealer_ledger_entries |o--o| dealer_ledger_entries : "reverses_id"
    purchases ||..o{ dealer_ledger_entries : "source_type='purchase', source_id (no FK)"
```

- `purchase_items.purchase_id` has `ON DELETE CASCADE`, but purchases are never hard-deleted. The ORM relationship
  deliberately has **no `delete-orphan`**: lines are soft-deleted only, because `products.purchase_item_id` points at them.
- `products.receipt_number` holds the purchase Receipt No as text (indexed). Denormalised copies on `products` (dealer,
  invoice no, section, …) are kept in sync by purchase amendments.
- `dealer_ledger_entries.source_id` has no foreign key on purpose. The ledger is meant to take entries from other sources
  from other sources: Dealer Transactions use `source_type = 'dealer_txn'` (ERP-DEV-034). `(source_type, source_id, source_ref)`
  identifies the origin.
- `purchases.receipt_no` is unique and NULL until posting.
- **Not yet in the schema:** the PUR-029 unique index on (dealer, normalised invoice no). It is approved but deferred (see
  [DECISION_LOG.md](DECISION_LOG.md)); duplicate invoices are blocked by the application under the dealer-row lock.

### 4.1 Key columns added by the settlement rules (migration `c7e2f4a9b1d5`)

| Table.column | Meaning |
|---|---|
| `purchases.calc_version` | `2` = saved under the settlement rules; `NULL` = historical (original calculation, never in the ledger) |
| `purchases.tax_basis` | `"Whole Purchase"` / `"Other Charges Only"` / `""` |
| `purchases.tax_type` | `"IGST"` / `"CGST + SGST"` / `""` |
| `purchases.tax_detail_sgst_id` | SGST tax row (FK `taxes`) when the type is CGST + SGST; `tax_detail_id` holds the IGST or CGST row |
| `purchases.metal_value`, `other_charges`, `gross_value`, `tax_base`, `total_cost_value` | Summary money figures |
| `purchases.charges_wt`, `settle_pure_wt` | Converted charge weight, Settlement Pure Wt |
| `purchase_items.charges_wt` | That line's converted charge weight (Charges As Wt only) |
| `dealer_ledger_entries.*` | `dealer_id`, `entry_date`, `source_type/id/ref`, `operation` (`post`, `amend`, `amend_reversal`, `cancel_reversal`), `amendment_no`, signed `value` / `metal`, `reverses_id`, `narration`, `created_by`, `created_at` |

Reused purchase columns (meaning under the settlement rules): `total_with_tax` = Monetary Settlement; `pay_amount` = Net
Payable; `curr_txn_value` = Net Payable; `curr_txn_metal` = Settlement Pure Wt. The columns of the original calculation
(`bill_value_by`, `hallmark_charge`, `hm_tax_pct`, `hm_tax_value`, `hm_tax_with_charge`, `current_rate`, `bill_value`,
`purchase_items.tax_id/tax_val/total_with_tax`, `stone_cost`) are kept for historical purchases and are zero or empty on new
ones.

## 5. Migration chain

Linear up to `c9e5a1f3d7b2`, then joined by two merge revisions, then `c3e7a9d5f1b4`, then `d8e2f4a6b1c3`, then `a9c4e6f8b2d5` (Purchase Return; released 2026-12-17, owner's database migrated), then `e7b3d9f1a5c8` (Old Silver Process; released 2026-12-17, owner's database migrated after a verified backup `backups/silvix-before-old-silver-process-20261217-110623.db`), then `c4f8a2e6d9b1` (Expenses and Reporting; released 2026-12-19, owner's database migrated), then `b6d2e8f4a1c7` (dealer bill credit; branch `feature/reporting-phase2`, not released). Head on the
branch `feature/sales-enhancements`: **`d8e2f4a6b1c3`** (sales enhancements; scratch databases only, **not applied to the
owner's database**). Released head: `c3e7a9d5f1b4` (PR #15, released to `master` by PR #16). The owner's database was migrated from `b5d7f9a1c3e6` to `c3e7a9d5f1b4` on 2026-12-12, on the owner's
approval, after a verified backup (`backups/silvix-before-sales-completion-20261212-134400.db`), a rehearsal on a copy and a
reconciliation ([PROJECT_STATUS.md §1](PROJECT_STATUS.md)).
Earlier the same day it was migrated from `c9e5a1f3d7b2` to `b5d7f9a1c3e6`, on the owner's approval, after a verified backup (`backups/silvix-before-sales-20261212-084800.db`), a rehearsal on a copy and a reconciliation ([PROJECT_STATUS.md §1](PROJECT_STATUS.md)).

```
c9e5a1f3d7b2 ──┬── a4c8e2f6b9d1 (purity, #9) ──────────────┬── f1a3c5e7b9d2 (merge) ──┬── b5d7f9a1c3e6 (merge, head)
               └── d2f7b4a9c1e6 (inventory cost, #10) ──┬──┘                          │
                                                      └── e3b9d5a7c2f4 (sales, #11) ──┘
b5d7f9a1c3e6 ── c3e7a9d5f1b4 (dealer sale settlement) ── d8e2f4a6b1c3 (sales enhancements)

d8e2f4a6b1c3 ──┬── a9c4e6f8b2d5 (Purchase Return) ── e7b3d9f1a5c8 (Old Silver) ───────────────┬── c7a4e1d9f3b8 (merge)
               └── b2df8b917e21 ── e7c3a9f1b5d2 ── a4d8c2e6f9b3 ── b8e3d1f5a2c7 ── c4f7a2e9d6b1 ┘   (Tag Printing)

e7b3d9f1a5c8 ── c4f8a2e6d9b1 (Expenses, Reporting) ── b6d2e8f4a1c7 (dealer bill credit) ──┬── f3c6a9d2e7b4 (merge) ── a8d3f6c1e9b5 (Product Orders) ── b3f9d1e7c5a2 (merge) ── c4e7a1d9b2f6 (repairs, tray) ── e5a2c8f1d7b3 (WhatsApp) ── e5b9c2d7f1a4 ── f7d3a8c5e2b9 ── b8e4d1f6a3c7 (Savings Scheme) ── c7f2a9e4d1b8 (GST foundation) ── … ── e4a7c1d9f2b8 (GST final enhancements) ── f5b8d2a6c3e1 (one HSN list) ── c1a7e4f9b2d6 (instance and numbers) ── d7f3b1a9c5e8 (branches) ── a3c9e5d1b7f4 (transfers and cash) ── e2b7f4c9a1d6 (login safety, head)
c7a4e1d9f3b8 (Tag Printing merged) ───────────────────────────────────────────────────────┘
```

Coupon Code line (merged 2026-12-22, PR #35; in `master` by PR #41): `f3c6a9d2e7b4` ── `a7e2c9f4b1d6` (Coupon Code) ── `d4b8f1c6a3e9` (coupon use) ── `b3f9d1e7c5a2`, the merge revision that also follows `a8d3f6c1e9b5`.

Either side may be applied first. The owner's database is at `a8d3f6c1e9b5`, **not upgraded** to the head `b3f9d1e7c5a2` (needs a verified backup and a separately approved upgrade; Tag Printing applied 2026-12-21; Product Orders migrated 2026-12-22 after backup
`backend/backups/silvix-before-product-orders-20261222-133220.db`).

Merge revisions were used instead of re-pointing `d2f7b4a9c1e6` because it could not be confirmed that no other
developer database had applied it; no existing revision was changed. The migrations are independent (raw SQL,
separate tables and columns), so Alembic may run `a4c8e2f6b9d1` and `d2f7b4a9c1e6` in either order.

| # | Revision | Purpose |
|---|---|---|
| 1 | `550d0116e8a6` | Initial schema (squashed during early development) |
| 2 | `b7214954af23` | Inventory products |
| 3 | `20b87f1e44e9` | Dealer lots (later removed) |
| 4 | `6be772941019` | Sections, HSN, taxes; drop category HSN text |
| 5 | `5435d7283acd` | Dealer purchases |
| 6 | `20f0b99c4611` | Remove lots; Receipt No becomes the reference |
| 7 | `d513b88065b0` | `products.purchase_item_id` |
| 8 | `a3c1f9e2b7d4` | Purchase lifecycle (status, change log); existing purchases classified as posted |
| 9 | `b8e2d4f6a1c3` | Purchase cancellation |
| 10 | `c5f3a7d9e2b1` | Product void info (voided_at/by/reason) |
| 11 | `e4a7c2d9b6f1` | `purchase_items.transaction_type` (NULL = legacy line) |
| 12 | `f2c8a4e6b1d3` | `products.transaction_type` |
| 13 | `a9d4e1c7f3b2` | `inventory_tag_requests` (idempotency) |
| 14 | `c7e2f4a9b1d5` | **Settlement rules + dealer ledger**: additive only; nothing is backfilled or recalculated; every existing purchase keeps `calc_version = NULL` |
| 15 | `d4b8e2f6a1c3` | **`purchase_payments`** (split payments of Cash and Carry purchases, 2026-12-08): one new table, additive only. Columns `purchase_id` (FK), `line_no`, `mode`, `amount` NUMERIC(14,2) with check `amount >= 0`, `reference` (≤ 60), plus the timestamp, audit and soft-delete mixins. Partial unique index `ux_purchase_payments_active_mode` on (`purchase_id`, `mode`) where not deleted. No backfill: a purchase recorded with a single `payment_mode` keeps it. Downgrade drops the table (and the payments recorded since) |
| 16 | `e5c1a7d3f9b2` | **Round Off is deducted** (ERP-DEV-005, owner 2026-12-09). Data only, no schema change: `round_off = -round_off` where `calc_version = 2` and `round_off <> 0` (drafts included). Because the formula changed from `+ Round Off` to `− Round Off`, no stored total changes (Total With Tax, Net Payable, payments, ledger). Historical purchases untouched. Downgrade runs the same statement (its own inverse) |
| 17 | `f6d2b8e4a7c1` | **Receipt No format** (ERP-DEV-006, owner 2026-12-09). Adds `purchases.original_receipt_no` VARCHAR(40), nullable, indexed `ix_purchases_original_receipt_no`. Renumbers every purchase whose Receipt No is not already `Y<FY><AAA><nnnn>` (posted and cancelled; drafts have none): FY from the Transaction Date (else the old number's digits, else `created_at`); order within a FY by `posted_at` (else `created_at`), then id; counters continue after new-format numbers already in that FY; dealer code from the dealer's Short Code. Copies updated old → new: `dealer_ledger_entries.source_ref` (values untouched), `purchase_change_logs.receipt_no` and the number inside `old_value`/`new_value`, `products.receipt_number` (matched case- and space-insensitively), `inventory_tag_requests.receipt_no`. One `renumber_receipt` audit row per purchase. Not changed: tag numbers, existing `audit_logs`, cached tagging responses. Downgrade restores every old number from `original_receipt_no` (same copies), writes `renumber_receipt_reverted` audit rows, and drops the column; numbers issued in the new format after the upgrade are kept |
| 18 | `a7c3e9d1b5f2` | **Unique customer mobile** (Phase 3 item 7, owner 2026-12-09). First looks for non-deleted customers whose mobiles normalise to the same number (digits only; a leading `0091`, `91` or `0` dropped to leave 10 digits) and **stops before changing anything** if it finds any, listing their codes and ids (no automatic merge). Then adds `customers.mobile_normalized` VARCHAR(20), nullable, fills it for every customer (deleted ones included) and creates the partial unique index `ux_customers_mobile_normalized_active` on it where `is_deleted` is false (active and inactive customers reserve their number; soft-deleted ones do not). Downgrade drops the index and the column |
| 19 | `b8d4f0e2c6a3` | **Inventory Sale MC** (Phase 3 item 9, owner 2026-12-09). Adds `products.sale_mc` and `products.net_sale_mc`, NUMERIC(14,2) NOT NULL, server default 0. Existing pieces get 0 (shown as "Not Set"); nothing else changes. Downgrade drops both columns (Sale MC entered after the upgrade is lost) |
| 20 | `c9e5a1f3d7b2` | **Dealer Transactions** (ERP-DEV-034, owner 2026-12-09). Additive: three new tables, nothing existing changed. `dealer_transactions` (`txn_no` unique, `dealer_id` FK, `txn_date`, `direction` pay/receive, `status` active/cancelled, `version` ≥ 1, `conversion_rate` NULL or > 0, `remark`, `idempotency_key` unique, `request_hash`, cancel reason/at/by, timestamp, audit and soft-delete mixins); `dealer_transaction_allocations` (`transaction_id` FK, `version`, `target` opening/purchase, `purchase_id` FK (NULL for opening, CHECK), `value_by_money`, `value_by_metal` NUMERIC(14,2) ≥ 0, `metal_by_metal`, `metal_by_money` NUMERIC(12,3) ≥ 0, `conversion_rate`, `ledger_entry_id` FK to `dealer_ledger_entries`); `dealer_transaction_exchanges` (`transaction_id` FK, `version`, `kind` money/metal, `line_no`, `mode`, `amount`, `reference` ≤ 60, `gross_wt`, `purity_pct` 0–100, `pure_wt`). Ledger movements reuse `dealer_ledger_entries` (`source_type = 'dealer_txn'`). The four `dealer_transaction:*` permissions are added by `python -m app.seed`. **Downgrade loses data**: it deletes every `dealer_txn` ledger entry, the four permissions and their grants, and drops the three tables; every dealer transaction recorded after the upgrade is lost |
| 21 | `a4c8e2f6b9d1` | **Purchase billed purity** (owner 2026-12-12, PR #9, merged). Additive: one nullable column `purchase_items.billed_purity` NUMERIC(8,3), NULL on every existing line (= same as `purity`). Set by a purity correction of a tagged line; the purchase is calculated from it. **Downgrade** drops the column: a corrected line keeps its new purity and stored figures, but its next amendment would recalculate from the new purity. |
| 22 | `d2f7b4a9c1e6` | **Inventory Purchase Value and selling price** (Sales Stage 2, owner 2026-12-11; follows `c9e5a1f3d7b2`, like 21). Additive: `products.purchase_value` and `products.sale_price`, both NUMERIC(14,2) NULL. Backfill: `sale_price` = the old Piece Rate on weight pieces and direct entries (owner decision 2), NULL ("Not Set") on Piece-line pieces; `purchase_value` allocated per purchase line over its live pieces in id order with Decimal half-up (`allocate` above), NULL where the line's Sub Total or basis is not positive and on direct entries. Nothing else is changed (purchases, lines, `pcs_rate`, Tag Numbers, ledger). Prints how many pieces were allocated and left Not Available. **Downgrade** drops both columns (the entered Sale Piece Prices and later Sale Rates are lost; the old Piece Rates are untouched). The `sale:view_cost` permission is added by `python -m app.seed`. **Owner 2026-12-12 (decision E)**: also adds `products.sale_mc_type` (VARCHAR(10), default `/gm`), `sale_wastage` (NUMERIC(12,3), default 0) and `sale_wastage_type` (VARCHAR(10), default `%`), backfilled from each piece's current MC Type, Wastage and Wst Type (unknown types → `/gm` / `%`); the downgrade drops all five columns |
| 23 | `f1a3c5e7b9d2` | **Merge revision** (integration of PRs #9 and #10, owner 2026-12-12). No schema or data change: `down_revision = (a4c8e2f6b9d1, d2f7b4a9c1e6)` joins the two branches that both follow `c9e5a1f3d7b2` into one head. A merge revision was used instead of re-pointing `d2f7b4a9c1e6`, because it could not be confirmed that no other developer database had applied it; every existing revision is unchanged. The two migrations are independent (raw SQL, separate columns), so their order does not matter. Downgrade does nothing |
| 24 | `e3b9d5a7c2f4` | **Sales core** (Sales Stage 3, owner 2026-12-11). Additive: tables `sales`, `sale_items` (partial unique index `uq_sale_items_active_product`: one active line per piece), `sale_events`, `sale_payments`, `old_silver_items`, `customer_ledger_entries` (append-only, signed amount, + Cr / − Dr), `print_settings` (one JSON row per document type, versioned), and column `customers.gstin` (VARCHAR(15), default ''). Owner 2026-12-12: `sales.due_date` (DATE NULL), `sales.excess_settlement` ('', `credit` or `cash`, checked) and `sales.excess_payout_mode` (VARCHAR(30)). Owner 2026-12-12 (bill edit): the `sale_events.kind` check also allows `edit`; `sale_payments.kind` also allows `payout` and `paid_back`; `old_silver_items` has no `item_type`. No existing row changes; `products.status` gains the value `sold` without a schema change; dealer ledger rows of sales use `source_type 'sale'`. The five new permissions are added by `python -m app.seed`. **Downgrade loses data**: deletes dealer ledger entries with source 'sale', returns `sold` pieces to `in_stock`, removes the five permission codes and their grants, drops the seven tables and the column |
| 28 | `a9c4e6f8b2d5` | **Purchase Return** (ERP-DEV-085, owner 2026-12-16; follows `d8e2f4a6b1c3`). Additive: tables `purchase_return_batches`, `purchase_returns`, `purchase_return_items`, `purchase_return_applications` (checks: status, method, basis matches method, version ≥ 1, amounts ≥ 0, settled ≤ owed; item kind tagged (product, qty 1) / untagged; application target purchase / return) and column `dealer_transaction_allocations.purchase_return_id` (FK, NULL; target `purchase_return` added to the table's checks, table rebuilt in batch mode). No existing row changes; `products.status` gains the value `returned` and dealer ledger rows use `source_type 'purchase_return'` without a schema change. The four `purchase_return:*` permissions are added by `python -m app.seed`. **Downgrade is refused while any return data exists** (a note, an allocation to a note or a ledger entry from one); otherwise it drops the tables, the column and the permissions with their grants. Upgrade → downgrade → upgrade on a scratch copy of the owner's database (2026-12-16): row counts unchanged, `alembic check` clean |
| 29 | `e7b3d9f1a5c8` | **Old Silver Process** (ERP-DEV-087, owner 2026-12-17; follows `a9c4e6f8b2d5`). `old_silver_items.status` CHECK adds `processing`, `processed` (batch rebuild; the restocked partial index is recreated). New tables `old_silver_batches` (kind melting / receipt, status per kind, totals ≥ 0, recovered pure > 0, unique number and idempotency key), `old_silver_batch_lines` (partial unique index: one active line per exchange item), `old_silver_tag_requests` (idempotency), `shop_metal_stock` (single row, balance ≥ 0, `activated_at`; inserted by the migration) and `shop_metal_movements` (signed pure ≠ 0, `balance_after` ≥ 0, unique `reverses_id`); column `products.old_silver_line_id` (FK, NULL, indexed). The four `old_silver:*` / `shop_metal:*` permissions are added by `python -m app.seed`. **Downgrade is refused** while any batch, retagged piece, item in processing / processed, tag request or movement exists; otherwise it reverses everything and removes the permissions with their grants. Upgrade → downgrade → upgrade on a scratch copy of the owner's database (2026-12-17): integrity ok, exchange item and Dealer Transactions unchanged. Applied to the owner's database 2026-12-17: existing row counts unchanged, permissions 47 → 51 |
| 30 | `c4f8a2e6d9b1` | **Expenses and Reporting** (ERP-DEV-088, owner 2026-12-18; follows `e7b3d9f1a5c8`). Additive: `expense_categories` (unique name, soft delete, active flag), `expense_subcategories` (FK category, unique (category, name)), `expenses` (unique `expense_no` and `idempotency_key`; checks `amount > 0`, status active / cancelled, `version >= 1`; FKs branch, category, subcategory), `expense_payments` (FK expense, version, mode, amount > 0, unique (expense, version, mode)). No existing table or row changed. Permissions `expense:read/create/edit/cancel`, `expense_meta:manage`, `report:profit_loss` come from the catalogue (`python -m app.seed`). Downgrade refused while any expense, category or subcategory exists; otherwise drops the tables and deletes the six permissions with their grants. Not applied to the owner's database yet |
| 31 | `b6d2e8f4a1c7` | **Dealer bill credit** (ERP-DEV-090, owner 2026-12-19; follows `c4f8a2e6d9b1`). `dealer_transaction_allocations`: `target` widened VARCHAR(10) → VARCHAR(20); checks `target_valid` and `target_matches_source` rebuilt to accept `'sale_credit'` (with `sale_id`, no other source id). No existing row changed. Downgrade refused while any `sale_credit` allocation exists; otherwise restores the previous checks and length. Scratch copy: upgrade → downgrade → upgrade OK, integrity and foreign keys clean, allocations unchanged. Not applied to the owner's database yet |
| — | (none) | **Reporting Phase 2** (ERP-DEV-089, 2026-12-19): read-only queries over existing tables; no migration of its own. An expense Remarks column was requested and is waiting for approval |
| 27 | `d8e2f4a6b1c3` | **Sales enhancements** (ERP-DEV-067/068/070/075, owner 2026-12-12; applied to the owner's database 2026-12-12 after the release, backup `backend/backups/silvix-before-sales-enhancements-20261212-180105.db` (884,736 bytes, SHA-256 `f8ce3fb1c8ceda78a63e4ac02a8f4caaa63de24bb69d4e59f32d6d616b66f1cd`, integrity ok, restore-tested)). Additive (batch mode): `sales.employee_id` (nullable FK → `employees.id`, indexed) and `employee_name` (VARCHAR 120, default ''); `sale_items.silver_rate` (Numeric 12,2) and `pricing_purity` (Numeric 7,3), nullable, and `exchanged` (Boolean, default false); `uq_sale_items_active_product` recreated as `is_active = 1 AND exchanged = 0` (PG `is_active AND NOT exchanged`); `old_silver_items.own_product` (Boolean, default false), `product_id` (FK → `products.id`), `source_sale_item_id` (FK → `sale_items.id`), `source_value` (Numeric 14,2), indexes on both FKs; status check gains `restocked`; check `own_product_source` (own rows need all three, external rows none and never `restocked`); partial unique index `uq_old_silver_items_restocked_source` (`status = 'restocked'`). Existing rows unchanged (NULL / false / ''). **Downgrade is refused once any data saved under the new rules exists (own-product or `restocked` rows, exchanged lines, a bill with an Employee, a line with a saved Silver Rate or purity points, a bill-discount share); a downgrade would otherwise silently drop that history. Recovery from such a database = restore a backup taken before `d8e2f4a6b1c3`**; on a database with none of them it restores the previous schema |
| 26 | `c3e7a9d5f1b4` | **Dealer sale settlement** (Sales Stage 5, ERP-DEV-042, owner 2026-12-12). Additive (batch mode): `sales.dealer_settled` (Numeric 14,2, NOT NULL, server default 0, check `dealer_settled >= 0`) and `dealer_transaction_allocations.sale_id` (nullable FK → `sales.id`, index `ix_dealer_transaction_allocations_sale_id`); the allocation checks are replaced: target `IN ('opening','purchase','sale')` and `target_matches_source` (opening: no source id; purchase: `purchase_id` only; sale: `sale_id` only). Existing rows unchanged (every existing allocation is opening or purchase with `sale_id` NULL; every bill starts at 0 settled). **Downgrade is refused** (`RuntimeError`) while any allocation has `target = 'sale'` or a `sale_id`: dropping them would lose settlements and leave dealer ledger entries without their link. Cancelling those transactions is not enough (their rows stay); a downgrade is only possible on a database that never settled a sale bill. Otherwise it restores the old checks and drops both columns |
| 25 | `b5d7f9a1c3e6` | **Merge revision** (integration of PR #11, owner 2026-12-12). No schema or data change: `down_revision = (f1a3c5e7b9d2, e3b9d5a7c2f4)` joins the Sales core migration, which follows `d2f7b4a9c1e6`, with the merge `f1a3c5e7b9d2` into one head, for the same reason as 23 (existing revisions unchanged). Downgrade does nothing |
| 32 | `b2df8b917e21` | **Tag Number counter** (Tag Printing, owner 2026-12-16; follows `d8e2f4a6b1c3`). Additive: the shop-wide counter of the 8-digit Tag Numbers; no existing number changes |
| 33 | `e7c3a9f1b5d2` | **Tag Print Configuration versions** (Tag Printing P3). Additive, append-only |
| 34 | `a4d8c2e6f9b3` | **Print requests and label log** (Tag Printing P4). Additive, append-only |
| 35 | `b8e3d1f5a2c7` | **P0 / P6 records, guard row and request links** (Tag Printing P5). Additive: nine tables with protective triggers |
| 36 | `c4f7a2e9d6b1` | **Print handovers and outcomes** (Tag Printing, owner 2026-12-20). Additive: two tables and two rules |
| 37 | `c7a4e1d9f3b8` | **Merge revision** (owner 2026-12-21). No schema or data change: `down_revision = (e7b3d9f1a5c8, c4f7a2e9d6b1)` |
| 38 | `f3c6a9d2e7b4` | **Merge revision** (owner 2026-12-21). No schema or data change: `down_revision = (b6d2e8f4a1c7, c7a4e1d9f3b8)` |
| 39 | `a8d3f6c1e9b5` | **Product Orders** (ERP-DEV-093, owner 2026-12-21; follows `f3c6a9d2e7b4`). Additive: seven `product_order*` tables (orders, items, events, payments, acquisitions, acquisition payments, pieces = reservations with one active reservation per piece) and nullable `products.order_item_id`, `sales.order_id` (one bill per order), `sale_items.order_price`, plus `sales.order_advance` (default 0). No existing value changes. **Downgrade refused once any order exists** (it would lose customers' advances); on an empty install it drops exactly what it added. Test: `test_product_orders_migration.py` |
| 40 | `a7e2c9f4b1d6` | **Coupon Code** (ERP-DEV-094, additive). Six new tables: `coupon_format_versions`, `coupon_lots`, `coupon_lot_terms`, `coupons`, `coupon_print_requests`, `coupon_print_items`, with triggers that refuse deleting rows or changing issued codes, saved terms and recorded answers. No existing table changes. The downgrade is refused once a code format or a lot exists. Follows `f3c6a9d2e7b4`, beside Product Orders; applied to test databases only |
| 41 | `d4b8f1c6a3e9` | **Coupon use on sales bills** (ERP-DEV-094 phase 9, additive). One new table, `coupon_redemptions`: one open use per coupon and per bill (partial unique indexes); triggers refuse deleting a use or changing anything but its one reversal. No existing table changes. The downgrade is refused once a coupon was used. Applied to test databases only |
| 42 | `b3f9d1e7c5a2` | **Merge revision** (owner 2026-12-22). No schema or data change: `down_revision = (a8d3f6c1e9b5, d4b8f1c6a3e9)`, joining Product Orders and Coupon Code; a database at either side, such as the owner's at `a8d3f6c1e9b5`, upgrades cleanly |
| 43 | `c4e7a1d9b2f6` | **Repair orders, Tray Number, Order Type values** (ERP-DEV-095, owner 2026-12-22; follows `b3f9d1e7c5a2`; PR #44, released 2026-12-22 and applied to the shop database). Columns: `product_orders.order_type` VARCHAR(10) NOT NULL default `new` (indexed; every existing order becomes New), `sales.repair_charge` NUMERIC(14,2) NULL (NULL on every existing bill), `products.tray_no` VARCHAR(30) NOT NULL default "". Data: Order Type lookups renamed **in place** (Purchase → Purchases, Order → Product Orders, Repair → Repairs; same ids, so no piece changes value), Approval made inactive (kept, its pieces keep it), Exchange and Return added when the category has rows; taxes "CGST - 9 (Repair)", "SGST - 9 (Repair)", "IGST - 18 (Repair_Others)" added unless an active row of that purpose and type exists. **Downgrade refused** while any Repair order or non-blank Tray Number exists; otherwise it removes the unused Exchange / Return values and the three tax rows, restores the old labels and Approval, and drops the columns: it **loses** every repair charge on bills (none can exist without a Repair order) and nothing else. Scratch copy of the shop database (2026-12-22): `a8d3f6c1e9b5` → head (also applies the coupon migrations `a7e2c9f4b1d6`, `d4b8f1c6a3e9` and the merge) → `a8d3f6c1e9b5` → head, integrity ok; 40 pieces, 2 orders and 6 bills unchanged. Test: `test_repairs_tray_migration.py`. **Not applied to the shop database** |
| 44 | `e5a2c8f1d7b3` | **WhatsApp invoice sending** (ERP-DEV-097, owner 2026-12-22; follows `c4e7a1d9b2f6`; **applied to the shop database 2026-12-24**). Seven new tables (`whatsapp_settings`, `customer_whatsapp_numbers`, `whatsapp_documents`, `whatsapp_media_uploads`, `whatsapp_messages`, `whatsapp_render_tickets`, `whatsapp_status_events`) with triggers (SQLite and PostgreSQL) that refuse deleting history or changing saved records; no existing table changes. Downgrade refused once anything is recorded; otherwise drops the tables and the four `whatsapp*` permissions with their grants. [WHATSAPP_MODULE.md](WHATSAPP_MODULE.md) §3 |
| 45 | `e5b9c2d7f1a4` | **Savings Scheme, Batch A** (owner 2026-12-23; follows `e5a2c8f1d7b3`: re-parented from `c4e7a1d9b2f6` before it was ever committed or applied, owner-approved 2026-12-23, when WhatsApp was merged first; revision ids and operations unchanged). Additive: `scheme_types`, `scheme_type_adjustments`, `scheme_chits`, `scheme_chit_adjustments`, `scheme_events`, `scheme_payments`, `scheme_payment_versions`, `scheme_gift_issues`. Downgrade refused once a chit exists. **Applied to the shop database 2026-12-24** |
| 46 | `f7d3a8c5e2b9` | **Savings Scheme, Batch B**: `scheme_disbursements` (one active per chit), `scheme_disbursement_entries`. Downgrade refused once a disbursement exists. **Applied to the shop database 2026-12-24** |
| 47 | `b8e4d1f6a3c7` | **Savings Scheme, Batch C**: `sales.scheme_paid` (default 0), `product_order_payments.disbursement_entry_id` (indexed), `rounding` / `waiver` / `covered_grams` / `details` on `scheme_disbursement_entries`. Downgrade refused once a scheme was used on a bill or order. Batch D adds no migration. Test: `test_savings_scheme_migration.py`. **Applied to the shop database 2026-12-24** |
| 48 | `c7f2a9e4d1b8` | **GST foundation** (ERP-DEV-080 Phase 1A, owner 2026-12-25; follows `b8e4d1f6a3c7`). New tables `gst_registrations`, `gst_rates`, `import_records`; 20 columns on `taxes`, `hsn_codes`, `product_categories`, `customers`, `dealers`, `purchases`. It also **corrects master rows**: 15 unused tax rows switched off, HSN codes corrected and added, a code for every category. Any unexpected row stops it before anything changes. Each corrected row is written to the audit log and checked by `release_check reconcile --corrected taxes hsn_codes`. Downgrade restores the originals from the migration file (not from the audit log) and is refused once GST details are in use. Design: [proposals/GST_PHASE_1A.md](proposals/GST_PHASE_1A.md) §1. Test: `test_gst_migration.py`. **Not applied to the shop database** |
| 49 | `d6e3b9f2a5c1` | **GST documents** (ERP-DEV-080 Phase 1B batch 1, owner 2026-12-26; follows `c7f2a9e4d1b8`). New tables `gst_options`, `gst_document_series`, `gst_periods`, `gst_documents`, `gst_document_lines`, `gst_document_links`, `gst_document_details`; 7 columns on `sales`. Triggers (SQLite and PostgreSQL) refuse changing or deleting an issued document. No existing row is written, no table is rebuilt. Downgrade refused, before anything is dropped, while any option, document, month, number series, added address or bill with delivery details exists. Test: `test_gst_documents_migration.py`, `test_gst_migration_postgres.py`. **Not applied to the shop database** |
| 50 | `e9b5c2d7f4a6` | **GST of dealers and gifts** (ERP-DEV-080 Phase 1B batch 2; follows `d6e3b9f2a5c1`). New tables `gift_items`, `dealer_transaction_gst`, `purchase_return_credit_notes`; `purchases.metal_two_supply` / `reverse_charge`, `dealer_transactions.metal_two_supply`; `dealer_transaction_allocations` gets `value_by_gst`, `gst_txn_id` and target `metal_gst`; `scheme_gift_issues` may belong to a bill, a gift item or a tagged piece. SQLite rebuilds those last two tables: every row, total, index and constraint is compared, a difference stops the upgrade. Downgrade refused first, while any GST record of batch 1 or 2 exists. Tests as above. **Not applied to the shop database** |
| 51 | `f1a6d3c8e5b7` | **GST returns** (ERP-DEV-080 Phase 1B batch 3; follows `e9b5c2d7f4a6`). New tables `gst_period_filings`, `gst_filing_documents`, `gst_corrections`, `gst_exception_notes`; triggers keep filed months, recorded returns and notes unchanged; permissions `gst:export`, `gst:close` and the role Accountant come from the seed. No existing table is rebuilt. Downgrade refused first, while any GST record of batches 1 to 3 exists. Tests as above. **Not applied to the shop database** |
| 52 | `b7d2f4a9c6e1` | **Input credit register and GSTR-2B** (ERP-DEV-080 Phase 2 batch 1; follows `f1a6d3c8e5b7`). New tables `supplier_bills`, `itc_documents`, `itc_entries`, `gstr2b_imports`, `gstr2b_documents`, `itc_matches`; triggers keep credit movements and the portal's lines unchanged. One empty column each on `products` and `gst_documents` (`supplier_bill_id`); `gst_options` accepts the new dated settings. No existing row is read or changed. Downgrade refused first, while any Phase 2 record exists. **Not applied to the shop database** |
| 53 | `d3f8b1c6a4e2` | **Dealer credit** (ERP-DEV-080 Phase 2 batch 2; follows `b7d2f4a9c6e1`). New table `gst_credit_ledger_entries`. `dealer_transactions.direction` accepts `adjust`, its allocations get `side`; `purchase_return_credit_notes` gets the kind, dealer, financial year and a purchase as its other source, unique per dealer, kind, number and year; `purchase_return_applications.credit_note_id`. Existing notes get the dealer and year of their return; no balance changes. **Upgrade stops** when the same active note stands on two returns (the message names them). Downgrade refused while any new record exists. **Not applied to the shop database** |
| 54 | `a9e4c2f7d5b1` | **GST in cost** (ERP-DEV-080 Phase 2 batch 3; follows `d3f8b1c6a4e2`). New append-only table `gst_cost_entries`; `gst_cost` (0) on `products`, `sales`, `sale_items`, `scheme_gift_issues`. No Purchase Value, bill, balance or stock record changes. Downgrade refused once an entry exists. **Not applied to the shop database** |
| 55 | `c8d2f5a1e7b4` | **GST portal** (ERP-DEV-080 Phase 2 batch 4; follows `a9e4c2f7d5b1`). New tables `gst_portal_balances` (opening and closing balances of four portal statements, every version kept) and `gst_payments` (money paid to the government, cancelled but never changed); triggers refuse changes and deletes. No existing record changes. Downgrade refused once a balance, a payment or a late-filing option exists. **Not applied to the shop database** |
| 56 | `e4a7c1d9f2b8` | **Highest late fee** (ERP-DEV-080 final enhancements; follows `c8d2f5a1e7b4`). The check `ck_gst_options_option_key_valid` accepts four more keys: `turnover_band`, `late_fee_cap_nil`, `late_fee_cap_small`, `late_fee_cap_medium`. No table or column is added; every row is compared before and after. Downgrade refused once one of the four is saved. Applied to the owner's local database on 2026-12-27 with the seven GST revisions before it |
| 57 | `f5b8d2a6c3e1` | **One HSN list** (ERP-DEV-080, owner 2026-12-27; follows `e4a7c1d9f2b8`). Adds a row to `hsn_codes` for each goods code that is only in `gst_rates` (each in the audit log) and the partial unique index `ux_hsn_codes_code`: one active row per code. No table, column or existing row changes. The upgrade stops before anything changes when a code is active twice. Downgrade takes both away again; refused once an added row is used or changed, a code was corrected, or the register was switched off after its start |
| 58 | `c1a7e4f9b2d6` | **Instance and numbers** (ERP-DEV-099, owner 2026-12-28; follows `f5b8d2a6c3e1`). New tables `instance_identity` (one row: letter, name, range of Tag Numbers) and `number_series` (last number of each kind, branch and year), and the range on `tag_number_counter`; triggers refuse a change of the identity, a lower number and a deletion. Each series starts from the highest number in use; no record changes. `gst_document_series` stays, unused. The upgrade stops before anything changes when a number cannot be read, a second branch exists or the next Tag Number is outside Main's range. Downgrade writes the last numbers back into `gst_document_series`; refused for an instance with a letter or a number with a letter or branch part |
| 59 | `d7f3b1a9c5e8` | **Branches** (ERP-DEV-099, owner 2026-12-28; follows `c1a7e4f9b2d6`). `branches` gets its number part, address, phone and dates; new table `employee_branches`. `branch_id` on the nine money tables, both ledgers, the bill, order and scheme events, gifts, order acquisitions, GST documents, metal movements, old silver items, `shop_metal_stock` (one row per branch) and `audit_logs` (may be empty); `product_orders.delivery_branch_id` / `item_branch_id`; `coupon_lots.all_branches`; `print_settings.branch_id` + `scope`; `sales.branch_print`. Every existing record gets the one present branch; no figure changes. Triggers `<table>_branch_fixed`. SQLite makes the 26 tables again from their own text and puts every trigger and index back word for word. **Upgrade refused** with more than one branch. **Downgrade refused** once there is a second branch, a coupon lot or print settings of one branch, a branch address, or a bill printed with it |
| 60 | `a3c9e5d1b7f4` | **Transfers and cash** (ERP-DEV-099, owner 2026-12-28; follows `d7f3b1a9c5e8`). New tables of the stock transfers (`stock_transfers`, `stock_transfer_lines`, `stock_transfer_events`) and of checkpoint 5 (cash transfers and the Cash Book). `products` and `old_silver_items` may be `in_transit` or `lost`; `products.tagged_branch_id`: where a piece was tagged, filled from its branch. No figure changes. Triggers keep the sent goods, their cost and value, the number and the challan as they were at the dispatch, and events are never changed or deleted. **Downgrade refused** once a transfer, a cash count or a cash transfer exists, or a piece is on the way or lost |
| 61 | `e2b7f4c9a1d6` | **Login safety** (ERP-DEV-099, owner 2026-12-28; follows `a3c9e5d1b7f4`). New tables `login_sessions`, `user_second_step`, `login_attempts`; `users.must_change_password` (No for everybody present). No password, user or permission changes; everybody logs in once again. **Downgrade refused** while anybody has a confirmed second step |

Every model module must be imported in `backend/alembic/env.py`, or autogenerate will not see it (the ledger was added there).
`env.py` uses `compare_type=True` and reads the URL from the app settings.

## 6. Historical compatibility strategy

- **Never rewrite history in place.** New rules apply to records saved under them. Historical purchases keep their stored
  figures and their original calculation, including on amendment (`lifecycle.prepare_inputs` freezes their Bill Value /
  Charges inputs and line taxes).
- A **historical draft** (`calc_version NULL`, status draft) is moved to the settlement rules when it is next saved. Posting
  it without saving first is refused.
- New migrations add nullable or defaulted columns. They do not drop data that history needs. The two data migrations of
  2026-12-09 (`e5c1a7d3f9b2`, `f6d2b8e4a7c1`) were approved by the owner; they change no figure, keep the earlier values
  (`original_receipt_no`) and are reversible. Withdrawn values (e.g. old Txn
  Adjust Types) stay readable.
- Dealer balances from the old ERP are to be **imported as opening balances** (dealer master fields). Historical purchases
  never post to the ledger, so nothing is counted twice.

## 7. Local database handling

| Situation | What to do |
|---|---|
| New developer | Create **your own** database: `python -m tools.database setup`, `alembic upgrade head`, then `python -m app.seed` ([LOCAL_DEVELOPMENT_SETUP.md](LOCAL_DEVELOPMENT_SETUP.md)). The seed creates the system's own lists only (HSN codes, GST rates, taxes, general lookups, expense categories): no product master data, dealers, purchases, inventory or daily rates |
| Owner's databases | They hold dummy development data (including historical purchases). They are never shared, reset or modified without the owner's explicit approval |
| Testing a change by hand | `python -m tools.release_check backup --label x`, then `restore --backup … --into <scratch name>`, and point `DATABASE_URL` at the copy (see [TESTING_AND_QA.md](TESTING_AND_QA.md)) |
| Automated tests | Always throw-away databases of their own ([TESTING_AND_QA.md §4](TESTING_AND_QA.md)); the address of an ERP is refused |

A fresh clone cannot reproduce the owner's historical purchases. Those exist only in the owner's local database.

## 8. Safe migration practice

1. Get approval for the schema change first (it is an application change).
2. Change the model and import it in `alembic/env.py` if it is a new module. Then generate:
   `.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "short description"`.
3. **Read and edit the generated file.** It must be additive and reversible, with an explicit `downgrade()` that refuses to
   lose a record, and no data deletion. PostgreSQL makes the whole migration or nothing. If data must be transformed, use the same Python rules as the application, and abort with a
   clear message instead of guessing.
4. Test on scratch databases only:
   - empty database: `alembic upgrade head`, then `alembic check` ("No new upgrade operations detected");
   - round trip: `alembic downgrade -1`, then `alembic upgrade head`;
   - a **copy** of a populated database: `upgrade head`, then `python -m qa.db_audit`.
5. `alembic heads` must show exactly one head.
6. Run the full backend suite (it builds the schema from the models, so model and migration must agree; `alembic check`
   proves they do).
7. For a **data** migration, also reconcile on a populated scratch copy: snapshot before, `upgrade`, compare (row counts,
   totals, ledger sums per dealer, payments, every copied reference), `downgrade`, compare with the snapshot, `upgrade`
   again and compare (deterministic). The 2026-12-09 migrations were reconciled this way (34 checks, all passed); see
   [TESTING_AND_QA.md](TESTING_AND_QA.md).
8. Before applying to a real database: stop the backend, `python -m tools.release_check backup --label <title>` (it proves the copy by restoring
   it), then upgrade and `reconcile`. Way back: `alembic downgrade <rev>` when the downgrade keeps everything, else the restored backup in a
   new database.

To point any Alembic command at a scratch database without touching `.env`:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://user@localhost:5432/scratch"
.\.venv\Scripts\python.exe -m alembic upgrade head
Remove-Item Env:DATABASE_URL
```

## 9. Moving an ERP from SQLite to PostgreSQL (temporary)

Owner, 2026-12-30. `backend/tools/sqlite_move.py` and its tests are an **emergency facility, not a part of the ERP**; the ERP does not use them.
They are deleted when the owner no longer wants a way back. The last version that knows SQLite is the Git tag
**`release-2026-12-30-last-sqlite`** (`master` `8ae2e1b`).

**There** (each ERP on its own; ✋ each needs the owner's approval; from `backend/`, with the ERP stopped):

1. A copy of the settings, the uploaded files and the SQLite file into `backend/backups/`; the SQLite file stays where it is, write-protected.
2. The old version's database must be at revision `e2b7f4c9a1d6`; the tool refuses another one.
3. `python -m tools.database setup --name <name> --env .env --only-user`, then
   `python -m tools.sqlite_move to-postgres --sqlite silvix.db --server <administrator's address> --into <name> --owner <name>`.
   It holds the file so that nobody can write, makes the tables with the ERP's own migrations, copies every record with its id, sets
   the next numbers, and **compares every value of every record both ways**, then record counts, control totals, links and next numbers. One
   difference: the new database is removed and nothing has changed.
4. Start the ERP and look at the screens. The uploaded files are not touched: they are not in the database.

Kept exactly: ids, document and Tag Numbers, next numbers, branches, users with their passwords and rights, settings, GST, history, times, and
every figure to its last decimal. One visible difference: in grouped tables "Not set" now stands last instead of first, as in every other list.

**Back, in an emergency, with everything entered since** (✋): stop the ERP;
`python -m tools.sqlite_move to-sqlite --database <address> --original <the protected file> --out <new file>.db`. The protected file is not
changed. The new file has every record of PostgreSQL, compared again value by value; it is opened with the version of the tag above, which
goes on with the next numbers. A database whose tables are newer than `e2b7f4c9a1d6` first needs `alembic downgrade e2b7f4c9a1d6`, which refuses
when it would lose a record. **So the way back ends with the first update that the old version cannot hold.** After that the ways back are the backups
and `alembic downgrade` on PostgreSQL ([SERVER.md §3](SERVER.md)).

Rehearsed with copies of both ERPs on 2026-12-30: every record the same, both ways; purchases, tagging, bills, a cancellation, an order with
its advance and an expense entered after the move were in the file that came back, and the old version made the next bill with the next number.
