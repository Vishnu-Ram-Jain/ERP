# Silvix ERP: sending invoices on WhatsApp (implementation plan, revision 3)

Status: **approved by the owner on 2026-12-22; phase 1 implemented on `feature/whatsapp-integration`.**
Revision 2 recorded the owner's decisions D1–D15 and the nine required corrections. Revision 3 (2026-12-22) records
the owner's later decisions:

- **Webhook-ready V1 (D2 amended).** V1 works fully without any webhook infrastructure. Everything delivery status
  needs (the status-events table, the delivery columns, the webhook endpoint, signature checks) is built in V1 and
  stays off. When a public HTTPS route exists, the Admin switches **Delivery status** on in Settings → WhatsApp
  Integration (one switch; it refuses until `WHATSAPP_APP_SECRET` and `WHATSAPP_WEBHOOK_VERIFY_TOKEN` are set).
- **D16 approved:** a customer can be marked "No WhatsApp"; the send dialog then asks for a number instead of
  suggesting one.
- **D2 correction:** without webhooks, some failures arrive only asynchronously (for example 131026, a number not on
  WhatsApp). Meta first accepts such a message, so V1 without webhooks shows it as **Accepted**, not Failed. The
  screens say so plainly while delivery status is off.

The operational documents are `docs/WHATSAPP_MODULE.md` (how it works) and `docs/WHATSAPP_SETUP.md` (owner setup).

Labels: **[Owner]** = your decision or requirement · **[Code]** = a fact read in the repository · **[Recommended]**
= my technical recommendation · **[Approve]** = a point that still needs your yes (listed in §17).

---

## 1. Executive summary

**What V1 does** **[Owner]**
- After a **customer** bill is saved, the confirmation dialog opens automatically (D8, D7).
- The dialog shows the customer, the bill number and date, and the recipient number with its source. The employee
  can check or correct the number, then presses **Send to WhatsApp**. Nothing is ever sent automatically.

**How it sends**
- The server prints the **same `InvoiceDocument` component** to a PDF with Playwright headless Chromium (D1).
- It stores the PDF as an **immutable revision** and sends it through Meta's Cloud API as an approved English
  **Utility template** with a Document header. The template carries the customer name, shop name, invoice number and
  invoice date, and no amounts (D4).
- The send runs in a background loop inside the API process, completely outside the Sales save (D2, correction 6).

**What the employee sees**
- Only what Meta has actually confirmed: **Accepted by WhatsApp**, **Failed**, or **Not confirmed** (a timeout after
  the send request, which is never retried automatically).
- With **Delivery status** switched on (webhooks, D2 amended): **Sent**, **Delivered**, **Read** and asynchronous
  **Failed** from Meta's reports. Off, "Accepted" does not mean delivered, and asynchronous failures are not seen.

**Numbers** **[Owner D6, D12, D14]**
- The WhatsApp number is captured when a customer is created (existing creation flows) and kept in a separate
  `customer_whatsapp_numbers` history table. Existing customers get it filled in automatically.
- The registered mobile is offered only as a clearly labelled suggestion.
- There is **no consent question or checkbox**.

**Sales stays untouched** **[Owner, correction 6]**
- No backend Sales or Customer file changes, and no financial logic changes.
- Frontend touch points (exact list in §16):
  - `AddSalePage.tsx`: one line, the address after save.
  - `SaleViewPage.tsx`: one component mounted next to Print.
  - Customer creation and profile screens: an additive WhatsApp-number field and card.

---

## 2. Repository findings (verified 2026-12-22)

| Item | Finding |
|---|---|
| Base branch | `feature/purchase-settlement-manual-qa` at `ee2ec862` (PR #42, CI success). `master` `07230aec` has the same files. Every other remote branch is contained in the integration branch. **Base for `feature/whatsapp-integration`: the integration branch** (re-fetched at branch creation). |
| Stack | FastAPI, async SQLAlchemy, SQLite (shop) / PostgreSQL (CI). `httpx==0.28.1` already pinned. |
| Background jobs | None (no queue, scheduler or `lifespan`; `app/main.py` line 52). |
| Config | `app/core/config.py` (pydantic-settings, `.env`). |
| Private files | `app/core/uploads.py` (`storage_dir`, `category/<id>/<hex>.pdf`, PDF check, `file_response`). |
| Audit | `app/audit/service.py` `record_audit`. |
| Idempotency | The `Idempotency-Key` header pattern in Sales, coupons, dealer transactions and expenses. |
| Permissions | `app/rbac/permissions.py`. Admin = superuser; Employee has no defaults (`seed.py` 171–186). |
| Menus | `components/navigation/navConfig.tsx` (Settings 227–240; Sales menu). |

---

## 3. Customer and Sales workflow findings **[Code]**

- **After a save** (`AddSalePage.tsx` 272–276): `message.success(...)`, an optional print window, then
  `navigate('/sales/{id}')`.
- **Saved bill screen** (`SaleViewPage.tsx`): Print is at line 81. It already opens dialogs from the address
  (`?collect=1`, `?cancel=1`, `?edit=1`, lines 45–60).
- **Every bill has a party** (`sales/models.py` 100–128): a customer bill requires `customer_id`. It keeps the
  snapshots `party_name`, `party_mobile` and `bill_no`. There is no walk-in bill without a Customer record
  (kept, D14).
- **New customers** are created in two existing flows:
  1. `NewCustomerModal` in `customers/CustomerPicker.tsx` (lines 35–59: Name, Mobile, Pincode, Address, GSTIN →
     `useCreateCustomer`). It is used by Add Sale and by `orders/OrderFormPage.tsx`.
  2. `customers/CustomerFormPage.tsx` (create and update, lines 104–110).
  - The customer is shown on `customers/CustomerProfilePage.tsx`.
- **Customer mobile:**
  - One per customer, required, stored as typed. `mobile_normalized` holds 10 digits with no country code and is
    unique among customers that are not deleted.
  - The server checks nothing beyond "not empty"; the dialog checks `^\+?[0-9 ]{10,15}$`.
  - So the mobile may be a landline, a placeholder or a foreign number. It is **not** proof of a WhatsApp number
    or of opt-in.
- **The invoice already marks edits:**
  - `InvoiceDocument.tsx` line 84 prints "Revised on DD-MM-YYYY" for an edited active bill.
  - A cancelled bill prints a CANCELLED watermark (lines 65–67, 85).
  - So a revised PDF is labelled by the existing design; **no invoice design change is needed**.

---

## 4. Invoice and PDF findings **[Code]**

**The data the PDF needs, and where it comes from today:**
- Invoice data: `sales/invoice.py` `build(session, sale_id)`, built from the bill's snapshots, with no cost fields.
- Printable data: `GET /api/sales/{id}/invoice` (`sales/router.py` 202–207) returns the invoice plus the current
  print settings (`print_settings.service.current`), the logo flag and the settings version.
- The coupon name for the invoice: `GET /api/coupons/by-bill/{id}` → `redemption.on_saved_bill(...,
  full_codes=<user's right>)` (`coupons/router.py` 220–223).

**How it is laid out:** `SalePrintPage.tsx` puts `InvoiceDocument` on an A4/A5 `@page`, with the logo and the
coupon name.

**What this plan does with it:**
- **Today, no server PDF exists.** D1 approves Playwright headless Chromium printing the same component.
- **Layout follows the current print settings.** The sent PDF is therefore stored, so the exact file the customer
  received is preserved (correction 1).
- **The coupon code on the PDF follows the requesting employee's right**, exactly as on that employee's Print
  (`full_codes` of `requested_by`).

---

## 5. Provider (decided)

**Meta WhatsApp Cloud API, direct** **[Owner D3, D13]**
- On a **new dedicated number**. The shop's existing WhatsApp number is not touched.
- One English Utility template.
- The shop pays Meta through its own payment method.
- No marketing and no promotional templates.
- Unofficial methods are excluded.

**Calls V1 makes** (all through `httpx`; the Graph API version is a setting):
1. `POST /{phone-number-id}/media`: upload the PDF (`type=application/pdf`). It returns a media id, valid 30 days.
2. `POST /{phone-number-id}/messages`: the template, with a DOCUMENT header (`{id, filename}`) and the body
   parameters. It returns a `wamid` and means **Accepted**.
3. Test connection, which sends nothing:
   - `GET /{phone-number-id}?fields=display_phone_number,verified_name,quality_rating`
   - `GET /{waba-id}/message_templates?name=<template>`: is it APPROVED, in the configured language, Utility, with
     a Document header?

**Template (V1)** **[Owner D4]**, wording to be finalised by you:
- Name `invoice_pdf` · Category **Utility** · Language **English** (code exactly as approved, e.g. `en`).
- Header: **Document**, our PDF. File name `Invoice S2627-00005.pdf`, or `Invoice S2627-00005 (revised).pdf` for
  an edited bill.
- Body: "Dear {{1}}, thank you for shopping at {{2}}. Please find attached your invoice {{3}} dated {{4}}."
  - {{1}} customer name (bill snapshot) · {{2}} shop name (Bill Print Configuration seller name) · {{3}} bill no ·
    {{4}} bill date DD-MM-YYYY.
- Footer (optional): "This is an automated message for your invoice."
- **No Bill Total, no Net Payable**, no links, no offers.

---

## 6. Architecture and message flow

```mermaid
sequenceDiagram
    participant E as Employee (browser)
    participant API as Silvix API
    participant DB as Database
    participant W as Send worker (asyncio loop in the API process)
    participant R as Headless Chromium (Playwright)
    participant M as Meta Cloud API
    E->>API: POST /api/sales (existing, unchanged; own transaction)
    API-->>E: bill saved, navigate to /sales/{id}?whatsapp=1
    E->>API: GET /api/whatsapp/sales/{id} (eligibility, suggested number + source, attempts)
    E->>API: POST /api/whatsapp/sales/{id}/send (Idempotency-Key; recipient as shown or corrected)
    API->>DB: insert message (pending) in its own short transaction
    API-->>E: 202 + message id (the dialog polls)
    W->>DB: claim (pending -> rendering, lease)
    W->>DB: create one-time render ticket (hash stored)
    W->>R: fresh context, ticket in page memory, open /render/invoice
    R->>API: POST /api/whatsapp/render  (X-Render-Ticket)
    API->>DB: consume ticket (single use), build invoice payload
    R-->>W: PDF bytes
    W->>DB: new immutable document revision (or reuse) -> uploading
    W->>M: upload media -> media id -> ready_to_send
    W->>DB: write-ahead: sending (send_started_at)
    W->>M: send template
    M-->>W: wamid -> accepted   |  definite error -> failed  |  timeout/5xx -> uncertain
```

**Why a loop and not a queue** **[Recommended]**
- The shop runs one uvicorn process.
- A database outbox table and one `asyncio` task started by a new `lifespan` in `app/main.py` are enough. There is
  no Redis or Celery.
- Pending work survives restarts.
- Claims are conditional `UPDATE`s, safe on SQLite and PostgreSQL, and also safe if more processes are added later.
- Network calls never run inside a database transaction.

---

## 7. Final database schema (V1: one additive, reversible migration) [Approve]

No change to any existing table. All new tables:

### 7.1 `whatsapp_settings` (one row, nothing secret)
`id` (=1), `enabled` (bool, default false: the Admin's on/off switch), `webhooks_enabled` (bool, default false:
delivery status), `last_test_at`, `last_test_ok`, `last_test_detail` (text, no secrets), `last_webhook_at`,
`version`, `updated_by` (FK users), `updated_at`.
The integration works only when `enabled` is on **and** the `.env` values are present (§10); delivery status only
when also `webhooks_enabled` is on and the two webhook secrets are present.

### 7.2 `customer_whatsapp_numbers` (history; D6; never overwritten)
| Column | Notes |
|---|---|
| `id` | |
| `customer_id` | FK customers, indexed |
| `number_e164` | e.g. `+919848012345`; null only for a "No WhatsApp" row |
| `no_whatsapp` | bool: the customer has no WhatsApp or asked not to receive invoices on it [Owner D16] |
| `source` | `customer_created` · `customer_profile` · `send_dialog` |
| `is_current` | bool. **Partial unique index: one current row per customer** |
| `set_by`, `set_at` | FK users, time |
| `source_sale_id` | FK sales, when saved from the send dialog |
| `ended_by`, `ended_at`, `end_reason` | set when a newer row replaces it: `corrected` · `removed` · `no_whatsapp` |

- A check constraint makes `no_whatsapp` and `number_e164` exclusive.
- A correction **inserts a new current row and ends the old one** in one transaction, with `record_audit` and
  masked numbers. Nothing is updated in place except the three `ended_*` columns of the row being replaced.
- Numbers are not unique across customers: family members may share one.

### 7.3 `whatsapp_documents` (immutable PDF revisions; correction 1)
| Column | Notes |
|---|---|
| `id` | |
| `sale_id` | FK sales |
| `revision_no` | 1, 2, 3… **unique (`sale_id`, `revision_no`)** |
| `bill_no` | snapshot |
| `bill_state` | the bill's state when rendered: status + latest bill event (e.g. `active:ev3`; built in phase 3: collections and deliveries change the invoice too, DECISION_LOG 2026-12-23), read via `sales.service.load` / `events_of` (read only) |
| `is_revised` | true when the bill had an edit; the file name says "(revised)" and the PDF shows "Revised on …" |
| `print_settings_version`, `paper_size` | what layout produced it |
| `storage_key` | unique, write-once (`whatsapp/<sale_id>/<hex>.pdf`) |
| `sha256`, `size_bytes`, `page_count` | integrity |
| `rendered_for_message_id` | FK whatsapp_messages (the attempt that created it) |
| `created_at` | |
| `file_expires_at` | `created_at` + `WHATSAPP_PDF_RETENTION_DAYS` (90) |
| `file_deleted_at` | set only by the retention task |

**Rules:**
- **A row and its file are never changed.** The only update is `file_deleted_at` at expiry.
- A send reuses the latest revision only if `bill_state` is unchanged **and** its file still exists. Otherwise a
  **new revision** is rendered.
- Editing a bill therefore never touches an earlier PDF.
- A later change to the print settings does not re-render an unchanged bill: the stored PDF remains what was sent.

### 7.4 `whatsapp_media_uploads` (append-only)
`id`, `document_id` (FK), `provider_media_id`, `uploaded_at`, `expires_at` (uploaded + 29 days, inside Meta's
30). A send reuses an unexpired upload of the same document; otherwise it uploads again.

### 7.5 `whatsapp_messages` (one send attempt)
| Column | Notes |
|---|---|
| `id` | |
| `sale_id`, `bill_no` | FK + snapshot |
| `customer_id`, `customer_name` | FK + snapshot |
| `recipient_e164` | |
| `recipient_source` | `stored_whatsapp` · `registered_mobile` · `entered` |
| `number_saved` | bool: the employee also saved it as the customer's WhatsApp number |
| `kind` | `send` · `retry` · `resend` |
| `retry_of_id` | FK self |
| `document_id` | FK whatsapp_documents (set at rendering; **the exact PDF sent**) |
| `media_upload_id` | FK whatsapp_media_uploads |
| `template_name`, `template_language` | snapshot |
| `status` | `pending` · `rendering` · `uploading` · `ready_to_send` · `sending` · `accepted` · `failed` · `uncertain` |
| `failure_stage`, `error_code`, `error_title`, `error_detail` | trimmed, no secrets |
| `auto_attempts`, `next_attempt_at` | automatic retries (only where safe, §11) |
| `lease_token`, `lease_until` | the worker's claim |
| `send_started_at` | write-ahead mark before the send request |
| `provider_message_id` | `wamid`, unique when set |
| `accepted_at`, `failed_at` | |
| `requested_by`, `requested_at` | FK users |
| `idempotency_key` | unique |

**Indexes:**
- A partial unique index on `sale_id` WHERE `status` IN (`pending`, `rendering`, `uploading`, `ready_to_send`,
  `sending`). **At most one attempt in flight per bill.**
- (`status`, `next_attempt_at`) and (`requested_at`) for the worker and the History screen.

### 7.6 `whatsapp_render_tickets` (correction 2)
`id`, `ticket_hash` (SHA-256 hex, unique; the ticket itself is never stored), `sale_id`, `message_id`,
`created_at`, `expires_at` (+60 s), `used_at`. Rows older than one day are purged by the worker.

### 7.7 `whatsapp_status_events` (webhook-ready V1)
`id`, `message_id` (FK, nullable: a report for an unknown message is kept), `provider_message_id`, `status`
(`sent` · `delivered` · `read` · `failed`), `provider_timestamp`, `error_code`, `error_title`, `received_at`.
Unique (`provider_message_id`, `status`): a repeated report is kept once. Append-only. `whatsapp_messages` also has
`sent_at`, `delivered_at`, `read_at`, and its status list includes `sent`, `delivered`, `read`. All in the V1
migration (`e5a2c8f1d7b3`), so switching delivery status on needs no migration.

### 7.8 What the database itself refuses (triggers, SQLite and PostgreSQL)
Deleting rows of numbers, documents, uploads, messages and status events; changing a saved number (only ending it);
changing a prepared PDF (only marking its file deleted once); changing an upload or a reported status; changing the
recipient, bill, request or (once set) document and Meta message id of an attempt. Check constraints: E.164 format,
valid statuses and sources, one settings row, a failed attempt has its stage, a retry names its origin. Partial
unique indexes: one current number per customer; one in-flight attempt per bill.

---

## 8. API (`/api/whatsapp`, new router; no existing endpoint changes)

| Method and path | Permission | Purpose |
|---|---|---|
| `GET /whatsapp/status` | signed in | `{enabled, configured}` only (lets the UI hide the feature); no identifiers |
| `GET /whatsapp/sales/{sale_id}` | `whatsapp:send` or `whatsapp_history:read` (+ `sale:read`) | Eligibility (customer bill, not cancelled, integration on), customer name, bill no and date, **suggested number + source**, attempts and their documents |
| `POST /whatsapp/sales/{sale_id}/send` | `whatsapp:send`; a `resend` also needs `whatsapp:resend` | Body `{recipient, kind, retry_of_id?, save_number?, acknowledge_uncertain?}`. Header `Idempotency-Key`. 202 |
| `GET /whatsapp/messages/{id}` | as above | Status for polling |
| `GET /whatsapp/messages` | `whatsapp_history:read` | History: server-side paging, sorting, filters |
| `GET /whatsapp/messages/{id}/pdf` | `whatsapp_history:read` | The exact PDF sent; **410** with the expiry message after 90 days |
| `GET /whatsapp/customers/{id}/number` | `customer:read` | Current WhatsApp number and its history (masked for users without `customer:update`) |
| `POST /whatsapp/customers/{id}/number` | `customer:create` (only when no current row) or `customer:update` | Set, correct, remove or mark "No WhatsApp"; with `expected_current_id` so a stale screen cannot overwrite (409) |
| `GET /whatsapp/settings` · `PUT /whatsapp/settings` | `whatsapp_settings:manage` | Switch on/off; shows which `.env` values are set (**set / not set**, never values) and the non-secret ids |
| `POST /whatsapp/settings/test` | `whatsapp_settings:manage` | The checks in §5; sends nothing |
| `POST /whatsapp/render` | ticket only | The render payload (§11.2); no JWT |

**Send refusals:**
- Integration off or not configured (409).
- Dealer bill or cancelled bill (409). This is checked **again** when the worker claims the row; a bill cancelled
  after the request stops the send.
- Invalid number (422).
- An attempt in flight (409, naming who started it and when).
- An accepted attempt exists and `kind` ≠ `resend` (409).
- The last attempt is `uncertain` and `acknowledge_uncertain` is missing (409).
- "No WhatsApp" on record and the number is not corrected (409).

---

## 9. Frontend UX and navigation

**Saved bill screen**
- One component next to Print: the button **Send to WhatsApp** and a status tag, for example "WhatsApp: Accepted
  22-12 3:41 PM", "Failed" or "Not confirmed".
- It appears only for customer bills that are not cancelled, when the integration is on and the user has
  `whatsapp:send`.

**After a save:** Add Sale navigates to `/sales/{id}?whatsapp=1`. The component opens the dialog only if eligible.
Otherwise it removes the parameter and shows nothing (D8).

**Dialog "Send invoice on WhatsApp"** (no consent question, D12):
- **Customer:** Ramesh K · **Invoice** S2627-00005 · 22-12-2026. No amounts, as in the message.
- **WhatsApp number:** `+91 98480 12345`, with its source shown under it:
  - "Saved WhatsApp number (saved 10-12-2026 by Priya)", or
  - "Registered mobile. Not yet saved as a WhatsApp number", or
  - empty: "No WhatsApp number on record. Enter it."
- **Change** opens an input with validation as you type. Then a choice:
  - ( ) **This invoice only**, or
  - ( ) **Save as Ramesh's WhatsApp number**. This option is enabled only with `customer:update`.
  - With no saved number, "Save" is pre-selected. With a different saved number, "This invoice only" is
    pre-selected, and choosing "Save" shows **old → new** before sending.
  - Nothing is ever overwritten silently.
- When the registered mobile is used and nothing is saved yet, a visible pre-ticked line reads "Save as WhatsApp
  number for future bills". The employee can untick it.
- **No WhatsApp on record:** "Ramesh has no WhatsApp on record (marked 12-12-2026). Enter a number to send anyway."
  The employee must enter a number. [Owner D16]
- **Buttons:** **Send to WhatsApp** (primary) · **Not now**.

**Progress:** Preparing PDF → Uploading → Sending → **Accepted by WhatsApp**. The dialog polls every 2 s while open.
It can be closed; the send continues and the tag on the bill shows the result.

**Results:**
- **Accepted:** "Accepted by WhatsApp at 3:41 PM. Delivery to the phone is not tracked yet." The last sentence stays
  while delivery status is off.
- **Failed:** a plain reason and the next step. **Retry** (same number), **Change number and send**.
- **Not confirmed:** "WhatsApp did not confirm in time. The message may or may not have been sent. Check with the
  customer before sending again." **Send again** is a retry and needs this acknowledgement.

**Resend:** when an accepted attempt exists, the button reads **Send again**, with "Already accepted on 22-12 3:41 PM
to +91 98480 12345". Needs `whatsapp:resend`. An edited bill sends a **new revision**: "The bill was revised after it
was sent; the revised invoice will be sent."

**Customer screens (D12, D14)**
- `NewCustomerModal` and `CustomerFormPage` get the field **WhatsApp number**, pre-filled from Mobile, with a
  "Same as mobile" switch. The employee can type another number or choose **No WhatsApp**.
  - The value is **not** part of the customer payload. After the existing create succeeds, a second request saves it
    (`source=customer_created`).
  - If that request fails, the customer still exists and the screen says so; the number can be entered at the
    first send.
  - The field is optional: customer creation is never blocked by it.
- `CustomerProfilePage` gets a **WhatsApp** card: the current number, Change / Remove / No WhatsApp (with
  `customer:update`), and the history (who, when, old → new).

**Menus**
- **Sales → WhatsApp History** (`whatsapp_history:read`, D15): every attempt, filters, link to the bill, the sent
  PDF or "PDF expired".
- **Settings → WhatsApp Integration** (`whatsapp_settings:manage`): on/off switch, configuration status, Test
  connection, the last test result.

**Render page:** `/render/invoice` sits outside the signed-in layout. It renders `InvoiceDocument` with the same
`@page` rules as `SalePrintPage`. It shows nothing without a ticket in memory.

---

## 10. Configuration and credentials (D5)

All integration configuration lives in **backend `.env`**, read by `app/core/config.py`. The access token is a
`SecretStr`: never logged, never returned, never sent to the frontend. **You edit `.env` yourself.** I will not edit
anyone's `.env` (CLAUDE.md §6), and a secret must never be pasted into Git, code, chat or any screen.

| `.env` value | Kind | V1 | Notes |
|---|---|---|---|
| `WHATSAPP_ACCESS_TOKEN` | **Secret** | Required | System User token (§18 step 5) |
| `WHATSAPP_PHONE_NUMBER_ID` | Identifier | Required | Numeric API id of the new business number (WhatsApp Manager / App → WhatsApp → API Setup). Not the phone number itself |
| `WHATSAPP_BUSINESS_ACCOUNT_ID` | Identifier | Required | WABA id (used by Test connection to check the template) |
| `WHATSAPP_GRAPH_API_VERSION` | Identifier | Required | A Graph API version Meta currently supports (e.g. `v23.0` or later; fixed at implementation) |
| `WHATSAPP_TEMPLATE_NAME` | Identifier | Required | e.g. `invoice_pdf` |
| `WHATSAPP_TEMPLATE_LANGUAGE` | Identifier | Required | Exactly the approved code, e.g. `en` |
| `WHATSAPP_RENDER_BASE_URL` | Setting | Required | The frontend address the server's headless browser opens, e.g. `http://127.0.0.1:5173` |
| `WHATSAPP_PDF_RETENTION_DAYS` | Setting | Optional (90) | Provisional, D11 |
| `WHATSAPP_WORKER_ENABLED` | Setting | Optional (true) | False in tests and on machines that must never send |
| `WHATSAPP_GRAPH_BASE_URL` | Setting | Optional | Default `https://graph.facebook.com`. Tests and the scratch check point it at the local fake server |
| `WHATSAPP_APP_SECRET` | Secret | Only for delivery status | Webhook signature (`X-Hub-Signature-256`) |
| `WHATSAPP_WEBHOOK_VERIFY_TOKEN` | Secret | Only for delivery status | Webhook handshake (a random value you choose) |
| A public HTTPS URL | Infrastructure | Only for delivery status | Forwards `/api/whatsapp/webhook` only (e.g. Cloudflare Tunnel) |

**Where else things live:**
- The shop name in the template comes from **Bill Print Configuration**; there is no new value for it.
- The Admin's on/off switch is in the database (`whatsapp_settings.enabled`), so it can be turned off without
  touching `.env`.
- `.env` is already git-ignored. A test asserts that no API response contains the token.

---

## 11. Background processing

### 11.1 Worker stages, recovery and idempotency (correction 3)

**Claiming:**
- Each claim is `UPDATE … SET status=<next>, lease_token=?, lease_until=now+5 min WHERE id=? AND status=<expected>`.
  Exactly one worker wins.
- Every stage commits its result before the next stage starts.
- The worker re-checks, at claim time, that the bill is still an active customer bill.

| Stage | What happens | Safe to repeat? | Automatic retry | Crash or lease-expiry recovery |
|---|---|---|---|---|
| `pending` → `rendering` | ticket → headless render → checks → new document revision (or reuse) | **Yes**: purely local; a failed render leaves no file (temp file, then atomic move) | Up to 3× (30 s, 2 min, 10 min) | Back to `pending` |
| `rendering` → `uploading` | Upload media (or reuse an unexpired upload of the same document) | **Yes**: an upload messages nobody; an orphan media id simply expires | Connection errors, HTTP 429/5xx: up to 3× | Back to `uploading` |
| `uploading` → `ready_to_send` | Media id recorded | n/a | n/a | n/a |
| `ready_to_send` → `sending` | **Write-ahead:** commit `sending` + `send_started_at` **before** the request | n/a | n/a | n/a |
| `sending` → result | `POST /messages` | **No**: the Cloud API has no idempotency key for sends | **Only** when Meta certainly did not accept: (a) the connection failed before the request was sent; (b) Meta answered with an explicit error saying it refused it (throttling such as 130429 / 131056 / 80007) | Lease expired in `sending` → **`uncertain`, never resent automatically** |

**Outcomes of the send request:**
- **`accepted`:** HTTP 200 with a `wamid`. Final for V1.
- **`failed`:** an explicit Meta error that will not fix itself, for example invalid recipient, not on WhatsApp
  (131026), template missing or paused (132001 etc.), or token invalid (190). No automatic retry.
- **`uncertain`:** a read timeout, a dropped connection after sending, HTTP 5xx, or an unreadable response. No
  automatic action.
- The employee decides: **Send again** creates a new `retry` attempt, linked by `retry_of_id`, and needs the
  acknowledgement.

**Idempotency at every level:**
1. The same `Idempotency-Key` returns the same message (a double click).
2. The partial unique index refuses a second in-flight attempt (two employees).
3. A stage claim is a conditional update (two workers).
4. The write-ahead `sending` mark plus `uncertain` means no silent duplicate after a crash.
5. A resend is a new row that needs `whatsapp:resend`.

None of these ever touches `sales`, payments, ledgers, coupons or the Day Book.

**Housekeeping, once a day in the same loop:**
- Delete expired PDF files and set `file_deleted_at`. Rows stay.
- Purge used or expired render tickets.

### 11.2 Render security (correction 2)

**The ticket:**
- `secrets.token_urlsafe(32)`, 256 bits.
- Only its **SHA-256** is stored.
- Bound to **one bill and one message**. Expires in **60 seconds**.
- **Single use:** consumed by `UPDATE … SET used_at=now WHERE ticket_hash=? AND used_at IS NULL AND
  expires_at>now`. A second use, an expired ticket or another bill → 404 with no detail.

**How it reaches the page:**
- Playwright puts the ticket into the page's memory with `add_init_script` before the page loads.
- The page sends it only in an `X-Render-Ticket` header on `POST /api/whatsapp/render`.
- It is **never in a URL**, so it never appears in history, referrers or access logs.

**The browser is isolated:**
- A **new incognito context** for each render: no storage, no cookies, no user session.
- Closed afterwards.
- `page.route` **blocks every request** except the render page's own assets on `WHATSAPP_RENDER_BASE_URL` and the
  one render call.
- The logo comes inside the payload as a data URI, so no other authenticated request is needed.

**The endpoint:**
- `POST` only.
- Answers with `Cache-Control: no-store`, `Pragma: no-cache`, `Referrer-Policy: no-referrer` and
  `X-Robots-Tag: noindex`.
- It accepts loopback callers only, as an extra layer.
  - Through the Vite proxy every caller looks local, so the ticket remains the real control.
- Rate-limited by the ticket table: no ticket, no data.

**Existing Sales authorization is unchanged:**
- The headless browser has **no JWT** and cannot call `/api/sales/*` or any other endpoint.
- The ticket grants one read of one invoice payload: the same `invoice.build` result, the print settings, the logo
  and the coupon name with the requesting employee's `full_codes` right.
- A ticket can only be created by the worker, for a message an authorised employee requested.

**Output checks:**
- Starts with `%PDF-`, size ≤ 5 MB, page count recorded.
- Render timeout 30 s.
- One render at a time (a lock) to protect the shop computer.

---

## 12. Permissions and audit (D10) [Approve: 4 new codes]

| Code | Meaning | Default |
|---|---|---|
| `whatsapp:send` | Send a saved customer bill's invoice; retry a failed or not-confirmed attempt (with `sale:read`) | Admin only; grantable |
| `whatsapp:resend` | Send again after an accepted attempt (also to another number) | Admin only |
| `whatsapp_history:read` | WhatsApp History and the sent PDFs | Admin only |
| `whatsapp_settings:manage` | Settings → WhatsApp Integration, Test connection | Admin only |
| existing `customer:create` / `customer:update` | Save a number at creation / correct, remove or mark No WhatsApp | unchanged |

**Audit** (`record_audit`, masked numbers such as `+91 98XXX XX345`, never tokens or PDF content):
- Send, retry and resend requests.
- Uncertain acknowledgements.
- Customer number set, corrected, removed or marked No WhatsApp (old and new masked).
- Settings switch changes and connection tests.

---

## 13. Errors and retries (summary)

| Case | Result shown | Automatic |
|---|---|---|
| Invalid number | Refused before queuing (`phone.py` ≡ `phoneRules.ts`: India 10 digits starting 6–9 → `+91`; foreign only with `+` and country code, E.164) | n/a |
| Not on WhatsApp (131026) | Usually reported asynchronously: with delivery status on, Failed: "This number cannot receive WhatsApp messages."; with it off, the attempt stays **Accepted** (D2 correction). If Meta refuses it synchronously, Failed | No |
| Token expired or revoked (190) | Failed: "WhatsApp connection needs the Admin." Settings shows it | No |
| Template missing, paused or rejected | Failed: "Invoice message template is not approved." | No |
| Network down before sending; upload errors | Preparing… (retries) → Failed after 3 | Yes (safe) |
| Timeout, 5xx or a crash during send | **Not confirmed** | **Never** |
| Throttled by Meta (explicit refusal) | Preparing… → Accepted or Failed | Yes (backoff) |
| Render failure or oversized PDF | Failed (Preparing PDF) | Render retries only |
| Double click / two employees | Same attempt / "Already being sent by Priya at 3:41 PM" | n/a |
| Bill cancelled after the request | Failed: "The bill was cancelled." | No |

**A bill save never calls WhatsApp code. A WhatsApp failure can only change WhatsApp tables.**

---

## 14. Number collection, WhatsApp policy and privacy (D12, corrections 4–5)

**In the ERP (technical):**
- There is **no consent question, no checkbox and no repeated customer prompt**.
- Numbers are captured once, when the customer is created, and suggested automatically afterwards.
- Every suggestion shows its source.
- The registered mobile is labelled as a mobile, **never shown or stored as proof of opt-in or of a WhatsApp number**.
- Each saved number keeps who captured it, when and where (`source`). That is the shop's record that the number was
  given for invoice delivery.
- Corrections keep the full history.
- A customer who does not want WhatsApp invoices can be marked **No WhatsApp** [Owner D16]. Honouring opt-out
  requests is part of Meta's policy.

**The shop's responsibility (business process, not ERP prompts):**
- Meta's WhatsApp Business Messaging Policy requires the business to have the person's **opt-in** before
  business-initiated messages. Opt-in may be collected in any channel, including in person.
- The practical process: when a new customer is created, the employee asks for the **WhatsApp number for the bill**
  and enters it.
- A notice at the counter, and optionally a line on the printed bill, reading "Invoices are sent on WhatsApp to the
  number you give us", supports that.
- The shop must stop sending to anyone who asks.
- This wording and process **need confirmation by your accountant or lawyer.**

**Privacy:**
- The invoice is personal financial data under the DPDP Act 2023 / DPDP Rules 2025. Notice and consent duties phase
  in by about May 2027 per published summaries; confirm with your advisor.
- Meta processes the data, possibly outside India.
- Stored PDFs are private and served only to `whatsapp_history:read`.
- Numbers are masked in audit and for users without customer rights.
- **No marketing content** (D13).

**PDF retention (D11, correction 8):**
- The stored copy is **deleted after 90 days** (provisional, pending the accountant).
- After that, the exact sent PDF may no longer be downloadable. History shows "PDF no longer stored (kept 90 days);
  the invoice is still available from the bill". The download answers 410.
- **The bill, its invoice, and the message and audit history stay. No Sales record is ever deleted or changed.**
- A later resend renders a new revision from the bill's saved data.

---

## 15. Testing strategy and acceptance criteria

**No real message is sent in development or CI.**
- `httpx.MockTransport` fakes Meta in the unit and service tests.
- A small fake Meta server, a test helper not shipped, serves manual checks on the permitted scratch database.
- The Playwright tests need Chromium. They are skipped locally if it is absent; **CI installs it** [Approve with D1].
- A real send needs your separate approval (phase 8).

**Backend (`tests/test_whatsapp_*.py`):**
- **Phone rules:** every Indian form, landlines, foreign numbers, junk.
- **Numbers:**
  - Capture at creation needs `customer:create` and only when there is no current number.
  - A correction keeps the history; a stale `expected_current_id` gives 409.
  - No WhatsApp; masking; audit.
- **Suggestion order:** saved → registered mobile (valid only) → empty, each with its source.
- **Eligibility:** dealer bill, cancelled bill (at request and at claim), integration off, not configured.
- **Render tickets:**
  - 256-bit, hash stored, 60 s expiry, single use, bound to one bill, wrong bill → 404.
  - No ticket in any URL or log line.
  - `no-store` headers.
  - The payload equals `invoice.build` + settings + logo + coupon (requester's `full_codes`).
  - The headless context cannot reach `/api/sales/*`.
- **Documents:**
  - Revision 1, then reuse on retry.
  - A bill edit → revision 2, revision 1 untouched (hash and file).
  - The print-settings change rule.
  - Expiry deletes only the file; 410 afterwards; a resend after expiry gives a new revision.
- **Worker:** every row of §11.1, including crash recovery in each state, lease expiry, two workers, the write-ahead
  mark, `uncertain` never retried automatically, and safe automatic retries only for definite non-sends.
- **API idempotency:** same key, concurrent sends, resend permission, uncertain acknowledgement.
- **Permissions and secrets:** every endpoint with and without its codes; no response contains the token or any
  `.env` value except the non-secret ids for settings managers.
- **Sales isolation:**
  - A static test: no `app.modules.whatsapp` import in `sales`, `customers`, `coupons` or `orders`.
  - Bills save normally with WhatsApp off, misconfigured, or with the fake Meta down.
  - The `test_sales*`, `test_coupons*` and `test_product_orders*` files run unchanged and pass.
- **Migration:** upgrade → downgrade → upgrade on a scratch copy; one Alembic head; a model check.
- **PostgreSQL CI job:** add the WhatsApp test files (partial indexes, conditional claims).

**Frontend (`frontend/tests/`):**
- `phoneRules`, and `sendRules` (button labels, sources, pre-selected save option, old→new confirmation, uncertain
  acknowledgement, eligibility).
- `npm run build`.

**Manual (scratch database + fake Meta):**
- Scenarios:
  - existing customer with a saved number;
  - with a registered mobile only;
  - with no valid number;
  - a new customer through the sale's New Customer dialog;
  - correcting a number;
  - Not now;
  - failure, retry, not confirmed, resend;
  - an edited bill (revision 2);
  - a cancelled bill;
  - a dealer bill (no button).
- **PDF fidelity:** for A4 and A5 bills with logo, coupon, exchange, part payment, edit and several pages, compare
  the sent PDF with Print → Save as PDF side by side.

**Acceptance criteria:**
- Scenarios A, C and D work as specified (B as a new customer with a captured number).
- The dialog opens after a save but never sends without the press.
- No consent prompt.
- Every suggested number shows its source; nothing is overwritten silently; history is kept.
- Sent PDFs are immutable revisions matching Print.
- No duplicate bill or financial entry from any send, retry or resend.
- No automatic resend of an uncertain attempt.
- Status never claims more than Meta reported.
- Secrets stay in `.env` and the server.
- All existing tests pass unchanged.

---

## 16. Revised phase plan (each phase starts only with your go-ahead)

| Phase | Scope | Files and modules | Database | Dependencies | Focused tests | Done when |
|---|---|---|---|---|---|---|
| **0. Owner setup** (parallel to phases 1–6) | §18 checklist; template submitted | none | none | Meta accounts | none | Template approved; ids and token ready (kept by you) |
| **1. Foundation** | Module skeleton, migration, permissions, config, phone rules, settings API + screen, status endpoint, docs skeleton | new `backend/app/modules/whatsapp/{models,schemas,phone,settings,router}.py`; `app/rbac/permissions.py` (+4); `app/core/config.py` (fields of §10); `app/main.py` (router); `features/whatsapp/{api.ts,phoneRules.ts,WhatsAppSettingsPage.tsx}`; `navConfig.tsx`, app routes; `docs/WHATSAPP_SETUP.md`, `docs/WHATSAPP_MODULE.md`, `docs/proposals/WHATSAPP_INTEGRATION.md` | **Migration `e5a2c8f1d7b3`: the 7 tables of §7** | none | phone, settings, permissions, secret-free responses, migration up/down/up, one head | Settings screen shows status; test connection works against the fake server |
| **2. Customer WhatsApp numbers** | Numbers service and API; capture in New Customer dialog and Customer form; profile card with history | `whatsapp/numbers.py`, router; `features/whatsapp/WhatsAppNumberField.tsx`, `CustomerWhatsAppCard.tsx`; **`customers/CustomerPicker.tsx`** (`NewCustomerModal`: field + a second request after create), **`customers/CustomerFormPage.tsx`** (field), **`customers/CustomerProfilePage.tsx`** (card) | none | none | numbers tests; frontend rule tests; customer tests unchanged | Numbers captured at creation, corrected with history, no customer payload change |
| **3. PDF rendering** | Ticket table use, render endpoint, render page, Playwright renderer, document revisions, retention task | `whatsapp/{render,pdf,documents}.py`; `features/whatsapp/InvoiceRenderPage.tsx` + route; `requirements.txt`; `ci.yml` (install Chromium) | none | **Playwright + Chromium (install needs your go-ahead)** | ticket, isolation, revision, expiry tests | Your side-by-side PDF comparison passes |
| **4. Sending pipeline** | Graph client, worker + lifespan, send/retry/resend API, error mapping, recovery | `whatsapp/{client,worker,service}.py`, router; `app/main.py` (lifespan) | none | none (`httpx`) | worker, idempotency, error and isolation tests (mocked) | Every row of §11.1 and §13 covered by a passing test |
| **5. Employee UI** | Bill screen action + dialog, auto-open after save, History screen | `features/whatsapp/{WhatsAppBillAction,SendInvoiceDialog,WhatsAppHistoryPage,sendRules}.tsx/ts`; **`sales/SaleViewPage.tsx`** (import + `<WhatsAppBillAction sale={s} />` after Print, line 81); **`sales/AddSalePage.tsx` line 282** (`/sales/${r.id}` → `/sales/${r.id}?whatsapp=1`); `navConfig.tsx` (Sales → WhatsApp History) | none | none | frontend tests; browser walk-through on scratch DB + fake Meta | All scenarios of §15 pass in the browser |
| **6. Integration checkpoint** | Docs (PROJECT_STATUS, DECISION_LOG, module and setup docs), full regression, your trial on the scratch copy with the fake Meta | docs | scratch copy only | none | full backend suite, `npm test`, `npm run build`, PostgreSQL job | All green; your trial passed |
| **7. Pull request** | PR to the integration branch | none | none | none | CI | Merged only with your approval |
| **8. Live trial** (**separate approval**) | A real send with the Meta test number or the new number to **your own phones only**, on the scratch copy, with credentials you put in this PC's `.env` | none | scratch copy only | Meta credentials | manual | PDF received, matches Print; recorded |
| **4b. Webhooks (built in V1, switched off)** | `GET`/`POST /api/whatsapp/webhook` (404 while off), signature check, dedupe, forward-only status, async failures, `last_webhook_at` | `whatsapp/webhook.py`, router | none (tables in phase 1) | none | signature, replay, ordering, unknown message, off = 404 | Switching on in Settings is the only step left |
| **Later (not V1)** | More template languages; dealer bills | | | | | separate plan |

**Never in V1 without separate approval:**
- real customer messages;
- production credentials on the shop machine;
- a shop database migration;
- a production deployment (correction 9).

**Existing files touched (complete list):**
- **Sales:** `AddSalePage.tsx` (1 line), `SaleViewPage.tsx` (1 import + 1 element).
- **Customers:** `CustomerPicker.tsx`, `CustomerFormPage.tsx`, `CustomerProfilePage.tsx` (additive field and card;
  no change to the customer payload or rules).
- **Shared:** `permissions.py`, `config.py`, `main.py`, `navConfig.tsx`, the app routes, `requirements.txt`, `ci.yml`.
- **No backend Sales, Customer, coupon, order, ledger, report or print-settings file changes.** Their functions are
  only called read-only.

---

## 17. Risks and points still needing approval

**Remaining risks:**
- **R1. Meta onboarding time and template review.** The template may be rejected or reclassified as Marketing if the
  wording drifts. Keep it strictly transactional.
- **R2. INR billing.** For India Sold-To accounts, every WABA in the portfolio must bill in **INR by 31 December
  2026**. Published summaries say Meta stops delivering for non-INR accounts from 1 January 2027. A new WABA must be
  INR from the start, and any older non-INR WABA in the same portfolio must be migrated. That is 9 days from today.
- **R3. Chromium on the shop Mac.** Install size (~150 MB), updates, memory. Mitigation: one render at a time, a
  health check in Test connection, and a fallback message "Could not prepare the PDF".
- **R4. No delivery confirmation while delivery status is off.** "Accepted" is not "delivered", and a number not on
  WhatsApp shows Accepted. Mitigation: the source is shown, correction is easy, and delivery status is one switch
  once a public HTTPS route exists.
- **R5. Uncertain sends need an employee decision**, so a customer could rarely get two copies if the employee
  resends.
- **R6. Number quality.** Mobiles are free text; until numbers are captured, many suggestions are only registered
  mobiles.
- **R7. Opt-in is a business process.** The ERP records where each number came from but cannot prove opt-in.
- **R8. Graph API version retirement.** The version is in `.env`; upgrading is a config change plus Test connection.
- **R9. SQLite contention.** Short single-row writes, using the existing `database_busy` handling.
- **R10. Cost.** Per delivered Utility message at Meta's INR rate. Trackers quote ₹0.115 (one provider ₹0.145,
  possibly with markup), plus 18% GST. **Confirm in Meta's INR rate card and Billing Hub before activation.**

**Approved on 2026-12-22 (revision 3):** D16; webhook-ready V1; the migration and schema of §7 and the four
permission codes of §12, with the go-ahead for phase 1.

**Still to approve:**
- **Installing Playwright and Chromium** at the start of phase 3, on this PC and in CI. The shop Mac follows only
  with the release.
- **The exact template wording** of §5.
- **Customer screen changes** in phase 2: a field and a card on the customer screens, which the Sales rule does not
  cover but which are existing screens.

---

## 18. Owner setup requirements (to become `docs/WHATSAPP_SETUP.md`)

### 18.1 Checklist

| # | Item | Who | V1? |
|---|---|---|---|
| 1 | **Meta Business Portfolio** for the shop's legal entity (business.facebook.com) | You | Yes |
| 2 | **Business verification** of the portfolio (legal name, address, GST or registration document, website or official email) | You | Strongly advised (raises messaging limits and display-name trust; check whether Meta requires it for your number) |
| 3 | **Meta Developer App** (developers.facebook.com → Create app → Business), **WhatsApp** product added, linked to the portfolio | You (I can guide) | Yes |
| 4 | **WhatsApp Business Account (WABA)** created by the app's WhatsApp setup, **billing currency INR** | You | Yes |
| 5 | **New dedicated phone number**: a SIM or landline that can receive the SMS or voice code, **not active on any WhatsApp app**; the shop's current WhatsApp number is not used | You | Yes |
| 6 | **Register the number** on the Cloud API: display name (shop name, reviewed by Meta), verification code, a **6-digit two-step PIN** that you keep (the ERP does not need it) | You | Yes |
| 7 | **Business profile** of the number: address, hours, category, logo | You | Yes (presentation) |
| 8 | **System User** (Business settings → Users → System users, role Admin), assigned the app and the WABA with full control; **token** with `whatsapp_business_messaging` and `whatsapp_business_management`, no expiry | You | Yes |
| 9 | **English Utility template** with a Document header (§5), submitted in WhatsApp Manager → Message templates; wait for **Approved** | You (I draft the text) | Yes |
| 10 | **Payment method** in WhatsApp Manager / Billing Hub; confirm **INR** and the current India Utility rate | You | Yes, before real sends |
| 11 | **`.env` values** of §10, entered by you on the machine that runs the test | You | Yes, for phase 8 |
| 12 | **Customer process:** ask for the WhatsApp number at customer creation; counter notice; stop on request | You and staff | Yes |
| 13 | Accountant / lawyer: retention (90 days), notice wording, a WhatsApp copy alongside the GST invoice | You | Before release |
| 14 | Delivery status: public HTTPS URL, `WHATSAPP_APP_SECRET`, `WHATSAPP_WEBHOOK_VERIFY_TOKEN`, then the switch | You, when ready | **No** (V1 works without it) |
| 15 | Official Business Account (green badge), other languages, higher limits | Later | No |

### 18.2 Step-by-step guide

1. **Portfolio.**
   - Sign in at business.facebook.com with the owner's personal Facebook account; it is used only to administer.
   - Create a business portfolio in the shop's legal name.
   - Add a second admin you trust, so access is never lost.
2. **Verification.** Business settings → Security Centre → **Start verification**. Upload the documents Meta asks
   for. Approval can take a few days. Continue with the next steps meanwhile.
3. **App.**
   - developers.facebook.com → My Apps → **Create app** → use case **"Connect with customers through WhatsApp"**
     (type Business) → select the portfolio.
   - In the app, open **WhatsApp → API Setup**. Meta creates a WABA and a **free test number**.
   - Note the test number's *Phone number ID* and the *WhatsApp Business Account ID*.
   - These are identifiers, not secrets.
4. **Test recipients (for phase 8).** In API Setup → "To", add up to 5 of **your own** phone numbers and confirm
   each with the code Meta sends.
5. **System User token.**
   - Business settings → Users → **System users** → Add (Admin).
   - **Assign assets:** the app (full control) and the WABA (full control).
   - **Generate token:** choose the app, expiry **Never**, permissions `whatsapp_business_messaging` and
     `whatsapp_business_management`.
   - Copy the token **straight into the backend `.env`** as `WHATSAPP_ACCESS_TOKEN`. Never into chat, email, Git or
     any ERP screen. If it is ever exposed, revoke it there and generate a new one.
6. **Billing.**
   - Business settings → **Billing & payments / Billing Hub** → add a payment method for WhatsApp.
   - Confirm the WABA's currency is **INR**.
   - Check that **no other WABA in the portfolio is billed in another currency**. The 31 December 2026 INR deadline
     applies to all of them.
   - Open Meta's **pricing page → INR rate card** and note the current India **Utility** rate.
7. **Template.**
   - WhatsApp Manager → **Message templates** → Create.
   - Category **Utility**, name `invoice_pdf`, language **English**.
   - Header **Document** (upload any sample PDF for review).
   - Body and footer as agreed (§5), with sample values.
   - Submit, wait for **Approved**, and note the exact language code shown (e.g. `en`).
8. **Dedicated number** (when ready to send to customers).
   - WhatsApp Manager → Phone numbers → **Add phone number**. Enter the new number, then the display name and
     category, and verify by SMS or call.
   - Set the 6-digit two-step PIN and keep it safe.
   - Complete the **business profile**.
   - Note the new *Phone number ID*.
   - Templates belong to the WABA, so the approved template works for this number too.
9. **ERP configuration** (you, in `backend/.env` of the machine running the test):
   - `WHATSAPP_ACCESS_TOKEN` (secret)
   - `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_GRAPH_API_VERSION`
   - `WHATSAPP_TEMPLATE_NAME`, `WHATSAPP_TEMPLATE_LANGUAGE`
   - `WHATSAPP_RENDER_BASE_URL`
   - Then restart the API.
   - In Silvix: **Settings → WhatsApp Integration → Test connection**. It checks the number, the template status and
     language, and the PDF engine, without sending anything. Then switch the integration **on**.
10. **First real send (phase 8, with approval):** a test bill on the scratch copy, to your own phone. Check the PDF
    against Print.
11. **When ready, for delivery and read status:** a public HTTPS route to `/api/whatsapp/webhook` (e.g. Cloudflare
    Tunnel), the app secret and a verify token in `.env`, and App → WhatsApp → Configuration → callback URL +
    subscribe to `messages`.

### 18.3 Who does what

**You personally:**
- Steps 1–8.
- Entering the values into `.env` (step 9).
- Choosing the test recipients.
- Approving the live trial.
- The customer-number process and the advisor questions.

**What Claude needs for live testing:**
- **No secret, ever.** You put the token in `.env` yourself. I only see "set / not set" on the Settings screen and the
  Test connection result.
- The non-secret identifiers can go in `.env` too; you may tell me them if convenient.
- Your own test phone numbers, typed by you in the send dialog.
- Your approval for each live send session.

**Can wait until later:** business verification upgrades, the green badge, delivery status (public HTTPS, app
secret, verify token, then the switch), other languages, dealer bills.

---

## Sources

- Meta: [Pricing on the WhatsApp Business Platform](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing) (INR rate card, billing localisation for India)
- Meta: [Document messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/document-messages), [Media](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media), [Template media](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-media/)
- Meta: [Access tokens](https://developers.facebook.com/documentation/business-messaging/whatsapp/access-tokens), [Permissions](https://developers.facebook.com/documentation/business-messaging/whatsapp/permissions), [Messaging limits](https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits), [Status webhooks (later phase)](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status)
- INR deadline summaries (third party; confirm in Meta Billing Hub): [Slovio](https://slovio.ai/blog/whatsapp-api-inr-billing), [Amwhiz](https://www.amwhiz.com/blog/whatsapp-api-changes-december-2026), [RichAutomate](https://richautomate.in/blog/whatsapp-inr-billing-migration-deadline-india-2026)
- India rate trackers (third party): [Free Press Journal](https://www.freepressjournal.in/tech/how-much-does-india-have-to-pay-for-whatsapp-messages-from-october-1), [MyOperator](https://myoperator.com/blog/whatsapp-business-api-pricing-india-2026), [AiSensy](https://m.aisensy.com/blog/whatsapp-pricing-update-october-2026/)
- DPDP: [PIB backgrounder](https://pib.gov.in/PressReleasePage.aspx?PRID=2190655)
