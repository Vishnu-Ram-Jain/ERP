# Architecture — Silvix ERP

The architecture as it is **in the code today** (verified 2026-12-05 against `feature/purchase-settlement-manual-qa`).

> **Section numbers cited in code.** `backend/app/modules/purchases/lifecycle.py` cites "docs/ARCHITECTURE.md §11.13" and
> `backend/tests/test_duplicate_invoice.py` cites "§12.1". Those sections are in the original planning document, now at
> [history/ARCHITECTURE_PLAN_AND_PHASES.md](history/ARCHITECTURE_PLAN_AND_PHASES.md) with the same numbers. That file also
> keeps the phase-by-phase build history.

## 1. Overview: a modular monolith

One FastAPI application and one React single-page application. They share one database (SQLite locally; the code is written
so it can also run on PostgreSQL). The domain modules are separate Python packages and frontend feature folders that share the
same foundations.

```mermaid
flowchart TB
    subgraph Browser
      SPA["React SPA (Vite dev server 127.0.0.1:5173)<br/>features/* pages · TanStack Query · axios"]
    end
    SPA -- "/api/* (Vite proxy) · JSON · Bearer JWT" --> API
    subgraph Backend["FastAPI app (backend/app/main.py) · uvicorn :8000"]
      API["Routers (modules/*/router.py)<br/>require_permission(...)"] --> SVC["Services (service.py · lifecycle.py · pricing.py · ledger.py)<br/>business rules, validation, locking, audit"]
      SVC --> ORM["SQLAlchemy async models (models.py)"]
      CORE["core: config · database · security · exceptions · uploads"]
      COMMON["common: money · locking · list_query · references · types"]
      AUTH["auth · rbac · audit"]
    end
    ORM --> DB[("SQLite backend/silvix.db<br/>(PostgreSQL-capable)")]
    SVC --> FILES[("Private storage backend/storage/<br/>served only via authed endpoints")]
```

## 2. Backend

### 2.1 Layout

| Path | Responsibility |
|---|---|
| `app/main.py` | Creates the app. Adds CORS and the upload size limit, registers the error handlers and includes every router under `/api` |
| `app/core/config.py` | `Settings` (pydantic-settings) read from the environment and `backend/.env`: `DATABASE_URL`, `SECRET_KEY`, token lifetimes, CORS, storage, seed admin |
| `app/core/database.py` | Async engine, `AsyncSessionLocal`, `Base` with a constraint **naming convention** (so SQLite migrations can alter constraints), `PRAGMA foreign_keys=ON` on SQLite |
| `app/core/security.py` | Argon2 password hashing; JWT access tokens (`type=access`, naming the instance and the login) and the ticket between password and code |
| `app/core/exceptions.py` | `AppError` subclasses and handlers (see §5) |
| `app/core/uploads.py` | Upload validation (checks the real bytes, re-encodes images, structural PDF check) and private storage |
| `app/common/` | `money.py` (2 dp ROUND_HALF_UP), `locking.py` (`lock_row`), `list_query.py` (search/sort/paginate), `references.py` (FK existence → 422), `types.py` (`UTCDateTime`), `models.py` (mixins), `dates.py`, `crud.py` |
| `app/auth/` | Login in two steps, renewal, logout, each person's own login ([LOGIN_SAFETY](LOGIN_SAFETY.md)); `deps.py` holds `get_current_user`, `can_sign_in` and `require_permission` |
| `app/rbac/` | `Permission`, `Role`, `User`, `role_permissions`, `user_permissions`; `permissions.py` is the permission catalogue (upserted by the seed); user management endpoints under `/rbac` |
| `app/audit/` | `AuditLog` model and `record_audit()` |
| `app/modules/<name>/` | One package per domain (below) |
| `app/seed.py` | Idempotent seed: permissions, roles, branch, admin user, lookups, taxes, GST rates, HSN codes, expense categories. No product master data (owner 2026-12-29): every shop enters its own; the tests have theirs in `tests/_product_data.py` |

Domain packages: `branches`, `customers`, `dealers` (incl. `ledger.py`), `employees`, `geo` (pincode lookup and cache),
`hsn_codes`, `inventory` (incl. `tagging.py`), `lookups`, `metal_rates`, `metal_standards`, `product_categories`,
`orders` (Product Orders: `reservations.py` reservations and readiness, `tagging.py` order acquisitions and undo, `billing.py` advance on the delivery bill; [PRODUCT_ORDERS.md](PRODUCT_ORDERS.md)), `product_labels`, `product_sections`, `product_specifications`, `product_subcategories`, `product_types`, `purchases`
(incl. `pricing.py`, `lifecycle.py`), `taxes`, `tag_print` (Tag Print Configuration, Tag Printing P3: `catalog.py` field
catalogue, approved default template, validation and warnings; immutable saved versions; independent of the Bill Print
Configuration in `print_settings`. Tag Printing P4: `labels.py` label data and print eligibility, `printing.py` print,
reprint and test-label requests with retry keys and the append-only print history. P4a: MRP from the Sale Rate
(`products.sale_price`) and the read-only item preview, sharing `labels.item_values` / `build_label` with printing).

### 2.2 Layers inside a module

| File | Rule |
|---|---|
| `router.py` | Thin HTTP layer: parameters, `Depends(require_permission(...))`, calls the service, returns the schema. No business logic |
| `schemas.py` | Pydantic request and response models. Input normalisation that must always apply lives here (e.g. `Money` inputs rounded on receipt; `invoice_no` trimmed; Cash and Carry clears the credit period in `PurchaseBase`) |
| `service.py` | Business operations. Each public function is one transaction: load (with a lock where needed) → validate → change → `record_audit` → `session.commit()` |
| `models.py` | SQLAlchemy tables with mixins `PKMixin`, `TimestampMixin`, `AuditMixin` (`created_by`/`updated_by`), `SoftDeleteMixin` (`is_deleted`/`deleted_at`) |
| Purchases only | `pricing.py` holds the pricing selectors and settlement constants; `lifecycle.py` holds status transitions, field rules, reconcile, validation and the change log |

There is **no separate repository layer**: services query SQLAlchemy directly. (The original plan listed one; it was never
built.)

### 2.3 API organisation

Every router is mounted under `/api` (`settings.api_prefix`):

| Prefix | Main endpoints | Permission codes |
|---|---|---|
| `/auth` | `POST /login` (form data), `POST /refresh`, `GET /me` | — |
| `/rbac` | permissions, roles, users (create/update logins) | `user:manage` |
| `/metal-rates` | `GET /groups`, `GET /daily`, `GET /live`, `PUT /daily`, `POST /daily/preview`, purities CRUD, `GET /history` | `metal_rate:read/manage`, `product_meta:*` |
| `/employees`, `/customers`, `/dealers` | list/detail/create/update/delete (+ active toggle) | `<entity>:read/create/update/delete`, `employee.salary:read`, `employee.bank:read` |
| `/purchases` | `GET ""` (list + page totals), `GET /{id}`, `GET /{id}/history`, `POST ""` (draft), `PUT /{id}` (draft edit), `POST /{id}/post`, `PUT /{id}/amend`, `POST /{id}/cancel`, `DELETE /{id}` (draft only), `POST/GET /{id}/image`, `GET /dealer/{dealer_id}/balance` | `purchase:read/create/update/delete/post/amend/cancel` |
| `/inventory` | list, `GET /receipt/{receipt_no}`, `POST /tag` (needs `Idempotency-Key`), `GET /tag-requests/{key}`, `GET /asset/{tag_number}`, `GET /{id}`, `POST ""` (Non-Tag Entry), `DELETE /{id}?reason=` (void) | `inventory:*` |
| `/tag-print` | `GET /config` (current saved configuration, version 0 = approved defaults never saved, plus defaults, field catalogue, warnings, provisional physical limits), `PUT /config` (Save Settings: `{base_version, config}` → new version; 409 `config_version_conflict`, 422 `field_errors`), `GET /config/defaults` (Restore Defaults preview, never saved), `GET /config/versions`, `GET /config/versions/{v}` | `tag_print_settings:manage` (versions also `tag_print_log:read`) |
| `/tag-print` (P4) | `GET /layout`, `GET /candidates?product_ids=&tag_number=` (advisory), `POST /requests` (print and/or reprint, `{config_version, product_ids, reason}`; `product_ids` are inventory item ids, `products.id`, the id the sales and inventory APIs call `product_id`; needs `Idempotency-Key`; 201 accepted, 200 + `replayed: true` + `Idempotent-Replayed` on a retry; 409 `request_key_reused`, `config_version_stale`, `tag_print_not_configured`; 422 `labels_not_printable`; 403 per label), `POST /requests/test` (one TEST ONLY label), `GET /requests`, `GET /requests/{id}`, `GET /log` | `tag_print:print`, `tag_print:reprint` (checked per label), `tag_print_log:read` |
| `/tag-print` (P4a) | `GET /preview?product_id=` or `?tag_number=` (exactly one; read-only; the Tag Number lookup includes soft-deleted items, a preview-only lookup that leaves Find the Asset unchanged; 422 `tag_number_ambiguous` when records differ only in letter case): `{product_id, tag_number, status, printable, reason, config_version, fields: {key: {value, reason}} for every catalogue field, label: {values, suppressed}}` with the current saved configuration; records nothing | **both** `tag_print_settings:manage` and `inventory:read` (a local ALL-permissions check, `require_all_permissions`; 403 lists `details.missing_permissions`) |
| `/product-types`, `/product-categories`, `/product-subcategories`, `/product-specifications`, `/product-sections`, `/product-labels`, `/metal-standards`, `/hsn-codes`, `/taxes` | master data | `product_meta:read/manage` |
| `/lookups`, `/geo`, `/branches` | dropdown master data, pincode lookup, branches | `lookup:manage`, `branch:read`, … |

Interactive API documentation: `http://127.0.0.1:8000/docs` (FastAPI Swagger UI) while the backend runs.

List endpoints share `common/list_query.ListParams` (`search`, `sort_by`, `sort_dir`, `page`, `page_size ≤ 2000`), plus
module filters. `sort_by` resolves to the list's columns, then its sort-only `sorts` (None refuses a cost column), then
any real column of its `model` (`tests/test_list_sorting.py` checks every screen column). Module filters, e.g. purchases: `f_receipt_no`, `f_invoice_no`, `f_dealer`, `f_status`.

### 2.4 Request flow (example: Save & Post a purchase)

```mermaid
sequenceDiagram
    participant UI as PurchaseFormPage
    participant R as purchases/router.py
    participant S as purchases/service.py
    participant L as lifecycle.py / pricing.py
    participant G as dealers/ledger.py
    participant DB as Database
    UI->>R: PUT /api/purchases/{id} (save draft), then POST /api/purchases/{id}/post
    R->>R: require_permission("purchase:post") → 403 permission_denied if missing
    R->>S: post_purchase(id, actor, branch_code)
    S->>DB: lock purchase row (lifecycle.load for_update)
    S->>L: ensure_can("post"), validate_for_posting (posted_state_problems)
    S->>DB: lock branch row (Receipt No sequence), lock dealer row (PUR-029 invoice check)
    S->>S: issue Receipt No M<FY>RMO<nnnn>; lifecycle.post (status=posted, change log)
    S->>G: ledger.sync_purchase(OP_POST) — appends an entry only for Credit purchases under the settlement rules
    S->>DB: record_audit; COMMIT (purchase + ledger + log together)
    R-->>UI: 200 PurchaseDetail (figures recomputed by the server)
```

### 2.5 Transactions, locking and concurrency

- One request is one transaction. Services call `session.commit()` once, at the end. Any exception rolls the whole operation
  back, so a refusal never leaves partial data.
- `common/locking.lock_row(session, Model, id)` runs a no-op `UPDATE` as the first statement. That takes a real write lock on
  **both** SQLite (database write lock) and PostgreSQL (row lock); `SELECT … FOR UPDATE` alone does nothing on SQLite.
- Lock order for purchases: **purchase → branch → dealer** (in full: purchase → sale bill → product order → scheme chit → scheme disbursement → stock transfer → cash transfer → branch, lowest id first → dealer or customer → metal stock, lowest id first; the Tag Number counter, then GST month, credit record and number series last). Tagging, voiding, amendment and cancellation of one purchase all
  serialise on the purchase lock.
- A lock wait that times out (SQLite "database is locked"; PostgreSQL 55P03/40P01/40001) returns **503 `database_busy`**
  ("Nothing was saved. Please try again"), with `Retry-After: 2`.
- Concurrency tests: `test_purchase_concurrency.py`, `test_inventory_void_concurrency.py`, plus concurrent-request cases in
  `test_duplicate_invoice.py` and `test_gm_weight_limit.py`. PostgreSQL-only variants run only when `TEST_POSTGRES_URL` is set.
- Tag Print Configuration (`tag_print`) takes no lock: each save inserts a new row `base_version + 1` into
  `tag_print_config_versions` (unique `version`, check `base_version = version - 1`). Two saves from the same base: one wins,
  the other gets 409 `config_version_conflict` (stale base, or the unique version on a race). Rows are append-only:
  triggers refuse UPDATE/DELETE (SQLite) and UPDATE/DELETE/TRUNCATE (PostgreSQL). Tests: `test_tag_print_config.py`,
  `test_tag_print_config_migration.py`.
- Tag print requests (`tag_print/printing.py`, P4) lock **purchases (ascending id) → items (ascending id)** with `lock_row`
  on `updated_at` (no value changes), then re-check the retry key, the configuration version, each item's stock status,
  the print/reprint classification and the permissions **under those locks**, and insert `tag_print_requests` +
  `tag_print_log` in the same transaction. Every stock-status change is an UPDATE of the item's row and sales, voids,
  cancellations and tagging lock the purchase first, so none can commit between the print's check and its commit
  (PostgreSQL: row locks; SQLite: the database write lock). Unique `request_key` and the partial unique index
  `uq_tag_print_log_first_print` (one `print` per item) are the final guards; a unique violation rolls back and the
  request is evaluated again. A refusal writes nothing and leaves the key unused. Tests: `test_tag_print_requests.py`
  (gated races against sale, void, purchase cancellation and other prints), `test_tag_print_requests_migration.py`.

## 3. Authentication and authorization

- **Login**: `POST /api/auth/login` (OAuth2 password form) returns an access token (default 60 min, signed with
  `SECRET_KEY`, HS256) and sets the long-lived token as a cookie; with the second step on, a ticket first. Rules, waits, second step:
  [LOGIN_SAFETY](LOGIN_SAFETY.md). The login in `login_sessions` and `can_sign_in` are checked on **every request**:
  the user must be active and not deleted, and, if linked to an employee, that employee must be active and not deleted.
- **Authorisation**: `require_permission(*codes)` allows a user who holds **any** of the codes. Admin (superuser role) holds
  `*`. Everyone else has the union of their role's permissions and their per-user grants. A refusal is
  `403 {code: "permission_denied", message, details}`. A 401 keeps FastAPI's `{detail}` shape.
- **User management rules** (`rbac/service.py`): only an Admin may assign the Admin role or edit an Admin. A non-Admin holding
  `user:manage` may grant only permissions they hold. Nobody may deactivate or re-role themselves. The last active Admin cannot
  be deactivated or demoted.
- **Frontend**: `core/auth.tsx` provides `useAuth().can(code)`. `components/ProtectedRoute.tsx` guards routes. `navConfig.tsx`
  hides menu items by permission. This is a convenience only; the server decides.
- **Tokens in the browser**: `core/api.ts` keeps the access token in memory only, adds `Authorization: Bearer …`, and on a 401
  does one shared renewal (one tab after the other) and retries. If it is refused, it redirects to `/login`.

## 4. Frontend

| Path | Responsibility |
|---|---|
| `src/main.tsx` | Providers: Ant Design `ConfigProvider` (theme), React Query, Router, Auth |
| `src/App.tsx` | All routes (`/dealers-purchase`, `/dealers-purchase/add`, `/dealers-purchase/:id/edit`, `/products/products/add`, …) |
| `src/theme.ts` | The "Dark Emerald Premium" design tokens and Ant Design theme |
| `src/core/` | `api.ts` (axios + JWT refresh + `errorMessage`), `auth.tsx`, `queryClient.ts`, `money.ts` (`roundMoney`, `moneyInput`), `protectedFiles.ts` (authenticated file downloads), `html.ts` (escaping for print output) |
| `src/components/` | `AppLayout` (shell), `navigation/*` (top mega menu, mobile drawer, menu search, `navConfig.tsx` as the single menu definition), `DataTable` (search, sort on every column, column chooser, export, infinite scroll; the "action" column first as a gear), `SortableTable` (antd Table with header sorting for fully loaded tables; `ServerPagedTable` for server-paged ones), `RowActions` (gear menu), `LookupSelect` (dropdown with "+ add"), `FailedDialog` / `failedDialogState`, `SummaryStrip`, `GoldButton`, `LiveRateWidget`, `ComingSoonPage` |
| `src/features/<module>/` | Pages, `api.ts` (typed TanStack Query hooks per endpoint) and **pure rule modules** that mirror backend rules and are unit-tested: `purchases/purchaseRules.ts`, `inventory/tagOperations.ts`, `tagQuantity.ts`, `tagWeight.ts`, `nonTagValidation.ts`, `assetDisplay.ts` |

Conventions:
- Server state goes through TanStack Query hooks in the feature's `api.ts`. Mutations invalidate the related queries.
- Forms use Ant Design inputs with component state. React Hook Form and Zod (named in the original plan) are **not** used.
- Calculations the user sees while typing (purchase line figures, Summary, Dealer CR/DR preview) are computed in the
  browser by functions that mirror the backend. The **server's figures are authoritative** and are what is stored.
- In development, Vite serves only from `frontend/` on `127.0.0.1:5173` with CORS off. It denies `.env`, `*.db` and key
  files, and proxies `/api` to `SILVIX_API` (default `http://localhost:8000`). The app is therefore same-origin.

## 5. Error handling

| Status | `code` | Raised by | Meaning |
|---|---|---|---|
| 422 | `validation_error` | `ValidationError` | Input or business-rule refusal. Field-level problems are in `details.field_errors` (e.g. `items.0.category_id`) |
| 409 | `conflict` and specific codes (`duplicate_invoice`, `tag_weight_exceeded`, `idempotency_conflict`, …) | `ConflictError` and subclasses | State conflicts: locked or posted records, over-tagging, duplicates |
| 403 | `permission_denied` | `require_permission`, `PermissionDeniedError` | Missing permission. Nothing was done |
| 404 | `not_found` | `NotFoundError` | Missing record |
| 409 | `conflict` | `integrity_error_handler` | A database constraint caught what a pre-check missed (last line of defence) |
| 503 | `database_busy` | `database_error_handler` | Lock wait timed out. Nothing saved; retry |

The body is always `{code, message, details}` (FastAPI's own 401/422 request-validation errors use `{detail}`). The frontend
shows `message` (`errorMessage()`). Specific codes open the shared **Failed** dialog: `duplicate_invoice` ("<invoice> -
Invoice Already Generated. Try Another") and `tag_weight_exceeded`.

## 6. Cross-cutting conventions

- **Money**: `Decimal` only. 2 dp ROUND_HALF_UP via `app/common/money.money()` and the `Money` input type; frontend
  `core/money.ts`. Totals are sums of already-rounded amounts.
- **Weights**: `NUMERIC(12,3)`. Purchases under the settlement rules use 3 dp ROUND_HALF_UP (`pricing.round_weight`).
  Historical purchases and the inventory module quantize with Python's default ROUND_HALF_EVEN.
- **Timestamps**: `UTCDateTime` stores UTC and always returns timezone-aware values. The UI shows local time (IST).
- **Soft delete**: business rows set `is_deleted` / `deleted_at`; queries filter them out.
- **Audit**: `record_audit(actor, action, entity_type, entity_id, before, after)` on important writes (login, rate changes,
  employee/customer/dealer/product-type writes, purchase create/update/post/amend/cancel/delete, tagging, voids). User-login
  management (`rbac/service.py`) does not write audit entries. Purchases also keep field-level history
  in `purchase_change_logs` (`GET /purchases/{id}/history`).
- **Reference validation**: `common/references.validate_references` checks new or changed FK ids after authorisation and
  gives a field-specific 422 instead of a database error.
- **Uploads**: stored under `STORAGE_DIR` (default `backend/storage/`, git-ignored). They are never served statically, only
  by authenticated endpoints. Images are re-encoded; anything not on the allow-list is rejected.
- **Identifiers**: every number comes from `instance/numbers.py` ([INSTANCES_AND_BRANCHES](INSTANCES_AND_BRANCHES.md) §2: formats, instance letter, branch number).
  Tag Number: 8 digits = a 7-digit serial of the instance's own range (Main 1000000-1999999, table `tag_number_counter`) + its Luhn check digit,
  e.g. `10000008`, issued in the creating transaction after the purchase lock (`inventory/numbering.py`, 2026-12-16).
  Tag Numbers issued before (`[Prefix]-[Purity]-[Serial]`, e.g. `SILV-925-000042`) are kept unchanged and still match exactly.
- **Table sorting and row actions (UI standard, owner 2026-12-20)**. Every table column sorts on a header click unless
  sorting would change a document (data-entry grids, the Ledger Account statement: `sorter: false` or antd's own Table).
  - A table whose rows the server pages (a list, a report's detail rows, a ledger, a long register) **sorts on the
    server**: the request carries `sort_by` (the column's key) and `sort_dir`; the server filters, sorts, then pages.
    Backend: `common/list_query` (`apply_list_query` for lists; `SortParams` + `order_for(sort, {key: expression},
    default, tiebreak)` for reports; `sort_items` for a list built in Python, e.g. balances that need the whole ledger).
    Empty values last both ways, text case-insensitive, a unique tie-break so pages never repeat or skip a row; a cost
    column maps to None without `sale:view_cost`. Frontend: `DataTable` (+ `usePaged` in reports) or
    `ServerPagedTable` with `sortParams(sort)`; never read every row to sort in the browser. Totals, running and
    stored balances are computed apart from the sort. Download Page = the page shown; Download All and "PDF of all
    rows" read every page of the same sorted request.
  - A table that holds all its rows (settings lists, report summaries, a document's lines) uses
    `components/SortableTable` `Table` (`core/tableSort.ts`: money, weights, Cr/Dr balances and dates compare by value).
  - Add a column: give it a `key` the server's sort map knows, and add the key to `tests/test_list_sorting.py`.
  - Row actions: one gear menu (`RowActions`, header `ActionHeader`), column key `"action"`, always the first column,
    kept in view; the shared tables put it there. Do not add per-screen action buttons or another menu component.

## 7. Known architectural limitations

- SQLite locks the whole database for writes. Row-level behaviour is verified by the PostgreSQL tests in CI
  ([TESTING_AND_QA.md §4](TESTING_AND_QA.md)).
- `Idempotent-Replayed` is not in CORS `expose_headers`. This matters only if the frontend is ever served from another
  origin.
- There is no CI pipeline and no Docker/deployment configuration in the repository.
- Tagging-recovery state lives in the browser's `sessionStorage`. Unresolved operations end when the tab is closed.
- The Tag Print Configuration's append-only triggers are tested live on SQLite only. On PostgreSQL they are verified
  statically (the rendered migration SQL); the PostgreSQL-only TRUNCATE test runs only when `TEST_POSTGRES_URL` is set.
  Triggers do not stop a database owner who deliberately disables them or drops the table.
- Tag print locking (P4) is tested live on SQLite only (whole-database write lock). The PostgreSQL row-lock behaviour
  follows from the same lock order and is covered by the same gated tests when `TEST_POSTGRES_URL` is set; it has not
  been run against a live PostgreSQL server. Items with no purchase (Non-Tag Entry) are locked by item only, so a
  multi-item print and a multi-item sale sharing two such items in opposite order can deadlock on PostgreSQL: PostgreSQL
  aborts one with 503 `database_busy` and a retry with the same key is safe. Any database error other than a unique
  violation rolls the whole request back before it is reported, so nothing is kept and the key stays unused; this is
  tested offline (the real asyncpg error translation) and by injecting that PostgreSQL error into a real request on
  SQLite, plus a live SQLite lock timeout, not against a live PostgreSQL server.
- The tag-print gate (`tag_print_not_configured`) checks only that label width, height and flag split are saved; it
  cannot tell whether they are the shop's confirmed P0 measurements (any values inside the provisional limits pass).
  A server-side physical-layout confirmation must be designed and approved separately before real printing is enabled
  in P5; the frontend must not bypass the backend's print restrictions.
