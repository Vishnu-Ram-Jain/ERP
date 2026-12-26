# WhatsApp: the owner's setup guide

What the shop owner does in Meta's tools before invoices can be sent on WhatsApp, and later to switch on delivery
status. How the module works: [WHATSAPP_MODULE.md](WHATSAPP_MODULE.md). Decisions and sources:
[proposals/WHATSAPP_INTEGRATION.md](proposals/WHATSAPP_INTEGRATION.md).

Ground rules: never paste a token or secret into a chat, a ticket, Git or a screen of the ERP. Secrets go only into
`backend/.env` on the machine that runs the API, typed by you. The ERP shows only whether each value is set.

## 1. Checklist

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
| 9 | **English Utility template** with a Document header (plan §5), submitted in WhatsApp Manager → Message templates; wait for **Approved** | You (I draft the text) | Yes |
| 10 | **Payment method** in WhatsApp Manager / Billing Hub; confirm **INR** and the current India Utility rate | You | Yes, before real sends |
| 11 | **`.env` values** of [WHATSAPP_MODULE.md](WHATSAPP_MODULE.md) §5, entered by you on the machine that runs the test | You | Yes, for phase 8 |
| 12 | **Customer process:** ask for the WhatsApp number at customer creation; counter notice; stop on request | You and staff | Yes |
| 13 | Accountant / lawyer: retention (90 days), notice wording, a WhatsApp copy alongside the GST invoice | You | Before release |
| 14 | Delivery status: public HTTPS URL, `WHATSAPP_APP_SECRET`, `WHATSAPP_WEBHOOK_VERIFY_TOKEN`, then the switch | You, when ready | **No** (V1 works without it) |
| 15 | Official Business Account (green badge), other languages, higher limits | Later | No |

## 2. Step-by-step guide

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
   - Body and footer as agreed (plan §5), with sample values.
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
   - `WHATSAPP_RENDER_BASE_URL`: on the shop machine `http://127.0.0.1:5173` (§5.4); the server prints invoices from it.
   - Once per machine, the PDF printer (§5.2).
   - Then restart the API (§5.7).
   - In Silvix: **Settings → WhatsApp Integration → Test connection**. It checks the number, the template status and
     language, without sending anything. It does **not** check the PDF printer: press **Check PDF printer** on the
     same screen (§5.8). Then switch the integration **on**.
10. **First real send (phase 8, with approval):** a test bill on the scratch copy, to your own phone. Check the PDF
    against Print.
11. **When ready, for delivery and read status:** §4 below.

## 3. Who does what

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

## 4. Switching on delivery status (when ready; the ERP works fully without it)

1. A public HTTPS address that forwards **only** `/api/whatsapp/webhook` to the API on the shop machine. Recommended:
   Cloudflare Tunnel (a domain on Cloudflare, `cloudflared` installed on the shop machine, an ingress rule limited to
   that path). Installing it on the shop machine needs its own approval.
2. In `backend/.env`: `WHATSAPP_APP_SECRET` (Meta App → App settings → Basic → App secret) and
   `WHATSAPP_WEBHOOK_VERIFY_TOKEN` (a long random value you make up). Restart the API.
3. In Silvix: Settings → WhatsApp Integration → switch **Delivery status** on. It refuses until both values are set.
   Until it is on, the webhook address answers 404, so Meta's Verify in step 4 only works after this step.
4. In the Meta App: WhatsApp → Configuration → Callback URL `https://<your address>/api/whatsapp/webhook`, Verify token
   = the same value as in `.env` → Verify and save; subscribe to the `messages` field.
5. Send a test invoice to your own phone; the Settings screen shows the time of the last report received.

## 5. Deployment requirements (the machine that runs the API)

What a machine needs before WhatsApp can send. Everything else in the ERP runs without any of it: with none of the values
below set, the application starts, Settings → WhatsApp Integration shows **Not configured**, Send is refused and the
webhook address answers 404.

### 5.1 Architecture this section assumes

The shop runs the API and the screens on one machine ([DEVELOPMENT_WORKFLOW.md §9](DEVELOPMENT_WORKFLOW.md)):
uvicorn on `127.0.0.1:8000` (started from `backend/`), and the Vite server on `127.0.0.1:5173`, which serves the screens
and forwards `/api` to 8000. To make a PDF, the API starts a headless Chromium **on the same machine**, opens
`<WHATSAPP_RENDER_BASE_URL>/render/invoice` and that page calls `POST /api/whatsapp/render` once with a one-use ticket.
That endpoint answers only callers on the machine itself (loopback), so the browser, the screens and the API must be on
one machine. The PDF goes to Meta only after it has been made and checked.

**One API process.** Run uvicorn as a single process, as the shop does now: no `--workers` and no gunicorn.
Multi-process API deployment is not supported. With two processes (measured 2026-12-27) about half of the PDF
checks fail, because the check's ticket is known only to the process that issued it: the check then says "The
invoice page did not reach this API with its ticket …". Each process would also run its own send worker, its own
one-render-at-a-time lock and its own printer status; none of this is tested with more than one process.

### 5.2 Software

| Item | Version | Install (from `backend/`, in the project's virtual environment) |
|---|---|---|
| Python | 3.12 (the project's) | already present |
| `playwright` | **1.66.1** (pinned in `backend/requirements.txt`) | `pip install -r requirements.txt` (installs only what is missing; `httpx` 0.28.1, used for Meta, is already there) |
| Chromium headless shell | the build that Playwright 1.66.1 downloads (about 140 MB) | `python -m playwright install --only-shell chromium` |
| OS packages | macOS and Windows: none. Linux: Chromium's system libraries | Linux only: `python -m playwright install --with-deps --only-shell chromium` (as CI does; needs administrator rights) |

- Both are needed, and nothing reaches Meta without them. Package present but no browser: a send fails at the PDF
  step with "The PDF printer (Chromium) is not installed on this computer". No package at all: it fails at once at
  the PDF step with "The PDF printer (the Playwright package) is not installed for this API: install it, then restart
  the API." **Check PDF printer** in Settings shows the same messages without sending anything.
- Install the browser as the **same operating-system user that runs the API**: Playwright keeps it in that user's cache
  folder (macOS `~/Library/Caches/ms-playwright`, Windows `%LOCALAPPDATA%\ms-playwright`, Linux `~/.cache/ms-playwright`).
- Upgrading `playwright` later means running the browser install again.
- No npm package is needed: the render page is part of the existing frontend.

### 5.3 Environment variables

Read once when the API starts, from the process environment first, then from `backend/.env` if that file exists
(`.env` is git-ignored; it is not required). All names and their effects: [WHATSAPP_MODULE.md §5](WHATSAPP_MODULE.md).

| Variable | Needed for | Secret | If missing |
|---|---|---|---|
| `WHATSAPP_ACCESS_TOKEN` | sending, Test connection | **yes** | sending cannot be switched on |
| `WHATSAPP_PHONE_NUMBER_ID` | sending, Test connection | no | same |
| `WHATSAPP_BUSINESS_ACCOUNT_ID` | Test connection (template check) | no | same |
| `WHATSAPP_GRAPH_API_VERSION` | every call to Meta (e.g. the `v2x.0` in API Setup's sample) | no | same |
| `WHATSAPP_TEMPLATE_NAME` | sending (`invoice_pdf`) | no | same |
| `WHATSAPP_TEMPLATE_LANGUAGE` | sending (the code shown as approved, e.g. `en`) | no | same |
| `WHATSAPP_RENDER_BASE_URL` | the PDF (§5.4) | no | same; a wrong value fails each send at the PDF step |
| `WHATSAPP_APP_SECRET`, `WHATSAPP_WEBHOOK_VERIFY_TOKEN` | delivery status only (§4) | **yes** | delivery status cannot be switched on; the webhook answers 404 |
| `WHATSAPP_PDF_RETENTION_DAYS` | clean-up (default 90) | no | 90 |
| `WHATSAPP_WORKER_ENABLED` | the send worker (default `true`) | no | leave unset: `false` stops all sending |
| `WHATSAPP_GRAPH_BASE_URL` | Meta's address | no | leave unset (`https://graph.facebook.com`) |
| `STORAGE_DIR` | where PDFs are kept (§5.6) | no | `storage`, relative to the folder the API is started in (`backend/storage`) |

If values are kept in `backend/.env`, start the API from `backend/` (the file is looked up in the current folder).

### 5.4 `WHATSAPP_RENDER_BASE_URL`

**On the shop machine: `http://127.0.0.1:5173`.** It is the Vite server on the same machine, which serves
`/render/invoice` and forwards `/api` to the API, so the API sees a local caller.

- Use `127.0.0.1`, not `localhost`: the Vite server listens on IPv4 `127.0.0.1` only.
- No path and no trailing `/api`. The frontend's `VITE_API_BASE_URL` must stay unset: the headless browser blocks every
  request outside this one address.
- Never a public or LAN address. If the screens are ever served differently (built files behind a web server), the value
  is that server's address **on the API's own machine**, and that server must serve the screens (including
  `/render/invoice`) and forward `/api` to the API from the same machine.
- The frontend must be running whenever invoices are sent: without it, every send fails at the PDF step.

### 5.5 Network

- Outbound HTTPS (port 443) from the API machine to `graph.facebook.com`.
- Local only: `127.0.0.1:5173` (screens) and `127.0.0.1:8000` (API). Nothing needs to be reachable from outside.
- Inbound, only for delivery status (later, §4): a public HTTPS address forwarding **only** `/api/whatsapp/webhook` to
  `127.0.0.1:8000`. Never forward the Vite server or any other path.

### 5.6 PDF storage

- Files: `<STORAGE_DIR>/whatsapp/<bill id>/<random>.pdf`, written once (temporary file, then rename). At most 5 MB each.
- Must be on a persistent, local disk, writable by the API's user, kept across restarts and code updates (it is
  git-ignored, so `git pull` does not touch it). It is private: never serve it as static files.
- Kept for `WHATSAPP_PDF_RETENTION_DAYS` (90). The API deletes expired files itself, once a day while it runs; no
  scheduled task is needed. The database rows stay.
- It is **not** in the database backup (the backup procedure copies `silvix.db` only). If the shop must be able to show
  the exact copy a customer was sent, back up this folder as well. What a lost or unreadable file means:
  - **The bill is unaffected.** Sales, Print and every figure come from the database, not from these files.
  - **The exact copy sent is gone.** WhatsApp History → the sent PDF answers 410 with "This PDF was kept 90 days and
    has been deleted. Print the bill to get the invoice." (the same text as a normal expiry, though the file was
    lost early). The row stays, with its revision, date, page count, size and SHA-256, so what was sent is recorded
    but cannot be produced again. Print shows the bill as it is now, with today's print settings (or, for a bill in
    the GST register, its saved copy), which may differ from what was sent (a later edit or a changed layout).
  - **Send again, Retry and Change number** do not reuse the lost file. The next attempt prepares a **new PDF
    revision** from the bill and the print settings as they are then, and uploads it again. The customer gets a
    newly made copy, not the one sent earlier.
  - **An attempt already queued** whose file disappears before its upload fails at the upload step with "The
    prepared PDF is no longer stored. Send the invoice again." Nothing reaches the customer; the employee sends again.
    If the PDF was already uploaded to Meta (Meta keeps an upload about 30 days), that upload is still used and the
    send goes ahead.
- Chromium also needs the operating system's normal temporary folder.

### 5.7 Restart

- After setting or changing any value in §5.3: **stop and start the API**. `--reload` watches code files, not `.env`.
  The frontend needs no restart.
- After installing Playwright or the browser: restart the API as well (recommended).
- Switching sending or delivery status on and off is done in Settings and needs no restart.

### 5.8 Deployment verification checklist (sends nothing)

1. `python -m pip show playwright` in `backend/` shows `Version: 1.66.1`.
2. `python -m playwright install --only-shell chromium` ends without an error (it downloads only what is missing).
3. The API (one process, §5.1) and the frontend are running; `http://127.0.0.1:5173` opens the ERP on that machine.
4. Settings → WhatsApp Integration: every required value shows as set; secrets show only "set".
5. **Test connection**: Business number and Template both OK. This checks Meta, not the PDF printer.
6. The webhook address answers 404 while delivery status is off.
7. **Check PDF printer** (Settings → WhatsApp Integration): "Works" with the page count. It prints a built-in sample
   invoice (not a real bill) through `WHATSAPP_RENDER_BASE_URL` with the current print settings, sends nothing and
   keeps no PDF; it needs no Meta value. The row shows the result for the **running** API only ("Not checked since
   the API started" after a restart). The first check after the API and the frontend start takes longer while Vite
   prepares the page (measured on the development PC, 2026-12-27: 7.5–9.6 s idle, later checks 4–5 s). Each browser
   step may take up to 60 s and the render 65 s; past that the browser is closed and the check answers "Preparing the
   PDF took too long" (once, with every core of the PC kept busy by another program: after 84 s; the next check
   passed in 10 s). Run it again.
8. `<STORAGE_DIR>/whatsapp/` exists after that first PDF, and the History screen downloads the sent PDF.
