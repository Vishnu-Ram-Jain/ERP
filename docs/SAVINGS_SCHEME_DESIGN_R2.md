# Savings Scheme — design revision 2 (APPROVED 2026-12-23; final decisions in §0)

Companion to [SAVINGS_SCHEME_DESIGN.md](SAVINGS_SCHEME_DESIGN.md) (revision 1), which stays accepted except where this
revision replaces it. **Design only**: no code, migration, database change or commit.
Every figure was computed with the released `sales/pricing.py` (Silver Rate **R = ₹150.50**, GST 1.5 % + 1.5 %).
Decisions waiting for you are marked **[Decision Pn]** and listed in §12.

Replaced from revision 1: the numbering of §13 (→ §3 here), the Day Book treatment of cancelled payments in §4
(→ §5), the per-line credit cap of §6.2 (→ §1.2 and §6), and D3 (purchase wastage, now open).

---------------------------------------------------------------------------------------------------------------------

## 0. Final decisions (Product Owner's development approval, 2026-12-23)

These replace any "[Decision Pn]" option text below.

| # | Decision |
|---|---|
| P1 | Four Adjustment Types: INR, WEIGHT, NO_WA_MC, NO_WT_WA_MC (Money: INR / NO_WA_MC; Weight: WEIGHT / NO_WT_WA_MC). |
| P2 | Purchase wastage is **configurable per scheme type** for the NO_ types: "Waive Sale Wastage Only" or "Waive Purchase and Sale Wastage". Applies to the covered portion only. |
| P3 | Coverage in fine grams: net × purity / 100. |
| P4 | Early closure: the original monetary principal as INR purchase credit only. No bonus, offer or waiver. Weight schemes do not keep the grams. |
| P5 | Grams rounded once per receipt, ROUND_HALF_UP, 3 dp (bound n × 0.0005 g). |
| P6 | Store the exact utilised grams, the monetary adjustment and the rounding difference. |
| P7 | Operational P&L: principal, bonus, offer, waiver, weight rate difference and rounding kept separate (product cost included in the reconciliation). |
| P8 | Line discounts allowed on uncovered products; coupon rule 7 and the single discount mode stay. |
| P9 | Repair Orders can never use scheme redemption (billing, transfer, payment collection, order edit, type change; not indirectly via Customer Balance), enforced in frontend and backend. |
| P10 | A Weight refund pays only the cost basis of unused principal. |
| P11 | Liability report = principal + earned bonus; closure is always manual. |
| P12 | Purity table: % and flat charges on the covered metal, within limits. |

Also approved: Chit ID = Group Code + exactly 4 digits (max 9,999 per group, remaining capacity shown, enrolment
refused when exhausted); Receipt `M2627CPY0049`; Disbursement `M2627DISB0002`; no reuse, no wrap; old-system
references kept separately. Partial-use rounding: never redeem money without consuming the matching grams, even when
the rounded grams would be 0 (bound R × 0.0005 + 0.005, derived). Chit payment mode is non-cash and linked to the
Disbursement ID. Sale edit/cancel reverse exact stored balances. Product Order transfer: New orders of the same customer
only, money and scheme kept apart, cancellation returns the scheme part to the disbursement. Permissions are enforced on
the server and never granted to the Employee role automatically. One additive migration per batch, single head.

Implementation status: **Batch A built** on `feature/savings-scheme` (migration `e5b9c2d7f1a4`), not committed.


## 1. Adjustment Types

### 1.1 Definitions (two questions per type)

| Type | Balance measured in | Wastage and MC on the covered metal | Scheme kinds |
|---|---|---|---|
| **INR** | ₹ | charged as normal | Money; a Weight chit closed in ₹ |
| **WEIGHT** | grams, valued at the bill's R | charged as normal | Weight |
| **NO_WA_MC** | ₹ | waived (purity table) | Money; a Weight NO_WT_WA_MC chit closed in ₹ |
| **NO_WT_WA_MC** | grams | waived (purity table) | Weight |

A Money scheme can use INR or NO_WA_MC; a Weight scheme WEIGHT or NO_WT_WA_MC. When a Weight chit is closed in ₹
(§2), WEIGHT becomes INR and NO_WT_WA_MC becomes NO_WA_MC. **[Decision P1: approve the four definitions]**

### 1.2 How a bill uses a chit (all four types)

1. **Waiver (only the two NO_ types), before GST.** For each covered calculated line:

        base fine grams   b = round3(Net × purity / 100)
        covered grams     c = min(b, grams the balance still covers)        (₹ balance: round3(₹ left ÷ R))
        k                 = c / b                                            (partial coverage)
        waiver            = round2(k × (Sale Wastage value + Sale MC + [purchase wastage value, if P2 = waived]))
                            − the purity-table charge on the covered part (§1.4); never below 0

   Sale Wastage value = metal value − metal value with Sale Wastage 0 (works for %, /gm and /pcs);
   purchase wastage value = metal value with Sale Wastage 0 − metal value with no wastage at all.
   The waiver is a pre-GST line discount "Scheme benefit"; GST is calculated on what remains.
2. **Chit payment, after GST (all four types).** The chit pays min(Net Payable, available value); a gram balance is
   valued at grams × R. Whatever remains (GST, uncovered lines) can be paid by the same chit if value is left.

Coverage only decides **which wastage and MC are waived**; it never pays anything. The payment only pays; it never
waives. Waived value and paid value never overlap, so there is no double adjustment. (This replaces revision 1's
per-line credit cap: there is no per-line credit any more, so no cap difference arises.)

### 1.3 Same product, equivalent balances

Ring, 10.000 g, 92.5, Sale Wastage 8 %, MC ₹20/gm, no purchase wastage: Sale Value 1,712.50, **bill 1,763.88**.
Balances: **₹1,500** or **9.967 g** (= 1,500 ÷ 150.50).

| Type | Waiver | Bill total | Chit pays | Customer pays | Left on the disbursement |
|---|---|---|---|---|---|
| INR (₹1,500) | — | 1,763.88 | 1,500.00 | 263.88 | ₹0 |
| WEIGHT (9.967 g) | — | 1,763.88 | 1,500.03 (9.967 g) | 263.85 | 0 g |
| NO_WA_MC (₹1,500) | 320.40 (9.250 g covered) | 1,433.86 | 1,433.86 | 0.00 | ₹66.14 |
| NO_WT_WA_MC (9.967 g) | 320.40 (9.250 g covered) | 1,433.86 | 1,433.86 (9.527 g) | 0.00 | 0.440 g |

On a later day with R = ₹172.87 the same 9.967 g is worth ₹1,723.00, while ₹1,500 stays ₹1,500: that is the whole
difference between a ₹ balance and a gram balance.

### 1.4 The purity adjustment table (two NO_ types)

One row per purity, copied into each chit at enrolment (§9). It states **what a scheme customer still pays** on the
covered metal (all 0 = everything waived, as in your current WS5/WS11 setup):

| Column | "%" means | "Flat" means |
|---|---|---|
| Wastage charge | % of the covered metal value, c × R | ₹ per covered gram (net weight covered = k × weighed grams) |
| MC charge | % of the covered metal value | ₹ per covered gram |

Charged only on the covered part; never more than the piece's own wastage / MC on that part.
Example, Ring with the table "wastage 2 %, MC ₹5 flat":

| Balance | Covered | Normal wastage + MC on it | Table charge | Waiver | Bill | Chit pays | Customer pays |
|---|---|---|---|---|---|---|---|
| 9.967 g | 9.250 g (k = 1) | 120.40 + 200.00 | 27.84 + 50.00 | 242.56 | 1,514.04 | 1,500.03 | 14.01 |
| 5.000 g | 5.000 g (k = 0.5405) | 65.08 + 108.11 | 15.05 + 27.03 | 131.11 | 1,628.83 | 752.50 | 876.33 |
| 5.000 g, no table | 5.000 g | 65.08 + 108.11 | 0 | 173.19 | 1,585.49 | 752.50 | 832.99 |

### 1.5 Purchase wastage — two options for your decision **[Decision P2]**

Ring with purchase wastage 2 % (bill 1,794.88), 9.967 g, NO_WT_WA_MC:

| Option | Waiver | Bill | Chit pays | Left |
|---|---|---|---|---|
| a. purchase wastage still charged | 320.40 | 1,464.86 | 1,464.86 (9.733 g) | 0.234 g |
| b. purchase wastage waived too | 350.50 | 1,433.86 | 1,433.86 (9.527 g) | 0.440 g |

Purchase wastage is the dealer's wastage built into the piece's price (purity points); (a) keeps the shop's cost
recovery, (b) is more generous. It matters most for Silver Articles (§1.7).

### 1.6 Sale Wastage and MC types (30 g available, NO_WT_WA_MC)

| Piece | Wastage | MC | Normal bill | Waiver | Bill | Chit pays |
|---|---|---|---|---|---|---|
| Ring 10.000 g | 8 % | ₹20 /gm | 1,763.88 | 320.40 | 1,433.86 | 1,433.86 (9.527 g) |
| Chain 20.000 g | 0.05 g /gm (1.000 g) | 5 % | 3,161.66 | 285.38 | 2,867.72 | 2,867.72 (19.054 g) |
| Anklet 30.000 g | 0.5 g /pcs | ₹150 /pcs | 4,527.79 | 219.61 | 4,301.58 | 4,301.58 (28.581 g) |

A /pcs MC on a partly covered piece is waived in proportion k (one piece, one charge).

### 1.7 Silver Articles

Article 50.000 g, purity 70, purchase wastage 18 %, auto Sale Wastage 12 % (points = 100, line rate = R), MC ₹10/gm:
Sale Value 8,025.00, **bill 8,265.76**; base fine grams 35.000. Balance 40 g, NO_WT_WA_MC:

| Option P2 | Waiver | Bill | Chit pays | Customer pays | Left |
|---|---|---|---|---|---|
| a. purchase wastage charged | 1,403.00 (SW 903.00 + MC 500.00) | 6,820.66 | 6,020.00 (40 g) | 800.66 | 0 g |
| b. purchase wastage waived | 2,757.50 | 5,425.52 | 5,425.52 (36.049 g) | 0.00 | 3.951 g |

Coverage is in **fine grams** (35 g of the 50 g article), because saved grams are 99.9 grams.
**[Decision P3: coverage in fine grams (proposed) or in the article's weighed grams]**

### 1.8 Fixed-value pieces, Piece lines, order and repair bills

No weight pricing, so no waiver: the chit pays them as a plain payment. Idol (fixed ₹3,000, bill 3,090.00) with 20 g:
chit pays 3,010.00 (20 g), customer pays 80.00. A bill mixing calculated and fixed pieces waives only the calculated
lines; the payment covers the whole bill (revision 1, §6.3).

## 2. Early closure **[Decision P4]**

No automatic bonus or offer. For a Weight chit closed after 3 of 5 dues (₹6,000 paid, 36.044 g held):

| Option | The customer keeps | At R = ₹172.87 | At R = ₹150.50 |
|---|---|---|---|
| A. Original money principal as purchase credit | ₹6,000.00, fixed | ₹6,000.00 | ₹6,000.00 |
| B. Accumulated grams | 36.044 g, valued on the bill day | ₹6,230.93 | ₹5,424.62 |

A protects the shop from a rising rate and the customer from a falling one; B keeps the weight promise even though
the agreement was broken. A Money chit has only option A. Recommendation: **A**, because the weight guarantee is a
benefit of completing the scheme. The choice can be a setting per scheme type if you want both.

## 3. Numbering (as approved; no change)

| Document | Format | Capacity and protection |
|---|---|---|
| Chit ID | Group Code + 4-digit serial, e.g. **WS50002** | **exactly 4 digits**: 9,999 chits per group; unique index |
| Payment Receipt | Branch + FY + **CPY** + 4-digit counter, e.g. **M2627CPY0049** | 9,999 per financial year, then grows; unique index; restarts each FY |
| Disbursement ID | Branch + FY + **DISB** + 4-digit counter, e.g. **M2627DISB0002** | as receipts |

Counters are taken under the branch lock, like Bill Nos. **Ambiguous Chit IDs are prevented by construction**: the
serial is always exactly 4 digits, so two different group codes can never produce the same Chit ID (equal IDs with a
4-character suffix imply equal group codes). Without that rule WS1 + 10002 and WS11 + 0002 would both read
"WS110002" (WS1 and WS11 both exist in your Zinger data). Setup validates the group code (letters and digits,
upper case, unique) and shows each group's remaining capacity; when a group reaches 9,999 chits, enrolment in it is
refused with "group full: create a new group code" (a Chit ID is never generated and then rejected). Receipt and
disbursement counters may grow past 9,999 without ambiguity, because their prefix is fixed. Imported Zinger receipt and Chit references are kept as they were.
**Idempotency**: every write carries an `Idempotency-Key`; a retry with the same key and body returns the same receipt,
disbursement or bill; the same key with a different body is refused (409), as in Sales and Orders.

## 4. Instalments and receipts

* A receipt covers **1 or more whole instalments**; it stores the instalment count. Instalments are numbered
  cumulatively over the active receipts in payment-date order: a receipt of 3 instalments after due 2 settles dues 3–5.
* **Overdue**: due n is overdue when its due date has passed and fewer than n instalments are paid.
* **Bonus lateness**: each due is "paid on" the date of the receipt that covers it.
* **Cancelling** a multi-instalment receipt cancels all its instalments; later receipts settle earlier dues
  (receipt numbers never change); overdue and eligibility are recalculated.
* **Rounding per receipt** (proposed): one rate and one conversion per receipt, matching the cash received.

Rounding each instalment separately makes an error of up to 0.0005 g **per instalment**, so for a receipt of n
instalments the two methods can differ by up to **n × 0.0005 g** (rounded to the milligram), growing with n.
Worst cases found for ₹2,000 instalments at rates ₹140.00–₹200.00:

| Instalments in the receipt | Rate | Per receipt | Per instalment | Difference |
|---|---|---|---|---|
| 2 | 140.00 | 28.571 g | 14.286 × 2 = 28.572 g | 0.001 g |
| 5 | 140.01 | 71.423 g | 14.285 × 5 = 71.425 g | 0.002 g |
| 11 | 140.07 | 157.064 g | 14.279 × 11 = 157.069 g | 0.005 g |
| 12 | 140.09 | 171.318 g | 14.277 × 12 = 171.324 g | 0.006 g |

Per receipt has a single rounding (at most 0.0005 g) whatever n is; it is the conversion of the money actually
received at one rate. **[Decision P5: per receipt]**

## 5. Payment corrections and the Day Book

A correction is **not** a cash movement. Payments are versioned, as Expenses already are (`expenses.version`): the
original stays in the history, the Day Book shows the current version on its payment date, and an audit row records
who changed what and why.

| Correction | Effect | Day Book |
|---|---|---|
| Agent, counter, collection type, remarks | new version | none |
| **Rate only** (Weight) | grams recalculated (₹2,000: 12.903 g at 155 → 12.121 g at 165); ₹ unchanged | none |
| Mode / reference | new version | same day, same amount, corrected mode |
| Amount or date (typing error) | new version; dues recalculated | corrected figure on the (corrected) date, marked "corrected" |
| **Void** (entered for the wrong chit, never received) | payment Cancelled, kept visible | removed: it never happened (no refund row) |
| Money actually paid back | only by the refund exception (§10) | money out, refund receipt |

Correction permissions: `scheme:payment_edit` (versions), `scheme:payment_cancel` (void). Refused once the chit is
closed. The Day Book of a past day can change after a correction (as for Expenses); the correction report lists them.
**Entry kind** (current / late entry / imported), original payment date, entry date, rate, grams and source reference
are never changed by a correction; imported opening balances never appear in the Day Book and are filtered apart in
every report.

## 6. Weight redemption and rounding

| Rule | Detail |
|---|---|
| Grams → ₹ | value = round2(grams × R), R = the bill's Silver Rate (99.9) |
| ₹ → grams (partial use) | grams used = round3(₹ applied ÷ R), ROUND_HALF_UP; if ₹ applied = the whole value, **all** grams are used |
| Rounding difference | ₹ applied − round2(grams used × R). Bound, derived from the precisions: grams are rounded to 0.001 g (error ≤ 0.0005 g) and money to ₹0.01 (error ≤ ₹0.005), so **\|difference\| ≤ R × 0.0005 + 0.005**: ₹0.080 at R 150.50, ₹0.091 at 172.87, ₹0.130 at 250.00 (largest seen in 200,000 random amounts: ₹0.08, ₹0.09, ₹0.12). Nothing is hard-coded; the difference is **stored on each use row** and reported ("Scheme rounding") |
| Over-use / negative | ₹ ≤ Net Payable, ₹ ≤ value, grams ≤ balance; checked after the disbursement lock; database check constraints (balance ≥ 0) |
| Reversal | restores the grams, ₹ and the offer / bonus / principal split **stored on the use row**; never recalculated at a new rate |

Example: 36.044 g, bill ₹2,000.00 at R 172.87: grams used 11.569 (value 1,999.93) → rounding ₹0.07 recorded; balance
24.475 g. Using 11.570 g would cost the customer ₹0.11 instead; recording the 7 paise is the smaller, explicit
difference. **[Decision P6]**

## 7. Product Order integration (existing behaviour confirmed in the code)

Today (`orders/service.py`, `orders/billing.py`, `sales/cancel.py`):
* **Order cancellation** (before delivery): the whole held advance is refunded by money modes or kept as Customer
  Credit; reservations end.
* **Delivery**: the held advance is applied to the delivery bill.
* **Delivery bill edit**: payments and details only; the applied advance is not edited.
* **Delivery bill cancellation**: the applied advance is treated as money paid on the bill, by the modes it was
  received in (`applied_by_mode`); refunded or kept as Customer Credit; the order stays Delivered, "Bill cancelled".

Proposed (reusing the same code, adding a source):
* `product_order_payments` gains `source` (money / scheme) and `disbursement_id`. A transfer is an advance with mode
  **Chit**; it reduces the disbursement in the **same transaction** (lock: product order → chit → disbursement), so
  the value is never available in both places.
* Order screens and receipts show money advances and **scheme transfers** apart; "Advances held" shows both.
* Customer ownership: the order's customer must be the chit's customer.
* **Order cancellation**: the scheme part returns to its disbursement (use reversal); the settlement choice covers only
  the money part. **Delivery**: the transfer is applied like any advance (no change). **Delivery bill edit**: unchanged.
  **Delivery bill cancellation**: the Chit part of the applied advance returns to the disbursement; the money part
  keeps today's refund / credit choice; the order stays Delivered, "Bill cancelled".
* No Day Book row for a transfer or its return.

## 8. Profit & Loss and reconciliation (management view)

Proposed recognition **[Decision P7]**:
* Principal is a **liability**, never revenue.
* Bonus and offer: a cost **when the disbursement is created** ("Savings scheme benefits" in P&L), reversed if an
  unused disbursement is cancelled, and the unused part reversed if it is forfeited at a refund.
* Waivers: a **Sales discount** only (never also a scheme benefit).
* Weight chits: the difference between the ₹ collected for the grams used and their value on the bill day is
  "Weight scheme rate difference" (gain or loss), recognised **at use**; until then it shows only in the liability
  report as an unrealised valuation.
* Statutory accounting and GST classification of all of these stay separate items for the accountant.

| Event | Day Book | Scheme liability | P&L |
|---|---|---|---|
| Collections: Money ₹2,000 × 5 | +10,000 | +10,000 principal | — |
| Weight valuation: 60.665 g collected for ₹10,000 (avg ₹164.84/g) | — | report date R 172.87: value 10,487.16 (unrealised +487.16); R 150.50: 9,130.08 (−869.92) | — |
| Maturity bonus ₹1,000 at closure | — | +1,000 bonus | benefits −1,000 |
| Offer ₹500 at closure | — | +500 offer | benefits −500 |
| Waiver on the Ring (NO_WA_MC) | — | — | Sales discount 320.40 (reduces revenue once) |
| Partial use: disbursement 11,500 (offer 500, bonus 1,000, principal 10,000) on bill 8,015.54 | 0 (no cash) | −8,015.54 (offer 500, bonus 1,000, principal 6,515.54); principal 3,484.46 left | Sales 7,782.08; GST 233.46 to the GST account; no further benefit cost |
| Weight use: 24.139 g (23.139 g principal collected for ₹4,000 + 1.000 g bonus) at R 150.50, chit pays 3,632.92 | 0 | −24.139 g | rate difference on principal: 3,482.42 − 4,000.00 = −517.58 (gain to the shop of 517.58 is shown as negative cost) |
| Product Order transfer ₹11,000 | 0 | −11,000 scheme, +11,000 order advance (scheme-funded) | — until the delivery bill |
| Refund exception: unused principal ₹3,484.46 | −3,484.46 (money out) | −3,484.46 | — |
| Sale cancellation of the 8,015.54 bill | 0 | +8,015.54 back, same split | Sales and discount removed; benefits unchanged (recognised at closure); rate difference reversed |
| Order cancellation | 0 for the transfer | +11,000 back to the disbursement | — |

Reconciliation identities (tests and the Scheme Liability report): Day Book "Savings scheme" = current + late
payments − refunds (versions as current); Σ Chit on bills − reversals = Σ uses to sales; Σ scheme transfers − returns =
Σ uses to orders; liability = principal + bonus + offer − used + reversed − refunded; Sales revenue and Shop Metal
Stock unchanged by collections.

### 8.1 One Weight chit from collection to final P&L (NO_WT_WA_MC; consumption bonus → principal)

**Collections** (Day Book +₹10,000 in five receipts; liability 60.665 g, cost basis ₹10,000 = avg ₹164.84/g):
16-11-2026 ₹2,000 @ 178.00 = 11.236 g · 16-12 @ 168.00 = 11.905 g · 16-01-2027 @ 155.00 = 12.903 g ·
16-02 @ 160.00 = 12.500 g · 16-03 @ 165.00 = 12.121 g → **60.665 g**.

**Closure at maturity** 16-04-2027, rate ₹170.00, bonus 1.000 g → disbursement **61.665 g**.
P&L: **Savings scheme benefits ₹170.00** (1.000 g × 170.00), recognised once, here.

**Redemption** (each bill priced by the released Sales code; waivers are pre-GST line discounts):

| Bill | R | Goods | Gross | Waiver | Taxable | GST | Bill total | Chit pays | Grams used | Cash |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 172.87 | Anklet 30 g (/pcs wastage, /pcs MC) | 5,026.95 | 229.95 | 4,797.00 | 143.92 | 4,940.92 | 4,940.92 | 28.582 (bonus 1.000 + principal 27.582) | 0 |
| 2 | 160.00 | Chain 20 g + Ring 10 g | 5,071.40 | 631.40 | 4,440.00 | 133.20 | 4,573.20 | 4,573.20 | 28.583 | 0 |
| 3 | 165.00 | Lamp, fixed ₹1,000 (no waiver) | 1,000.00 | — | 1,000.00 | 30.00 | 1,030.00 | 742.50 (all of 4.500 g) | 4.500 | 287.50 |
| | | | **11,098.35** | **861.35** | **10,237.00** | **307.12** | **10,544.12** | **10,256.62** | **61.665** | **287.50** |

**Valuation of each use** (value of the grams on the bill day − their cost basis; a positive figure is a cost):

| Use | Bonus g × R − bonus cost | Principal g × R | Cost basis | Principal rate difference | Rounding (stored) | Chit pays |
|---|---|---|---|---|---|---|
| Bill 1 | 172.87 − 170.00 = **2.87** | 4,768.10 | 4,546.61 | **221.49** | −0.05 | 4,940.92 |
| Bill 2 | — | 4,573.28 | 4,711.61 | **−138.33** | −0.08 | 4,573.20 |
| Bill 3 | — | 742.50 | 741.78 (the rest of ₹10,000) | **0.72** | 0.00 | 742.50 |
| Total | 2.87 | | **10,000.00** | **83.88** | **−0.13** | **10,256.62** |

Cost basis of principal grams = grams × 10,000 ÷ 60.665, 2 dp; the last use takes what is left, so the bases add up
to exactly ₹10,000.

**Proof that nothing is counted twice**

    value given by the chit 10,256.62 = principal 10,000.00 (liability, never revenue)
                                      +    170.00  bonus      (benefits, at closure only)
                                      +      2.87  bonus rate difference (rate difference, not bonus)
                                      +     83.88  principal rate difference
                                      −      0.13  rounding
    sales settled: 10,256.62 chit + 287.50 cash = 10,544.12 = net sales 10,237.00 + GST 307.12

**Final P&L effect** (management view; cost of goods = the pieces' Purchase Values, unchanged by the scheme):

| Line | Amount |
|---|---|
| Gross sales | 11,098.35 |
| Discounts — scheme waivers (only here) | −861.35 |
| Net sales | 10,237.00 |
| Savings scheme benefits (bonus at closure) | −170.00 |
| Weight scheme rate difference (2.87 + 83.88) | −86.75 |
| Scheme rounding | +0.13 |

Day Book over the whole life: +10,000.00 (collections) + 287.50 (cash on bill 3). Liability at the end: 0 g, ₹0.
Shop Metal Stock: unchanged throughout.

## 9. Configuration and historical integrity

* Each chit stores an **immutable snapshot** of its terms: kind, months, instalment, bonus, lateness rule, adjustment
  type, refund policy, early-closure basis and its **own copy of the purity table** (`scheme_chit_adjustments`).
  A scheme type with chits can be stopped or copied into a new type, never edited in its money terms; stopped types
  and their history stay readable.
* Rate override at payment is checked with the **`scheme:rate_override` permission** (granted to Admin by default,
  not a role check).
* Uniqueness: group code, Chit ID, receipt no., disbursement no., idempotency keys, (chit, version) of payments, one
  active disbursement per chit.

## 10. Other business decisions

| Topic | Explanation | Recommendation |
|---|---|---|
| **Waiver with other discounts / coupons** [P8] | Silvix allows one discount mode per bill (line, % or Final Amount). A waiver is a line discount, so % and Final Amount bills cannot carry one. Line discounts on lines **not covered** by the scheme fit. Coupons: your coupon rule 7 says "never with another discount" | Allow ordinary line discounts on uncovered lines; % / Final Amount not with a waiver (technical); coupons follow the existing coupon rule 7 unless you change it |
| **Chit on Repair Orders** [P9] | Repair bills refuse discounts and exchange (your rule); a Chit is a payment, not a discount; no waiver (no metal sold) | Allow as a plain Chit payment; GST classification of a service paid from scheme money goes to the accountant |
| **Refund exception for Weight chits** [P10] | Unused grams (e.g. 10.850 g of 36.044 g for which ₹6,000 was paid) can be refunded at: (i) the ₹ collected for them, avg rate → ₹1,806.13; (ii) today's value → ₹1,875.64 at 172.87 / ₹1,632.93 at 150.50; (iii) the lower of the two | (i): the customer gets back exactly the money paid for the unused grams; no gain or loss on the rate |
| **Matured but unclosed** [P11] | The customer has earned the bonus but has not closed | The liability report shows principal + bonus earned separately (Weight valued at the report-date rate); bonus enters P&L only at closure |

## 11. Development batches (accepted)

A: scheme types, enrolment, collections, corrections, receipts, passbook, gifts, credibility.
B: maturity, closure, disbursement, refund exception.
C: Sales and Product Order integration, reconciliation.
D: reports, dashboard, permissions review, end-to-end tests.
Each batch: its own additive migration (single Alembic head), tests by risk, scratch-database check, separate commits.

## 12. Decisions for you

| # | Decision | Proposed |
|---|---|---|
| P1 | The four Adjustment Types | §1.1 grid |
| P2 | Purchase wastage on covered metal | Your choice: (a) charged / (b) waived (§1.5, §1.7) |
| P3 | Coverage unit | Fine grams |
| P4 | Early closure of a Weight chit | A: money principal as purchase credit |
| P5 | Gram rounding | Per receipt |
| P6 | Partial-use rounding | Half-up grams, difference recorded |
| P7 | P&L recognition | Bonus/offer at closure; waivers as discount; weight rate difference at use |
| P8 | Waiver with discounts / coupons | Line discounts on uncovered lines; coupons per rule 7 |
| P9 | Chit on Repair Orders | Plain payment allowed |
| P10 | Weight refund value | ₹ collected for the unused grams |
| P11 | Matured, unclosed | Shown in the liability report; P&L at closure |
| P12 | Purity table units | §1.4 (% of covered metal value / ₹ per covered gram) |
