# Tag Printing P5: Frontend and Browser Print Experience
## Design and Technical Impact Assessment (design only, nothing implemented)

Status: for review. No source code, migrations, tests, documentation, database or package files were changed, staged or committed. Design v5 (`Tag_Print_Configuration_Design_v5.md`) is unchanged; where this document departs from it, the departure is named and needs approval.

Labels used throughout:
- **[Verified]**: read from the current code on `feature/tag_printing_submodule` at `f0677fa`.
- **[Proposed]**: a design decision for review.
- **[Question]**: needs an owner decision before implementation (all collected in section 21).

---

## 1. Starting-state verification [Verified]

| Check | Result |
|---|---|
| Repository | `ERP-tag-printing` (`git rev-parse --show-toplevel`) |
| Branch | `feature/tag_printing_submodule` |
| HEAD | `f0677fafe61d400b882cf15dd8216077f2fa177c` (= expected `f0677fa`) |
| Working tree | clean (0 entries in `git status --porcelain --untracked-files=all`) |
| P3 | `8d15156 feat(tag-print): add versioned configuration backend (P3)`, 14 files, +1597 −3 |
| P4 | `f0677fa feat(tag-print): add print requests and audit history (P4)`, 12 files, +2485 −34 |
| Frontend stack | React 18.3.1, antd 5.22.5, @tanstack/react-query 5.62.7, axios 1.20.0, react-router-dom 6.30.6 (`BrowserRouter`, not a data router), dayjs, Vite 6, TypeScript 5.7 |
| Tag-print frontend | none yet (no file in `frontend/src` mentions `tag-print`) |

Sources read in full or in the relevant parts: Design v5 (all 495 lines); `tag_print/catalog.py`, `labels.py`, `printing.py`, `router.py`; `inventory/models.py`, `schemas.py`, `tagging.py`, `editing.py`; `sales/BillPrintSettingsPage.tsx`, `SalePrintPage.tsx`, `InvoiceDocument.tsx` (formatting); `inventory/InventoryListPage.tsx`, `ReceiptTaggingPage.tsx` (operation outcomes), `InventoryFormPage.tsx` (Non-Tag Entry submit), `inventory/api.ts`, `tagOperations.ts`; `App.tsx`, `main.tsx`, `core/auth.tsx`, `core/api.ts`, `core/money.ts`, `core/safeNavigation.ts`, `components/ProtectedRoute.tsx`, `components/navigation/navConfig.tsx`, `components/AppLayout.tsx`; `frontend/package.json` and `frontend/tests/*`.

---

## 2. Current frontend architecture [Verified]

| Area | Finding | Relevance to P5 |
|---|---|---|
| Routing | `App.tsx`: every page except Login, layout and Dashboard is a `lazy()` route. Pages inside `<AppLayout>` get the menu. `/sales/:id/print` sits **outside** `AppLayout` (menu-less printable page). | New pages are lazy routes; the QR code stays out of the main chunk. |
| Router type | `BrowserRouter` (`main.tsx`), app wrapped in `React.StrictMode`. | `useBlocker` (data routers only) is unavailable; effects run twice in development. |
| Permissions | `useAuth().can(...codes)` = ANY of the codes; superuser / `*` = all (`core/auth.tsx`). Menu entries carry `perms` (ANY) and `requires` (ALL) (`navConfig.tsx`). `ProtectedRoute` checks sign-in only; pages check permissions themselves. | Same pattern for the new pages and actions. |
| Settings menu | One entry: Settings → Bill Print Configuration (`print_settings:manage`). | Tag Print Configuration becomes a sibling entry. |
| API client | `core/api.ts`: axios, `baseURL /api`, bearer token, single-flight refresh on 401. No `paramsSerializer` is set; no existing call sends a list query parameter. | `GET /candidates?product_ids=1&product_ids=2` needs `paramsSerializer: { indexes: null }` on that call (axios would otherwise send `product_ids[]=`). |
| Idempotency | `newIdempotencyKey()` (UUID v4 via `getRandomValues`, works over plain http on the LAN) in `inventory/api.ts`; `Idempotency-Key` header on tagging, sales and dealer transactions. `tagOperations.ts` keeps unresolved operations in `sessionStorage` (key + payload + fingerprint), retries with the same key, never sends what it cannot persist, treats a 403 on a retry as not definitive. | The print-request store follows the same proven pattern. UUIDs satisfy P4's key rule `^[A-Za-z0-9_\-:.]{8,128}$`. |
| Bill Print page | `BillPrintSettingsPage.tsx`: editor column (`xs=24 xl=11`) and preview column (`xl=13`, sample data, `InvoiceDocument preview`); buttons Save Settings / Discard changes / Restore defaults plus a "Version N" text; dirty = JSON comparison; no unsaved-changes guard; Restore defaults is not confirmed. | Layout pattern reused; Tag Print adds the approved confirmation and an exact three-button bar. Bill Print itself is not touched. |
| Printing convention | Invoice opens in a new tab (`window.open('/sales/:id/print', '_blank')`); the page injects `@page { size: A4 portrait }` and hides `.no-print`; the user clicks **Print**; the dialog is never opened automatically. | Reused ideas: `@page`, print-only CSS. Tag printing opens the dialog automatically once per accepted request (Design v5 R7). |
| Money display | `core/money.ts`: two decimals, ROUND_HALF_UP. Printed invoice: `₹` + `toLocaleString("en-IN", {min 2, max 2})` → `₹1,23,456.50`. Asset details: `₹10.00`. Inventory list column: `₹10` (no fixed decimals). | MRP format: see section 4. |
| Inventory row actions | `InventoryListPage.tsx`: antd `Dropdown` per row: View Asset; Edit (`inventory:update` and editable); divider + Void Tag (`inventory:delete`, danger). | One menu item is added; the others are untouched. |
| Frontend tests | `npm test` = `tsc -p tests/tsconfig.json` then `node --test` on an **explicit list** of compiled files in `package.json` `scripts.test`. Pure modules are tested directly; components with `react-dom/server` `renderToStaticMarkup` (e.g. `failedDialogContent.test.tsx`). No jsdom or testing library. | New test files need that `scripts.test` line extended (a `package.json` edit; see [Question] Q11). |

---

## 3. Sale Rate: the actual field [Verified]

There is **no column named "Sale Rate"**. The value the UI calls Sale Rate is `products.sale_price`.

| Property | Finding | Where |
|---|---|---|
| Column | `products.sale_price` | `inventory/models.py` |
| Type | `Numeric(14, 2)`, **nullable** (`Mapped[Decimal \| None]`) | `_MONEY = Numeric(14, 2)` |
| Unit | Indian rupees, two decimals, **the piece's whole sale value** (not per gram, not per Pcs) | model comment; `ReceiptTaggingPage.tsx:135` "> 0 = the piece's full sale value" |
| UI name | **"Sale Rate"** on weight pieces and Non-Tag (direct) entries; **"Sale Piece Price"** on Piece-line pieces; list column "Sale Rate / Price" | `assetEdit.salePriceLabel`, `AssetDetails.saleLabel`, `InventoryListPage` |
| Meaning of values | `NULL` = **"Not Set"** (Piece-line piece tagged before Sales Stage 2). `0.00` = **"priced at sale"**: the price is calculated at billing from the day's silver rate, purity, wastage and Sale MC. `> 0` = a **fixed** sale value for the piece. | model comment, `saleRules.ts`, `editing.py:328-331` |
| GST | The Sale Value is **taxable value before GST**: GST is added per component on the bill (`saleRules.ts`: "GST per component = round2(Taxable × rate / 100)"). | `frontend/src/features/sales/saleRules.ts` |
| Visibility | Not cost-restricted: only `purchase_value` is stripped without `sale:view_cost` (`inventory.service.strip_cost`). | MRP leaks no cost data. |

How it is filled:

| Flow | `sale_price` written | Rule |
|---|---|---|
| Receipt Tagging, weight line | the Sale Rate typed per row, `>= 0` (0 = priced at sale); falls back to the old `piece_rate` field if `sale_price` is not sent | `tagging.py:_sale_rate`, schema `ge=0` |
| Receipt Tagging, Piece line | the Sale Piece Price, **required, > 0** | `tagging.py:510-513` |
| Non-Tag Entry | the typed Sale Rate, `>= 0` (form default 0) | `schemas.py:85`, `InventoryFormPage.tsx:117` |
| Asset edit (in stock) | editable: Piece-line pieces need > 0; others need a value `>= 0` | `editing.py:328-331` |
| Piece-line piece tagged before Stage 2 | `NULL` | model comment |

**Consequence:** many weight pieces will carry `0.00` (priced at sale on the day). That is not a price; printing "MRP ₹0.00" would be wrong. See [Question] Q1.

---

## 4. Mapping from Sale Rate to printed MRP [Proposed, needs Q1–Q4]

| `products.sale_price` | Printed MRP value | Suppression reason in `suppressed.mrp` |
|---|---|---|
| `> 0`, e.g. `10.00` | `₹10.00` (Q4) | n/a |
| `1234567.50` | `₹12,34,567.50` | n/a |
| `0.00` (priced at sale) | **suppressed** (recommended, Q1) | `priced_at_sale` |
| `NULL` (Not Set) | suppressed (required by the brief) | `not_set` |
| Test label | suppressed (required: never a real item's Sale Rate, no invented value) | `test_label` |

Rules (all enforced on the **backend**, in `labels.py`):
- the value is exactly the stored `sale_price`: no multiplication by Pcs or weight, no rate, no metal rate, no other field;
- formatting only: quantise to 0.01 (already the stored scale), Indian digit grouping, `₹` prefix: the printed-invoice convention (`InvoiceDocument.tsx`);
- the same value is used for Piece-line pieces ("Sale Piece Price", the same column; Q2);
- never `purchase_rate`, `mc`, `net_mc`, `purchase_value`, `pcs_rate`, `total_amount`, `sale_mc`, `net_sale_mc`, `stone_cost`, metal rates, weights;
- the caption stays configurable (default `MRP`). The frontend never computes or formats MRP: it renders the string the backend returns.

---

## 5. Backend amendment: required [Proposed, needs separate authorisation]

### 5.1 Why the frontend cannot do it alone [Verified]
- P4 `labels._item_value` returns `(None, NO_SOURCE)` for `mrp`; `catalog.CATALOG` marks MRP `has_source=False`; `catalog.warnings` emits `mrp_no_source` permanently.
- Label values exist only inside an accepted print request (`POST /requests`), which records history. There is **no read-only endpoint** that returns an item's label values, so a real-item preview would have to re-implement the mapping in the browser (forbidden for MRP by the brief, and a drift risk for every field).

### 5.2 Smallest safe change ("P4a", one focused backend commit before the P5 frontend)

| File | Change |
|---|---|
| `backend/app/modules/tag_print/labels.py` | `mrp` → `_rupees(p.sale_price)` when `> 0` (Q1), else suppressed `not_set` / `priced_at_sale`; `_rupees()` = quantize 0.01 ROUND_HALF_UP, Indian grouping, `₹` prefix; test label MRP reason `test_label`; new `item_values(product) -> {key: (value, reason)}` (every item field, ignoring on/off; Shop Code excluded, it is configuration) reused by `build_label`, so preview and print share one mapping. Keep the `NO_SOURCE` constant (older history rows carry it). Module docstring updated. |
| `backend/app/modules/tag_print/catalog.py` | MRP `has_source=True`, source "The item's Sale Rate (Sale Piece Price on Piece-line items); not printed when 0 (priced at sale) or not set"; remove the `mrp_no_source` warning branch; docstring updated. **No schema change**: the `mrp` field already exists in every saved configuration. |
| `backend/app/modules/tag_print/printing.py` | new read-only `preview_values(session, product_id \| tag_number)`: `{product_id, tag_number, status, printable, reason, fields: {key: {value, reason}}}`. Writes nothing; uses `inventory.get_by_tag` for a Tag Number (the existing exact lookup). |
| `backend/app/modules/tag_print/router.py` | `GET /tag-print/preview?product_id=` or `?tag_number=` (permission `tag_print_settings:manage`, Q13) with a response model; docstring. |
| `backend/tests/test_tag_print_config.py` | MRP now `has_source`; warning lists without `mrp_no_source` (lines 86, 89, 109, 121-123, 356, 366, 370). |
| `backend/tests/test_tag_print_requests.py` | replace the "MRP always suppressed" tests (lines ~212-241, 291, `test_mrp_is_suppressed_even_when_prices_are_set`) with the MRP tests of section 19.1; the AST guard allows `sale_price` only and keeps forbidding every other price/cost attribute and the metal-rate modules. |
| `docs/BUSINESS_RULES.md`, `docs/ARCHITECTURE.md` | Label-data row: MRP = Sale Rate (supersedes Design v5 D1, owner 2026-12-17); preview endpoint row. |

Not changed: models, migrations (none needed), `tag_print_config_versions` rows (P3 versions untouched), request/response schemas of the existing endpoints (`values`/`suppressed` are already `dict[str, str]`), permissions, Bill Print, inventory, sales.

History behaviour: `tag_print_log.printed_values` already snapshots the printed strings, so the MRP printed at request time is kept even if the Sale Rate is edited later. Rows recorded before P4a keep `"mrp": "no_source"`, which is a true record of what was requested.

### 5.3 Amendment or P5 dependency?
**Recommendation: a narrowly scoped P4 amendment (P4a), separately authorised and committed before any P5 frontend commit.** It changes backend label-data rules and their tests, which are P4's responsibility; mixing it into frontend commits would hide a business-rule change inside UI work. The P5 frontend depends on it (MRP display and real-item preview).

---

## 6. Settings → Tag Print Configuration page [Proposed]

Route `/settings/tag-print` (lazy), menu Settings → **Tag Print Configuration** (`perms: ["tag_print_settings:manage"]`). Independent of Bill Print (own route, API module, components).

Layout (desktop, `xl` and wider):

```
Settings / Tag Print Configuration                         Version 3 · saved 17-12-2026 10:42 by admin
[warnings: Alert list]
┌ Editor (xl=12) ─────────────────────────────┐ ┌ Preview (xl=12, sticky) ──────────────────────┐
│ Fields  (Collapse: one panel per field,      │ │ Source: (•) Sample values  ( ) Real item [tag]│
│   header = switch + label + flag + caption)  │ │ [ left flag ][ right flag ]  schematic, mm*   │
│ Shop      Shop Code                          │ │ * provisional: label not measured (P0)        │
│ Physical  width / height / split / gap /     │ │ Unsaved changes are previewed; printing uses  │
│           offsets (provisional limits shown) │ │ the saved version only.                       │
└──────────────────────────────────────────────┘ │ [Print test label]  (saved version only)      │
                                                  └───────────────────────────────────────────────┘
──────────── sticky bottom bar: [Save Settings] [Discard Changes] [Restore Defaults] ────────────
```

- Version, saved time and user are shown in the header, not in the bottom bar, so the bar holds **exactly three actions**.
- Data: `GET /tag-print/config` → `version`, `config`, `defaults.template`, `catalog`, `warnings`, `limits`.

Bottom actions:

| Action | Enabled | Behaviour |
|---|---|---|
| **Save Settings** | only when the editor differs from the saved config | `PUT /tag-print/config {base_version: version, config}`. 200 → editor reset to the returned saved config, success message. 409 `config_version_conflict` → modal "Someone saved the Tag Print Configuration after you opened it." with **Reload** (loses edits) / **Keep editing**. 422 → `details.field_errors` (dotted paths such as `template.fields.mrp.size_pt`) shown at the fields and summarised. |
| **Discard Changes** | only when changed | editor = deep copy of the last saved config. Nothing persisted. |
| **Restore Defaults** | always | confirmation dialog with the approved wording (Design v5 §10); on confirm the editor gets `{schema, template: defaults.template, shop: editor.shop, physical: editor.physical}`. Nothing persisted. Save persists it; Discard returns to the saved state. |

Unsaved changes when leaving: `beforeunload` covers reload and tab close. In-app navigation cannot be blocked with `BrowserRouter` (`useBlocker` needs a data router); see [Question] Q10.

Warnings (never change the configuration):

| Warning | Source |
|---|---|
| Shop Code on but blank | client mirror of server `shop_code_blank` (editor state) |
| QR Code off / Tag No. off | client mirror of `qr_code_off` / `tag_number_off` |
| Overlapping fields | client mirror of `fields_overlap` (same rectangle test) |
| Label size not measured and saved: printing disabled | client mirror of `label_size_not_set` |
| **Printer calibration not yet validated (P6 pending)** | static notice: the P3 schema has no "calibration validated" property, and none is invented |
| **This item has no MRP** (real-item preview only) | from `GET /preview`: `suppressed.mrp` = `priced_at_sale` / `not_set` |
| ~~MRP has no data source~~ | removed by P4a |

The client warnings are a pure function (`configEditor.ts`) of the editor state; the server's `warnings` for the saved version are authoritative and identical in wording.

---

## 7. Field editor and preview [Proposed]

### 7.1 Field editor
One Collapse panel per catalogue field, in catalogue order. Only properties that exist in the P3 schema [Verified]:

| Property | Control | Fields | Limits (mirrored client-side, enforced by the server) |
|---|---|---|---|
| `enabled` | Switch in the panel header | all | QR Code and Tag No. not both off (C-2) |
| `flag` | Segmented Left / Right | all | `left` / `right` |
| `x`, `y`, `w`, `h` | InputNumber, step 0.1, suffix "% of flag" | all | 0–100, one decimal, `w`,`h` > 0, `x+w ≤ 100`, `y+h ≤ 100` |
| `rotation` | Select 0 / 90 / 180 / 270 | all | |
| `error_level` | Select L / M / Q / H | QR Code | |
| `caption` | Input, maxLength 20 | text fields | printable characters |
| `font` | Select Sans / Serif / Mono | text fields | `sans`, `serif`, `mono` |
| `size_pt` | InputNumber 4–24, step 0.5 | text fields | one decimal |
| `bold`, `italic` | toggle buttons | text fields | |
| `align` | Segmented left / center / right | text fields | |

The panel also shows the catalogue's `source` text ("Category name", "The item's Sale Rate …"). Clicking a box in the preview opens its panel (selection highlight). Drag-to-position is **not** proposed for P5 (numeric inputs are exact and testable); it can be added later without a schema change.

Shop section: Shop Code (max 12). Physical section: `label_width_mm`, `label_height_mm`, `flag_split_mm`, `gap_mm` (blank = not measured), `offset_x_mm`, `offset_y_mm` (±5), with the server's `limits` shown and labelled **provisional until P0/P6**. Nothing is prefilled.

### 7.2 Preview
- **One renderer** (`TagLabel.tsx`, section 13) for the preview, the test label and real printing, so the preview cannot drift from the print.
- **Template:** the editor state (unsaved changes are previewed). A notice states: "Printing and test labels use the saved version N, not these unsaved changes."
- **Values:**
  - *Sample values* (default): a static sample set, badged **"Sample values — not a real item"**, so every enabled field is visible; Q14 decides whether the sample shows a sample MRP or none.
  - *Real item*: a Tag Number typed or pasted → `GET /tag-print/preview?tag_number=` (P4a). Values come from the backend mapping, identical to what a print request would return; Shop Code comes from the editor state. Missing values are suppressed with their captions, exactly as printed; a list "Not printed for this item: MRP (priced at sale), Purity (no purity)" explains why. Ineligible items (sold, voided …) can be previewed read-only with a status badge (Q15); printing them is still refused by the server.
- **Geometry:**
  - labels **not measured**: a schematic two-flag box with a fixed provisional aspect ratio, captioned "Schematic — not to scale (label not measured, P0)";
  - **measured**: drawn to the saved millimetres under the provisional interpretation of section 13.3, still captioned provisional until P6.
- **QR:** antd `QRCode` (`type="svg"`, `errorLevel` from the config, `bordered={false}`), payload exactly the label's `values.qr_code` (= the stored Tag Number). No other QR package.

---

## 8. Receipt Tagging and Non-Tag Entry integration [Verified facts, Proposed flow]

### 8.1 Which operations prompt

| Operation | Prompt? | Item ids and count from | Verified |
|---|---|---|---|
| Receipt Tagging, weight line, `runOperation` → `done` (fresh 201) | yes | `out.result.created[].id`, `created.length` | `ReceiptTaggingPage.tsx:661-665` |
| Receipt Tagging, Piece line (same `runOperation`) | yes | same | same path |
| Receipt Tagging, `done` because the server **replayed** an earlier completed request, or a key conflict resolved as "recorded for this line" | yes (Q7) | `created[]` of that recorded result: exactly that operation's items | `out.result.replayed`, `out.fromConflict` |
| Receipt Tagging, **status check** recovery (`checkStatus` → `done`) | yes (Q7) | `out.result.created[]` | `ReceiptTaggingPage.tsx:621` |
| Receipt Tagging, rejected / blocked / conflict / unpersisted | no | n/a | |
| Non-Tag Entry create (`POST /inventory` → 201 `Product`) | yes | `[c.id]`, count 1 | `InventoryFormPage.tsx:131-141` |
| Asset edit (`InventoryEditRoute`) | no (no new tag) | n/a | |

All required identifiers are already returned. **No integration gap and no backend change in tagging or Non-Tag Entry.**

### 8.2 Prompt
After the existing success message, if `can("tag_print:print", "tag_print:reprint")`:

> **X items have been tagged successfully. Do you want to print these tags now?**   [Print Tags] [Not Now]

(X = `created.length`; "1 item has been tagged successfully…" for one.)
- **Not Now**: closes; nothing is sent.
- **Print Tags**: starts a print operation (section 14) for exactly `created[].id` in response order. The tagging operation is already resolved in `tagOperations` before the prompt opens, so printing can never retry, repeat or roll back tagging; a print failure or cancellation never touches inventory or Tag Numbers (P4 writes only its own tables).
- Non-Tag Entry: the page currently navigates to the inventory list right after success; the prompt is shown first and navigation follows on **Not Now** or after the print operation closes.
- When tag printing is not configured (`GET /layout` → 409 `tag_print_not_configured`, cached), the modal is not shown; an info message says "Tag printing is not set up yet" (Q8).
- The prompt module contains no QR code; the print runner is lazy-loaded on **Print Tags**.

---

## 9. Inventory Action menu [Proposed]

One item added to the existing `Dropdown`, between **Edit** and the **Void Tag** divider, only when `can("tag_print:print", "tag_print:reprint")`:
- When the menu opens (`onOpenChange`), one advisory call `GET /tag-print/candidates?product_ids=<id>` (cached per row for a short time).
- Label and state:

| Candidate answer | Item |
|---|---|
| loading | "Print Tag" (disabled, spinner) |
| printable, `would_be: print` | **Print Tag** (disabled with tooltip if the user lacks `tag_print:print`) |
| printable, `would_be: reprint` | **Reprint Tag** · "last requested DD-MM-YYYY" (disabled with tooltip without `tag_print:reprint`) |
| not printable | "Print Tag" disabled, showing the server's reason ("Tag Number X has been sold.") |
| call failed | "Print Tag" enabled; the runner reports the server's answer |

- Click → print operation for `[row.id]` (Reprint asks for an optional reason first, max 200).
- The row's own `status` is never used to decide eligibility; the server decides again on the request.
- View Asset, Edit and Void Tag are unchanged.

(Optional, Q12: the same action as a button on the Asset Detail page.)

---

## 10. Print / reprint flow [Proposed]

```
click (Print Tags / Print Tag / Reprint Tag / Print again / Print test label)
  └─ new op {key: newIdempotencyKey(), kind, ids, reason}  → persisted in sessionStorage (state created)
      └─ lazy PrintRunner overlay opens
          ├─ GET /tag-print/layout  → 409 not configured: show message, op discarded (never sent)
          ├─ POST /tag-print/requests  {config_version: layout.version, product_ids, reason}
          │      header Idempotency-Key: op.key            (state sending; auto-retry same key)
          ├─ 201 / 200 → store response; render labels; dialog guard → window.print() once
          └─ after the dialog: "Print dialog opened for N labels (request #57, version 3)."
                 [Print again] (new key → server classifies as reprint)   [Close]
```

Error handling (all messages from the server's `message`/`details`):

| Response | Shown as | Retry? | Op state |
|---|---|---|---|
| network error, timeout, 5xx, **503 `database_busy`**, 409 `tag_print_busy` | "Waiting for the server… retrying" | automatic, **same key**, max 3 (1 s, 2 s, 4 s) | stays unconfirmed → **Resume this print** (same key) |
| 409 `tag_print_not_configured` | "Tag printing is not set up yet…" | no | resolved (not recorded) |
| 409 `config_version_stale` | "The configuration changed. Print again to use version N." | no; **Print again** = new click, new key | resolved (not recorded) |
| 422 `labels_not_printable` | table of `details.labels[]` (Tag Number + reason) | no | resolved |
| 403 with `details.labels[]` (per label) | "You cannot reprint 10000008 …" per label | no | resolved |
| 403 without details on a **retry** (route-level check runs before the replay lookup) | "Permission changed; this print may already be recorded. Check Tag Print History." | no | kept as unconfirmed (like tagging: a 403 on a retry is not definitive) |
| 403 with `details.missing_permissions` | "This print was recorded, but you can no longer receive its labels." | no | resolved, **no dialog** |
| 409 `request_key_reused` | internal error (should never happen) | no | resolved |
| 422 validation (key, reason) | field message | no | resolved |

Reprint reason: shown (optional) whenever the candidates say any label would be a reprint, and always for **Reprint Tag** and **Print again**.

Cancelled browser dialog: the app cannot tell a cancelled dialog from a printed label (Design v5 F-8). The result panel always offers **Print again**, which is a new deliberate request (new key) that the server classifies as `reprint` and that needs `tag_print:reprint`. Wording never says "printed": "Print request accepted", "Print dialog opened".

---

## 11. Test-label flow [Proposed]

In the preview panel (never in the bottom bar): **Print test label**.
- Shown when `can("tag_print:print")`; disabled with a reason when there are unsaved changes ("Save first: the test label uses the saved version") or when the saved version has no label size.
- Click → op `{kind: "test"}` → `POST /tag-print/requests/test {config_version: <saved version>}` with a new key → same runner, same retry and dialog rules.
- Rendering: the response's `layout` and `values`: QR payload `TEST ONLY` exactly, every enabled text field `TEST ONLY`, Shop Code as saved, MRP suppressed (`test_label`).
- **Mandatory marking**: because `test_only === true`, the renderer draws the response's `marking` ("TEST ONLY") as a fixed band on **each flag**, independent of every field's visibility. It is drawn even when Tag No. and all optional text fields are off (the P4 handover requirement), and never on an inventory label.
- No inventory or inventory-linked history: guaranteed by P4 (test requests have no `tag_print_log` rows).

---

## 12. Print history UI [Proposed]

Route `/tag-print/history` (lazy), menu **Products → Tag Print History** (Q9), `perms: ["tag_print_log:read"]`.

Two tabs:

**Labels** (`GET /tag-print/log`, one row per inventory label)

| Column | Source |
|---|---|
| Requested at | `requested_at` (business time zone formatting as elsewhere) |
| Tag Number | `tag_number` (snapshot at request time); link to the asset only with `inventory:read` |
| Print / Reprint | `action` tag |
| Requested by | `user_name` (click → filter by `user_id`) |
| Request | `request_id` (opens the request drawer) |
| Version | `config_version` |
| Reason | `reason` |
| MRP printed | `values.mrp` or "—" with the reason from `suppressed.mrp` (`no_source` on rows recorded before P4a) |
| Status today | `current_status` (information only) |

Filters: Tag Number (exact, case-insensitive: the server's rule), action, date from/to, user (click-to-filter: there is no user list readable with `tag_print_log:read`; see gap G4). Server pagination (`page`, `page_size`).

**Requests** (`GET /tag-print/requests`): time, kind (labels / test), user, version, reason, label count, prints, reprints. Row → drawer `GET /tag-print/requests/{id}`:
- every label drawn with **the request's own stored `layout` and `values`** through `TagLabel` (the exact label requested, not rebuilt from today's data);
- `current_status` per label;
- a **Print again** action for in-stock items (new key, reprint).

Historical entries stay understandable after sales, voids, Sale Rate edits or renamed categories, because only snapshots are displayed. No other history source is used.

---

## 13. Browser print renderer [Proposed]

### 13.1 Modules
- `TagLabel.tsx`: the **only** module importing antd `QRCode`. Props: `{template, physical | null, values, marking?, mode: "preview" | "print"}`. It renders the two flags and, per enabled field present in `values`, its box. Fields absent from `values` render **nothing** (no caption, no box). Captions: `"{caption} {value}"` (caption omitted when blank). Font family map: sans → `Arial, Helvetica, sans-serif`; serif → `"Times New Roman", serif`; mono → `"Courier New", monospace`. Size in `pt`, bold, italic and alignment from the template; rotation via CSS `transform: rotate()` about the box centre (90/270 swap the text axis).
- `labelGeometry.ts` (pure): flag rectangles and field boxes in mm or %, page size, offsets, the fit check.
- `PrintRunner.tsx` (lazy chunk): op handling, the print host and dialog guard.

### 13.2 Print host
- A portal `<div id="tag-print-host">` holding only the labels of the accepted response, one label per page.
- A `<style>` element present **only while the host is mounted**:

```css
@page { size: <W>mm <H>mm; margin: 0 }
@media print {
  body > *:not(#tag-print-host) { display: none !important }   /* app, menus, modals, messages */
  #tag-print-host .tag-page { width: <W>mm; height: <H>mm; break-after: page; overflow: hidden }
}
@media screen { #tag-print-host { position: fixed; left: -10000px; top: 0 } }
```

- Nothing of the application (menus, buttons, antd modals and messages, which are also `body` children) can print.
- The style is removed when the runner closes, so the invoice's own `@page` is never affected.

### 13.3 Physical geometry before P0 [Question Q6]
The saved physical settings do not say which edge the flag split is measured along or how the flags sit (P3 deliberately checks `flag_split_mm` only as a positive distance). Printing needs some interpretation.

Proposal, **provisional and labelled as such everywhere**:
- page = `label_width_mm × label_height_mm`;
- left flag = `[0, flag_split_mm]` across the width;
- right flag = `[flag_split_mm, label_width_mm]`;
- both flags full height;
- content shifted by `offset_x_mm`, `offset_y_mm`;
- `gap_mm` is left to the printer driver's media setting (P0-2/P6).

If the saved split is not inside the width, the runner refuses to open the dialog ("The saved flag split does not fit this interpretation; check the measurements"). The alternative is to allow printing only after P0 confirms the geometry. Either way **no dimension is invented**: without saved measurements the server already refuses every print (`tag_print_not_configured`), and the frontend never bypasses that.

### 13.4 Fit and QR
- Long historical Tag Numbers: the text shrinks to fit down to 4 pt (the schema minimum), measured in a layout effect.
- If text still overflows, the dialog is **not** opened automatically. The runner shows a warning with **Print anyway**, which opens the dialog once for the same key; this is still the first dialog for that key.
- QR: `type="svg"` (crisp at any scale), square within its box (`min(w, h)`), quiet zone kept inside the box. Whole-dot module sizing at 203 dpi (Design v5 §8.2) depends on P0/P6 and is not claimed in P5.

---

## 14. Idempotency and print-dialog state [Proposed]

`printOperations.ts`: a pure module with a `KeyValueStore` abstraction, the same pattern as `tagOperations.ts`.

Record, stored in `sessionStorage` under `silvix_tag_print_op:<userId>:<key>`:

```ts
{ version: 1, userId, key, kind: "labels" | "test", body, createdAt,
  state: "created" | "sending" | "unconfirmed" | "dialog_opened" | "done_no_dialog" | "resolved",
  attempts, requestId?, response? }
```

| Rule | Implementation |
|---|---|
| F-1 key only from a click | `beginPrint()` is called only in click handlers; it creates the key and **persists before sending** (storage unavailable → nothing sent, message shown). |
| F-2 retries reuse the key | the send loop resends the identical body with the same key (network, 5xx, 503, `tag_print_busy`; max 3). Refusals are not retried. |
| F-3 at most one automatic dialog per key | on the first successful response for a key: `flushSync` renders the labels; the state is written `dialog_opened` to storage **before** `window.print()`; a later response for the same key (duplicate, replay, StrictMode double call) finds `dialog_opened` and opens nothing. |
| F-4 never from render/effect | `window.print()` is called only from the async continuation of the click handler or of the explicit **Resume** click, never from render or `useEffect`. React StrictMode double effects therefore cannot open it. |
| F-5 reload safety | on load, `PendingPrintNotice` (a small banner mounted in `AppLayout`, no QR) lists this user's ops in `created`/`sending`/`unconfirmed`: "A tag print request was sent but not confirmed: [Resume this print] [Dismiss]". **Resume** resends the same key (the server replays or processes it) and opens the dialog once if this key never opened it. Ops in `dialog_opened` never reopen; they offer **Print again** (new key). |
| F-6 deliberate repeats get a new key | **Print again**, **Reprint Tag** and a new prompt click always call `beginPrint()`. |
| F-7 one action at a time | buttons are disabled while an op is `sending`; a double click cannot create two keys. |
| F-8 no audit from the dialog | `beforeprint`/`afterprint` are only used to show "dialog closed"; nothing is recorded. |

**Apparent conflict and precise resolution.**
- *Design v5 F-3:* the dialog opens on "the first successful response (201, or 200 replay)".
- *Brief:* "replayed responses must never automatically reopen the browser print dialog".
- *Resolution:* the decision is made **per key and per tab**, not by the `replayed` flag. A key opens the dialog **at most once, ever**.
  - A 200 replay can open it only if that key has **never** opened a dialog in this tab. That happens only when the first response was lost: an automatic retry within the same click, or an explicit **Resume** after a reload.
  - That is the first delivery to the user, not a reopening.
  - Every replay for a key whose dialog already opened shows the stored result with **Print again** and opens nothing.
  - This satisfies both statements without changing the approved rule.

Other points:
- Ops are per tab (`sessionStorage`) and per user (scoped key); another tab or user never resumes them.
- `dismiss` of an unconfirmed op only forgets it locally. If it was recorded, it appears in Tag Print History.
- Settled ops are pruned after 24 hours.

---

## 15. Permission matrix [Verified backend, Proposed UI]

| UI element | Shown / enabled when | Server check |
|---|---|---|
| Settings → Tag Print Configuration (menu, page) | `tag_print_settings:manage` | `GET/PUT /config`, `/config/defaults`: manage |
| Real-item preview | manage | `GET /preview` (P4a): manage (Q13) |
| Print test label | manage **and** `tag_print:print` | `POST /requests/test`: print |
| Print Tags prompt after tagging | `tag_print:print` or `tag_print:reprint` | per label |
| Inventory Print Tag / Reprint Tag item | print or reprint (menu item); enabled per candidate: print → `tag_print:print`, reprint → `tag_print:reprint` | `GET /candidates`: print or reprint; `POST /requests`: per label |
| Mixed batch | runner shows which labels need which permission (from candidates) | 403 per label: **both** needed for a mixed batch |
| Print again | `tag_print:reprint` | per label (reprint) |
| Resume this print | any signed-in user who owns the op | route check, then replay with **current** permissions (P4) |
| Products → Tag Print History, request drawer | `tag_print_log:read` | `/log`, `/requests`, `/requests/{id}`: log read; `/config/versions/{v}`: manage or log read |
| Asset link in history | additionally `inventory:read` | inventory API |

Hiding a control is never the protection: every action is checked by the server.

---

## 16. API integration mapping [Verified paths and shapes; P4a items marked]

| Use | Call | Request | Response used |
|---|---|---|---|
| Load settings | `GET /api/tag-print/config` | | `version, saved_at, saved_by_name, config_sha256, config, defaults.template, catalog[], warnings[], limits` |
| Save | `PUT /api/tag-print/config` | `{base_version, config}` | same as GET; 409 `config_version_conflict`; 422 `details.field_errors` |
| Restore preview (optional) | `GET /api/tag-print/config/defaults` | | `config, warnings` (the page uses `defaults.template` locally) |
| Version history | `GET /api/tag-print/config/versions`, `/{v}` | `page, page_size` | summaries; full snapshot |
| **Item preview (P4a)** | `GET /api/tag-print/preview` | `product_id` or `tag_number` | `{product_id, tag_number, status, printable, reason, fields{key:{value,reason}}}` |
| Print page layout | `GET /api/tag-print/layout` | | `version, saved_at, config_sha256, shop, template, physical`; 409 `tag_print_not_configured` |
| Advisory classification | `GET /api/tag-print/candidates` | `product_ids` repeated (`paramsSerializer: {indexes: null}`), or `tag_number` | `config_version, items[{product_id, tag_number, printable, reason, would_be, last_requested_at}]` |
| Print / reprint | `POST /api/tag-print/requests` + `Idempotency-Key` | `{config_version, product_ids, reason}` (extra keys forbidden) | 201/200 `{request_id, replayed, kind, requested_at, user_id, config_version, config_sha256, reason, test_only, marking, layout{template, physical}, labels[{position, product_id, tag_number, action, values, suppressed}]}`; header `Idempotent-Replayed` (not CORS-exposed, so the body flag is used) |
| Test label | `POST /api/tag-print/requests/test` + `Idempotency-Key` | `{config_version}` | same shape; `test_only: true`, `marking: "TEST ONLY"` |
| History: requests | `GET /api/tag-print/requests` | `page, page_size, kind, user_id, date_from, date_to` | `items[{request_id, kind, requested_at, user_id, user_name, config_version, reason, label_count, print_count, reprint_count}], total` |
| History: request | `GET /api/tag-print/requests/{id}` | | `…, test_only, layout, labels[{…, values, suppressed, current_status}]` |
| History: labels | `GET /api/tag-print/log` | `page, page_size, tag_number, product_id, user_id, action, date_from, date_to` | `items[{log_id, request_id, requested_at, user_id, user_name, action, position, product_id, tag_number, config_version, reason, values, suppressed, current_status}], total` |

Note: the API names inventory items `product_ids` / `product_id`; this is the established term for `products.id` (sales and inventory APIs use the same name).

---

## 17. Responsive behaviour [Proposed]

| Width | Configuration page | Print runner | History |
|---|---|---|---|
| ≥ 1200 px (`xl`) | editor and preview side by side; preview sticky | modal 720 px | full table |
| 768–1199 px | preview above the editor (collapsible "Preview" card); field panels full width | modal full width | table with horizontal scroll for secondary columns |
| < 768 px | the same stack; each field panel's properties in a two-column grid; bottom bar sticky with three equal buttons (icons with labels) | full-screen modal | the existing list/card patterns (`DataTable`) |

No editor control needs horizontal scrolling: each field is a vertical panel rather than a wide table. Global navigation is not redesigned.

---

## 18. File-level impact assessment [Proposed]

### 18.1 Backend: P4a (separate authorisation; section 5.2)
| File | Change |
|---|---|
| `backend/app/modules/tag_print/labels.py` | M: MRP from `sale_price`, `_rupees`, reasons, `item_values` |
| `backend/app/modules/tag_print/catalog.py` | M: MRP `has_source`, warning removed |
| `backend/app/modules/tag_print/printing.py` | M: `preview_values` |
| `backend/app/modules/tag_print/router.py` | M: `GET /preview` |
| `backend/tests/test_tag_print_config.py` | M |
| `backend/tests/test_tag_print_requests.py` | M |
| `docs/BUSINESS_RULES.md`, `docs/ARCHITECTURE.md` | M |

No migration, no model change, no permission change.

### 18.2 Frontend: P5
New, in `frontend/src/features/tagPrint/`:

| File | Purpose |
|---|---|
| `api.ts` | types and react-query hooks for every endpoint in section 16 |
| `configEditor.ts` | pure: dirty check, Restore Defaults (template only), client validation mirror, client warnings, mapping `field_errors` paths to fields |
| `labelGeometry.ts` | pure: flags, boxes, page size, offsets, fit |
| `printOperations.ts` | pure: op store and state machine, retry policy, failure classification, dialog guard |
| `TagLabel.tsx` | the renderer (only `QRCode` import) |
| `FieldEditor.tsx` | one field's property controls |
| `TagPrintConfigPage.tsx` | Settings page (lazy route) |
| `PrintRunner.tsx` | lazy overlay: layout, candidates, reason, request, print host, result |
| `PrintTagsPrompt.tsx` | post-tagging prompt (no QR) |
| `TagPrintProvider.tsx` | `useTagPrint()` hook; lazy-loads the runner; hosts `PendingPrintNotice` |
| `TagPrintHistoryPage.tsx` | history (lazy route) |

Modified:

| File | Change |
|---|---|
| `frontend/src/App.tsx` | two lazy routes |
| `frontend/src/components/navigation/navConfig.tsx` | two menu entries |
| `frontend/src/components/AppLayout.tsx` | wrap the outlet in `TagPrintProvider` (pending-print banner) |
| `frontend/src/features/inventory/InventoryListPage.tsx` | one Action-menu item |
| `frontend/src/features/inventory/ReceiptTaggingPage.tsx` | prompt after `done` outcomes |
| `frontend/src/features/inventory/InventoryFormPage.tsx` | prompt after Non-Tag create |
| (Q12) `frontend/src/features/inventory/AssetDetailPage.tsx` | Print Tag button |
| `frontend/package.json` | **only** the `scripts.test` file list (Q11); no dependency, version or lockfile change |
| `docs/ARCHITECTURE.md`, `docs/BUSINESS_RULES.md` | frontend rows |

New tests (`frontend/tests/`):
- `tagPrintOperations.test.ts`
- `tagLabelGeometry.test.ts`
- `tagConfigEditor.test.ts`
- `tagLabel.test.tsx`
- `tagPrintPrompt.test.ts`

Not touched: Bill Print (`BillPrintSettingsPage`, `InvoiceDocument`, `SalePrintPage`, `print_settings`), sales, purchases, tagging and Non-Tag Entry business rules, `tagOperations.ts`, the lockfile.

---

## 19. Test plan

### 19.1 Backend (P4a)
**MRP mapping:**
- `sale_price` 10.00 → `₹10.00`; 1234567.50 → `₹12,34,567.50`; 0.01 → `₹0.01`;
- two items with different Sale Rates print their own values in one batch;
- `0.00` → suppressed `priced_at_sale` (per Q1);
- `NULL` → suppressed `not_set`;
- a Piece-line piece's Sale Piece Price → MRP (per Q2);
- **never another price**: an item with distinct, non-zero `purchase_rate`, `mc`, `net_mc`, `purchase_value`, `pcs_rate`, `total_amount`, `sale_mc`, `net_sale_mc`, `stone_cost` and a NULL or 0 Sale Rate → MRP suppressed, and none of those numbers appears anywhere in `values`;
- no multiplication: an item with Pcs 3 and gross 12.345 g prints exactly its Sale Rate;
- the AST guard allows `sale_price` only.

**Test label:** MRP suppressed `test_label` even when every item has a Sale Rate.

**History snapshot:** print at Sale Rate 10 → edit the Sale Rate to 25 (asset edit) → `/log` and `/requests/{id}` still show `₹10.00`; a new reprint shows `₹25.00`; pre-P4a rows keep `no_source`.

**Preview endpoint:**
- permissions (401 / 403 / manage);
- by id and by Tag Number (historical and 8-digit);
- ineligible items flagged;
- **parity**: for the same item and saved configuration, the preview's enabled values equal the `values` of a real print request.

**Configuration:**
- MRP `has_source`; no `mrp_no_source` warning;
- P3 versions untouched;
- Restore Defaults and the default template unchanged (MRP still on by default).

**Regression:** the full backend suite; P3/P4 tests; Bill Print tests.

### 19.2 Frontend: pure modules (node --test)

**`configEditor`:**
- load saved; dirty / not dirty;
- Discard restores saved;
- Restore Defaults replaces only `template` and keeps `shop` and `physical`;
- client validation (C-2, ranges, one decimal, inside flag, caption 20, Shop Code 12);
- client warnings identical in wording to the server's (shared fixtures);
- `field_errors` mapping;
- no MRP-no-source warning.

**`printOperations`:**
- a key is created only by `beginPrint`; persisted before send; not sent when storage fails;
- retries reuse the key and body (max 3), and refusals are not retried;
- a 403 on a retry is not definitive; `missing_permissions` → resolved, no dialog;
- **the dialog guard calls a mocked `print` exactly once** for 201, for a duplicate 201/200, for a replay after `dialog_opened`, and for a StrictMode-style double invocation;
- a replay after a lost first response opens once;
- reload in `sending` → Resume with the same key;
- reload in `dialog_opened` → no dialog, Print again offered;
- Print again → new key;
- ops are scoped per user;
- pruning.

**`labelGeometry`:** flags from width/split; offsets; box mm; split outside width refused; rotation dimensions; fit and shrink down to 4 pt.

**`tagPrintPrompt`:**
- ids and count exactly `created[]` (fresh, replayed, recovered);
- Non-Tag → one id;
- never includes other ids;
- Not Now sends nothing.

### 19.3 Frontend: renderer (`renderToStaticMarkup`)
- default template: the eight default-on fields;
- optional fields;
- disabled fields absent;
- a field missing from `values` renders no caption and no box;
- MRP renders exactly the backend string;
- **the renderer never reads a price**: it renders only `values`, so a label whose `values` lacks `mrp` shows no MRP whatever the item has;
- Gross/Net Weight strings as given;
- QR `value` equals `values.qr_code` for `10000008`, a pre-P1 `PRE-925-000123` and a hand-typed legacy tag;
- the test label shows a `TEST ONLY` band on each flag with **every optional text field and Tag No. off**;
- no band on inventory labels;
- Shop Code kept on the test label.

### 19.4 Browser verification (built-in preview browser against the scratch database; `window.print` stubbed through the console to count calls)

**Settings:**
- edit, save, discard;
- Restore Defaults with confirmation;
- a stale save from a second tab → 409 dialog;
- 422 at fields;
- warnings;
- a user without manage cannot open the page;
- test label disabled while unsaved and without `tag_print:print`.

**Tagging:**
- a weight line, a Piece line and a Non-Tag Entry each prompt with the exact X;
- Print Tags sends exactly those ids (network panel);
- Not Now sends nothing;
- a failed print (stub 503) → retry with the same key, and nothing re-tagged (counts unchanged).

**Inventory menu:**
- first print and reprint wording;
- sold, voided and reversed items disabled with the server reason;
- missing permissions;
- MRP of the selected item.

**Dialog:**
- one print call per accepted request;
- a forced replay → no second call;
- reload during sending → Resume → one call;
- Print again → new key, server `reprint`;
- a batch of three labels on three pages;
- cancelling the dialog → Print again offered;
- the app chrome is absent from print preview.

**History:**
- permissions; filters; pagination;
- snapshot after a Sale Rate edit and after a sale.

**Build:**
- `npm run build` (typecheck + build) and `npm test`;
- the QR engine is **not** in the main chunk (checked in `dist`).

### 19.5 Regression
- Bill Print settings and invoice print;
- Receipt Tagging and Non-Tag Entry (prompt aside, unchanged);
- inventory actions View / Edit / Void;
- sales;
- the full backend suite.

---

## 20. Backend integration gaps

| # | Gap | Severity | Proposal |
|---|---|---|---|
| G1 | MRP has no source in P4 | **blocking for MRP** | P4a (section 5) |
| G2 | No read-only label-values preview | **blocking for real-item preview** | P4a `GET /preview` |
| G3 | Tagging and Non-Tag responses lack ids | none: ids present | none |
| G4 | No user list readable with `tag_print_log:read` | minor | click-to-filter by user; no change |
| G5 | `/log` Tag Number filter is exact only | minor | accepted (exact = Find the Asset's rule) |
| G6 | No "calibration validated" property | minor | static notice until P6 |
| G7 | Non-Tag Entry create is not idempotent (existing) | existing behaviour | untouched (out of scope) |

---

## 21. Risks, assumptions and questions

### Questions (owner decisions before implementation)

| # | Question | Recommendation |
|---|---|---|
| **Q1** | `sale_price = 0.00` means "priced at sale" (calculated at billing from the day's silver rate). Print it as MRP or suppress it? | **Suppress** (`priced_at_sale`): ₹0.00 is not a price. |
| **Q2** | Piece-line pieces keep their price in the same column, called "Sale Piece Price". Use it as MRP? | **Yes**: it is the piece's fixed sale value. |
| **Q3** | Sale Rate is the **pre-GST** sale value (GST is added on the bill); in India "MRP" normally means the maximum retail price **inclusive of all taxes** (Legal Metrology). Confirm printing it under the caption "MRP", or change the default caption (captions are configurable) or the business rule. | Owner/compliance decision; the code is unaffected either way. |
| **Q4** | Format `₹10.00` (printed-invoice convention, two decimals, Indian grouping) or `₹10`? | `₹10.00`. |
| **Q5** | Print architecture: an in-place lazy **print overlay** usable from tagging, inventory, settings and history (no navigation, tagging page state kept), or Design v5's dedicated print page route? | **Overlay**: same rules F-1..F-8, QR still only in lazy chunks; refines Design v5 §6.1/§8.1 wording (needs approval). |
| **Q6** | Physical geometry before P0 confirms it: the provisional interpretation of §13.3, or block real printing until P0? | Provisional interpretation, clearly labelled; P6 validates. |
| **Q7** | Prompt also after a tagging result that was **replayed or recovered** (items tagged by that same operation, confirmed later)? | **Yes**, same exact `created[]` ids; the server classifies any already-printed item as a reprint. |
| **Q8** | When tag printing is not configured: skip the prompt with an info message, or show it with Print disabled? | Skip, with the info message. |
| **Q9** | Menu location of the history: Products → Tag Print History, or Settings? | Products (next to Inventory). |
| **Q10** | Unsaved-changes guard: `BrowserRouter` cannot block in-app navigation. Accept `beforeunload` only, or add a small guard consulted by the app's own menu components (browser Back still unguarded)? | `beforeunload` plus the menu guard. |
| **Q11** | New frontend test files need the explicit list in `package.json` `scripts.test` extended (no dependency/lockfile change). Authorise that single-line change? | Yes; otherwise the tests cannot run under `npm test`. |
| **Q12** | Also a Print Tag button on the Asset Detail page? | Optional; small. |
| **Q13** | `GET /preview` permission: `tag_print_settings:manage` only? (It shows an item's label values, including the Sale Rate, to configuration managers who may lack `inventory:read`.) | Manage only; Sale Rate is not cost-restricted today. |
| **Q14** | The sample (no real item) preview: show a sample MRP value badged "Sample", or leave MRP out of the sample? | Show a clearly badged sample value so the layout is visible. |
| **Q15** | Allow real-item preview of sold, voided or reversed items (read-only, with a status badge)? | Yes; printing is still refused by the server. |

### Risks and assumptions
- **Browser print fidelity:** page size, margins and scaling depend on the browser and the TVS driver's media settings (P0-5, P0-7). P5 renders to the saved millimetres; P6 validates.
- **`window.print()` timing:** it is synchronous and blocks script execution while the dialog is open. The state is written before the call, so a crash or reload during the dialog cannot reopen it.
- **antd `QRCode` in SSR tests:** assumed renderable with `type="svg"`; if not, the payload is asserted through a pure `qrPayload()` helper.
- **Quiet zone:** antd 5.22's `QRCode` margin handling is verified at implementation; padding is added inside the box if needed.
- **`flushSync`** (react-dom) is used deliberately in the response handler; this is supported React API, not a new dependency.
- **StrictMode** double effects in development are covered by F-4 (no dialog from effects).
- **Sale Rate edits:** MRP reflects the Sale Rate at request time; a reprint after an edit prints the new value (expected).
- **Design v5 is not edited:** the MRP supersession (D1) is recorded in `BUSINESS_RULES.md` by P4a.
- **No new packages:** antd `QRCode`, `flushSync` and existing helpers only.

---

## 22. P0 / P2 / P6 dependencies and boundaries

| Phase | What P5 needs from it | What P5 does without it |
|---|---|---|
| **P0** (shop measurements) | label width/height, flag split and its geometry, gap, unprintable zones, printer connection, driver, browser, scanner | configuration UI, schematic preview, renderer, the whole request/dialog flow and history all work; real printing stays blocked by the server until measurements are saved; geometry interpretation provisional (Q6); default coordinates remain the provisional P3 draft |
| **P2** (Size) | nothing | Size is not in the catalogue and is not shown |
| **P6** (calibration/acceptance) | offsets, minimum QR size (C-6), whole-dot QR modules, scanning acceptance, sign-off | the "calibration not validated" notice stays; P5 claims no physical accuracy; no wording claims a label was printed |

Out of P5: P2, P6, any new Sale Rate/MRP field or entry workflow, Tag Number generation, tagging/Non-Tag/purchase/sales pricing rules, Bill Print changes, new dependencies, lockfile changes, unrelated refactoring.

---

## Proposed order once approved
1. **P4a** backend amendment (section 5), its own commit after review.
2. P5 pure modules and their tests (`configEditor`, `labelGeometry`, `printOperations`, renderer).
3. Settings page and preview.
4. Print runner, prompt, inventory action and pending-print notice.
5. History page.
6. Browser verification, build/bundle check, full regression, report. Each step stops for review if you prefer smaller commits.
