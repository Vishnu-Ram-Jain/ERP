# Tag Printing P5: V2 physical readiness gate (affected files and proposed migration)

Status: **PROPOSAL**. Nothing has been implemented, migrated or committed.
Basis: P0 V2 design, revision r11 (§11–§17, §20.2, §20.6).
Repository: `ERP-tag-printing`, branch `feature/tag_printing_submodule`, HEAD `a42a28f`. The P5 increment 1 frontend is still uncommitted.

## 1. Proposed migration: one additive Alembic revision

- **New revision:** `b8e3d1f5a2c7_tag_print_physical_gate`.
- **down_revision:** `a4d8c2e6f9b3` (P4, the current head). It must stay the single head; CI checks this.
- **Existing tables are not altered.** No existing row is rewritten.
- **Seeded:** exactly one guard row (`id=1, generation=0`). No confirmation, test run, acceptance, resolution, risk record or verification is created, so every existing database starts in **BLOCKED**.

### New tables

1. **`tag_print_physical_guard`**
   - Columns: `id` (CHECK `id = 1`), `generation` (bigint, not null).
   - Triggers:
     - INSERT is refused after the seed;
     - DELETE is refused;
     - UPDATE is allowed only when `NEW.generation >= OLD.generation`.

2. **`tag_print_physical_confirmations`** (P0)
   - **Identity and lineage:**
     - `id`;
     - `lineage_id`;
     - `kind` (`initial` | `evidence_replacement`);
     - `replaces_confirmation_id` (UNIQUE FK; CHECK: set if and only if `kind = evidence_replacement`).
   - **Configuration and fingerprints:**
     - `config_version` (FK to `tag_print_config_versions.version`);
     - `config_schema` (CHECK `= 2`);
     - `f1v`, `f1e`;
     - `confirmed_values` (JSON: the geometry with its provenance);
     - `limit_basis` (JSON).
   - **Basis:**
     - `basis` (`measured` | `owner_baseline`);
     - `decision_ref` (CHECK: `D8` if and only if `basis = owner_baseline`);
     - `estimated_keys` (JSON).
   - **People, time and notes:**
     - `acknowledgement` (text, verbatim);
     - `entered_by_user_id`, `entered_at`;
     - `confirmed_by_user_id`, `confirmed_at`;
     - `notes`;
     - `guard_generation`.

3. **`tag_print_physical_test_runs`** (P6 run or spot check)
   - **Run and configuration:**
     - `id`;
     - `kind` (`full` | `spot_check`);
     - `config_version` (FK).
   - **Fingerprints and snapshot:**
     - `f1v`, `f2`, `layout_sha256`;
     - `layout_snapshot` (JSON: values, units and rationale);
     - `renderer_version`;
     - `lineage_id`.
   - **Hardware and evidence:**
     - `printer_serial`, `scanner_serial`;
     - `environment` (JSON);
     - `checklist` (JSON).
   - **Outcome:** `outcome` (CHECK `passed_full` | `passed_limited` | `incomplete` | `failed`; set by the server).
   - **Linked requests and recorder:**
     - `test_request_ids` (JSON);
     - `recorded_by_user_id`, `recorded_at`;
     - `guard_generation`.

4. **`tag_print_physical_acceptances`** (P6)
   - **Identity and lineage:**
     - `id`;
     - `confirmation_id` (FK);
     - `lineage_id`;
     - `test_run_id` (FK).
   - **Configuration and fingerprints:**
     - `config_version`;
     - `f1v`, `f2`;
     - `renderer_version`.
   - **Accepted settings and layout:**
     - `environment`;
     - `accepted_printer_settings`;
     - `accepted_placement`;
     - `accepted_layout`;
     - `accepted_config_version`;
     - `accepted_rationale`;
     - `tested_rationale`.
   - **Scope:**
     - `scope` (`full` | `limited`);
     - `limitation`;
     - `risk_acceptance_ids` (JSON);
     - `spec_discrepancies` (JSON).
   - **Evidence and approval:**
     - `evidence`;
     - `acknowledgement`;
     - `layout_acknowledgement`;
     - `accepted_by_user_id`, `accepted_at`;
     - `guard_generation`.

5. **`tag_print_hardware_limit_resolutions`** (§11.5 B)
   - **Limit and scope:**
     - `limit_key`;
     - `resolved_value_mm`;
     - `printer_model`, `printer_serial`;
     - `firmware_scope` (JSON);
     - `statement_date`.
   - **Evidence and approval:**
     - `evidence` (JSON);
     - `acknowledgement`;
     - `approved_by_user_id`, `approved_at`;
     - `guard_generation`.
   - **Checks:** a CHECK on the scope kind. "Effective", "governing" and "applies" are not stored; they are derived.

6. **`tag_print_owner_risk_acceptances`** (O-8 / O-9; §20.6)
   - **Decision:**
     - `decision_ref` (CHECK `O-8` | `O-9`);
     - `scope` (JSON);
     - `discrepancy` (JSON).
   - **Justification:**
     - `evidence` (JSON);
     - `rationale`;
     - `acknowledgement`.
   - **Approver:**
     - `approved_by_user_id`;
     - `approver_snapshot` (JSON);
     - `approved_at`;
     - `guard_generation`.

7. **`tag_print_post_acceptance_verifications`** (§20.5.1)
   - **Link and results:**
     - `acceptance_id` (FK);
     - `results` (JSON: 20 labels);
     - `outcome` (`passed` | `failed`);
     - `root_cause`.
   - **Recorder:**
     - `recorded_by_user_id`;
     - `recorder_snapshot`;
     - `recorded_at`;
     - `guard_generation`.

8. **`tag_print_physical_revocations`**
   - **Targets:** four nullable FKs, one for each of:
     - a confirmation;
     - an acceptance;
     - a resolution;
     - a risk acceptance.
   - **Constraints:**
     - CHECK: exactly one target is set;
     - a UNIQUE constraint on each target.
   - **Content:**
     - `reason`;
     - `revoked_by_user_id`, `revoked_at`;
     - `guard_generation`.

9. **`tag_print_request_physical`** (link)
   - **Request:** `request_id` (PK, FK to `tag_print_requests.id`).
   - **Fingerprints:**
     - `f1v`, `f1e`, `f2`;
     - `config_version`;
     - `layout_sha256`;
     - `renderer_version`.
   - **What the request relied on:**
     - `confirmation_id`, `lineage_id`;
     - `acceptance_id` (null for TEST ONLY before acceptance);
     - `environment_run_id` (null for now; O-10 is open);
     - `guard_generation`.

### Triggers
The triggers come in SQLite and PostgreSQL variants, created both by the migration and by DDL listeners on the models, following the P3/P4 pattern.

- **Append-only:** UPDATE and DELETE are refused on tables 2–9 (and TRUNCATE on PostgreSQL).
- **Backstops (§15.3 E):**
  - **On link insert, abort if:**
    - the acceptance is revoked;
    - the lineage head is revoked;
    - or `guard_generation` is not equal to the guard's current value.
  - **On acceptance insert, abort if:**
    - the lineage is revoked;
    - the run outcome is not admissible;
    - or a referenced risk record is revoked.
  - **On an `evidence_replacement` insert, abort if** the predecessor is not an unrevoked head.
  - **On an `initial` insert, abort if** an unrevoked lineage already has the same F1v (R-5).

### Downgrade
The downgrade drops only these nine tables and their triggers.

**On a database that holds confirmation or acceptance history, the downgrade destroys that history.** It is documented in the migration docstring, and it is never run on the scratch database without separate authorisation.

### Where the migration is applied
- **Tests:** throw-away SQLite (`conftest`). The migration test copies the P4 pattern: upgrade, downgrade, upgrade, then `alembic check`.
- **Scratch preview database:** I propose to upgrade it, after this proposal is approved, so the running preview has the tables. The upgrade is additive; it seeds only the guard row and inserts no P0/P6 record.
  - Before writing, the script checks that the resolved path exactly equals `%TEMP%\silvix-tag-printing-preview\silvix-tag-printing-preview.db`, and stops otherwise.
- **Never touched:** `ERP/backend/silvix.db` and every backup.

## 2. Affected files

### Backend: new files
| File | Contents |
|---|---|
| `alembic/versions/b8e3d1f5a2c7_tag_print_physical_gate.py` | §1 |
| `app/modules/tag_print/physical_models.py` | the 9 ORM models, plus DDL listeners for the triggers |
| `app/modules/tag_print/geometry.py` | §11.4 validation rules; limit register; derivation of the safe regions and flags; `GEOMETRY_MODEL`; `OWNER_BASELINE_DECISIONS` (D8 hashes, used for verification only); §11.7 band rules |
| `app/modules/tag_print/fingerprints.py` | F1v, F1e, F2 and `layout_sha256` (`canonical_json`, SHA-256) |
| `app/modules/tag_print/physical.py` | guard helper; derived P0/P6 validity (lineages, reversion R-1 to R-5); readiness state; confirm and revoke; test run (server-derived outcome); accept and revoke; owner risk records and verification (Admin check, F-8); hardware-limit resolutions; the shared `gate()` used by every print path |
| `app/modules/tag_print/physical_router.py` | the §14.3 endpoints under `/api/tag-print/physical/...` and `/hardware-limits/...` |
| `app/modules/tag_print/renderer.py` | `LABEL_RENDERER_VERSION`; the manifest (fonts empty until B-10; see decision D-G3) |

### Backend: modified files (additive)
| File | Change |
|---|---|
| `catalog.py` | `TagPrintConfigV1` (frozen; validates existing rows unchanged) and `TagPrintConfigV2` (geometry, layout and printer blocks), as a discriminated union. `CONFIG_SCHEMA = 2`. V1→V2 upgrade draft (§12). `default_physical()` is all null. |
| `service.py` | guard with bump as the first statement of `save`; schema-2-only `PUT` (422 `config_schema_outdated`); server stamps for measurement and layout objects; `tag_print_physical.invalidated` audit |
| `printing.py` | guard as the first statement of each `_run` attempt; `gate()` called where `_configured` is now; `_replay` gains the §16 steps (b)–(f); link row inserted with the request; header check. The P4 checks, request hash, Tag Number, MRP mapping, classification and idempotency are unchanged. |
| `router.py` | read the `X-Tag-Renderer-Version` (and `X-Tag-Print-Env`) headers on `POST /requests` and `/requests/test`; `GET /config` returns `upgraded_from_schema` and `legacy_physical_v1` when the latest row is V1; include the physical router |
| `schemas.py` | V2 config schemas; readiness and record schemas; `renderer_version` added (optional) to print responses |
| `app/rbac/permissions.py` | add `tag_print_physical:confirm` and `tag_print_physical:accept` (D5). No other codes. |
| `app/main.py` | register the physical router (if it is not mounted through `router.py`) |
| `.github/workflows/ci.yml` | add a PostgreSQL service job for the concurrency tests (O-3). CI currently runs only SQLite. |

### Backend: tests (new)
| File | Covers |
|---|---|
| `tests/test_tag_print_physical_migration.py` | upgrade, downgrade and upgrade; guard seed; triggers; no seeded records; V1 rows' `config_sha256` unchanged |
| `tests/test_tag_print_v2_schema.py` | §11.4 boundaries; §12 upgrade draft; schema 1 PUT → 422; server stamping; pitch and samples derivation |
| `tests/test_tag_print_physical_gate.py` | the three states; revoked and stale records; changed F2; missing layout; replay after revocation; direct-API bypass; eligibility and authorisation; R-1 to R-6; historical (pre-V2) requests not replayable; atomicity |
| `tests/test_tag_print_physical_concurrency.py` | C1–C9 (statement-order listener; triggers on SQLite; PostgreSQL cases skipped locally, run in CI) |
| existing `test_tag_print_requests.py` | **minimal edits only**: a fixture brings the database to state 2 or 3 inside the throw-away test database and sends the header; the test assertions are unchanged |

### Frontend (later increments)
| File | Change |
|---|---|
| `features/tagPrint/types.ts`, `TagPrintConfigPage.tsx`, `configEditor.ts`, `api.ts` | schema 2 (the page must send `schema: 2`, or saving fails with 422); physical, layout and printer editor; readiness panel; P0 confirmation UI |
| new: `physicalApi.ts`, `ReadinessPanel.tsx`, TEST ONLY runner; later print, reprint, history and browser print | steps 6–7 of the agreed order |

## 3. Decisions and caveats needing your attention

- **D-G1: Payload content changes inside unchanged envelopes.** The response keys stay the same, but `layout.physical` in new requests and in `GET /layout`, and the body of `PUT /config`, now carry the V2 shape (§12, approved design). Existing request rows and V1 configuration rows are untouched and are rendered as V1.
  - The only new response field is an optional `renderer_version` on new requests.
  - I treat this as required by the approved V2 design, not as a rewrite of P3 or P4.
- **D-G2: New preconditions on print-creating endpoints.**
  - These are the documented 409s: `renderer_version_required` / `_mismatch`, `tag_print_physical_unconfirmed` / `_unaccepted`, `tag_print_layout_invalid`, `print_request_layout_stale`, and `print_environment_unsupported` (O-4).
  - Read endpoints are unchanged.
  - The O-10 version-change gating is open, so it is **not** implemented.
- **D-G3: Fonts and content fit (B-10) do not exist yet.**
  - Without the bundled fonts, the §15.2 C per-label width check cannot be computed.
  - **Proposal (fail closed):** the geometric fit (§15.2 A, which needs no font metrics) is implemented now. Any print request (TEST ONLY included) with an enabled text field in a family with no bundled font is refused with 422 `label_font_unavailable`, as §15.2 B4 specifies.
  - Consequence: until B-10 is done, TEST ONLY works only in tests (with an injected synthetic manifest), not in the preview.
  - B-10 needs font downloads (O-2 selection), which need your explicit permission. I will ask separately.
- **D-G4: Scope of the first implementation increment.**
  - Increment 1 contains:
    - the migration;
    - the models;
    - the geometry and fingerprint modules;
    - V2 `catalog` and `service`;
    - P0 confirm and revoke;
    - readiness;
    - the shared gate in all three print paths, including replay;
    - the tests for these.
  - Test runs, acceptances, owner risk records, verifications and hardware-limit resolutions follow in increment 2. Their tables already exist from the single migration.
  - Until increment 2, no acceptance can exist, so state 3 is unreachable and real printing stays blocked (safe).
- **D-G5: Owner authority (F-8).** I apply the Admin (`is_superuser`) check to O-8/O-9 records and pilot verifications, as §20.6 specifies. I do not apply it to ordinary P6 acceptances, which need `tag_print_physical:accept`. Tell me if you want the owner restriction on acceptances too.
- **D-G6: Permissions.** The two new codes are added to `PERMISSION_CATALOG`. They reach a database only when `app/seed.py` runs. Admin users get them implicitly (`is_superuser`). Nobody else is granted them.
- **D-G7: The scratch preview after deployment.**
  - The scratch database's latest configuration is schema 1, so the preview will report **BLOCKED / `tag_print_not_configured`**, as §12 specifies.
  - The configuration page shows a V2 draft.
  - No P0/P6 record will be created in the scratch database.
- **D-G8: PostgreSQL.** The concurrency tests are written for PostgreSQL and run in the new CI job. No PostgreSQL server is used locally, so those cases will be reported as **NOT_RUN locally**, never as passed.

## 4. Unchanged
- P2 is on hold.
- P4-X1 is unauthorised.
- O-7 is conditional (`unknown_line` keeps the band).
- O-8 and O-9 are routes only; no risk acceptance is recorded.
- No P6 acceptance is claimed.
- D8 is the only baseline exception; its hashes are used for verification only.
- There are no defaults of 100 × 15.
- Shop data and backups are untouched.
- Nothing is committed, pushed or merged.
