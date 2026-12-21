# Tag Printing: final consolidated design (v5)

Status: **design approved; every design decision is closed.** Implementation has not started: each phase (P3 onwards) needs separate authorisation, and P0 needs physical information from the shop (section 12). No code, migrations, tests, database files, packages, commits or branch changes are part of this document.
Branch state at the time of writing: `feature/tag_printing_submodule`, three P1 commits (`13eb33c`, `70fa16a`, `1cb3b04`), working tree clean.

Changes from v4:
- D6a, D8a and D10 closed;
- Net Wt. rule (section 3.1);
- frontend print-dialog protection (section 6.3);
- QR rendering limited to the print and preview screens (section 8.1);
- final decision register (section 12.1);
- the full P0 physical-information list (section 12.2).

---

## 1. Decisions recorded

| # | Decision (approved) | Effect on the design |
|---|---|---|
| D1 | No MRP field in V1. No change to the product/inventory data model. MRP stays **on** in the default template; with no genuine value the whole field (caption included) is suppressed. Never substitute `sale_price`, Purchase Rate, Purchase MC or Purchase Value. | MRP is in the catalogue with **no data source**; the label-data builder never emits an MRP value in V1. |
| D2 | Product = Category name; Subproduct = Subcategory name; Item Name is a separate optional field. | Mapping verified (section 3). |
| D3 | QR Code and Tag No. must not both be disabled; Save is rejected with a clear message. Nothing else is mandatory. | Rule C-2. |
| D4 | Restore Defaults resets the visual template only. It preserves the Shop Code text, the measured label dimensions and the printer calibration offsets. It changes the editor only. | The configuration has three parts (`template`, `shop`, `physical`); Restore replaces `template` only. |
| D5 | Shop Code on by default, blank value; blank = suppressed; configuration warning. | W-1. |
| D6 | A stored weight of 0.000 means "no weight recorded" and suppresses the field, caption included; this is decided by the stored value, never by the pricing type. | Verified for Gross Wt. in every flow (section 3.1). |
| D6a | Net Wt.: if Gross Wt. is 0.000, Net Wt. is suppressed completely. If Gross Wt. is greater than 0, the stored Net Wt. is printed, even `0.000 g`. Three decimals. Never inferred from the pricing type. | Section 3. |
| D7 | Only in-stock items can be printed or reprinted. Sold, voided and deleted items are rejected by the backend. A reprint reuses the original Tag Number. Printing never creates inventory or changes stock. History stays accessible after a sale or void. | Section 6.4, rule P-4. |
| D8 | One small, MIT-licensed QR library, only after its details are reviewed. The payload is exactly the existing Tag Number. Readability is validated on the TVS LP 46 NEO. | See D8a. |
| D8a | Use the existing Ant Design `QRCode` component. Install no other QR package; do not modify `package.json` or the lockfile. The payload is exactly the existing Tag Number. QR rendering is limited to the print and preview screens where practical. | Section 8.1. |
| D9 | Captions `Pcs`, `MRP`, `G.Wt`. Weights to three decimals in grams. A missing or zero weight suppresses the whole field. | Section 3. |
| D10 | Optional-field captions: Net Wt. `N.Wt`, Purity `Purity`, HUID `HUID`, Item Name none, Section none. Those fields stay optional and off by default. Captions are configurable and saved in the template. | Sections 3 and 4. |
| R1-R5 | Print requests (not physical output) are logged; immutable configuration versions; server-side version validation; verified field sources; P2 (Size) unapproved. | Sections 5-7. |
| R6 | A network retry never duplicates records; each intentional print or reprint uses a new request key and is audited on its own. | Section 6.2. |
| R7 | Backend idempotency is complemented by frontend print-dialog protection: retries reuse the key; one key never opens the browser print dialog more than once automatically; a deliberate additional print or reprint gets a new key and a separate audit record. | Section 6.3. |

---

## 2. Scope and independence

- **One default template**, defined in code (`DEFAULT_TEMPLATE`). It is what Restore Defaults brings back.
- **One saved configuration** (no named templates). Each save creates a new immutable version.
- **Independent of Bill Print Configuration:**
  - its own module (`app/modules/tag_print/`), tables, API prefix, Settings page and permissions;
  - the `print_settings` table and module, `BillPrintSettingsPage.tsx` and `print_settings:manage` are not touched.
- **No change to the product/inventory model**, and no product row is ever written by printing.

---

## 3. Field catalogue and verified data mapping

Verified on the P1 branch against:
- `inventory/models.py`;
- `inventory/tagging.py` (weight and piece paths);
- `inventory/service.py` (Non-Tag Entry);
- `inventory/editing.py` (asset edits);
- the category, subcategory, purity and section models.

**General rule:** a field whose value is missing is not printed at all: no caption, no value, no empty box. "Missing" is decided by the stored value only.

| Field | Default | Caption | Source (verified) | Missing when |
|---|---|---|---|---|
| QR Code | **On** | none | `products.tag_number`, exactly as stored | never |
| Shop Code | **On** | none | `shop.shop_code` in the saved configuration; initial value blank | blank |
| Product | **On** | none | `product_categories.name` via `products.category_id` (nullable) | no category |
| Pcs | **On** | `Pcs` | `products.pcs` (Integer, NOT NULL, default 1), printed as stored | null or not greater than 0 (defensive; validation keeps it at least 1) |
| Tag No. | **On** | none | `products.tag_number` | never |
| Subproduct | **On** | none | `product_subcategories.name` via `products.subcategory_id` (nullable) | no subcategory |
| MRP | **On** | `MRP` | **none in V1** | always, in V1 |
| Gross Wt. | **On** | `G.Wt` | `products.gross_wt`, shown as `12.345 g` | stored value is 0.000 |
| Net Wt. | Off | `N.Wt` | `products.net_wt`, shown as `12.345 g` | **Gross Wt. is 0.000** (D6a). With Gross Wt. greater than 0, the stored Net Wt. is printed, even `0.000 g`. |
| Purity | Off | `Purity` | `purities.label` via `products.purity_id` (nullable) | no purity |
| Item Name | Off | none | `products.name` | blank |
| Section | Off | none | `product_sections.name` via `products.section_id` (nullable) | no section |
| HUID | Off | `HUID` | `products.huid` | blank |
| *Size* | *future* | | *not in V1; P2 is unapproved* | |

**Pcs:**
- Receipt tagging writes 1 for each piece it creates.
- Non-Tag Entry accepts a Pcs value (default 1).
- On tagged items, an edit cannot change Pcs (it comes from the purchase).
- Nothing changes `pcs` after creation.
- The label prints the stored value; nothing is hardcoded.

**Never in the catalogue, for anyone, Admin included:** `sale_price`, `purchase_rate`, `purchase_value`, `mc`, `net_mc`, `pcs_rate`, `sale_mc`, `net_sale_mc`, `stone_cost`, `total_amount`, dealer data.

### 3.1 D6 verification: what a stored 0.000 means

| Creation or edit flow | `gross_wt` stored | `net_wt` stored | Rule that guarantees it |
|---|---|---|---|
| Receipt tagging, weight line | greater than 0 | = gross (Less Wt. is always 0 at tagging) | piece schema `gross_wt: Field(gt=0)` |
| Receipt tagging, piece line | **0.000** | **0.000** | the piece path writes zero for all weights |
| Non-Tag Entry | greater than 0 | gross minus Less Wt.: **can be exactly 0.000** when Less Wt. = Gross Wt. | `non_tag_errors`: Gross Wt. must be greater than 0; Less Wt. may be 0 to Gross Wt. inclusive |
| Edit, weight-tagged item | greater than 0 (re-checked) | = gross (Less Wt. is locked, so it stays 0) | `editing.py`: Gross Wt. required and greater than 0 |
| Edit, piece-tagged item | stays 0.000 (Gross Wt. is locked) | stays 0.000 | `editing.py` `_NO_WEIGHT` lock |
| Edit, Non-Tag item | greater than 0 | can be exactly 0.000 (same rule as creation) | same `non_tag_errors` rule |

**Result:**
- **Gross Wt.:** the convention holds in every flow. 0.000 occurs only where no weight was recorded (piece-tagged items), and every weighed item has a Gross Wt. greater than 0. Approved rule D6 applies as written.
- **Net Wt.:** 0.000 has two meanings. It is "no weight recorded" on piece-tagged items, but it is a genuinely calculated value on a Non-Tag item whose Less Wt. equals its Gross Wt. **D6a (closed):**
  - Net Wt. is suppressed only when no weight is recorded at all, that is when Gross Wt. is 0.000;
  - otherwise the stored Net Wt. is printed, even `0.000 g`;
  - the rule tests stored values only, never `transaction_type` or the pricing type;
  - P4 tests cover all three cases: piece-tagged item (both weights suppressed), weighed item, and Non-Tag item with Less Wt. = Gross Wt. (Net Wt. prints `0.000 g`).
- **Records from older software versions:** they follow the same value-based rule. A row with a stored zero weight is suppressed, which is the safe outcome. The protected business database was not inspected for this.

---

## 4. Configuration structure

One JSON document with three parts. Positions and sizes are percentages of the flag area (0-100, one decimal place), so the default template fits whatever label size is measured.

```jsonc
{
  "schema": 1,
  "template": {                        // reset by Restore Defaults
    "fields": {
      "qr_code":    { "enabled": true,  "flag": "left",  "x": 5,  "y": 8, "w": 40, "h": 40, "rotation": 0,
                      "error_level": "M" },
      "shop_code":  { "enabled": true,  "flag": "left",  "x": 50, "y": 8, "w": 45, "h": 12, "caption": "",
                      "font": "sans", "size_pt": 6, "bold": true, "italic": false, "align": "left", "rotation": 0 },
      "product":    { "enabled": true,  "flag": "left",  ... },
      "pcs":        { "enabled": true,  "flag": "left",  "caption": "Pcs",  ... },
      "tag_number": { "enabled": true,  "flag": "right", "size_pt": 9, "bold": true, ... },
      "subproduct": { "enabled": true,  "flag": "right", ... },
      "mrp":        { "enabled": true,  "flag": "right", "caption": "MRP",  ... },
      "gross_wt":   { "enabled": true,  "flag": "right", "caption": "G.Wt", ... },
      "net_wt": { "enabled": false, "caption": "N.Wt", ... }, "purity": { "enabled": false, ... },
      "item_name": { "enabled": false, ... }, "section": { "enabled": false, ... },
      "huid": { "enabled": false, ... }
    }
  },
  "shop":     { "shop_code": "" },     // preserved by Restore Defaults
  "physical": {                        // preserved by Restore Defaults
    "label_width_mm": null, "label_height_mm": null, "flag_split_mm": null,
    "gap_mm": null, "offset_x_mm": 0.0, "offset_y_mm": 0.0
  }
}
```

The final default coordinates and font sizes are drafted against the measured label (P0) and shown for approval before they become `DEFAULT_TEMPLATE`. The eight default-on fields, the captions above (D9, D10) and the two-flag arrangement are fixed now. Every caption is part of the saved template, so it can be edited, and Restore Defaults brings back the approved caption.

---

## 5. Database structure

All new tables. No change to `products`, `print_settings`, `audit_logs` or any existing table.

### 5.1 `tag_print_config_versions` (append-only snapshots)

| Column | Type | Rules |
|---|---|---|
| `id` | Integer PK | |
| `version` | Integer, NOT NULL, **UNIQUE** | CHECK `version >= 1`; consecutive from 1 |
| `config` | JSON, NOT NULL | the full validated document (template + shop + physical) |
| `config_sha256` | String(64), NOT NULL | hash of the canonical JSON |
| `schema` | Integer, NOT NULL | configuration schema version (1) |
| `saved_by_user_id` | FK `users.id`, NOT NULL | |
| `saved_at` | DateTime(tz), NOT NULL, server default now | |
| `base_version` | Integer, NULL | the version the editor started from (0 for the first save) |

- **Current configuration** = the highest `version`. Version 0 means "never saved": the editor shows the defaults and printing is blocked.
- **Immutability:** no update or delete in code; triggers reject `UPDATE` and `DELETE` (SQLite `RAISE(ABORT)`; a PostgreSQL trigger function).
- **Concurrent saves:** two saves from the same base both try `base + 1`. The unique constraint lets one win, and the other gets 409.
- **Audit:** each save also writes an `audit_logs` entry (`tag_print_config.save`, before/after) in the same transaction.

### 5.2 `tag_print_requests` (one row per intentional print, reprint or test action)

| Column | Type | Rules |
|---|---|---|
| `id` | Integer PK | |
| `request_key` | String(36), NOT NULL, **UNIQUE** | the retry key (section 6.2) |
| `request_hash` | String(64), NOT NULL | SHA-256 of the canonical request body, to tell a retry from a misuse of the key |
| `kind` | String(10), NOT NULL | CHECK in (`labels`, `test`) |
| `config_version` | Integer, NOT NULL, FK `tag_print_config_versions.version` | the exact saved version returned and rendered |
| `user_id` | FK `users.id`, NOT NULL | |
| `requested_at` | DateTime(tz), NOT NULL, server default now | server clock |
| `reason` | String(200), NULL | optional |
| `label_count` | Integer, NOT NULL | CHECK `>= 1` |
| `response` | JSON, NOT NULL | the response returned, replayed verbatim on a retry (the same pattern as the existing tagging `TagRequestRecord`) |

### 5.3 `tag_print_log` (one row per label requested)

| Column | Type | Rules |
|---|---|---|
| `id` | Integer PK | |
| `request_id` | FK `tag_print_requests.id`, NOT NULL, indexed | user, time, version and reason come from the request |
| `product_id` | FK `products.id`, NOT NULL, indexed | the product row is never deleted (soft delete only), so the link always resolves |
| `tag_number` | String(60), NOT NULL, indexed | snapshot at request time |
| `action` | String(10), NOT NULL | CHECK in (`print`, `reprint`); decided by the server |
| `printed_values` | JSON, NOT NULL | the exact field values sent for this label |

Both tables are append-only (same triggers). Nothing deletes print history. Everywhere the wording is **"print requested"**: no record claims physical output.

### 5.4 Permissions (in `rbac/permissions.py`, new group "Tag Printing")

| Code | Grants |
|---|---|
| `tag_print_settings:manage` | Settings → Tag Print Configuration: view, edit, save, version history, test label |
| `tag_print:print` | Request the first print of a piece's tag |
| `tag_print:reprint` | Request a reprint |
| `tag_print_log:read` | View the print and reprint history |

Admin (`*`) holds all four. Bill Print's `print_settings:manage` grants nothing here, and these codes grant nothing in Bill Print.

---

## 6. Print and reprint flow

### 6.1 Steps

1. **Open the print page** from a tagging result, Find the Asset or the inventory list. The page loads `GET /api/tag-print/layout`, which returns the current saved version only. Printing is disabled if nothing has been saved yet or the label size has never been saved.
2. **Choose labels.** `GET /candidates` shows each piece as printable or not, and as a print or a reprint. An optional reason box appears when any label is a reprint.
3. **Request.** The page creates a **new request key** for this click and sends `POST /requests` with `request_key`, `config_version`, `product_ids` and `reason`.
4. **Server, in one transaction, in this order:**
   1. Look up the request key. If it already exists, handle it as section 6.2 says and stop.
   2. Check `config_version` is the current saved version; otherwise 409 `config_version_stale`.
   3. Check every product is in stock (D7, section 6.4); otherwise 422 listing each refused Tag Number with its reason.
   4. Check the permission for each label: print or reprint.
   5. Classify each label as `reprint` if any earlier log row exists for that product, otherwise `print`.
   6. Build each label's values from the product's **existing** Tag Number and fields (section 3).
   7. Insert the request and log rows, and commit.
   8. Return the saved layout of that version plus the label values.
5. **Render and print.** The page renders only what the server returned and opens the browser print dialog. Nothing is recorded afterwards, because the log records requests.
6. **Printing again** after the dialog was cancelled, a jam or a misprint is a new intentional action. The page never re-opens the dialog from an earlier response; **Print again** creates a new request with a new key, recorded as a reprint (rules in section 6.3).

### 6.2 Request key (retry and idempotency)

| Situation | Key | Server result | Records |
|---|---|---|---|
| First send of an intentional action (each click of Print, Reprint, Print again or Print test label) | **new** key (UUID v4), created by the page for that click | validated and processed: 201 | one request row plus one log row per label |
| **Network retry** of that send (timeout, lost response, reconnect), automatic or by the page | **same** key, same body | the stored response, unchanged, marked `"replayed": true`: 200 | **none** |
| Retry that arrives after a newer configuration was saved | same key | the **original** response with its original version (the key check comes before the version check) | none |
| Two copies of the same send at the same moment | same key | the unique constraint lets one insert win; the other rolls back and returns the winner's stored response | one set only |
| Same key with a different body, or from a different user | same key | 409 `request_key_reused` | none |
| The first send was refused (403, 409 stale or not configured, 422) | key not consumed: refused requests store nothing | a retry with the same key is evaluated again from scratch | none until accepted |
| An **intentional** additional print or reprint of the same tags | **new** key | processed as a new request | a new request row and new log rows (`reprint`), separately auditable |

Rules:
- The server **never** merges or de-duplicates by content. Two deliberate prints of the same tag are two records.
- Only the key decides whether a request is a retry.
- The page side of these rules (one dialog per key, new key per deliberate action) is in section 6.3.
- Keys are kept forever (append-only rows), so a key can never be reused for a different action.

### 6.3 Frontend print-dialog protection (R7)

The backend key stops duplicate **records**; the page must also stop duplicate **dialogs**. The print page keeps one state record per request key:

`created → sending → response received → dialog opened` (or `failed`).

| Rule | Behaviour |
|---|---|
| F-1 One key per deliberate action | A key is created only by a user's click on Print, Reprint, Print again or Print test label, never by a re-render, an effect, a refresh of data or a retry. |
| F-2 Retries reuse the key | Automatic retries (timeout, network error, 5xx) resend the identical body with the same key, at most 3 times with backoff. Rejections (403, 409, 422) are not retried automatically; they are shown to the user. |
| F-3 At most one automatic dialog per key | `window.print()` is called only from the handler of the **first** successful response (201, or 200 replay) for that key, and only if that key's state is not already "dialog opened". The state is set to "dialog opened" **before** calling `window.print()`. A later duplicate or replayed response for the same key renders nothing new and opens no dialog. |
| F-4 No dialog from rendering | The dialog is never opened from a React render or effect, so re-renders (including React StrictMode double effects) cannot open it twice. |
| F-5 Reload safety | The key and its state are kept in `sessionStorage` until the dialog has opened. If the page reloads while a request is in flight, it offers **Resume this print**, which resends the same key (the server replays it) and opens the dialog once. If the saved state is already "dialog opened", it never re-opens the dialog by itself; the user must choose Print again. |
| F-6 Deliberate repeats get a new key | **Print again** (after a cancelled dialog, jam or misprint) and any later Reprint create a **new** key. The server records a separate request and `reprint` log rows, so each deliberate print is audited on its own. |
| F-7 One action at a time | The action buttons are disabled while a key is in sending state or its dialog is open, so a double click cannot create two keys. |
| F-8 No audit from the dialog | `beforeprint`/`afterprint` events and the dialog result are never used for auditing, because they cannot confirm physical output. |

P5 tests (with a mocked `window.print` and API):
- a retried request reuses the key;
- duplicate and replayed responses call `window.print` exactly once;
- a re-render or StrictMode does not call it again;
- a reload in flight resumes with the same key;
- Print again sends a new key.

### 6.4 Eligibility (D7)

- **Printable:** `products.status = 'in_stock'` **and** `products.is_deleted = false`. This is the same "in stock" test that asset edits already use.
- **Refused by the backend**, whatever the frontend shows:

| Item state | Message |
|---|---|
| sold | "Tag Number X has been sold." |
| voided | "Tag Number X was voided." |
| deleted | "Tag Number X has been deleted." |
| `reversed` (its purchase was cancelled) | "Tag Number X is not in stock: its purchase was cancelled." |

  The whole request is refused and nothing is recorded.
- **Reprint uses the original Tag Number:** the label value is read from `products.tag_number`. The print module has no code that creates, changes or allocates Tag Numbers, and it does not import `numbering.allocate`.
- **Printing never touches inventory:** the print endpoints write only to `tag_print_requests` and `tag_print_log`. Tests will assert that product rows (all columns), stock totals and the Tag Number counter are byte-identical before and after print, reprint, replay and refused requests.
- **History survives sale and void:** the log query never filters by product status, and the log keeps its own Tag Number snapshot. A piece sold or voided later still shows its full print history.
- **Race with a sale:** the print transaction checks stock status but does not lock the product. If a sale commits a moment later, the request stays recorded against a piece that was in stock when it was checked. This is harmless, because the request changed nothing.

---

## 7. Validation rules

### Configuration save (server-side; the editor mirrors them)

| # | Rule | Response |
|---|---|---|
| C-1 | `base_version` = current version | 409 `config_version_conflict`: "Someone saved the Tag Print Configuration after you opened it. Reload to see their changes." |
| C-2 | `qr_code` and `tag_number` not both disabled (D3) | 422: "QR Code and Tag No. cannot both be switched off: a tag must carry at least one way to identify the piece." |
| C-3 | Catalogue keys only; each field once; no extra properties | 422 |
| C-4 | `x`, `y`, `w`, `h` within 0-100, box inside its flag, `w` and `h` greater than 0 | 422 per field |
| C-5 | `size_pt` 4-24; fonts from a fixed list; `align` in left/center/right; `rotation` in 0/90/180/270; caption at most 20 characters; `error_level` in L/M/Q/H | 422 per field |
| C-6 | QR box at least the minimum printable size; the value is fixed by the TVS LP 46 NEO test in P6 | 422 |
| C-7 | `shop_code` at most 12 printable characters; blank allowed | 422 |
| C-8 | Physical dimensions null (not measured) or within the printer's limits; offsets within ±5 mm | 422 |
| C-9 | No other field is mandatory | |

### Warnings (never block saving)

| # | Message |
|---|---|
| W-1 | "Shop Code is switched on but has not been set, so it will not print." |
| W-2 | "MRP has no data source yet, so it will not print." |
| W-3 | "QR Code is off: scanners will not be able to read these tags." / "Tag No. is off: staff will have to rely on the QR Code." |
| W-4 | Overlapping field boxes. |
| W-5 | "Label size has not been measured and saved: printing is disabled until it is." |

### Print request

| # | Rule | Response |
|---|---|---|
| P-0 | Request key known: replay or misuse, per section 6.2 | 200 replay / 409 `request_key_reused` |
| P-1 | `config_version` = current saved version | 409 `config_version_stale` |
| P-2 | Permission per label (print or reprint) | 403 naming the refused labels; nothing recorded |
| P-3 | A saved version exists and its label size is set | 409 `tag_print_not_configured` |
| P-4 | Every product exists and is in stock (D7) | 422 listing refused Tag Numbers and reasons; nothing recorded |
| P-5 | 1-200 labels per request, no duplicates | 422 |
| P-6 | `reason` at most 200 characters, optional | 422 |

---

## 8. Rendering and QR

### 8.1 QR component (D8)

No new package is needed. Ant Design, already a frontend dependency, includes a QR component.

| Item | Finding (read from the installed files and the npm registry; nothing installed) |
|---|---|
| Component | `QRCode` from `antd` (installed **5.22.5**, pinned in `package.json`), rendered with `type="svg"` for sharp printing. **D8a closed:** no other QR package; `package.json` and the lockfile are not modified. |
| QR engine | **`@rc-component/qrcode` 1.0.1**: already in `package-lock.json` as an antd dependency (antd requires `~1.0.0`) |
| Licence | **MIT** (package metadata and its LICENSE file; the lockfile also records MIT). antd itself is MIT. |
| Maintenance | Maintained by the Ant Design / react-component team; the latest release is 2.0.0 (2026-06-11), with 1.1.x releases through June 2026. The installed 1.0.1 is from 2025-09-17. The version moves only when antd is upgraded, so there is no separate upgrade burden. |
| Dependency impact | **None:** no change to `package.json` or `package-lock.json`. Its own dependencies (`@babel/runtime`, `classnames`) are already installed for antd. |
| Bundle impact | Not in the bundle today, because nothing imports it. Measured by bundling the installed code in memory with the project's esbuild (minified): **about 30.6 KB minified, about 10.9 KB gzip** for antd's QRCode wrapper plus the engine; the engine alone is about 18.2 KB minified, 6.5 KB gzip. QR rendering is limited to the print and preview screens (below), so other pages are unaffected. |

**Payload:**
- The component's `value` is exactly `products.tag_number`, as returned by the server for that label: no prefix, URL, trimming or reformatting.
- Error-correction level from the configuration (default `M`).
- A test will assert that the rendered QR receives exactly the server's Tag Number, including historical formats.
- Physical readability is validated in P6.

**Where QR rendering happens (D8a):**
- `QRCode` is imported in exactly one module, the tag-label renderer.
- That module is used only by the Tag Print page and the Tag Print Configuration page (preview panel and test label), both loaded as lazy routes.
- Inventory lists, Find the Asset and tagging results only link to the print page; they render no QR code.
- P5 checks the build output: the QR code must not be in the main chunk.

### 8.2 Physical printing (TVS LP 46 NEO)

- **Printing path:** browser print through the printer's Windows driver, with the page size set from the measured label.
- **QR rendering:** each QR module is a whole number of printer dots, so edges don't blur. The quiet zone (4 modules) is kept inside the QR box.
- **Printer resolution:** the printer's specification states 203 dpi; this will be confirmed on the unit in P6.
- **Long tags:** historical Tag Numbers of up to 60 characters shrink to fit down to the minimum font size. If one still does not fit, the print page warns before printing.

---

## 9. API contracts

All under `/api/tag-print`, JSON, using the existing error envelope (`code`, `message`, `details`).

| Endpoint | Permission | Contract |
|---|---|---|
| `GET /config` | `tag_print_settings:manage` | Returns `version` (0 if never saved), `saved_at`, `saved_by`, `config`, `defaults.template`, `catalog` (each field with `has_source`) and `warnings`. |
| `PUT /config` | `tag_print_settings:manage` | Body: `{ base_version, config }`. Returns 200 with the new version, 409 `config_version_conflict`, or 422 `field_errors`. |
| `GET /config/versions`, `GET /config/versions/{v}` | manage or `tag_print_log:read` | Version list; full snapshot. |
| `GET /layout` | print or reprint | Returns `{ version, template, physical }` of the current saved version, or 409 `tag_print_not_configured`. |
| `GET /candidates?product_ids=` | print or reprint | For each piece: `tag_number`, `printable` plus reason, and `would_be` (`print` or `reprint`). For display only; the server decides again on request. |
| `POST /requests` | print and/or reprint | See below. |
| `POST /requests/test` | `tag_print_settings:manage` | Body: `{ request_key, config_version }`. Returns the layout with sample values; recorded as `kind = test`; same retry rules. |
| `GET /log?tag_number=&product_id=&user_id=&action=&from=&to=&page=` | `tag_print_log:read` | All matching rows, whatever the item's current status. A Tag Number filter matches exactly (case-insensitive, trimmed). |

**`POST /requests`**

```json
// request
{ "request_key": "6f1c...-uuid", "config_version": 3, "product_ids": [101, 102], "reason": null }

// 201 (first send) or 200 with "replayed": true (retry of the same key)
{ "request_id": 57, "replayed": false, "config_version": 3, "requested_at": "...",
  "layout": { "template": {...}, "physical": {...} },
  "labels": [ { "product_id": 101, "tag_number": "10000008", "action": "print",
                "values": { "qr_code": "10000008", "product": "BANGLES", "pcs": "1",
                            "tag_number": "10000008", "subproduct": "Nakas Bangles",
                            "gross_wt": "12.345 g" } } ] }
```

The errors are those listed under "Print request" in section 7. In the example, Shop Code is blank and MRP has no source, so both keys are absent and both fields are suppressed.

---

## 10. Settings → Tag Print Configuration page

- **Layout:** editor (field list with on/off switches and properties) beside a live preview of both flags; Shop Code and physical settings in their own section; warnings above the bottom bar.
- **Preview panel:**
  - shows editor state, with sample or real-tag values;
  - holds **Print test label**, which prints the **saved** version only and is disabled while there are unsaved changes.
- **Bottom bar: exactly three actions**, following the Bill Print pattern:

| Action | Enabled | Behaviour |
|---|---|---|
| **Save Settings** | only with unsaved changes | `PUT /config` with `base_version`. On 409 it offers a reload; on 422 it shows errors at the fields. |
| **Discard Changes** | only with unsaved changes | Puts the last **saved** configuration back in the editor. Persists nothing. |
| **Restore Defaults** | always | Asks first, then replaces only `template` in the editor. Persists nothing. |

**Restore Defaults confirmation:**

> **Restore the approved default template?**
> This resets, in the editor: which fields are shown, their positions and sizes, fonts, styling, alignment and rotation, and the default layout.
> This keeps: the Shop Code text, the measured label dimensions, and the printer calibration offsets.
> Nothing is saved until you click Save Settings. Discard Changes undoes this.
> [Restore defaults] [Cancel]

Leaving the page with unsaved changes asks first.

---

## 11. Phase-wise implementation plan

Each phase is separately authorised and ends with tests, a review report and a stop.

| Phase | Content | Depends on | Status |
|---|---|---|---|
| **P0** | Physical information from the shop (section 12.2). No code. | | **Waiting for shop input** |
| **P1** | 8-digit Tag Number with Luhn check digit | | **Done** (3 commits, not pushed) |
| **P2** | Size capture via Specifications | | **Not approved; on hold** |
| **P3** | **Configuration backend:** `tag_print` module, catalogue, `DEFAULT_TEMPLATE`, `tag_print_config_versions` plus migration and triggers, `GET`/`PUT /config`, version endpoints, rules C-1 to C-9, warnings, audit on save, permission `tag_print_settings:manage`. | P0 for final default coordinates only | needs authorisation |
| **P4** | **Label data and print/reprint backend:** mapping and suppression (section 3, D6, D6a, D9, D10), `tag_print_requests` and `tag_print_log` plus migration and triggers, `/layout`, `/candidates`, `/requests`, `/requests/test`, `/log`, rules P-0 to P-6, eligibility (D7), request keys (section 6.2), the remaining three permissions. Tests include replay, concurrent duplicate keys, key misuse, refused requests recording nothing, products, stock and counter unchanged, and history after sale and void. | P3 | needs authorisation |
| **P5** | **Frontend:** configuration page, renderer with antd `QRCode` (no new package, no `package.json` or lockfile change, lazy print and preview routes only), print and reprint entry points, request keys and print-dialog protection (F-1 to F-8), stale-version reload, print history screen. | P3, P4 | needs authorisation |
| **P6** | **Calibration and acceptance on the TVS LP 46 NEO:** offsets; minimum QR size and error level (C-6); scanning printed QR codes of new 8-digit and the longest historical Tag Numbers, where the scanned text must equal the Tag Number exactly and Find the Asset must open that piece; legacy-tag shrink-to-fit; sign-off with the shop. | P5, P0 | needs authorisation |
| *Later* | *MRP source* (business and compliance rules first); *Size* (after P2 approval). Both plug into the catalogue without a template change. | | *separate approval* |

**Standing constraints for every phase:** the protected business database and backups are never touched; work happens only in the `ERP-tag-printing` worktree and the approved scratch database; no Bill Print changes; no package installed without approval; explicit approval before each commit; nothing pushed without approval.

---

## 12. Decision register and P0 requirements

### 12.1 Final decision register

**Every design decision is closed.** Implementation still needs separate authorisation per phase.

| # | Decision | Status | Where |
|---|---|---|---|
| — | 8-digit Tag Number: 7-digit serial + Luhn check digit (P1) | Closed; **implemented** (`13eb33c`, `70fa16a`, `1cb3b04`, not pushed) | — |
| Req 1-10 | One default template; eight default-on fields; all fields optional; three bottom actions; Restore/Discard semantics; versioned printing; independence from Bill Print; MRP without substitution; minimal mandatory fields | Closed | Sections 2-10 |
| D1 | No MRP field in V1; MRP on but suppressed without a genuine value; never substituted | Closed | Section 3 |
| D2 | Product = Category name; Subproduct = Subcategory name; Item Name optional | Closed | Section 3 |
| D3 | QR Code and Tag No. cannot both be off; nothing else mandatory | Closed | C-2 |
| D4 | Restore Defaults resets the visual template only; keeps Shop Code, label dimensions and calibration; editor only | Closed | Sections 4 and 10 |
| D5 | Shop Code on, blank by default, suppressed when blank, warning shown | Closed | Section 3, W-1 |
| D6 | Stored 0.000 = no weight recorded; suppress the whole field; never inferred from pricing type (verified for Gross Wt.) | Closed | Section 3.1 |
| D6a | Net Wt.: suppressed only when Gross Wt. is 0.000; otherwise the stored value, even `0.000 g` | **Closed** | Sections 3 and 3.1 |
| D7 | In-stock items only; backend rejection of sold, voided and deleted items; reprint reuses the original Tag Number; no inventory or stock change; history kept | Closed | Section 6.4, P-4 |
| D8 | One small MIT QR library, reviewed first; payload exactly the Tag Number; validated on the TVS LP 46 NEO | Closed through D8a | Section 8 |
| D8a | Existing Ant Design `QRCode` (`@rc-component/qrcode` 1.0.1, MIT); no new package; no `package.json` or lockfile change; QR only on the print and preview screens | **Closed** | Section 8.1 |
| D9 | Captions `Pcs`, `MRP`, `G.Wt`; three decimals in grams; missing or zero weight suppresses the whole field | Closed | Section 3 |
| D10 | Captions `N.Wt`, `Purity`, `HUID`, none for Item Name and Section; all optional, off by default, configurable in the saved template | **Closed** | Sections 3 and 4 |
| R1 | Log print **requests**, not physical output; optional reprint reason | Closed | Section 5 |
| R2 | Immutable, reconstructable configuration versions referenced by every print record | Closed | Section 5.1 |
| R3 | Server-side version validation; unsaved editor changes never print | Closed | Section 6.1, P-1 |
| R4 | Field sources verified; missing values suppress the whole field | Closed | Section 3 |
| R5 | P2 (Size) unapproved; Size listed as future only | Closed | Section 11 |
| R6 | Backend request-key idempotency | Closed | Section 6.2 |
| R7 | Frontend print-dialog protection | Closed | Section 6.3 |

### 12.2 P0: physical information still needed from the shop

Nothing here needs code. P3 can be built without it, except the final default coordinates. P6 cannot start without it.

| # | Information | Why it is needed | Needed for |
|---|---|---|---|
| P0-1 | **Label dimensions** in mm: total width and height, the width of each flag, where the fold or split is, and any part of the label that cannot be printed on (the strip around the loop or tail) | Page size, flag areas, default layout | P3 defaults, P6 |
| P0-2 | **Gap between labels** (mm), and whether the roll uses gaps or black marks for label detection; labels across (1 or more) | Page height and printer media setting | P6 |
| P0-3 | **Label material and print method**: direct thermal, or thermal transfer with a ribbon (ribbon type) | Print darkness and QR durability | P6 |
| P0-4 | **TVS LP 46 NEO connection**: USB, Ethernet or serial; the PC it is attached to | Browser printing path | P6 |
| P0-5 | **Windows driver** installed on that PC (driver name and version), and the media settings currently saved in it (size, darkness, speed) | Browser printing goes through the driver | P6 |
| P0-6 | **Printer resolution** as shown on the unit or its self-test page (the specification says 203 dpi) | QR module size in whole printer dots (C-6) | P6 |
| P0-7 | **Browser and PC** used for printing: Chrome or Edge and version; Windows version | Print scaling and margins behave per browser | P5, P6 |
| P0-8 | **Barcode scanner** model; whether it reads **2D (QR)** codes or only 1D barcodes; how it is connected (USB keyboard mode or other); whether it sends Enter after a scan | A 1D-only scanner cannot read QR; Find the Asset relies on the scan suffix | P6 |
| P0-9 | **Reference material**: a photo of the reference tag next to a ruler, and some blank labels from the roll actually in use | Matching the default layout | P3 defaults, P6 |
| P0-10 | **Who signs off** the acceptance test in the shop, and when the printer and scanner can be used for testing | Planning P6 | P6 |

## 13. Known limitations carried forward

- PostgreSQL behaviour, including the immutability triggers and the duplicate-key handling, will be designed for both engines but **not tested against a live PostgreSQL server**.
- Browser printing cannot confirm physical output; the log records requests only.
- On SQLite, a write that waits more than 5 seconds for the database lock fails with "database is locked". This applies to all writes, as before P1.
- The bundle sizes in section 8.1 are measurements of the installed code bundled in isolation; the exact increase will be confirmed by the real build in P5.
