# Tag Printing: handoff

> **Historical checkpoint (2026-12-18).** For the current status, superseded decisions and open blockers, read
> [CURRENT_STATUS.md](CURRENT_STATUS.md) first. The text below is unchanged.

Checkpoint for resuming work. Branch `feature/tag_printing_submodule`, based on `origin/master` (88c572a).
Repository `https://github.com/Vishnu-Ram-Jain/ERP.git`, local checkout `C:\Users\ASUS\OneDrive\Desktop\ERP-tag-printing`.

## Architecture

- Backend module `backend/app/modules/tag_print/` (FastAPI, async SQLAlchemy, Pydantic strict):
  - `catalog.py` (fields, template, default slotted template), `service.py` (versioned config save, geometry lock, owner-only layout approval)
  - `router.py` (API), `printing.py` (print requests, idempotency, audit snapshots, preview)
  - `physical*.py`, `geometry.py`, `fingerprints.py` (P5 physical readiness gate and F2 fingerprint)
  - `renderer.py`, `fontfile.py`, `fonts/` (bundled label font and metrics), `slots.py` (numbered positions 1-9)
- Migration `b8e3d1f5a2c7_tag_print_physical_gate.py`. Exactly two physical permission codes: `tag_print_physical:confirm` and `tag_print_physical:accept`.
- Frontend `frontend/src/features/tagPrint/`:
  - `TagPrintConfigPage.tsx` with `LayoutEditor.tsx` (numbered, draggable editor) and `FieldEditor.tsx`, `layoutPositions.ts`
  - `PhysicalLabel.tsx`: the one renderer (v3) for preview, TEST ONLY and print
  - `TagPrintPreviewPage.tsx`: the shared preview and print tab, `openPreview.ts`
- Entry points: Inventory list (row action and batch), Asset Detail, Receipt Tagging, Non-Tag Entry, Tag Print settings (TEST ONLY).
- Gate states: `BLOCKED`, `TEST_ONLY_ALLOWED` and `REAL_PRINT_ALLOWED`. The server re-checks the gate on every request.

## Completed

- P1: 8-digit Luhn Tag Number counter, used in tagging and Non-Tag Entry.
- P3: versioned configuration backend.
- P4: print requests, idempotency and audit history.
- P4a: Sale Rate printed as MRP, and a read-only preview.
- P5:
  - The V2 physical readiness gate (P0 confirmation, P6 acceptance, revocation, guard row, F2 fingerprint), its migration, and a CI PostgreSQL job.
  - The Tag Print Preview workflow: "Previewing 1 of N", the whole batch prints, stale detection, at most one print dialog per request key.
  - The visual tag: numbered positions 1-9 and the draggable editor with validation (overflow, collisions, keep-out band, QR, positions), all shown in red and never shrunk.
  - Candidate M27 layout values; Fira Sans Condensed bundled; physical geometry read-only and locked.

## Locked hardware, D8 baseline, decisions

- Printer TVS LP 46 NEO. Scanner TVS BS-i201s WL. Rat-tail tag, nominal 100 x 15.
- D8 values (mm), estimated from the supplied photographs, not instrument-measured:

  | Measurement | Value |
  |---|---|
  | Tag | ~100.7 |
  | Feed | ~15.0 |
  | Liner | ~105.8 |
  | Body | ~66 x 15 |
  | Tail | ~34.4 x 2.8, centred |
  | Unidentified line | ~33.6 from the body's left edge |
  | Liner margins | left ~2.9, right ~2.2 |
  | Gap | ~3.1 |
  | Pitch | ~18.1 |
  | Corner radius | ~1-1.5 |

- Never assume the unidentified line's physical nature. It stays protected by its no-print band.
- Physical dimensions must never be editable in the UI. No baseline value or "100 x 15" may appear as a code constant, default or limit.
- Candidate M27 values (scratch config v6), NOT owner-approved: margins L 1.5, R 1.5, T 1.2, B 1.2; keep-out band 3.0.
- Field mapping (Design v5):
  - QR = Tag Number; MRP = Sale Rate; Product = Category; Subproduct = Subcategory.
  - Shop Code is suppressed when blank. Gross Wt is hidden at 0.000.
  - Weights in g to 3 dp; MRP in Indian format, 2 dp, ROUND_HALF_UP.
  - QR and Tag No. cannot both be off.
- Font: Fira Sans Condensed 4.203 (OFL, from github.com/google/fonts). SHA-256 values:

  | File | SHA-256 |
  |---|---|
  | Regular | `c67609f14fc9d328442bfffcc31988b0f76e5575cf460fcc1f3dd8e4912fe257` |
  | Bold | `b9371052e58ec5b709153dd0fffc60b5205b4d3435cf957c2522705b31b0dbcc` |
  | OFL.txt | `8f24842e9174beda18a556c2ae7d54f5dc444340c19a3a9ef77e23bca366adbd` |

- Owner authority means exactly one active Admin. Only the owner may approve layout values (O-8 and O-9).
- P2 is on hold. P4-X1 is unauthorised.

## Test results (at this checkpoint)

- Backend full suite: 1223 passed, 4 skipped.
- Frontend `npm test`: 284 passed. `tsc --noEmit` and `npm run build` pass.
- Headless Edge 159 checks passed: render, gate, a stubbed 3-tag batch giving one request and one print call, print CSS.
- Chrome: NOT_RUN (not installed). PostgreSQL: NOT_RUN until the CI job passes.
- No physical printer or scanner test has been done. P0 is not confirmed and P6 is not accepted. Real printing stays BLOCKED.

## Pending and blockers

1. Owner review of the numbered layout map and the candidate M27 values. Owner approval exists in the API, but there is no UI button for it.
2. Scratch item DEMO-925-000003: the Product text overflows position 3 (needs 18.2 mm, the box is 18.0 mm). The owner must choose between a smaller Product font, wider left rows or shorter names.
3. Recording the D8 baseline on a fresh database is possible through the API only (the geometry form was removed on purpose).
4. Physical work: measure, then P0 confirmation, then P6 test runs on the real printer by an authorised person.
5. Run CI on GitHub (PostgreSQL job), and test in Chrome where available.
6. Optional: a proof PDF marked "VISUAL PROOF — NOT PHYSICALLY VALIDATED" (headless Edge has no `printToPDF`).

## Next steps for a new session

1. `git fetch origin && git checkout feature/tag_printing_submodule`. Read this file and `frontend/src/features/tagPrint/`.
2. Backend: `cd backend && .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_tag_print_*.py`. Run one pytest process at a time; the full suite takes about 17-21 minutes.
3. Frontend: `cd frontend && npm test && npx tsc --noEmit -p tsconfig.json && npm run build`.
4. Present blockers 1-2 to the owner before changing any layout value. Do not mark any candidate as approved.

## Safety rules

- Never connect to, copy, modify or delete the business database `ERP/backend/silvix.db` or any backup. The original `ERP` repository stays untouched.
- Use only the scratch database `%TEMP%\silvix-tag-printing-preview\silvix-tag-printing-preview.db`:
  - Never reset it without separate authorisation.
  - Before any destructive operation, verify the resolved path exactly.
  - Do not fabricate P0 or P6 records in it.
- Never claim a physical test, P0 or P6 has passed. Never report PARTIAL, NOT_RUN or BLOCKED as a pass.
- Opening a preview must not create a request, log, Tag Number, P0 or P6.
- Keep real printing blocked until the backend gate allows it. Keep saved snapshots, idempotency and audit history intact.
- Never commit DBs, backups, `.env`, credentials, the preview login file, `backend/qa/reports/evidence/`, `backend/qa/dataset/` or `backend/tests/test_dataset_script.py`.
- Introduce no new packages without approval.
- Git: commit only with explicit approval. Stage explicit paths, never `git add -A`, never force-push. Keep LF; `ReceiptTaggingPage.tsx` is CRLF and must stay CRLF.
