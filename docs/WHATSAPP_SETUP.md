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
   - `WHATSAPP_RENDER_BASE_URL`: the address the ERP's screens are opened at on that machine (for example
     `http://127.0.0.1:5173`); the server prints invoices from it.
   - Once per machine, the PDF printer: `python -m playwright install chromium --only-shell` (about 140 MB).
   - Then restart the API.
   - In Silvix: **Settings → WhatsApp Integration → Test connection**. It checks the number, the template status and
     language (and, from phase 4, the PDF printer), without sending anything. Then switch the integration **on**.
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
