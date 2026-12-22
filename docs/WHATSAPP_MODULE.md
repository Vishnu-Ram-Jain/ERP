# WhatsApp invoice sending

Status (2026-12-23): **phases 1–2 of 8 built** on `feature/whatsapp-integration` (not merged, not released). Plan and the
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

## 6. The two switches (Settings → WhatsApp Integration)

- **Send invoices on WhatsApp**: refused until every required value is set. If a value disappears later, sending
  stops (the screen shows "On, but not configured").
- **Delivery status (webhook)**: webhook-ready V1 (D2 amended). Refused unless sending is on and both webhook
  secrets are set. Off: `/api/whatsapp/webhook` answers 404 and screens say delivery is not tracked; some failures
  (e.g. 131026, not on WhatsApp) then show as Accepted. On: Sent / Delivered / Read / Failed from Meta's reports.
  Nothing else in the application changes when it is switched on.

**Test connection** reads the business number and the template (approved, Utility, Document header, four body values)
from Meta. It sends no message.

## 7. API (`/api/whatsapp`)

| Method and path | Permission | Phase |
|---|---|---|
| `GET /status` → `{active, delivery_status}` | signed in | 1 |
| `GET /settings`, `PUT /settings` (`base_version`; 409 if stale; audited) | `whatsapp_settings:manage` | 1 |
| `POST /settings/test` (audited; sends nothing) | `whatsapp_settings:manage` | 1 |
| `GET /customers/{id}/number` → current, suggestion (registered mobile, only when nothing is on record), history | `customer:read`; numbers masked without `customer:update` | 2 |
| `POST /customers/{id}/number` `{action: set · no_whatsapp · remove, number, source: customer_created · customer_profile, expected_current_id}` (409 if stale; audited, numbers masked) | `customer:update`; `customer:create` alone records only a customer's first entry | 2 |
| Render, send / retry / resend, history, webhook | see the plan §8 | 3–5 |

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

## 9. Code

`backend/app/modules/whatsapp/`: `models.py`, `numbers.py` (phase 2), `phone.py` (E.164 rules; India 10 digits starting 6–9 → `+91`, other
countries only with `+`), `client.py` (Graph API via `httpx`), `settings.py`, `schemas.py`, `router.py`. Frontend:
`frontend/src/features/whatsapp/` (`api.ts`, `phoneRules.ts` mirroring `phone.py`, `numberRules.ts`,
`WhatsAppSettingsPage.tsx`, `WhatsAppCapture.tsx`, `CustomerWhatsAppTab.tsx`); menu Settings → Messaging → WhatsApp
Integration. Customer screens touched (additive): `CustomerPicker.tsx` (New Customer dialog), `CustomerFormPage.tsx`
(create only), `CustomerProfilePage.tsx` (tab).

## 10. Tests

`tests/test_whatsapp_phone.py`, `tests/test_whatsapp_settings.py`, `tests/test_whatsapp_numbers.py` (both also on
PostgreSQL in CI; Meta is replaced by `httpx.MockTransport`), `tests/test_whatsapp_migration.py`;
`frontend/tests/whatsappPhoneRules.test.ts`, `frontend/tests/whatsappNumberRules.test.ts`. No test
calls Meta or sends a message.

## 11. Remaining phases

3 PDF rendering (Playwright install needs the owner's go-ahead) · 4 sending pipeline · 4b webhook
endpoint (built, switched off) · 5 employee screens · 6 checkpoint · 7 pull request · 8 live trial (separate approval;
own phones only). Real customer messages, production credentials, the shop database migration and a production
release each need separate approval.
