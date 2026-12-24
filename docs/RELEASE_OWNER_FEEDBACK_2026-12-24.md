# Release plan: owner feedback 2026-12-24 (Mayuri 360, Non-Tag Entry, Sales pricing)

Status: **released 2026-12-24** (release PR #58, `master` `5c22ff7`; record in PROJECT_STATUS). Prepared as below. Release code: the integration branch at `dd5a96a` (PR #56 merged
with a merge commit; its tree is identical to the CI-tested PR head `8a7b2bb`). The release PR merges the integration
branch into `master`. Nothing here has been done on the shop computer yet.

## 1. What is released

- **Menus and branding (Batch 1)**: Coupon Report under Reports → Coupons; Coupon Code and Coupon Redemptions under
  Settings → Coupons; Find Coupon a popup (old links kept); the empty Utility menu removed. The software is named
  **Mayuri 360** (M360 in the top bar beside the shop logo); the sign-in page shows the Bill Print logo, Mayuri 360 and
  the tagline in Cinzel Decorative (self-hosted font file, no package); smaller dashboard figure cards.
- **Non-Tag Entry from Add Sale (Batch 2)**: Settings → Sales Configuration "Allow Non-Tag Entry from Add Sale",
  **off by default** (no row until it is saved).
- **Editable Sale MC and Sale Value (Batch 3)** in Add Sale and Sale Edit, for that sale only.
- **Non-Tag Entry Pricing: Weight (default) or Piece Rate**, with typed Purchase Value and Sale Value (totals of the
  entry); asset edit of a Piece Rate entry.
- **A Piece item's purchase price is cost**: hidden from users without `sale:view_cost` everywhere in Inventory.
- Test-only: deterministic order in the WhatsApp number history test.

**No migration** (head `b8e4d1f6a3c7`, the shop database's revision), **no new permission**, no role change, no
`pip` or `npm` install (`requirements.txt` unchanged; `package.json` changes only the test list). Existing records are
not changed: existing Non-Tag entries stay Weight entries; saved bills keep their prices.

## 2. Checks already done

- CI on the PR head `8a7b2bb`: backend 1,830 passed, 4 skipped; PostgreSQL job 513 passed, 3 skipped; frontend 430
  passed and build. Post-merge CI on `dd5a96a` (run 51557957273): the same, backend 1,830 / PostgreSQL 513 /
  frontend 430 passed, build passed.
- `alembic heads` = `b8e4d1f6a3c7` (one head); no file under `backend/alembic` changed since the last release.
- Shop computer, read only (2026-12-24): main checkout clean on the integration branch at `1f4ca01`; `silvix.db` at
  `b8e4d1f6a3c7`; `backend/.env` has `APP_NAME=Silvix` and no WhatsApp keys (sending off).
- Owner acceptance on a scratch copy of a synthetic database (API :8011, UI :5183): sign-in branding with the real
  logo, a reconciled Sale Edit, Piece Rate Non-Tag Entry standalone and from Add Sale (bill line filled in), asset edit.

## 3. Production steps (after approval)

1. **Pre-checks**: release PR merged into `master` with green CI; main checkout clean on the integration branch at
   `1f4ca01`; note the running app's task ids; nobody using the shop app.
2. **Stop the application** (API :8000, frontend :5173) so nothing writes during the backup and update.
3. **Backup**: `sqlite3 backend/silvix.db ".backup backend/backups/silvix-before-owner-feedback-<YYYYMMDD-HHMMSS>.db"`;
   make it read-only; `PRAGMA integrity_check` = ok; restore it to a scratch file and compare every table with the live
   file (identical); record size and checksum.
4. **Snapshot** the reconciliation figures (§4) from the live file.
5. **Update the code**: in the main checkout, `git fetch` and fast-forward the integration branch to `dd5a96a`
   (`git merge --ff-only`); no `npm` or `pip` install.
6. **Database**: `alembic current` = `b8e4d1f6a3c7 (head)`; `alembic heads` one head; `alembic check` no new
   operations. **No `alembic upgrade`** and no seed step is run.
7. **APP_NAME** (owner-proposed): in `backend/.env` change only `APP_NAME=Silvix` to `APP_NAME="Mayuri 360"` (quoted:
   it has a space). Nothing else in `.env` is touched; no secret is read out or changed. It renames only the API docs
   title and the `/api/health` response, and the WhatsApp fallback shop name, used only when the Bill Print company name is
   blank. The **legal shop identity stays as configured**: Bill Print Configuration company name "Sree Mayuri Silver
   Jewellery", address and GSTIN, printed on bills and invoices, are database settings and are not changed.
8. **Restart** the application with the commands in [DEVELOPMENT_WORKFLOW §9](DEVELOPMENT_WORKFLOW.md); `GET /api/health`
   shows `"app": "Mayuri 360"`; read-only smoke tests (§5); reconcile (§4).
9. Record the release in PROJECT_STATUS (backup name, revision, figures, smoke results) in a docs PR.

## 4. Reconciliation (live file, before vs after)

- Integrity and foreign-key checks clean; `alembic current` unchanged at `b8e4d1f6a3c7`.
- Every table identical row by row, except `audit_logs` (+ the smoke-test login rows only) and the refresh-token / login
  bookkeeping a sign-in writes.
- `permissions`, `role_permissions`, `user_permissions` identical (no new code, no grant).
- `print_settings` identical: no `sales_config` row (Non-Tag Entry from Add Sale stays off); the sale invoice company
  name, address, GSTIN and logo unchanged.
- `whatsapp_settings` unchanged (no row: sending off).
- Figures unchanged: pieces and grams in stock, active sales and bill totals, sale payments, order advances, customer
  and dealer ledger totals, metal stock, Day Book and Profit & Loss for the current month.

## 5. Smoke tests (read-only; write nothing but the login audit row)

Sign-in page: logo, Mayuri 360 and the tagline centred in the green panel, in Cinzel Decorative; top bar M360 beside the
logo. Dashboard (smaller figure cards). Reports → Coupons and Settings → Coupons (Find Coupon popup opens and closes);
no Utility menu. Settings → Sales Configuration shows the option **off** (not saved). Add Sale opens with the Non-Tag
Entry button disabled (not saved). Non-Tag Entry shows Pricing = Weight with the usual fields, and Piece Rate shows Pcs, Purchase
Value and Sale Value (not saved). Inventory List and an asset's details (a Piece item's price shown to the Admin). A
saved bill and its invoice print unchanged (shop name and GSTIN as before). Sale Edit opens (not saved). Settings →
WhatsApp Integration **Not configured**, sending off. Day Book, Profit & Loss, Product Orders, Purchases, Tag Print
settings as before.

## 6. Recovery

- **Code** (any doubt): stop the application; in the main checkout check out `1f4ca01`; set `APP_NAME=Silvix` back
  in `backend/.env`; restart. No database step is needed (no migration).
- **Database**: only if a reconciliation difference is found, restore the §3 backup over `backend/silvix.db` (owner
  approval, as CLAUDE.md requires) and verify the §4 figures against the snapshot.
- Keep the backup and every earlier backup in `backend/backups/`; nothing is deleted.

## 7. Not in this release

WhatsApp sending (stays off; no `.env` WhatsApp values, Playwright not installed), any Zinger import, the Node.js 20
action warnings, the stale Non-Tag purity message (backlog), GST changes (wait for the accountant).
