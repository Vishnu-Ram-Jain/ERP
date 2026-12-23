# Release plan: WhatsApp invoice sending and Savings Scheme (2026-12-24)

**Status: released 2026-12-24** (owner: "Approve the release"). Release PR #53 → `master` `95316f5`; the shop
database migrated to `b8e4d1f6a3c7` with backup `backend/backups/silvix-before-whatsapp-savings-scheme-20261224-024939.db`;
reconciliation and smoke tests as planned (results: the release entry in [PROJECT_STATUS](PROJECT_STATUS.md)). Zinger scheme data, live WhatsApp sending and the Playwright install are
**not** part of this release.

## 1. What is released

| Item | Detail |
|---|---|
| Code | Integration branch `feature/purchase-settlement-manual-qa` at `c4957e5` → `master` (release PR). Since the last release (PR #47, `b8a94e3`) it holds only PR #48 and #49 (WhatsApp, ERP-DEV-097), PR #50 (Savings Scheme, merge `9745e67`) and PR #51 (test-only Tag Printing fix, merge `c4957e5`) |
| Migrations | `c4e7a1d9b2f6` (shop database now) → `e5a2c8f1d7b3` (WhatsApp) → `e5b9c2d7f1a4` → `f7d3a8c5e2b9` → `b8e4d1f6a3c7` (Savings Scheme). One head. Additive: 17 new tables, `sales.scheme_paid` (default 0), `product_order_payments.disbursement_entry_id` (empty) |
| Permissions | 23 new (4 WhatsApp, 19 Savings Scheme incl. `report:scheme`), added by the seed's permission step; **granted to no role or user** (Admin is superuser). Granting them to employees is a separate owner decision |
| Dependency | `playwright==1.66.1` is in `backend/requirements.txt` for WhatsApp PDFs only. It is imported only when a PDF is rendered, so the application runs without it. **Not installed in this release** (needed only for WhatsApp go-live, separate approval) |
| Frontend | No new npm dependency (`package-lock.json` unchanged); the running Vite server reloads the new code |

## 2. Dry run (done 2026-12-24 on a read-only copy of the shop database, release code `c4957e5`)

- Upgrade `c4e7a1d9b2f6` → `b8e4d1f6a3c7` passes; `alembic check`: no model drift; `PRAGMA integrity_check` ok; foreign-key check clean.
- All 84 existing business tables identical row by row on their existing columns; changed only as planned: `alembic_version`, `permissions` (76 → 99), the two new columns (all 7 sales `scheme_paid = 0`, all 4 order payments `disbursement_entry_id` empty), 17 new empty tables.
- Headline figures unchanged: 22 pieces / 104.000 g in stock; 6 active sales, bill total ₹25,273.81; 13 sale payments, ₹22,186.68; 5 customers; 10 customer ledger entries.
- Downgrade to `c4e7a1d9b2f6` restores the original schema exactly (all tables, columns, keys, indexes, triggers) and every row, except that the `report:scheme` permission row stays (added by the seed in Batch D, not by a migration; granted to nobody; harmless to the old code).

## 3. Production steps (after approval)

1. **Pre-checks**: release PR merged into `master` with green CI; main checkout clean on the integration branch (`b570a9b` now); note the running app's task ids; nobody using the shop app.
2. **Stop the application** (API :8000, frontend :5173) so nothing writes during the backup and migration.
3. **Backup**: `sqlite3 backend/silvix.db ".backup backend/backups/silvix-before-whatsapp-savings-scheme-<YYYYMMDD-HHMMSS>.db"`; make it read-only; `PRAGMA integrity_check` = ok; restore it to a scratch file and compare every table with the live file (must be identical); record size and checksum.
4. **Snapshot** the reconciliation figures (§4) from the live file before migrating.
5. **Update the code**: in the main checkout, `git fetch` and fast-forward the integration branch to `c4957e5` (`git merge --ff-only`); no `npm` or `pip` install.
6. **Migrate**: `alembic upgrade head`; `alembic current` = `b8e4d1f6a3c7 (head)`; `alembic heads` = one head; `alembic check` = no new operations.
7. **Permissions**: run only the seed's permission step (`_seed_permissions`), as at the previous release; confirm 23 codes added and no role / user grant created.
8. **Reconcile** (§4). Any unexplained difference: stop and recover (§6).
9. **Restart** the application with the commands in [DEVELOPMENT_WORKFLOW §9](DEVELOPMENT_WORKFLOW.md); read-only smoke tests (§5).
10. Record the release in PROJECT_STATUS (backup name, revisions, figures, smoke results) in a docs PR.

## 4. Reconciliation (live file, before vs after)

- Integrity and foreign-key checks clean; one head; no model drift.
- Every pre-existing table identical row by row on its existing columns, except `alembic_version` and `permissions` (+23 exactly, the codes listed in §1).
- New columns: `sales.scheme_paid` = 0 on every bill; `product_order_payments.disbursement_entry_id` empty on every row.
- The 17 new tables empty; `whatsapp_settings` has no row (sending off by default).
- Figures unchanged: pieces and grams in stock, active sales and bill totals, sale payments, order advances, customer and dealer ledger totals, metal stock, Day Book and Profit & Loss for the current month.
- `role_permissions` and `user_permissions` unchanged (no automatic grants).

## 5. Smoke tests (read-only; write nothing but the login audit row)

Login; Dashboard (including the Savings Scheme tab, empty); Sales list and a saved bill (Print and the invoice unchanged,
no Chit line); Add Sale opens (not saved); Customer profile tabs (Savings Scheme, WhatsApp); Savings Scheme → Customer
Savings, Scheme Types (empty); scheme reports (empty) and Scheme Liability; Settings → WhatsApp Integration shows **Not
configured** and sending off; Sales → WhatsApp History (empty); Day Book, Profit & Loss, Product Orders, Inventory,
Purchases, Tag Print settings as before. No scheme type, chit, payment or WhatsApp message is created.

## 6. Recovery

- **Primary (any doubt)**: stop the application; restore the §3 backup over `backend/silvix.db` (owner approval, as
  CLAUDE.md requires); check out `b570a9b` in the main checkout; restart; verify `alembic current` = `c4e7a1d9b2f6` and
  the §4 figures against the pre-release snapshot.
- **Alternative (only before any scheme or WhatsApp record exists)**: `alembic downgrade c4e7a1d9b2f6` (each downgrade
  refuses once its records exist, so no data can be dropped), then check out `b570a9b`. Leaves the unused
  `report:scheme` permission row (§2).
- Keep the backup and every earlier backup in `backend/backups/`; nothing is deleted.

## 7. WhatsApp stays off

Sending is off by default (`whatsapp_settings.enabled` false, no row created by the migration) and cannot be switched on
until the WhatsApp values are set in `backend/.env` (none are set on the shop PC), and a message is only sent when an
employee presses Send. The send worker starts with the API but has nothing to do. Going live needs, separately: the
owner's authorisation, the Meta setup and `.env` values ([WHATSAPP_SETUP.md](WHATSAPP_SETUP.md)), the Playwright
install, and the phase 8 live trial on the owner's own phones.

## 8. Not in this release

Zinger scheme / chit history import (separate approval); employee permission grants; GST items (ERP-DEV-050, -080,
-096); the technical backlog (Node.js 20 action warnings, test-order dependency).
