# Phase 3 Improvements: delivery report (2026-12-09)

Branch `feature/phase3-improvements`, created from `c87c918` (the Phase 2 tip, PR #3). **Released 2026-12-09 on the owner's
approval:** the owner's `silvix.db` was migrated to `b8d4f0e2c6a3` after a verified backup (`backend/backups/silvix-before-phase3-20261209-135113.db`; §4), and
the work was committed in three commits and pushed. The pull request targets `feature/purchase-improvements-2` and is not
merged.

## 1. Status per requirement

| # | Requirement | Status |
|---|---|---|
| 1 | "Rate not set" chip (full and compact) and the dashboard rate strip open Silver Rate | Done |
| 2 | Menu "Rates → Silver Rate"; Rate History (From, To, Purity default 99.9, Search, Reset; Date and Rate per gram, newest first; date-range validation; Excel of the applied filters) on the existing history API | Done |
| 3–4 | No change; Bill Adjust Type kept | No change, as instructed |
| 5 | "Receipt No" shown as **Purchase ID** in screens and messages, "Earlier Purchase ID", database ids called "internal record". Columns and API unchanged | Done |
| 6 | Address optional on Add and Modify Customer; Pincode mandatory | Done |
| 7 | Unique customer mobile: normalised comparison; active and inactive reserve; soft-deleted free; debounced check that ignores outdated answers; the holder named only with `customer:read`; database unique index; migration stops on duplicates, no merge | Done (migration `a7c3e9d1b5f2`) |
| 8 | Type-ahead on the six fields only: from 5 characters, case-insensitive contains, at most 10, debounced, outdated answers ignored, keyboard and mouse, no auto-select. Add Product offers only posted purchases with pieces left; checked again when tagging | Done |
| 9 | MC shown as **Purchase MC**; **Sale MC** required > 0, MC Type /gm × weight or /pcs flat; internal `net_sale_mc`; no Net Sale MC field or calculator; legacy pieces 0 → "Not Set"; shown in Tag, Multi-tag, Inventory List, asset details (and print), Excel. After the review: also required on a new **Non-Tag (direct) entry**; Net M.C / Net MC labels restored | Done (migration `b8d4f0e2c6a3`, no further column) |
| 10 | Category / Subcategory / Section per piece, default from the line, all required, Subcategory must belong to the Category, Category change clears an incompatible Subcategory, backend validation, Tag Number from the piece's Subcategory, line unchanged, Section amendment moves only pieces still in the old Section | Done (the amendment rule already held; a test now proves it) |
| 11 | Action dropdown Tag / Multi-tag; one row of common details with Number of Pieces and Weight per Piece; count and weight validation; one atomic request through the existing tagging service and idempotency; success message with the count; refresh. After the review: **Piece lines too** (the existing quantity request; Piece Rate kept; no MC) | Done |
| 12 | Dashboard: rate strip (clickable, "Rate Not Set", no earlier-day rate, reduced motion respected), period selector (Today, Yesterday, This Week, This Month, Custom, Refresh), Sales / Estimation / Exchange layout "Available once Sales is built", purchases, stock and **Indicative Stock Metal Value**, Expected MC Markup, 30-day rate trend with a labelled Estimate; one read-only endpoint | Done |

**Release review (owner, 2026-12-09)** settled the earlier open choices; all are recorded in DECISION_LOG:
- Piece-based pieces keep the Piece Rate and need no Sale MC.
- Multi-tag now covers Piece lines through the existing quantity request. There was no technical limitation, so no
  workaround or schema change.
- Sale MC is required on new Non-Tag entries.
- "Net Purchase MC" was reverted to the original "Net M.C" / "Net MC".
- The stock figure is labelled **Indicative Stock Metal Value**, with the disclaimer that it is not an accounting value,
  selling price or profit.
- The Estimate stays a 7-day straight line.

**MC Type decision (owner, final, 2026-12-09):** Purchase MC and Sale MC always share the one existing MC Type. There is no
separate Sale MC Type, dropdown, field, column or migration; the idea of an independent Sale MC Type is withdrawn.
- What the existing code does for `%`:
  - Purchases have only flat and per-gram MC.
  - Tagging accepts only `/gm` and `/pcs`.
  - The direct entry offers `%`, but its Purchase MC amount (Net M.C) is typed by hand.
  - So no existing calculation says what `%` is a percentage of.
- Therefore, for `%`:
  - The Sale MC percentage is kept and shown as entered ("12.00 %").
  - Its amount is unavailable before Sales (stored 0).
  - The piece is left out of Expected MC Markup, and the dashboard says how many such pieces there are.
- `/gm` (Sale MC × net weight) and `/pcs` (flat) are unchanged. The Sale MC input on the direct entry shows the shared
  MC Type after the number; it is not a second choice.
- Pieces bought at a Piece Rate have no making charges. They are now outside Expected MC Markup instead of being counted as
  "no Sale MC".
- Frontend and backend agree: the frontend calculates no Sale MC amount; it shows the rate with the MC Type
  (`saleMcText`), mirrors the required > 0 rule (`saleMcProblem`, `nonTagErrors`), and words the dashboard note from the
  server's counts (`markupNote`).

## 2. Files by feature

- **Rates (1–2):** `components/LiveRateWidget.tsx`, `components/navigation/navConfig.tsx`, `features/metal-rates/api.ts`,
  `RateEntryPage.tsx`, new `RateHistory.tsx`, `rateHistoryRules.ts`; test `rateHistory.test.ts`.
- **Purchase ID wording (5):** `inventory/AssetDetails.tsx`, `InventoryListPage.tsx`, `ReceiptTaggingPage.tsx`,
  `tagOperations.ts`, `purchases/PurchaseFormPage.tsx`, `PurchaseListPage.tsx`, `cancelPurchase.tsx`; backend messages in
  `inventory/service.py`, `inventory/tagging.py`, `purchases/lifecycle.py`, `rbac/permissions.py`, router docstrings.
- **Customers (6–7):** new `customers/mobile.py`; `customers/models.py`, `schemas.py`, `service.py`, `router.py`; migration
  `a7c3e9d1b5f2`; frontend `CustomerFormPage.tsx`, `customers/api.ts`, new `customers/mobile.ts`, `core/useDebouncedValue.ts`;
  tests `test_customer_mobile.py`, `customerMobile.test.ts`, `test_qa_regressions.py` (address no longer required).
- **Type-ahead (8):** new `components/TypeAheadInput.tsx`, `core/typeAhead.ts`; fetchers in customers, dealers, inventory and
  purchases `api.ts`; the four list pages and `ReceiptTaggingPage.tsx`; backend `tagging.receipt_suggestions`,
  `GET /inventory/receipt-suggestions`; tests `test_type_ahead.py`, `typeAhead.test.ts`.
- **Tagging (9–11):** `inventory/models.py`, `schemas.py`, `tagging.py`; migration `b8d4f0e2c6a3`; frontend
  `ReceiptTaggingPage.tsx`, new `tagRows.ts`, `InventoryListPage.tsx`, `AssetDetails.tsx`, `InventoryFormPage.tsx` (labels),
  `inventory/api.ts`; tests `test_tagging_phase3.py`, `tagRows.test.ts`, and `sale_mc` added to the tagging payloads of ten
  existing test files.
- **Dashboard (12):** new `backend/app/modules/dashboard/` (schemas, service, router), `app/main.py`; frontend
  `dashboard/DashboardPage.tsx`, new `dashboard/api.ts`, `dashboardRules.ts`; tests `test_dashboard.py`, `dashboard.test.ts`.
- **Docs:** CLAUDE.md, PROJECT_STATUS, DECISION_LOG, BUSINESS_RULES, DATABASE_AND_MIGRATIONS, TESTING_AND_QA,
  PURCHASE_MODULE, this report.

## 3. API changes

| Endpoint | Change |
|---|---|
| `GET /customers/mobile-check?mobile=&exclude_id=` | New. `{normalized, available, customer}`; `customer` only for users with `customer:read`. Needs `customer:read`, `:create` or `:update` |
| `POST /customers`, `PUT /customers/{id}` | `address` optional; a duplicate mobile gives 409 `{field: "mobile", customer_id}` |
| `GET /inventory/receipt-suggestions?q=&limit=` | New (≥ 5 characters, limit ≤ 10). Posted purchases with pieces left to tag |
| `POST /inventory/tag` | Each item needs `sale_mc` > 0 (gm lines); optional `category_id`, `subcategory_id`, `section_id` per item (gm) or on the request (Piece lines) |
| `GET /inventory`, `GET /inventory/{id}` | New field `sale_mc` (`net_sale_mc` is not exposed) |
| `GET /dashboard/summary?date_from=&date_to=` | New, read-only; sections null without the matching permission |

## 4. Migrations

`a7c3e9d1b5f2` (customer mobile, down `f6d2b8e4a7c1`) and `b8d4f0e2c6a3` (Sale MC, down `a7c3e9d1b5f2`). Both additive and
reversible; details in [DATABASE_AND_MIGRATIONS.md §5](../DATABASE_AND_MIGRATIONS.md#5-migration-chain).

**Reconciliation (2026-12-09):**
- Fresh database: upgrade to head, `alembic check` clean, downgrade to `f6d2b8e4a7c1`, upgrade again, integrity and foreign
  keys clean; one head.
- **Read-only copy of the owner's database** (copied with SQLite's backup API; the original's checksum is identical before
  and after): no duplicate mobiles; upgrade keeps every customer, product, purchase and ledger count and total; every
  customer gets its normalised mobile; every existing piece gets Sale MC 0; downgrade restores the earlier schema with equal
  data; re-upgrade gives the same result; integrity and foreign keys clean.
- `test_customer_mobile.py` also runs the mobile migration on test copies (backfill, round trip, and the stop on duplicates).
- **The owner's database, migrated 2026-12-09** (owner's approval):
  - Before: revision `f6d2b8e4a7c1`; an exclusive lock was taken and released (no write in progress); no duplicate
    normalised mobiles among the 2 customers.
  - Backup `backend/backups/silvix-before-phase3-20261209-135113.db` was made with SQLite's backup API and set read-only. Its contents equal the original
    (every table's rows by hash, totals, integrity, revision). A restored copy also equals the original. The Phase 2
    backup is kept. `backups/` and `*.db` are git-ignored.
  - Applied `a7c3e9d1b5f2`, then `b8d4f0e2c6a3`. Now at head `b8d4f0e2c6a3`, and `alembic check` is clean.
  - After: every pre-existing table's rows are identical. Purchase totals, payments, ledger sums, per-dealer ledger
    balances (dealer master rows unchanged) and Tag Numbers are unchanged. Integrity is `ok` with 0 foreign-key problems.
    Both mobiles are normalised to 10 digits under the partial unique index. The 4 existing pieces have Sale MC 0, shown
    "Not Set".
  - The API, run in-process on a copy of the migrated file, answered the inventory, asset, customer, purchase, dealer,
    dashboard, mobile-check and rate endpoints.- **Repeated after the review** on a new read-only copy, with a wider snapshot:
  - Upgrade, downgrade and re-upgrade each leave every pre-existing table's rows identical by hash, over the columns that
    existed before. The owner's copy holds 2 customers, 4 products, 2 purchases, 3 payments and 1 ledger entry.
  - Purchase totals, payment sums, ledger value and metal sums, and the Tag Number digest are unchanged.
  - The re-upgrade is identical to the first upgrade.
  - Integrity is `ok` and there are 0 foreign-key problems.
  - All 4 products get Sale MC 0. Both customers get a 10-digit normalised mobile.
  - A probe on a throw-away copy: a duplicate active mobile is refused by the unique index; a soft-deleted one is accepted.
  - The owner's file checksum is unchanged (`b7645deb74e4689b`).

## 5. Test results (macOS, scratch databases only)

- Backend: **733 passed, 1 skipped** after the final MC Type decision (731 after the review, 723 before it; the skip is the
  PostgreSQL-only test); baseline before Phase 3 was 669 passed, 1 skipped.
- Frontend: **183 passed** after the final MC Type decision (182 after the review, 180 before; baseline 157);
  `tsc --noEmit` clean; production build passes.
- Tests added at the review:
  - Piece-line Multi-tag: one request, Piece Rate kept, over-pending refused, idempotent retry, unique Tag Numbers.
  - Direct-entry Sale MC: required, and `/gm` / `/pcs` / `%` amounts.
  - Historical Sale MC stays 0.
  - The `%` piece is left out of the markup.
  - Every type-ahead source refuses users without the list's read permission.
  - The Rate History workbook is real, newest first.
  - The frontend mirror of the direct-entry Sale MC rule.
- Tests added for the MC Type decision:
  - Markup with direct entries in all three MC Types: `/gm` and `/pcs` included, `%` disclosed.
  - Piece-Rate pieces outside the markup.
  - Tagging still refuses `%`.
  - The dashboard note text (`markupNote`) and the "12.00 %" display.
- Manual UI check on a scratch database (port 8001, never the owner's): dashboard empty and with data (figures matched a hand
  calculation: markup ₹246.00, stock value ₹14,041.80), Rate History, Purchase ID type-ahead, Action dropdown, Multi-tag
  (over-weight refused, Category change clears Subcategory, 4 pieces saved in one request with the piece's own Tag prefix),
  Tag with per-piece columns, Inventory List Purchase MC / Sale MC, duplicate mobile in another format, optional Address.
- Manual re-check after the review (same scratch database, API restarted with the new code):
  - Non-Tag Entry shows "Net M.C" and a required "Sale MC". An empty save is refused on Sale MC; the API refuses Sale MC 0.
  - A direct entry saved with Sale MC 12 shows Purchase MC, Net MC and Sale MC on its details page.
  - Dashboard reads "Indicative Stock Metal Value" with the disclaimer. Its figures match a hand calculation:
    - value ₹14,041.80 + 4.000 g × ₹234.03 = ₹14,977.92;
    - markup ₹246.00 + (12 × 4.000 − 32) = ₹262.00.
  - Piece-line Multi-tag: 6 of 5 pending refused; 3 saved in one request as QAP-PC-000008…10; pending 2; the line value
    stays ₹600.
- Manual check after the MC Type decision (API restarted with the new code):
  - The Sale MC input shows "/gm" after the number and changes to "%" when MC Type is set to `%`.
  - A `%` direct entry (MC 6 %, Net M.C ₹40, Sale MC 12) saves and shows "12.00 %" on its details page.
  - The markup stays ₹262.00 over 7 pieces; the dashboard counts 1 `%` piece as left out.
  - The 3 Piece-Rate pieces are no longer counted as "no Sale MC".

## 6. Dashboard metric definitions

See [BUSINESS_RULES.md §10](../BUSINESS_RULES.md#10-metal-rates-and-purity) ("Dashboard").

## 7. Risks

- `a7c3e9d1b5f2` stops on any database that already holds duplicate mobiles (by design); those customers must be corrected
  by hand first.
- An unconfirmed tagging request saved in a browser tab **before** this change has no Sale MC and would now be refused if
  retried. Finish or resolve open tagging before deploying.
- The Tag dialog is wider (three more columns); on small screens the table scrolls sideways.
- MC Type `%` pieces have no Sale MC amount until Sales defines the percentage's basis. They are left out of Expected MC
  Markup and disclosed on the dashboard.
- **Known limitation, future enhancement (owner 2026-12-09):** the stock value relies on Less Wt to exclude stones on
  direct entries. Tagged pieces have no Less Wt, so any stone included in a tagged piece's gross weight is valued as
  silver. The owner's data has no stone weights today. Separate stone / non-metal weight handling comes later.
- Products' `inward_date` uses the server's local date (existing behaviour); "tagged in period" follows it.
- The branch stacks on PR #3 (and its base); see §9.

## 8. Proposed commits (explicit paths, no `git add -A`)

1. `feat(backend): Phase 3 customers, type-ahead, Sale MC, per-piece classification, dashboard`: `backend/app/**` changes,
   the two migrations and the backend tests.
2. `feat(frontend): Phase 3 rates, Purchase ID wording, type-ahead, tagging, dashboard`: `frontend/src/**`,
   `frontend/tests/**`, `frontend/package.json`.
3. `docs: Phase 3 status, rules, migrations and report`: CLAUDE.md and `docs/**`.

Several frontend files serve more than one item, so commits by area are used instead of one commit per item.

## 9. Branch and pull request

`feature/phase3-improvements` contains PR #3's commits. Until PR #3 is merged, a pull request should target
`feature/purchase-improvements-2` (so it shows only Phase 3) and be retargeted to `feature/purchase-settlement-manual-qa`
after PR #3 merges.
