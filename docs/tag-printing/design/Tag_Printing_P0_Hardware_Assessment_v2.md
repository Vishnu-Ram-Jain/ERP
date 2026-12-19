# Silvix ERP: Tag Printing P0 hardware and physical layout (V2, final consolidated design)

| | |
|---|---|
| Status | Decisions Q5 to Q7 and D1 to D8 are closed (D8: the owner-locked physical baseline, r6). **(r11) P5 software implementation is authorised by the owner (2026-12-17). P6 physical acceptance is not authorised**, and no P0 confirmation, P6 run, acceptance or risk-acceptance record has been made. This document itself changes no code, database, migration, printer or scanner. |
| Revision | **V2-r11**: D1 to D8 owner decisions; O-1, O-2, O-4 and O-5 approved; O-3 approved; O-6 decided (P4-X1 stays unauthorised); O-7 conditionally approved; O-8 and O-9 approved as design routes only (no risk accepted); F-8 confirmed. Review corrections r3 to r10. See the revision history. Remaining OPEN owner decisions are marked in §27.3. Replaces earlier V2 revisions and V1. |
| Repository verified | `ERP-tag-printing`, branch `feature/tag_printing_submodule`, HEAD `a42a28f7b39282fea916b9964ee62850f62c8df4`, clean working tree before and after writing. |
| Fixed production assets | **TVS LP 46 NEO** printer · **TVS BS-i201s WL** scanner · the shop's supplied **jewellery rat-tail tag stock, nominal 100 × 15 mm**. No alternatives are considered anywhere in this document. |
| Date | 2026-12-17 |

## Revision history

| Rev | Change | Sections |
|---|---|---|
| V2-r1 | Consolidated V2 incorporating Q5 to Q7 | all |
| V2-r2 | D1 to D7 owner rulings incorporated | §3, §11 to §22 |
| **V2-r3** | Design-review corrections (no owner decision changed; potential conflicts flagged in §27): | |
| | **R1** D6: manufacturer-limit register and documented limit resolutions (evidence, approval, audit, invalidation) instead of a fixed 110 mm blocker | §8, §11.4, **§11.5 (new)**, §14, §17, §19 |
| | **R2** F1: provenance split into hashed *evidence* fields and audit-only fields; F1 split into F1v (values) and F1e (evidence); values derived from readings | §11.2, §13, §14.1, §16, §17 |
| | **R3** F2: explicit `LABEL_RENDERER_VERSION`, kept separate from `GEOMETRY_MODEL`; golden-output enforcement | §13, §15.1, §17, §22 |
| | **R4** Printing vs revocation and config change: a database-level serialisation guard (no-op-UPDATE lock row), a generation counter, an insert trigger, and concurrency tests | **§15.3 (new)**, §14.2, §16, §22 |
| | **R5** D1: geometric fit vs per-label content fit (server-side, before the request is recorded); why bold, italic, alignment and visibility stay outside F2 | §13, **§15.2 (rewritten)** |
| | **R6** P6 explicitly includes the scanner tests; evidence, pass/fail recording and minimum criteria for printer and scanner | §14.2, §14.3, **§20 to §21 (restructured)** |
| | **R7** Alignment measurement method (reference edges, instrument, samples, max vs mean) for the provisional ±0.5 mm checks | **§21.3 (new)** |
| | Editorial: printer test ids renamed A1–A12 → **PT1–PT12** (avoids a clash with phase names P2, P4, P6); new §27 lists flagged potential conflicts F-1 to F-6 and unresolved questions U1 to U8; §25 gains M21 to M24 | §18, §20, §21, §25, **§27 (new)** |
| **V2-r4** | Second review (no approved decision changed; new decisions marked OPEN in §27.3): | |
| | **1** P0/P6 validity: confirmation **lineages**; *evidence replacement* (P6 continues) vs *deliberate revocation* (lineage ends; P6 never reactivated) | §13, **§14.1 (rewritten)**, §14.2, §14.3, §16, §17, §18 |
| | **2** Concurrency made concrete: first-statement guard UPDATE; PostgreSQL row lock and READ COMMITTED; SQLite early RESERVED lock, busy → 503 with full rollback; trigger backstop; separate-connection tests C1–C9; point of no return | **§15.3 (rewritten)**, **§15.4**, **§15.5 (new)** |
| | **3** Text fit vs browser output: bundled font assets with hashes, metrics derived from the same files, fallback prevention and detection, ₹/Unicode handling, PT13 printed-width check; whole-batch refusal before any row is written | §13.1 (manifest), **§15.2 (rewritten)**, §20.3, §21.1 |
| | **4** F-1 resolved: manufacturer-limit resolutions use `tag_print_settings:manage`; D5 unchanged | §11.5 C, §14.3, §18, §19, §27 |
| | **5** F-2 resolved: renderer version sent as an untrusted header; the server stores its own version; P4 body and request hash unchanged; pre-V2 history | **§13.1**, §14.3, §16, §22, §27 |
| | **6** Generation semantics: scope, what bumps it, why requests and replays never invalidate others | §15.3 D |
| | **7** U3 → OPEN decision O-4: environment recording, change classes, detection, gate behaviour | **§20.4 (new)**, §15, §16, §17, §25 |
| **V2-r5** | Final technical revision (no approved decision changed; O-1 approved by the owner; new decisions OPEN in §27.3): | |
| | **1** Fonts: TTF/OTF only (no WOFF2), the same bytes served to the browser; the standard-library metrics script and what it parses; repertoire allowlist v1 (Latin, digits, ASCII punctuation, ₹); complex scripts such as Devanagari **rejected**, not approximated; GSUB/GPOS fail-closed check | §13.1, **§15.2 B (rewritten: B1 to B4)** |
| | **2** Tripwire measures the text run (`Range` over the text node plus an inline wrapper), not the box; no dialog on a mismatch; no automatic replay or print; post-commit limitation retained | **§15.2 B5** |
| | **3** Synthetic calibration fixtures (representative and boundary) for PT6 and PT13; QR stays `TEST ONLY`, the marking and one-label semantics are kept; proposed additive P4 change **P4-X1** (O-6) | **§21.4 (new)**, §15.2 D, §20.3, §21, §21.1, §21.3 |
| | **4** Limit resolutions: model + serial + firmware scope; latest-statement precedence with no fallback to older resolutions; firmware-change effects; tightening allowed | §11.3, **§11.5 A, B, B2 (new), F**, §17 |
| | **5** O-1 reversion rules R-1 to R-5 and tests T-R1 to T-R6 | **§14.1** |
| | **6** O-4 recommended default stated (still OPEN) | **§20.4** |
| **V2-r6** | Owner baseline ruling and font metadata fix (no other decision changed; P4-X1 still unauthorised): | |
| | **1** **D8**: the §9 dimensions are the owner-locked working baseline. Approval is recorded separately from provenance: values stay `estimated` (photo analysis, accuracy not established, C2/C3). A P0 confirmation `basis = owner_baseline` and its acknowledgement are added; no application event has occurred; P6 stays mandatory; the line's location is locked but its nature stays open (Q1); `tail_alignment` and `value_range_mm` let the values be entered without inventing numbers | §Header, confidence note, §1, §2 Q1, **§3 (D3 note, D8)**, §3.1, **§9 (rewritten), §9.1 (new)**, §10, §11.2, §11.3, §11.4, §14.2 to §14.4, §17, §18, §22, §25, §27 (F-7, U1, U9, O-7) |
| | **2** The metrics script parses the SFNT `name` table (ID 5) and CI checks `font_version` against it; `head.fontRevision` is secondary | **§15.2 B1, B4**, §22 |
| **V2-r7** | Consistency corrections (D8 unchanged; O-7 still OPEN; P4-X1 still unauthorised): | |
| | **1** O-7 made consistent: `unknown_line` in the proposed enum (conditional on O-7), the mandatory no-print band at the locked line, validation, tests T-O7-1 to T-O7-8, and how the remaining Q1 sub-questions are handled | §11.3, §11.4, **§11.7 (new)**, §25 M6, §27 |
| | **2** U9: liner margins (D8) vs safe printable margins and keep-out width, which are owner-selected **layout inputs** (`physical.layout`, rationale, no D3 status), in F2, approved at P6, not P0 content; no values proposed | §9, §11.1, §11.3, §11.4, **§11.6 (new)**, §13, §14.3, §17, §18, §21.3, §22, §25 M27, §27 |
| | **3** Owner-baseline basis restricted to D8 keys and values (verification-only hash record; four eligibility classes; a new owner decision plus a reviewed code change needed for any other estimate) | §9.1, §11.4, **§11.8 (new)**, §14.2 to §14.4, §17, §18, §22 |
| | **4** Manual dimension "b" vs the D8 liner margins: compatibility question U10; evidence from TVS-E or P6; D8 unchanged | §8 table, **§8.1 (new)**, §25 M20, §27 |
| | **5** Header, "How to read" and Part III title include D8 | Header, How to read, Part III |
| **V2-r8** | Final corrections (D8, O-1, O-7's conditional status and all approvals unchanged; P4-X1 unauthorised): | |
| | **1** Layout-input lifecycle: select → save → F2 → TEST ONLY with the exact saved values → run with a layout snapshot → acceptance of the exact snapshot and F2; any later layout change needs a new run and acceptance | **§11.6**, §14.2, §14.4, §15, §15.1, §20.1 |
| | **2** O-7 meaning: only "unidentified feature, protected by a band"; no inference that it is not a fold, adhesive or attachment-related feature; ticks and frames outside the band; tests T-O7-9 and T-O7-10 | **§11.7**, §21.3, §27.3 |
| | **3** U10 split into manufacturer interpretation (TVS-E only) and operational compatibility (PT2, PT3, PT4, PT10); no compliance claim; owner risk acceptance **O-8** required if TVS-E does not clarify; discrepancy and evidence stored in the acceptance | **§8.1 (rewritten)**, §14.2 to §14.4, §20.1, §20.3, §27 |
| | **4** Final consistency review | **§27.4 (new)** |
| **V2-r9** | Clarifications (all decisions preserved; P4-X1 unauthorised; O-6 unchanged): | |
| | **1** PT6/PT13 contradiction resolved: item results FULL_PASS / PARTIAL / NOT_RUN / BLOCKED / FAIL / N/A; a server-derived run outcome; **limited acceptance** only with new OPEN decision **O-9**, with its certification scope and mandatory post-acceptance verification | **§20.1, §20.2 (rewritten)**, §20.3, §20.4, **§20.5 (new)**, §21.4, §14.2, §14.3, §15.3, §17, §18 |
| | **2** O-8 (and O-9) as separate affirmative owner risk-acceptance records (design approval, code registry, in-app record with scope, discrepancy, evidence, rationale, owner and timestamp); acceptances reference them; P6 validity depends on them; F-8 permission flag | §8.1, §14.1 to §14.4, **§20.6 (new)**, §27 |
| | **3** Rationale outside F2, but preserved immutably in the acceptance (`accepted_rationale`, `tested_rationale`) | **§11.6**, §14.2, §17 |
| | **4** Server-side binding: the server loads the saved snapshot and computes F2; link rows and runs store the server-derived `f2` and `layout_sha256`; client fingerprints are tokens only | **§11.6**, §14.2, §14.3 |
| | **5** Consistency review extended; P0/P6 blocker register | §27.4, **§27.5 (new)** |
| **V2-r10** | Owner approvals recorded and narrow clarifications (no other decision changed; P4-X1 unauthorised): | |
| | **1** **O-2 approved** (the visually closest font to the physical references, no identity claim; technical requirements kept; prerequisite B-10); **O-4 approved** (current stable desktop Chrome and Edge; other browsers refused); the version-change remainder split out as **O-10 (OPEN)**; **O-5 approved** (English-only labels for V1) | §15.1, §15.2 B2, B4, §15, §16, §17, §20.4, §22, §25, §27.1 (F-9), §27.3, §27.5 |
| | **2** O-9 controlled pilot: quarantine, individual inspection of all 20, inspector and recorder, stop, void and revalidate on failure, the limitation stays after success, the unverified long-text list | **§20.5, §20.5.1 (new)**, §14.3, §27.3, §27.5 |
| | **3** F-8 resolved: `tag_print_physical:accept` plus an explicit Admin-role (`is_superuser`) check for O-8, O-9 and pilot records; identity snapshots; no third code | **§20.6**, §14.3, §27.1 |
| | **4** Consistency review extended | §27.4 |
| **V2-r11** | Owner decisions recorded (2026-12-17) with the P5 implementation authorisation; D8, P2 hold and the P3/P4/P4a contracts unchanged: | |
| | **1** **O-3 approved:** PostgreSQL concurrency tests in CI; a provisional 5-second row-lock wait in the test configuration; transaction atomicity, `503 database_busy` and safe idempotent retries preserved | §15.3, §27.3 |
| | **2** **O-6 decided:** P4-X1 stays unauthorised, so full PT6/PT13 (B-7) is unavailable; the limited route (B-7L) is the only P6 route | §21.4, §27.3, §27.5 |
| | **3** **O-7 conditionally approved for P0:** `unknown_line` allowed, always protected by the no-print band; the remaining Q1 sub-questions stay mandatory for P6 | §11.4, §11.7, §27.3, §27.5 |
| | **4** **O-8 decided as a route:** no manufacturer-compliance assumption; a written TVS-E clarification is preferred; if unresolved, a separate recorded owner risk acceptance is required. No risk is accepted by this decision | §8.1, §20.6, §27.3 |
| | **5** **O-9 approved as a design capability only:** not an actual risk acceptance; each use needs the reduced-scope tests, the controlled 20-label pilot and a separate recorded owner approval | §20.5, §20.5.1, §20.6, §27.3 |
| | **6** **F-8 confirmed:** `tag_print_physical:accept` kept; server-side restriction of risk-decision records to the designated owner (the Admin role, §20.6) | §27.1 |
| | **7** F-3, F-5, F-6, Q1 to Q4 and O-10 stay OPEN; status, register and consistency review updated | Header, §22, §27.3 to §27.5 |

## How to read this document

| Part | Content | Status label |
|---|---|---|
| **I** | Owner decisions (fixed hardware, Q1 to Q7, **D1 to D8**; D8 = the owner-locked physical baseline) | **APPROVED** or **OPEN** |
| **II** | Verified facts: photo facts, manufacturer specifications, current code | **FACT** (each with its source) |
| **III** | Photo-estimated physical values, geometry, orientation | **D8 baseline** values: owner-locked, with provenance still *estimated* (never instrument-measured). Other values: **PROVISIONAL**. |
| **IV** | Proposed design: schema V2, provenance, P0/P6 architecture, gate, replay, permissions, UI, acceptance plans, code changes | **PROPOSAL**: needs separate implementation authorisation |
| **V** | Remaining on-site verification, unresolved questions, flagged conflicts, references | **OPEN** |

Source tags:

| Tag | Meaning |
|---|---|
| [PHOTO] | visible in the owner's photographs |
| [EST] | estimated from a photograph (pixel span × ruler scale) |
| [EST-V] | visual judgement or inferred from shape |
| [MANUAL] | official LP 46 Neo User Manual, Rev: A (body text identifies the SNBC BTP-U100t) |
| [STORE] | current TVS-E online listing |
| [BROCHURE] | LP 46 Neo Brochure V2 |
| [SCANNER] | official BS-i201s WL page and brochure |
| [CODE] | repository at `a42a28f` |
| [OWNER] | owner statement or decision |

Measurement confidence levels:

| Level | Meaning |
|---|---|
| **C1** | Confirmed by a clear ruler reading. |
| **C2** | Approximate visual measurement (photo estimate, scaled). |
| **C3** | Inferred from shape. |
| **C4** | Requires direct physical measurement. |

**No dimension in this document is C1.** Every photo-derived value keeps its C2 or C3 level. (r6) The §9 baseline values are **owner-locked under D8** for the current design stage. That is an approval, not a change of confidence level, so the earlier "C4 before use" requirement no longer applies to them (§9.1).

---

# Part I: Approved decisions (owner)

## 1. Fixed production hardware [OWNER: APPROVED, LOCKED]

| Asset | Model | Role | Confirmed by |
|---|---|---|---|
| Printer | **TVS LP 46 NEO** | development, preview and alignment testing, calibration, batch printing, production acceptance, all future Silvix printing | photo 5 sticker |
| Scanner | **TVS BS-i201s WL** | scanning tag QR codes to submit Tag Numbers into Silvix | photo 1 ID label |
| Tag stock | supplied jewellery rat-tail tag, nominal **100 × 15 mm** | the production media | photos 2 to 4 |

These are fixed. What remains open is only configuration and acceptance detail: Windows version, driver and version, port, direct thermal vs thermal transfer, ribbon, sensor position and detection method, scanner pairing and suffix, the nature of the ≈ 33.6 mm line (Q1), the safe area and margins, and the feed direction. (r6) The tag dimensions themselves are the owner-locked baseline (D8, §9).

## 2. Question register Q1 to Q7

| # | Topic | Status | Ruling / what remains |
|---|---|---|---|
| Q1 | Tag attachment and fold | **OPEN** (on site) | Do not assume a fold. Confirm: does the tail pass through or wrap around the item? Is the body folded onto itself? Are there two printable faces? Is there an adhesive area? Does the tail connect to a second part? Is the line at ≈ 33.6 mm a crease, fold, glue line or manufacturing mark? **Two-flag geometry is not final until answered.** (r6) The line's **location** (≈ 33.6 mm from the body's left edge) is part of the D8 locked baseline; its **nature** is still unknown and is not guessed. |
| Q2 | Origin of the existing tags | **OPEN** | Software, physical printer, configured tag size, driver vs native label application, and whether the old layout can be inspected. Not assumed to be the LP 46 NEO; the LP 46 NEO stays the production printer regardless. |
| Q3 | Media type | **OPEN** | Ribbon installed? Does the stock need a ribbon? Material and supplier? Liner detection features? Not inferred from appearance. |
| Q4 | Windows environment | **OPEN** | `winver` screenshot; driver name, version and provider; USB port assignment; printer properties and paper size (§24). No download or installation. |
| Q5 | Two-level confirmation | **APPROVED** | P0 measurement confirmation → TEST ONLY labels; P6 acceptance → real labels. Three-state gate, server-side (§15). |
| Q6 | Same user may enter and confirm | **APPROVED** | Allowed. Needs the dedicated permission, a full summary and an explicit acknowledgement. Entry and confirmation are separately timestamped and audited. No maker-checker. P6 is a separate stage and event. |
| Q7 | Settings schema V2, adjustable dimensions, minimum 10 mm height | **APPROVED** | Physical Tag Layout in Settings → Tag Print Configuration. Dimensions adjustable now and in future. 100 × 15 is never hard-coded. |

## 3. Closed decisions D1 to D8

| # | Decision | Ruling [OWNER] | Where it is designed |
|---|---|---|---|
| **D1** | Template changes vs P6 acceptance | **Approved with clarification.** Captions, displayed text, non-geometric styling, and the visibility of optional text fields (provided geometry and fit validation pass) do **not** need full re-acceptance. Tag or body dimensions, field positions, sizes or rotations, QR size, position, error level or quiet zone, margins, fold, feed direction, printer offsets, and anything else that can materially affect alignment, clipping or QR readability **invalidate** P6. The acceptance fingerprint holds only the physically relevant settings. | §13, §15.2 (fit validation), §17, §18 |
| **D2** | Consistency tolerances | **Provisional, not permanent:** body + tail ≈ tag length within **0.5 mm**; tag height + gap ≈ pitch within **0.5 mm**. Measure the pitch across several consecutive labels and divide by the number of intervals. Record the instrument and its accuracy. These are consistency checks only. Final tolerances are to be justified later from the actual method and stock variation. Photo estimates are never confirmed measurements. | §11.3, §11.4 |
| **D3** | Measurement provenance | **Approved.** Each measurement stores its status (**measured / estimated / unconfirmed**), value, unit, method, recording user and timestamp. Estimated or unconfirmed values never qualify for P0. No silent promotion from estimated to measured. *(r6: D8 lets explicitly owner-approved `estimated` values qualify through an owner-baseline P0 confirmation; the statuses and the no-promotion rule are unchanged; see F-7.)* | §11.2 |
| **D4** | Replay re-checks the gate | **Approved with clarification.** A replay re-checks authentication, permissions, P0, P6 and whether the original request's physical-layout fingerprint is still valid. If not: the stored response is not released; a clear conflict is returned; nothing new or modified is written; audit is preserved; a new request with a new key is required. If still valid: normal replay. | §16 |
| **D5** | Permissions | **Approved:** `tag_print_physical:confirm` (P0) and `tag_print_physical:accept` (P6). The same user may hold both; no maker-checker; separately audited. | §19 |
| **D6** | Backing paper wider than 110 mm | **Warning while editing, not a save error.** **P0 confirmation stays blocked** until the applicable LP 46 NEO limit is established. Keep media width, die-cut label width, roll width and maximum printable width distinct. Use the conservative manufacturer value; document the discrepancy. | §8, §11.4, **§11.5** (how a TVS-E resolution is represented), §14 |
| **D7** | Minimum printable area | **The generic 5 × 5 mm minimum is not approved.** Derive printable areas from confirmed geometry and margins; enforce field fit and overlap; keep the QR minimum provisional; verify the QR size and readability at P6 on the LP 46 NEO and BS-i201s WL; never claim readability from the browser preview. | §11.4, §15.2, §22 |
| **D8** (r6) | Physical-measurement baseline for the current tag stock | **Approved [OWNER, 2026-12-17]: LOCKED working baseline.** The §9 values are the owner-approved baseline for the current stock and this design: tag ≈ 100.7; feed height ≈ 15.0; liner ≈ 105.8; body ≈ 66 × 15; tail ≈ 34.4 × 2.8, centred; line at ≈ 33.6 from the body's left edge; liner margins ≈ 2.9 / ≈ 2.2; gap ≈ 3.1; pitch ≈ 18.1; corner radius ≈ 1 to 1.5. **No further measurement is required** to reopen or replace them during the current design stage. Their provenance stays **estimated (photo analysis)**, and owner approval is recorded separately. The application's P0 confirmation event has **not** occurred, and must still be recorded and audited. P6 remains mandatory. The **nature** of the ≈ 33.6 line is not part of this ruling (Q1 stays open). | §9, §9.1, §11.2, §11.4, §14, §17, §18 |

### 3.1 Standing decisions carried forward (unchanged)

- **MRP** = `products.sale_price` (₹0.00 prints; NULL suppressed) [OWNER, P4a].
- **Default template and field mappings** are unchanged (Design v5).
- **P2 Size capture remains on hold** [OWNER].
- **Physical dimensions stay adjustable.** 100 × 15 mm is a nominal value only and **never** a code default, constant or limit.
- **Owner-locked physical baseline (D8, r6):** the §9 values are data that the owner enters and approves at P0. They are not code defaults, and their provenance stays *estimated*.
- **Real printing stays blocked** until P0 and P6 are complete [OWNER].

---

# Part II: Verified facts

## 4. Photo facts [PHOTO]

| Photo | Facts | Not shown |
|---|---|---|
| 1. Scanner label | "BS-i201s WL", S/N "[removed from the repository copy]", "MADE IN CHINA", "IS13252(PART 1)/IEC 60950-1", "R-41112631", TVS logo, RoHS and WEEE marks | receiver, pairing, firmware, suffix |
| 2. Tag strip | ≥ 12 die-cut tags on one liner, **repeating along the liner** with the long dimension **across** it. Broad body with rounded corners; narrow tail from the body's right edge near mid-height to a rounded tip near the liner edge. Existing print in two blocks: "SMJ / QR / SILVER / Pcs:1 / Size:" and "8-digit number / Photo Frames / MRP:1500.00 / G.Wt:0.000". No marks, holes or notches on the liner front. Glossy reflections lower right. | liner back, core, roll, material |
| 3. Ruler along the tag | the tag lies above a steel mm/inch ruler; ticks resolvable (7.58 px/mm); glare between the 4 and 6 cm marks | tag edges are not on ruler ticks |
| 4. Ruler across the tag | ruler over a tag; the thin vertical line between the two print blocks is clearly visible; perspective changes the scale from ≈ 11.5 to ≈ 13 px/mm along the ruler | the line's nature |
| 5. Printer | sticker "TVS ELECTRONICS – LP 46 NEO – 6 ips Desktop Label Printer"; icons "203 DPI / 48 Characters per line", "6 ips (150mm/s)", "Print Head Life upto 30km", "Upto 300m / 1/2" & 1" Core Compatibility", "Movable Black Mark Sensor", "Interface USB"; POWER lit green, ERROR off, FEED button; cables at the rear | rating plate, serial, firmware, loaded media or ribbon, cable type |

## 5. Printer specifications: TVS LP 46 NEO

Manual references are section and appendix names in the 42-page manual. Page numbers were not captured and should be added when the manual is next opened. **Design value = conservative [MANUAL] value where sources conflict** [OWNER].

| Specification | Design value | Competing values (source) | Confidence |
|---|---|---|---|
| Identity | LP 46 NEO | sticker; [STORE]; [BROCHURE] SKU 3014410003; [MANUAL] body "BTP-U100t" (SNBC OEM) | high |
| Resolution | **203 dpi** (8 dots/mm; 1 dot ≈ 0.125 mm) | all sources; sticker | high |
| Print method | direct thermal **and** thermal transfer | [MANUAL] Appx 1.1; [STORE]; [BROCHURE] "Direct Thermal Transfer" (wording error) | high |
| **Max printable width** | **104 mm** | [MANUAL] Appx 1.1 = 104 · [STORE]/[BROCHURE] = 108 | **unresolved**; 104 = 832 dots, the usual 4" head; verify with the self-test |
| **Base paper (media) width**, die-cut label stock | **18 to 120 mm** | [MANUAL] Appx 1.2 "a" · [STORE]/[BROCHURE] 19 to 120 | medium |
| **Paper roll width** (max) | **110 mm** | [MANUAL] Appx 1.1 = 110 · [STORE] up to 120 | **unresolved** (see §8) |
| **Die-cut label width** | **18 to 118 mm** | [MANUAL] Appx 1.2 "c" | medium |
| Label-to-liner margin | b ≤ 1 mm | [MANUAL] Appx 1.2 | medium |
| **Min label height (feed)** | **10 mm** | [MANUAL] Appx 1.2 | medium |
| **Min gap** | **2 mm** | [MANUAL] Appx 1.2 | medium |
| Max label length | 300 mm | [MANUAL] self-test example | medium |
| Media types | continuous, die-cut label, black-mark, punched | [MANUAL]; [STORE] "Marked, Black Marked, Folding, notched" | medium |
| Thickness | 0.06 to 0.20 mm | all sources | high |
| Roll outside diameter (max) | **127 mm** | [MANUAL], [BROCHURE] 127 · [STORE] "27 mm" (typo) | high |
| Core inside diameter | 25 / 38 mm | all sources | high |
| Sensors | transmissive + reflective, **movable** | [MANUAL] §3.3; [BROCHURE]; sticker; [STORE] "removable" (wording) | high |
| Paper path | print line → sensor 43.2 mm; tear bar → print line 18.3 mm | [MANUAL] Appx 3 | medium |
| Calibration and diagnostics | FEED long-press: 1 flash self-test · 2 calibration · 3 serial defaults · 4 sensor waveform · 5 factory reset | [MANUAL] | medium |
| Ribbon | ≤ 300 m; width ≤ 110 [BROCHURE] / ≤ 100 [STORE]; core 25.4 [STORE]/[BROCHURE] / 12.5 [MANUAL] / "1/2" & 1"" sticker | conflicts; only relevant for thermal transfer | n/a |
| Interface | USB standard; RS-232 optional | [MANUAL] Appx 1.1 (USB 1.1); [BROCHURE] "USB 2.0"; [STORE] "USB / Serial"; sticker "USB" | USB high |
| Command language | BPLZ (ZPL-like) | [MANUAL] self-test | Silvix prints through the Windows driver |
| Windows driver | "BTP-U100t(BPLZ)", Setup.exe, ports COMx / USB00x; OS list ends at **Windows 10** | [MANUAL] driver chapter | Windows 11 not listed (Q4) |
| Driver adjustments | vertical / horizontal / tear-off (+/−) | [MANUAL] §3.4 | medium |
| Error LEDs | 2 head open · 3 paper end · 4 ribbon · 5 head temperature · 6 marks not found · 7 mark calibration | [MANUAL] | medium |

## 6. Scanner specifications: TVS BS-i201s WL

| Specification | Value | Source | Confidence |
|---|---|---|---|
| Model | BS-i201s WL, 2D wireless | [SCANNER]; photo 1 | confirmed |
| Imager | 640 × 480 | [SCANNER] brochure | medium |
| 2D | **QR**, Data Matrix, PDF417, Aztec, MaxiCode, Micro QR, Micro PDF417, Han Xin | [SCANNER] | high |
| 1D | EAN/UPC, Code 39/93/128 and others | [SCANNER] | high |
| Resolution | ≥ 5 mil | [SCANNER] | medium |
| QR depth of field | 25 to 240 mm **at 20 mil** (0.508 mm module) | [SCANNER] | high, for that module size |
| Angles | yaw / pitch ±55°, rotation 360° | [SCANNER] | medium |
| Interface | **USB-HID** keyboard emulation | [SCANNER] | high |
| Wireless | **2.4 GHz with a dedicated USB receiver** (one-to-one) or BLE 4.0 | [SCANNER] | high |
| Range | 30 to 50 m (specification) / "40 m line of sight" (features) | [SCANNER] | the same claim in two wordings |
| Offline / inventory mode | 512,000 characters | [SCANNER] | must be off in the shop |
| Battery | 1400 mAh; ≈ 6 h; charge ≈ 3.5 h; 5 V | [SCANNER] | medium |
| **Suffix (Enter / Tab / none), keyboard layout, pairing procedure** | **not published** | n/a | C4 (physical test) |

## 7. Current code facts relevant to the design [CODE]

| Area | Fact at `a42a28f` |
|---|---|
| Config storage | `tag_print_config_versions`: append-only (triggers); `config_schema` integer `CHECK >= 1`; `config` JSON; `config_sha256`; `version = base_version + 1` |
| Config model | `catalog.TagPrintConfig.config_schema: Literal[1]`, `CONFIG_SCHEMA = 1`. `Physical`: `label_width_mm`, `label_height_mm`, `flag_split_mm`, `gap_mm` (nullable) and `offset_x_mm` / `offset_y_mm` (±5). `label_size_known()`. `PROVISIONAL_PHYSICAL_LIMITS`. `QR_MIN_SIDE_MM_PROVISIONAL = 8.0`, not enforced. |
| Template | 13 fields. `BoxField`: enabled, flag (left/right), x/y/w/h as % of the flag (1 dp), rotation. `QrField`: `error_level`. `TextField`: caption, font (sans/serif/mono), size_pt (4 to 24), bold, italic, align. Overlap is a **save warning** (`fields_overlap`), not an error. |
| Save / defaults | `service.save` inserts a new version and records `record_audit`. Restore Defaults (`with_default_template`) keeps shop and physical. Restore and Discard write nothing. |
| Print gate | `printing._configured`: 409 `tag_print_not_configured` unless `label_size_known()`, then 409 `config_version_stale`. Test labels use the same gate. |
| Idempotency | `_run` → `_replay(session, key, req_hash, user)`: same key + another user or body → `request_key_reused`. Then the current label-level permissions are re-checked. Then `{**rec.response, "replayed": True}`. `_replay` runs before `accept()` and again under the row locks inside `accept()`. Refusals roll back; nothing is written; the key stays bound to its original row (unique `request_key`). |
| Request rows | `tag_print_requests` (append-only): key, hash, kind, config_version, config_sha256, user, time, reason, count, `response` (with the `layout` snapshot `{template, physical}`). Label rows in `tag_print_log`. |
| Permissions | `tag_print_settings:manage`, `tag_print:print`, `tag_print:reprint`, `tag_print_log:read` (`app/rbac/permissions.py`). Preview needs manage **and** `inventory:read`. |
| Scanner entry | `FindAssetPage.tsx` submits on `onPressEnter`; `AddSalePage.tsx` `Input.Search` `onSearch` (Enter). |

---

# Part III: Photo-estimated values (D8 owner-locked baseline; provenance remains *estimated*) and orientation

## 8. The width concepts, kept distinct [D6]

| Concept | What it is | This stock [EST] | Applicable LP 46 NEO limit | Conservative value used | Discrepancy |
|---|---|---|---|---|---|
| **Backing-paper / media width** | the liner travelling through the printer | ≈ 105.8 | base paper 18 to 120 [MANUAL Appx 1.2]; 19 to 120 [STORE] | 18 to 120 for *saving*; see roll width for confirmation | 18 vs 19 minimum (immaterial) |
| **Roll width** | the wound width of the supplied roll = the liner width for this stock | ≈ 105.8 | **max 110** [MANUAL Appx 1.1]; up to 120 [STORE] | **110** for P0 confirmation | **unresolved** 110 vs 120 |
| **Die-cut label width** | the complete tag (body + tail) across the head | ≈ 100.7 (nominal 100) | 18 to 118 [MANUAL Appx 1.2] | 18 to 118 | none known |
| **Maximum printable width** | the span the print head can mark | needed: safe region of the body ≈ < 66 | **104** [MANUAL Appx 1.1]; 108 [STORE]/[BROCHURE] | **104** | **unresolved** 104 vs 108 |
| *(Feed-direction label length)* | the tag height in the direction of travel | ≈ 15.0 | **≥ 10** [MANUAL Appx 1.2] | 10 | none |

- The 10 mm minimum applies **only** to the feed-direction height. It is never a width limit. The cross-head minimum is 18 mm.
- The 110 mm figure is the **roll width** limit. It does **not** apply to the die-cut label width (118) or to the printable width (104).
- For this stock all values are within the conservative limits. The 110 vs 120 and 104 vs 108 discrepancies are documented and **should be put to TVS-E** (a shop action).
- How a TVS-E answer would be recorded and used, without editing a hard-coded threshold, is specified in **§11.5**. Until such a resolution is recorded, **110 mm (roll width) and 104 mm (printable width) remain the effective maxima.**

### 8.1 Manual dimension "b" vs the D8 liner margins (r7, r8; U10)

| | Value | Source |
|---|---|---|
| Manual, Appx 1.2 | label-to-liner margin **b ≤ 1 mm** | [MANUAL], as recorded in §5 |
| D8 baseline | liner margins ≈ **2.9** (body side) and ≈ **2.2** (tail side) | [OWNER] D8 (photo-estimated provenance) |

The D8 values are **not** changed under any outcome. This document does **not** interpret what "b" means.

**Two independent outcomes (r8):**

| Outcome | Question | Accepted evidence | What it does *not* establish |
|---|---|---|---|
| **U10-A: manufacturer interpretation** | What exactly does the manual's "b ≤ 1 mm" refer to (edges, direction, per side or total, requirement or typical value)? Are 2.2 to 2.9 mm liner margins within TVS-E's specification for the LP 46 NEO? | **A written TVS-E clarification only** (M20), recorded with its reference, date and verbatim statement | nothing about this unit's actual feeding |
| **U10-B: operational compatibility** | Does the supplied stock feed, register and print acceptably on this LP 46 NEO? | P6 tests **PT2** (feed and sensor), **PT3** and **PT4** (alignment and skew), **PT10** (print quality at the edges), passed and recorded | the manufacturer's definition of "b", or compliance with the manual |

**Rules:**
- Passing PT2, PT3, PT4 and PT10 proves U10-B only. **It is never presented as manufacturer compliance.** The P6 record, UI and audit say "operationally compatible on this unit; manufacturer specification discrepancy unresolved" unless U10-A has been resolved.
- **If TVS-E clarifies** that the margins are within specification, or that "b" refers to a different dimension, U10-A is resolved. Its evidence is recorded with the acceptance, and P6 acceptance proceeds on U10-B as normal.
- **If TVS-E does not clarify**, or clarifies that the stock is outside specification:
  - the discrepancy stays **explicitly unresolved**, and no manufacturer compliance is claimed anywhere;
  - **P6 acceptance is blocked** unless an **active O-8 owner risk-acceptance record** exists (§20.6). (r11) O-8 is approved as a design route only (§27.3): no manufacturer-compliance assumption is made, the written TVS-E clarification is preferred, and if it is unavailable the risk is accepted only by a separate, affirmative owner record in the application. It is **never inferred** from a P6 acceptance;
  - the O-8 record holds the exact discrepancy, the U10-B evidence (run and PT2, PT3, PT4, PT10 item records), the scope (printer model, serial, firmware; D8 stock), the rationale, the acknowledgement, the approving owner and the timestamp. The acceptance **references** it by id (`risk_acceptance_ids`), and its `spec_discrepancies` entry links to it (r9);
- Like D8, O-8 can only be recorded if it is listed in a reviewed code record of approved owner risk acceptances (`OWNER_RISK_ACCEPTANCES`). It is added only after the owner approves it, and **no runtime action can create one** (§20.6).
- **Gate effect:** U10 is **not** a P0 blocker. D6-type blockers apply only to the roll width and the print width. **P6 acceptance requires U10-B passed, plus either U10-A resolved or O-8 approved.**

## 9. Final measurement register (r6: owner-locked baseline, D8)

| Item | Recorded value | Provenance (D3; unchanged) | Confidence (unchanged) | Owner baseline (D8, r6) | Further verification |
|---|---|---|---|---|---|
| Production printer | TVS LP 46 NEO | FACT | confirmed from photo | fixed hardware | driver and physical setup |
| Production scanner | TVS BS-i201s WL | FACT | confirmed from photo | fixed hardware | receiver, pairing, Enter suffix |
| Production tag stock | supplied jewellery rat-tail tag | FACT | confirmed from photos | fixed stock | material (Q3) |
| Tag nominal size | 100 × 15 mm | OWNER (nominal) | owner-provided | description only; **never a code default** | none |
| Complete tag length (across head) | ≈ 100.7 mm | estimated (photo analysis) | C2 | **LOCKED** | not required in the current design stage |
| Tag height (feed) | ≈ 15.0 mm | estimated (photo analysis) | C2 | **LOCKED** | not required |
| Backing-paper (media / roll) width | ≈ 105.8 mm | estimated (photo analysis) | C2 | **LOCKED** | not required |
| Liner margin, body side / tail side | ≈ 2.9 / ≈ 2.2 mm | estimated (photo analysis) | C2 | **LOCKED** | not required |
| Broad body | ≈ 66 × 15 mm (length ≈ 66.0, pixel span 66.2; height ≈ 15.0) | estimated (photo analysis) | C2 | **LOCKED** | not required |
| Narrow tail | ≈ 34.4 × 2.8 mm, centred | estimated (photo analysis) | C2 | **LOCKED** | not required |
| Line on the body | ≈ 33.6 mm from the body's left edge | estimated (inferred) | C3 | **location LOCKED; nature OPEN (Q1)** | Q1 only: fold, crease, glue line or print boundary (no re-measurement) |
| Corner radius | ≈ 1 to 1.5 mm | estimated (photo analysis) | C3 | **LOCKED (as a range)** | not required |
| Label gap | ≈ 3.1 mm | estimated (photo analysis) | C2 | **LOCKED** | not required |
| Label pitch | ≈ 18.1 mm | estimated (photo analysis) | C2 | **LOCKED** | not required |
| Existing QR side (reference tags) | ≈ 7.9 mm | estimated | C2 | not part of the baseline (reference only) | none |
| Safe printable margins inside the body; no-print keep-out width | not decided | n/a (not a measurement) | n/a | **not part of the baseline**: owner-selected **layout inputs** (§11.6), verified at P6 | P6 (PT5, PT6) |
| Printer resolution | 203 dpi | FACT (sticker, manual) | high | n/a | self-test page |
| Printer max printable width | 104 (manual) / 108 (store) | FACT (conflicting) | unresolved | n/a | self-test page dot count; TVS-E |
| Printer interface | USB (sticker) | FACT | photo | n/a | actual cable and port (W4) |
| Media type (direct thermal / thermal transfer) | unknown | n/a | not established | n/a | ribbon check, supplier |
| Liner detection features | none on the front | FACT (front only) | photo | n/a | inspect the back |
| Printer driver | unknown | n/a | not established | n/a | W2 to W5 |
| Scanner QR support | supported | FACT (manufacturer) | high | n/a | physical scan tests |
| Scanner suffix | unknown | n/a | not published | n/a | S7 |

"Not required" means not required to keep, reopen or replace these values during the current design stage (D8). A later instrument measurement remains possible; it is handled as described in §9.1.

Photo method (for traceability; unchanged): read-only pixel analysis.
- Photo 3 at 7.58 px/mm: Fourier fit of the mm ticks, three bands agreeing at 7.57 to 7.59.
- Photo 4 at ≈ 11.5 px/mm near the tag.
- Error sources: ruler thickness (parallax), edges not on ticks, glare, perspective. Expected error ≈ ±1 to 2 mm (±3 %). This is an estimate of the photo method's error, **not an established instrument accuracy**.

### 9.1 How the owner-locked baseline is represented (D8, r6)

**Two separate attributes, never merged:**

| Attribute | What it says | Where it lives | For the baseline values |
|---|---|---|---|
| **Measurement provenance** (D3) | *how* a value was obtained | each measurement object (§11.2), hashed in F1e | `status: "estimated"`; `method.instrument: "photo_estimate"`; `method.accuracy_mm: null` (not established); `samples_mm`, `span_mm`, `intervals`: null; `method.note`: "owner-locked baseline (D8); photo analysis of owner photos; method error estimate ±1 to 2 mm (±3 %)" |
| **Owner approval** (D8) | *that the owner approves* these values for use | the P0 confirmation row (`basis = "owner_baseline"`, `estimated_keys`), its acknowledgement and its audit event (§14) | recorded only when the owner confirms P0 in the application |

Rules:
- **No promotion.** Approval never changes `status`, `instrument`, `accuracy_mm` or the confidence level. The baseline values stay `estimated`, C2 or C3, and are never shown or stored as `measured` or C1.
- **No accuracy claim.** `accuracy_mm` stays null. The photo-method error estimate is kept as a note, not as an instrument accuracy.
- **Not a code default.** The baseline is **data**: the owner enters it in Settings → Tag Print Configuration (nothing is pre-filled; Q7). No baseline value, and no 100 × 15, appears as a constant, default or limit in code.
- **Restricted to D8 (r7).** The owner-baseline basis accepts only the D8 keys at exactly the D8 values (§11.8). It is not a general way to approve estimates.
- **Values as recorded.** They are entered exactly as listed in §9 (2 dp where shown). Nothing is recalculated or made more precise. The corner radius is entered as the range 1 to 1.5 (§11.2 `value_range_mm`), and the tail as `tail_alignment: "centred"` (§11.3), so no offset number is invented.
- **D2 consistency** (arithmetic on the recorded values only; provisional 0.5 mm tolerance):
  - body + tail = 66.0 + 34.4 = 100.4 vs tag 100.7 → 0.3 mm, passes;
  - height + gap = 15.0 + 3.1 = 18.1 vs pitch 18.1 → 0.0 mm, passes;
  - liner = 2.9 + 100.7 + 2.2 = 105.8 vs 105.8 → consistent.

  D2's "record the instrument and its accuracy" is satisfied by recording `photo_estimate` with accuracy not established. The pitch was not measured over several intervals (`span_mm` and `intervals` are null). D8 accepts it as an estimate, and D2's multi-interval method applies to any future measurement.
- **D6:** liner ≈ 105.8 ≤ 110 effective maximum, so no limit resolution is needed.
- **No application event has occurred.** The owner's ruling is recorded in this document. In the application it takes effect only when the owner, holding `tag_print_physical:confirm`, records a P0 confirmation with `basis = "owner_baseline"`. That confirmation is audited like every other (§14.4).
- **P6 stays mandatory** before real inventory printing (Q5, §15).
- **Later changes** (dimensions stay adjustable, Q7):
  - an instrument measurement giving the **same** value is an evidence-only change: P0 must be re-confirmed as an evidence replacement, and P6 continues (§14.1);
  - a **different** value changes F1v, which needs a new P0 lineage and a new P6;
  - neither is required by D8.

## 10. Dimensioned geometry diagram (not to scale; values are the D8 owner-locked baseline, provenance [EST] / [EST-V]; r6)

```
 X = across the print head                                        Y = feed direction ↓
 │◄─────────────────────── backing paper / media / roll width ≈ 105.8 ───────────────────────────►│
 │  ░░░░░░░░░░░░░░░░░░░░░░░░░░ gap ≈ 3.1 (liner only) ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
 │  ╭──────────────────────────────┊──────────────────────────────╮                               │ ▲
 │  │ ┌ safe region (unknown) ┐    ┊    ┌ safe region (unknown) ┐ │                               │ │
 │  │ │ print block 1         │  keep-   │ print block 2         │ ╰──────────────────────────╮    │ │ height
 │  │ │ (QR, shop, purity…)   │  out?    │ (Tag No., MRP…)       │ ╭──────────────────────────╯    │ │ ≈ 15.0
 │  │ └───────────────────────┘    ┊    └───────────────────────┘ │ ◄─ tail ≈ 34.4 × 2.8 ─►       │ │
 │  ╰──────────────────────────────┊──────────────────────────────╯   NOT PRINTABLE (centred)     │ ▼
 │  ◄── ≈ 33.6 (C3: what is it?) ─►┊                                                              │
 │  ◄────────────── broad body ≈ 66.0 ─────────────────────────────►                               │
 │  ◄──────────────────── complete die-cut tag ≈ 100.7 (nominal 100) ───────────────────────────► │
 │◄►≈ 2.9                                                                                   ≈ 2.2◄►│
 │  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░ gap ≈ 3.1 ░░░░░  pitch ≈ 18.1 (leading edge → leading edge) ░░░░ │
   ┊ fold / crease / glue line / mark? (Q1)     ╭╮╰╯ corners ≈ 1–1.5 (C3)
   Head: printable width 104 (conservative) across X. Only the body's safe regions are printable.
   Transmissive sensor: under the BODY band (≈ 3–69 mm from the body-side liner edge), never the tail band.
```

**Orientation.** Orientation A (≈ 100 across the head, ≈ 15 in feed) is **required** for this stock on this printer. Orientation B (15 across the head) is impossible, because:
- the tags are laid side by side along the liner [PHOTO];
- 15 mm is below the 18 mm minimum media and label *width* [MANUAL]. (The 10 mm minimum is a *height* rule and does not apply here.)

Orientation A is the working orientation. It is finally approved only by P6.

| Orientation A check | Limit (conservative) | Stock [EST] | Result |
|---|---|---|---|
| Media / roll width | ≤ 110 (roll, for P0) / 18 to 120 (media) | ≈ 105.8 | ✓ provisional |
| Die-cut label width | 18 to 118 | ≈ 100.7 | ✓ |
| Printable need | ≤ 104 | body ≈ 66 | ✓ |
| Feed height | ≥ 10 | ≈ 15.0 | ✓ |
| Gap | ≥ 2 | ≈ 3.1 | ✓ (≈ 1.1 mm headroom) |
| Liner margin | b ≤ 1 [MANUAL] | ≈ 2.2 to 2.9 (D8) | ⚠ Whether "b" is the same dimension is unresolved: **U10, §8.1**. D8 is unchanged. |

---

# Part IV: Proposed design (PROPOSAL: needs separate implementation authorisation)

## 11. Settings schema V2 with per-measurement provenance

### 11.1 Principles
- **Printer axes:** X = across the head, Y = feed. All geometry uses these axes, so the schema describes *any* tag. 100 × 15 is only data.
- **Nothing is pre-filled.** Unknown means `null`.
- **Template structure unchanged.** Boxes remain percentages of a flag. In V2 a *flag* is that flag's **safe printable region**, derived from the geometry, so no box can reach a margin, the fold keep-out or the tail.
- **Four blocks with different invalidation effects** (r7):
  - `physical.geometry` (stock dimensions): P0 and P6;
  - `physical.layout` (owner-selected margins and keep-out, §11.6): P6;
  - `physical.printer`: P6;
  - template placement subset: P6 (D1).

### 11.2 Measurement object (D3)

Every measured quantity is stored as:

```jsonc
{
  "value_mm": 100.7,                 // number, 2 dp; null = unknown
  "unit": "mm",                      // fixed literal; stored explicitly
  "status": "measured",              // "measured" | "estimated" | "unconfirmed"
  "method": {
    "instrument": "digital_calliper", // "digital_calliper" | "vernier_calliper" | "steel_ruler" | "tape" | "photo_estimate" | "other"
    "accuracy_mm": 0.02,             // instrument accuracy if known, else null
    "samples_mm": [100.68, 100.72, 100.70],  // individual readings (optional, recommended ≥ 3)
    "span_mm": null, "intervals": null,      // multi-interval measurement (used by pitch)
    "note": "3 tags, flat on liner"
  },
  "recorded_by_user_id": 7,          // server-stamped
  "recorded_at": "2026-12-20T10:31:00Z"     // server-stamped
}
```

Rules:
- `status = "measured"` requires a `method.instrument` other than `photo_estimate`. A photo estimate can only ever be `estimated`.
- `status = "unconfirmed"` means a value exists but its provenance was never stated (e.g. carried over from V1, §12). It never counts as measured.
- **No silent promotion.** The server never changes a status. Changing `estimated` → `measured` is an explicit user edit, and it requires a measured-type instrument. The UI cannot auto-convert.
- `recorded_by_user_id` / `recorded_at` are **set by the server** whenever the value, status or method differs from the previous version's measurement; otherwise they are carried forward. Client-supplied stamps are ignored.
- **Value range (r6).** An `estimated` measurement may give `value_range_mm: [min, max]` instead of `value_mm`; it is used for the corner radius baseline (1 to 1.5). The range is hashed in F1v like a value. Geometry derivation uses the **upper bound** wherever a larger value is the conservative choice (corner keep-out). A `measured` value always uses `value_mm`.
- **Owner approval is not provenance (r6, D8).** The measurement object never records approval. Owner approval of estimated values lives only in the P0 confirmation (`basis = "owner_baseline"`, §14.2) and its audit event.
- **Pitch** (D2): when `method.span_mm` and `method.intervals` are given, the server derives `value_mm = round(span_mm / intervals, 2)` and refuses a differing value. Fewer than 5 intervals → warning "measure across more labels".
- **Value derived from the readings (r3, R2).** When `samples_mm` is present, the server derives `value_mm = round(mean(samples_mm), 2)` and refuses a differing typed value. The value can therefore never silently diverge from its own evidence. A spread (max − min) larger than the provisional D2 tolerance gives a warning, recorded as stock-variation evidence for the later tolerance justification.

**Which provenance fields affect P0 validity (r3, R2)**

| Field | Class | Effect of a change |
|---|---|---|
| `value_mm`, `unit` | **physical value** → hashed in **F1v** and F1e | P0 and P6 invalid (output may change) |
| `status` | **evidence** → hashed in **F1e** | P0 invalid (`measured` → `estimated` / `unconfirmed` also blocks re-confirmation) |
| `method.instrument` | **evidence** → F1e | P0 invalid: the confirmation attested to measurement with a specific instrument |
| `method.accuracy_mm` | **evidence** → F1e | P0 invalid: a worse or unknown accuracy may no longer support the value |
| `method.samples_mm` (order-normalised: sorted) | **evidence** → F1e | P0 invalid: different readings mean different evidence, even if the mean is unchanged |
| `method.span_mm`, `method.intervals` | **evidence** → F1e | P0 invalid |
| `method.note` | **audit only** | none; recorded and audited |
| `recorded_by_user_id`, `recorded_at` | **audit only** (server stamps) | none; they change only when a hashed field or the note changes |

Every material change to the measurement evidence therefore ends the P0 confirmation and requires a new acknowledgement (Q6: the same user may give it). **An evidence-only change leaves the physical output unchanged, so it does not force P6 to be repeated.** P6 is bound to F1v, not F1e (§14.1).

### 11.3 Stored V2 shape

```jsonc
{
  "schema": 2,
  "template": { "fields": { "...": "identical structure to V1" } },
  "shop": { "shop_code": "…" },
  "physical": {
    "geometry": {
      "tail_direction": null,          // "+x" | "-x" | "+y" | "-y" | "none" | null
      "liner_width_mm": null,          // measurement objects (§11.2) or null
      "body_offset_x_mm": null,        // liner's body-side edge → body's left edge
      "tag_width_mm": null,            // complete die-cut tag, X (body + tail in orientation A)
      "tag_height_mm": null,           // complete die-cut tag, Y (feed)
      "body_width_mm": null,
      "body_height_mm": null,
      "tail_length_mm": null, "tail_width_mm": null, "tail_offset_mm": null,
      "tail_alignment": null,          // r6: "centred" | "offset" | null; "centred" ⇒ tail_offset_mm is null and derived as (body height − tail width) / 2
      "corner_radius_mm": null,
      "flag_split_mm": null,           // flag boundary, measured FROM THE BODY'S LEFT EDGE
      "split_kind": null,              // "fold" | "print_boundary" | "unknown_line" (only if O-7 is approved; §11.7) | null  (Q1)
      // r7: the margins and keep-out moved to physical.layout (§11.6): they are layout inputs, not stock dimensions
      "gap_mm": null,
      "pitch_mm": null
    },
    "layout": {                        // r7: owner-selected layout inputs (§11.6), not measurements
      "margin_left_mm": null, "margin_right_mm": null, "margin_top_mm": null, "margin_bottom_mm": null,
      "keepout_width_mm": null
    },
    "printer": {
      "printer_serial": null,          // r3: the LP 46 NEO unit's serial (rating plate / self-test); a different unit invalidates P6
      "printer_model": null,           // r5: as on the rating plate; must equal "TVS LP 46 NEO" (fixed hardware); scopes §11.5
      "printer_firmware": null,        // r5: firmware string from the self-test page; scopes §11.5; a change invalidates P6 (F2)
      "media_detection": null,         // "gap" | "black_mark" | "continuous" | null
      "print_method": null,            // "direct_thermal" | "thermal_transfer" | null
      "sensor_position_mm": null,      // measurement object: sensor from the body-side liner edge
      "page_basis": null,              // "tag" | "liner": what @page describes (set during P6)
      "print_rotation_deg": null,      // 0 | 180 (set during P6)
      "min_legible_pt": null,          // r3: smallest legible text size proven at P6 (null = unproven)
      "min_qr_module_dots": null,      // r3: smallest QR module (printer dots) read reliably at P6
      "offset_x_mm": 0.0, "offset_y_mm": 0.0   // ±5; meaning unchanged from V1
    }
  }
}
```

### 11.4 Validation

Validation runs on values that are present; blanks are allowed while editing. **Save errors** (422 with `field_errors` by dotted path) block saving. **Save warnings** do not. **Confirmation blockers** apply only to `POST …/confirmations` (§15).

| Rule | Save | P0 confirmation | Source / reason |
|---|---|---|---|
| Lengths finite, ≥ 0, ≤ 2 dp, unit "mm" | error | n/a | V1 practice |
| `liner_width` outside 18 to 120 | error | blocked | [MANUAL] Appx 1.2 media width |
| **`liner_width` > effective roll-width maximum** (110 by default; §11.5) | **warning** "exceeds the effective maximum roll width (110 mm, LP 46 NEO manual Appx 1.1); confirmation is blocked unless a documented TVS-E limit resolution applies" | **blocked** unless an active limit resolution (§11.5) covers the value | **D6**; [MANUAL] Appx 1.1 roll width |
| Cross-head tag dimension outside 18 to 118 | error | blocked | [MANUAL] Appx 1.2 die-cut label width |
| **Feed-direction tag height < 10** or > 300 | error "Tag height in the feed direction must be at least 10 mm (TVS LP 46 NEO)" | blocked | [MANUAL] Appx 1.2; self-test maximum |
| `gap < 2` when `media_detection = gap` | error | blocked | [MANUAL] Appx 1.2 |
| `body_offset_x + tag_width > liner_width` | error | blocked | geometry |
| Body larger than tag | error | blocked | geometry |
| **Safe printable span across X > effective printable-width maximum** (104 by default; §11.5) | error ("exceeds 104 mm, the LP 46 NEO manual's maximum print width") | blocked | [MANUAL] Appx 1.1, conservative over 108; raisable only by a §11.5 resolution |
| Tail inconsistent with direction (`none` ⇒ tail fields null; tail wider than the body cross-dimension; tail offset + width outside the body) | error | blocked | geometry |
| **body + tail vs tag length differ by > 0.5** (along the tail axis) | **warning** | **blocked** | **D2**, provisional consistency tolerance `CONSISTENCY_TOLERANCE_MM_PROVISIONAL = 0.5` |
| **tag height + gap vs pitch differ by > 0.5** | **warning** | **blocked** | **D2**, same provisional constant |
| Split, keep-out and margins leave a non-positive region on either flag | error | n/a (r7: layout inputs are not P0 content) | geometry and layout (no generic minimum area: **D7**); a **print blocker** (`tag_print_layout_invalid`), TEST ONLY included |
| Enabled template boxes overlap (on the derived safe regions) | warning (Design v5, unchanged) | n/a | the print gate blocks this (§15.2) |
| QR box not square in mm on the derived flag | warning | n/a | QR modules must be square |
| QR side below the provisional minimum 8.0 mm | warning only, **not enforced** (D7) | n/a | the final minimum comes from P6 |
| Any required measurement null or `unconfirmed`; or `estimated` when the confirmation basis is not `owner_baseline` | n/a | **blocked** (field-level list) | **D3**; **D8** (r6; restricted to D8 keys and values in r7, §11.8) |
| (r6) Confirmation basis `owner_baseline` without the owner-baseline acknowledgement | n/a | **blocked** | D8 |
| `split_kind` null (Q1 unanswered) | n/a | **blocked** (r11: O-7 is conditionally approved, so `unknown_line` with its no-print band is the alternative to a Q1 answer, §11.7) | Q1 |
| (r7) Any `estimated` key not matching the D8 decision record | n/a | **blocked** (`estimate_not_owner_approved`) | D8 restriction, §11.8 |
| Offsets within ±5 | error | n/a | V1 (Design v5 C-8) |
| `sensor_position` over the tail band or a liner margin | warning | n/a | §23 |

- **Required for P0:** every **geometry** field except `corner_radius_mm` (optional), `tail_offset_mm` when `tail_alignment = "centred"` (r6), and the tail fields when `tail_direction = none`. (r7) **Layout inputs are not P0 content**; they are required for any printing (§11.6).
- (r6, r7) The margins and the keep-out are **layout inputs, not stock dimensions**. They are represented in `physical.layout` (§11.6), fingerprinted in F2 and verified at P6. U9 is resolved; their values are not yet decided.
- The D2 tolerances are named **provisional** constants, not permanent acceptance rules. Final tolerances are to be justified from the instrument accuracy and the observed stock variation recorded at P0 and P6, then approved separately.

### 11.5 Manufacturer-limit register and documented limit resolutions (r3, R1; D6; r5 scope and precedence)

**Problem fixed.** r2 hard-blocked P0 confirmation above 110 mm, while D6 says "blocked *until TVS-E establishes the applicable limit*". The system therefore needs a way to represent a manufacturer-confirmed limit without anyone editing a hard-coded number.

**A. The limit register (code; reviewed like any code change).** Each hardware limit is a code entry with:

| Field | Meaning |
|---|---|
| `key` | e.g. `roll_width_max_mm` |
| `conservative_mm` | the default effective value: the manual value chosen under D6 |
| `published_ceiling_mm` | the highest value any official TVS-E source publishes |
| `sources` | documents and sections |
| `relaxable` | whether a resolution may raise the value at all |

Initial entries:

| key | conservative (effective by default) | published ceiling | sources | relaxable |
|---|---|---|---|---|
| `roll_width_max_mm` | **110** | 120 | [MANUAL] Appx 1.1 (110) vs [STORE] (120) | yes, up to 120 |
| `print_width_max_mm` | **104** | 108 | [MANUAL] Appx 1.1 (104) vs [STORE] / [BROCHURE] (108) | yes, up to 108 |
| `media_width_min_mm` / `media_width_max_mm` | 18 / 120 | 18 / 120 | [MANUAL] Appx 1.2 | no (no conflict) |
| `label_width_min_mm` / `label_width_max_mm` | 18 / 118 | n/a | [MANUAL] Appx 1.2 | no |
| `label_height_min_mm` | 10 | n/a | [MANUAL] Appx 1.2 | no |
| `gap_min_mm` | 2 | n/a | [MANUAL] Appx 1.2 | no |

Rules:
- A resolution can never exceed `published_ceiling_mm`. Going beyond it needs a reviewed code change, with the evidence cited in the source.
- (r5) A resolution may also **tighten** a limit below its conservative value when a TVS-E statement for this unit is stricter. Tightening is always safe, so it is data, not a code change. The value must be > 0 and must not contradict the non-relaxable limits (e.g. a roll width ≥ `media_width_min_mm`).

**B. Limit resolution (data; append-only).** Table `tag_print_hardware_limit_resolutions`:

| Column | Notes |
|---|---|
| `id` | PK |
| `limit_key` | must be `relaxable` |
| `resolved_value_mm` | 0 < value ≤ published ceiling; it may be below the conservative value (a tightening; r5) |
| `printer_model` | must be "TVS LP 46 NEO"; matched against `physical.printer.printer_model` (r5) |
| `printer_serial` | the shop unit's serial (from the rating plate or self-test) |
| `firmware_scope` | (r5) `{"kind": "listed", "versions": [...]}` (default) or `{"kind": "all_firmware"}` (only with an explicit statement; B2) |
| `statement_date` | (r5) the TVS-E statement date, copied from the evidence; used for precedence (B2) |
| `evidence` | JSON: `{source: "TVS-E written confirmation", reference (ticket/email id), date, tvs_contact_role, statement (verbatim, ≤ 1000 chars), applies_to (model/serial/firmware scope), document_location (where the shop keeps the original)}` |
| `approved_by_user_id`, `approved_at` | |
| `acknowledgement` | "I have the written TVS-E confirmation quoted above for this printer" |

- Revocation is via the general revocation table (§14.2), with a reason.
- **Effective limit:** see B2 (r5). It replaces r3's "highest value among active resolutions for the serial".

**B2. Applicability, firmware and precedence (r5)**

*Applicability.* A resolution R **applies** to the current configuration only if **all** of the following hold:
1. `R.printer_model` = `physical.printer.printer_model` = "TVS LP 46 NEO";
2. `R.printer_serial` = `physical.printer.printer_serial`, compared exactly after trimming surrounding whitespace;
3. the firmware scope matches:
   - `R.firmware_scope = {"kind": "listed", "versions": [...]}` and `physical.printer.printer_firmware` is one of the listed strings (exact, after trimming); **or**
   - `R.firmware_scope = {"kind": "all_firmware"}`. This is allowed only if the verbatim TVS-E statement explicitly says the limit applies regardless of firmware, and the recorder ticks a separate acknowledgement saying so. The default is `listed`.

If the printer model, serial or firmware in the configuration is null, **no resolution applies**.

*Precedence.* For each `(limit_key)`, among the resolutions that **apply**, including revoked ones:
- the **governing** resolution is the one with the **latest TVS-E statement date** (`statement_date`, a typed column copied from the evidence);
- ties are broken by the later `id` (recorded later);
- **if the governing resolution is revoked, the effective limit is the conservative value.** An older resolution **never** becomes governing again by revocation of a newer one. To restore a relaxed limit, record a new resolution, which re-states the evidence.
- **Effective limit** = the governing resolution's `resolved_value_mm` if it is not revoked; otherwise the conservative value.

So a **newer, stricter** statement (e.g. 112 mm dated after an earlier 118 mm statement) always wins over an older, more permissive one. The value does not matter; only the statement date does.

*Recording a resolution whose statement is older than the governing one* is allowed, for history. It is saved with the warning "older than the governing TVS-E statement #id; recorded for history, not effective", and it never governs.

*Firmware change.*
- `printer_firmware` is in the printer block, so a changed firmware string changes F2 → **P6 invalid** (and §20.4 classes firmware changes as full re-acceptance).
- Resolutions scoped to the old firmware **stop applying**. The effective limit falls back to the conservative value, unless a resolution for the new firmware (or `all_firmware`) governs.
- If the confirmed geometry relied on the old resolution, the limit basis in F1v changes (F below) → **P0 invalid**. The geometry check then blocks confirmation until a resolution for the new firmware is recorded, or the geometry is within the conservative limit.
- Old resolutions are **not** revoked or modified. They stay in the append-only history as "not applicable to the current firmware".

*Append-only.*
- Resolutions and their revocations are insert-only (UPDATE/DELETE triggers; §14.2).
- "Governing", "applies" and "effective" are always **derived**, never stored flags.
- A CHECK constraint enforces `firmware_scope.kind ∈ {listed, all_firmware}`, and `versions` is non-empty for `listed`.


**C. Approval and permission (r4, F-1 resolved).**
- Recording or revoking a resolution requires the existing **`tag_print_settings:manage`** permission. Manufacturer-limit *evidence* is a configuration fact, and is deliberately **not** tied to P6 acceptance authority.
- Every resolution requires the verbatim TVS-E statement, its reference and date, its scope (model, serial, firmware), where the original is kept, and an explicit acknowledgement. Each one is audited.
- D5's two new codes are unchanged. **No third permission** is introduced; one would need a separate owner decision.
- Safeguards: a resolution can never exceed the published ceiling. It only makes P0 *confirmable*: P0 still needs `tag_print_physical:confirm` and real printing still needs P6 (`tag_print_physical:accept`).

**D. Audit.**
- `tag_print_hardware_limit.resolve` (after: key, value, evidence, scope).
- `tag_print_hardware_limit.revoke` (before: the record; after: reason).

**E. Use in validation.**
- §11.4 compares against the **effective** limit.
- Save messages name the limit, its source, and either "conservative manual value" or "TVS-E resolution #id".
- Without a resolution, a liner over 110 mm stays a save **warning** and a P0 **blocker** (D6 unchanged).

**F. Invalidation.**
- F1v (§13) includes a **limit basis** for each relaxable limit (r5):
  - `{"basis": "conservative"}` when no resolution governs, or when one governs but the geometry neither relies on it nor is tightened by it;
  - `{"basis": "resolution", "id": n, "value_mm": v}` when the governing resolution n is relied upon (the geometry exceeds the conservative value) **or** tightens the limit (v < conservative).
  - The gate also re-checks the geometry against the **effective** limits on every evaluation (§15.1 step 8). A stricter governing resolution therefore blocks printing even before anyone re-confirms.
- Therefore:
  - **revoking** a relied-upon resolution → the recomputed basis changes → F1v changes → **P0 and P6 invalid**;
  - a resolution that the geometry does not rely on (e.g. a liner of 105.8 mm) changes nothing;
  - a **new** resolution never revives anything by itself: a confirmation that was blocked must be re-confirmed.
  - (r5) a **newer governing** resolution, a revocation of the governing one, or a **firmware change** that makes a relied-upon resolution inapplicable → the basis changes → F1v changes → **P0 and P6 invalid**;
- Resolution writes take the readiness guard (§15.3).

**Current status: no resolution exists.** The effective maxima are 110 mm (roll) and 104 mm (print). The stock estimate (≈ 105.8 liner, body ≈ 66) is within both.

### 11.6 Owner-selected layout inputs: safe margins and keep-out (r7; r8 lifecycle)

**Three different things, kept apart:**

| Quantity | What it is | Kind | Status |
|---|---|---|---|
| **Liner margins** ≈ 2.9 (body side) / ≈ 2.2 (tail side) | the physical distance from the liner edge to the die-cut tag edge | **physical dimension** (stock) | **D8 locked baseline**. Stored as `geometry.body_offset_x_mm` (2.9); the tail side is the derived consistency value `liner − offset − tag` (§9.1). Unchanged. |
| **Safe printable margins** inside the tag body (left, right, top, bottom) | how far printed content stays away from the body's edges | **layout input** (a design choice) | **not decided**; no value proposed |
| **No-print keep-out width** at the ≈ 33.6 line | how wide a band around the locked line stays empty | **layout input** (a design choice) | **not decided**; no value proposed |

**Separate representation: `physical.layout`** (not part of `physical.geometry`, and not a measurement object):

```jsonc
"layout": {
  "margin_left_mm":   null,   // layout-input objects (below) or null
  "margin_right_mm":  null,
  "margin_top_mm":    null,
  "margin_bottom_mm": null,
  "keepout_width_mm": null    // total width of the no-print band centred on the split line (replaces geometry.fold_keepout_mm)
}
```

Layout-input object:

```jsonc
{
  "value_mm": null,                       // owner-selected number, 2 dp; > 0 for keepout_width_mm, ≥ 0 for margins; no value is proposed
  "unit": "mm",
  "kind": "layout_input",                 // fixed literal: never "measured" or "estimated"
  "rationale": "…",                       // required, 10 to 500 chars: why this value was chosen
  "selected_by_user_id": 7,               // server-stamped
  "selected_at": "…"                      // server-stamped
}
```

Rules:
- **No D3 status, no instrument, no accuracy.** A layout input is never presented as measured or photo-estimated. The UI labels it **"Layout choice"**.
- **Nothing is pre-filled** and no value is proposed here. The owner selects the values with a rationale. The physical bounds come from the D8 geometry (e.g. the margins plus the keep-out must leave a positive region on each flag; D7 has no generic minimum).
- **Fingerprint:** `physical.layout` (value and unit) is part of **F2** (§13), so any change invalidates P6 (D1: margins and fold invalidate). The rationale and stamps are audit-only.
- **Not part of P0.** P0 confirms the physical stock (F1v and F1e). Layout inputs are verified and approved at **P6**:
  - PT6 (margins and clipping) and PT5 (keep-out, attachment) test them in print;
  - the P6 acceptance acknowledgement lists each layout input with its value and rationale: "I approve these layout choices as verified by the recorded P6 run."
- **Required for any printing.** Without them there are no safe regions, so **TEST ONLY labels are refused too** (`tag_print_layout_invalid`, geometric fit, §15.2 A).
  - The derived-region checks move from P0 blockers to save errors and print blockers (§11.4).
  - This removes the margins and keep-out from the P0 blocker list without weakening any print-time safety.
- **Audit:** an existing `tag_print_config.save` event records each layout-input change, with its before and after values and the rationale.


**Lifecycle of the layout inputs (r8; r9 server binding and rationale history):**

| Step | What happens | Recorded where |
|---|---|---|
| 1. Select | The owner (with `tag_print_settings:manage`) enters **candidate** values for the four safe margins and the keep-out width, each with a rationale. They are layout choices, **never** classified as measured or estimated. | editor (unsaved) |
| 2. Save | The values are saved in `physical.layout` as part of a new, append-only, immutable configuration version (P3 rules unchanged). The version is the **layout snapshot**. | `tag_print_config_versions`; `tag_print_config.save` audit |
| 3. Fingerprint | The **server** computes F2 from the saved version. F2 includes `physical.layout` values and units, together with F1v, the renderer version, the printer block and the placement (§13). The rationale is **not** in F2. | derived by the server on every read |
| 4. TEST ONLY | The server loads the **latest saved version** (the request's `config_version` must equal it, P4 rule; otherwise 409 `config_version_stale`). It validates the layout (missing or invalid → 409 `tag_print_layout_invalid`) and computes F2 **itself**. The link row stores `config_version`, the server-computed `f2` and `layout_sha256` (the hash of that version's `physical.layout` values and units). **No client-supplied fingerprint is accepted as proof**, and the P4 body is unchanged. | `tag_print_requests`; `tag_print_request_physical` |
| 5. P6 test run | The client lists the run's `test_request_ids`. The **server** reads their link rows and derives the run's `f2`, `layout_sha256` and `config_version`; all requests must agree on `f2` and `layout_sha256`, otherwise 422 `test_run_invalid`. It stores `layout_snapshot` (values, units and the rationale from the requests' configuration version). A client-sent `f2` is only a concurrency token: if it differs → 409 `physical_fingerprint_mismatch`. | `tag_print_physical_test_runs` |
| 6. P6 acceptance | The run must have a qualifying outcome (§20.2) and its server-derived `f2` must equal the **current server-computed** F2 (otherwise 409). The immutable acceptance row stores: the exact `f2`; `test_run_id`; `accepted_config_version` (latest at acceptance); `accepted_layout` (values and units, identical to the run's by F2); **`accepted_rationale`** (the rationale text of `accepted_config_version`, copied verbatim); `tested_rationale` (the run snapshot's rationale, if different); and the referenced risk acceptances. | `tag_print_physical_acceptances`; `tag_print_physical.accept` audit |

**Changes after a run or an acceptance:**
- **Any change to a layout value or unit** creates a new version with a different F2:
  - every existing run no longer matches the current F2, so acceptance needs a **new full run**;
  - every acceptance no longer matches, so **P6 is inactive**, real printing is refused, and replays of real requests are refused (§16).
- **A rationale-only edit** creates a new version with the **same** F2. Existing runs and acceptances stay valid (no physical re-test). The acceptance's stored `accepted_rationale` is **never rewritten**: the table is append-only. The UI shows "rationale edited since acceptance", with both texts; the edit is audited.
- **Real inventory printing is never allowed** before an acceptance matching the current F2 exists (state 3, §15).

### 11.7 Conditional option `split_kind = "unknown_line"` (r7, r8; r11: **O-7 conditionally approved for P0**)

**Status (r11): CONDITIONALLY APPROVED for P0.** `unknown_line` is part of the schema and must always carry the no-print band below; nothing printable may sit inside it. The remaining Q1 sub-questions stay **mandatory before P6** (below). Read "only if O-7 is approved" in this section as satisfied. (Earlier wording, kept for history: "If O-7 is not approved, `unknown_line` is **not** part of the schema, so the server rejects it like any unknown enum value. P0 stays blocked while `split_kind` is null (Q1 rule, §11.4).")

**Proposed enum** (`physical.geometry.split_kind`):

| Value | Meaning | Availability |
|---|---|---|
| `fold` | Q1 established a fold | always |
| `print_boundary` | Q1 established a boundary between two print blocks, not folded | always |
| **`unknown_line`** | a line exists at the locked location (D8, ≈ 33.6 mm from the body's left edge), and **its nature is not established** | **only if O-7 is approved** |
| `null` | not answered | always (blocks P0) |

**Meaning of `unknown_line` (r8; only if O-7 is approved):** it says **only** that:
1. a physical feature exists at the locked location (D8, ≈ 33.6 mm from the body's left edge) and **is not identified**; and
2. a specified no-print band protects that location.

It does **not** assert or exclude anything about the feature. It may still be a fold, crease, glue or adhesive feature, an attachment-related feature, a manufacturing mark or a print boundary. Nothing in the geometry, the template or P6 may treat it as "not a fold" or "not adhesive". All Q1 sub-questions remain required before P6 acceptance (table below).

**Geometry of `unknown_line`:**
- The line position is `geometry.flag_split_mm`, the D8 locked value, measured from the body's left edge. It is never moved or re-derived.
- A **mandatory no-print band** is centred on the line: X from `split − keepout/2` to `split + keepout/2`, over the **full body height**. The width is `layout.keepout_width_mm`, a layout input (§11.6) that is required and must be > 0. There is no default.
- Left flag = from the body's left edge + `margin_left` to the band's left edge. Right flag = from the band's right edge to the body's right edge − `margin_right`. Both also have the top and bottom margins.
- **Nothing printable may overlap the band:**
  - no text;
  - no QR code, and no QR quiet zone;
  - no captions;
  - no TEST ONLY marking;
  - no calibration frame, reference tick or other calibration mark (§21.3).
- Field rotations and the template remain ordinary placement (in F2). Readability of the right flag after attachment is judged only at P6 (PT5), using the Q1 answers.

**Validation (only if O-7 is approved):**

| Rule | Save | P0 | Print (geometric fit) |
|---|---|---|---|
| `unknown_line` with `flag_split_mm` null | error | blocked | blocked |
| `keepout_width_mm` null or ≤ 0 when `split_kind ∈ {fold, unknown_line}` | warning | n/a (layout input) | **blocked** |
| Band not wholly inside the body (`split ± keepout/2` outside the body's left and right edges) | error | blocked | blocked |
| Either flag's region ≤ 0 after margins and band | error | n/a | blocked (D7: no generic minimum) |
| Any enabled box (absolute rectangle; for the QR, including the quiet zone) intersects the band | error (defence in depth: boxes are % of the derived flags, so this cannot happen by construction) | n/a | **blocked** |
| Renderer output: any printed element in the band | n/a | n/a | golden test failure (CI); PT5 and PT6 fail at P6 |
| `split_kind` changed from `unknown_line` to `fold` or `print_boundary` after Q1 | allowed | F1v changes → new P0 lineage | F2 changes → new P6 |

**What O-7 does *not* close: the other Q1 sub-questions.** If O-7 is approved, each of these must be answered and recorded **before P6 acceptance**. PT5 cannot be marked N/A without a recorded answer. Any answer that changes geometry changes F1v, which needs a new P0 lineage and a new P6.

| Q1 sub-question | Effect if unanswered | Must be resolved by |
|---|---|---|
| Nature of the ≈ 33.6 line (fold, crease, glue line, manufacturing mark, print boundary) | `unknown_line` keep-out covers it conservatively | P6 (PT5) |
| Is the body folded onto itself; are there two printable faces? | field rotation and readability on the right flag are unknown | P6 (PT5), placement in F2 |
| Does the tail pass through or wrap around the item? | attachment stress and readability unknown | P6 (PT5) |
| Is there an adhesive area elsewhere? | a further no-print zone may be needed (a geometry change) | P6; if yes → new geometry, new P0 lineage and P6 |
| Does the tail connect to a second part? | geometry may be incomplete | P6; if yes → as above |

**Tests (only if O-7 is approved):**
- T-O7-1: in the schema without O-7, `unknown_line` → 422, and a null `split_kind` blocks P0. This is the current rule and is tested now in any case.
- T-O7-2: `unknown_line` with the D8 split: P0 confirmable once the other blockers are cleared, and the derived flags exclude the band exactly.
- T-O7-3: `keepout_width_mm` null or 0 → print refused (`tag_print_layout_invalid`), including TEST ONLY.
- T-O7-4: a band extending past the body edge → save error.
- T-O7-5: a box (and a QR quiet zone) forced across the band by direct JSON → save error and print refused.
- T-O7-6: renderer golden test: no element is drawn inside the band, for every fixture and template variant.
- T-O7-7: changing `unknown_line` → `fold` → F1v and F2 change; the old lineage is no longer active; P6 required.
- T-O7-8: P6 acceptance refused while any Q1 sub-question in the table above has no recorded answer in the PT5 item record (§20.2).
- T-O7-9 (r8): calibration reference ticks and frames are generated only inside the derived flags; a golden test asserts that none falls in the band.
- T-O7-10 (r8): no code path derives `fold`-specific or `print_boundary`-specific behaviour (e.g. rotation, two faces) from `unknown_line`.

### 11.8 P0 eligibility classes; the owner baseline is restricted to D8 (r7)

**Four classes, distinguished by the server from the stored data:**

| Class | How it is recognised | Eligible for P0 |
|---|---|---|
| **Instrument-measured** | `status = "measured"`, with a measured-type instrument (§11.2) | yes (`basis = measured` or `owner_baseline`) |
| **D8 owner baseline** | `status = "estimated"`, `instrument = "photo_estimate"`, `accuracy_mm = null`, **and** the key and its value match the D8 decision record (below) exactly | yes, **only** with `basis = owner_baseline` and the D8 acknowledgement |
| **Other estimated values** (any key not covered by D8, or a D8 key whose value differs from D8) | `status = "estimated"` but no match | **no**: 422 `estimate_not_owner_approved` with the field list. A **separate owner decision** is required; see below. |
| **Unconfirmed** | `status = "unconfirmed"` | **never** (422 `unconfirmed_measurement`) |

**The D8 decision record** (code; reviewed; **verification only**):
- `OWNER_BASELINE_DECISIONS = {"D8": {key: sha256(canonical_json({value_mm | value_range_mm, unit} or enum)), ...}}`.
- It covers exactly the D8 keys:
  - `tag_width_mm` (100.7), `tag_height_mm` (15.0), `liner_width_mm` (105.8), `body_offset_x_mm` (2.9);
  - `body_width_mm` (66.0), `body_height_mm` (15.0);
  - `tail_length_mm` (34.4), `tail_width_mm` (2.8), `tail_alignment` ("centred");
  - `flag_split_mm` (33.6), `corner_radius_mm` (range 1 to 1.5);
  - `gap_mm` (3.1), `pitch_mm` (18.1).
- The tail-side liner margin (≈ 2.2) is checked as the derived consistency value `liner − offset − tag`.
- **It stores hashes, not values.** It is never used to pre-fill, default, suggest or limit anything. A test asserts that `default_physical()` is all-null, and that no code path reads the record except the eligibility check. The values remain data entered by the owner (§9.1); 100 × 15 stays a description.
- `split_kind`, `tail_direction` and the layout inputs are **not** D8 keys.

**Owner-baseline confirmation rules:**
- `basis = owner_baseline` requires `decision_ref = "D8"`. Every `estimated` required key must match its D8 hash. The confirmation row stores `decision_ref` and `estimated_keys` (§14.2).
- Mixed data is allowed: any D8 key may instead be instrument-measured. A measured key is no longer listed in `estimated_keys`.
- If the owner **edits** a D8 value, it no longer matches. It must then be measured, or covered by a new owner decision. **Dimensions stay adjustable (Q7), but an edited estimate is not D8.**
- The acknowledgement (§18) names D8. The audit event records `decision_ref`, `estimated_keys` and the acknowledgement verbatim.

**Future estimated values.** Approving estimates other than D8 needs a **new explicit owner decision** (e.g. "D9"), recorded in this design or its successor. It is then added to `OWNER_BASELINE_DECISIONS` by a **reviewed code change**, which needs separate authorisation. **No runtime action, permission or setting can approve arbitrary estimates.** `tag_print_physical:confirm` only confirms against existing decision records.

## 12. Backward compatibility with P3 schema V1

| Topic | Design |
|---|---|
| Migration for configuration versions | **None.** `config_schema` already permits 2; `config` is JSON. V2 is an application-level schema change. |
| Existing V1 rows | **Never rewritten; never made mutable.** Read through a frozen `TagPrintConfigV1`. Stored JSON and `config_sha256` stay byte-identical. |
| Model | A discriminated union on `"schema"`: `TagPrintConfigV1 \| TagPrintConfigV2`. New saves use `CONFIG_SCHEMA = 2`. |
| Conversion point | **API boundary, on read, for editing only.** `GET /config`, when the latest row is V1, returns a **V2 draft** plus `upgraded_from_schema: 1` and `legacy_physical_v1` (read-only reference). Nothing is written until **Save Settings**. |
| Documented compatibility defaults | `template`, `shop`, `offset_x_mm`, `offset_y_mm`: copied (identical meaning). `gap_mm`: copied with **`status: "unconfirmed"`**, method null, server stamps = the V1 row's saver and time. `label_width_mm`, `label_height_mm`, `flag_split_mm`: **not mapped** (their geometry was undefined in V1). Every other V2 field: `null`. Printer enums: `null`. |
| Version numbering | Unchanged rule: each save inserts `base_version + 1`. Numbering continues across schemas with no gaps. Each row stores its own `config_schema`. |
| History | `GET /config/versions/{v}` returns snapshots verbatim with their `schema`. The UI renders V1 with the V1 renderer, labelled "Schema 1". |
| Save Settings | `PUT /config` accepts **schema 2 only**. A schema-1 body → 422 `config_schema_outdated`. |
| Discard Changes | re-reads `GET /config` (saved V2, or the V2 draft from a V1 latest); writes nothing |
| Restore Defaults | default template; **preserves Shop Code, `physical.geometry` and `physical.printer` byte-for-byte**; writes nothing |
| Printing with a V1 latest | 409 `tag_print_not_configured` (V1 can never be confirmed) |
| P4 history | old request rows keep their V1 `layout`; the renderer supports both shapes; rows untouched |

Tests (when implemented):
- V1 rows validate and render; `config_sha256` is unchanged after deploy.
- The upgrade draft maps exactly as documented (gap is `unconfirmed`; no width, height or split).
- Saving the draft → next version, schema 2.
- PUT with schema 1 → 422.
- Restore Defaults preserves geometry and printer.
- Discard after a V1 latest.
- Append-only triggers unaffected.
- Every §11.4 rule, with boundaries 10 / 18 / 104 / 110 / 118 / 120 / 2 / tolerance 0.5.
- Server stamping and no-promotion rules.
- Pitch span/intervals derivation.
- V1 latest → not configured.
- The Alembic head is unchanged by this part.

## 13. Fingerprints (server-computed, authoritative; r3)

Three fingerprints. All use the existing `catalog.canonical_json` (sorted keys, compact, no NaN) and SHA-256. Each carries `fingerprint_version: 2` (r3 changed their content).

**F1v: measured values (physical meaning only)**
```
F1v = sha256(cj({
  "kind": "tag_print.p0.values", "fingerprint_version": 2, "config_schema": 2,
  "geometry_model": GEOMETRY_MODEL,                       // backend interpretation of the geometry
  "geometry": { key: {value_mm | value_range_mm (r6), unit} | enum | null  for every physical.geometry key },
  "limit_basis": { "roll_width_max_mm":  {"basis": "conservative"} | {"basis": "resolution", "id": n, "value_mm": v},
                   "print_width_max_mm": { … same … } }   // §11.5 F
}))
```

**F1e: measurement evidence (P0 validity)**
```
F1e = sha256(cj({
  "kind": "tag_print.p0.evidence", "fingerprint_version": 2, "f1v": F1v,
  "evidence": { key: {status, instrument, accuracy_mm, samples_mm (sorted), span_mm, intervals} | null
                for every measured geometry key }
}))
```
The audit-only fields (`method.note`, `recorded_by_user_id`, `recorded_at`) are excluded (§11.2).

**F2: physical output (P6 validity; D1)**
```
F2 = sha256(cj({
  "kind": "tag_print.p6", "fingerprint_version": 2,
  "f1v": F1v,                                             // values, not evidence
  "renderer_version": LABEL_RENDERER_VERSION,             // r3 (R3)
  "printer": physical.printer, with measurement objects reduced to {value_mm, unit}
             (includes printer_serial, min_legible_pt, min_qr_module_dots, offsets …),
  "layout": physical.layout reduced to {value_mm, unit},  // r7: margins and keep-out (§11.6); rationale and stamps excluded
  "placement": {
     every field (all 13, enabled or not): {flag, x, y, w, h, rotation},
     "qr_code": {enabled, error_level},
     every text field: {font, size_pt}
  }
}))
```

| Binding | Hash | Consequence |
|---|---|---|
| P0 confirmation | **F1e** (which contains F1v) | any change to values *or* evidence ends P0; an evidence-only change is re-confirmed as an **evidence replacement** in the same lineage (§14.1) |
| P6 acceptance | **F2** (which contains F1v, not F1e) **plus the lineage** | evidence-only changes need a new P0 acknowledgement but **not** a new P6 (the acceptance follows its lineage); any value, printer, placement or renderer change, or a deliberate P0 revocation, needs a new P6 |

### 13.1 `GEOMETRY_MODEL` vs `LABEL_RENDERER_VERSION` (R3; r4 token handling)

They are **separate constants with separate meanings**. Neither covers the other.

| Constant | Covers | In |
|---|---|---|
| `GEOMETRY_MODEL` (backend string, e.g. `"die_cut_body_tail.1"`) | How measurements are *interpreted*: split measured from the body's left edge; how flags, keep-out and margins become safe regions; tail model; limit-basis rules | F1v (so P0 and P6) |
| `LABEL_RENDERER_VERSION` (one integer, **authoritative on the server**) | How a label is *produced*, as one versioned **renderer manifest** (below) | F2 only (P6) |

**The renderer manifest (r4).** Kept in the backend and mirrored at build time into the frontend:

```jsonc
{
  "renderer_version": 1,
  "fonts": [                                        // exact assets: §15.2 B
    {"family_key": "sans",  "css_family": "SilvixLabelSans",  "file": "…ttf",   "format": "truetype", "sha256": "…", "font_version": "…", "license": "…"},
    {"family_key": "serif", "css_family": "SilvixLabelSerif", "file": "…ttf|otf", "format": "…", "sha256": "…", "font_version": "…", "license": "…"},
    {"family_key": "mono",  "css_family": "SilvixLabelMono",  "file": "…ttf|otf", "format": "…", "sha256": "…", "font_version": "…", "license": "…"}
  ],
  "metrics_sha256": "…",                            // the server width tables derived from those exact files (stdlib script, §15.2 B1)
  "repertoire": "label_repertoire_v1",              // r5: the allowlist of §15.2 B2
  "fixtures": {"calibration_representative_v1": {…}, "calibration_boundary_v1": {…}},  // r5: §21.4 (only if P4-X1 is authorised)
  "fit": {"safety_margin": 0.05, "line_factor": 1.2, "kerning": false, "ligatures": false, "disabled_features": ["kern","liga","clig","calt","dlig"]},  // provisional values
  "qr": {"quiet_zone_modules": 4, "module_rounding": "whole_dots"}
}
```

Any change to the manifest, or to renderer code that can change a printed dot, requires a version bump. That includes:
- box and flag positions or sizes;
- `@page` size, margins or scale;
- font files, mapping or fallback rules;
- metrics or safety margin;
- wrap, clip or alignment logic;
- QR encoding parameters, quiet zone or module rounding;
- rotation maths;
- the TEST ONLY marking;
- any CSS reaching the print document;
- a QR component upgrade.

Refactors with identical golden output need no bump.

**How the version is maintained**
1. **Golden-output tests:**
   - backend: derived layout plus content-fit predictions for fixture configurations and values;
   - frontend: a deterministic serialisation of the rendered label;
   - both stored with the version.

   CI fails if the output changes without a bump, or if the version changes without updated goldens.
2. **One source of truth:** the server's manifest. A frontend build step copies it, and a frontend test asserts that the compiled copy equals the backend export, so the two cannot ship different versions.

**Stale-tab protection (r4, F-2):**

| Step | Rule |
|---|---|
| Client token | The P5 client sends **`X-Tag-Renderer-Version: <its compiled version>`** on `POST /requests`, `POST /requests/test` and on replays. It is an **untrusted compatibility token**: it states what the client *expects* to render with. It never sets anything. |
| Why a header and not a body field | The request **body and P4's `request_hash` stay exactly as today**, so the request format is unchanged and an old key is still recognised as the same request (§16). |
| Server comparison | Before any other gate step (after the guard, §15.1): token missing → 409 `renderer_version_required`; token ≠ the server's `LABEL_RENDERER_VERSION` → 409 `renderer_version_mismatch` with `details: {server_version, client_version, action: "reload"}`. **No printable response is returned and nothing is written.** |
| Authoritative storage | On acceptance the **server** writes *its own* `LABEL_RENDERER_VERSION` into the link row and into the stored response snapshot (`response.renderer_version`, new V2 requests only). The client value is never stored as the version. |
| Early warning | `GET /tag-print/layout`, `GET /tag-print/preview` and `GET /physical/readiness` return the server version. The P5 client shows "Reload to print" as soon as it differs. This is advisory only; the server comparison is the control. |
| Pre-V2 history | Existing request rows and response snapshots are **never modified**. They have no renderer version and no link row. History views render them read-only with the legacy V1 renderer, labelled "before physical confirmation (not replayable)". Replaying their keys returns 409 `print_request_layout_stale` (`reason: "no_physical_fingerprint"`, §16). A **new** reprint of such an item is an ordinary new request under the current gate. |
| Compatibility | Only print-creating endpoints require the header. Read endpoints are unchanged. No P5 client exists yet, so requiring the header breaks no deployed client. Scripts and tests must send it. |

Changes **outside** Silvix (browser engine, OS, driver, firmware) are handled by the environment policy (§20.4), not by the renderer version.

### 13.2 D1 classification (r3; font and font size retained in F2)

| Change | In F2? | Why it is safe or unsafe |
|---|---|---|
| Field `flag`, `x`, `y`, `w`, `h`, `rotation` (any field, enabled or not) | **Yes** | physical placement |
| Text `font`, `size_pt` | **Yes (retained)** | glyph *height* and stroke rendering at 203 dpi decide **physical legibility**, which only a physical test can judge. Content fit (§15.2) checks width, not legibility. No strong reason was found to move them. |
| QR `enabled`, box, `error_level` | **Yes** | size and readability; a QR switched on after acceptance was never scan-tested |
| Physical geometry, margins, fold, feed direction | Yes (through F1v) | D1 |
| Printer block, including `min_legible_pt` and `min_qr_module_dots` | Yes | D1 |
| `LABEL_RENDERER_VERSION` | Yes | R3 |
| Caption text, Shop Code, item values | **No** | **checked on every request** by the per-label content fit (§15.2 C); overflow → refused, never truncated |
| Bold, italic | **No** | change glyph *widths*, which the content fit measures with bold and italic metric variants on every request. Glyph height is unchanged, so the legibility floor (`min_legible_pt`, which P6 tests in both weights) still holds. |
| Alignment | **No** | moves text *inside* an accepted box; content fit is independent of alignment; the renderer clips to the box |
| Optional text-field visibility | **No**, provided fit passes | the box geometry of every field is in F2 whether enabled or not, so its placement was accepted. Overlap and content fit are re-checked at every print (§15.2). |

## 14. Two-level P0 / P6 confirmation architecture (r4)

### 14.1 Validity relationships: F1v, F1e, P0 confirmation, P6 acceptance (r4; r5 reversion rules)

**Problem fixed.** r3 said an evidence-only change needs a new P0 confirmation but no new P6. It also bound each acceptance to one `confirmation_id`, which would make the acceptance die with that confirmation. r4 introduces **confirmation lineages** to resolve this, keeping append-only history.

**Definitions**

| Term | Meaning |
|---|---|
| **F1v** | hash of the physical measurement *values* (§13) |
| **F1e** | hash of the values **plus their evidence** (§13) |
| **Confirmation** | an append-only P0 row binding one F1e (and so one F1v) |
| **Lineage** | a chain of confirmations for the **same F1v**: the first row starts it (`lineage_id = own id`); each **evidence replacement** row points to its predecessor (`replaces_confirmation_id`) and inherits `lineage_id` |
| **Head** | the newest confirmation of a lineage (no row replaces it) |
| **Revoked lineage** | a lineage whose head has a revocation row. Only a head can be revoked (§14.3), so a revocation always ends the whole lineage. |
| **Acceptance** | an append-only P6 row binding one F2, the **lineage** (`lineage_id`) it was accepted under, and the originating `confirmation_id` (kept for history) |

**Two distinct events**

| Event | When | Effect |
|---|---|---|
| **Evidence replacement** (automatic classification) | `POST /confirmations` when the current F1v equals the F1v of a lineage **head that is not revoked**, and the current F1e differs from that head's F1e | The new row gets `kind = "evidence_replacement"`, `replaces_confirmation_id = head.id`, the same `lineage_id`. The old row becomes superseded (derived; nothing is updated). **Acceptances of that lineage continue**: no new P6. |
| **Deliberate revocation** | `POST /confirmations/{head_id}/revoke` with a reason | The lineage is revoked **permanently**. Every acceptance with that `lineage_id` is permanently inactive. A later confirmation, even with identical values and evidence, starts a **new lineage** (`kind = "initial"`) and needs a new P6. |
| Fresh confirmation | `POST /confirmations` when no unrevoked head has the current F1v | `kind = "initial"`; a new lineage; P6 needed |

**Derived validity (evaluated on every check, after the guard; §15.3)**

```
current = latest config version (schema 2) → compute F1v, F1e, F2

P0 active  ⇔ ∃ confirmation C:
             C.f1e = F1e  ∧  C is the head of its lineage  ∧  lineage(C) not revoked

P6 active  ⇔ P0 active (via C)  ∧  ∃ acceptance A:
             A.f2 = F2  ∧  A not revoked  ∧  A.lineage_id = C.lineage_id
             ∧  every risk acceptance referenced by A is active and in scope   // r9, §20.6
```

Notes:
- F2 contains F1v, so `A.f2 = F2` already implies the same physical values. Evidence (F1e) is *not* in F2.
- A UNIQUE constraint on `replaces_confirmation_id` prevents a lineage from forking. Two replacements of one head are impossible, and the guard serialises them anyway.

**Behaviour table**

| Scenario | P0 | P6 |
|---|---|---|
| Evidence corrected (e.g. instrument recorded properly), values unchanged, then re-confirmed | inactive until re-confirmed; the new row is a replacement in the same lineage | **continues** after the replacement; no new P6 |
| Values changed (F1v differs) | inactive; the next confirmation is `initial` (new lineage) | inactive; a new P6 is needed |
| Values changed, then changed **back** to the exact confirmed values and evidence (same F1e, head unrevoked) | active again (derived from hashes) | active again if F2 also matches |
| Head revoked | inactive permanently for that lineage | inactive permanently for that lineage |
| Head revoked, then the same values re-confirmed | active (new lineage) | **inactive**: old acceptances belong to the revoked lineage |
| Acceptance revoked | unchanged | inactive; a new P6 run and acceptance are needed |
| Relied-upon limit resolution revoked (§11.5) | F1v changes → inactive | inactive |

**Hash reversion: precise rules (O-1, APPROVED by the owner in the r5 review: "keep the proposed hash-reversion behaviour")**

| # | Situation | Result |
|---|---|---|
| R-1 | The configuration returns exactly to the F1v **and** F1e of a confirmation C that is **the current head** of an **unrevoked** lineage | **P0 active again via C** (no new row). P6 is active again if an unrevoked acceptance of that lineage has `f2` = the current F2. |
| R-2 | The configuration returns exactly to the F1e of a confirmation S that has been **superseded** by an evidence replacement (S is no longer the head) | **P0 stays inactive.** S never becomes the head again; "head" is derived only from `replaces_confirmation_id` chains, which are append-only. Confirming again classifies the new row as an **evidence replacement** of the current head (same F1v, different F1e) and requires the replacement acknowledgement. P6 then continues in that lineage. |
| R-3 | The configuration returns exactly to the F1v/F1e of a **revoked** lineage | **Never reactivates.** P0 needs a new `initial` confirmation (new lineage), and P6 needs a new run and acceptance. |
| R-4 | Values change (F1v differs), are confirmed as a new lineage L2, and then return to lineage L1's head content, where L1 is unrevoked | R-1 applies to L1. L2 stays in history. Its head is not revoked, but it no longer matches the current F1e. |
| R-5 | Uniqueness | At most **one unrevoked lineage per F1v**. `POST /confirmations` with an F1v that has an unrevoked lineage always joins that lineage, as a replacement or as a 200 no-op if F1e equals the head. A BEFORE INSERT trigger on `initial` rows enforces this as a backstop. |

**Tests (P0 service; SQLite locally, PostgreSQL in CI)**
- T-R1: confirm L1 and accept P6; change a value and save; restore the exact values and evidence → P0 and P6 active, with no new rows.
- T-R2: confirm L1 (evidence e1); change the evidence to e2 and confirm (replacement C2); restore e1 → P0 **inactive**; confirming → a new replacement C3 (f1e = e1) with the acknowledgement required; P6 continues.
- T-R2b: in T-R2, check that C1 never satisfies `is_head`, even though its f1e equals the current F1e.
- T-R3: revoke L1's head; restore the identical values and evidence → P0 inactive; confirming → `initial` L2; old acceptances inactive; P6 is required.
- T-R4: L1 (values a) → L2 (values b) → back to a → active via L1; L2 untouched.
- T-R5: a direct insert of a second `initial` row for an F1v that has an unrevoked lineage → the trigger aborts. Two concurrent confirmations of the same F1v → serialised by the guard; exactly one `initial`, and the other is a replacement or a no-op.
- T-R6: revoke an acceptance, then revert the configuration to its F2 → P6 stays inactive (acceptances are never reactivated by reversion).

### 14.2 Database structure (one additive migration; no existing table altered)

| Table | Purpose | Key columns |
|---|---|---|
| **`tag_print_physical_guard`** | serialisation point (§15.3) | `id` = 1 (CHECK), `generation` bigint not null. Triggers: no INSERT after the migration seed, no DELETE, UPDATE only if `NEW.generation >= OLD.generation`. |
| **`tag_print_physical_confirmations`** (P0) | measurement confirmation | `id`; **`lineage_id`**; **`kind`** `initial` \| `evidence_replacement`; **`replaces_confirmation_id`** (null for `initial`; UNIQUE; CHECK both-or-neither with kind); `config_version` FK; `config_schema` (= 2); `f1v`; `f1e`; `confirmed_values` (geometry with provenance); `limit_basis`; **`basis`** `measured` \| `owner_baseline` (r6); **`decision_ref`** (`"D8"` for `owner_baseline`, null for `measured`; r7); **`estimated_keys`** (the geometry keys approved as estimates; empty for `measured`) (r6); `acknowledgement`; `entered_by_user_id`, `entered_at` (Q6); `confirmed_by_user_id`, `confirmed_at`; `notes`; `guard_generation` |
| **`tag_print_physical_test_runs`** | P6 runs **and** environment spot-checks | `id`; **`kind`** `full` \| `spot_check`; `config_version` FK; `f1v`; `f2`; **`layout_snapshot`** (r8: layout values, units, rationale); `renderer_version` (server value); `lineage_id`; `printer_serial`; `scanner_serial`; **`environment`** (§20.4); `checklist`; `outcome` (**server-derived**, r9) `passed_full` \| `passed_limited` \| `incomplete` \| `failed`; `layout_sha256`; `test_request_ids`; `recorded_by_user_id`, `recorded_at`; `guard_generation` |
| **`tag_print_physical_acceptances`** (P6) | production acceptance | `id`; `confirmation_id` (originating); **`lineage_id`**; `test_run_id` FK (a `full` run: `passed_full`, or `passed_limited` with O-9; same F2 and lineage); `config_version`; `f1v`; `f2`; `renderer_version`; **`environment`** (§20.4); `accepted_printer_settings`; `accepted_placement`; **`accepted_layout`** (r8: values and units); **`accepted_config_version`**, **`accepted_rationale`**, `tested_rationale` (r9: immutable copies, §11.6); **`scope`** `full` \| `limited` and **`limitation`** (r9, §20.5); **`risk_acceptance_ids`** (r9, §20.6); **`spec_discrepancies`** (r8: U10 entry, §8.1); `evidence`; `acknowledgement`; `accepted_by_user_id`, `accepted_at`; `guard_generation` |
| **`tag_print_hardware_limit_resolutions`** | §11.5 B | as specified there, plus `guard_generation` |
| **`tag_print_owner_risk_acceptances`** (r9) | O-8 / O-9 records | §20.6 (decision_ref, scope, discrepancy, evidence, rationale, acknowledgement, approved_by, approved_at, guard_generation); append-only; revocable through the revocations table (the target CHECK is extended to four targets) |
| **`tag_print_post_acceptance_verifications`** (r9, r10) | the controlled-pilot record after a limited acceptance (§20.5.1) | `acceptance_id`; 20 per-label results (request and label ids, scan, in-box, widths, legibility, inspector name, evidence); outcome `passed` \| `failed`; root cause; recorded_by (Admin) with an identity snapshot; recorded_at. Append-only. |
| **`tag_print_physical_revocations`** | revocation of a confirmation (**head only**), an acceptance or a limit resolution | `id`; exactly one target FK (CHECK); UNIQUE per target; `reason`; `revoked_by_user_id`, `revoked_at`; `guard_generation` |
| **`tag_print_request_physical`** (link) | what each request relied on | `request_id` PK/FK; `f1v`, `f1e`, `f2` (server-computed); `config_version`; **`layout_sha256`** (r9); `renderer_version` (server value); `confirmation_id`; `lineage_id`; `acceptance_id` (null for TEST ONLY before acceptance); `environment_run_id` (the acceptance's run or the latest passed spot-check: §20.4; null for TEST ONLY); `guard_generation` |

All new tables except the guard are append-only (P3/P4-style UPDATE/DELETE triggers). Backstop insert triggers are in §15.3 E. **Rollback:** the downgrade drops only these tables; on a database holding confirmation history this is a deliberate history-destroying step and must be documented as such.

### 14.3 API contract (proposed; the P4 request body is unchanged; the header in §13.1 is new)

| Method and path | Permission | Request → result | Errors |
|---|---|---|---|
| `GET /api/tag-print/physical/readiness` | manage **or** print **or** reprint **or** log:read | `{state, config_version, f1v, f1e, f2, renderer_version, lineage_id, effective_limits, environment_status, missing_fields[], estimated_fields[], unconfirmed_fields[], blockers[], warnings[], confirmation, acceptance}` | n/a |
| `POST /api/tag-print/physical/confirmations` | `tag_print_physical:confirm` | `{config_version, f1e, basis: "measured" | "owner_baseline", decision_ref?: "D8", acknowledgement, notes?}` (r6: `basis`) → 201. The server classifies the row as `initial` or `evidence_replacement` (§14.1) and returns `kind`, `lineage_id` and whether P6 continues. 200 if the current head already has this F1e. | 409 `config_version_stale`; 409 `physical_fingerprint_mismatch`; 422 `physical_measurements_incomplete`; 422 `acknowledgement_required`; 422 `estimate_requires_owner_baseline` (r6); 422 `estimate_not_owner_approved` (r7, §11.8); 422 `unconfirmed_measurement` (r6); 422 `config_schema_outdated` |
| `POST /api/tag-print/physical/confirmations/{id}/revoke` | `tag_print_physical:confirm` | `{reason}` → 201 (revokes the lineage) | 404; 409 `confirmation_superseded` (only a head can be revoked); 409 `already_revoked` |
| `POST /api/tag-print/physical/test-runs` | `tag_print_physical:accept` | `{kind: "full" \| "spot_check", config_version, f2 (concurrency token only; r9), printer_serial, scanner_serial, environment, checklist, outcome, test_request_ids[]}` → 201 for every outcome; the **server** derives `f2`, `layout_sha256`, the layout snapshot and the outcome (r9, §11.6, §20.2) | 409 stale / mismatch; 422 `test_run_invalid` |
| `POST /api/tag-print/physical/acceptances` | `tag_print_physical:accept` | `{config_version, test_run_id, f2, evidence, acknowledgement, layout_acknowledgement, risk_acceptance_ids[]}` (r7: approves the §11.6 layout inputs) → 201 (200 if already active for F2 and the lineage) | 409 stale / mismatch; 409 `tag_print_physical_unconfirmed`; 422 `acceptance_run_not_passed` (`incomplete`/`failed`, or `passed_limited` without O-9); 422 `owner_risk_acceptance_required` (r9); 422 `acceptance_evidence_incomplete`; 422 `spec_discrepancy_unresolved` (r8: U10-B not passed, or neither U10-A nor O-8) |
| `POST /api/tag-print/physical/acceptances/{id}/revoke` | `tag_print_physical:accept` | `{reason}` → 201 | 404; 409 `already_revoked` |
| `POST /api/tag-print/physical/owner-risk-acceptances` (r9) | `tag_print_physical:accept` **and** Admin role (`is_superuser`; owner authority, r10, §20.6) | `{decision_ref: "O-8" \| "O-9", scope, rationale, acknowledgement}`: the server fills in the discrepancy and evidence from the referenced run → 201 | 403 `owner_authority_required`; 422 `owner_decision_not_approved` (not in `OWNER_RISK_ACCEPTANCES`); 422 `scope_invalid`; 422 `rationale_required` |
| `POST /api/tag-print/physical/owner-risk-acceptances/{id}/revoke` (r9) | `tag_print_physical:accept` **and** Admin role (r10) | `{reason}` → 201; ends every P6 acceptance referencing it | 404; 409 `already_revoked` |
| `POST /api/tag-print/physical/acceptances/{id}/verification` (r9) | `tag_print_physical:accept` **and** Admin role (r10) | the pilot inspection record: 20 per-label results, inspector names, root cause if failed (§20.5.1) → 201; outcome `failed` revokes the limited acceptance in the same transaction | 403 `owner_authority_required`; 409 if the acceptance is not limited; 422 unless exactly the 20 pilot labels are covered |
| `POST /api/tag-print/hardware-limits/resolutions` | **`tag_print_settings:manage`** (r4, F-1) | §11.5 B body → 201 | 422 `limit_not_relaxable` / `limit_out_of_range` / `evidence_incomplete` |
| `POST /api/tag-print/hardware-limits/resolutions/{id}/revoke` | **`tag_print_settings:manage`** | `{reason}` → 201 | 404; 409 `already_revoked` |
| `GET /api/tag-print/physical/history` | manage **or** log:read | paged confirmations (with lineages), runs, acceptances, resolutions, revocations | n/a |

### 14.4 Audit events (`record_audit`)

| Action | Entity | Content |
|---|---|---|
| `tag_print_config.save` (existing) | version | the measurement **entry** event (Q6 separate timestamp) |
| `tag_print_physical.confirm` | confirmation | kind, lineage, replaced id, F1v, F1e, values with provenance, limit basis, **basis, `decision_ref` and estimated keys (r6, r7)**, acknowledgement (verbatim) |
| `tag_print_physical.test_run` | run | kind, outcome, F2, renderer version, serials, environment, checklist summary |
| `tag_print_physical.accept` | acceptance | lineage, F2, run id, environment, evidence summary, **accepted layout snapshot (r8)**, **U10 discrepancy entry (r8)**, **scope and limitation, referenced risk-acceptance ids, accepted rationale (r9)** |
| `tag_print_owner_risk.accept` / `.revoke` (r9) | risk acceptance | the full record: decision, scope, discrepancy, evidence, rationale, acknowledgement, approving owner, timestamp; or the reason |
| `tag_print_physical.verification` (r9) | verification | the post-acceptance label results and outcome |
| `tag_print_hardware_limit.resolve` | resolution | key, value, evidence (verbatim statement, reference, scope), approver |
| `tag_print_physical.revoke` / `tag_print_hardware_limit.revoke` | revocation | target (before), reason (after) |
| `tag_print_physical.invalidated` | version | informational, when a save changes F1e, F1v or F2 while a record was active |

Refused requests and refused replays write nothing (P4 rule).

## 15. The exact three-state physical print gate

| State | TEST ONLY labels | Real inventory labels (print and reprint) |
|---|---|---|
| **1. P0 not confirmed** | **Blocked**: 409 `tag_print_physical_unconfirmed` | **Blocked**: 409 `tag_print_physical_unconfirmed` |
| **2. P0 confirmed, P6 pending** | **Allowed** (calibration and acceptance), subject to geometric fit, which requires valid layout inputs (§11.6) | **Blocked**: 409 `tag_print_physical_unaccepted` |
| **3. P0 confirmed and P6 accepted** | Allowed | **Allowed**, subject to the per-label permissions the supported-browser check (O-4) and, if O-10 is approved, the environment status (§20.4) |

No circular dependency: P6 is performed with TEST ONLY labels in state 2, on the actual LP 46 NEO and BS-i201s WL, through the existing test endpoint, idempotency and "TEST ONLY" marking.

### 15.1 Check order (one transaction; nothing is written unless every step passes)
0. **Guard**: the first statement of the transaction (§15.3).
1. Replay handling (§16). The key lookup and the replay checks run after the guard.
2. Renderer token (§13.1) → `renderer_version_required` / `renderer_version_mismatch`.
3. No config, schema 1, or required geometry missing → `tag_print_not_configured`.
4. `config_version` ≠ latest → `config_version_stale`.
5. P0 not active → `tag_print_physical_unconfirmed`.
6. Real labels: P6 not active → `tag_print_physical_unaccepted`.
7. Environment (§20.4): an unsupported browser → `print_environment_unsupported` (O-4, all print-creating requests); for real labels, the version-change status per O-10 → `print_environment_check_required` / `print_environment_changed`.
8. **Geometric fit** (§15.2 A), **for TEST ONLY and real labels alike**, including missing or invalid layout inputs (r8) → `tag_print_layout_invalid`.
9. Existing P4 checks: purchase and product locks (after the guard), per-label permissions, eligibility.
10. **Per-label content fit for the whole batch** (§15.2 C) → 422; the entire request is refused.
11. Insert the request row, label-log rows and link row (server renderer version, lineage, guard generation); commit; **then** the response is released (§15.5).

### 15.2 Fit validation (r4, r5: consistency with the browser output)

**A. Geometric fit** (configuration-level; a save **warning**, a print **blocker**):
- positive safe regions (no generic minimum: D7);
- boxes inside flags;
- no overlap of **enabled** boxes;
- the QR square within one printer dot;
- each enabled text box holds one line at its size (`size_pt × 0.3528 mm × line_factor` from the manifest);
- once P6 has set them: `size_pt ≥ min_legible_pt`, and the QR box can hold version 1 at `min_qr_module_dots`.

**B. Fonts, character repertoire and metrics: the same font files on the server and in the browser (r5)**

*B1. Font asset format (r5: resolves the WOFF2 / standard-library incompatibility)*
- The bundled label fonts are **uncompressed SFNT files: TrueType (`.ttf`) or OpenType (`.otf`)**. WOFF2 is **not used**: Python's standard library cannot decode WOFF2, because that needs Brotli decompression and glyph-table reconstruction.
- **The browser is served the same `.ttf`/`.otf` bytes** (`@font-face { src: url(...) format("truetype") }` or `format("opentype")`). The bytes the server measures are therefore byte-for-byte the bytes the browser renders, which the SHA-256 in the manifest proves. The cost is a slightly larger download (a few hundred KB, served locally and cached), which is acceptable for one shop PC.
- **Fonts are eligible only if the vendor publishes them as TTF or OTF.** Converting WOFF2 would need a font tool, which is **not proposed**. Using one would be a separate decision.
- **Metrics script: offline, build-time, Python standard library only** (`struct`, `hashlib`, `json`); no runtime dependency, and no new package. It reads:
  - the SFNT table directory;
  - `head` (`unitsPerEm`), `hhea` (`numberOfHMetrics`), `maxp` (`numGlyphs`) and `hmtx` (advance widths);
  - `cmap` format 4 (BMP, which includes ₹ U+20B9) and format 12;
  - **`name` (r6)**: formats 0 and 1 (format 1 language-tag records are ignored). It reads **name ID 5 (version string)**, plus IDs 1, 2 and 4 for identification. Record choice, in order: platform 3 (Windows) encoding 1 or 10, decoded as UTF-16BE, preferring language 0x0409; then platform 0 (Unicode), UTF-16BE; then platform 1 encoding 0, using the standard-library `mac_roman` codec. **If there is no decodable ID 5 record, the script fails.** The `head.fontRevision` value (16.16 fixed) is also recorded, as a secondary identifier only; vendors round it differently, so a mismatch with ID 5 is a warning, not a failure;
  - the `GSUB`/`GPOS` FeatureList and lookup coverage, for the shaping check in B3.

  If any table is in a form the script does not implement (e.g. only a format-14 or format-6 `cmap`), the script **fails** and the font is not eligible. It never guesses.
- A CI test re-runs the script on the committed font files and compares the result with the committed tables and `metrics_sha256`.
- **Font version verification (r6):** the manifest's `font_version` must equal the parsed name ID 5 string exactly (CI test). The manifest's SHA-256 pins the exact bytes, so the version string cannot change without the hash changing too.

*B2. Supported character repertoire, renderer version 1 (allowlist)*

| Class | Characters | Status |
|---|---|---|
| Latin letters and digits | `A`–`Z`, `a`–`z`, `0`–`9` | supported |
| Space | U+0020 only | supported. NBSP, tabs and other spaces are **refused**; nothing is converted silently. |
| Punctuation and symbols | `. , : ; - / ( ) & ' " # % + * @ _ ! ? =` | supported (ASCII only; typographic quotes, dashes and ellipsis are refused) |
| Rupee | ₹ U+20B9 | supported, **only if every bundled face contains it** (build test) |
| Hindi / Devanagari, other Indic, Arabic, Thai and other complex scripts; combining marks (Mn, Mc, Me); emoji; variation selectors; ZWJ/ZWNJ; control, format and private-use characters; unpaired surrogates | n/a | **refused** in renderer version 1 |

- The repertoire is part of the renderer manifest, so a change requires a renderer version bump and a new P6 (§13.1).
- **Every printed string is checked against the allowlist exactly as stored.** No normalisation, transliteration, substitution or removal.
- Any other code point → 422 `label_unsupported_character` `{product_id, tag_number, field, codepoint, position}`. The **whole batch** is refused under the rule in C below.
- **Product data is not restricted.** Saving a product with Hindi text stays allowed. Only *printing* such a field is refused, and the refusal says why.
- **O-5 APPROVED [OWNER] (r10): English-only labels for V1.** The B2 repertoire is the V1 repertoire. Hindi/Devanagari and other scripts are refused at print time (unchanged behaviour); product data is unaffected. M25 is no longer needed to decide O-5. It remains an optional data-quality check, to find printable fields that would be refused.

*B3. Why summing glyph advances is valid only for this repertoire (shaping strategy)*
- Complex scripts such as Devanagari need **shaping**: reordering (e.g. the `ि` matra), conjunct and half forms, reph, and mark positioning. These change which glyphs are drawn and their advances, so the sum of per-character advances is **wrong** for them. Measuring them correctly would need a shaping engine (e.g. HarfBuzz) on the server, which is a new dependency, and the browser's own shaping can differ by version. **This is not proposed. Such scripts are rejected, never measured approximately.**
- For the allowlist above, the browser maps each character to one glyph through `cmap`, with no reordering, provided no default-on OpenType feature substitutes or repositions glyphs:
  - CSS turns off the features it can control: `font-kerning: none; font-variant-ligatures: none; font-feature-settings: "kern" 0, "liga" 0, "clig" 0, "calt" 0, "dlig" 0; letter-spacing: 0; word-spacing: 0; text-rendering: optimizeSpeed`.
  - For the features CSS cannot reliably turn off (`ccmp`, `locl`, `rlig`, `rclt`, `mark`, `mkmk`, `curs`), the metrics script inspects `GSUB`/`GPOS`. If any lookup under these features has coverage that includes a repertoire glyph, the script **fails closed**. The fix is then to choose another font or remove that character from the repertoire. The same applies if the script cannot evaluate a lookup type's coverage.
- Under these conditions the line width is Σ advance × size ÷ `unitsPerEm`, which is exactly what the server computes. The remaining differences are sub-pixel layout and 203-dpi rasterisation, typically within a fraction of a dot. **The server prediction is therefore a close estimate, not a guarantee of exact browser rendering.** The safety margin (C), the browser check (B5) and the printed check (PT13) cover the gap.

*B4. Exact font assets and fallback prevention*
- The manifest lists, for each family key and style used (regular, bold, italic, bold-italic): **file name, format (`truetype`/`opentype`), font version string (`name` ID 5, parsed and checked by the B1 script), SHA-256, licence, source URL**.
- **Font: O-2 APPROVED [OWNER] (r10).** Select and bundle the font that **most closely matches, visually, the supplied physical jewellery tag references**. **No exact font identity is claimed** without evidence: the origin of the reference tags is Q2, which is open.
  - *Selection evidence:* a side-by-side comparison of candidate fonts against the reference tags (photos 2 to 4, at equal scale, plus printed proofs where available). The rationale is recorded as "visually closest; identity not established".
  - *Technical requirements still apply* (r5, r6): published as TTF or OTF; a licence permitting bundling; the full English repertoire including ₹ (U+20B9) in every face used; the GSUB/GPOS check passes; name ID 5 is present. If the visually closest candidate fails a requirement, the closest candidate that passes is chosen, and the reason is recorded.
  - *Family keys:* the selected font serves the family key used by the default template (Design v5). Any other family key (sans, serif or mono) needs a bundled font meeting the same requirements before it can print. Until then, print requests using it are refused (422 `label_font_unavailable`). Saving is unaffected, so the P3 schema is unchanged (F-9).
  - Font selection and validation are an **implementation prerequisite for any printing** (B-10), **not** an open owner decision. P6 (PT7, PT13) verifies the printed result.
- `@font-face` uses unique family names (`SilvixLabelSans` …) pointing only to the bundled files. The label CSS lists **no generic fallback**, so no system font can match.
- *Per glyph:* the server refuses every character outside the repertoire, and every repertoire character is in every face, so the browser never needs a fallback glyph.
- *Per font:* before printing, the client awaits `document.fonts.load()` for each face and requires `document.fonts.check()` to be true. Otherwise it does not print.

*B5. Browser text-width tripwire (r5: measures the text run, not the box)*
- **DOM structure.** Each text field is a fixed-size box element containing **one inline wrapper** `<span class="tl-run">` whose only child is the text node. The wrapper has `display: inline; white-space: pre` and no padding, border or transform. The box keeps its fixed size; the wrapper's width is set by its content.
- **Measurement.**
  - Where: the actual print DOM (the hidden print root at 1:1 CSS scale, with no preview zoom or transform), after the font check and before `window.print()`.
  - How: create a `Range` over the text node (`range.selectNodeContents(textNode)`) and read `range.getBoundingClientRect().width` (CSS px). As a cross-check, read the wrapper's own `getBoundingClientRect().width`; the two must agree within 0.5 px.
  - Conversion: CSS px → mm as `px × 25.4 / 96` (CSS px are independent of browser zoom).
  - `range.getClientRects().length` must be **1**, which means one line with no wrap.
  - The **parent box width is not used as the measured width.** It is used only for the overflow test: the run width must not exceed the box's inner width.
- **Comparison.** The response carries, for every text field of every label, `predicted_width_mm`: the raw advance sum without the safety margin.
  - Tolerance: |measured − predicted| ≤ `max(0.1 mm, 1 %)` (provisional, U5).
  - If **any** field exceeds the tolerance, wraps, or overflows its box, the client **does not open the print dialog**. It shows "Renderer mismatch: nothing was sent to the printer", with the failing fields and both widths, and records a client diagnostic for the §20.4 evidence. It does **not** retry, replay or print automatically.
- **Post-commit limitation (unchanged, §15.5).** The tripwire runs after the request is committed, so a tripped request stays in history as requested but not printed. The user prints again only after the cause is fixed, through a new request or a deliberate replay; nothing is automatic. The tripwire is detection, not a control: the server's content-fit check (C) remains the authoritative refusal.

**C. Per-label content fit, all-or-nothing for the batch**
- For **every label in the request** (inventory or TEST ONLY) and every enabled text field: the required width (Σ advances × size × (1 + safety margin)) must not exceed the box's inner length.
- QR: the payload's required version at the configured error level must give a module ≥ `min_qr_module_dots` (once set).
- Text below `min_legible_pt` → `label_unreadable`.
- **Batch rule (P4 all-or-nothing preserved):** if **any** field of **any** label fails, the **entire request is refused** (422 `label_content_overflow` / `label_unreadable` / `label_unsupported_character`), with `details.failures[]` listing every failing label and field (`product_id`, `tag_number`, `field`, `needed_mm`, `available_mm` or `codepoint`). **No request row, label-history row or link row is written.**
- **No automatic wrapping, shrinking, ellipsis or silent truncation.**
- Order (r5): the repertoire check (B2) runs before the width check, so a field is never measured with characters outside the repertoire. Both kinds of failure are collected into the same `failures[]` list for the whole batch.

**D. Physical verification of the predictions (P6):** PT13 (§21.1) compares *printed* widths of the **synthetic calibration fixtures** (§21.4) with the server's `predicted_width_mm` for every family, style and size configured. PT6 prints the boundary fixture. S3b-style post-acceptance checks repeat this on the first real labels, which carry ₹ and real data.

**E. Why bold, italic, alignment and visibility stay outside F2 (D1):**
- bold and italic widths are measured per label on every request with their own metric variants;
- alignment cannot change whether text fits;
- an enabled optional field's box placement is already in F2, and overlap and fit are re-checked per request.

Font family and size stay in F2 because legibility (glyph height and stroke at 203 dpi) is physical and only P6 can prove it.

### 15.3 Concurrency: concrete serialisation (r4)

**A. One guard row, one helper.** `acquire_physical_guard(session, bump: bool)` issues, **as the very first SQL statement of the transaction**:
- `bump = False`: `UPDATE tag_print_physical_guard SET generation = generation WHERE id = 1 RETURNING generation`
- `bump = True`: `UPDATE tag_print_physical_guard SET generation = generation + 1 WHERE id = 1 RETURNING generation`

This is the project's existing `lock_row` technique (`app/common/locking.py`: a no-op UPDATE as the first statement takes a real write lock on both engines). No `SELECT … FOR UPDATE` is used, because SQLite ignores it.

| Operation | Calls the guard | Bump | Where |
|---|---|---|---|
| Print / reprint request, TEST ONLY request | yes | **no** | first statement of **each attempt** in `printing._run` (before the first `_replay`) |
| Replay (same key) | yes | **no** | the same `_run` attempt |
| Config save (any) | yes | **yes** | first statement in `service.save` |
| P0 confirm (initial or replacement), P0 revoke | yes | yes | `physical.py` |
| P6 test run (full or spot-check) | yes | yes (it can change the environment status: §20.4) | `physical.py` |
| P6 accept, P6 revoke; owner risk accept and revoke (r9); post-acceptance verification (r9) | yes | yes | `physical.py` |
| Limit resolution, limit revoke | yes | yes | hardware-limits service |
| Read-only endpoints (readiness, preview, history) | **no** | n/a | the result is advisory and decides nothing |

**B. PostgreSQL behaviour**
- **Lock and lifetime:** the UPDATE takes a row-level lock on the single guard row, held **until COMMIT or ROLLBACK** of that transaction. Every other transaction's guard UPDATE waits for it.
- **Fresh reads after the lock:** at READ COMMITTED (PostgreSQL's and the project's default; these transactions must not run at REPEATABLE READ), each statement after the lock is granted takes a new snapshot. A waiting print therefore sees the revocation or config version committed by the holder. (At SERIALIZABLE the waiter would instead fail with a serialization error, which is safe and maps to 503.)
- **Holding period:** from the guard UPDATE through the readiness reads, purchase and product locks, content fit, inserts, and commit. The response is sent only after commit.
- **Timeouts:** a waiting transaction gives up at the configured `lock_timeout` (or the statement timeout) → `DBAPIError` → `_run` rolls back → the existing handler returns 503 `database_busy`. Nothing is written and the key stays unused, so the client retries with the same key.
- **Throughput:** prints serialise against each other as well. That is acceptable for one shop. A later optimisation (`SELECT … FOR SHARE` for prints on PostgreSQL only) is not proposed now.

**C. SQLite behaviour** (default rollback-journal mode; pysqlite default 5 s busy timeout; Python 3.12 legacy transaction control)
- **Early write lock:** with legacy transaction control the driver emits `BEGIN` (deferred) immediately before the first DML. Because the guard UPDATE is the **first statement**, BEGIN and the UPDATE run together and the connection takes the database **RESERVED (write) lock before any read**. That is equivalent to `BEGIN IMMEDIATE`, with no engine-wide change. Only one connection can hold RESERVED, so gate checks and writes of all participants are serialised.
- **No stale snapshot:** no read precedes the lock in the transaction, so `SQLITE_BUSY_SNAPSHOT`-type upgrade failures cannot occur, and every read sees all previously committed writes.
- **"First statement" is enforced by a test:** a SQLAlchemy `before_cursor_execute` listener asserts that, in every guarded operation, the guard UPDATE is the first statement after BEGIN.
- **Busy or locked:** waiting beyond the busy timeout raises `OperationalError: database is locked`. Commit can also wait for readers to release SHARED locks in rollback-journal mode. Either error → `_run` (prints) or the request's transaction (other writers) **rolls back the whole transaction** → 503 `database_busy`. SQLite transactions are atomic, so **no partial writes** are possible; the key stays unused.

**D. Generation semantics (r4, item 6)**
- **Scope:** one counter, scoped to **physical-readiness state**. It is not a global database counter and not per request.
- **It increments only on committed writes that can change a print-gate decision:** config saves, P0 confirm and revoke, test runs, P6 accept and revoke, limit resolve and revoke.
- **It is never an input to validity.** P0, P6 and replay decisions use only fingerprints, lineages and revocations (§14.1, §16). The generation is (1) an ordering witness for tests and audits, and (2) the trigger backstop (E).

| Change | Bumps the generation? | Validity effect |
|---|---|---|
| Physical geometry value change (config save) | yes (as a save) | F1v changes → P0 and P6 inactive |
| Measurement evidence change (config save) | yes (as a save) | F1e changes → P0 inactive until a replacement confirmation; P6 continues afterwards |
| Printer-setting change (config save) | yes (as a save) | F2 changes → P6 inactive |
| P6 placement change (config save) | yes (as a save) | F2 changes → P6 inactive |
| Non-physical text or styling change (config save) | yes (as a save, because it creates a new latest version) | **no fingerprint changes**; P0 and P6 unaffected; replays unaffected (§16) |
| Print / TEST ONLY request creation | **no** (no-op lock) | none on anything else |
| Replay | **no** (no-op lock, no write) | none |

So an ordinary request can **never** invalidate another request's replay: it does not bump the counter, and even a bump would not affect validity.

**E. Database triggers as a backstop** (for a future code path that forgets the guard):
- BEFORE INSERT on `tag_print_request_physical`: abort if
  - the referenced acceptance has a revocation;
  - the referenced lineage's head has a revocation;
  - or `NEW.guard_generation <> (SELECT generation FROM tag_print_physical_guard)`, meaning a readiness-changing write committed after the request read its state.
- BEFORE INSERT on acceptances: abort if the lineage is revoked; if the run outcome is not `passed_full`, or `passed_limited` with an O-9 reference; or if any referenced risk acceptance is revoked (r9).
- BEFORE INSERT on confirmations of kind `evidence_replacement`: abort if the predecessor is revoked or is not a head.

Under PostgreSQL READ COMMITTED a trigger sees only committed rows, so triggers **alone** are not sufficient. With the guard they make a missed lock fail loudly instead of silently. SQLite triggers run inside the write-locked transaction.

**F. Separate-connection concurrency tests** (two real connections or sessions to the same database; a test hook pauses connection A after its gate reads; PostgreSQL in a CI job, since today's PostgreSQL-only tests are skipped locally)

| # | Scenario | PostgreSQL expected | SQLite expected |
|---|---|---|---|
| C1 | **Print vs P0 revocation:** (a) A = print holds the guard; B = revoke the head | B blocks (seen in `pg_locks`, or B's short `lock_timeout` → 503); A commits (link generation g); B then commits (revocation g + 1). Invariant holds. | B gets `database is locked` after its busy timeout → 503, nothing written; after A commits, B's retry succeeds |
| | (b) A = revoke holds; B = print | B waits, then reads the revocation → 409 `tag_print_physical_unconfirmed`; no request rows | B → 503 while A holds; B's retry after A's commit → 409; key unused |
| C2 | **Print vs P6 revocation:** (a) and (b) as C1 | as C1; (b) → 409 `tag_print_physical_unaccepted` | as C1 |
| C3 | **Print vs config save:** (a) print first; (b) save first | (a) the save waits; the print commits on the old version; then the save. (b) The print waits, then → 409 `config_version_stale` | (a) the save → 503, retry OK. (b) Print → 503, retry → 409 stale |
| C4 | **Acceptance vs revocation of its lineage** (or of the run's prerequisites) | the second waits; if the revocation was first, the acceptance → 409 `tag_print_physical_unconfirmed`; if the acceptance was first, the revocation ends it | the second → 503; its retry gives the same logical outcome |
| C5 | **Replay vs revocation:** A = replay of an accepted request; B = revoke the acceptance | replay first: the stored response is returned (released before the revocation; §15.5); B then commits. Revocation first: the replay → 409, response **not** released | the same logical outcomes, with 503 + retry in place of waiting |
| C6 | **Replacement vs revocation of the same head** | serialised; whichever is second sees the first (replacement then revoke → the lineage ends; revoke then replacement → classified `initial`, new lineage) | as PostgreSQL, with 503 + retry |
| C7 | **Stress:** 50 concurrent print tasks with interleaved revocations, saves and re-acceptances | afterwards: the §15.3 invariant over all rows (no link row with `guard_generation ≥` a revocation's generation of anything it relied on); no 500s | the same; failures only as 503 |
| C8 | **Triggers:** direct inserts bypassing the service (revoked acceptance; stale generation; replacement of a non-head) | abort | abort |
| C9 | **First-statement rule:** a statement-order listener on every guarded operation | the guard UPDATE is first | the guard UPDATE is first |

### 15.4 Invariant
For every link row L: no revocation R of L's acceptance, of L's lineage, or of a limit resolution L relied on has `R.guard_generation ≤ L.guard_generation`. And the config version L used was the latest at `L.guard_generation`.

### 15.5 Point of no return (r4)
- A request's payload (layout and values) is released to the browser **only after its transaction has committed**. From that moment the browser may print it. **A later revocation cannot recall, cancel or undo a payload already delivered**, a print dialog already open, or labels already printed. The server does not claim otherwise.
- What a revocation guarantees: every request **committed after it** is refused, and every **replay** evaluated after it is refused without releasing the stored response (§16).
- The P5 client keeps a released payload only until its single print dialog closes, and never re-prints it automatically. A user who still needs labels after a revocation must create a new request once the gate allows it.
- Operational note for revocation: labels printed from payloads released before the revocation should be checked physically and, if wrong, voided through the normal reprint workflow.

## 16. Idempotent replay gate (D4; r4)

**Today [CODE]:**
- `_run` → `_replay(session, key, req_hash, user)` → `request_key_reused` / current label permissions (403) / `{**rec.response, "replayed": True}`.
- `_replay` runs again under the locks inside `accept()`.
- Authentication is re-checked per call by the route dependency.

**Proposed** (all after the guard, which r4 places first in each `_run` attempt):

| Step | Check | Refusal (409; nothing written; stored response **not** released) |
|---|---|---|
| a | the renderer token header equals the server version (§13.1) | `renderer_version_mismatch` / `renderer_version_required` |
| b | a link row exists for `rec.id` (pre-V2 requests have none) | `print_request_layout_stale` (`reason: "no_physical_fingerprint"`) |
| c | the link row's `renderer_version` (the server value stored at acceptance) = current version | `print_request_layout_stale` (`reason: "renderer_changed"`) |
| d | **P0 active now** (§14.1) **and** its lineage = the link row's `lineage_id` (an evidence replacement in the same lineage is fine; a revoked lineage is not) | `tag_print_physical_unconfirmed` |
| e | the link row's `f2` = current F2 (the physical layout fingerprint, which contains F1v) | `print_request_layout_stale` (`reason: "layout_changed"`) |
| f | real labels: the link row's `acceptance_id` is not revoked, and P6 is active now in the same lineage | `tag_print_physical_unaccepted` |
| g | environment check (§20.4): O-4 browser support; real labels also per O-10 | `print_environment_check_required` / `print_environment_changed` |
| h | all pass | return the stored response unchanged |

**r4 change from r3:**
- Step d uses the **lineage**, not F1e equality, so an evidence-only replacement does not refuse replays whose physical layout is unchanged. The layout is checked by F2 in step e.
- A deliberate revocation still refuses them (step d or f).
- **Pre-V2 history** is never replayable (step b) and never modified.
- Other D4 guarantees are unchanged:
  - nothing written;
  - the key stays bound to its original row, so a new key is required;
  - precedence is 401 → route 403 → key reuse → label permissions 403 → physical 409;
  - the P5 client marks the operation *superseded* and never calls `window.print()`.

## 17. Confirmation invalidation rules (r4)

| Change | F1v | F1e | F2 | P0 | P6 |
|---|---|---|---|---|---|
| Any measured value, tail direction or feed orientation, `split_kind` | ✓ | ✓ | ✓ | **invalid** (a new lineage is needed) | **invalid** |
| Evidence only (status, instrument, accuracy, readings, span or intervals; same derived values) | n/a | ✓ | n/a | **invalid** until an **evidence replacement** confirmation | **continues** after the replacement (same lineage) |
| (r6) Owner-baseline estimate later replaced by an instrument measurement with the **same** value | n/a | ✓ | n/a | invalid until an evidence replacement (basis `measured` if no estimates remain) | **continues** |
| (r6) Owner-baseline estimate replaced by a **different** measured value | ✓ | ✓ | ✓ | invalid (new lineage) | **invalid** |
| (r7) Layout input changed (margin or keep-out width) | n/a | n/a | ✓ | unchanged | **invalid** |
| (r7) Layout-input rationale edited only | n/a | n/a | n/a | unchanged | unchanged (audited) |
| (r7) A D8 key edited away from its D8 value while still `estimated` | ✓ | ✓ | ✓ | invalid, and **not re-confirmable** until it is measured or a new owner decision exists | invalid |
| `method.note`, recorder stamps | n/a | n/a | n/a | unchanged | unchanged |
| **Deliberate P0 revocation** (head) | n/a | n/a | n/a | invalid; the lineage ends | **permanently** invalid for that lineage; re-confirmation starts a new lineage and needs a new P6 |
| P6 acceptance revoked | n/a | n/a | n/a | unchanged | invalid |
| (r9) Referenced owner risk acceptance (O-8 or O-9) revoked, or out of scope (printer, firmware or F2 changed) | n/a | n/a | n/a | unchanged | **invalid** |
| (r9) Limited acceptance: post-acceptance verification failed | n/a | n/a | n/a | unchanged | **invalid** (revoked by procedure) |
| (r9) Layout rationale edited only | n/a | n/a | n/a | unchanged | unchanged; the acceptance keeps its own `accepted_rationale` |
| `GEOMETRY_MODEL` changed | ✓ | ✓ | ✓ | invalid (all) | invalid (all) |
| `LABEL_RENDERER_VERSION` (manifest: fonts, metrics, fit, QR, CSS) bumped | n/a | n/a | ✓ | unchanged | **invalid** (all) |
| Relied-upon limit resolution revoked | ✓ | ✓ | ✓ | invalid | invalid |
| New limit resolution that becomes governing (r5: latest statement date) | ✓ if relied upon or tightening | ✓ | ✓ | invalid if the basis changes | invalid if the basis changes |
| New resolution that does not govern, or that the geometry neither relies on nor is tightened by | n/a | n/a | n/a | unchanged | unchanged |
| Printer firmware change (`printer_firmware`) (r5) | ✓ only if a relied-upon resolution stops applying | ✓ (same condition) | ✓ | invalid only under that condition | **invalid** |
| Printer block (serial, detection, sensor, method, page basis, rotation, offsets, `min_legible_pt`, `min_qr_module_dots`) | n/a | n/a | ✓ | unchanged | **invalid** |
| Placement (positions, sizes, rotations, flags; QR enabled, size, error level; text font and size) | n/a | n/a | ✓ | unchanged | **invalid** |
| Captions, values, bold, italic, alignment, optional visibility | n/a | n/a | n/a | unchanged | unchanged (fit re-checked per request) |
| Browser, OS, driver, settings, firmware changes outside Silvix | n/a | n/a | n/a | unchanged | per **§20.4** (full re-acceptance, or a spot-check, per class; **O-10**) |

## 18. Adjustable Physical Tag Layout (Settings → Tag Print Configuration; P5 scope)

The section sits in the same page and the same versioned save as the template, visually separate from field styling. **Permission: `tag_print_settings:manage`** to view and edit.

1. **Readiness banner** from `GET /physical/readiness`:
   - state 1 / 2 / 3, with who confirmed or accepted and when;
   - "Changes since confirmation / acceptance" when the editor differs from the confirmed or accepted snapshots;
   - D6 notice when the liner exceeds the **effective** roll-width maximum (110 mm unless a §11.5 resolution applies), naming the limit's source;
   - renderer version and effective limits (r3).
2. **Measurement rows** grouped as Media · Complete tag · Printable body · Tail (not printable) · Flags and line · Printer (affects acceptance only). (r7) A separate **Layout choices** group holds the safe margins and the keep-out width. Each has a value, a required rationale and server stamps, and is labelled "Layout choice", with no status, instrument or accuracy. Each row shows:
   - the property name and **unit (mm)**;
   - a numeric input, 2 dp (e.g. 100.7, 15.0, 3.1);
   - a **status selector** (Measured / Estimated / Unconfirmed). Measured needs a measured-type instrument;
   - instrument, accuracy and readings;
   - **recorded by / at** (read-only, from the server);
   - a chip: Unknown · Estimated · Unconfirmed · Measured · *Confirmed* (matches the active P0 snapshot);
   - when readings are entered, the value is shown as **derived** (mean of the readings) and is not separately editable (r3).
3. **Pitch row:** span and number of intervals; the pitch is derived.
4. **Limits** shown with their source text (manual-conservative values, §8).
5. **Blank stays blank.** Nothing is pre-filled; 100 × 15 appears nowhere in code or defaults.
6. **Field-level errors and warnings** from the server's `field_errors` and `warnings`. Client mirrors give instant feedback but are not authoritative.
7. **Live schematic preview** from **unsaved** editor state, redrawn on every change:
   - liner;
   - complete tag outline;
   - printable body;
   - hatched **non-printable tail**;
   - fold or split line with its keep-out band;
   - **safe printable regions**;
   - gap and next tag (feed schematic, pitch);
   - sensor marker;
   - template boxes inside the safe regions.

   Unknown geometry is drawn dashed and labelled "Unknown"; estimated values are drawn with an "Estimate" tint. The preview is never used for print requests (the APIs read only the saved version), and **it is never evidence of physical readability** (D7).
8. **Actions:**
   - **Save Settings:** a new version; server stamps; invalidation shown at once.
   - **Discard Changes:** restores the last saved values, including physical.
   - **Restore Defaults:** template only; physical, printer and Shop Code preserved.
   - **Confirm measurements…** (`tag_print_physical:confirm`). Enabled only with no unsaved edits. Opens a summary of every value with unit, status, instrument, accuracy, readings and recorder, the limit basis, the derived safe regions, warnings and blockers, plus the required checkbox: "I have physically measured these dimensions and checked this geometry against the actual tag stock."
     (r6) **Two modes, chosen by the server from the data:**
     - *Measured:* every required value is `measured`. The checkbox text is as above.
     - *Owner baseline (D8):* some values are `estimated`, and each matches the D8 decision record (r7, §11.8). Estimates that don't match are listed as "Not owner-approved: measure, or obtain a new owner decision", and confirmation is disabled. Each is shown as **"Estimated (photo analysis) · owner baseline"**, never as measured, and the dialog does not show the "physically measured" text. Required checkbox: "I approve the recorded baseline values for the current tag stock as the owner-approved working baseline. Values marked *estimated* come from photo analysis; no new measurement was performed for this confirmation. P6 printer calibration and acceptance are still required before real inventory labels are printed."
     - `unconfirmed` values can never be confirmed in either mode.
   - **Record P6 test run…** (`tag_print_physical:accept`). The printer PT1 to PT13 and scanner S1 to S9 item records (§20.2), with per-item results **FULL_PASS / PARTIAL / NOT_RUN / BLOCKED / FAIL / NOT_APPLICABLE**; the outcome is derived by the server and shown as is (r9, §20.2).
   - **Record owner risk acceptance…** (r9; a separate dialog, never part of the acceptance). Only O-8/O-9 decisions approved in code; shows the discrepancy or limitation, the evidence, and the required rationale and acknowledgement (§20.6).
   - **Record P6 acceptance…** (`tag_print_physical:accept`). Selects a qualifying run (`passed_full`, or `passed_limited` with an active O-9 record) on the current F2, plus the required risk-acceptance references, plus evidence and acknowledgement. (r7) The acknowledgement lists every layout input with its value and rationale: "I approve these layout choices as verified by the recorded P6 run."
   - **Hardware limit resolutions…** (`tag_print_settings:manage`; r4). Record or revoke a documented TVS-E limit (§11.5); shows conservative vs effective values.
   - **Revoke…** for each level, reason required. A P0 revocation applies only to the lineage head and ends the lineage permanently (§14.1). The dialog says so, and that a new P6 will be needed.
   - **Re-confirm evidence**: when only evidence changed, the confirm dialog states "evidence replacement: the existing P6 acceptance continues" (§14.1).
   - **Print test label** (`tag_print:print`) appears in states 2 and 3; the server enforces this regardless.

## 19. Permission matrix (D5)

| Action | manage | print | reprint | log:read | physical:confirm | physical:accept | inventory:read |
|---|---|---|---|---|---|---|---|
| View / edit configuration, Physical Tag Layout, Save, Discard, Restore | ● | | | | | | |
| View configuration versions | ● (or) | | | ● (or) | | | |
| Item preview (PT4a) | ● (and) | | | | | | ● (and) |
| View readiness | ● (or) | ● (or) | ● (or) | ● (or) | | | |
| **Confirm P0 / revoke P0** | | | | | **●** | | |
| **Record P6 test runs; accept P6 / revoke P6** | | | | | | **●** | |
| **Record / revoke a hardware limit resolution (§11.5; r4)** | **●** | | | | | | |
| Physical history | ● (or) | | | ● (or) | | | |
| TEST ONLY label (gate states 2 and 3) | | ● | | | | | |
| First print (gate state 3) | | ● | | | | | |
| Reprint (gate state 3) | | | ● | | | | |
| Request and label history | | | | ● | | | |

- New codes go in `app/rbac/permissions.py` (group `tag_printing`):
  - `tag_print_physical:confirm`: "Confirm the measured physical tag layout (P0) and revoke that confirmation";
  - `tag_print_physical:accept`: "Record P6 test runs, record or revoke the physical printing acceptance (P6) that enables real tag printing" (r4: manufacturer-limit resolutions moved to `tag_print_settings:manage`; no third code).
- One user may hold all codes (Q6 / D5). No maker-checker.
- Confirm and accept are separate audited events.
- Roles with `*` hold them implicitly; others receive them only by explicit grant.

## 20. P6 physical acceptance: composition, recording and minimum criteria (r3, R6)

### 20.1 What P6 consists of (r9)
A P6 acceptance is based on **one test run** (§14.2 `tag_print_physical_test_runs`, `kind = full`) whose **server-derived outcome** is `passed_full`, or `passed_limited` under §20.5. The run covers:
1. **Printer tests PT1 to PT13** (§21.1), on the TVS LP 46 NEO with TEST ONLY labels. Each item has its own recorded result (§20.2). **Listing a test here does not mean it passed.**
2. **Scanner tests S1 to S9** (§21.2), with the TVS BS-i201s WL and its own receiver.
3. **Configuration evidence**:
   - W1 to W9 (§24);
   - the self-test page and sensor-waveform printouts;
   - media and ribbon identification (§23);
   - printer serial and scanner serial.
4. **Q1 answers** recorded in the PT5 item (§11.7 table), whether or not O-7 is approved.
5. **U10:**
   - U10-B (PT2, PT3, PT4, PT10) must be `FULL_PASS`;
   - plus U10-A resolved (TVS-E written clarification), **or** an active O-8 risk-acceptance record (§20.6).

The run's `f2`, `config_version` and layout snapshot are **derived by the server** from its referenced TEST ONLY requests (§11.6 step 5). Exploratory runs (e.g. stepping the QR size down to find the minimum) are recorded too, but only a run whose `f2` equals the current F2 can support an acceptance.

### 20.2 Recording each test item (in the run's `checklist`; r9 status model)

```jsonc
{
  "item": "PT6",                          // PT1–PT13, S1–S9
  "result": "PARTIAL",                    // FULL_PASS | PARTIAL | NOT_RUN | BLOCKED | FAIL | NOT_APPLICABLE
  "scope_performed": "TEST ONLY marking and box frames; server boundary-check report",  // required for PARTIAL
  "scope_missing": "printed long business text (₹99,99,999.00, long description, boundary strings)", // required for PARTIAL and BLOCKED
  "blocked_by": null,                     // required for BLOCKED, e.g. "P4-X1 not authorised (O-6)"
  "na_reason": null,                      // required for NOT_APPLICABLE; only where allowed
  "measurements": { "...": "item-specific numbers (counts, mm readings, distances)" },
  "evidence_refs": ["photo-…-PT6-01.jpg", "request:184"],
  "tested_by": "name or user id",
  "tested_at": "…",
  "note": ""
}
```

| Item result | Meaning | Counts as a pass? |
|---|---|---|
| **FULL_PASS** | performed with the **full scope** defined in §21 and meets every §20.3 criterion | yes |
| **PARTIAL** | performed with a **reduced scope**. Everything performed met its criteria, but part of the defined scope was not performed (`scope_missing`). | **never** a full pass |
| **NOT_RUN** | not performed | no |
| **BLOCKED** | cannot be performed because a prerequisite is unavailable (`blocked_by`) | no |
| **FAIL** | performed, and a criterion was not met | no |
| **NOT_APPLICABLE** | not applicable, with a reason; allowed only where §20.3 permits (PT5 under Q1) | neutral |

**Run outcome (derived by the server; never entered by a user):**

| Outcome | Condition | Can support |
|---|---|---|
| `failed` | any item `FAIL` | nothing |
| `passed_full` | every mandatory item `FULL_PASS`, or `NOT_APPLICABLE` where allowed; every numeric criterion verified from `measurements` | a **full** acceptance |
| `passed_limited` | as `passed_full`, except that **only PT6 and/or PT13** are `PARTIAL`, with the §20.5 minimum reduced scope performed and `blocked_by`/`scope_missing` naming P4-X1 (O-6) | a **limited** acceptance, **only** with O-9 (§20.5) |
| `incomplete` | anything else: any `NOT_RUN` or `BLOCKED`; any `PARTIAL` outside {PT6, PT13}; or PT6/PT13 below the minimum reduced scope | nothing |

- Runs of every outcome are stored, which keeps the full history.
- The UI, audit and history show each item's own result. A run or acceptance is never summarised as "PT1 to PT13 passed" unless every item is `FULL_PASS` or allowed `NOT_APPLICABLE`.
- A `passed_limited` run is shown as **"passed with limitation: PT6 PARTIAL, PT13 PARTIAL (P4-X1 not authorised)"**.

### 20.3 Minimum acceptance criteria

All numeric thresholds are **provisional** (D2 spirit). They must be justified from the measurement method and observed variation before being made permanent.

| Area | Item(s) | Minimum to pass |
|---|---|---|
| Gate behaviour | PT1 | a real print refused with `tag_print_physical_unaccepted`; TEST ONLY accepted |
| Feed and sensor | PT2 | 20/20 labels, one per tag; 0 skipped, doubled or mis-registered; 0 error LEDs; the tear falls in the gap |
| Alignment (start of run) | PT3 | per §21.3: max \|deviation\| ≤ **0.5 mm** (provisional) on every reading, *after* any offset correction |
| Alignment (batch drift) | PT4 | per §21.3: max \|deviation\| ≤ **0.5 mm** and range ≤ **0.5 mm** (provisional) |
| Fold and attachment | PT5 | for each of ring, chain and bangle: no print in the keep-out; both blocks fully readable (Q1 permitting) |
| Margins and clipping | PT6 | with the **boundary fixture** (§21.4): every field's text prints entirely inside its box; nothing touches the body edge, fold or tail; ₹ renders; the TEST ONLY marking is fully visible |
| Legibility floor | PT7 | `min_legible_pt` established: the smallest size legible at 30 cm by two people, in **regular and bold**, for each font family used; recorded in the printer block |
| QR minimum | PT8 | `min_qr_module_dots` established: the smallest module size with 20/20 first-attempt reads (S8 distances) on flat TEST ONLY labels; recorded in the printer block |
| Batch consistency | PT9 | the dialog opens once per request; printed labels equal the stored request history |
| Print quality | PT10 | QR edges sharp; no voids or streaks across 20 labels at the recorded darkness and speed |
| Recovery | PT11 | paper end or head open: error LED; no unrequested reprint |
| Replay rule | PT12 | after an offset change, replaying an earlier TEST ONLY key → 409 `print_request_layout_stale`; nothing written |
| Width prediction (r4, r5) | PT13 | with **both fixtures** (§21.4), for every font family, style and size configured: each printed text run, measured with a calliper or 0.1 mm loupe, is within `max(0.25 mm, 3 %)` (provisional) of the server's `predicted_width_mm`, and **never** beyond its box; the client tripwire reported no mismatch. Without P4-X1: `TEST ONLY` strings only, recorded as a limitation (§21.4). |
| Scanner identity and HID | S1 | 10/10 reference tags read exactly |
| Historical format | S2 | 10/10 (leading zeros preserved) |
| Printed QR | S3a | 20/20 TEST ONLY labels decode to exactly `TEST ONLY` |
| Exact entry | S4 | 10/10 into Find Asset and 10/10 into Add Sale, exact |
| Characters | S5 | 50/50 identical; 0 dropped, added or duplicated characters |
| Case and whitespace | S6 | case preserved with Caps Lock on and off; 0 stray spaces |
| Enter suffix | S7 | exactly one Enter, no Tab or prefix, 10/10 |
| Angles and distance | S8 | flat: 20/20 at the working distance chosen for the counter; tilted ±30°: ≥ 9/10; attached (ring, chain, bangle): each read within 3 attempts; the measured working range is recorded |
| Wireless | S9 | 0 lost scans over 100 scans across counter positions; reconnects after 30 minutes idle; pairing survives a recharge |
| Evidence | n/a | W1 to W9, self-test, waveform, media and ribbon, both serials present |
| Specification discrepancy (r8, r9) | U10 | PT2, PT3, PT4 and PT10 **`FULL_PASS`** (operational compatibility only); **plus** a TVS-E clarification (U10-A) **or** an active O-8 record (§20.6) |
| PT6, PT13 scope (r9) | PT6, PT13 | `FULL_PASS` (with P4-X1 fixtures) for a full acceptance; `PARTIAL` with the §20.5 minimum reduced scope **only** for a limited acceptance with O-9 |

Not-applicable items: PT5 only if Q1 establishes that the tag is never folded or attached in a way that affects print (reason required). No scanner item may be N/A.

**S3b (post-acceptance verification, not part of the gate):** scan the first 20 real labels printed after acceptance. Any failure → revoke the acceptance by procedure and repeat the run. The TEST ONLY payload (`TEST ONLY`) and real Tag Numbers may need different QR versions; the per-label QR module check (§15.2 B) is what guarantees real payloads meet `min_qr_module_dots`.

### 20.4 Print-environment policy: browser, OS, driver and settings (r4, r5; r10: **O-4 APPROVED**, version-change gating **OPEN as O-10**)

**O-4 APPROVED [OWNER] (r10): the supported browsers are current stable desktop Google Chrome and Microsoft Edge.** Design consequences:
- **Other browsers are refused.** Print-creating requests (print, TEST ONLY, replay) from any other browser, or from mobile, are refused with 409 `print_environment_unsupported`.
  - Detection uses the `X-Tag-Print-Env` brand list. It is an untrusted signal: it catches accidental use, not deliberate spoofing.
  - The release channel cannot be detected reliably (a beta build reports the same brand). "Current stable" is therefore an operating rule: automatic updates stay on, on the stable channel, recorded in M24/W evidence.
- **Which browser was used** is recorded in each P6 run and acceptance (Chrome or Edge).
- **Version changes are still open.** "Current stable" browsers update themselves. How version changes are handled (the change classes below, and whether real printing is blocked while a spot-check is pending) is the remainder of the former O-4. It is now **OPEN decision O-10**, with the recommended default unchanged.

**What is recorded at acceptance** (`environment`, in the run and the acceptance):

| Element | How it is captured | Trust |
|---|---|---|
| Browser brand and **full version**; engine (Chromium / other) and engine major | the client reads `navigator.userAgentData.getHighEntropyValues(["fullVersionList", "platformVersion"])` (Chromium) and sends it with the run | client-reported |
| OS platform and **build** (Windows 10 vs 11 via `platformVersion`; full build from W1) | the same, plus the W1 `winver` evidence | client-reported plus evidence |
| Printer driver name and version, port | W2 to W4 evidence (the browser cannot read these) | operator evidence |
| Print settings: paper size, media type, print method, darkness, speed, position adjustments; browser print-dialog settings (scale 100 %, margins none, headers and footers off) | W5, W6 screenshots; dialog settings recorded in the run | operator evidence |
| Printer firmware, serial | W8 self-test; `printer_serial` | operator evidence |

(r9) A spot-check run qualifies only if each of its items is `FULL_PASS`. The exception is PT13, which may be `PARTIAL` (`TEST ONLY` strings) when the active acceptance is limited under O-9. "Passed" below means qualifying in this sense.

**Change classes: recommended default (r5; now part of OPEN decision O-10, not approved):**

| Class | Changes | Required action |
|---|---|---|
| **Full re-acceptance** | a different browser product (including Chrome ↔ Edge, r10), or a different engine; an OS **major** change (Windows 10 ↔ 11); a different workstation; any printer **driver** name or version change; any driver print setting above; a printer **firmware** change (`printer_firmware` is in F2, so P6 ends automatically once it is recorded); a different printer unit (`printer_serial`, automatic) | revoke the acceptance (procedure), then a new **full** P6 run and acceptance |
| **TEST ONLY spot-check** | **any browser engine version change** (any difference in the full version string, including minor and patch updates); an OS build change within the same major version | a passed **`spot_check` run** on the current F2: 3 TEST ONLY labels (the fixture labels of §21.4 if P4-X1 is authorised); PT3 readings on those 3 labels (max \|d\| ≤ 0.5 mm, provisional); PT13 on the configured sizes; the client tripwire passes; S3a 10/10 scans |
| **Record only** | none under the recommended default | n/a |

*Alternative the owner may choose instead:* treat browser minor and patch changes as record-only and spot-check only major versions. This means fewer spot-checks, at the risk of an unverified rendering change.

**How Silvix detects a change**
- Every print, TEST ONLY and replay request carries an **environment header** (`X-Tag-Print-Env`: brand, full version, platform version). Like the renderer token, it is an **untrusted compatibility signal**, not a security control: its purpose is to catch accidental drift. It is not in the request hash.
- The server compares it with the environment of the **latest passed run** (full or spot-check) in the active acceptance's lineage:
  - a **spot-check-class** difference → environment status `spot_check_required`;
  - a detectable **full-class** difference (brand, engine, OS major) → `reacceptance_required`.
- Driver, print-setting and firmware changes are **not detectable** by the browser. They remain under the procedure: record the new firmware (which ends P6 through F2), or revoke for driver and settings changes, then re-run.
- A missing header on a print-creating request → `print_environment_unknown`, treated as `spot_check_required`.

**Recommended default for O-10 (OPEN; not approved by this document):**
1. **Real printing is blocked** while a required spot-check is pending: 409 `print_environment_check_required`. A full-class difference → 409 `print_environment_changed`. TEST ONLY stays allowed, so the spot-check can be run.
2. **Managed browser updates** wherever practical: updates are applied on a planned day, followed straight away by the spot-check.
3. **Any browser engine version change** → TEST ONLY spot-check.
4. **Browser product or engine change, OS major change, printer driver change, firmware change** → full re-acceptance, where applicable.

| Option | Real labels while pending | TEST ONLY |
|---|---|---|
| **(a)+(c) Block, with managed updates (recommended)** | 409 until a passed spot-check for the new environment is recorded; updates are scheduled so this rarely interrupts sales | allowed |
| (a) Block only | as above, with updates whenever the browser applies them | allowed |
| (b) Grace period | allowed for N days with a banner, then as (a) | allowed |

Until O-10 is decided, the environment is **recorded** in runs and acceptances, the O-4 browser check (unsupported → refused) **is** active, and the version-change gate step (§15.1 step 7) is **not** active.

### 20.5 Limited P6 acceptance without P4-X1 (r9; r11: **O-9 approved as a design capability only**; each use needs a separate recorded owner approval)

**Is P6 acceptance possible while PT6 and PT13 are incomplete?**
- **Not by default.** Without P4-X1 (O-6, unauthorised), PT6 and PT13 can only be `PARTIAL`. A `passed_limited` run cannot support any acceptance unless the owner has approved **O-9** and an O-9 record exists (§20.6).
- This does **not** authorise P4-X1 or change O-6. If P4-X1 is later authorised, PT6 and PT13 can be run in full, a `passed_full` run recorded, and a full acceptance made. The limited acceptance is then revoked or superseded by procedure.

**Minimum reduced scope for `PARTIAL` to qualify:**

| Item | Performed (required) | Not performed (recorded as `scope_missing`) |
|---|---|---|
| PT6 | TEST ONLY labels with their box frames: the `TEST ONLY` text, marking and QR print fully inside their boxes and outside every margin and keep-out; and the server's content-fit boundary report for the configured fields (the longest string predicted to fit, per field), attached as evidence | printed proof that long business text (`₹99,99,999.00`, long descriptions, boundary strings) stays inside its box |
| PT13 | printed widths of the `TEST ONLY` text runs vs `predicted_width_mm`, within tolerance, for every configured family, style and size | printed width verification of other glyphs and of long strings |

**What a limited acceptance certifies, and what it does not:**

| Certifies (on this printer, stock, layout and F2) | Does **not** certify |
|---|---|
| Gate behaviour (PT1); feed and sensor (PT2); alignment and drift (PT3, PT4); the keep-out band and attachment with the Q1 answers (PT5); the legibility floor (PT7); the QR minimum (PT8); batch consistency (PT9); print quality (PT10); recovery (PT11); the replay rule (PT12); scanner S1 to S9; the evidence items | that real business text, including long ₹ amounts, long descriptions and maximum-length strings, prints inside its boxes exactly as the server predicts. For those, only the server-side content-fit refusal (§15.2 C, a prediction) and the browser tripwire (§15.2 B5, detection) apply. |
| that `TEST ONLY` text, marking and QR stay inside their boxes and the prediction matches for those glyphs | width prediction accuracy for glyphs and strings not printed in PT13 |

**Conditions attached to a limited acceptance** (stored in the acceptance's `limitation`):
- `scope = "limited"`;
- `limited_items = ["PT6", "PT13"]`;
- `reason = "P4-X1 not authorised (O-6)"`;
- `risk_acceptance_id` (the O-9 record);
- **mandatory controlled pilot** of the first 20 real labels (§20.5.1). The gate behaviour during the pilot is part of O-9.

#### 20.5.1 Controlled pilot of the first 20 real labels (r10; part of O-9; r11: the capability is approved, no limited acceptance exists)

| Aspect | Procedure |
|---|---|
| Pilot labels | The first **20 real inventory labels** printed under a limited acceptance. The server counts them from the link rows that reference the acceptance. While the pilot is open, a print request that would exceed 20 is refused (409 `pilot_verification_pending`). Pilot responses are marked `pilot: true`, and the print page shows "PILOT LABELS: hold for inspection; do not attach or release". |
| Quarantine | Pilot labels are **not released for normal shop use** (not attached to items on display, not handed over, not sold) until the inspection record is entered. They are kept together in a marked pilot tray, with the request ids written on the tray slip. |
| Who inspects | The **designated owner**, or an inspector the owner names. The inspector's name is recorded for each label. |
| Who records | The **designated owner** only, through the owner-authority rule (§20.6, F-8), in a `tag_print_post_acceptance_verifications` record. A routine print user cannot record or close a pilot. |
| Per-label inspection (all 20, individually) | (1) **Scan** with the BS-i201s WL: decodes to exactly the label's Tag Number on the first attempt (S3a criteria). (2) **Loupe or calliper:** every enabled text field lies wholly inside its box position, with no clipping, no overflow and no touching of the body edge, the keep-out band or the tail; ₹ is rendered. (3) For the **two longest text fields** on each label: printed width vs `predicted_width_mm`, within the PT13 tolerance. (4) **Legibility** at the PT7 distance. Each label is recorded as `pass` or `fail`, with its measurements and evidence references. |
| All pass (20/20) | The owner enters the record with outcome `passed`. The pilot hold ends **automatically on that record**; no further owner decision is needed. Real printing continues **under the same limited acceptance**. **The limitation does not close:** the acceptance stays `scope = "limited"` permanently. Success does **not** convert it to full PT6/PT13 validation, and is never shown as such. A full acceptance requires P4-X1 (O-6), a `passed_full` run and a new acceptance. |
| Any failure (≥ 1 label fails) | (1) **Stop:** the owner enters the record with outcome `failed`. The server **revokes the limited acceptance in the same transaction** (a revocation row with reason "pilot failed"), so all real printing stops (state 2). (2) **Affected labels:** **none of the 20 pilot labels is released**. All are voided: the failed ones are kept as evidence and the rest destroyed. The items are re-labelled later through the existing reprint action, with a reason, once printing is allowed again. (3) **Root cause** recorded in the verification record, e.g. a field too long for its box, a width prediction error, alignment, or the scanner. (4) **Revalidation:** the cause is corrected (layout, template, content or P4-X1), which normally changes F2. A **new P6 run**, a **new acceptance** (full, or limited with a **new O-9 record**) and, if limited, a **new pilot** are required. The failed acceptance never reactivates. |
| Pilot not completed | If the record is never entered, real printing stays capped at the 20 pilot labels. The readiness banner shows "Limited acceptance: pilot inspection pending". |

**Long-text capabilities that remain unverified under a limited acceptance**, even after a successful pilot. They are **printed only on the strength of the server's content-fit prediction** (§15.2 C) and the browser tripwire (§15.2 B5); a refusal is used where the prediction fails:
- MRP amounts longer than those printed in the pilot, up to `₹99,99,999.00`;
- long product descriptions near their box's capacity, and the boundary (longest-fitting) strings for every field;
- maximum-length strings for each text field;
- glyphs, punctuation and font style variants (bold, italic, bold-italic) that appeared neither in the `TEST ONLY` PT13 runs nor in the pilot labels;
- any font family or size not exercised in the pilot;
- the full B2 punctuation set.

**Not supported in any acceptance** (unchanged): automatic wrapping, shrinking, ellipsis or truncation (§15.2 C); characters outside the English repertoire (O-5, §15.2 B2).

**Limited acceptance is never represented as full PT6/PT13 validation** in the UI, the audit, history or reports. The acceptance, the readiness banner and the history always show "Limited P6 (PT6, PT13 partial; long text unverified in print)".

### 20.6 Owner risk-acceptance records (O-8, O-9; r9)

An owner risk acceptance is a **separate, affirmative record**, created by its own action. **It is never inferred from a P6 acceptance**, and a P6 acceptance can only *reference* an existing one.

**Two layers, both required:**
1. **Design-level owner approval.** The owner approves O-8 and/or O-9 explicitly in this design (§27.3). After that approval, a reviewed code change adds the decision id to `OWNER_RISK_ACCEPTANCES` (verification only). Until then, the application refuses to record it: 422 `owner_decision_not_approved`.
2. **In-app record**, in the append-only table `tag_print_owner_risk_acceptances`:

| Column | O-8 (U10 discrepancy) | O-9 (limited P6) |
|---|---|---|
| `decision_ref` | `"O-8"` | `"O-9"` |
| `scope` (JSON, server-validated) | `{printer_model, printer_serial, printer_firmware, stock_baseline: "D8", discrepancy_id: "U10"}` | `{f2, test_run_id, limited_items: ["PT6", "PT13"], reason: "P4-X1 not authorised (O-6)"}` |
| `discrepancy` | the exact text: manual "b ≤ 1 mm (Appx 1.2)" vs D8 liner margins "≈ 2.9 / ≈ 2.2"; U10-A status "unresolved" (with any TVS-E correspondence reference) | the PT6/PT13 `scope_missing` texts and what the acceptance does not certify (§20.5) |
| `evidence` | the U10-B run id and the PT2, PT3, PT4, PT10 item records (results, measurements, evidence refs), copied | the run id and the PT6/PT13 `PARTIAL` item records, copied |
| `rationale` | required, written by the approving owner (10 to 2000 chars) | required |
| `acknowledgement` | verbatim: "I accept the risk of using this tag stock on this printer although TVS-E has not clarified manual dimension b. This is not a manufacturer compliance claim." | verbatim: "I accept P6 with PT6 and PT13 performed only partially, because P4-X1 is not authorised. Long business text is not verified in print." |
| `approved_by_user_id`, `approved_at` | the owner (server-stamped) | the owner (server-stamped) |
| `guard_generation` | as all physical writers (§15.3) | same |

**Validity:**
- A record is **active** if it has no revocation and its `scope` matches the current state.
  - O-8: the printer model, serial and firmware must still match.
  - O-9: `scope.f2` must equal the current F2, and the run must be unchanged.
- A printer change, firmware change or any F2 change therefore makes the record inactive. A new record is required, with a fresh rationale and acknowledgement.

**Use by acceptance:**
- `POST /acceptances` takes `risk_acceptance_ids[]`. The server checks that each one is active and in scope, and that the set is exactly what the run and U10 status need:
  - O-8 iff U10-A is unresolved;
  - O-9 iff the run is `passed_limited`.
- If any is missing → 422 `owner_risk_acceptance_required` (`{needed: ["O-8"]}`).
- Unneeded records are refused, which avoids misleading references.

**P6 validity (§14.1) gains:** every risk acceptance referenced by the acceptance must still be active. Revoking one, or a change that takes it out of scope, ends the P6 acceptance.

**Owner authority for O-8/O-9 records and pilot records (r10, F-8 resolved):**
- **Permission code unchanged.** The action is checked with `tag_print_physical:accept` (D5: no third code).
- **Additionally, the actor must be an active user whose role has `is_superuser = true`** (the existing Admin role [CODE: `rbac.models.Role.is_superuser`; Admins hold every permission]). The server checks this explicitly, not through a permission code, on:
  - `POST/revoke /owner-risk-acceptances`;
  - `POST /acceptances/{id}/verification`.

  Otherwise → 403 `owner_authority_required`.
- **Consequence:** an ordinary user with print, reprint or even `tag_print_physical:accept` permission **cannot** create, revoke or close an O-8 or O-9 record or a pilot record. Only the Admin role carries owner authority.
- **Who holds Admin is a shop-governance fact.** Existing code rules already limit Admin changes: only an Admin can change an Admin, and the last active Admin cannot be removed. The owner keeps the Admin role to themselves, or accepts that every Admin shares owner authority for these records. This is recorded as F-8's resolution and needs no code change to RBAC.
- **Recorded on each record** (immutable, append-only, audited):
  - `approved_by_user_id`;
  - a snapshot of the username, full name and role name;
  - `is_superuser_at_approval = true`;
  - the server timestamp;
  - the rationale, the acknowledgement (verbatim), the scope, the discrepancy or limitation, and the evidence.

  Revocations record the same identity fields. Audit events carry the full record.


**Audit:** `tag_print_owner_risk.accept` and `tag_print_owner_risk.revoke` record the full row (decision, scope, discrepancy, evidence, rationale, acknowledgement, approving owner, timestamp).

## 21. P6 test definitions (TVS LP 46 NEO and TVS BS-i201s WL)

Preconditions:
- state 2;
- orientation A;
- sensor under the body band, calibrated (2 flashes);
- self-test and waveform printed;
- W1 to W9 recorded;
- the scanner receiver paired, offline mode off.

**P4 limitation (flagged §27):** a TEST ONLY request produces **one** label. Batch behaviour (PT2, PT4, PT9) is therefore exercised by (a) the print dialog's *copies* setting on one TEST ONLY request, and (b) several consecutive TEST ONLY requests. No change to P4 is proposed.

**Fixture content (r5):** PT6, PT13 and the §21.3 alignment ticks need the synthetic calibration fixtures of §21.4. They are a **proposed additive P4 change (P4-X1)** that requires separate authorisation (O-6). The existing P4 contract is unchanged until then.

### 21.1 Printer tests

| # | Test | Method |
|---|---|---|
| PT1 | Gate | attempt a real print in state 2; then a TEST ONLY request |
| PT2 | Feed and sensor | one TEST ONLY request × 20 copies; inspect every label and the gaps |
| PT3 | Alignment, start of run | §21.3: 5 separate TEST ONLY requests (each a new start of feed); correct `offset_x/y` from the **mean** deviation if needed, save, repeat until it passes |
| PT4 | Alignment, batch drift | §21.3: one request × 20 copies; measure labels 1, 5, 10, 15, 20 |
| PT5 | Fold and attachment | fold or attach printed TEST ONLY tags to ring, chain and bangle per Q1 |
| PT6 | Margins and clipping | one `calibration_boundary_v1` request and one `calibration_representative_v1` request (§21.4), each one label; inspect every field under the loupe against its 1-dot frame |
| PT7 | Legibility floor | TEST ONLY labels at decreasing `size_pt` (regular and bold); record the smallest legible size |
| PT8 | QR minimum | TEST ONLY labels at decreasing QR box size; scan each 20 times (S8 distances); record the smallest module size (in dots) with 20/20 |
| PT9 | Batch consistency | 3 consecutive requests, plus one 20-copy request; compare with the history drawer |
| PT10 | Print quality | inspect PT2's 20 labels under a loupe |
| PT11 | Recovery | paper end or head open mid-run |
| PT12 | Replay rule | change `offset_x` by 0.1 mm and save; replay a previous TEST ONLY key |
| PT13 | Width prediction | for each configured family, style and size: print both fixtures (§21.4); measure each printed text run (`₹99,99,999.00`, `88888888`, the long description, the punctuation set and the boundary strings) and compare with the response's `predicted_width_mm`; record each pair |

### 21.2 Scanner tests (TVS BS-i201s WL)

Payload: the existing Tag Number exactly. No new payload or protocol. Fields submit on Enter.

| # | Test | Method |
|---|---|---|
| S1 | Existing 8-digit Tag Number QR | 10 reference tags into Notepad |
| S2 | Older historical format | 10 tags with historical numbers (e.g. `01651076`) |
| S3a | QR on an actual printed tag (P6) | 20 TEST ONLY labels from PT2 |
| S3b | Real labels (after acceptance) | the first 20 real labels: verification only |
| S4 | Exact text reaches the application | Find Asset and Add Sale, 10 each |
| S5 | No missing or added characters | 50 consecutive scans vs the printed numbers |
| S6 | Case and whitespace | `TEST ONLY` with Caps Lock on and off; numeric payloads; check for spaces |
| S7 | Enter suffix | Notepad new line; Find Asset searches with no key press |
| S8 | Angles and distances | flat at 25 / 50 / 100 / 150 mm; tilt ±30°; attached to ring, chain and bangle |
| S9 | Receiver and wireless reliability | 100 scans across counter positions; 30 minutes idle; after recharge |

### 21.3 Alignment measurement method for PT3 and PT4 (R7; thresholds provisional)

**Reference (origin).** The **die-cut body edges** of each tag, not the liner and not the print:
- **X origin:** the body's left edge (the edge opposite the tail);
- **Y origin:** the body's **leading edge** (the edge that leaves the printer first).

**Target.** The calibration fixture label (§21.4; P4-X1) prints fine reference ticks (1 dot wide) at nominal positions taken from the saved geometry:
- an X tick at `layout.margin_left_mm` from the X origin, near the top and near the bottom of the body;
- a Y tick at `layout.margin_top_mm` from the Y origin, near the left and near the right of the left flag.
- (r8) Every tick and frame lies **inside a derived flag**, never in the no-print band at the ≈ 33.6 line, whatever `split_kind` is (§11.7).

This gives four readings per label: `dx_top`, `dx_bottom`, `dy_left`, `dy_right`. The difference between `dx_top` and `dx_bottom` also reveals skew.

**Instrument.**
- A **digital calliper** (resolution 0.01 mm, typical accuracy ±0.02 to 0.03 mm) using the depth or step jaws, or a **measuring loupe with a 0.1 mm reticle**.
- A steel ruler (0.5 mm graduations) is **not acceptable**: its resolution equals the tolerance.
- Rule: instrument accuracy ≤ 1/5 of the tolerance (≤ 0.1 mm).
- Record the instrument and accuracy in the item's measurements.
- Note: 1 printer dot = 0.125 mm, and a thermal tick edge is about 1 dot. Read the tick **centre**.

**Samples.**
- PT3: **5 labels** (one per separate TEST ONLY request) × 4 readings = 20 readings.
- PT4: **5 labels** (1, 5, 10, 15, 20 of a 20-copy request) × 4 readings = 20 readings.
- Each reading is taken once by the same person; if it is within 0.1 mm of the limit, it is re-measured twice and the median recorded.

**Statistics (all recorded):**
- deviation `d = measured − nominal` per reading;
- per axis: **mean deviation** (systematic offset) and **max \|d\|** (worst case);
- PT4 also records the **range** (max − min per axis across labels), which is drift;
- skew = `dx_top − dx_bottom`.

**Use:**
- The **mean** is used only to compute an offset correction (`offset_x/y`, ±5 mm), which is saved and invalidates the previous F2. After a correction the test is repeated from PT3.
- **Pass/fail is decided on max \|d\|** (≤ 0.5 mm, provisional) and, for PT4, range ≤ 0.5 mm (provisional), because clipping depends on the worst label, not the average.
- Skew greater than 0.3 mm is recorded as a warning (media-guide adjustment).

The ±0.5 mm figures are **provisional working thresholds**. They are not permanent tolerances. The final values are to be justified from the recorded instrument accuracy, the observed drift and the stock variation, and approved separately.

### 21.4 Synthetic calibration fixtures for PT6 and PT13 (r5; proposed P4 change **P4-X1**, needs separate authorisation)

**Problem fixed.** A TEST ONLY label prints `TEST ONLY` in its fields [CODE: `labels.build_test_label`]. PT6 (long MRP, ₹, long description) and PT13 (printed width vs prediction) therefore could not exercise real business text widths.

**Today's TEST ONLY contract [CODE, unchanged unless P4-X1 is authorised]:**
- `POST /tag-print/requests/test`, body `{config_version}` (`extra="forbid"`);
- `request_hash = fingerprint({"kind": "test", "config_version": v})`;
- one label: `product_id = null`, QR payload and identifier `TEST ONLY`, the visible TEST ONLY marking;
- a request row only: **no label-history row, no product, no inventory change**;
- refused if any product carries the Tag Number `TEST ONLY`.

**Proposed additive change P4-X1 (not authorised by this document):**

| Aspect | Design |
|---|---|
| Request | optional `fixture: "calibration_representative_v1" \| "calibration_boundary_v1"` in the test body. **Absent means exactly today's behaviour.** |
| Request hash | if `fixture` is absent, the hash input stays exactly `{"kind": "test", "config_version": v}`, so **every existing TEST ONLY key and hash is reproduced unchanged** (regression test against stored rows). If present, `"fixture"` is added to the hash input. |
| Labels | still **exactly one label** per request (`label_count = 1`); `kind = "test"`; `product_id = null` |
| QR | payload **exactly `TEST ONLY`** (unchanged) |
| Marking | the mandatory visible TEST ONLY marking is rendered **exactly as today** and must remain fully visible. PT6 fails if any fixture text touches or obscures it. |
| Text fields | filled from the **fixture definition** in the renderer manifest (synthetic constants, versioned with `LABEL_RENDERER_VERSION`). **No product, purchase or inventory record is read for the content; none is created or modified.** |
| History | a request row only, with the stored response snapshot containing `fixture` and the fixture strings. **No label-history row.** |
| Gate | identical to TEST ONLY (state 2 or 3), content fit (§15.2 C), renderer and environment headers, replay rules |
| Calibration marks | fixture labels also draw 1-dot box frames and the §21.3 alignment ticks. Ordinary TEST ONLY labels are unchanged. |

**Fixture content** (synthetic; field names per the Design v5 template; only enabled fields are filled):

| Field | `calibration_representative_v1` | `calibration_boundary_v1` |
|---|---|---|
| Tag Number (text field) | `88888888` (8 digits, the approved format) | `88888888` (the format is fixed, so there is no longer variant) |
| MRP | `₹99,99,999.00` (with the configured caption) | `₹` followed by the widest digits and separators up to the predicted capacity |
| Description / item name | `SAMPLE LONG DESCRIPTION FOR CALIBRATION ONLY - NOT AN ITEM` (synthetic) | the **longest string the server predicts will fit**, built from the widest repertoire glyph of that face (e.g. `W` or `M`), then one realistic mixed string at the boundary |
| Weights and other numerics | `999.999 g`-style worst cases per field format | widest digits at maximum supported length |
| Punctuation set | the full B2 punctuation set and `₹` once each, in a free text field | n/a |

- **Boundary construction:** for each enabled field, the server builds the string greedily from the face's metrics so that it is the longest that still passes the content-fit check *including* the safety margin. PT6 then proves that what the server accepts at the limit does print inside the box. A string one glyph longer is reported by the server's `details` as `would_refuse`, and is not printed.
- **If a representative string does not fit**, the fixture request is refused like any request (422, nothing written). That result is itself recorded: it means real data of that length will be refused for this layout.
- **Fixture strings can never collide with inventory:** the QR is `TEST ONLY`, and the text Tag Number is visual only. Scanning a fixture label yields `TEST ONLY`, which matches no inventory item: today's code refuses TEST ONLY requests while any product carries that Tag Number.

**If P4-X1 is not authorised (r9):** PT6 and PT13 can only be performed with `TEST ONLY` strings. They are then recorded as **`PARTIAL`**, never `FULL_PASS` (§20.2). The run outcome is at best `passed_limited`. A P6 acceptance is then possible **only** as a **limited acceptance**, with the separate owner decision **O-9** and its record (§20.5, §20.6), the certification scope stated there, and mandatory post-acceptance verification. Whether to authorise P4-X1 is **OPEN decision O-6**; O-9 does not change it.

## 22. Exact changes eventually required (each needs separate authorisation)

**P3 (configuration):**
- `catalog.py`:
  - frozen `TagPrintConfigV1`;
  - `TagPrintConfigV2` with `Measurement` (§11.2), `Geometry`, `Printer`;
  - discriminated union; `CONFIG_SCHEMA = 2`;
  - §11.4 validators and warnings;
  - manual-sourced limits with source text in `limits_out()` (replacing `PROVISIONAL_PHYSICAL_LIMITS`);
  - `CONSISTENCY_TOLERANCE_MM_PROVISIONAL`;
  - all-null V2 `default_physical()`;
  - `with_default_template` preserving geometry and printer;
  - derived safe regions; `geometry_complete()`;
  - F1v / F1e / F2 functions; `GEOMETRY_MODEL`; `LABEL_RENDERER_VERSION`;
  - the hardware-limit register (§11.5 A) and effective-limit resolution;
  - value-from-readings derivation (§11.2);
  - font-metric tables (data constants) and the content-fit and QR-capacity functions (§15.2), golden-output tests (§13.1).
  - (r6) `tail_alignment`; `value_range_mm` for estimates (§11.2, §11.3);
  - (r7) the `physical.layout` block of layout-input objects (§11.6) in F2; `unknown_line` **only if O-7 is approved** (§11.7); `OWNER_BASELINE_DECISIONS` (D8 hashes, verification only) and the four-class eligibility check (§11.8);
  - (r5) `printer_model` and `printer_firmware` in the printer block; resolution applicability and precedence (§11.5 B2); the repertoire allowlist (§15.2 B2).
- (r5) **Build-time tool** `tools/gen_label_metrics.py` (standard library only; not imported at runtime): parses the TTF/OTF `cmap`, `hmtx`, `head`, `hhea`, `maxp`, **`name` (ID 5 version string, r6)** and the GSUB/GPOS feature coverage; checks `font_version` against name ID 5; writes the metrics tables and `metrics_sha256`; fails closed (§15.2 B1, B3). CI re-derivation test.
- `service.py`:
  - schema-2-only save;
  - server provenance stamping;
  - the upgrade-on-read draft (`upgraded_from_schema`, `legacy_physical_v1`);
  - the invalidation audit.
- `router.py`: V2 models; 422 `config_schema_outdated`.
- No migration.

**P0 (new code in `tag_print`):**
- one additive migration (§14.2): the guard row (seeded), confirmations, test runs, acceptances, limit resolutions, revocations, the request link table; append-only and insert triggers;
- a `physical.py` service (readiness, confirm, test runs, accept, limit resolutions, revoke, history); every writer takes the guard (§15.3);
- endpoints (§14.3);
- two permissions;
- (r9) the server-derived run outcome and item status model (§20.2); the owner risk-acceptance table, endpoints and `OWNER_RISK_ACCEPTANCES` registry (§20.6); limited-acceptance fields and the post-acceptance verification record (§20.5); immutable `accepted_rationale`; `layout_sha256` on link rows and runs (§11.6). Tests: a PARTIAL item never yields `passed_full`; `passed_limited` refused without O-9; O-8/O-9 refused unless registered; an acceptance refused without the needed risk records; revoking a risk record ends P6; a rationale-only edit keeps P6 and the stored rationale; a run refused when its requests differ in `f2` or `layout_sha256`;
- audit events.
- Tests: states; stale and mismatch; incomplete, estimated and unconfirmed refused; D2 and D6 blockers; effective limits with and without resolutions; resolution revocation invalidating; evidence-only change (P0 off; evidence replacement keeps the lineage and P6); deliberate revocation then identical re-confirmation (new lineage, P6 stays inactive); lineage fork prevented; hash reversion tests T-R1 to T-R6 (§14.1); (r6) owner-baseline confirmation: estimated values accepted only with `basis = owner_baseline` and its acknowledgement, never shown or stored as measured; `unconfirmed` always refused; audit carries the basis and estimated keys; (r7) non-D8 or edited estimates refused (`estimate_not_owner_approved`); the D8 record never used as a default (all-null `default_physical()`); layout-input rationale required, kind fixed, changes invalidate P6 only; tests T-O7-1 (now) and T-O7-2 to T-O7-8 (only if O-7 is approved); limit-resolution applicability, firmware scope and precedence (newer stricter wins; revoked governing → conservative; no fallback); acknowledgement; revocation cascade; failed runs cannot support acceptance; triggers; permissions; same-user entry and confirmation; test-request verification; the §15.3 concurrency suite.

**P4 (printing):**
- guard lock first in `_run` and `accept()` (§15.3);
- `_configured` three-state gate, the renderer-version check, geometric fit (§15.1, §15.2 A);
- per-label content fit and QR module checks, whole batch refused before any row is written (§15.2 C);
- unsupported-character refusal (§15.2 B);
- `X-Tag-Renderer-Version` header check on print, test and replay; the **server** version stored in the link row and the new response snapshot; the request body and `request_hash` unchanged (§13.1);
- (r5) **P4-X1, separately authorised only (O-6):** an optional `fixture` on `POST /requests/test`; the hash is unchanged when absent; one label; QR `TEST ONLY`; marking unchanged; no label-history row (§21.4). Regression test: every stored TEST ONLY hash is reproduced.
- `X-Tag-Print-Env` recording; the supported-browser check (O-4, approved); the version-change gate only if O-10 is approved (§20.4); `label_font_unavailable` (O-2, F-9);
- link-row write with the guard generation and lineage;
- `_replay_physical_check` in `_replay` (§16);
- `_layout` / `layout()` V2-aware.
- Existing rows untouched.
- Tests: the full state matrix; invalidation by geometry, printer and placement saves; the D1 non-invalidating edits; replay refused after revoke, after change, and for pre-V2 requests; replay allowed when unchanged **and** after an evidence replacement; nothing written on refusal; whole-batch content refusal writes no rows; stale-renderer header → 409 with no printable body; concurrency tests C1–C9 (§15.3 F) on SQLite locally and PostgreSQL in CI (O-3).

**P5 (frontend; r11: implementation authorised; it reuses the existing P3/P4/P4a contracts, see the P5 implementation plan):**
- the §18 section and schematic;
- `labelGeometry.ts` from V2 safe regions (replaces the provisional §13.3 interpretation in the P5 design);
- **text clipped to its box**, single line, no ellipsis, no auto-shrink;
- the renderer manifest copied from the backend at build time, golden snapshots (§13.1);
- bundled **TTF/OTF** font files (no WOFF2) with `@font-face` unique family names, no generic fallback, the §15.2 B3 feature settings; `document.fonts` load check;
- text fields rendered as a fixed box with one inline `tl-run` wrapper; the tripwire measures a `Range` over the text node (§15.2 B5); no dialog on a mismatch; no automatic replay;
- the renderer and environment headers on print-creating calls; "Reload to print" banner;
- `@page` from `page_basis`;
- renderer for stored V1 and V2 layouts;
- readiness banner; confirm and accept modals;
- handling of the new 409 codes, including *superseded* replays.

**Docs:** `BUSINESS_RULES.md` and `ARCHITECTURE.md`:
- V2 schema and provenance;
- the three-state gate;
- the replay rule;
- invalidation;
- manual-conservative limits and discrepancies;
- the out-of-Silvix revocation procedure;
- the hardware-limit register and resolution procedure;
- the renderer-version policy;
- the P6 run and acceptance procedure and its criteria.

---

# Part V: Open items and references

## 23. Media, ribbon and sensor verification (operator)

| Item | Known | Verify |
|---|---|---|
| Die-cut vs continuous | die-cut on a liner [PHOTO] | n/a |
| Direct thermal vs thermal transfer | **unknown** (not inferred from appearance) | ribbon installed? box or roll label? supplier. [MANUAL]: thermal transfer needs a ribbon; direct thermal does not. |
| Ribbon type, width, core | unknown | only if thermal transfer |
| Material, supplier, part number | unknown | invoice or box |
| Gap | ≈ 3.1 [EST] | measure |
| Black marks, notches, holes | none on the front | inspect the back |
| Media / roll width; core; roll outside diameter; thickness | ≈ 105.8 [EST]; rest unknown | measure (core 25/38; outside diameter ≤ 127; 0.06 to 0.20 mm) |

**Most likely workable configuration** (to be proven at P6, not set now):
- **gap (transmissive) detection**, if the liner back carries no marks;
- the movable sensor **under the broad-body band**, not the tail band (only a 2.8 mm strip of label there) and not a liner margin (no labels);
- calibrate, then print the waveform as evidence;
- driver paper type "labels with gaps" ([MANUAL]: driver paper type must match the actual paper).

## 24. Windows and driver checklist (observe only; install nothing)

| # | Check | Evidence |
|---|---|---|
| W1 | Windows edition and build | `winver` screenshot |
| W2 | Installed driver name (LP 46 NEO / BTP-U100t) | Printer properties screenshot |
| W3 | Driver version and provider | Properties → Advanced / driver details |
| W4 | USB connection; port (USB00x / COMx) | Ports tab screenshot |
| W5 | Paper size, media type, print method, darkness, speed | Printing Preferences screenshots |
| W6 | Driver position adjustments | Printing Preferences ([MANUAL] §3.4) |
| W7 | Browser and version used for Silvix | About page |
| W8 | Self-test page (dot width / print width, mode, firmware) | photo |
| W9 | Scanner receiver enumerates as an HID keyboard | Device Manager screenshot |

If Windows 11 is in use and the manual's list stops at Windows 10: record it only. Confirming support with TVS-E is a shop action.

## 25. Remaining on-site verification items

| # | Item | Feeds |
|---|---|---|
| M1 | Complete tag width (body left edge → tail tip), 3 tags. **(r6) Not required: D8 baseline** | `tag_width_mm` |
| M2 | Body width at the top and bottom edges. **(r6) Not required: D8** | `body_width_mm` |
| M3 | Tag and body height at left, middle, right. **(r6) Not required: D8** | `tag_height_mm`, `body_height_mm` |
| M4 | Tail length, width, offset. **(r6) Not required: D8 (tail centred)** | tail fields |
| M5 | The line at ≈ 33.6 mm: **nature only** (r6: its position is locked by D8) | `split_kind` |
| M6 | Attachment demonstration: all Q1 sub-questions (§11.7 table), recorded in the PT5 item | `split_kind`, P6 |
| M7 | Corner radius. **(r6) Not required: D8 (range 1 to 1.5)** | `corner_radius_mm` |
| M8 | Gap at 3 places. **(r6) Not required: D8** | `gap_mm` |
| M9 | Span over ≥ 10 pitch intervals and the number of intervals. **(r6) Not required: D8** (optional future evidence) | `pitch_mm` |
| M10 | Liner width; body-side and tail-side margins. **(r6) Not required: D8** | `liner_width_mm`, `body_offset_x_mm` |
| M11 | Liner back features | `media_detection` |
| M12 | Core, roll outside diameter, tags per roll | loading |
| M13 | Ribbon and media type (Q3) | `print_method` |
| M14 | Self-test and sensor waveform | 104 vs 108 mm; firmware |
| M15 | Sensor position after setup | `sensor_position_mm` |
| M16 | W1 to W9 (Q4) | driver plan |
| M17 | Q2: origin of the reference tags | reference |
| M18 | Scanner S7 and S9 | scanner settings |
| M19 | Instrument used and its accuracy, for any **future** measurement (D2/D3). (r6) For the D8 baseline: `photo_estimate`, accuracy not established | `method` |
| M20 | Ask TVS-E: the applicable maximum roll width (110 vs 120) and print width (104 vs 108) for this unit (D6); a **written** answer, quoting the unit's serial and firmware, is needed for a §11.5 resolution | the D6 blocker; head limit (r7) Also ask for the definition of manual dimension "b" (≤ 1 mm) and whether 2.2 to 2.9 mm liner margins are supported (U10, §8.1). |
| M21 | Printer serial number (rating plate or self-test) and firmware | `printer_serial`; §11.5 scope; P6 run |
| M22 | Scanner serial (already in photo 1; number removed from the repository copy) and receiver identity | P6 run `scanner_serial` |
| M23 | A digital calliper (0.01 mm) or a 0.1 mm measuring loupe available for P6 alignment (§21.3) | PT3, PT4 |
| M24 | Shop PC browser: Chrome or Edge, stable channel, auto-update setting; version; OS build | §20.4, O-4 (approved), O-10 |
| M25 | (r5, r10) Optional data-quality check: characters in the shop's printable fields that the English-only V1 repertoire would refuse (O-5 approved). **Owner-run or separately authorised, read-only**; this design does not access `silvix.db` | §15.2 B2 |
| M26 | (r5) Printer model and firmware string from the self-test page, recorded in `printer_model` and `printer_firmware` | §11.5 B2 |
| M27 | (r7) Owner selection of the safe margins and the keep-out width, each with a rationale (layout inputs, §11.6). No value is proposed in this document. | `physical.layout`; P6 |

## 26. References

| Source | Location | Used for |
|---|---|---|
| LP 46 Neo User Manual, Rev: A [MANUAL] | https://cdn.shopify.com/s/files/1/0590/3554/9892/files/LP_46_Neo_user_manual.pdf?v=1787900568 | Appx 1.1 (print width 104; roll width ≤ 110; outside diameter ≤ 127; core 25/38; USB, optional RS-232; ribbon core 12.5); Appx 1.2 (base 18 to 120; label width 18 to 118; height ≥ 10; gap ≥ 2; margin ≤ 1); §3.3 sensors; §3.4 driver adjustments; Appx 3 paper path; driver chapter (OS list to Windows 10, BTP-U100t(BPLZ), ports); self-test example (300 mm); LED codes. 42 pages; page numbers not captured. |
| LP 46 Neo Brochure V2 [BROCHURE] | https://cdn.shopify.com/s/files/1/0590/3554/9892/files/LP_46_Neo_Brochure_V2.pdf?v=1787900568 | 203 dpi; print width 108; paper 19 to 120; outside diameter 127; ribbon; USB 2.0; movable sensors; SKU |
| TVS-E listing [STORE] | https://www.tvselectronics.in/products/lp-46-neo-label-printer (also store.tvselectronics.in/products/lp-46-neo) | 108 print width; 19 to 120 paper; "27 mm" outside diameter (typo); "removable" sensors; ribbon; USB / Serial |
| LP 46 Neo driver (listed; **not downloaded, not installed**) | https://api.tvs-e.in/uploads/drivers/1753946657444-142622595.zip | n/a |
| BS-i201s WL page and "i201s WL Brochure" [SCANNER] | TVS-E website (page rendered in the built-in browser; brochure linked from it) | QR; DOF at 20 mil; USB-HID; 2.4G / BLE; range; battery |
| Owner photos 1 to 5 | session images | Part II and Part III (read-only pixel analysis) |
| Repository `a42a28f` [CODE] | `backend/app/modules/tag_print/{catalog,service,printing,router,models}.py`; `alembic/versions/e7c3a9f1b5d2_…`, `a4d8c2e6f9b3_…`; `app/rbac/permissions.py`; `frontend/src/features/inventory/FindAssetPage.tsx`; `frontend/src/features/sales/AddSalePage.tsx`; the P5 design §13.3 | §7 facts |

## 27. Unresolved questions, flagged conflicts and OPEN owner decisions (r9)

### 27.1 Flagged: possible tension with earlier decisions (no decision has been changed)

| # | Item | Earlier decision | What r3 proposes | Needs |
|---|---|---|---|---|
| F-1 | Who may record a hardware-limit resolution (§11.5 C) | D5 approved **exactly two** permission codes | **Resolved in r4** per the review: the existing `tag_print_settings:manage`; D5 unchanged; no third code | none (a third code would need a separate owner decision) |
| F-2 | Renderer compatibility token (§13.1) | "Do not change the P4 print API yet" | **Resolved in r4** per the review: an untrusted `X-Tag-Renderer-Version` header; the P4 body and `request_hash` stay unchanged; the server stores its own version; required only on print-creating calls, in the implementation phase | approval as part of the P4 implementation authorisation |
| F-3 | Overlap of enabled boxes blocks printing under V2 (§15.2 A) | Design v5: overlap is a save **warning** | still a save warning; additionally a print-time blocker, to satisfy D1's "fit validation still passes" | owner confirmation |
| F-4 | Content overflow refuses the request (§15.2 C); no auto-shrink, wrap or ellipsis | Design v5 fixes field font sizes in the template | refusal keeps Design v5 sizes intact; an *optional* shrink-to-fit would alter Design v5 and is **not** proposed | owner choice if shrink-to-fit is ever wanted |
| F-5 | TEST ONLY labels print one label with payload `TEST ONLY` (P4 / Design v5) | P4 test-label semantics | unchanged. r5 adds the *optional* synthetic fixtures (§21.4, P4-X1), which keep the one-label, `TEST ONLY` QR and marking semantics, but only if separately authorised (O-6) | owner confirmation |
| F-6 | A text box must hold one line at its font size (§15.2 A) | the P3 schema accepts any box ≥ 0.1 % of its flag | a print-time blocker only (a save warning) | owner confirmation |
| F-7 | (r6) Owner-locked baseline of photo-estimated values (D8) | D3: "Estimated or unconfirmed values never qualify for P0" | D8, the owner's later explicit ruling, prevails for an **owner-baseline** confirmation only. Statuses, method provenance and the no-promotion rule are unchanged, and `unconfirmed` never qualifies. | none: recorded for traceability; resolved by the owner's ruling |
| F-8 | (r9, r10) Who may record an owner risk acceptance (O-8, O-9) or a pilot record | D5 approved exactly two permission codes | **Resolved in r10:** `tag_print_physical:accept` **plus** an explicit server check for the Admin role (`is_superuser`), the existing owner-level role. No third code. Routine print users cannot act. If several users hold Admin, they all share this authority (a shop-governance choice) | **r11: confirmed by the owner** ("server-side restriction to the designated owner") |
| F-9 | (r10) Family keys without a bundled font are refused at print time (`label_font_unavailable`); saving them is unaffected | the P3 schema allows sans, serif and mono | the P3 schema unchanged; a new print-time refusal as part of the authorised P0/P4 work | owner confirmation |

### 27.2 Unresolved questions

| # | Question | Blocks |
|---|---|---|
| U1 | Q1 to Q4 (attachment and the **nature** of the ≈ 33.6 line; origin of the existing tags; media type; Windows and driver). The dimensions are no longer open (D8). | P0 confirmation (Q1, unless O-7 is approved), P6 |
| U2 | TVS-E written answers on roll width (110 vs 120) and print width (104 vs 108) | only a liner > 110 or a printable span > 104 |
| U3 | Browser auto-updates: superseded by O-4 (approved: supported browsers) and **OPEN decision O-10** (version-change gating) | see O-10 |
| U4 | Final tolerances to replace the provisional 0.5 mm values (D2, PT3, PT4), justified from the recorded instrument accuracy and stock variation | permanent acceptance rules |
| U5 | Font-metric safety margin (provisional 5 %), `line_factor`, the tripwire tolerance `max(0.1 mm, 1 %)` and the PT13 tolerance `max(0.25 mm, 3 %)`: confirm from P6 results | renderer version 1 values |
| U6 | Whether the shop wants `min_legible_pt` assessed by a fixed reading distance other than 30 cm | PT7 criterion |
| U7 | Which person records P6 runs (`tested_by`): free-text name or a Silvix user | run recording |
| U8 | Whether historical P4 test requests in scratch data need any display note (they have no link rows) | none (display only) |
| U9 | (r6) Margins and keep-out. **r7: representation resolved** (§11.6: owner-selected layout inputs with rationale, in F2, verified at P6, not P0 content). **Values not yet decided** (M27). | any printing, including TEST ONLY; P6 |
| U10 | (r7, r8) Manual dimension "b" (≤ 1 mm) vs the D8 liner margins (≈ 2.9 / ≈ 2.2). Split into **U10-A** (manufacturer interpretation: a written TVS-E clarification only) and **U10-B** (operational compatibility: PT2, PT3, PT4, PT10). U10-B never establishes compliance. D8 is unchanged. | P6 acceptance (needs U10-B, plus U10-A or O-8); not P0 |

### 27.3 Owner decisions (r11; **approved:** O-1, D8, O-2, O-3, O-4, O-5; **decided:** O-6 (P4-X1 not authorised); **conditionally approved:** O-7; **approved as routes only, no risk accepted:** O-8, O-9; **OPEN:** O-10, F-3, F-5, F-6, Q1 to Q4)

| # | Decision | Recommendation | Where |
|---|---|---|---|
| **O-1** | Hash reversion | **APPROVED (r5 review):** keep reversion, with the precise rules R-1 to R-5 | §14.1 |
| **O-2** | Label font | **APPROVED [OWNER] (r10):** select and bundle the font that visually most closely matches the supplied physical tag references; no exact identity claimed. Technical requirements still apply; selection and validation are an implementation prerequisite (B-10) | §15.2 B4 |
| **O-3** | PostgreSQL concurrency tests | **APPROVED [OWNER] (r11):** PostgreSQL concurrency tests run in CI; the test configuration uses a **provisional 5-second row-lock wait** (`lock_timeout`); transaction atomicity, `503 database_busy` and safe idempotent retries (same key, no duplicate rows) are preserved | §15.3 B, C, F |
| **O-4** | Supported browsers | **APPROVED [OWNER] (r10):** current stable desktop Google Chrome and Microsoft Edge; other browsers are refused for print-creating requests | §20.4 |
| **O-5** | Label language | **APPROVED [OWNER] (r10):** English-only labels for V1; the B2 repertoire; other scripts refused at print time | §15.2 B2 |
| **O-6** | P4-X1 (synthetic calibration fixtures) | **DECIDED [OWNER] (r11): P4-X1 remains unauthorised.** PT6 and PT13 can only be `PARTIAL`; a full acceptance (B-7) is unavailable; the only P6 route is the limited one (O-9, B-7L) | §21.4 |
| **O-7** | `unknown_line` before Q1 | **CONDITIONALLY APPROVED [OWNER] (r11) for P0:** `split_kind = "unknown_line"` may be used for the P0 confirmation; it means only "unidentified feature at the locked ≈ 33.6 line" and must always be protected by the mandatory no-print band (§11.7). The remaining Q1 sub-questions are **still mandatory for P6** (B-4) | §11.3, §11.4, **§11.7**, Q1 |
| **O-8** | U10 manufacturer interpretation | **DECIDED [OWNER] (r11) as a route; no risk accepted:** no manufacturer-compliance assumption is made. A written TVS-E clarification (U10-A) is preferred. If it stays unresolved, P6 needs a **separate recorded owner risk acceptance** (§20.6), created only by the designated owner (F-8). Until such a record exists, B-6 stays open | §8.1, §20.6 |
| **O-9** | Limited P6 acceptance | **APPROVED [OWNER] (r11) as a design capability only, not as an actual risk acceptance.** Using it needs: the prescribed reduced-scope PT6/PT13 tests (`PARTIAL`, never `FULL_PASS`), the controlled first-20-label pilot (§20.5.1) and a **separate recorded owner approval** (§20.6). No limited acceptance exists | §20.2, §20.5, §20.6 |
| **O-10** | (r10) Browser **version-change** handling for the supported browsers (the remainder of the former O-4): the change classes, and whether real printing is blocked while a spot-check is pending | **Recommended default (unchanged, not approved):** block real printing while a required spot-check is pending; managed updates where practical; any engine version change → TEST ONLY spot-check; a browser product change (Chrome ↔ Edge) or engine change, an OS major change, a driver change or a firmware change → full re-acceptance | §20.4 |
| F-3, F-5, F-6 | Confirmation of the flagged items in §27.1 | **OPEN (r11)** until their exact requirements are resolved; as proposed there | §27.1 |
| Q1 to Q4 | Attachment and fold; existing-tag origin; media type; Windows and driver | **OPEN (r11)** | §2 |

**Adopted from the review's recommendations in r4** (listed for confirmation, not as new decisions): whole-batch content refusal (§15.2 C); manufacturer limits under `tag_print_settings:manage` (§11.5 C); the renderer header token (§13.1); the evidence-replacement vs revocation split (§14.1).

**Adopted from the r5 review** (listed for confirmation): TTF/OTF assets with a standard-library build script (§15.2 B1); the repertoire allowlist that rejects complex scripts (§15.2 B2, B3; whether to support them later is O-5); `Range`-based run measurement (§15.2 B5); model, serial and firmware scope with latest-statement precedence (§11.5 B2); tightening resolutions as data (§11.5 A).

### 27.4 Final consistency review (r8, r9)

| Check | Result | Where |
|---|---|---|
| `physical.layout` in F2 and in every relevant invalidation rule | yes: F2 includes layout values and units; a layout change invalidates P6 and real replays; a rationale-only edit invalidates nothing | §13, §11.6, §16, §17 |
| TEST ONLY cannot bypass missing or invalid layout inputs | yes: geometric fit (step 8) applies to TEST ONLY → `tag_print_layout_invalid` | §11.6, §15, §15.1 |
| P6 acceptance references the exact tested configuration | yes: the run's **server-derived** `f2` = the current server-computed F2 = acceptance `f2`; the run is refused if its TEST ONLY requests disagree on `f2` or `layout_sha256`; the acceptance stores values, the config version and the rationale immutably (r9) | §11.6, §14.2, §20.1 |
| Real inventory printing before P6 acceptance | impossible: state 3 is required | §15 |
| O-7 conditional | yes: `unknown_line` exists only if O-7 is approved; Q1 blocks P0 until then; it implies nothing about the feature's nature | §11.3, §11.4, §11.7 |
| D8 the only owner-baseline exception | yes: `OWNER_BASELINE_DECISIONS` = {D8}; other estimates refused | §11.8 |
| U10 compliance not claimed from tests | yes: U10-A and U10-B are separate; O-8 is a **separate affirmative record**, never inferred (r9) | §8.1, §20.6 |
| (r9) No partial test shown as passed | yes: item results FULL_PASS / PARTIAL / NOT_RUN / BLOCKED / FAIL / N/A; server-derived run outcome; `passed_limited` only for PT6/PT13 and only usable with O-9 | §20.2, §20.5, §21.4 |
| (r9) No owner decision inferred | yes: O-8 and O-9 need design approval, a code registry entry and a separate in-app record; acceptances only reference them | §20.6 |
| (r9) No obsolete acceptance silently preserved | yes: P6 validity re-derives F2 equality, lineage, revocations and risk-acceptance scope on every check; the server-computed F2 includes layout, printer, placement, renderer and F1v | §14.1, §17 |
| (r9) Rationale history | yes: rationale outside F2; the acceptance keeps an immutable `accepted_rationale` | §11.6 |
| (r10) Decision register consistent | O-2, O-4 and O-5 are approved everywhere (§15.2 B2, B4, §20.4, §25, §27); the old O-4 remainder is O-10 (OPEN); O-3, O-6, O-7, O-8, O-9 and O-10 are OPEN | §27.3 |
| (r10) Owner authority | O-8 and O-9 records and the pilot record need the Admin role in addition to `tag_print_physical:accept`; identity snapshots are immutable | §14.3, §20.6 |
| (r10) Limited acceptance never shown as full PT6/PT13 | yes: permanent `scope = limited`; the pilot does not close the limitation; the unverified long-text capabilities are listed | §20.5, §20.5.1 |
| (r11) Decision register consistent | O-3 approved; O-6 decided (P4-X1 unauthorised); O-7 conditionally approved; O-8 and O-9 routes approved, no risk accepted and no record exists; O-10, F-3, F-5, F-6, Q1 to Q4 OPEN | §27.3 |
| (r11) Blockers vs decisions | B-1 can now be cleared by an in-app `unknown_line` entry (O-7); B-4 still needs the Q1 answers; B-6 still needs TVS-E or a recorded O-8; B-7 is unavailable (O-6); B-7L needs a recorded O-9, the reduced-scope tests and the pilot | §27.5 |
| (r11) Authorisation boundary | P5 implementation authorised; P6 acceptance not; no P0 confirmation, test run, acceptance or risk record has been made; D8 provenance stays `estimated` | Header, §3, §9.1 |
| P2 Size capture | on hold (unchanged) | §3.1 |
| P3, P4, P4a contracts | unchanged; all proposed changes need separate authorisation (§22); the P4 request body and hash are unchanged (§13.1) | §12, §13.1, §22 |
| P4-X1 | unauthorised (O-6) | §21.4 |
| D1 to D8, O-1, fixed hardware, Tag Number rules, 100 × 15 not hard-coded | unchanged | Part I, §3.1, §11.8 |

### 27.5 P0 and P6 blocker register (r9; r11 statuses)

| # | Blocker | Blocks | Cleared by | Status |
|---|---|---|---|---|
| B-0 | Implementation authorisation; in-app records | everything | (r11) P5 implementation is authorised; P6 acceptance is not; the in-app P0/P6 actions are still to be made | **partly cleared** (P5 authorised) |
| B-1 | `split_kind` null (Q1: the line's nature) | **P0** | a Q1 physical answer, **or** `unknown_line` with its no-print band (O-7 conditionally approved, r11) entered in the application | OPEN (decision available; no entry made) |
| B-2 | Tail direction and feed orientation not entered | **P0** | owner entry (orientation A is the working choice) | OPEN |
| B-3 | Layout inputs (margins, keep-out width) not selected | **any printing**, TEST ONLY included | owner selection with a rationale (M27) | OPEN |
| B-4 | All Q1 sub-questions answered and recorded in PT5 | **P6** | on-site answers (M6), even if O-7 is approved | OPEN |
| B-5 | U10-B: PT2, PT3, PT4, PT10 `FULL_PASS` | **P6** | P6 testing | OPEN |
| B-6 | U10-A clarified by TVS-E, **or** an active O-8 record | **P6** | the TVS-E written answer (M20), or O-8 approval plus an in-app record | OPEN (O-8 route decided, r11; no TVS-E answer and no record) |
| B-7 | PT6 and PT13 full scope | **full P6** | P4-X1 authorised (O-6), then `FULL_PASS` | **Unavailable** (O-6 decided: P4-X1 unauthorised, r11) |
| B-7L | …or a limited P6 instead | **limited P6**, then real printing beyond 20 labels | `passed_limited` run, plus a separately recorded owner O-9 approval (Admin); then the 20-label pilot, inspected and recorded by the owner (§20.5.1) | OPEN (O-9 capability approved, r11; nothing recorded) |
| B-8 | All other items PT1 to PT5, PT7 to PT12, S1 to S9 `FULL_PASS` (PT5 N/A only as allowed); evidence W1 to W9, serials, media | **P6** | P6 testing | OPEN |
| B-9 | Environment: a supported browser (O-4, **approved**) for any printing; version-change gating for real printing only if O-10 is approved | any printing (browser); real printing (O-10) | Chrome or Edge stable (M24); O-10 | O-4 closed; O-10 OPEN |
| B-10 | Font selected (O-2 **approved** rule) and validated: TTF/OTF, licence, ₹, GSUB/GPOS, name ID 5, in the renderer manifest | any printing (no renderer v1 without the font) | implementation prerequisite | OPEN (prerequisite, not a decision) |

No blocker is cleared by this document. The D8 dimensions are not a blocker.

*End of the P0 V2 design, revision r11. This document changes no code, database, migration, configuration, driver, printer or scanner. P5 implementation is authorised (r11); P6 physical acceptance is not.*
