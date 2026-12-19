# Tag Printing: current status

**As of 2026-12-20.** Code: branch `feature/tag_printing_submodule`, based on commit `9967085` plus the print-CSS fix (§3).

This page is the authoritative record of where Tag Printing stands. Where it disagrees with
[TAG_PRINTING_HANDOFF.md](TAG_PRINTING_HANDOFF.md) (written 2026-12-18) or with a status line in [design/](design/), this
page is right. The documents in `design/` are historical: they keep their original wording and revision history, and §4
lists what has since been superseded. If this page disagrees with the code, the code is right and this page needs a fix.

## 1. Summary

- Numbering, configuration, label rendering, print requests, print history (backend) and TEST ONLY printing are built.
- **Real inventory tags cannot be printed.** The server refuses them until a P6 physical acceptance is recorded, and the
  application has no way to record one yet.
- One correctly placed TEST ONLY label has been printed. That proves communication and basic position only. It is not
  calibration, not P6, and not production readiness.
- Nothing is merged. The shop's application and database do not contain Tag Printing.

## 2. Phases

Phases were renumbered by Design v5. Use the "Phase" column; the first plan (2026-12-16) is shown for older references.

| Phase | Content | First plan | Status |
|---|---|---|---|
| P0 | Physical baseline of the tag stock (D8) | P0 | Recorded in the **scratch** database only (owner baseline, 2026-12-19). The values stay *estimated* from photographs |
| P1 | 8-digit Tag Number with Luhn check digit | P1 | Done (`13eb33c`, `70fa16a`, `1cb3b04`) |
| P2 | Size capture | P2 | **On hold, not approved** |
| P3 | Configuration backend, versioned | P4 | Done (`8d15156`) |
| P4 | Print / reprint requests and history (backend) | P3 | Done (`f0677fa`) |
| P4a | MRP = Sale Rate; read-only item preview | – | Done (`a42a28f`) |
| P4-X1 | Synthetic calibration labels | – | **Not authorised** (O-6) |
| P5 | Screens, preview, print buttons, physical gate | P5, P6 | Mostly done (`9967085`); gaps in §3 |
| P6 | Physical calibration and acceptance | P7 | **Not started**: 0 of 22 tests (PT1 to PT13, S1 to S9) recorded |

## 3. Implementation

| Area | Status | Notes |
|---|---|---|
| Tag Number and Luhn | Done | Used by Receipt Tagging and Non-Tag Entry; a typed Tag Number is refused; old numbers are unchanged |
| Configuration | Partial | Versioned and audited. Printer offsets and version history have no screen |
| Numbered, draggable layout editor | Partial | Works. The M27 margins can be approved through the API only |
| QR and field mapping | Done (software) | Payload is the stored Tag Number exactly. Readability on a printed tag is unproven |
| Preview | Partial | Known overflow: Product "DEMO Silver Anklets" needs 18.2 mm, its box is 18.0 mm |
| Print CSS fix | Done in code | The page's screen padding and height no longer shift labels or add a blank label (§5) |
| TEST ONLY printing | Partial | Works through the Windows system print window only (§5) |
| Print Tag / Reprint | Built, **blocked** | Waits for P6 |
| Print buttons | Done | Inventory list (one or many), Asset Detail, Receipt Tagging, Non-Tag Entry |
| Print history | Partial | Append-only in the backend; no screen |
| Readiness gate and P0 | Done | P0 confirm and revoke are API only |
| P6 recording | **Not built** | Tables and the permission `tag_print_physical:accept` exist; no endpoint or screen uses them |
| 20-label pilot limit (O-9) | **Not built** | The gate does not limit a limited acceptance to 20 labels |

## 4. Superseded decisions

The design documents still show the old wording. The right-hand column is what applies.

| Earlier decision | Where | Superseded by |
|---|---|---|
| MRP has no data source and is never `sale_price` | Design v5, D1 | **MRP = the item's Sale Rate, `products.sale_price`** (owner, 2026-12-17, P4a) |
| Suppress MRP when the Sale Rate is 0.00 | P5 design, Q1 (a recommendation) | `0.00` prints as `₹0.00`; only a Sale Rate that is *Not Set* (NULL) is left out (owner, P4a) |
| Physical dimensions adjustable in Settings | P0 V2, Q7 and §18 | Physical dimensions are locked and never editable on screen (owner, 2026-12-18) |
| Estimated values never qualify for P0 | P0 V2, D3 | Only the owner-approved D8 baseline qualifies (D8, F-7); its values stay *estimated* |
| Free placement of fields by percentage | Design v5, §4 and §10 | Numbered positions with drag and drop (owner, 2026-12-18) |
| Print from an overlay on the same page | P5 design, Q5 (a recommendation) | A separate preview tab with Print and Close, like the Sales bill |
| Blockers B-1, B-2, B-3 and B-10 "OPEN" | P0 V2, §27.5 | No longer block TEST ONLY: line entered as `unknown_line` (O-7), tail direction entered, candidate margins saved, font bundled. Owner approval of the margins is still open (§6) |
| P0 not confirmed; no physical test done; configuration v6 | Handoff, 2026-12-18 | §2 and §5 of this page; the scratch configuration is v9 |

### MRP rule in force

- Source: `products.sale_price` only, shown as **Sale Rate** or, for piece lines, **Sale Piece Price**.
- Format: `₹`, Indian grouping, two decimals, ROUND_HALF_UP. Formatting only: never multiplied, recalculated or taxed.
- Full rule and its compliance note (the amount is pre-GST; Legal Metrology requirements are **not verified**):
  [BUSINESS_RULES.md](../BUSINESS_RULES.md), "MRP = the item's Sale Rate".

## 5. Physical test of 2026-12-19

**Result: one TEST ONLY label printed correctly positioned on the real TVS LP 46 NEO and the rat-tail stock.**

| Fact | Basis |
|---|---|
| TEST ONLY request 8, configuration v9, 15:06:39 UTC | Application record (scratch database) |
| Printer on USB001, driver "SNBC TVSE LP 46 NEO BPLE", stock "Silvix Rat-Tail tag" 100.7 × 15 mm | Windows |
| Label position right | Owner, by eye; not measured |
| Ribbon (Thermal Transfer), Labels With Gaps, 3.1 mm gap | Driver settings entered by the owner; sensor not calibrated |
| No real inventory label requested | Application record: `tag_print_log` is empty |

It was the last of **six** jobs that reached the printer:

- Jobs 1 to 4 printed sideways: Edge's own print window turns the label.
- Job 5 had the right orientation but sat about 3 mm right and 1 mm high. Offsets X −3.0 mm and Y +1.0 mm were then saved
  (v8, v9).
- Job 6 is the result above.

**Working method:** Print TEST ONLY label → *Print using system dialog* → TVS printer → untick *Let the app change my printing
preferences* → Silvix stock, Portrait, Thermal Transfer, Labels With Gaps 3.1 mm → Print once.

**Print CSS check (2026-12-20, no printer):** with Edge's PDF output and a synthetic label page, one label took 2 pages
before the fix and 1 after; three labels took 5 before and 3 after.

### Not verified

- **QR on a printed label.** The scanner read `TEST ONLY` from the **laptop screen**. No printed-label scan is recorded.
- **Calibration.** No ruler-checked alignment, repeat run, batch run or sensor calibration.
- **P6 acceptance.** No test run and no acceptance exist.
- Chrome, PostgreSQL and CI for this branch: no recorded run.

## 6. Open owner decisions

| Ref | Decision | Needed before |
|---|---|---|
| M27 | Approve or change the candidate margins (left and right 1.5, top and bottom 1.2 mm) and the 3.0 mm no-print band | P6 |
| – | Product overflow: smaller font, wider rows or shorter names | P6 |
| – | Staff print method: the manual Windows steps in §5, or another way | P6 |
| Q1 | How the tag is attached, whether it folds, and what the 33.6 mm line is | P6 |
| Q2, Q3 | Origin of the existing tags; stock and ribbon material | P6 evidence |
| U10 / O-8 | The manual says "b ≤ 1 mm"; the stock's liner margins are about 2.9 / 2.2 mm, and what "b" means is unclear: a written TVS answer, or a recorded owner risk acceptance | P6 |
| O-9 | Use the limited P6 route and its 20-label pilot. Approved as a design only; each use needs its own recorded approval | Real tags |
| O-10 | Whether a browser update pauses real printing | Real tags |
| F-3, F-5, F-6 | Confirm: overlapping boxes block printing; TEST ONLY prints one label; a text box must hold one line | P6 |

Because P4-X1 is not authorised, the full P6 route is unavailable and O-9 is the only route.

## 7. Blockers and order of work

1. Freeze the layout (M27, overflow) and the print method. A change to the margins, positions, offsets or printer settings
   cancels a P6 acceptance.
2. Build P6 recording and the 20-label pilot limit.
3. Merge with the integration branch (§8).
4. Release to the shop with the owner's approval: backup, migration, then `python -m app.seed` for the new permissions.
5. Save the configuration and record P0, then run and record P6, **in the shop's database**. P0 and P6 records belong to the
   database they are made in, so the scratch records do not carry over.
6. Print, inspect and record the first 20 real tags (pilot) before normal use.

Also open: screens for print history, P0 / P6, margin approval and offsets; the login page drops the test mode of the preview
address; a test with a non-Admin user; a CI run including PostgreSQL; `DECISION_LOG.md` and `PROJECT_STATUS.md` still list
tag printing as not built.

## 8. Merging

- **Target: `feature/purchase-settlement-manual-qa`**, the integration branch
  ([DEVELOPMENT_WORKFLOW.md](../DEVELOPMENT_WORKFLOW.md) §2). `master` receives release pull requests from it only.
- This branch was started from `master` (`88c572a`), so it does not contain the later Purchase Return, owner feedback, Old
  Silver Process or Expenses and Reporting work.
- **Two migration heads will exist** after the merge: `b8e3d1f5a2c7` (tag printing) and `c4f8a2e6d9b1` (Expenses and
  Reporting). The scratch database already has the tag migrations and must be kept, so the workflow's rule calls for an
  empty merge revision, not a re-pointed migration.
- Releasing this branch also changes Tag Numbers for the shop: new pieces get 8-digit numbers and Non-Tag Entry no longer
  accepts a typed number.

## 9. Design documents

| Document | Status |
|---|---|
| [Design v5](design/Tag_Print_Configuration_Design_v5.md) | Approved 2026-12-16; see §4 for what changed |
| [P4 design](design/Tag_Printing_P4_Design.md) | Implemented |
| [P5 design](design/Tag_Printing_P5_Design.md) | Implemented in part; see §3 and §4 |
| [P0 V2 hardware design, r11](design/Tag_Printing_P0_Hardware_Assessment_v2.md) | In force for the gate and P6; see §4. The scanner's serial number was removed from two lines of this copy; nothing else was edited |
| [Physical gate and migration proposal](design/Tag_Printing_P5_Gate_Migration_Proposal.md) | Increment 1 implemented; increment 2 (P6 recording) not built |
