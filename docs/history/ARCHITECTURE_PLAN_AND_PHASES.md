# Silvix ERP — Architecture & Implementation Plan

> **Historical document: read [../DECISION_LOG.md](../DECISION_LOG.md) and [../PROJECT_STATUS.md](../PROJECT_STATUS.md) first.**
> This file was `docs/ARCHITECTURE.md` until 2026-12-05, when it moved here unchanged apart from this note. The current
> architecture is described in [../ARCHITECTURE.md](../ARCHITECTURE.md). Section numbers are unchanged, because code and tests
> cite them: `backend/app/modules/purchases/lifecycle.py` cites §11.13 and `backend/tests/test_duplicate_invoice.py` cites §12.1.
> Use `git log --follow -- docs/history/ARCHITECTURE_PLAN_AND_PHASES.md` (or `git log -- docs/ARCHITECTURE.md`) for its history.
>
> **Statements here that no longer match the code (verified 2026-12-05):**
> - §3: the stack lists React Hook Form + Zod, Vitest + Playwright, Docker Compose, Caddy and scheduled `pg_dump`. None of these
>   are in the repository. Forms use Ant Design and component state, frontend tests use Node's built-in test runner, and there
>   are no Docker, Caddy or backup files.
> - §4 lists a "repository" layer. There is none: services query SQLAlchemy directly.
> - §5 gives `dealer.credit:read` as an example permission. It does not exist (`backend/app/rbac/permissions.py`).
> - §10 is a target layout, not the actual one (there is no `masterdata/` package, `pyproject.toml` or Dockerfile).
> - §4.4.1 and §11.1 describe rates entered per purity. Since commit `db1c67f`, only the 99.9 base rate is entered and other purities are derived.
> - §11.7 and §11.13 describe the original purchase calculation (Bill Value By, Current Rate, Hallmark, line tax). Since
>   2026-12-04 new purchases use the settlement rules (`calc_version = 2`); the original calculation applies only to historical
>   purchases. See [../PURCHASE_MODULE.md](../PURCHASE_MODULE.md).
> - §12.1 / §12.3: implementation steps 4–8 are still pending. The dataset script exists only on the owner's machine (not
>   published, never run), the deferred PUR-029 unique-index migration is not written, and the database reset has not been run.
> - §12.2 CALC-016 (weight rounding) is resolved for purchases under the settlement rules only (3 dp, ROUND_HALF_UP).


> Living document. Updated whenever a module is added or a decision changes.
> **Application name:** Silvix — an ERP for a silver jewellery shop.
> Last updated: 2026-09-13

---

## 1. Purpose & Context

Silvix is a custom, production-ready ERP replacing the shop's current system (Zinger).
It is built **incrementally, module by module**, on a modular architecture so new modules
can be added without redesigning existing ones.

- **Users of the system:** the shop Admin and the shop's employees (workers). No customer-facing login.
- **Domain:** silver jewellery retail. Money in INR; weights in grams. Pricing is driven by
  a **daily silver rate that varies by purity**, entered manually by the Admin.
- **Current scale:** one branch (**Manikonda**), up to ~30,000 persons total (customers + dealers + employees).
  Branch is kept as a dropdown so more branches can be added later without redesign.

---

## 2. Locked Decisions

| # | Decision | Choice |
|---|----------|--------|
| 1 | Frontend UI library | **Ant Design** (React + TypeScript + Vite) |
| 2 | Database | **PostgreSQL 16** in production; **SQLite** for local dev (no install). Code is DB-agnostic (SQLAlchemy + Alembic); switch via `DATABASE_URL` |
| 3 | Initial hosting | **Always-on local PC on shop LAN** (Docker Compose; cloud-portable) |
| 4 | Delete behavior | **Soft-delete everywhere** (`is_deleted` flag; never hard-delete business data) |
| 5 | Branch scope | **Single branch "Manikonda"** now; branch is a dropdown, data carries `branch_id` for the future. Customers = shoppers, Dealers = suppliers |
| 6 | Who logs in | **Admin + employees only.** No customer/dealer portal. (User model still extensible.) |
| 7 | Metal rates | **Silver only**, rate **per purity, per gram**, entered manually by Admin **every day** |
| 8 | ID formats | Employee: `M{MM}{YY}emp{NNN}` · Dealer short code: **manual (Admin-entered)** · Customer: **auto, unique** |
| 9 | Locale | **INR**; money `NUMERIC(14,2)`; weight `NUMERIC(12,3)` grams |
| 10 | Roles | **Admin** (full access) + **Employee** (per-user module permissions chosen by Admin, editable later) |

### 2.1 ID / Code formats (detail)

- **Employee Code** — `M` + `MM` + `YY` + `emp` + `NNN`
  Example: joined 13/09/2026 → `M0926emp001`.
  - `M` = branch code (Manikonda). `MM`/`YY` = month/year of Date of Joining.
  - `NNN` = a **global running sequence**, unique across all employees (001, 002, …), zero-padded to 3 (grows past 3 digits if ever needed).
  - **Migrated** employees keep their original Zinger codes (e.g. `M2627EMP0003`) verbatim; only newly-created employees use this generator.
- **Dealer Short Code** — entered manually by the Admin; system enforces uniqueness.
- **Customer Unique ID** — auto-generated, unique. Format: `MCUST` + 6-digit sequence → `MCUST000001` (grows if needed).

*(All prefixes derive from the branch code, so multi-branch stays consistent later.)*

---

## 3. Technology Stack (all free / open-source)

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.12, **FastAPI**, REST |
| ORM / Migrations | **SQLAlchemy 2.0 (async)** + **Alembic** |
| Validation | **Pydantic v2** |
| Database | **PostgreSQL 16** |
| Auth | JWT (short access + refresh), **Argon2** password hashing |
| Frontend | **React + TypeScript + Vite** |
| UI library | **Ant Design** |
| Server state | **TanStack Query** |
| Forms | **React Hook Form + Zod** |
| Tables | Ant Design Table (the reusable DataTable framework) |
| Testing | **pytest** (backend); **Vitest + Playwright** (frontend) |
| Packaging / Deploy | **Docker Compose** |
| Reverse proxy / HTTPS | **Caddy** |
| Backup | scheduled `pg_dump` → external drive + free cloud |

---

## 4. System Architecture — Modular Monolith

One deployable app, internally split into loosely-coupled domain modules. Simple to run and
back up (one app, one DB), yet each module is self-contained. Can be split into services later
only if ever needed.

```
React SPA (Ant Design, TanStack Query)
        │  REST/JSON + JWT
        ▼
FastAPI
  ├── CORE (built once, cross-cutting)
  │     auth · rbac · audit · list-query engine · master-data ·
  │     code-generator · config · errors · logging
  ├── modules/branches
  ├── modules/metal_rates
  ├── modules/employees
  ├── modules/customers
  ├── modules/dealers
  └── … future modules
        │  SQLAlchemy (async)
        ▼
PostgreSQL
```

**Every module has the same internal layers** (predictable codebase):

```
router  → HTTP endpoints + permission checks (thin)
service → business logic, transactions, validation (UI-independent, testable)
repository → database queries
models  → SQLAlchemy tables
schemas → Pydantic request/response models
```

Business logic lives in **services**, never in the UI or routers — so it is reusable, testable,
and swappable.

### 4.1 Shared table foundations (mixins)

Every business table inherits:
`id` (PK) · `created_at` · `updated_at` · `created_by` · `updated_by` · `is_deleted` (soft delete) ·
`branch_id` (where branch-scoped).

### 4.1.2 UI convention — Action column (default)

**Every data table has an `Action` column containing at least `Edit` and `Delete`.**
This is baked into the reusable list components so new tables get it automatically:
- `MetaListPage` renders the Action column (Edit + Delete dropdown) whenever `onEdit`/`onDelete`
  are provided; delete goes through a confirm dialog.
- `DataTable` pages (Customer, Dealer, Employee) define an Action menu that always includes
  Edit and Delete (plus context actions like View Profile, Manage Login).
Where an entity's edit/delete backend isn't built yet, the action shows a "coming soon" message,
but the column and both items are always present.

### 4.2 Reusable List-Query Engine

Customer, Dealer, Employee, and every future list page share one pattern:
**search + multi-column filter + sort + pagination + export (Print/PDF/Excel) + row actions +
name-as-hyperlink → detail page.** Built **once** as:
- Backend: a generic query builder (`?search=&filter[col]=&sort=&order=&page=&size=`) driven by a
  per-module "listable columns" spec.
- Frontend: a reusable `<DataTable>` component wrapping Ant Design Table, fed a column spec.

### 4.3 Composable Detail/Profile pages

Profiles must "show all information related to that person across the ERP." Since future modules
don't exist yet, each profile is a **tab registry**: a module can register a profile tab
(e.g. Sales, Repairs) without modifying Customer/Dealer/Employee code. This keeps modules loosely coupled.

### 4.4 Master / Reference Data

All "+"-managed dropdowns are generic reference data: Customer Type, Enquiry Source, CRM Status,
Religion, Blood Group, Department, Designation, Work Shift, Dealer Type, Metal/Product Type,
Bill Adjustment Type, Silver Purity, etc. Managed through one master-data framework + admin UI.

### 4.4.1 Silver Rate model (Phase 1)

Rates are **not** a single number. They are organized as:

- **Rate Group** — a product family. Seeded: **Silver** and **Silver Articles**.
- **Purity** — belongs to a rate group (a value like 99.9). Seeded:
  - *Silver*: 99.9, 96.8, 92.5, 90, 80, 70, 65
  - *Silver Articles*: 90, 85, 80
- **Daily Rate** — `(rate_date, purity)` → `rate_per_gram` (INR). Entered manually by the Admin
  each day; unique per purity per day. Once set for a day it stays for that day. The dashboard's
  "LIVE" figure is the current day's rate for a chosen group/purity. Rate history is the full table.

### 4.5 Geography & Pincode lookup

Country → State → District → Taluk, plus a **Pincode table** seeded from open Indian postal data.
Entering a pincode auto-fills State and District.

---

## 5. Authentication & Authorization (RBAC)

- **Users**: `username` + `password` (Argon2). A user is linked to an Employee record.
- **Roles**: **Admin** (wildcard — all permissions) and **Employee**.
- **Permissions**: fine-grained `resource:action` (e.g. `customer:create`, `customer:read`,
  `customer:delete`, `employee.salary:read`, `dealer.credit:read`, `metal_rate:manage`).
- **Per-employee grants**: when the Admin registers an employee-user, the Admin selects **which
  modules/actions that user can access**; editable anytime. Stored as the user's permission set.
- **Enforcement**: FastAPI dependency `require_permission(...)` on every endpoint. UI also hides
  controls the user lacks permission for (defense in depth — server is the source of truth).
- **Sensitive fields** (salary, credit/debit, KYC/ID proof) are gated by their own permissions.
- **Tokens**: short-lived access token + refresh token.

---

## 6. Cross-cutting Concerns

- **Validation**: Pydantic (backend) + Zod (frontend) with matching rules; mandatory-field rules
  from the specs enforced server-side.
- **Error handling**: consistent JSON error envelope `{ code, message, details }`; typed exceptions
  mapped to HTTP status; friendly messages surfaced in the UI.
- **Audit logging**: `audit_log` records actor, action, entity, entity_id, before/after JSON,
  timestamp — for create/update/delete on important entities.
- **Money & weight**: always `NUMERIC` (Decimal), never float.
- **Timezone**: store UTC; display Asia/Kolkata.

---

## 7. Data Migration Strategy (from Zinger)

1. Export existing data from Zinger as CSV/Excel (customers ~≤25k, dealers, employees).
2. Per-module **import mappers** transform Zinger columns → Silvix schema.
3. Load into a **staging** area, validate (required fields, formats, duplicates), report errors.
4. Commit clean rows; keep a mapping of old→new IDs. Re-runnable and idempotent.

---

## 8. Deployment, Backup & Recovery

- **Docker Compose**: `postgres`, `backend` (FastAPI/uvicorn), `frontend` (static build via Caddy),
  `caddy` (HTTPS + reverse proxy). One command to run the whole system.
- **Runs on a local always-on PC** on the shop LAN; portable to a cloud VPS unchanged.
- **Backups**: nightly `pg_dump` (scheduled) to an external drive + a free cloud copy; retain N days.
  Documented restore procedure. (Point-in-time WAL archiving can be added later.)
- **Config** via environment variables (`.env`), never hard-coded secrets.

---

## 9. Scalability & Maintainability

- Modular monolith keeps modules loosely coupled; a module can be refactored or replaced independently.
- Alembic migrations let the DB evolve safely and reversibly.
- Async SQLAlchemy + Postgres comfortably handle this scale with room to grow.
- Clear layering keeps business logic independent of the UI and of the database engine.
- Ready for future external integrations (accounting, SMS/WhatsApp, e-invoicing) via the service layer.

---

## 10. Repository Structure (target)

```
silvix/
├── backend/
│   ├── app/
│   │   ├── core/          # config, db session, security, deps, exceptions, logging
│   │   ├── auth/          # login, jwt, password
│   │   ├── rbac/          # roles, permissions, enforcement
│   │   ├── audit/         # audit log
│   │   ├── common/        # base mixins, pagination, list-query engine, code generator
│   │   ├── masterdata/    # reference data + geography/pincode
│   │   ├── modules/
│   │   │   ├── branches/
│   │   │   ├── metal_rates/
│   │   │   ├── employees/
│   │   │   ├── customers/
│   │   │   └── dealers/
│   │   └── main.py
│   ├── alembic/
│   ├── tests/
│   ├── pyproject.toml
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── app/           # router, providers
│   │   ├── core/          # api client, auth, rbac hooks
│   │   ├── components/    # shared UI incl. <DataTable>
│   │   └── features/
│   │       ├── auth/
│   │       ├── metal-rates/
│   │       ├── employees/
│   │       ├── customers/
│   │       └── dealers/
│   ├── package.json
│   └── Dockerfile
├── docs/
│   └── ARCHITECTURE.md
├── docker-compose.yml
└── Caddyfile
```

---

## 11. Incremental Implementation Plan

Build order is driven by dependencies (`Created By`, `Reports To`, and logins need Employees/Users first):

| Phase | Scope | Notes |
|-------|-------|-------|
| **0 — Foundation** | Repo + Docker + Postgres; config; auth (login/JWT); RBAC (Admin + per-user permissions); audit log; reusable **list-query engine**; master-data + geography/pincode; code-generator; branch dropdown; seed Admin user | Skeleton everything hangs on |
| **1 — Metal Rate** | Admin sets daily silver rate **per purity**; shown on dashboard; rate history; purity master | Small; validates full stack end-to-end |
| **2 — Employee / HR** | List page, add/edit (Personal, Company, Residential, Bank, Salary, Documents, image), profile tabs, Reports-To hierarchy, Active toggle, links Users↔Employees, employee-code generation | Enables Created-By & logins |
| **3 — Customer** | List, add/edit, composable profile, row actions, referrals, search/filter/sort/export, auto Unique ID | Core module |
| **4 — Dealer** | List, filter panel, add/edit, profile, credit/debit + tax + metal fields, manual short code | |

At each phase: review & refactor shared foundations if the new module reveals a better abstraction,
and update this document + per-module docs.

---

## 11.1 Build Progress

| Item | Status |
|------|--------|
| Backend scaffold (FastAPI, async SQLAlchemy, Alembic, config, CORS, error envelope) | ✅ Done |
| Auth: login / refresh / me, JWT, Argon2 hashing | ✅ Done |
| RBAC: Permission / Role / User, superuser Admin, per-user grants, `require_permission` guard | ✅ Done |
| Audit log model + helper (wired into login & rate changes) | ✅ Done |
| Branches (model + read API, Manikonda seeded) | ✅ Done |
| **Phase 1 — Metal Rate**: rate groups, purities, daily rates; set/read/live/history APIs; permissions | ✅ Done (backend) |
| Seed data (permissions, roles, admin user, branch, groups+purities) | ✅ Done |
| Backend tests (7 smoke tests, all passing) | ✅ Done |
| **Frontend**: React+TS+Vite+AntD, auth flow, app shell (sidebar, branch dropdown, live-rate chip, user menu), login, dashboard, rate-entry screen | ✅ Done |
| End-to-end verified in browser (login → set rates → dashboard + live widget update) | ✅ Done |
| **Phase 2 backend — Employees/HR**: reusable list-query engine, lookups/master-data, pincode geo-proxy, employee CRUD + code generator + active toggle, sensitive salary/bank gating, RBAC user/login management | ✅ Done (14 tests passing) |
| **Phase 2 frontend** — reusable `<DataTable>` (search/sort/columns/export/paginate), employee list (Active toggle, Action menu: View Profile/Edit/Manage Login/Activate), add/edit form (all sections + pincode auto-fill + photo/docs upload), profile tabs, `LookupSelect` with inline "+add", Manage-Login modal (per-module permissions) | ✅ Done |
| Phase 2 verified end-to-end in browser (create via API contract → list → profile → edit+save → create login → **RBAC: limited user sees "no permission" for salary**) | ✅ Done |
| Employee photo & document upload endpoints + static serving | ✅ Done |

**Note (from testing):** "Reports To" is optional (blank = owner/top of hierarchy); a person can't report to themselves.

| **Phase 3 — Customers** (backend): Customer master (all fields), MCUST auto-code, lookups (customer_type/crm_status/enquiry_source/religion/referred_by), list+search+sort+paginate+chit filter, referrals, soft delete; aggregates (Sales/Txn/Credit/Debit/dates) return 0/None until Sales module | ✅ Done (20 backend tests passing) |
| **Phase 3 — Customers** (frontend): Customer list (all ~30 columns, Chit filter, Action menu View Profile/Edit/Referral Details/Delete + coming-soon stubs), add/edit form (pincode auto-fill), composable profile (Overview/Financials/Referrals + Sales/Orders/Repairs/Savings/Advance/Visits/KYC placeholders), Referral Details modal | ✅ Done |
| Phase 3 verified end-to-end in browser (UI create → MCUST000001 + pincode auto-fill Telangana/Hyderabad → profile tabs → chit filter → action menu → referral modal → delete confirm) | ✅ Done |

**Deferred (with their dependency):** Refund List + Credit Usage (needs Advance Payments); Family Details tab; Advance/Visit/Enquiry/KYC customer actions (future modules). Customer financial columns are visible to anyone with `customer:read` (no separate gate).

| **Phase 4 — Dealers** (backend): Dealer master (all fields), MDLR auto Unique ID + manual Short Code (>3 chars, unique), lookups (dealer_type/metal_type[12 values]/proof_type/bill_adjust_type), CR/DR opening balance (money+metal), min/max limits, taxes, filter panel (name/contact/type/metal/short-code/address/state/district/taluk/date-range), page totals, soft delete | ✅ Done (26 backend tests passing) |
| **Phase 4 — Dealers** (frontend): Dealer list (all columns, filter panel, page-totals footer, Action menu), add/edit form (CR/DR chooser, pincode auto-fill, ID-proof type+number), profile (Dealer Info / Credit-Debit + Purchase Invoice / Lot / Approved / Transactions placeholders), sidebar sub-menu placeholders | ✅ Done |
| Phase 4 verified end-to-end in browser (API create → MDLR000001–004 → list + page totals → State filter → profile tabs → Credit/Debit → placeholder tab) | ✅ Done |
| **Bug fix**: `LookupSelect` inline-add (`dropdownRender`) broke option selection in ALL dropdowns across every module — moved "+add" to a button + modal beside a plain Select; selection now commits | ✅ Fixed & verified |

**Deferred (Dealer):** Purchase Invoice, Lot Details, Dealer Approved List, Dealer Transaction — placeholder pages in the sidebar + profile tabs; to be built with the Product & Payment modules.

## 11.3 Phase 5 — Products / Meta Data (+ unification refactor)

Big architectural consolidation, chosen to avoid duplicate metal/rate systems:

- **Product Type** is now the ONE canonical table (12 metals: Silver, Silver Articles, Gold, Diamond…).
  The Dealer "Metal Type" and the Silver-Rates groups both reference it. Full CRUD + Add form.
- **Silver Rates upgraded into Product Rate**: `Purity` re-tied from the old `RateGroup` to
  `product_type_id`; `DailyRate` gained `online_rate / exchange_rate / self_exchange_rate /
  cash_rate / self_cash_rate / unit` (extras default to the base rate). `RateGroup` removed.
  The dashboard live rate is unchanged. Surfaced under Meta Data → Product Rate (reuses the rate screen).
- **Purity reused**: Meta Data → Purity shows the same Silver / Silver Articles purities.
- New tables: `metal_standards`, `product_categories` (+ Add), `product_subcategories`,
  `product_specifications`, `product_labels`. List pages built; Add is real for Product Type &
  Category, placeholder for the rest.
- **Blank pages**: Weight Template, Age Classification, Material Type.
- **DB evolution**: added a MetaData **naming convention** (so SQLite can always alter/drop
  constraints) and squashed migrations to one clean initial migration (pre-production). Dev DB was
  reset and re-seeded; sample data (3 employees, 10 customers, 4 dealers, today's rates) recreated.

| **Phase 5 — Products/Meta Data** (backend): canonical Product Type + refactor of metal_rates &
  dealers; 5 new meta tables; naming convention; squashed migration | ✅ Done (31 backend tests) |
| **Phase 5 — Products/Meta Data** (frontend): Products sidebar → Meta Data submenu (11 items);
  Product Type (list/add/delete), Category (list/add), Purity/Metal Standards/Subcategory/
  Specifications/Product Label (lists), Product Rate (reused rate screen), 3 blank pages; Dealer
  metal select repointed to Product Types | ✅ Done |
| Phase 5 verified end-to-end (dashboard rate intact · Product Type add/delete · Category add ·
  Purity reused · Metal Standards · Dealer metal select · blank page) | ✅ Done |

**Meta Data Add forms — now real (all placeholders replaced):**
- **Metal Standards** (Type + Name), **Purity** (Type restricted to Silver/Silver Articles + value),
  **Product Label** (Name/Display/Position/Template) — modal add/edit.
- **Subcategory** and **Specifications** — dedicated pages with **multi-row (+/−) add** (Form.List),
  submitting each row; edit loads a single row.
- Backend gained create + update endpoints for metal_standards, subcategories, specifications,
  product_labels, and full Purity CRUD (`/metal-rates/purities`). 32 backend tests passing.
- Image upload on Product Label deferred; Subcategory/Specification dropdowns unfiltered for now.

**Next Products sub-phases:** Weight Template / Age Classification / Material Type.

## 11.4 Phase 6 — Products → Inventory (product items)

The core stock module. Each row is one tagged physical piece.

- **`products` table** with ~50 fields: identity (branch, Tag Number [manual, unique], RFID, HUID,
  lot, inward date, name), classification (type/category/subcategory/purity + floor/section/
  weight-range/inward-type/order-type as extensible lookups, dealer, product label, PO number),
  quantity/weight (pcs, pcs/purchase rate, G.Wt, L.Wt, **N.Wt & Pure.Wt computed**, avail wt),
  charges (net MC, MC/type, wastage/type, H/M charge+tax → **HM-with-tax computed**, Total Amount
  editable), **Stone Details**, **Additional Charges** (JSON, +/- rows), **Specifications** (JSON,
  +/- rows), **Portrait/Landscape images**, media/display (brand, video, placeholders, likes/wish,
  e-catalogue), status, **Reason for Edit**, Added-By.
- **Computed server-side & quantized** (SQLite doesn't round NUMERIC): N.Wt = G−L, Pure.Wt = N×purity%,
  HM-with-tax = charge×(1+tax%), Total = pcs_rate×pcs (editable), Age(days) on read.
- **List** (`/inventory`) with search/sort/paginate + a **summary** (count, pcs, G/N/Pure wt, total).
  Frontend list has all columns, Sorting-Type + Asc/Desc, Summary ON/OFF, **Export Live Stock**, Print,
  CSV, column chooser, row Action (View/Edit/Delete).
- **Add/Edit form** with live-computed N.Wt/Pure.Wt/HM, multi-row Additional Charges & Specifications,
  and image upload on edit. Tag Number is manual (scan/type), uniqueness enforced.
- Sidebar Products → Products submenu (Add, Non-Tag Entry, Inventory, Product Import) + placeholder
  siblings (Non Sale, Product Orders, Repair, Section Transfer, Non Sale Section Transfer).
- 37 backend tests passing. Verified end-to-end in browser (list, live-computed Add, create).

**Deferred (Inventory):** weighing-scale 'Get Weight', temp printer, dealer weight template, lot-details
grid — hardware/workflow bits to add later.

Backend runs on SQLite locally today. Default admin: `admin` / `admin123` (change via `.env`).
Frontend dev server proxies `/api` to the backend on port 8000 (no CORS friction in dev).

## 11.2 Phase 2 — Employees / HR (decisions)

- **Sections**: Personal, Company Information, Residential, Bank, Salary, Documents, profile image.
- **Bank Details**: Bank (lookup dropdown), Account Number, IFSC Code — sensitive, gated by `employee.bank:read`.
- **Salary Details**: Salary amount — sensitive, gated by `employee.salary:read`.
- **Pincode**: backend endpoint proxies a free external API (postalpincode.in) → State & District;
  responses cached in a `pincode_cache` table for offline reuse. Country/State/District stored as
  strings on the employee (API-driven, not a bundled geography master).
- **Master data (lookups)**: generic `lookup_items` table by category — Department, Designation,
  Work Shift, Blood Group, Bank — with a `+` add (managed by `lookup:manage`). Reused by future modules.
- **Reusable list engine**: generic search / column-filter / sort / paginate helper (`common/list_query.py`)
  + a `<DataTable>` frontend component. Built here, reused by Customer, Dealer, and all future lists.
- **Logins**: creating an employee does not create a login. The Admin creates a login for an employee
  as a separate action (username + password + per-module permissions), gated by `user:manage`.
- **Send Today Quote Notification**: deferred until a messaging provider is configured.

## 11.5 Phase 7 — Dealer → Lot Details (inward batches)

The central inward workflow: a **Lot** is one batch of goods received from a **Dealer**.

- **Tables**: `lots` (header) + `lot_items` (lines, cascade-deleted). Module `app/modules/lots/`.
- **Lot No**: auto-generated, read-only — `{BranchCode}{FY}LE{seq:04d}` (e.g. `M2627LE0001`), where
  `FY` is the Indian financial year (Apr–Mar) as a 4-digit code and `seq` is per branch+FY. See
  `service._fy_code` / `_next_lot_no`.
- **Per-line approval**: each line stores its own `approval_status` (defaulting from the lot header).
  The header **Received / Approved / Rejected** aggregates (qty + G/L/N weights) are recomputed from the
  lines on every save (`service._apply_rollup`): Approved lines roll into Approved, Rejected into Rejected,
  all lines into Received.
- **Line compute** (`service._compute_item`, quantized like Inventory): `N.Wt = G.Wt − L.Wt`,
  `P.Wt = N.Wt × (Nt.Purity or Purity)%`, `Tot Piece Rate = Piece Rate × Qty` (flat),
  `Total MC = MC × N.Wt` (/gm) else flat, plus `MC/Grm`.
- **Tagging bridge (Lot → Inventory)**: separate step. Approved pieces become `products` rows carrying
  `lot_number == lots.lot_no`. **T G.Wt / T N.Wt (tagged)** and **Bal G.Wt** are computed live from
  Products (`service._tagged_map`); nothing is stored on the lot. Tagging itself lands with the
  Products tagging flow.
- **Endpoints** (`/api/lots`, permissions `lot:read|create|update|delete`): list (+summary), detail
  drill-down (`/{id}` → header + items + tagged products), create/update/delete, and the report tabs
  `/pending`, `/txn-details`, `/item-summary`, `/transfers`.
- **Frontend** (`features/lots/`): `LotDetailsPage` = 5-tab shell —
  1. **Lot Details** (`DataTable`, all 30 columns, Lot No hyperlink → drill-down, Add Lot Entry, sort,
     summary toggle, print/CSV/column chooser);
  2. **Pending Lot Details** (approved-but-untagged lines);
  3. **Lot Txn Details** (date+dealer report; Tagged/Avail/Closing live, Sold/ReTag/Return/Margin
     land with the Sales module);
  4. **Dealer Item Summary** (grouped by item/category);
  5. **Transferred & Received Lot** (full filter UI; data arrives with the inter-branch Transfer module).
  `LotFormPage` = header + live-computing editable line grid + running summary. `LotViewPage` = the
  Lot No drill-down (header, Received/Approved/Rejected cards, items, tagged products).
- **Deferred** (need later modules): Sold/Re-Tagged/Purchase-Return/Margin columns (Sales), inter-branch
  transfers, the Purchase-Invoice link behind `P.I.No`.

## 11.6 Phase 8 — Products → Meta Data refinements

- **Section** is now a managed table (`product_sections`: name + `floor_id` → FLOOR lookup; no short code / order no).
  It is the **single source** for the "Section" dropdown: `products.section_id` and `lot_items.section_id`
  were **repointed** from the simple lookup to `product_sections` (migration nulls old lookup-based values).
  `ProductSection.label` aliases `name` so it fits the shared `{id, label}` ref shape.
- **HSN** is now a managed table (`hsn_codes`: Product Type, HSN Name, HSN Code, HSN Type Issue/Receipt,
  `tax_id` → Tax master, `tax_pct`). It is the per-product-type HSN/tax source; the free-text `hsn`
  column on `product_categories` was **dropped**.
- **Tax master** (`taxes`): GST rows like "IGST - 3 (Expense)" with `tax_type` / `rate` / `purpose`.
  Feeds the HSN form's Tax dropdown; picking one auto-fills Tax %. Seeded from the shop's 22-entry list
  (one duplicate collapsed → 21). All under `product_meta:read|manage`.
- **Meta Data menu** now lists: Product Type, Product Rate, Metal Standards, Purity, Category, Subcategory,
  **Section**, **HSN**, Specifications. Removed: **Product Label, Weight Template, Material Type,
  Age Classification** (the `product_labels` table is kept — Inventory still references it — just unlisted).

## 11.7 Phase 9 — Dealer → Purchase (metal purchase / receipt)

The dealer metal-purchase invoice: structurally like Lot Details (header + line grid + summary)
but far richer, with bill/charges, tax, TDS, and a dealer CR/DR snapshot.

- **Tables**: `purchases` (header) + `purchase_items` (the Received Metal Details grid), module
  `app/modules/purchases/`.
- **Receipt No**: auto, read-only — `{Branch}{FY}RMO{seq:04d}` (e.g. `M2526RMO0001`), reusing the
  Lot module's financial-year helper.
- **Line fields**: HSN (`hsn_codes`), Category, Subcategory, **Section** (`product_sections`), Pcs,
  Gross/Net Wt, Purity, Misc/Stone cost, **Calc Type** (Wastage / Touch in % / Both — drives which of
  Wastage/Touch is editable), Wst Type (/gm·flat·%·/pcs), MC (value·units·/grm·amt), Piece Rate, Rate/Grm,
  Sub Total, Tax (`taxes` master), Tax Val, Total+Tax.
- **Best-effort calc** (`service._compute_item` / `_compute_header`, documented inline; refine later):
  `Net→Gross fallback`, `Tot Wst` by Wst Type, `Pure Wt = Net×(Touch|Purity)% + wastage(when applicable)`,
  MC by units, `Sub Total = Pure×Rate/gm + MC + Piece + Misc + Stone`, line tax by rate. Header:
  **Bill Value By** (7 modes over pure/net × current rate + charges), H/M tax, header tax, Round Off, TCS,
  `Total With Tax`, TDS (`applicable × slab%`), Pay Amount, and `curr_txn_value/metal`.
- **Create Lot**: when "Create Lot for this Metal Entry" is ticked, saving spawns a Lot (via
  `lots.service.create_lot`) from the lines (floor derived from each section), links it via
  `purchases.lot_id`, and surfaces its number in the list's **Lot No** column.
- **Dealer CR/DR**: read-only snapshot from the dealer's stored credit/debit value+metal balances plus this
  transaction's value/metal (full ledger arrives with Dealer Transaction). `GET /purchases/dealer/{id}/balance`
  feeds the live display on the Add form.
- **Endpoints** (`/api/purchases`, permissions `purchase:read|create|update|delete`): list (+ Page-Total
  summary), detail, create/update/delete, image upload, dealer balance.
- **Frontend** (`features/purchases/`): `PurchaseListPage` (21 columns, Invoice No → form, Page-Total bar),
  `PurchaseFormPage` (header + live-computing 27-col grid + summary + Bill Value By + charges + Tax/Payment +
  TDS + Dealer CR/DR + Save). Sidebar Dealer → **Purchase**.
- **Deferred**: Purchase Invoice link, the full dealer ledger (Dealer Transaction), and confirmation of the
  exact trade formulas.

## 11.8 Phase 10 — Design system ("Dark Emerald Premium")

A single, centralized visual language — no IA or workflow changes.

- **One source**: `frontend/src/theme.ts` holds the `BRAND` palette (emerald primary, champagne gold
  accent, deep-emerald sidebar, warm-ivory surfaces, silver-gray neutrals) and a full AntD `ThemeConfig`
  applied once via `ConfigProvider` in `main.tsx`. It drives colours, buttons, inputs, **compact ivory
  tables**, cards, tabs, pagination, segmented, switches, modals and links across **every** module — so
  new pages inherit the look with zero extra styling.
- **Sidebar**: deep emerald with a gold brand mark; active menu item uses a subtle champagne highlight.
- **Reusable `components/SummaryStrip.tsx`**: the premium compact summary row (ivory surface, emerald
  accent, gold/emerald metric tones) used by the Purchase, Lot and Inventory list summaries.
- Hardcoded teal/cyan accents were retired in favour of the emerald/gold tokens; buttons stay compact,
  tables keep data density (compact rows, sticky-friendly), animations remain minimal for performance.
- **Toolbar**: shared `DataTable` toolbar folds Print/CSV into one **Export ▾** dropdown, keeps Columns,
  a prominent search, and an optional `filterContent` slot (renders a "Filters" button when a page
  supplies filter controls). The column chooser renders as a proper elevated white panel.
- **Primary CTA**: reusable `components/GoldButton.tsx` — every list's "Add …" action is champagne gold;
  emerald stays for all other buttons.
- **Infinite scroll (no pager)**: `DataTable` replaced page controls with server-side incremental
  loading — fetches a 50-row batch, grows the window by 50 as the scroll body nears the bottom
  (`pageSize += 50`, page 1), and resets to the top when search/sort change. A footer shows
  "Showing N of T — scroll for more" / "All T records loaded". Small datasets render fully with no
  pager. Meta-data lists (small) render all rows in a scroll body, pager off.

## 11.9 Phase 11 — Dealer simplification: Lot removed, Receipt No is the reference

The separate Lot layer (§11.5) has been **removed** in favour of a simpler flow:
`Dealer → Purchase → Receipt No → Purchase Items / Inventory → Transactions`.

- **Deleted**: the `lots` module (backend `app/modules/lots/`, frontend `features/lots/`), its
  routes, menu item, permissions (`lot:*`), tests, and the `lots` / `lot_items` tables. No `Lot`
  entity or Lot Number exists anywhere (verified: zero `lot` references remain in `backend/app`
  or `frontend/src`).
- **Purchase**: dropped `create_lot` and `lot_id`; the "Create Lot for this Metal Entry" checkbox
  and the list's "Lot No" column are gone. The auto-generated **`receipt_no`** (`{Branch}{FY}RMO{seq}`)
  is now the **sole, immutable** purchase reference (never regenerated on update). The FY helper is
  inlined in `purchases/service.py` (previously borrowed from the lot service).
- **Inventory**: `products.lot_number` → **`products.receipt_number`** (indexed); the form field is
  now "Receipt Number". This is the link back to the originating purchase's Receipt No.
- **HSN depends on Product Type**: on the Add Purchase grid, the HSN dropdown lists only HSN codes
  whose `product_type_id` matches the header's selected Product Type; changing the type refreshes the
  options and clears any line HSN that no longer belongs. The mapping lives in the HSN master
  (`hsn_codes.product_type_id`) — configurable, not hard-coded — and the API also accepts
  `GET /hsn-codes?product_type_id=`.

## 11.10 Phase 12 — Receipt-based inventory tagging

The Inventory "Add Product" flow is now driven by a purchase Receipt No: purchased
quantities are converted into individual tagged pieces.

- **Flow**: `Dealer → Purchase → Receipt No → Purchase line (Category/Subcategory) →
  individual inventory items → unique Tag Number`. No Lot layer.
- **Link**: `products.purchase_item_id` FK → `purchase_items.id`. Tagged/Pending per line
  = purchased `pcs`/`gross_wt` minus the sum over linked products (each product is `pcs = 1`).
- **Endpoints** (inventory): `GET /inventory/receipt/{receipt_no}` returns the Total/Tagged/Pending
  status + one line per purchased Category/Subcategory (with prefill hints); `POST /inventory/tag`
  transactionally creates one Product per piece.
- **Tag Number**: auto-generated, never entered — `build_tag_number()` builds `[Cat]-[Purity]-[Serial]`
  (e.g. `SKAD-925-000042`); the global serial is the product id and the DB unique constraint on
  `tag_number` guarantees uniqueness. Manual single-product create (Non-Tag Entry) also auto-generates
  when the tag is left blank.
- **Validation**: Tagged Qty can never exceed Purchased Qty — a hard, transactional block (409);
  a gross-weight overage beyond the 0.050 g tolerance is a soft warning, not a block.
- **Piece lines** (Transaction Type `piece`, §11.16): tagged by **quantity**, not per-piece weights —
  `POST /inventory/tag` takes `quantity` (and no `items`) and creates that many one-piece items with
  no weight or purity, each with the line's Piece Rate, `transaction_type = 'piece'` and a
  `[Cat]-PC-[Serial]` Tag Number. gm (and legacy) lines take `items` (and no `quantity`) as before.
- **`Idempotency-Key` header — required (breaking API change)**: every `POST /inventory/tag` must
  carry a client-generated key (8–128 chars of `A-Za-z0-9_-:.`), one per tagging operation and
  reused only to retry that operation. Requests without it are refused (422). See §11.16.
- **UI** (`features/inventory/ReceiptTaggingPage.tsx`): receipt search → color-coded
  Total(blue)/Tagged(green)/Pending(red) summary (G.Wt + Pcs) → Receipt Details table → per-line modal
  with batch defaults (Purity/Section/Floor/MC…, prefilled from the line) + N one-piece rows (default 3,
  capped at pending, Add Row). Saving updates Tagged/Pending live. Dark-Emerald design.
- **Field cleanup**: Tag Number, Name, Description, User Type, Brand, Placeholder 1/2 (and the never-used
  Tray/Approved By) are removed from the add workflow; `name` defaults to the category/subcategory.
  Routes: `/products/products/add` and `…/inventory/add` → tagging page; `…/non-tag-entry` → the old
  single-product form (manual, auto-tag); `…/inventory/:id/edit` → edit one product.

## 11.11 Phase 13 — Read-only Asset details + Find the Asset

Tagged inventory is **read-only**; a correction path would be a separate,
permissioned, audited workflow (not built).

- **`GET /inventory/asset/{tag_number}`** returns the full read-only `ProductDetail`
  (now also carrying `purchase_item_id`, `created_at`, `updated_at`, and resolved
  `added_by_name` / `updated_by_name` via `service.build_detail`). `GET /inventory/{id}`
  uses the same enriched builder.
- **`AssetDetails`** (`features/inventory/AssetDetails.tsx`): a reusable, **input-free**
  Dark-Emerald view grouping Identification / Purchase / Location / Product-Quality /
  Weight-&-Pricing / Stone-&-Charges / Specifications / Media, plus a lightweight
  `printAsset()` (browser print → PDF).
- **Inventory list**: the Tag Number link and the row action now open the read-only
  **Asset page** (`…/inventory/:id/view` → `AssetDetailPage`), never the edit form; the
  Edit action was removed from the list.
- **Products → Find the Asset** (`/products/find-asset` → `FindAssetPage`): Tag Number
  input + View Asset + Reset + Export PDF, rendering the same `AssetDetails`.

## 11.12 Phase 14 — Add Product (tagging) UI refinement

Tightened the receipt-based tagging screen (`ReceiptTaggingPage`) to the fields the
shop actually captures, and matched the reference Total / Tagged / Pending colour scheme.

- **Receipt Details table** is now grouped into three colour-coded column groups:
  **Total Purchased** (blue `#1e5aa8`: Qty, G.Wt, Wst, MC, Stone Cost), **Tagged**
  (green `BRAND.primary`: Qty, G.Wt), **Pending** (red `#b4433b`: Qty, G.Wt). The
  Total/Tagged/Pending summary strip uses the same colours.
- **L.Wt and N.Wt removed** from the whole tagging workflow: dropped from `ReceiptLine`
  (schema + `_line_status`) and the receipt table, and `less_wt` removed from
  `TagItemInput` / the per-piece row — so **net weight == gross weight** for tagged pieces.
- **Purchase-derived fields auto-populate and are read-only**: Purity and Section come
  straight from the selected purchase line (rendered as disabled fields, not selects);
  Dealer / Type / Date show in the header on load.
- The tagging dialog is split into two sections:
  - **Product Details** (batch, from the purchase): Product Type, Category, Subcategory,
    Purity, Section — all read-only — plus the editable **Inward Type**. These classify
    every piece tagged in the batch.
  - **Weight Details — per individual piece** (a row per physical piece): exactly G.Wt,
    MC, MC Type (`/gm` or `/pcs`), Net MC, Wst, Wst Type, Net Wst, Piece Rate, H/M Charge,
    H/M Tax % (enabled only when that row's H/M Charge > 0). No HUID/RFID/Floor/Label/
    Video/Stone. Each row seeds MC/Wst/Piece Rate from the purchase line and is edited
    independently.
- **Net MC / Net Wst** are computed live per piece (client mirrors backend): Net MC =
  `mc` when `/pcs` else `mc × net`; Net Wst = `%`→`net×w/100`, `/gm`→`net×w`, else `w`.
  These weight/pricing fields are **per-item** (`TagItemInput.mc/mc_type/wastage/
  wastage_type/piece_rate/hm_charge/hm_tax_pct`); `TagRequest` keeps only the batch
  classification (purity/section/inward type). `tag_items` computes and stores `net_mc`,
  `hm_charge`, `hm_tax_pct`, `hm_with_tax` on each piece.

## 11.13 Phase 15 — Purchase lifecycle, locking & controlled amendment

**Lifecycle:** `draft` → `posted`. POSTED and LOCKED are one state (the spec defines
them identically); a hard period-close lock can be added later. Drafts carry no
Receipt No — it is issued at posting (`POST /purchases/{id}/post`), so abandoned drafts
leave no gaps. Only posted purchases can be tagged. Migration `a3c1f9e2b7d4` classified
every pre-existing purchase (all had Receipt Nos, some tagged stock) as `posted`.

**Permissions** (Employee role has none by default; Admin is superuser):
`purchase:create/update/delete` act on **drafts**; `purchase:post` posts;
`purchase:amend` is the only way to change or delete a posted purchase.

**Never delete & recreate lines.** `lifecycle.reconcile` matches submitted lines by
`id`: update in place, append new (next `line_no`), soft-delete omitted. The
`Purchase.items` relationship no longer has `delete-orphan`, so no code path can
hard-delete a line. Tagged inventory keeps its `purchase_item_id`.

**Field rules on a posted purchase**

| Field(s) | Rule |
|---|---|
| Receipt No, Branch, Status, line ids, created/posted audit | **Never editable** |
| Product Type | **Never editable** — drives HSN, purity masters, categories, tag numbering; a wrong type = delete (only while untagged) and re-enter |
| Line Category, Subcategory, Purity, Transaction Type | **Locked once any piece is tagged** from that line (tag prefixes, fine weight and piece-vs-weight assets depend on them); editable on untagged lines |
| Line Qty (Pcs) | Amend — must stay **≥ Tagged Qty** |
| Line Gross Wt | Amend — must stay **≥ tagged gross weight** |
| Remove a line | Amend — only if **nothing tagged** from it (soft delete) |
| Add a line | Amend — appended with a new id |
| Transaction Date | Amend — must stay in the **Receipt No's financial year** |
| Dealer, Invoice No | Amend — **propagated** to tagged items still holding the old value |
| Line Section | Amend — propagated only to tagged pieces **still in the old section** (never overrides a later transfer) |
| Line HSN, Net Wt, rates, MC, wastage, touch, piece rate, misc/stone cost, tax | Amend — accounting only; totals recomputed; tagged pieces' own tagging-entered values untouched — **except** the Piece Rate of a **Piece** line, which is carried to that line's tagged pieces that are still `in_stock` and hold the old rate (`pcs_rate` and value; one `purchase_rate_amend` audit entry per piece; §11.16) |
| Header received/txn type, business model, bill-value basis, current rate, hallmark, tax details, round-off, TCS, TDS | Amend — totals recomputed |
| Cr. days, credit date, payment mode, remark, txn adjust type, bill image | Amend — no downstream impact |

Every amendment requires a reason (5–500 chars) and is written to
`purchase_change_logs`: receipt, amendment no, line, field, old → new (FK values
resolved to names), reason, user, timestamp; recomputed totals are logged as
`recompute`. Posting, deletion and bill-image changes are logged too
(`GET /purchases/{id}/history`). Tagging and amendment lock the purchase row
(`FOR UPDATE`) so their quantity checks can't interleave.

**Source of truth:** the Asset/Tag page overlays Dealer, Invoice No, Receipt No, Product
Type, Category, Subcategory, purchase date and line from the linked Purchase / Purchase
Item; the denormalised copies on `products` are kept in sync by the amendment.

## 11.14 Phase 16 — Read-only inventory & purchase cancellation

**Tagged inventory is read-only at the API.** Every inventory row carries a Tag
Number (Non-Tag Entry auto-generates one too), so every row is protected:
`PUT` and `PATCH /inventory/{id}` and `POST /inventory/{id}/image` always return
**409**. There is no direct update path. Purchase-derived data changes only
through an authorised purchase amendment. A piece that was tagged wrongly is
**voided** (`DELETE /inventory/{id}?reason=` — reason required, only while
`in_stock`, soft delete, audited). Its Tag Number is retired and its line's
Pending Qty goes back up so it can be tagged again. Non-Tag Entry can't set a
Receipt Number (422), because receipt stock must come in through tagging.

**Posted purchases are never deleted.** `DELETE /purchases/{id}` accepts drafts only.
A posted purchase is **cancelled** through `POST /purchases/{id}/cancel`, which
needs `purchase:cancel` and a reason:
- The purchase keeps its id, Receipt No and lines, becomes `cancelled` (immutable:
  no amend, tag, cancel or delete), and is excluded from list totals.
- Every tagged piece keeps its Tag Number and `purchase_item_id` and moves
  `in_stock → reversed` (out of live stock; still found by Find the Asset).
- It is refused if any tagged piece is no longer `in_stock` (e.g. sold).
- It is logged as `cancel` plus one `reverse` row per tag.

Product status values: `in_stock`, `reversed`, `voided`.

## 11.15 Phase 17 — Clean database + UAT (2026-10-04)

**Voided tags (business decision).** Voiding sets `status='voided'` and records
`voided_at` / `voided_by` / `void_reason` (migration `c5f3a7d9e2b1`, which also
backfills older voids). The row stays soft-deleted, so it is never stock and never
counts as Tagged; its Tag Number stays unique (never reused). Find the Asset and
`GET /inventory/{id}` return voided pieces read-only; voiding is terminal (a second
void or any edit is 409). Amendments update live pieces only; a voided piece keeps
its as-of-void copy, and the detail overlay shows the current purchase values.

**Timestamps.** All timestamp columns use `UTCDateTime` (`app/common/types.py`):
stored UTC, always returned timezone-aware, so the API emits an offset and the
browser shows local (IST) time on SQLite as well as PostgreSQL.

**Floor** of a tagged piece = its section's floor (at tagging and when an
amendment moves the section).

**Sign-in rule.** `can_sign_in` (`app/auth/deps.py`) is used by login, refresh and
every request: the login must be active and, if linked to an employee, that
employee must be active and not deleted.

**User management rule.** Only an Admin may assign the Admin role or edit an
Admin's account; anyone else holding `user:manage` may grant only permissions
they hold. Nobody may deactivate or re-role their own login, and the last active
Admin can't be deactivated or demoted.

**Fresh database.** `alembic upgrade head` + `python -m app.seed` on an empty file
seeds masters only (now including the two subcategories and their
specifications). The legacy development DB is kept in `backups/` for reference.
UAT: `backend/qa/uat.py`; report: `docs/UAT-REPORT-2026-10-04.md`.

## 11.16 Phase 18 — Piece-based purchases & tagging safeguards

**Piece rate amendments and future Sales (dependency).** When an authorised amendment
corrects the Piece Rate of a Piece purchase line, `lifecycle._rerate_pieces` copies
the new rate to that line's tagged pieces **only while they are `in_stock`**
(`lifecycle.RERATE_STATUSES`, an allow-list). Each re-rated piece gets its own
`purchase_rate_amend` audit entry (old → new). Pieces in any other state (`reversed`,
`voided`, and any status added later) keep their rate and value.

There is no Sales module yet, so no piece can be sold today and no sale, cost-snapshot
or profit record exists. **When Sales is built it must:**
- move a sold piece out of `in_stock` (e.g. to `sold`) in the same transaction that
  completes the sale. Leaving it `in_stock` would let a later purchase amendment
  rewrite its rate;
- keep its own copy of the sale value and the cost used, never reading them back
  from the live piece;
- not add its sold status to `RERATE_STATUSES`.

`test_rate_amendment_never_rewrites_a_sold_piece` simulates a sold piece by setting
`status='sold'` directly. It checks that the rate, value and update stamp are untouched
and that no rate-change audit entry is written. Re-check this when Sales lands. The
same rule should be reviewed for the other amendment propagations (dealer, invoice no,
section), which today update every live piece.

**Tagging idempotency (API contract).** `POST /inventory/tag` requires an `Idempotency-Key`
header (breaking change: clients that do not send it get 422). The key is stored in
`inventory_tag_requests` in the same transaction as the pieces it created:
- Same key + same request (same user) → the original result is returned (same status and
  body, header `Idempotent-Replayed: true`); nothing is tagged again.
- Same key + a different request → 409 `idempotency_conflict`, nothing changes, and
  `details.resolution` says what the key's record means for the caller's operation
  (`recorded_for_this_line` with the recorded result / `not_this_operation` / `undetermined`).
- Refusals raised after the key was re-checked under the purchase lock carry
  `details.idempotency_checked = true` (proof that nothing is committed under the key);
  refusals raised before that (401/403 authorisation, a receipt that cannot be loaded) do not.
- `GET /inventory/tag-requests/{key}` (needs `inventory:read`) returns the caller's own
  recorded tagging under a key, or 404 `not_found` with `details.recorded = false`; another
  user's record is never disclosed. It lets an employee who lost `inventory:create` resolve
  a request whose answer was lost.

**Known limitation — cross-origin deployments.** CORS allows any request header, so
`Idempotency-Key` passes, but `Idempotent-Replayed` is not in `expose_headers`. If the
frontend is ever served from a different origin than the API, the browser hides that
header: a replayed save is then reported as a normal success (no data impact). Today the
app is same-origin (the frontend proxies `/api`).

**Client recovery** (`frontend/src/features/inventory/tagOperations.ts`): each tagging
operation (key + exact request) is stored in `sessionStorage` before it is sent, with its
attempt count; tagging is refused when it cannot be stored. An answer that does not prove
"nothing committed" keeps the operation for an identical retry or a status check — including
a 403 on a retry. Stored entries that cannot be used (another format version, fingerprint
mismatch, damaged data) are kept unchanged, never sent, and block their line until resolved
by a status check of their key. Unresolved operations end when the browser tab is closed
(known limitation).

**Tagging idempotency records are kept indefinitely** (`inventory_tag_requests`,
migration `a9d4e1c7f3b2`): one small row per successful tagging operation. There is no
cleanup or retention job by decision; revisit only if the table's size ever matters.

## 11.17 QA Defect Resolution Sprint 1 (2026-11-30)

**Money convention** (`app/common/money.py`, frontend `src/core/money.ts`): two decimals,
nearest paisa, **ROUND_HALF_UP**. Money inputs (purchase: piece rate, rate/gm, MC value,
misc/stone cost, current rate, hallmark, TCS, round-off, TDS applicable amount; Non-Tag:
pcs/purchase rate, net MC, H/M charge, stone cost, total) are normalised on receipt, and
every calculated amount is rounded where it is produced; totals are sums of rounded
amounts (sub total + tax = total). Stored value, API answer, recalculation and tagged
asset values therefore agree and an unchanged re-save never drifts. Weights and
percentages are not money and keep their own precision (weight rounding: open decision).
Existing purchases are recalculated with this convention only when they are next edited
or amended (no automatic rewrite); the amendment log records any derived difference.

**Non-Tag Entry rules** (`inventory.service.validate_non_tag_entry`, mirrored in the form):
Product Type, Category, Subcategory, Purity, Section and Gross Wt (> 0) are required;
Less Wt must be between 0 and Gross Wt (Net Wt 0..Gross); Subcategory must belong to the
Category; Dealer and Product Label are optional. One 422 lists every problem in
`details.field_errors`; nothing is created.

**Master-data references** (`app/common/references.py`): new or changed ids (dealer,
product type, tax details, HSN, category, subcategory, section, tax, purity, product label,
floor / weight range / inward type / order type lookups) must exist and not be deleted,
else a field-specific 422 (`details.field_errors`, e.g. `items.0.category_id`). Checked
after authorisation; references a record already holds are not re-checked.

**Permission refusals** (`auth.deps.require_permission`) use the application error
envelope `{code: "permission_denied", message, details}` (403). 401s keep FastAPI's
`{detail}` shape. The tagging client treats a first-attempt envelope 403 as a definitive
refusal and keeps an earlier unresolved operation on a retry's 403 (status check remains
the recovery path).

**Piece tagging quantity**: the dialog keeps exactly what was typed and refuses empty,
zero, negative, fractional and over-pending quantities before any operation is stored or
sent (`features/inventory/tagQuantity.ts`).

## 12. Open Items (to confirm as we reach them)

- **Silver purities** the shop deals in (to seed the purity master) — needed for Phase 1. Admin can also add more via master data.
- **Employee Bank Details** and **Salary Details** field lists (not visible in current specs) — needed mid Phase 2.
- **UI screenshots** per phase (Customer/Dealer/Employee list + forms; Product Rate screen) — requested when each phase starts.
- **Real staff permission needs** — to fine-tune the Employee permission catalog.
- **Branding**: logo/primary color for the Silvix shell (optional; sensible default used otherwise).
- **Sales module**: sold pieces must leave `in_stock` so purchase amendments never rewrite them (see §11.16).
- **Business decisions from QA (2026-11-30)**: three are now owner-approved (§12.1);
  five remain open (§12.2).

### 12.1 Owner-approved QA decisions (approved and confirmed 2026-12-01 — implemented, steps 2–3 done)

**Implementation status (2026-12-01).** PUR-029, INV-015 and GM-012 are implemented with
their automated tests (sequence steps 2–3 below).
- *Still pending:*
  - the dataset script, the deferred PUR-029 unique-index migration and the single
    reset (steps 4–8);
  - assets tagged before INV-015 keep `purchase_rate = 0` (shown as `₹0.00 / g (pure)`)
    until that reset replaces them.
- *Additions made while implementing:*
  - A lock wait that runs out (SQLite "database is locked"; PostgreSQL
    lock_not_available / deadlock / serialization failure) now answers 503
    `database_busy` ("Nothing was saved. Please try again"), not an unexplained 500.
    The tagging client keeps such an operation for an identical retry.
  - The Inventory List rows now include `purchase_item_id` (used for the Purchase Rate
    unit).
  - The returned Pending G.Wt after tagging is computed from the stored 3-decimal
    weights.

These are approved requirements. On 2026-12-01 the owner reviewed the recommended
defaults for every implementation detail and confirmed them. **All earlier questions
are resolved**, and nothing in this section may be reinterpreted during
implementation. The only item intentionally left for later is the database-level
unique index for PUR-029 (deferred, see below).

**Implementation sequence (agreed 2026-12-01):**
1. Finalise the implementation requirements (this section).
2. Implement PUR-029, INV-015 and GM-012 (application code and automated tests).
3. Review the code and run the full automated and regression QA.
4. Prepare the reproducible test-dataset script under `backend/qa/` and show it for
   review (not run before approval).
5. Write, review and test the deferred PUR-029 unique-index migration (final
   clean-database step).
6. Run the single full database reset (§12.3): build the clean database with the
   approved migrations, including the deferred index, and the seed.
7. Create the approved test dataset and verify the new database.
8. Back up the old database (verified), swap, rotate `SECRET_KEY`, restart, and run
   browser QA on the same local backend and database.

#### PUR-029 — Duplicate dealer invoice numbers are rejected

**Approved rule.** A dealer's invoice number is accepted only once for that dealer.
The same invoice number may be used by a different dealer. A duplicate is rejected
with an error dialog; nothing is saved.

**Error dialog.**
- Header: `Failed`.
- Message: `<invoice no> - Invoice Already Generated. Try Another`. The invoice number
  is filled in as the user entered it, trimmed (e.g. `1234568 - Invoice Already
  Generated. Try Another`).
- One button: `OK`.
- Style: red header, failure icon, the message, an acknowledgement button — following
  the owner's error-dialog reference.

**Owner-confirmed rules (resolved 2026-12-01).**

| Topic | Rule |
|---|---|
| Who reserves an invoice no | **Drafts and posted purchases** reserve their Dealer + Invoice No. **Cancelled purchases and deleted (soft-deleted) drafts release it.** |
| When it is checked | On every save that **creates or changes** the Dealer + Invoice No combination: draft creation, draft edit, posting and amendment. A purchase is never a duplicate of itself. |
| Spaces | Leading and trailing spaces are removed (also in the stored value). |
| Case | Comparison is case-insensitive: `inv-101` = `INV-101`. |
| Inner spaces / punctuation | Significant: `INV 101` ≠ `INV-101` ≠ `INV101`. |
| Blank invoice no | Allowed on drafts and never a duplicate. Posting still requires an Invoice No (existing rule). |
| Enforcement | Server-side check under the **dealer-row lock**. Two simultaneous requests for the same dealer/invoice pair can never both succeed. |
| Database unique index | **Deferred** to the final clean-database stage (below). The application-level protection is complete without it and is not weakened. |

**Examples / acceptance criteria.**

| # | Dealer | Invoice No | Already on file | Expected |
|---|---|---|---|---|
| 1 | Dealer A | INV-101 | — | Accepted |
| 2 | Dealer A | INV-101 | Dealer A / INV-101 (draft or posted) | Rejected: `INV-101 - Invoice Already Generated. Try Another` |
| 3 | Dealer A | INV-102 | Dealer A / INV-101 | Accepted |
| 4 | Dealer B | INV-101 | Dealer A / INV-101 | Accepted |
| 5 | Dealer A | ` inv-101 ` | Dealer A / INV-101 | Rejected: `inv-101 - Invoice Already Generated. Try Another` |
| 6 | Dealer A | INV 101 | Dealer A / INV-101 | Accepted (inner space is significant) |
| 7 | Dealer A | INV-101 | Dealer A / INV-101, **cancelled** | Accepted (cancelled releases) |
| 8 | Dealer A | INV-101 | Dealer A / INV-101, **deleted draft** | Accepted (deleted draft releases) |
| 9 | Dealer A | (blank, draft) | another Dealer A draft with a blank invoice | Accepted |
| 10 | Amendment: Dealer B → Dealer A on a posted INV-101 | | Dealer A / INV-101 | Rejected |
| 11 | Amendment of other fields only | | (its own pair) | Accepted |
| 12 | Two simultaneous creates: Dealer A / INV-200 | | — | Exactly one accepted, the other rejected |

A rejected save creates and changes nothing: no purchase, line, audit or change-log
row.

**Implementation plan.**

- *Backend.*
  - `purchases/schemas.py`: `invoice_no` is stripped of leading and trailing spaces on
    input.
  - New shared helpers in `purchases/lifecycle.py`:
    - `invoice_key()`: trimmed, case-insensitive key computed in Python, one
      function used everywhere;
    - `ensure_invoice_unique(session, purchase, dealer_id, invoice_no)`.
  - What `ensure_invoice_unique` does:
    - When the invoice is blank or the dealer is missing, it does nothing.
    - Otherwise it takes `lock_row(session, Dealer, dealer_id)`.
    - It then selects that dealer's purchases that are not deleted, have status
      draft or posted, and are not this purchase.
    - It compares their keys and raises `DuplicateInvoiceError`: 409, code
      `duplicate_invoice`, message as above, details `{invoice_no, dealer_id}`.
  - Called from `service.create_purchase`, `update_draft` and `amend_purchase` when
    the pair is new or changed, and always from `post_purchase`.
  - Placement: after authorisation, reference validation and loading. Lock order is
    always purchase → dealer, so no deadlock with other purchase operations.
  - Cancellation (`cancel_purchase`) and draft deletion need no change: their status
    and `is_deleted` already exclude them.
- *Frontend.*
  - New shared `FailedDialog` component: red header `Failed`, failure icon, message,
    `OK`.
  - `PurchaseFormPage.tsx` shows it for `duplicate_invoice` on Save Draft, Save &
    Post and Amend; the form keeps its values.
  - The server is authoritative; there is no client-side duplicate list.
- *Migration now:* none (deferred, below).
- *Concurrency:* serialised by the dealer-row lock (a write lock on SQLite and a row
  lock on PostgreSQL). It is tested with concurrent requests on SQLite; the
  PostgreSQL variant is added to the opt-in PostgreSQL tests.
- *Tests.*
  - New: a backend test file with acceptance rows 1–12, plus:
    - case and space normalisation;
    - posting a draft whose pair is held by another draft;
    - a rejected save leaves no rows;
    - concurrent creates.
  - New: frontend tests for the dialog message.
  - Existing tests and QA harness cases that create the same invoice twice for one
    dealer (e.g. PUR-029, the P027 cases) are updated to use distinct invoices or to
    expect the rejection.

**Deferred — database-level unique index (planned final clean-database step; NOT
implemented now).**
- *What.*
  - A new Alembic revision adds `purchases.invoice_no_key`: String(60), not null,
    default `''`, the normalised key written by the application on every save.
  - It also adds a partial unique index `uq_purchases_dealer_invoice_key` on
    `(dealer_id, invoice_no_key)`, covering only rows that are not deleted, have
    status draft or posted, have a non-blank key and have a dealer. It uses
    `sqlite_where` / `postgresql_where`, which both engines support.
  - In the same change, the `Purchase` model declares the column and index, the
    helpers write and query `invoice_no_key`, and an `IntegrityError` on this index is
    mapped to the same `duplicate_invoice` 409. The dealer-row lock and the
    application check stay in place: the index is a safety net, not a replacement.
- *Where it sits in Alembic.*
  - It is appended to the chain as the new head, with `down_revision` set to the head
    at that time (today `a9d4e1c7f3b2`).
  - It is written only after the three features are implemented and reviewed, so the
    clean database is built by `alembic upgrade head` straight through it.
  - `upgrade()`:
    - adds the column;
    - fills it for existing rows with the same Python normalisation (a no-op on the
      clean database);
    - checks for reserving duplicates and **aborts with a clear message if any exist**
      (it never deletes or changes data);
    - creates the index.
  - `downgrade()` drops the index and then the column (batch mode on SQLite).
- *How it is tested before the reset.*
  - `alembic upgrade head` on an empty file, then `alembic check` (models and
    migrations agree).
  - A `downgrade -1` / `upgrade head` round trip on a scratch file.
  - `upgrade head` on a **copy** of the old dummy database must **abort** on its
    duplicates. This proves the guard; the real file is never touched.
  - Backend tests: the index rejects a duplicate that bypasses the application check;
    cancelled and deleted rows are outside the index; the API answer is the same
    `duplicate_invoice` 409.
  - The full suite (tests build the schema from the models, so they include the
    index). PostgreSQL, if a test server is available.
- *Approval.* The migration and its model change are application changes and are
  shown for review before they are applied to the clean database.

#### INV-015 — Every asset shows its purchase line's rate with its unit

**Approved rule (display confirmed 2026-12-01).**

| Transaction Type | Purchase Rate shown | Source |
|---|---|---|
| Piece | `₹250.00 / piece` | the line's Piece Rate (`products.pcs_rate`, copied at tagging, re-rated by amendments while `in_stock`, §11.16) |
| gm (and legacy lines) | `₹800.00 / g (pure)` | the line's Rate/Grm (`purchase_items.rate_per_gram`), the rate per gram of **pure (fine)** weight, not gross weight |
| Non-Tag Entry | unchanged: the Purchase Rate typed on its form, with **no** unit | the asset's own `purchase_rate` |

**Owner-confirmed rules (resolved 2026-12-01).**
- gm assets inherit the line's Rate/Grm **at tagging**.
- A later authorised **Rate/Grm amendment** updates the stored and displayed rate of
  the line's assets that are still **`in_stock`**, with one audit entry per asset.
  **Voided and reversed** assets keep their historical rate; future sold assets must
  too (§11.16 Sales dependency).
- **Legacy lines** (no Transaction Type) are treated as gm.
- The gm tagging dialog's existing **per-piece rate field is unchanged**: it still
  sets the asset's Pcs Rate and Total Amount.
- **No change** to the Pcs Rate, MC, H/M or Total Amount calculations; no new
  pricing formula.
- The Inventory List and Asset Details (and the printed asset sheet) show the same
  amount and unit.
- Purchase-to-inventory links (`purchase_item_id`, Receipt No) are kept.

**Acceptance criteria.**

| # | Scenario | Expected |
|---|---|---|
| 1 | Piece line, Piece Rate 250 → tag 1 | List and Details: `₹250.00 / piece` |
| 2 | gm line, Rate/Grm 800 → tag 2 pieces | each asset `purchase_rate` = 800.00; List and Details: `₹800.00 / g (pure)` |
| 3 | Same, tagging dialog per-piece rate 40 | Pcs Rate 40.00 and Total Amount 40.00, unchanged by INV-015 |
| 4 | Amend that line's Rate/Grm 800 → 820 (one asset in stock, one voided) | in-stock asset `₹820.00 / g (pure)` + one `purchase_rate_amend` audit entry; voided asset keeps `₹800.00 / g (pure)`, no entry |
| 5 | Cancel a purchase whose gm assets were re-rated | reversed assets keep the rate they had |
| 6 | Non-Tag entry with Purchase Rate 125.50 | shows `125.50` with no unit, as today |
| 7 | Legacy-line asset | shown like gm (`/ g (pure)`) |

**Implementation plan.**
- *Backend.*
  - `inventory/tagging.py`, gm path: set `purchase_rate = money(line.rate_per_gram)`
    on each new asset. Nothing else changes.
  - `purchases/lifecycle.py`: extend the amendment propagation. A changed
    `rate_per_gram` on a gm or legacy line updates `purchase_rate` on that line's
    `in_stock` assets only (the same `RERATE_STATUSES` allow-list as Piece), with a
    `purchase_rate_amend` audit entry each (old → new).
  - No schema change (the existing `products.purchase_rate` column is used); the API
    shape is unchanged.
- *Frontend.*
  - `assetDisplay.purchaseRateDisplay` returns the amount and a unit:
    - Piece → `piece`;
    - an asset with a purchase line that is not Piece → `g (pure)`;
    - Non-Tag (no purchase line) → none.
  - `InventoryListPage.tsx` (column and export), `AssetDetails.tsx` (details and
    printed sheet) use it.
- *Migration:* none.
- *Tests.*
  - New backend: acceptance rows 2–5 and 7; the amendment re-rate is limited to
    `in_stock` assets and writes its audit entries.
  - Frontend `assetDisplay.test.ts` updated for the unit rules (rows 1, 2, 6, 7).
  - Existing Piece re-rating tests must still pass unchanged.

#### GM-012 — Overweight tagging is blocked

**Approved rule.** The cumulative gross weight tagged against a purchase line may never
exceed the line's purchased gross weight. A request that would exceed it is rejected
completely: no asset is created and Pending G.Wt does not change. Both earlier display
options (a negative Pending G.Wt, or zero with a warning) are rejected by the owner.

**Error dialog.**
- Header: `Failed`.
- Message: `Cannot tag X g. Only Y g is available for tagging against this purchase.`
  X is the request's total gross weight and Y the line's available gross weight,
  both to 3 decimals.

**Owner-confirmed rules (resolved 2026-12-01).**
- **Zero tolerance.** The tagged total may **equal** the purchased gross weight but
  never exceed it. The existing 0.050 g tolerance and the after-the-fact warning are
  removed.
- **Precision.** Each piece's gross weight is rounded to 3 decimals exactly as it is
  stored, the pieces are summed, and the total is compared with the stored purchased
  Gross Wt minus the stored tagged weight. There is no other tolerance. CALC-016
  stays open; the check follows the stored precision automatically.
- **Voided assets release their weight**, as they release their quantity. Reversed
  assets exist only on cancelled purchases, which cannot be tagged.
- **Legacy lines** follow the same strict rule (every line tagged by weight).
- **Order of checks:** piece quantity first, then gross weight. A request over both
  limits gets the piece-quantity error.
- A rejected request creates no asset, writes no idempotency record and leaves Pending
  G.Wt unchanged. The frontend treats it as a **definitive refusal**: its stored
  operation is cleared, not retried.
- The backend enforces the rule under the existing **purchase lock**. The frontend
  prevents the request when it can, but the backend is authoritative.

**Example / acceptance criteria.**

| # | Purchased G.Wt | Already tagged | Available | Attempt | Expected |
|---|---:|---:|---:|---:|---|
| 1 | 12.000 g | 7.500 g | 4.500 g | 5.000 g | Rejected: `Cannot tag 5.000 g. Only 4.500 g is available for tagging against this purchase.` |
| 2 | 12.000 g | 7.500 g | 4.500 g | 4.500 g | Accepted; Pending G.Wt 0.000 g |
| 3 | 12.000 g | 7.500 g | 4.500 g | 4.501 g | Rejected (no tolerance) |
| 4 | 12.000 g | 7.500 g | 4.500 g | 2.000 g + 2.000 g (one request) | Accepted; Pending G.Wt 0.500 g |
| 5 | 12.000 g | 7.500 g | 4.500 g | 2.500 g + 2.500 g (one request) | Rejected; nothing tagged |
| 6 | 12.000 g | 7.500 g | 4.500 g | two simultaneous requests of 3.000 g | One accepted; the other rejected: `Cannot tag 3.000 g. Only 1.500 g is available …` |
| 7 | 12.000 g | 12.000 g, then one 2.000 g asset voided → 10.000 g | 2.000 g | 2.000 g | Accepted (voided weight released) |
| 8 | line of 2 pcs / 12.000 g, nothing tagged | | | 3 pieces totalling 13.000 g | Rejected with the **piece-quantity** message |
| 9 | Any rejection | | | | No asset and no idempotency record; Pending unchanged; refusal carries `idempotency_checked = true` |
| 10 | Replay of an accepted request (same key) | | | | Original result returned; not re-checked; nothing tagged twice |

**Implementation plan.**
- *Backend* — `inventory/tagging._tag_items`, for weight-based lines (gm and legacy).
  - Right after the existing quantity check, still under the purchase lock and
    before the idempotency record and any asset is written:
    - attempted = Σ `_q(piece gross, 3 dp)`;
    - available = `_q(line.gross_wt)` − tagged gross (`tagged_totals`, which already
      excludes voided assets).
  - If attempted > available, raise `TagWeightExceededError`: 409, code
    `tag_weight_exceeded`, message as above, details `{attempted_g, available_g}`.
  - The existing wrapper adds `idempotency_checked = true` to every refusal raised
    after the key is re-checked under the lock.
  - Remove `_WT_TOLERANCE` and the weight warning. `TagResult.warnings` stays in the
    API (empty) for compatibility.
  - An amendment still may not reduce a line's Gross Wt below its tagged weight
    (unchanged, §11.13).
- *Frontend.*
  - `ReceiptTaggingPage.tsx`, gm dialog: block Save when the entered total (3 dp)
    exceeds the line's Pending G.Wt. Show the same message in the `FailedDialog`, and
    send no request and store nothing.
  - Show the server's `tag_weight_exceeded` refusal in the `FailedDialog` and refresh
    the line figures.
  - `tagOperations.ts`: the refusal (409 envelope with `idempotency_checked`) clears
    the stored operation, like the existing quantity refusal.
- *Migration:* none.
- *Concurrency:* the purchase-row lock already serialises tagging, amendment, void and
  cancellation of a purchase, and the weight is recounted inside it. New concurrency
  test: two simultaneous requests (row 6) on SQLite → exactly one 201, one 409, and
  the tagged total ≤ purchased. The PostgreSQL variant goes in the opt-in tests.
- *Idempotency:*
  - a replayed accepted request returns its original result before any check
    (row 10);
  - a rejected request records no key, so the same key may be used for a corrected
    request.
- *Tests.*
  - New backend tests for rows 1–10.
  - New frontend tests for the pre-send block, the message and the definitive
    refusal.
  - Existing tests that expect the overweight warning (`test_tagging.py` near
    line 107, `test_piece_tagging.py` near line 205) and QA harness cases
    (E2E-015 / gm overweight) are updated to expect the rejection.

#### Regression scope for the implementation (all three)

- Run the full backend suite, frontend tests, typecheck and production build.
- Re-run the live and isolated QA harnesses with expectations updated for the three
  rules.
- Specific flows to re-test:
  - gm tagging and Piece tagging (quantity rules unchanged);
  - idempotent replay, conflict and recovery;
  - purchase create / edit / post / amend (including the Piece re-rating) / cancel /
    delete draft;
  - void and re-tag;
  - permission refusals;
  - money rounding (Sprint 1);
  - the inventory list export and the asset print sheet.

### 12.2 Open QA decisions (unresolved — do not implement)

- **CALC-015** — tax-inclusive purchase entry.
- **CALC-016** — weight rounding convention.
- **INV-012** — voided assets in the Inventory List.
- **IDEM-024B** — recovery of an unreadable tagging operation without a usable key.
- **DB-014** — the old QA database record written before the money fix (purchase 63,
  line 70: Piece Rate 10.125, Tot P.Rate 20.24). **Cleanup authorised 2026-12-01**:
  it is removed by the controlled reset in §12.3. It stays listed here until the reset
  has been executed and verified.

### 12.3 Development database reset (approved 2026-12-01 — runs ONCE, after implementation; NOT executed)

`backend/silvix.db` holds only dummy/testing data — no shop or production data,
including records not labelled QA. The owner prefers a clean, consistent dummy
database to keeping old QA records.

**Approvals (2026-12-01).**
- **Full reset — approved.** The whole database is replaced; rows are not deleted
  selectively. All relationships and integrity must hold in the new database.
- **Test-only dataset script — approved to prepare** under `backend/qa/`. The script
  is shown to the owner, with its execution flow, before it is ever run. It must:
  - create records through the application's API and business logic;
  - never bypass validations or write tables directly;
  - be reproducible;
  - refuse to run outside the development/testing environment.
- **`SECRET_KEY` rotation — approved**, during the reset. A new secure value is
  generated into `backend/.env` (git-ignored). It is never printed to the terminal,
  reports or tracked files. Every existing access and refresh token becomes invalid,
  so everyone signs in again.
- **Timing — once, after implementation.** The database is reset only after PUR-029,
  INV-015 and GM-012 are implemented, reviewed and covered by the full automated and
  regression QA. It also waits for the test-dataset script to be reviewed and for the
  deferred PUR-029 unique-index migration to be written, reviewed and tested (§12.1,
  implementation sequence steps 1–5). Until then the current dummy database stays as
  it is.
- **PUR-029 unique index — deferred to this reset.** It is not created now. It is
  included in the migration chain the clean database is built from (step 1 below).
  The application-level check under the dealer-row lock is complete without it.

**Why a full reset rather than deleting selected rows.**
- The transactional data forms one graph:
  - `purchases` → `purchase_items` → `products` / `inventory_tag_requests` /
    `purchase_change_logs`;
  - `audit_logs` points to purchases, lines, products, users and other records by
    `entity_type` / `entity_id`, with no foreign key;
  - QA master data (dealers, categories, subcategories, users) is referenced by
    those rows.
- Removing only the anomalies would leave receipt-number gaps, change logs and audit
  entries for records that no longer exist, and lines whose tagged/pending figures
  were derived from deleted pieces.
- Rebuilding from migrations and the seed, then creating a small dataset through the
  API, gives:
  - foreign-key integrity;
  - an audit entry for every record;
  - purchase totals computed by the current code;
  - data created entirely under the new rules.
- The reset removes the 12 duplicate dealer invoices, the 3 over-weight lines, the 39
  gm assets without a Purchase Rate, legacy lines, and DB-014.

**Procedure (stop on any failure; `backend/silvix.db` is untouched until step 6).**

1. **Build the new database beside the old one** (`backend/silvix_new.db`,
   git-ignored). The running backend is not affected.
   - With `DATABASE_URL` pointing to the new file: `alembic upgrade head` (latest
     migrations, ending with the reviewed PUR-029 unique-index revision), then
     `python -m app.seed` (masters and the seed admin from `.env`).
   - The seed prints the admin password, so its output goes to a git-ignored file and
     is never shown.
   - Check: Alembic at head, `alembic check` clean, `integrity_check` ok,
     `foreign_key_check` empty, and `uq_purchases_dealer_invoice_key` present.
2. **Create the test dataset.** Run the approved script against the new file only.
   - It drives the FastAPI application in-process through its real HTTP API, so
     authentication, permissions, validation, services and audit all apply.
   - Generated passwords go to git-ignored files under `backend/backups/`.
   - The dataset has no duplicate dealer invoice and no over-weight line. It
     exercises the new rules (rejected duplicate, rejected overweight tagging,
     Purchase Rate per gram) as part of its own checks.
3. **Verify the new database (read-only).**
   - integrity ok; 0 foreign-key violations; Alembic at head;
   - purchase header totals = the sum of their active lines, recomputed with the
     current money rules;
   - for every line: tagged pieces ≤ Purchased Qty, and tagged G.Wt ≤ purchased
     G.Wt;
   - Piece assets carry their line's Piece Rate, and gm assets their line's
     Rate/Grm;
   - every idempotency record's tags exist on its line; no orphan inventory;
   - no dealer/invoice duplicates;
   - every created user can sign in with its recorded credentials, and refused users
     are refused.
4. **Back up the old database (verified).**
   - Stop the backend; it holds the SQLite file open.
   - Copy `backend/silvix.db` with SQLite's backup API to
     `backend/backups/silvix_pre_reset_<timestamp>.db`.
   - Verify the copy: `integrity_check` ok; same row counts as the original;
     SHA-256 recorded.
5. **Rotate `SECRET_KEY`** in `backend/.env`.
   - First copy the current `.env` to `backend/backups/` (git-ignored) for rollback.
   - Then write a new random value without displaying it. Only the presence and length of the key are checked.
6. **Swap.**
   - Rename the old file to `backend/backups/silvix_replaced_<timestamp>.db`.
   - Move `silvix_new.db` to `backend/silvix.db`.
   - Restart the existing local backend (same command, port 8000). The frontend keeps
     running.
7. **Check authentication.**
   - Old tokens are refused (401).
   - The seed admin, `dev_admin` and the test users sign in.
   - Permission refusals return the `permission_denied` envelope.
8. **Manual browser QA** on the same local backend and database. This includes the
   PUR-029, INV-015 and GM-012 acceptance scenarios and the main regression flows.
9. **Rollback** (any time before the new database is accepted):
   - stop the backend;
   - restore the backup to `backend/silvix.db`;
   - restore the previous `SECRET_KEY` from a git-ignored copy made at step 5;
   - restart.

   The old-database backup is kept at least until the new database is verified and
   accepted.

**Consequences.**
- All existing dummy users, customers, employees, dealers, purchases, inventory,
  rates and audit history are replaced.
- Receipt numbers restart at `…0001`.
- Historical QA reports keep describing the database of their run (their record ids
  and receipt numbers no longer exist) and are not edited.
- The old QA credential files become obsolete. They are kept in `backups/`
  (git-ignored) with the old database backup.
```
