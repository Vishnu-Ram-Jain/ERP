# WhatsApp invoice sending

Status (2026-12-24): **released to production, switched off**. Phases 1–7 of 8 are done (PR #48 → integration `4b251dd`;
release PR #53 → `master` `95316f5`, 2026-12-24; shop database migrated the same day). Sending stays off until Meta is
configured and the owner authorises it; phase 8, the live trial, needs its own approval. The improvements of 2026-12-26
(PRs #75–#77: deployment requirements, cancellation while sending, PDF printer check and deadlines) are in `master` by the
WhatsApp-only release PR #81 (`7c3b2b0`, 2026-12-27), not deployed to the shop. Plan and the
owner's decisions D1–D16: [proposals/WHATSAPP_INTEGRATION.md](proposals/WHATSAPP_INTEGRATION.md) (revision 3). Owner
setup: [WHATSAPP_SETUP.md](WHATSAPP_SETUP.md).

## 1. What it does (when finished)

An employee sends a saved **customer** bill's invoice PDF to the customer's WhatsApp through the shop's own WhatsApp
Business number, with Meta's official Cloud API. Nothing is sent automatically: after a bill is saved a dialog opens
(if the integration is on and the employee may send), and the employee checks the number and presses **Send to
WhatsApp**. Dealer bills and cancelled bills are never sent. No unofficial WhatsApp Web automation, no personal account.

## 2. Rules that do not change

- **Sales is untouched.** A bill save never calls WhatsApp code; a WhatsApp failure changes only WhatsApp tables. No
  backend Sales or Customer file changes. Frontend touch points are listed in the plan §16.
- **Secrets live only in the backend `.env`** (D5): never in the database, the frontend, an API response, a log, an
  audit row or a URL. The Settings screen shows only set / not set.
- **History is kept.** Numbers, PDFs (as records), attempts and reported statuses are never deleted or rewritten;
  the database refuses it (§3). A number correction ends the old row and adds a new one.
- **Only what Meta confirmed is shown.** "Accepted by WhatsApp" is not "delivered". A send whose result is unknown
  (timeout after the request) is **Not confirmed** and is never retried automatically.

## 3. Database (migration `e5a2c8f1d7b3`, after `c4e7a1d9b2f6`; additive)

| Table | Holds |
|---|---|
| `whatsapp_settings` | One row: `enabled`, `webhooks_enabled`, last connection test, `last_webhook_at`, `version` |
| `customer_whatsapp_numbers` | Each customer's WhatsApp number as a history (`is_current`; one current per customer), or "No WhatsApp" (D16); `source`, who and when, end reason |
| `whatsapp_documents` | Immutable invoice PDF revisions per bill (`revision_no`, `bill_state`, `is_revised`, SHA-256, size, pages, expiry; D9, D11) |
| `whatsapp_media_uploads` | A PDF uploaded to Meta (media id, 30-day expiry) |
| `whatsapp_messages` | One send attempt: recipient and its source, kind (send / retry / resend), status, failure stage and error, lease, Meta message id, accepted / sent / delivered / read / failed times, idempotency key |
| `whatsapp_render_tickets` | One-time 60-second passes for the server's headless browser (only a SHA-256 is stored) |
| `whatsapp_status_events` | Statuses from Meta's webhook, one per (Meta message id, status) |

Triggers (SQLite and PostgreSQL; the migration carries a frozen copy that a test compares with the models) refuse
deleting history rows and changing what was saved. Downgrade is refused once any number, PDF, attempt or status
exists; otherwise it drops the tables and the four permissions with their grants.

## 4. Permissions (D10: Admin only by default)

`whatsapp:send` (send and retry; also needs `sale:read`) · `whatsapp:resend` (send again after Accepted) ·
`whatsapp_history:read` · `whatsapp_settings:manage`. The Employee role gets none; the Admin grants them per user.

## 5. Configuration (`backend/.env`)

Required to switch sending on: `WHATSAPP_ACCESS_TOKEN` (secret), `WHATSAPP_PHONE_NUMBER_ID`,
`WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_GRAPH_API_VERSION`, `WHATSAPP_TEMPLATE_NAME`, `WHATSAPP_TEMPLATE_LANGUAGE`,
`WHATSAPP_RENDER_BASE_URL`. Optional: `WHATSAPP_PDF_RETENTION_DAYS` (90, provisional), `WHATSAPP_WORKER_ENABLED`
(true), `WHATSAPP_GRAPH_BASE_URL`. For delivery status only: `WHATSAPP_APP_SECRET`, `WHATSAPP_WEBHOOK_VERIFY_TOKEN`.
What a machine needs to send (Playwright, the browser, the render address, network, PDF storage, restart and a
verification checklist): [WHATSAPP_SETUP.md §5](WHATSAPP_SETUP.md).

## 6. The two switches (Settings → WhatsApp Integration)

- **Send invoices on WhatsApp**: refused until every required value is set. If a value disappears later, sending
  stops (the screen shows "On, but not configured").
- **Delivery status (webhook)**: webhook-ready V1 (D2 amended). Refused unless sending is on and both webhook
  secrets are set. Off: `/api/whatsapp/webhook` answers 404 and screens say delivery is not tracked; some failures
  (e.g. 131026, not on WhatsApp) then show as Accepted. On: Sent / Delivered / Read / Failed from Meta's reports.
  Nothing else in the application changes when it is switched on.

**Test connection** reads the business number and the template (approved, Utility, Document header, four body values)
from Meta. It sends no message. **Check PDF printer** (§10d) checks the PDF side.

## 7. API (`/api/whatsapp`)

| Method and path | Permission | Phase |
|---|---|---|
| `GET /status` → `{active, delivery_status}` | signed in | 1 |
| `GET /settings`, `PUT /settings` (`base_version`; 409 if stale; audited) | `whatsapp_settings:manage` | 1 |
| `POST /settings/test` (audited; sends nothing) | `whatsapp_settings:manage` | 1 |
| `GET /customers/{id}/number` → current, suggestion (registered mobile, only when nothing is on record), history | `customer:read`; numbers masked without `customer:update` | 2 |
| `POST /customers/{id}/number` `{action: set · no_whatsapp · remove, number, source: customer_created · customer_profile, expected_current_id}` (409 if stale; audited, numbers masked) | `customer:update`; `customer:create` alone records only a customer's first entry | 2 |
| `POST /render` (header `X-Render-Ticket`; local callers only; `no-store`) → invoice, print settings, logo (data URI), coupon | ticket only, no sign-in | 3 |
| `GET /sales/{id}` → eligibility and reason, suggested number + source (saved → valid registered mobile → none), No WhatsApp, rights, `changed_since_sent` (the bill changed after the last accepted invoice), every attempt | `whatsapp:send` or `whatsapp_history:read`, + `sale:read` or `sale:create` | 4 |
| `POST /sales/{id}/send` `{recipient, kind: send · retry · resend, retry_of_id, save_number, acknowledge_uncertain}` + `Idempotency-Key` → 202 (audited, number masked) | `whatsapp:send` (+ bill right); `resend` also `whatsapp:resend`; saving the number needs the customer right | 4 |
| `GET /messages/{id}` → one attempt (polling) | as `GET /sales/{id}` | 4 |
| `GET /webhook` (Meta's handshake: `hub.verify_token` must equal `WHATSAPP_WEBHOOK_VERIFY_TOKEN`) · `POST /webhook` (`X-Hub-Signature-256` = HMAC-SHA256 of the body with `WHATSAPP_APP_SECRET`; at most 1 MB) — **404 while Delivery status is off** | no sign-in; the token / signature is the check | 4b |
| `GET /messages?date_from&date_to&status&search&page&page_size&sort_by&sort_dir` → a page of attempts + counts (accepted, failed, not confirmed, in progress) over the whole period and search; period rules as the reports; search: bill or customer; `status`: in_progress · accepted · sent · delivered · read · failed · uncertain | `whatsapp_history:read` | 5 |
| `GET /messages/{id}/pdf` → the exact PDF of the attempt (download); **410** `gone` once past its retention date or deleted; 404 if none was made | `whatsapp_history:read` | 5 |

## 8. Customers' WhatsApp numbers (phase 2)

- **Asked at creation** (Add Customer and the New Customer dialog of Add Sale and Product Orders), always, also
  before the Meta setup is finished (owner 2026-12-23): Same as mobile (default; refused, with the reason, when the mobile is not a 10-digit
  Indian mobile) · Another number · No WhatsApp · Not given now. It is **not** part of the customer payload: after
  the customer is created a second request saves it (`customer_created`). If that fails the customer still exists
  and the screen says so.
- **Customer profile → WhatsApp tab** (always shown): the current number with who saved it,
  when and where; Change / No WhatsApp / Remove (`customer:update`); the full history. With nothing on record it says
  the registered mobile will be suggested and is not saved as a WhatsApp number.
- No lock on the customer row (it would change the master's timestamp): a stale screen is refused by the conditional
  end of the current row and by the one-current-row index.

## 9. Invoice PDFs (phase 3)

- **Same layout as Print** (D1): headless Chromium (Playwright, `playwright==1.66.1`, Chrome Headless Shell) opens
  `/render/invoice` on `WHATSAPP_RENDER_BASE_URL` (the frontend), which draws the same digital `InvoiceSheet` (the Digital Copy) with the
  same `@page` size, logo and coupon name as `SalePrintPage`. The coupon code is in full only if the employee who
  asked for the send holds `coupon:print`, as on that employee's Print.
- **Render ticket** (plan §11.2): 256 bits, only its SHA-256 stored, one bill of one message, 60 seconds, single use;
  put into page memory before load and sent only in a header, never in a URL or a log. Missing, wrong, used, expired
  or foreign tickets, and non-local callers, all get the same 404. Tickets older than a day are purged.
- **Isolation**: a fresh incognito context per render; every request is blocked except the render page's own files
  and the one `POST /api/whatsapp/render`, so the page cannot reach `/api/sales/*` or any other site. One render at
  a time; the result must be a PDF of at most 5 MB with at least one page. **Deadlines** (`pdf.TIMEOUT_S` = 60 s,
  2026-12-27): 60 s for each browser step (start, page load, waiting for the page, Playwright's default for any other
  step), 65 s for the whole render, 70 s to wait for an earlier render, and the API stops waiting for the render
  thread after 145 s; each ends as a retryable "Preparing the PDF took too long." (or "still busy"), never a wait
  without end, and within the 5-minute send lease. The render runs in a thread
  with its own event loop (uvicorn `--reload` on Windows uses a loop that cannot start the browser).
- **Revisions** (`documents.py`): a bill's latest PDF is reused while the bill's **status and latest bill event** are
  unchanged and the file exists. Any edit, collection, delivery or cancellation is a bill event and can change the
  invoice, so it gives a new revision; earlier revisions and files are never changed. An edited bill's file is named
  "Invoice <bill no> (revised).pdf" and the invoice shows "Revised on …". A PDF is reused only while the **print
  settings version** is also unchanged (owner 2026-12-24): after a layout change the next send renders a new
  revision; documents already sent are never changed or resent. The PDF is the digital invoice copy, A4. Cancelled and dealer bills are refused. No transaction is open while the browser works; if the bill or
  the print settings change meanwhile, the file is discarded and the attempt may retry. Files are written to a
  temporary name and renamed (write-once), under `storage/whatsapp/<sale id>/`.
- **Expiry** (D11): `remove_expired` deletes files past `WHATSAPP_PDF_RETENTION_DAYS` (90) and sets
  `file_deleted_at`; the rows stay. A later send renders a new revision. Phase 4's worker runs it daily.
- Measured on this PC: one A4 bill in about 3 s (6–7 s for the first after a start), about 70 KB.

## 10. Sending (phase 4)

- **A request only queues** (`service.py`): one short transaction records the attempt as `pending` (and, with
  `save_number`, the customer's number, source `send_dialog`), then wakes the worker. Same `Idempotency-Key` and body:
  the same attempt; same key, other body: 409. Refusals as in the plan §8 (switched off, dealer or cancelled bill,
  in flight "Already being sent by … at …", accepted and not `resend`, last attempt Not confirmed without
  `acknowledge_uncertain`, No WhatsApp without saving the number, invalid number 422).
- **Recipient source**: the saved number → `stored_whatsapp`; the customer's registered mobile → `registered_mobile`;
  anything else → `entered`.
- **Worker** (`worker.py`, an asyncio task started by the app's lifespan; `WHATSAPP_WORKER_ENABLED`): `pending` →
  render (phase 3) → `uploading` → upload (reuses an upload of the same PDF that has more than an hour left of its
  29 days) → `ready_to_send` → write-ahead `sending` → `accepted` / `failed` / `uncertain`. Conditional claims with
  a 5-minute lease; each stage committed before the next; no network call inside a transaction.
- **Retries**, up to 3 (30 s, 2 min, 10 min), only where repeating is safe: rendering, uploading (any failure but
  a definite refusal), and a send that certainly was not accepted (connection failed before sending, or Meta's
  throttling codes 4, 80007, 130429, 131056).
- **Not confirmed** (`uncertain`): a send timeout, dropped connection, HTTP 5xx, unreadable answer or no message id,
  or a crash while `sending` (lease expired). Never repeated automatically; a `retry` needs `acknowledge_uncertain`.
- **Definite refusals** are Failed with a plain message: 131026 "This number cannot receive WhatsApp messages.",
  190 "WhatsApp connection needs the Admin…", template codes "Invoice message template is not approved…", and others.
- **Checked again** before rendering and before sending: a bill cancelled after the request, or the integration
  switched off, fails the attempt (stage `eligibility`) without calling Meta.
- **Send claim and cancellation** (2026-12-26): the claim `ready_to_send` → `sending` is one transaction that first
  takes the bill's row lock (`lock_row(Sale, …, "updated_at")`, the lock Sales cancellation takes first; the bill row
  is not changed), then reads the bill and the switch again, then claims. A cancellation committed before the claim
  always fails the attempt without calling Meta. The transaction ends before the call to Meta: no lock is held during
  it. Retries, backoff and Not confirmed are unchanged.
- **Cancellation while sending** (`guards.py`, owner approval 2026-12-26): Sales cancellation takes the bill's lock,
  then `sending_guard` refuses (409 "Its invoice is being sent on WhatsApp right now. Try again in a moment.") while
  an attempt is `sending` with a live lease; the cancel preview shows the same reason. So a claim committed first
  always finishes its send before the bill can be cancelled; after a retryable error the next claim sees the
  cancelled bill. An attempt that is Not confirmed, or `sending` with an expired lease (the API stopped during it),
  does not block: the preview warns that WhatsApp may already have accepted the invoice.
- **The message**: the approved template, the PDF as its Document header ("Invoice <bill no>.pdf" or "… (revised).pdf"),
  and four values: customer name, shop name (the bill's seller snapshot, as printed; else the print settings company
  name), bill number, bill date DD-MM-YYYY. No amounts.
- The worker polls every 10 s and writes only when there is work (SQLite locks). Housekeeping daily: expired PDF
  files, render tickets older than a day.

## 10b. Delivery status (phase 4b; built, switched off)

- Off (the default) or without its two secrets: `/api/whatsapp/webhook` answers 404 to everything.
- On: a report must carry a valid signature, else 403 and nothing is read. Each status (`sent` · `delivered` ·
  `read` · `failed`) is kept once per (Meta message id, status), also for a message the ERP does not know; Meta's
  repeats change nothing. The attempt moves forward only (accepted → sent → delivered → read); a late report fills
  its time without moving the status back. `failed` after Accepted or Sent is a late failure (stage `delivery`,
  e.g. 131026 "This number cannot receive WhatsApp messages."); after Delivered or Read it is kept but changes nothing.
- Reports for another business number and incoming customer messages are ignored. Every signed report is answered
  200; `last_webhook_at` records the latest (the settings `version` is not touched).

## 10c. Employee screens (phase 5)

- **Saved bill** (`SaleViewPage`, after Print; owner approval 2026-12-23): `WhatsAppBillAction` shows **Send to
  WhatsApp** (or **Send again**) and the latest attempt's tag, e.g. "WhatsApp: Accepted 23-12-2026 03:05 PM", only for
  a customer bill that is not cancelled, while sending is on, to holders of `whatsapp:send`. While an attempt is on its
  way the tag refreshes every 5 s.
- **After a save** (`AddSalePage`, owner approval 2026-12-23): the bill opens as `/sales/{id}?whatsapp=1`; the dialog
  opens only when the bill can be sent and was not accepted yet; the parameter is then dropped (D8: the employee
  always presses Send).
- **Dialog** (`SendInvoiceDialog`): customer, invoice and date, no amounts; the number with its source, Change with
  checks as you type; the registered mobile comes with a pre-ticked "Save as WhatsApp number for future bills"; with
  nothing on record "Save" is pre-selected, with a different saved number "This invoice only" (old → new shown when
  saving); No WhatsApp: the number entered is saved (others cannot send); Not confirmed needs "I checked with the
  customer"; resend shows when it was accepted, to which number, and whether the bill changed since. Progress
  Preparing PDF → Uploading → Sending → Accepted, polled every 2 s while open; closing does not stop the send.
  Failed: the reason, **Retry**, **Change number and send**.
- **Sales → WhatsApp History** (`WhatsAppHistoryPage`, `whatsapp_history:read`): period, status filter, search, counts,
  server-side sorting and paging, Excel / PDF / print of the list, bill links (with `sale:read`), the sent PDF or
  "PDF expired". Delivered and Read columns appear while delivery status is on.

## 10d. PDF printer check (2026-12-26)

- `POST /api/whatsapp/settings/pdf-check` (`whatsapp_settings:manage`; `preflight.py`): prints a built-in **sample**
  invoice (bill "SAMPLE", "Sample Customer", one line; seller from the print settings) with the current sale-invoice
  print settings, logo and artwork, through the real path: headless Chromium (`pdf.render`), the render page on
  `WHATSAPP_RENDER_BASE_URL`, `POST /render`, and the PDF checks (`pdf.check`). Works before the Meta values are set.
- **Sends and keeps nothing**: Meta's client is not used; no message, document, upload or render-ticket row; no file;
  the PDF is dropped after the checks. One audit row per check (`pdf_check`, ok and the message). One check at a time
  (409).
- **Ticket**: one use, 60 s, in the API process's memory as a SHA-256 only (a render-ticket row needs a bill and a
  message; no migration). `POST /render` accepts it from a local caller only and answers it with the sample.
- **Status** (`pdf_printer` in `GET /settings`, shown as "PDF printer (this API)"): the last result in this process
  (state, when, pages, size, time, message; "Not checked since the API started" after a restart) and whether the
  Playwright package can be imported now.
- **Messages** (also on a real send): no package: "The PDF printer (the Playwright package) is not installed for
  this API: install it, then restart the API." (not retried); no browser: "The PDF printer (Chromium) is not
  installed on this computer."; render page unreachable: "The invoice page could not be opened at
  WHATSAPP_RENDER_BASE_URL: check that the frontend is running there."; too slow: "Preparing the PDF took too long."
- **One API process** (WHATSAPP_SETUP §5.1): the ticket is in this process's memory. When the page fails and the
  ticket was never spent here (its call went to another `--workers` process, or to no API), the check says "The
  invoice page did not reach this API with its ticket: run the API as one process (no --workers) …". The check
  always answers: every wait of the render is bounded, and the one-at-a-time flag is released.

## 11. Code

`backend/app/modules/whatsapp/`: `models.py`, `numbers.py` (phase 2), `render.py`, `pdf.py`, `documents.py`
(phase 3), `service.py`, `worker.py` (phase 4), `webhook.py` (phase 4b), `phone.py` (E.164 rules; India 10 digits starting 6–9 → `+91`, other
countries only with `+`), `client.py` (Graph API via `httpx`: connection test, upload, send), `settings.py`, `preflight.py` (PDF printer check),
`schemas.py`, `router.py`. Frontend:
`frontend/src/features/whatsapp/` (`api.ts`, `phoneRules.ts` mirroring `phone.py`, `numberRules.ts`,
`WhatsAppSettingsPage.tsx`, `WhatsAppCapture.tsx`, `CustomerWhatsAppTab.tsx`, `InvoiceRenderPage.tsx` on route
`/render/invoice` outside the signed-in layout; phase 5: `sendRules.ts`, `SendInvoiceDialog.tsx`,
`WhatsAppBillAction.tsx`, `WhatsAppHistoryPage.tsx` on `/sales/whatsapp-history`); menus Settings → Messaging →
WhatsApp Integration and Sales → WhatsApp History. Sales screens touched (owner approval 2026-12-23): `SaleViewPage.tsx`
(one component after Print), `AddSalePage.tsx` (`?whatsapp=1` after a save). `app/main.py` gains a lifespan that starts and stops the worker. Customer screens touched (additive): `CustomerPicker.tsx` (New Customer dialog), `CustomerFormPage.tsx`
(create only), `CustomerProfilePage.tsx` (tab).

## 12. Tests

`tests/test_whatsapp_phone.py`, `tests/test_whatsapp_settings.py`, `tests/test_whatsapp_numbers.py`,
`tests/test_whatsapp_render.py`, `tests/test_whatsapp_send.py`, `tests/test_whatsapp_webhook.py` (the last five also
on PostgreSQL in CI; webhook reports are signed in the tests as Meta signs them; Meta is replaced by `httpx.MockTransport`;
the two real-Chromium render tests use a local stand-in page and are skipped where Chromium is absent; CI installs
it), `tests/test_whatsapp_migration.py`;
`frontend/tests/whatsappPhoneRules.test.ts`, `frontend/tests/whatsappNumberRules.test.ts`,
`frontend/tests/whatsappSendRules.test.ts`. No test
calls Meta or sends a message.

## 13. Remaining phases

8 live trial (separate approval;
own phones only). Real customer messages, production credentials, the shop database migration and a production
release each need separate approval.
