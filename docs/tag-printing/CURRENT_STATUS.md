# Tag Printing: current status

**As of 2026-12-21.** Code: branch `feature/tag_printing_submodule`, brought into `master` with the pull request that
contains this note. It needs the merge revision `c7a4e1d9f3b8` (§8).

This page is the authoritative record of where Tag Printing stands. Where it disagrees with
[TAG_PRINTING_HANDOFF.md](TAG_PRINTING_HANDOFF.md) (written 2026-12-18) or with a status line in [design/](design/), this
page is right. The documents in `design/` are historical: they keep their original wording and revision history, and §4
lists what has since been superseded. If this page disagrees with the code, the code is right and this page needs a fix.

## 1. Summary

- Numbering, configuration, label rendering, print requests, print history (backend) and TEST ONLY printing are built.
- **Real inventory tags can be printed** (owner decision, 2026-12-21). They no longer wait for P6. Still required: confirmed tag
  measurements (P0), a valid saved layout, text that fits, and the print permission. The setting `TAG_PRINT_REQUIRE_P6` (default
  `false`) brings the whole P6 gate and its pilot back.
- **P6 has not been done and nothing claims that it was.** No test run, owner risk record or acceptance exists. The owner's basis:
  TEST ONLY labels printed in the right place, and the QR code scanned from the PC screen and from the tag.
- **The scratch database is at `c7a4e1d9f3b8`** since 2026-12-21 (before: `c4f7a2e9d6b1`, 2026-12-20). It was backed up first each time;
  every existing record was compared before and after and is unchanged. No other lasting database has the Tag Printing tables.
- Owner decisions need the owner's own passphrase (§7). It is set up on the development server since 2026-12-20 (not on the
  shop's). The owner approved the five margins with it (configuration v10). O-8 and O-9 are not recorded.
- Scratch configuration v12 (2026-12-21) adds the smallest text (6 pt) and QR square (3 dots), both the sizes in use. The printer's
  serial number and firmware are left empty for the Admin.
- One correctly placed TEST ONLY label has been printed. That proves communication and basic position only. It is not
  calibration, not P6, and not production readiness.
- **Shop database (checked 2026-12-22):** the Tag Printing migrations are **applied** (2026-12-21, after a backup; now at
  `a8d3f6c1e9b5` with Product Orders) and the screens are in the shop's application. **Configuration pending**: no tag print
  configuration is saved there (0 versions), so Tag Print Configuration and Approval say tag printing is not set up yet.
  **P6 printer acceptance pending** (optional since 2026-12-21). No tag has been printed from the shop's application.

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
| P6 | Physical calibration and acceptance | P7 | **Optional** since 2026-12-21 (owner); not started: 0 of 22 tests recorded |

## 3. Implementation

| Area | Status | Notes |
|---|---|---|
| Tag Number and Luhn | Done | Used by Receipt Tagging, Non-Tag Entry and, since 2026-12-21, Old Silver Receipt retagging; a typed Tag Number is refused; old numbers are unchanged |
| Configuration | Partial | Versioned and audited. Margins and printer settings have screens; version history has none |
| Numbered, draggable layout editor | Done (software) | The M27 margins are changed and approved on the Settings page; the fields move with their positions |
| QR and field mapping | Done (software) | Payload is the stored Tag Number exactly. A printed TEST ONLY tag was read (§5); the 20-label test is not done |
| Preview | Done (software) | Checked with 24 made-up items in real Edge (§5, "Name lengths") |
| Print CSS fix | Done in code | The page's screen padding and height no longer shift labels or add a blank label (§5) |
| TEST ONLY printing | Partial | Works through the Windows system print window only (§5) |
| Print Tag / Reprint | Done (software) | Allowed without P6 since 2026-12-21; no real tag has come out of the printer yet |
| Print buttons | Done | Inventory list (one or many), Asset Detail, and the popup after tagging (Receipt Tagging, Non-Tag Entry, Old Silver retagging) |
| Print history | Partial | Append-only in the backend; no screen |
| Readiness gate and P0 | Done | P0 is confirmed and withdrawn on the Tag Print Approval page |
| P6 recording | Done (software) | Tag Print Approval page: test run, owner decisions, acceptance, pilot inspection, withdrawals (`p6.py`, `p6_rules.py`) |
| Owner's identity | Done (software) | Named owner plus owner passphrase (`owner.py`). Set up on the development server and used for the margins |
| Recovery of an interrupted print | Done (software) | After a lost answer, a reload, or from another computer; nothing is recorded or counted twice (E2) |
| Print outcomes | Done (software) | One print window per request; what came out must be reported before the next print (A9) |
| 20-label pilot limit (O-9) | Done (software) | Enforced by the print gate and by the database itself |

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
| Blockers B-1, B-2, B-3 and B-10 "OPEN" | P0 V2, §27.5 | No longer block TEST ONLY: line entered as `unknown_line` (O-7), tail direction entered, candidate margins saved, font bundled. The owner approved the margins on 2026-12-20 (v10) (§6) |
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
preferences* → Silvix stock, Portrait, Thermal Transfer, Labels With Gaps 3.1 mm → Print once. Choose the stock every time: on
2026-12-20 Windows again reported another default page for the TVS printer. The −3.0 / +1.0 mm offsets are applied once, by the
app's label drawing only (`labelGeometry.pageLayout`); none was found in the driver.

**Print CSS check (2026-12-20, no printer):** with Edge's PDF output and a synthetic label page, one label took 2 pages
before the fix and 1 after; three labels took 5 before and 3 after.

### Not verified

- **QR on a printed label.** The owner confirmed on 2026-12-20 that the scanner read the printed tag, as well as the laptop
  screen. The number of scans was not recorded, so this is not yet S3 (20 of 20 labels).
- **Calibration.** No ruler-checked alignment, repeat run, batch run or sensor calibration.
- **P6 acceptance.** No test run and no acceptance exist.
- Chrome, PostgreSQL and CI for this branch: no recorded run.

### Name lengths (owner decision and check, 2026-12-20)

- **Owner:** the shop's Product names (Position 3) never exceed 16 characters. Field positions, fonts, margins, dimensions and
  offsets stay as they are. No renaming, aliases or display names.
- **Check:** 24 made-up items in the scratch database (marked `SYNTHETIC`), on configuration v9, on the server and on the
  preview page in Edge 159. Every value and QR code was right, every name complete at its saved size, the offsets applied once.
- 21 of them keep to 16 characters: 20 fit, 1 is refused. Of the 3 longer ones, `SILVER PHOTO FRAME` and `MANGALSUTRA CHAINS`
  are refused and outside the owner's rule. `DEMO Silver Anklets` (19) is also outside it.
- **16 characters is not a guarantee.** The box holds 17.99 mm and letters differ in width. Of 95 plausible names within the
  rule, in capitals, 4 are refused: `SANDALWOOD CUPS`, `RUDRAKSHA CHAINS`, `GHUNGROO ANKLETS`, `HANUMAN PENDANTS`. Those up to 14
  characters all fit, and so do all 95 in normal case. Such a tag is refused before printing; nothing is cut or shrunk.

## 6. Open owner decisions

| Ref | Decision | Needed before |
|---|---|---|
| – | Staff print method: the manual Windows steps in §5, or another way | P6 |
| Q1 | How the tag is attached, whether it folds, and what the 33.6 mm line is | P6 |
| Q2, Q3 | Origin of the existing tags; stock and ribbon material | P6 evidence |
| U10 / O-8 | The manual says "b ≤ 1 mm"; the stock's liner margins are about 2.9 / 2.2 mm, and what "b" means is unclear: a written TVS answer, or a recorded owner risk acceptance | P6 |
| O-9 | Use the limited P6 route and its 20-label pilot. Approved as a design only; each use needs its own recorded approval | Real tags |
| O-10 | Whether a browser update pauses real printing | Real tags |
| F-3, F-5, F-6 | Confirm: overlapping boxes block printing; TEST ONLY prints one label; a text box must hold one line | P6 |

Because P4-X1 is not authorised, the full P6 route is unavailable and O-9 is the only route.

**Text and QR limits, PT7 and PT8** (owner, 2026-12-21): the sizes in use, 6 pt text and 3 printer dots per QR square, are the
limits, without printing smaller sizes. The design asks for the smallest that works, so these tests will only prove that the sizes
in use are readable. Both are saved in the scratch configuration (v12). The formal readings (two people, 20 scans) are not done.

**Where P6 is recorded** (owner, 2026-12-20): in the scratch database first. P0, the test run, the owner's records and the acceptance
belong to the database they are made in and cannot be moved, so P6 must be done again in the shop's database after the release.

**The decisions above marked P6 no longer hold back real tags** (owner, 2026-12-21: skipped for now). They matter only if the formal
P6 is carried out later. To do that, set `TAG_PRINT_REQUIRE_P6=true` first: PT1 needs the refusal, and the pilot needs the count.

## 7. Remaining-work checklist

Assessed against the code and the design documents on 2026-12-20 (`bb544d2`, plus B2 to B5, E2 and A9). Rows that wait for P6 no longer block real
printing (owner, 2026-12-21).

| ID | Item | Status | What is missing |
|---|---|---|---|
| **A** | **Backend and database** | | |
| A1 | Tag Number counter, configuration versions, print requests and log | DONE | – |
| A2 | Readiness gate, P0 confirm and revoke | DONE | – |
| A3 | P6 tables and their database protections | DONE | – |
| A4 | P6 test-run recording, outcome worked out by the server | DONE | No real run is recorded |
| A5 | Owner risk records (O-8, O-9) | DONE | None is recorded |
| A6 | P6 acceptance and revoke | DONE | None is recorded |
| A7 | 20-label pilot limit and inspection record | DONE | – |
| A9 | Print outcomes: one print window per request, then a report of what came out | DONE | – |
| A8 | Printer-limit resolutions | NOT STARTED | Not needed for the current stock (105.8 and 66 mm are within the limits) |
| **B** | **Configuration and layout editor** | | |
| B1 | Settings page; numbered, draggable positions | DONE | – |
| B2 | Margin approval (M27) | DONE | Approved by the owner on 2026-12-20 as configuration v10: left and right 1.5, top and bottom 1.2, no-print band 3.0 mm. The printed layout is unchanged from the label in §5 |
| B3 | Printer offsets, model, serial, firmware, minimum sizes | DONE | Configuration v11 (saved 2026-12-20) adds model, tag detection (gap), print method (thermal transfer) and rotation 0; layout, margins and offsets are those of v10. v12 (2026-12-21) adds the minimum sizes. Serial and firmware are left for the Admin |
| B4 | P0 confirm and revoke screen | DONE | – |
| B5 | P6 screens: test run, risk records, acceptance, pilot | DONE | – |
| B6 | Configuration version history screen | PARTIALLY DONE | API only |
| **C** | **QR and label renderer** | | |
| C1 | QR payload, field mapping, MRP, bundled font, server fit check | DONE | Software only; printed readability is H4 to H6 |
| C2 | Product text overflow | DONE | Owner, 2026-12-20: layout unchanged, Product names at most 16 characters (§5). Names that do not fit are still refused |
| C3 | Width evidence for PT6 and PT13, and the browser's drawn-width check | DONE | Predicted widths and the longest-text report are prepared (private evidence folder). Check before the print window (design §15.2 B5): `widthCheck.ts`. It computes the expected widths in the browser from the server's font measurements instead of receiving them, and shows a mismatch without storing it: the user gives it as the reason when closing the request, and counts it in PT13. Printed widths are H3 |
| **D** | **Tagging integration** | | |
| D1 | Receipt Tagging, Non-Tag Entry and Old Silver retagging: new numbers, then a popup at once | DONE | Owner, 2026-12-21: "6 items are tagged. Do you want to print these 6 tags?" opens the preview with all of them; above 200, in groups of 200 (`askToPrint.tsx`). Users without a print permission are not asked |
| **E** | **Inventory printing** | | |
| E1 | Print Tag, bulk print (up to 200), reprint with reason | DONE | Allowed without P6 since 2026-12-21. Only TEST ONLY labels have come out of the printer so far |
| E2 | Recovery after a lost answer, a reload, or on another computer | DONE | Was a mandatory blocker to the pilot (H6). Covered by tests and a browser check (below) |
| E3 | Print method for staff | PARTIALLY DONE | Manual Windows steps (§5) |
| **F** | **History and audit** | | |
| F1 | Append-only requests, label log and audit | DONE | – |
| F2 | Print history screen | NOT STARTED | API exists |
| F3 | Physical history | PARTIALLY DONE | The Approval page lists every record and withdrawal. The stored measurements and evidence cannot be opened in full on screen |
| **G** | **Permissions and idempotency** | | |
| G1 | Server permission checks; one record per request key | DONE | `tag_print_physical:accept` covers every P6 record; owner decisions also need the owner passphrase |
| G2 | Preview address kept through login | NOT STARTED | The login page drops it |
| G3 | Check of the screens as a non-Admin user | NOT STARTED | – |
| **H** | **Physical validation** | | |
| H1 | Printer, driver, stock profile, one TEST ONLY label, on-screen QR scan | DONE | See §5 for what is recorded and what the owner confirmed |
| H2 | Alignment reference for PT3 and PT4 | DONE | Approved by the owner on 2026-12-21, instead of the design's ticks (P4-X1, not authorised). From the body's left and leading edge: left edge of the QR's dark squares, at its top and bottom corner, 3.85 mm; top edge of the QR's dark squares 3.56 mm; top edge of the right black TEST ONLY bar 8.08 mm. Each within 0.5 mm. Nothing on the label changes |
| H3 | Printer tests PT1 to PT13 | BLOCKED | Needs the printer's serial and firmware, the Q1 answers (PT5) and the printer itself |
| H4 | Scanner tests S1 to S9, including printed labels | BLOCKED | Needs labels from H3 |
| H5 | P6 acceptance | ON HOLD | Optional (owner, 2026-12-21). Needs the owner decisions in §6, B3, H3, H4 |
| H6 | First 20 real tags (pilot) | ON HOLD | Only with a limited acceptance. Needs H5 and an HTTPS address, or the server computer, for the owner's decisions. E2, which had to be fixed first (owner, 2026-12-20), is done |
| **I** | **Production readiness** | | |
| I1 | CI including PostgreSQL; Chrome | NOT STARTED | CI needs a pull request without merge conflicts |
| I2 | Full regression and end-to-end QA | NOT STARTED | At the final checkpoint |
| I3 | Bring the branch up to date with `master` (§8) | DONE | 2026-12-21 |
| I4 | Business rules, architecture, decision log, project status | PARTIALLY DONE | P6 procedure missing |
| I5 | Release to the shop | NOT STARTED | The steps are in §8 |

**Rules the server applies to a test run (A4):**

- The outcome is never entered: the server works it out. Any FAIL gives `failed`; a missing or blocked test gives `incomplete`.
- A FULL PASS is refused unless the recorded numbers prove it. PT6 and PT13 can only be PARTIAL without the calibration labels
  (P4-X1), so the best possible outcome today is `passed_limited`.
- The minimum text size (PT7) and QR size (PT8) must first be saved in the printer settings, and the run's TEST ONLY labels
  printed with that version.
- If the tag has adhesive elsewhere or a second part (Q1), PT5 cannot pass until the tag geometry is updated.
- A test run never allows real printing.

**What P6 needs (A5 to A7), and what real printing needs while `TAG_PRINT_REQUIRE_P6=true`.** If anything is missing, the server
refuses and records nothing:

1. P0 confirmed, and a full test run that passed on the saved layout.
2. All five margins approved by the owner. Printer model, serial, firmware, media detection and print method saved. The same
   printer serial and a scanner serial in the run.
3. Evidence W1 to W9, self-test, sensor waveform, and media and ribbon.
4. O-8 (or TVS-E's written answer) and O-9, each recorded by the owner with a written reason and the owner
   passphrase (below). Adding O-8 and O-9 to the program accepts no risk by itself.
5. The acceptance, with its exact acknowledgement texts.

**The owner's identity** (owner, 2026-12-20: being the only active Admin is not enough proof):

- These need the owner: O-8 and O-9, TVS-E's clarification in place of O-8, approving the margins, and the pilot result.
- The server accepts them only from the one user named in `backend/.env`, who must still be the only active Admin, and only
  with the owner passphrase typed for that decision. It is not the login password.
- To set it up, the owner, alone at the server, runs `python -m app.modules.tag_print.owner_setup` in `backend`, puts the two
  lines it prints into `backend/.env`, and restarts the API. Only a hash is kept; nobody else should know the passphrase.
- Until then every owner decision is refused. No screen, role or permission can set or change it.
- Wrong entries are audited; five within 15 minutes lock it for that time. Each record notes which passphrase setup was used.
- Not covered by the passphrase: confirming P0, recording a test run, and the final P6 acceptance step. These need their own
  permission, and an acceptance still needs the owner's O-8 (or TVS-E's clarification) and, when limited, O-9.
- The passphrase is accepted only over HTTPS, or on the server computer itself (localhost). Over plain HTTP the page does not
  ask for it, and the server refuses it without checking it. **The shop has no HTTPS address for the ERP yet**, so until then
  the owner records decisions on the server computer.
- It is never written to a log, an audit row, an answer, a stored record or the browser's storage (tested). Only an Argon2id
  hash is accepted as the setting.
- Limit: someone who can edit the server's files can replace the setup. The records would show that it changed.
- Withdrawing a decision needs only the sole Admin, because it can only stop printing.

**Print outcomes (A9; owner, 2026-12-20).** A web page cannot see the printer, so a person says what came out:

1. *Requested*: the request is recorded and counted. Its print window has not opened.
2. *Handed over*: recorded just before the print window opens, **once per request, ever**. After that its labels are never sent
   again, with or without the key.
3. *Closed*: someone reports each label as came out, did not come out, or not known. Anything but "came out" needs a reason.
   The report is final, audited and protected by the database.

- Until a request is closed, its tags cannot be requested again: by any user, on any computer, also in a larger batch.
- Who can report: the person who printed, or someone who may reprint. A request whose window never opened can only be closed
  as not printed.
- A missing label is printed with a new request. It is recorded as a reprint and needs that permission.
- TEST ONLY: after a test label is handed over, the next one waits for its report. It never blocks real tags.
- Limit: the server relies on the report. Someone who reports a label as missing when it came out causes a duplicate, but it
  is now recorded, with a name and a reason.

**Recovery (E2).** The browser keeps each request and its key before sending it, and asks the server after a reload. From the
moment the server has the request, the server's own list of open requests is used, so it is the same after a reload, in another
session and on another computer. The person who made it can continue it there if its print window never opened. If the list
cannot be loaded, printing waits.

**The pilot:**

- Every real label requested counts, reprints and misprints included. A request that would pass 20 is refused whole, also when
  several arrive at once. The database refuses the 21st label too.
- One pilot request at a time: the next one waits until the outcome of the last is reported.
- **A pilot label that did not come out, or is not known, ends the pilot** (owner, 2026-12-20: no second attempt). So does
  closing a pilot request that never opened its print window. One cancelled print window is enough.
- After 20, real printing stops until the owner records the inspection of all 20: scan, position, readability and the two
  widest texts. A pass is refused if the numbers do not support it, or while an outcome is open.
- All pass: the limit ends and the acceptance stays *limited*. Any label fails: the acceptance ends in the same step and no
  label of that pilot may be released. A failure can be recorded before 20 are printed.
- **However a pilot ended** (failed, withdrawn, or an owner decision withdrawn), a new one needs new TEST ONLY labels printed
  after that, a new full run and a new O-9 from the owner. A test run supports one acceptance, ever; the database enforces
  that too. This replaces the earlier behaviour, where a withdrawn acceptance could be repeated on the same run.
- An ended acceptance never becomes active again, also when the layout is changed back. Its labels stay listed as used.
- Changing the layout and back without ending the acceptance keeps the same pilot and its count.

**Order of work** (owner, 2026-12-20: complete screens, not only the API): ~~B2 and B3 → E2 → B4 and B5 → browser
check → C3~~ (done) → F2, F3, G2, G3 → E3 → H3 to H6 → I1 to I5.

**Browser check, 2026-12-20** (disposable database, invented data, printing switched off): the whole path from P0 to a passed
pilot; refusals for a wrong passphrase, a wrong measurement, a wrong scan and the 21st label; E2 with a lost answer (15 pilot
labels requested, reloaded, sent again: still 15 counted); ending an acceptance by changing a margin; the screens before the
owner's identity is set up. It ran in the app's built-in browser presented to the server as Chrome, **not in Chrome or Edge
itself**. It is not physical evidence: no label was printed and nothing was written to the scratch database.

**Second browser check, 2026-12-20** (a new disposable database, same conditions): the print window opens only after the
handover is recorded, and once, also when the handover's answer is lost; an open pilot request holds back another tag after
leaving the page; a request whose window never opened is continued from another page; a pilot label reported as missing ends
the pilot and lists its void labels; the PT12 resend is refused; the passphrase field is blocked on a page marked insecure.

**Tests, 2026-12-20, at commit `6421779`:** backend Tag Printing tests 392 passed and 3
skipped (PostgreSQL only) of 395; the other migration tests and customer tests that share their setup 36 passed; frontend Tag
Printing tests 74 passed; type-check and production build clean. Not run: the full backend and frontend suites, PostgreSQL (its SQL was
only checked as text), CI, and real Chrome or Edge. Later the same day, with the name-length test added: the font and preview, layout
editor and whole-batch refusal tests, 34 passed; preview page checked in real Edge 159 (§5). Application code unchanged.

**Text width check, 2026-12-21:** renderer and layout editor tests, 29 passed (one new); type-check clean. In real Edge 159, with
every write answered inside the browser and `window.print` replaced: a normal TEST ONLY label opens the print window once, after
the handover; with the label font removed the window stays closed, no handover is recorded and the texts are listed. On 24
made-up labels the only problems were the three names the server refuses; the largest difference between drawn and expected
width was 0.02 mm. Nothing was printed and no request was recorded.

**Merge with `master`, 2026-12-21:** both upgrade orders (Tag Printing first, or Purchase Return and Old Silver first) give the same
tables, indexes and triggers; down to `d8e2f4a6b1c3` and up again works (SQLite, throw-away databases). Full frontend suite 325 passed (326 with the popup after tagging);
type-check and production build clean. The full backend suite and PostgreSQL run in CI on the pull request.

## 8. Branch and merge direction

- 2026-12-20: Tag Printing goes from this branch to `master`, not through the integration branch, once the owner approves.
- 2026-12-21: the owner approved it, with real printing enabled and without P6. `master` (Purchase Return, owner feedback, Old Silver
  Process) was merged into this branch. The merge revision `c7a4e1d9f3b8` joins the two migration heads and changes nothing itself.
- Old Silver Receipt retagging still built the old Tag Number format. It now takes its numbers from the shop-wide 8-digit counter, as the
  owner's rule of 2026-12-16 requires for every new piece.
- 2026-12-21: `master` was merged into the integration branch, which has Expenses and Reporting. The merge revision `f3c6a9d2e7b4` joins
  `b6d2e8f4a1c7` and `c7a4e1d9f3b8`. New work starts from there. Do not update the folder that runs the shop app to this code before
  its database is migrated: tagging needs the new tables.

**Releasing to the shop** (not done; needs the owner's approval, with a backup first):

1. Back up the shop database, update the code, run `alembic upgrade head`, then `python -m app.seed` for the new permissions.
2. Enter the tag measurements, margins, offsets and printer settings, and confirm the measurements (P0). These records belong to one
   database, so they cannot be copied from the scratch database.
3. Print one TEST ONLY label there, then one real tag, before printing a batch.

New pieces then get 8-digit Tag Numbers, and Non-Tag Entry no longer accepts a typed number. Old numbers stay as they are.

## 9. Design documents

| Document | Status |
|---|---|
| [Design v5](design/Tag_Print_Configuration_Design_v5.md) | Approved 2026-12-16; see §4 for what changed |
| [P4 design](design/Tag_Printing_P4_Design.md) | Implemented |
| [P5 design](design/Tag_Printing_P5_Design.md) | Implemented in part; see §3 and §4 |
| [P0 V2 hardware design, r11](design/Tag_Printing_P0_Hardware_Assessment_v2.md) | In force for P0 and P6; its P6 gate on real tags is off by default (owner, 2026-12-21); see §4. The scanner's serial number was removed from two lines of this copy; nothing else was edited |
| [Physical gate and migration proposal](design/Tag_Printing_P5_Gate_Migration_Proposal.md) | Increment 1 implemented; increment 2 (P6 recording) implemented, with screens |
