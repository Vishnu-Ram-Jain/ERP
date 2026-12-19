# Tag Printing P4: label data, print/reprint APIs and print history (design and impact assessment)

Status: **design for review only.** Nothing is implemented; no code, migration, test, documentation, database or git change was made.
Source of truth: `Tag_Print_Configuration_Design_v5.md` (approved) plus the P3 decisions (C-6 and flag-split checks deferred until P0).
Marking used below: **[FACT]** = verified in the current code on `8d15156`; **[PROPOSAL]** = design decision for P4; **[DEVIATION]** = differs from or adds to v5 and needs approval; **[Q]** = open question.

---

## 1. Starting-state verification

| Check | Result |
|---|---|
| Repository | `C:/Users/ASUS/OneDrive/Desktop/ERP-tag-printing` (worktree `ERP-tag-printing`) |
| Branch | `feature/tag_printing_submodule` |
| HEAD | `8d15156` feat(tag-print): add versioned configuration backend (P3) |
| History | `8d15156` P3, `1cb3b04`, `70fa16a`, `13eb33c` P1, on `88c572a` |
| Working tree | clean (0 entries) |
| P3 present | `backend/app/modules/tag_print/{__init__,catalog,models,router,service}.py` tracked and committed |
| Design v5 | read in full (495 lines) from the scratchpad |

---

## 2. Findings from the codebase

### 2.1 Inventory model (`app/modules/inventory/models.py`) [FACT]
- `Product` (`products`): `tag_number` String(60) **unique**, NOT NULL; `name` String(200) NOT NULL; `pcs` Integer default 1; `gross_wt`, `net_wt` Numeric(12,3); `huid` String(30) default ""; FKs `category_id`, `subcategory_id`, `purity_id`, `section_id` (all nullable) with joined relationships; `status` String(20) default `in_stock`; `SoftDeleteMixin` (`is_deleted`, `deleted_at`); `voided_at/by`, `void_reason`.
- Master names: `ProductCategory.name`, `ProductSubcategory.name`, `ProductSection.name` (String(150) NOT NULL); `Purity.label` String(30) **default ""** (the Purity schema allows a blank label; the seed sets it), `Purity.value` Numeric(6,3).
- No code hard-deletes a `Product` or a `User` (searched for `delete(Product|User)` / `session.delete`): products are soft-deleted (void) only.

### 2.2 Stock statuses and who changes them [FACT]
| Status | Set by | Also `is_deleted` | Can return to `in_stock` |
|---|---|---|---|
| `in_stock` | tagging, Non-Tag Entry, sale cancel/edit, exchange restock | no | — |
| `sold` | `sales/service.py:718` (compare-and-set `in_stock → sold`), `sales/own_product.py:150` | no | **yes**: `sales/cancel.py:270`, `sales/edit.py:528` (sold → in_stock) |
| `reversed` | `purchases/service.py:790` (purchase cancellation, compare-and-set) | no | no |
| `voided` | `inventory/service.delete_product` | **yes** | no |

- The established "in stock" predicate is in `inventory/editing.py:254`: `product.status != STATUS_IN_STOCK or product.is_deleted` → refused. Constants: `inventory/service.py:410-416` (`STATUS_IN_STOCK`, `STATUS_REVERSED`, `STATUS_VOIDED`); `sales/service.py:104` `STATUS_SOLD = "sold"`.
- `inventory/service.is_tagged()` treats a Tag Number starting `__pending__` as not yet tagged (defensive; no current writer commits one).
- Exact Tag Number lookup: `inventory/service.get_by_tag` (case-insensitive, trimmed, live + voided rows).

### 2.3 Existing idempotency conventions [FACT]
- Receipt tagging (`inventory/tagging.py:329-433`), dealer transactions and sales events all use an **`Idempotency-Key` request header**, a `request_hash` (SHA-256 of the canonical body), a **unique** key column written in the same transaction, and on `IntegrityError` a rollback followed by a re-read and replay. A replay returns the stored result with header **`Idempotent-Replayed: true`**; same key with another body or user → 409 `idempotency_conflict`. Key format `^[A-Za-z0-9_\-:.]{8,128}$`.
- `Idempotent-Replayed` is **not** in CORS `expose_headers` (documented limitation), so a cross-origin frontend could not read it.

### 2.4 P3 (committed) [FACT]
- `tag_print.service.current()` returns version 0 + defaults when nothing is saved; `latest_row()` reads the highest version.
- `catalog.TagPrintConfig.physical.label_size_known()` = width, height and flag split all set.
- Catalogue sources (`catalog.CATALOG`) already state each field's source; MRP `has_source=False`.
- `tag_print_config_versions` is append-only (triggers); `version` unique.
- Version endpoints currently require `tag_print_settings:manage` only (v5 says "manage **or** `tag_print_log:read`").

### 2.5 Auth, errors, locking [FACT]
- `require_permission(*codes)` = **any of** the codes (Admin `*` passes).
- Error envelope `{code, message, details}`; `ValidationError` 422, `ConflictError` 409, `NotFoundError` 404, `PermissionDeniedError` 403. Lock timeouts → 503 `database_busy` with `Retry-After: 2`.
- `audit_logs` via `record_audit(...)`.
- Paging pattern in P3: `page`, `page_size ≤ MAX_PAGE_SIZE` (2000).

---

## 3. Database design [PROPOSAL]

Both tables live in `app/modules/tag_print/models.py`, follow the naming convention (`ck_/uq_/fk_/ix_`), and are **append-only** with the same trigger pattern as P3 (SQLite: BEFORE UPDATE / BEFORE DELETE `RAISE(ABORT)`; PostgreSQL: one plpgsql function, BEFORE UPDATE OR DELETE FOR EACH ROW and BEFORE TRUNCATE FOR EACH STATEMENT). No existing table changes.

### 3.1 `tag_print_requests` (one row per logical request)
| Column | Type | Rules |
|---|---|---|
| `id` | Integer PK | request identifier |
| `request_key` | String(128) NOT NULL | **UNIQUE** (`uq_tag_print_requests_request_key`) |
| `request_hash` | String(64) NOT NULL | SHA-256 of the canonical body (kind, config_version, product_ids in order, reason) |
| `kind` | String(10) NOT NULL | CHECK in (`labels`, `test`) |
| `config_version` | Integer NOT NULL | FK `tag_print_config_versions.version` (unique column; immutable rows) |
| `config_sha256` | String(64) NOT NULL | copy of the version's hash, for integrity checks |
| `user_id` | Integer NOT NULL | FK `users.id`, indexed |
| `requested_at` | UTCDateTime NOT NULL | server default now, indexed |
| `reason` | String(200) NULL | optional; trimmed; blank → NULL |
| `label_count` | Integer NOT NULL | CHECK `(kind='labels' AND label_count BETWEEN 1 AND 200) OR (kind='test' AND label_count = 1)` |
| `response` | JSON NOT NULL | the replayable body (section 4.4) |

### 3.2 `tag_print_log` (one row per inventory label)
| Column | Type | Rules |
|---|---|---|
| `id` | Integer PK | |
| `request_id` | Integer NOT NULL | FK `tag_print_requests.id`, indexed |
| `position` | Integer NOT NULL | 1-based order in the request; UNIQUE (`request_id`, `position`) |
| `product_id` | Integer NOT NULL | FK `products.id`, indexed; UNIQUE (`request_id`, `product_id`) = no duplicate piece in one request |
| `tag_number` | String(60) NOT NULL | snapshot at request time, indexed |
| `action` | String(10) NOT NULL | CHECK in (`print`, `reprint`); decided by the server |
| `printed_values` | JSON NOT NULL | exact label data sent to P5 (`values` + `suppressed`, section 6) |

- **Partial unique index** `uq_tag_print_log_first_print` on (`product_id`) WHERE `action = 'print'` (SQLite and PostgreSQL both support it) **[DEVIATION: addition]**: the database guarantees at most one first print per piece, even under concurrency (section 4.3).
- User, timestamp, configuration version and reason are read from the request row (v5 normalisation); both rows are immutable, so the join is stable.

### 3.3 FK and delete strategy
- All FKs are plain (no `ON DELETE CASCADE`); the default NO ACTION means a delete of a referenced row fails instead of cascading. Nothing in the code hard-deletes products, users or configuration versions (and versions are trigger-protected), so the references always resolve.
- History never depends on the current product state: `tag_number` and `printed_values` are snapshots, and history queries never filter by product status or `is_deleted`.
- Test requests (`kind = test`) have no log rows (no inventory piece).

---

## 4. Transaction and idempotency flow [PROPOSAL]

### 4.1 `POST /api/tag-print/requests` service flow (one transaction)
1. **Shape validation** (no DB): key format; 1-200 `product_ids`, positive, no duplicates; `config_version` ≥ 0 integer; `reason` ≤ 200 printable chars. 422, nothing stored, key not consumed.
2. **Key lookup (read):** if a request with this key exists → same user and same `request_hash` → **replay** (stop); otherwise 409 `request_key_reused` (nothing disclosed about the other request).
3. **Configured (P-3):** a saved version exists (≥ 1) and its `physical.label_size_known()`; otherwise 409 `tag_print_not_configured`.
4. **Version (P-1):** `config_version` = current; otherwise 409 `config_version_stale` with `details.current_version`.
5. **Eligibility (P-4):** load every requested product by id (live, voided and deleted rows, so the right reason is given); any missing or not in stock → 422 `labels_not_printable` listing every refused label.
6. **Classify:** `reprint` if any `tag_print_log` row exists for the product, else `print`.
7. **Permission per label (P-2):** `print` labels need `tag_print:print`, `reprint` labels need `tag_print:reprint`; otherwise 403 `permission_denied` naming every refused Tag Number and the missing permission.
8. **Build label data** from the product rows and the saved configuration (section 6).
9. **Write:** INSERT the request row (claims the key), flush, INSERT the log rows, flush.
10. **Re-validate after the write:** version still current, every product still `in_stock` and not deleted. On SQLite the transaction now holds the database write lock, so this re-check is exact against sales, voids, cancellations and saves; on PostgreSQL it narrows the window (section 9). A failure rolls back and returns the same 409/422 as steps 4-5.
11. **Commit**, return 201.

Any exception before commit rolls back everything: **no partial batch, no consumed key**.

### 4.2 Why the stored `response` excludes columns known only after insert [DEVIATION: detail]
The rows are append-only, so they cannot be UPDATEd after INSERT. `response` therefore stores `{config_version, config_sha256, layout, labels}`; the envelope fields `request_id`, `requested_at` and `replayed` are added from the row's own columns when the response is returned (original and replay alike). The replay is therefore byte-for-byte the original apart from `replayed`.

### 4.3 Idempotency cases
| # | Case | Behaviour | Records |
|---|---|---|---|
| 1 | Deliberate click | P5 creates a new key per click (F-1) | one request + N log rows |
| 2 | Network retry | same key + same body → step 2 replay: **200**, `replayed: true`, stored result (original version and label snapshots), even if a newer configuration was saved since or the piece was sold since | none |
| 3 | Two simultaneous same-key requests | both pass step 2; both INSERT; the **unique key** lets one commit; the other's INSERT fails (`IntegrityError`; on PostgreSQL it first waits for the winner's transaction), it rolls back, re-reads the key and replays the winner's result (or 409 if body/user differ) | one set |
| 4 | Same key, different body | 409 `request_key_reused` | none |
| 5 | Same key, different user | 409 `request_key_reused` (other user's request not disclosed) | none |
| 6 | Refused request (403/409/422) | rolled back before commit; the key stays unused; a retry is evaluated from scratch | none |
| 7 | Intentional additional print | new key → independent request; pieces already logged are classified `reprint` | new rows |
| 8 | Replay of a completed request | stored result with original `config_version`, layout and exact label snapshots | none |
| 9 | Two different keys print the same never-printed piece at once | the partial unique index lets one `print` row commit; the loser rolls back; since its key is not stored, the service re-runs the whole flow **once**: it now classifies the piece as `reprint` and re-checks the reprint permission | one `print`, one `reprint` |

`IntegrityError` handling: rollback → if the key now exists → case 3; otherwise → case 9 (one re-run; a second failure is returned as 503 `database_busy`-style "try again", nothing saved).

### 4.4 Replay signalling for P5 (one dialog per key, R7)
- First acceptance: **201**, body `"replayed": false`.
- Replay: **200**, body `"replayed": true`, plus header `Idempotent-Replayed: true` (existing convention; the body flag is the reliable signal because the header is not CORS-exposed).
- P5 opens the dialog only for the first successful response per key and only if that key's state is not "dialog opened" (F-3); a 200 replay for a key whose dialog already opened renders nothing new.

---

## 5. Inventory eligibility [PROPOSAL, built on FACT]

- **Predicate:** printable ⇔ `status == inventory.service.STATUS_IN_STOCK` **and** `is_deleted is False` **and** `inventory.service.is_tagged(product)`: the exact rule of `editing.py:254`, plus the existing pending-tag guard. Implemented in `tag_print/labels.py` importing the inventory constants (read-only); no inventory file changes. A parity test asserts that for every status/`is_deleted` combination the print refusal equals the asset-edit refusal.
- **Refusal reasons** (in this precedence): not found → "Inventory item N does not exist."; `voided` → "Tag Number X was voided."; `is_deleted` → "Tag Number X has been deleted."; `sold` → "Tag Number X has been sold."; `reversed` → "Tag Number X is not in stock: its purchase was cancelled."; any other status → "Tag Number X is '<status>' and is not in stock."
- Checked on the server at acceptance (step 5) and again after the write (step 10). `/candidates` is advisory only.
- A piece whose sale is later cancelled returns to `in_stock` (existing sales rule) and becomes printable again, as a `reprint` if it was printed before.
- History endpoints never apply this predicate.

---

## 6. Label data source mapping [PROPOSAL, built on FACT]

Built by a pure function `build_label(product, config) -> {"values": {...}, "suppressed": {...}}` in `tag_print/labels.py`. Only **enabled** fields are considered; a disabled field appears in neither map. An enabled field without a value is listed in `suppressed` with a reason code and is absent from `values` (P5 prints neither caption nor box).

| Field | Source (verified) | Value format | Suppressed when (reason code) |
|---|---|---|---|
| QR Code | `products.tag_number` exactly | unchanged string | never |
| Shop Code | `config.shop.shop_code` of the request's version | as saved | blank (`blank`) |
| Product | `product.category.name` | stripped | no category / blank (`missing`) |
| Pcs | `products.pcs` | `str(int)` | null or ≤ 0 (`missing`) |
| Tag No. | `products.tag_number` exactly | unchanged | never |
| Subproduct | `product.subcategory.name` | stripped | no subcategory / blank (`missing`) |
| MRP | **none** | — | always (`no_source`); no code path reads `sale_price`, `purchase_rate`, `mc`, `purchase_value` |
| Gross Wt. | `products.gross_wt` | `"12.345 g"` (3 dp, ROUND_HALF_UP) | stored 0.000 (`no_weight`) |
| Net Wt. | `products.net_wt` | `"0.000 g"` allowed | **only** when Gross Wt. is 0.000 (`no_weight`) (D6a) |
| Purity | `product.purity.label` | stripped | no purity or blank label (`missing`) [Q1] |
| Item Name | `products.name` | stripped | blank (`missing`) |
| Section | `product.section.name` | stripped | no section / blank (`missing`) |
| HUID | `products.huid` | stripped | blank (`missing`) |

- Master records that were later soft-deleted still supply their stored name (the piece's recorded classification), as the inventory detail does.
- A guard test scans `labels.py` for forbidden attribute names (`sale_price`, `purchase_rate`, `purchase_value`, `mc`, `net_mc`, `pcs_rate`, `sale_mc`, `net_sale_mc`, `stone_cost`, `total_amount`) and for any import of `inventory.numbering`.
- Rule checks never use `transaction_type` or the pricing type.

---

## 7. Permission matrix [PROPOSAL per v5 §5.4]

New codes in `rbac/permissions.py`, module `tag_printing` (seeded like P3; catalogue 44 → 47):
`tag_print:print` "Request the first print of a piece's tag", `tag_print:reprint` "Request a reprint of a piece's tag", `tag_print_log:read` "View the tag print and reprint history".

| Endpoint | Permission |
|---|---|
| `GET /tag-print/layout` | `tag_print:print` or `tag_print:reprint` |
| `GET /tag-print/candidates` | `tag_print:print` or `tag_print:reprint` |
| `POST /tag-print/requests` | endpoint: print or reprint; then **per label** print / reprint (step 7) |
| `POST /tag-print/requests/test` | `tag_print_settings:manage` [Q5] |
| `GET /tag-print/requests` (list) | `tag_print_log:read` |
| `GET /tag-print/requests/{id}` | `tag_print_log:read` |
| `GET /tag-print/log` | `tag_print_log:read` |
| `GET /tag-print/config/versions`, `/{v}` | **widened** to `tag_print_settings:manage` or `tag_print_log:read` (as v5 §9; a P3 router change) |
| `GET/PUT /tag-print/config`, `/config/defaults` | unchanged (`tag_print_settings:manage`) |

Bill Print's `print_settings:manage` grants nothing here; none of the new codes grants anything in Bill Print (tested).

---

## 8. API contracts [PROPOSAL]

All under `/api/tag-print`, JSON, standard envelope. Common errors: 401 (not signed in), 403 `permission_denied`, 503 `database_busy` (retry with the same key).

### 8.1 `GET /layout`
200 `{ "version": 3, "saved_at": "...", "config_sha256": "...", "shop": {"shop_code": "SMJ"}, "template": {...}, "physical": {...} }`
409 `tag_print_not_configured` ("Tag printing is not set up yet: save the Tag Print Configuration with the label size first.") when no version is saved or the label size is not set.

### 8.2 `GET /candidates?product_ids=101,102` (or `&tag_number=SILV-925-000042`)
- Up to 200 ids; `tag_number` uses the existing exact lookup (`inventory.service.get_by_tag` semantics).
- 200 `{ "config_version": 3, "items": [ { "product_id": 101, "tag_number": "10000008", "printable": true, "would_be": "print", "last_requested_at": null }, { "product_id": 102, "tag_number": "10000016", "printable": false, "reason": "Tag Number 10000016 has been sold." } ] }`
- Advisory only; nothing stored.

### 8.3 `POST /requests` (print **and** reprint; server classifies) [Q2, Q3]
Headers: `Idempotency-Key: 3f2b6d1e-...` (one per deliberate click). Body:
```json
{ "config_version": 3, "product_ids": [101, 102], "reason": "Label torn" }
```
201 (first) / 200 (replay):
```json
{ "request_id": 57, "replayed": false, "requested_at": "2026-12-16T10:15:02Z",
  "config_version": 3, "config_sha256": "ba57...",
  "layout": { "template": {...}, "physical": {...} },
  "labels": [
    { "position": 1, "product_id": 101, "tag_number": "10000008", "action": "print",
      "values": { "qr_code": "10000008", "shop_code": "SMJ", "product": "BANGLES", "pcs": "1",
                  "tag_number": "10000008", "subproduct": "Nakas Bangles", "gross_wt": "12.345 g" },
      "suppressed": { "mrp": "no_source" } },
    { "position": 2, "product_id": 102, "tag_number": "SILV-925-000042", "action": "reprint",
      "values": { "qr_code": "SILV-925-000042", "shop_code": "SMJ", "product": "RINGS", "pcs": "2",
                  "tag_number": "SILV-925-000042", "subproduct": "Plain" },
      "suppressed": { "mrp": "no_source", "gross_wt": "no_weight" } } ] }
```
Errors: 422 `validation_error` (`field_errors`: key, product_ids, reason); 409 `request_key_reused`; 409 `tag_print_not_configured`; 409 `config_version_stale` (`details.current_version`); 422 `labels_not_printable` (`details.labels: [{product_id, tag_number, reason}]`); 403 `permission_denied` (`details.labels: [{tag_number, action, missing_permission}]`). Every refusal records nothing.
Wording: "Print requested" (no claim of physical output).

### 8.4 `POST /requests/test` [Q5]
Header `Idempotency-Key`; body `{ "config_version": 3 }`. Same rules (key, configured, version); `kind = test`, one sample label from fixed sample values; no log row.

### 8.5 `GET /requests?page=&page_size=&user_id=&from=&to=&action=`
200 `{ "items": [ { "request_id": 57, "kind": "labels", "requested_at": "...", "user_id": 1, "user_name": "Administrator", "config_version": 3, "reason": "Label torn", "label_count": 2, "print_count": 1, "reprint_count": 1 } ], "total": 1, "page": 1, "page_size": 50 }` (newest first; counts computed by join).

### 8.6 `GET /requests/{id}`
200: the request row fields + `labels` (`position, product_id, tag_number, action, printed_values`) + `current_status` of each piece (live, for information only). 404 if unknown. Does **not** open a print path: P5 never prints from this endpoint.

### 8.7 `GET /log?tag_number=&product_id=&user_id=&action=&from=&to=&page=&page_size=`
One row per label, newest first, never filtered by stock status: `log_id, request_id, requested_at, user_name, action, tag_number, product_id, config_version, reason, printed_values, current_status`. `tag_number` filter: exact, case-insensitive, trimmed (as Find the Asset).

Pagination: `page` ≥ 1, `page_size` 1-`MAX_PAGE_SIZE`, `total`, as in P3.

---

## 9. Concurrency and PostgreSQL

| Race | SQLite (whole-DB write lock) | PostgreSQL (READ COMMITTED) |
|---|---|---|
| Same key twice | unique key; loser waits (busy timeout), gets IntegrityError, replays | unique key; loser blocks on the index until the winner commits, then IntegrityError → replay |
| Two first prints of one piece (different keys) | serialised; second sees the first's log row → `reprint` | partial unique index; loser re-runs once → `reprint` |
| Sale/void/cancel vs print | step-10 re-check runs under the write lock: exact | re-check narrows the window; a sale committing just after the re-check leaves a request recorded against a piece that was in stock when checked. v5 §6.4 accepts this (nothing changed in inventory). Option, not proposed: `SELECT … FOR SHARE` on the pieces (adds deadlock risk with multi-piece sales) |
| Config save vs print | re-check under the write lock: exact | narrowed; the request still references an existing, immutable version |
| Lock timeout | 503 `database_busy`, nothing saved, same-key retry is safe | same (55P03/40P01/40001) |

Printing takes **no** product, purchase or counter lock and writes no inventory row, so it cannot deadlock with or block tagging, sales or purchases beyond SQLite's normal single-writer queue.

---

## 10. Audit and retention

- The two append-only tables are the print audit trail (who, when, which version, which labels, exact values, print vs reprint, reason). [Q6] whether an `audit_logs` row per request is also wanted (proposed: no, to avoid duplicating the trail).
- Wording everywhere: "print requested"; no field records success, and no endpoint accepts dialog/`afterprint` events (F-8).
- Retention: forever (no delete path; triggers refuse UPDATE/DELETE/TRUNCATE). History survives sale, void, purchase cancellation, master renames (snapshots) and configuration changes (immutable versions).

---

## 11. Test plan

Files: `tests/test_tag_print_labels.py` (pure builder), `tests/test_tag_print_requests.py` (API, idempotency, eligibility, audit, regression), `tests/test_tag_print_requests_migration.py`. Fixtures save a configuration with provisional measurements (P0 values are not invented: tests use arbitrary values inside the provisional limits).

**Label data:** each mapping; the eight default fields; each optional field on/off independently; disabled → absent from both maps; missing → `suppressed` and no value; MRP `no_source` while `sale_price`, `purchase_rate`, `purchase_value`, `mc` are set to distinctive values (none appear anywhere in the response); blank Shop Code; Pcs from stored values (1, 2, 5 via Non-Tag Entry); Gross 0.000 suppressed; D6a: piece-tagged (both suppressed), weighed (both printed), Non-Tag with Less = Gross (`N.Wt` = `0.000 g`); 3-decimal rounding; historical (`SILV-925-000042`) and 8-digit tags as exact QR payload; blank purity label; forbidden-attribute guard.
**Eligibility:** in stock accepted; sold, voided, deleted, reversed (purchase cancelled), unknown id, pending tag refused with all reasons listed; candidates says printable then the piece is sold/voided before the request → refused, nothing stored; sold then sale cancelled → printable as reprint; parity with the asset-edit rule.
**Idempotency:** retry replays (200, `replayed`, header, identical body); replay after a newer version still returns the original version; concurrent same key (gated, as P3's race test) → one 201 + one 200, one set of rows; same key/different body and different user → 409, nothing stored; refused then fixed with the same key → accepted; intentional second print → new key, `reprint`; two keys racing a first print → one `print`, one `reprint`; failure injected after the log insert → full rollback, key unused.
**Audit:** one request row per accepted request, N log rows; exact `printed_values`; config version and hash; history after sale, void and purchase cancellation; master rename does not change history; triggers refuse UPDATE/DELETE on both tables (SQLite live; PostgreSQL static render + `TEST_POSTGRES_URL`-only TRUNCATE test); no "printed successfully" wording.
**Permissions:** print-only user: print OK, reprint 403 (nothing stored), mixed batch 403 naming the reprint labels; reprint-only: inverse; log:read only: history OK, printing 403; `print_settings:manage` grants nothing; new codes grant nothing in Bill Print; 401 unauthenticated.
**Regression and safety:** products table (all columns), stock totals, `tag_number_counter`, purchases, sales, `tag_print_config_versions` and `audit_logs` byte-identical before/after print, reprint, replay and refusals; Bill Print GET/PUT unchanged; existing tagging/Non-Tag tests unchanged; full backend suite.
**Migration:** upgrade additive (all other tables byte-identical), triggers and partial index present, `alembic check` clean, downgrade refused with rows, clean cycle when empty, offline PostgreSQL SQL render, model/migration trigger parity.

---

## 12. File-level impact

| File | Change |
|---|---|
| `backend/app/modules/tag_print/models.py` | + `TagPrintRequest`, `TagPrintLog`, triggers |
| `backend/app/modules/tag_print/labels.py` (new) | eligibility predicate and messages; label-data builder |
| `backend/app/modules/tag_print/printing.py` (new) | request flow, idempotency, history queries |
| `backend/app/modules/tag_print/router.py` | + `/layout`, `/candidates`, `/requests`, `/requests/test`, `/requests/{id}`, `/log`; widen version endpoints |
| `backend/app/modules/tag_print/catalog.py` | test-label sample values only (if Q5 = yes) |
| `backend/app/rbac/permissions.py` | + 3 codes |
| `backend/alembic/versions/<new>_tag_print_requests.py` (new) | revises `e7c3a9f1b5d2` |
| `backend/tests/migration_db.py` | + `e7c3a9f1b5d2` in `TEMPLATE_REVISIONS` |
| `backend/tests/test_tag_print_*.py` | new tests (section 11); P3 tests updated only for the widened version permission |
| `docs/ARCHITECTURE.md`, `docs/BUSINESS_RULES.md` | P4 rows; permission count 47 |
| **Not touched** | `inventory/*`, `sales/*`, `purchases/*`, `print_settings/*`, `main.py`, `env.py`, frontend, `package.json`, requirements |

---

## 13. Migration and rollback
- New revision after `e7c3a9f1b5d2`: create both tables (named constraints, partial unique index with `sqlite_where`/`postgresql_where`), then dialect-specific triggers (shared statement tuples with the model, as P3).
- Downgrade: refused while either table has rows (history must not be lost); otherwise drops triggers, tables and the PostgreSQL function. P3's table is not touched.
- Code rollback before any print: revert the commit and downgrade one revision. After prints exist: roll forward only.
- Scratch DB: upgraded in place, never reset.

---

## 14. Dependencies
- **P3:** saved versions, `current()`, `label_size_known()`; done.
- **P0:** until a version with label width, height and flag split is saved, **every** print, reprint and test request returns 409 `tag_print_not_configured`. Saving those values is a Settings action (validated only against the provisional limits); P4 adds no dimension, position or printer capability.
- **P5:** consumes `layout`, `labels[].values`, `suppressed`, `replayed`; implements F-1 to F-8; renders the QR from `values.qr_code`.
- **P6:** C-6 and the flag-split relation remain unenforced until P0/P6.

---

## 15. Risks, open questions and deviations

**Open questions**
- **Q1 Purity with a blank label:** suppress (proposed; no invented text) or print the numeric `value`?
- **Q2 Key transport:** v5 puts `request_key` in the body; every existing idempotent endpoint uses the `Idempotency-Key` header. Proposed: the header (codebase convention), with v5's 201/200 + body `replayed` flag.
- **Q3 One endpoint for print and reprint** (v5, server classifies per label; proposed) or two endpoints (`/requests/print`, `/requests/reprint`) that refuse a label of the other kind.
- **Q4 Partial unique index** "one first print per piece": approve as a new database rule?
- **Q5 Test label** (`/requests/test`, in v5's P4 list but not in this brief's scope list): include now or defer to P5/P6? If included, its sample Tag Number must never match a real piece (proposed `TEST-LABEL`, which no generator can issue).
- **Q6 `audit_logs`:** none for print requests (proposed) or one per request?
- **Q7** "Print again" after a cancelled dialog is a `reprint` (v5 F-6) and therefore needs `tag_print:reprint`: a print-only user cannot retry a cancelled dialog. Confirm.

**Deviations / additions to v5**
1. `response` stores only the replayable part; envelope fields come from columns (append-only rows cannot be updated).
2. `suppressed` map with reason codes per label (not in v5's example).
3. `position`, `config_sha256` columns; UNIQUE (`request_id`, `product_id`); partial unique first-print index; `label_count` CHECK allows `test` = 1.
4. Re-validation after the write (step 10).
5. `request_key` String(128) and existing key format (if Q2 = header) instead of String(36) UUID.
6. New endpoints `GET /requests` and `GET /requests/{id}` (request details, asked for in this brief).
7. Error code names `labels_not_printable`, `request_key_reused` (v5), `config_version_stale` (v5), `tag_print_not_configured` (v5).

**Risks**
- PostgreSQL behaviour verified statically only (no live server); sale-vs-print window on PostgreSQL as in §9.
- `alembic check` and partial indexes: SQLite reflection of partial indexes must compare cleanly; verified in the migration tests before commit.
- Printing cannot be exercised end to end until P0 values are saved (by design).
- Large responses (200 labels + layout) stored per request: a few hundred KB at most; acceptable for SQLite.
