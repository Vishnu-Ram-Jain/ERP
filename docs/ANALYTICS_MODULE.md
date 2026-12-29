# Business Analytics and Forecasting (ERP-DEV-098)

Owner approval 2026-12-27: the final plan (owner's decisions 1–4 below). **Status: Phase 1 (Business Trends: sales
and money) merged into `master` (PR #85, `d038480`, 2026-12-27, CI green); Phase 2 (purchases, stock, customers, silver
rate) merged into `master` (PR #88, `1bb2bb2`, 2026-12-27, CI green); Phase 3 (profit) merged into `master` (PR #91,
`4cf8b08`, 2026-12-28, CI green); Phase 4 (Forecast & Suggestions tab) merged into `master` (PR #94, `da61362`,
2026-12-28, CI green); source alignment (§6.3) merged into `master` (PR #97, `23a3d67`, 2026-12-29, CI green);
Phase 5 (Suggestions, §9, owner approval 2026-12-29) implemented on `feature/data-analysis`, not committed; Phase 6
not started.** Each phase needs
its own pull request and the owner's approval.

This document is the specification for the code. When the code and this document disagree, the code wins and this document
is corrected in the same pull request (CLAUDE.md §1).

## 1. Owner decisions (2026-12-27)

| # | Decision |
|---|---|
| 1 | Build on `feature/data-analysis`, branched from `master` `7c3b2b0`. Do **not** rebase onto the integration branch (unreleased GST work). `master`'s Profit & Loss is the source of truth. Analytics must reconcile with the later GST changes without duplicating any financial calculation (§6.1). |
| 2 | The shop went live in mid-December 2026. Each figure is labelled as either calculable now, an early observation, a forecast waiting for history, or unavailable (§4). No misleading period comparisons or forecasts. "Not enough historical data yet" is shown where they would be. Every forecast has a stated and justified minimum (§5.1). |
| 3 | Summary, Orders and Savings Scheme stay exactly as they are. The new tabs complement them. Nothing disappears without explicit approval. |
| 4 | Reports' calculations are reused. Profit follows the existing P&L rules. Missing cost is always identified. Incomplete profit is never presented as total shop profit. Totals reconcile with Reports (§3.3). |
| — | Incremental delivery: each phase can be tested on its own and comes through its own pull request (§7). |

Still open (§8): the release path to `master`, the thresholds, the best-seller level, the average-bill scope and the cache delay.

## 2. Layout and navigation

Dashboard tabs, in order: **Summary** (opens first, unchanged) · **Business Trends** (`?tab=trends`) ·
**Forecast & Suggestions** (`?tab=forecast`) · **Orders** (unchanged) · **Savings Scheme** (unchanged). The only change to
`DashboardPage.tsx` is two entries in its tab list.

- **Business Trends**
  - **Toolbar:** This Week, Last Week, This Month, Last Month, This FY, Custom (≤ 366 days, not after today, the existing `check_period`). The comparison period is named, with "Records since D0" and Refresh.
  - **Sections, top to bottom:**
    - a headline sentence built from a template;
    - 6 KPI cards: net sales, bills, average bill, gross profit on bills with known cost, money collected, to collect;
    - sales each day;
    - sales by category;
    - Going well / Needs attention;
    - stock health;
    - bought compared with sold;
    - customers;
    - silver rate.
  - **Shown to** users with any of `sale:read`, `purchase:read`, `inventory:read`. Each section has its own permission (§3.2), and sections a user may not read come back empty.
  - **Phase 1 as built:** the tab is listed for `sale:read` only, because its only sections so far are sales and money (the endpoint already accepts any of the three permissions; Phase 2 widens the tab). The sixth KPI card is Discounts given (S5) until Phase 3 adds gross profit; Going well / Needs attention follows in Phase 5.
  - **Phase 2 as built:** the tab is listed for any of `sale:read`, `purchase:read`, `inventory:read`. Below the sales sections: Stock health (K1 cost only with `sale:view_cost`, K2 Stock Ageing with the opening-stock note, K3, K5) and Pieces in and out by week (K6); Purchases (P1, P2 with `dealer:read`) with owed to dealers (P4, `dealer_transaction:read`); Bought compared with sold (P3, also `sale:read`); Customers (C1–C3, walk-in check); Silver rate (R1, `metal_rate:read`). Each comes back null without its permission. Differences from this text: DECISION_LOG "Phase 2 as built".
  - **Phase 3 as built:** for `report:profit_loss` holders the sixth KPI card is Gross profit on bills with known cost (discounts move into the Net sales card's note), and a profit section (G1–G5) with Profit by month (G6, G7 also with `expense:read`) comes first below the sales sections. Every figure is `profit_loss()`'s own, under the profit display rule (§3.3). Differences from this text: DECISION_LOG "Phase 3 as built".
- **Forecast & Suggestions**
  - **Sections, top to bottom:** a banner stating the basis (dates, number of bills); estimate cards, or "waiting" cards that give the date they become available; the weekly chart; the stock outlook; suggestions; what is still waiting.
  - **No period picker.** It works "as of yesterday", from complete days only.
  - **Shown to** users with `sale:read`. The stock outlook also needs `inventory:read`.
  - **Phase 4 as built:** the tab lists the estimate cards (7-day sales and bills, 4 weeks, 1–3 months, seasons, category demand), each with its confidence, range and backtest note, or a waiting card with its date; the weekly chart; the stock outlook (days of cover by category against the 30-day target, may run out, 90-day slow-moving, "No sale recorded since Silvix go-live" before 90 days); and "Coming later" (the purchase quantity, Phase 6, and suggestions, Phase 5). **Wording (owner 2026-12-28):** the main view is in business language, without method names, formulas or field names: each card shows "About" the estimate, its likely range, the confidence label and one sentence on how far to rely on it; the method, the methods compared and on how many complete past estimates, the past error (pooled, weighted by actual volume), how many individual figures fell inside their range, and the label rule sit in a collapsed "How was this estimate calculated?" section. Stock signals read "Stock may run low in approximately N days (aim: at least 30 days)", "No sale recorded for this category in the last 90 days", "N% of available pieces have been in stock for 90 days or more" and "Current stock may take more than six months to sell at the recent sales pace". Owner 2026-12-28: Holt weights fixed at α 0.3, β 0.1; category demand in pieces with its ₹ share. Differences from this text: DECISION_LOG "Phase 4 as built".
- **Links:** each card links to the existing report or list for the same period.
- **Charts:** in-house SVG, following `DailyBars` / `RateLine`. No chart library is added.
- **Theme:** BRAND emerald.

## 3. Catalogue and exact definitions

### 3.1 Notation

- **B(p)**: the bills of period p, i.e. `reports.details.sale_filters(from, to, {})`. That is: not deleted, status active, `bill_date` in p. It is the filter Reports use, called, never copied. Cancelled bills count nothing, and an edited bill counts its current figures.
- **Items**: the bill's `sale_items` with `is_active`.
- **Dates**: IST business dates (`business_today()`).
- **Money**: `Decimal`, 2 dp ROUND_HALF_UP, rounded where produced (`app/common/money`).
- **Percentages**: 2 dp. A division by zero gives "—".
- **Weights**: 3 dp.
- **D0**: the date of the first active bill, worked out from the records.

### 3.2 Metrics

The "Taken from" column names the existing function whose value is passed through. "Must equal" is the reconciliation test.

| # | Metric | Definition | Taken from | Must equal | Permission |
|---|---|---|---|---|---|
| S1 | Net sales | Σ `taxable_value` over B(p) (before GST; dealer bills included) | `sales_report().revenue.taxable` | P&L Net sales; Sales Report taxable | `sale:read` |
| S2 | Bills | count of B(p) | `sales_report().revenue.bills` | Sales Report; Summary Bills | `sale:read` |
| S3 | Average bill | Σ `taxable_value` ÷ count over B(p) with `party_type` = customer | `sales_report()` with that filter | Sales Report, Party = Customer | `sale:read` |
| S4 | Items, weight sold | count, Σ `net_wt` of active items of B(p) | `sales_report()` pieces; `series` | Sales Report; Summary Items sold | `sale:read` |
| S5 | Discounts | Σ (`line_discount` + `bill_discount`) over B(p); share = ÷ Σ `subtotal`. Coupons come off before GST (COUPON_MODULE rule 2); a Phase 1 test confirms they are in this sum | `sales_report().revenue.discount`, `.subtotal` | P&L Discount and Gross sales; Sales Report | `sale:read` |
| S6 | Sales each day | Σ `taxable_value` per `bill_date` | `sales_report(group=day)` | Sales Report rows | `sale:read` |
| S7 | Sales by category | Σ `line_value` of active items by `category_name`. Repair Services = Σ `repair_charge`. A line "Bill discounts and adjustments" = S1 − (categories + repairs), so the total equals S1 | Sales Report grouping | Sales Report by category; total = S1 | `sale:read` |
| S8 | Category change | (S7 now − S7 previous) ÷ S7 previous × 100, under the comparison rule (§3.4) with ≥ 10 pieces in both periods | from S7 | S7 of both periods | `sale:read` |
| S9 | Best sellers | Top 10 at the agreed product level (§8) by pieces, then by value | `series` | Sold Items | `sale:read` |
| S10 | Slow sellers | ≥ 5 pieces in stock and ≤ 1 sold in the last 90 days | `series` + stock | Inventory list | `inventory:read` + `sale:read` |
| S11 | Sales by weekday | Average daily Σ `taxable_value` per weekday over complete weeks | `series` | daily rows | `sale:read` |
| M1 | Money collected, by mode | Summary's net received for p (received − refunded, including dealer-bill money and order advances), and Payments by mode | `sales_report().extra.net_received`, `.collections` (the Summary's own figures) | Summary; Day Book | `sale:read` |
| M2 | To collect | Customer ledger receivable now, and the overdue amount and bills exactly as Customer Outstanding shows them (past their due date). Current position only, so it has no "up / down" | `customer_outstanding()` | Customer Outstanding | `sale:read` |
| M3 | Exchange share | Σ (`bill_total` − `net_payable`) ÷ Σ `bill_total` | `sales_report().revenue` | Sales Report | `sale:read` |
| P1 | Purchases | Posted purchases by `transaction_date`: count, Σ `gross_value` (`calc_version` 2 only; older ones counted, not valued), Σ `gross_wt`, Σ `pure_wt` | `get_summary().purchases` | Summary Purchases; Purchase Report | `purchase:read` |
| P2 | Purchases by dealer | P1 per dealer; share of Σ `gross_value` | `series`, P1's filter | Purchase Report by dealer | `purchase:read` + `dealer:read` |
| P3 | Bought vs sold | Σ `gross_wt` of posted purchases vs Σ `gross_wt` of active items, per month. **By weight**: Purchase Value and Gross Value are not verified as comparable in money | P1 + `series` | P1; Sold Items | `purchase:read` + `sale:read` |
| P4 | Owed to dealers | Dealer Outstanding totals now | `dealer_outstanding()` | Dealer Outstanding | `dealer_transaction:read` |
| K1 | Stock at cost | Σ `purchase_value` of in-stock pieces with `purchase_value` > 0; coverage = those pieces ÷ all in-stock pieces | stock report function | Stock Report | `sale:view_cost` |
| K2 | Stock ageing | In-stock pieces, grams and cost per `AGE_BUCKETS` of (today − `inward_date`) | Stock Ageing function | Stock Ageing | `inventory:read` |
| K3 | Sell-through | Sold in W ÷ (sold in W + in stock now); W = 90 days, or since D0 if shorter | `series` | S4, stock counts | `inventory:read` + `sale:read` |
| K4 | Weeks of cover | In stock ÷ (sold in the last N complete weeks ÷ N), N = min(12, complete weeks); needs ≥ 10 pieces sold | `series` | stock, S4 | `inventory:read` + `sale:read` |
| K5 | Rate effect on stock | Σ `net_wt` × (rate today − rate 30 days earlier), per purity, over in-stock weight-priced pieces with a rate on both days. Indicative, never profit | Summary's stock method + `daily_rates` | Summary Indicative Stock Metal Value | `inventory:read` + `metal_rate:read` |
| K6 | Pieces in and out | Pieces tagged (`inward_date`) vs pieces sold, per week. A past stock level is not available | `series` | Summary Tagged in period; S4 | `inventory:read` |
| K7 | Low / excess stock vs target | **Not available**: no target field exists; it needs a decision and a schema change | — | — | — |
| G1 | Gross profit on bills with known cost | `profit_loss().gross_profit`, always with its coverage (`known_net_sales` ÷ `net_sales`) | `profit_loss()` | P&L Gross profit | `report:profit_loss` |
| G2 | Gross margin | `profit_loss().gross_margin_pct`; hidden when coverage < 80% (§8) | `profit_loss()` | P&L | `report:profit_loss` |
| G3 | Missing cost | `incomplete_bills`, `incomplete_net_sales`; linked to the P&L list | `profit_loss()` | P&L | `report:profit_loss` |
| G4 | Net profit | `profit_loss().net_profit`, **only when `is_complete`** | `profit_loss()` | P&L | `report:profit_loss` |
| G5 | Profit by category | `profit_loss().by_category` | `profit_loss()` | P&L | `report:profit_loss` |
| G6 | Monthly profit, expenses | `profit_loss(window).by_month`; a partial month is marked | `profit_loss()` | P&L monthly | `report:profit_loss` |
| G7 | Expenses by category | `profit_loss().expenses_by_category` | `profit_loss()` | P&L; Expense Report | `expense:read` |
| C1 | Buying customers | Distinct `customer_id` of customer bills of B(p). A record with ≥ 20 bills and ≥ 10% of the period's customer bills is named in a note (it may be a shared walk-in record); it is still counted (owner 2026-12-27) | `series` | Sales Report per customer | `sale:read` |
| C2 | First bill in Silvix / returning | First = the customer's first active bill falls in p; returning = an active bill exists before p. Never called "new customer" | `series` | C1 = first + returning | `sale:read` |
| C3 | Top 10 customers' share | Σ `taxable_value` of the top 10 ÷ Σ of customer bills | `series` | Sales Report | `sale:read` |
| C4 | Repeat rate | Customers with bills on ≥ 2 days in the last 180 days ÷ customers with ≥ 1 | `series` | — | `sale:read` |
| R1 | Silver rate history | `rate_per_gram` of the base purity by `rate_date`. Gaps are shown, never filled | `daily_rates` | Silver Rate history | `metal_rate:read` |

### 3.3 Profit display rule

- Gross profit is always labelled **"on bills with known cost"** and shows its coverage.
- If any bill lacks cost, the card names the number of bills and their net sales, says they are left out and not counted as 0, and links to the P&L list.
- The margin is hidden below 80% coverage.
- Net profit is shown only when every bill in the period has a known cost. This stops partial gross profit minus full expenses from reading as the shop's result.
- No headline says "profit" without "on bills with known cost".

### 3.4 Comparison rule

1. The previous period is calendar-aligned (owner 2026-12-27; the period buttons send it as `basis`):
   - **Week** (This Week, Last Week): the same weekdays of the week before (Mon–Wed → Mon–Wed).
   - **Month** (This Month, Last Month): the same dates of the month before (1–27 Dec → 1–27 Nov). A shorter month before stops at its last day (1–29, 1–30 or 1–31 Mar → 1–28 Feb; 1–29 Feb in a leap year). A complete month is compared with the complete month before (all of April → all of March), so This Month on its last day equals Last Month the next day.
   - **FY** (This FY): the same dates of the year before (1 Apr–27 Dec 2027 → 1 Apr–27 Dec 2026). The last day of February maps to the last day of February (28 Feb 2029 → 29 Feb 2028; 29 Feb 2028 → 28 Feb 2027).
   - **Custom**: the same number of days, ending the day before the period starts.
   - The two periods can differ in length by a few days (month and FY edge cases); the figures are period totals, and the compared dates are always named on screen.
2. A comparison is shown only if the whole previous period lies on or after D0. If not: "No comparison yet: Silvix records start on D0".
3. Both periods need ≥ 20 bills (KPI cards) or ≥ 10 pieces (a category). If not: "Too few sales to compare".
4. Change = (current − previous) ÷ previous × 100, 2 dp. A change within ±5% reads "about the same". Percentage points are used for margins and shares.
5. While fewer than 8 complete weeks exist, every comparison is labelled "Early observation".

## 4. Availability labels

The backend works out each label from the records: D0, complete weeks (Monday–Sunday, IST) and counts.

| Label | Meaning |
|---|---|
| **Ready** | A figure for the period, or a current position. Reliable now |
| **Early observation** | Calculated on limited history. Shown as "Early observation · based on N days since D0". Never triggers a suggestion |
| **Waiting for history** | Not calculated. Shows "Not enough historical data yet", what is needed, what exists, and when it becomes available |
| **Not available** | Cannot be calculated from the records, or needs a decision or schema change. Not shown; listed under "What is still waiting" |

**Today (2026-12-27):**

| Label | Metrics |
|---|---|
| Ready | S1–S7, M1–M3, P1–P4, K1, K2, K6, G1–G5, G7, C1, C3, R1 |
| Early observation | S9, K3, G6, C2 |
| Waiting for history | S8, S10, S11, K4, K5, C4 |
| Not available | K7 |

**Dates when D0 = 15-12-2026** (first complete week from 21-12-2026):

| Comparison | First shown |
|---|---|
| Week over week | 28-12-2026, as an early observation; Ready from 15-02-2027 |
| This Month vs the same days last month | 01-02-2027 |
| Last Month vs the month before | 01-03-2027 |
| Same month last year | 01-01-2028 |
| FY to date vs last FY to date | 01-04-2028 |

| Metric | Date |
|---|---|
| K5 (30 days of rates) | 14-01-2027 |
| K4 | 18-01-2027 early; Ready 15-03-2027 |
| S9, S11 (8 weeks) | 15-02-2027 |
| S10, K3 (90 days) | 15-03-2027 |
| C4 (180 days) | 13-06-2027 |
| C2, G6 | Ready 01-07-2027 |

Known limitations:
- Pieces tagged at go-live look new in K2: Inward Date is the tagging day. Stock health notes how many in-stock pieces were tagged on or before D0 (owner 2026-12-27).
- Customers' purchases before go-live are not in Silvix (C2).
- M2 and P4 have no as-of history.
- Any test bills dated before the real go-live would move D0. The coverage panel shows D0 for the owner to check. Records are never deleted.

## 5. Forecasting

Forecasts use plain Python and `Decimal`. There is no ML library, no AI service and no LLM producing numbers. Only complete days up to yesterday and complete weeks are used; today and the partial go-live week are left out. Records are never altered. **The silver rate is not forecast** (it is a market price); Summary's 7-day Estimate stays.

### 5.1 Eligibility

| Estimate | Method | Minimum history | Why | Earliest (D0 15-12-2026) | Confidence cap |
|---|---|---|---|---|---|
| Sales and bills, next 7 days | Weekday-adjusted average of the last 8 weeks | 8 complete weeks | ~8 observations per weekday for a stable mean; the backtest needs 4 weeks to fit and 4 to test | 15-02-2027 | Medium until 26 weeks, then High |
| Sales, next 4 weeks | Holt linear smoothing on weekly totals | 12 complete weeks | A trend needs ≥ 8 weekly points, plus 4 for the 4-week-ahead backtest | 15-03-2027 | Medium until 26 weeks, then High |
| Sales, next 1–3 months | The same, on monthly totals | 6 months (Low); 12 (Medium) | Under 6 points, a trend cannot be told from noise | 01-07-2027; 01-01-2028 | Medium |
| Festival and wedding seasons | Month-of-year factors | 24 months | Each month must be seen twice | 01-01-2029 | Medium |
| Category demand, next 4 weeks | Category's 12-week share × the 4-week estimate | ≥ 30 pieces of the category in 12 weeks | Under 30 sales, the share moves more than ±18% by chance | 15-03-2027 | Never above the total's |
| May run out | Days of cover < the cover target (30 days, owner 2026-12-28) | 4 weeks and ≥ 10 pieces sold | Under 10 sales, the pace is ±30% | 18-01-2027 early; 15-03-2027 | Medium |
| May stay unsold (slow-moving): three separate signals | (a) no recorded sale for the slow-moving days (90, owner 2026-12-28); (b) > 30% of the available pieces held that long; (c) > 182 days to clear at the current pace. Each is its own flag and its own label | 90 days since D0 | A shorter window cannot tell slow from not yet sold; before it, a category without a sale reads "No sale recorded since Silvix go-live" | 15-03-2027 | Medium |
| Suggested purchase quantity | Expected pieces over (lead time + cover target) − in stock − pieces on open orders | Category demand eligible, plus the owner's lead time and cover target | Builds on category demand | Phase 6 | Low–Medium, always a range |

### 5.2 Confidence

1. **Backtest:** at each of the last K week-ends (K = 4 at the minimum, up to 24), fit only on the earlier weeks and predict horizons 1…H.
2. **Error:** pooled WAPE = Σ |actual − estimate| ÷ Σ actual over all the periods assessed: aggregate forecast error across the complete forecast periods, weighted by actual sales volume (not a mean of per-period percentages).
3. **Baseline and selection (as built 2026-12-28):** the baseline is the average of the last 4 same weekdays (daily), the last 4 weeks (weekly) or the last 3 months. The origins are split in date order: the newest min(12, K ÷ 2) are **held out**, the older ones **choose**. **Horizon-matched (2026-12-28):** both sides use only *complete* past forecasts of the estimate's own horizon H (a forecast counts only when every one of its H periods has an actual), and the metric is the pooled WAPE over every period of those forecasts, Σ |actual − estimate| ÷ Σ actual: aggregate forecast error across the complete forecast periods, weighted by actual sales volume (a period counts in proportion to its actual; bills: to its bill count). Every step of each forecast is included, so a 4-week estimate is never chosen for its 1-week accuracy. The method is used only if that WAPE on the choosing forecasts is lower (a tie keeps the baseline); a forecast whose actual falls in the held-out period is left out of the choice (**purge**: horizons overlap, so origin i's forecasts of i … i+H−1 that reach the first held-out origin are dropped, for each horizon: H 1 for 7 days, 4 for 4 weeks, 3 for months; every outcome used to choose is known at the first held-out origin). The WAPE, range check and label shown are those of the held-out origins only. With fewer than 4 complete forecasts on either side no comparison is made: the baseline is shown, measured on every complete forecast, capped at Low, and the card says there are not enough complete past forecasts to establish whether another model does better.

   | Estimate | H, metric | Origins K | Comparison from | Eligible (choose / held out) at 26 weeks or 24 months | At most |
   |---|---|---|---|---|---|
   | Next 7 days | 1 week; pooled WAPE over the 7 daily values of each forecast | min(24, weeks − 4) | 12 weeks | 11 / 11 forecasts (77 / 77 days) | 12 / 12 |
   | Next 4 weeks | 4 weeks; pooled WAPE over all 4 weekly values | min(24, weeks − 8) | 22 weeks | 6 / 6 forecasts (24 / 24 weeks) | 9 / 9 (from 32 weeks) |
   | Next 1–3 months | 3 months; pooled WAPE over all 3 monthly values | min(24, months − 3) | 15 months | 9 / 8 forecasts (27 / 24 months) | 10 / 10 (from 27 months) |

   Held out: the newest min(12, K ÷ 2) origins, of which the last H − 1 lack a complete forecast; choosing: the older origins, of which the last H − 1 reach the held-out period and are purged. Each card shows these counts. **Ranges** are built per estimate and per step (week 1, 2, 3, 4 of the 4-week estimate; month 1, 2, 3; the 7-day total) from that step's backtest errors. A forecast whose later steps have no actual yet contributes errors only to the steps it has; it is left out of the choice and the held-out WAPE (complete forecasts only). Coverage checks each held-out value against the range from the same step's errors whose actuals precede its origin.
4. **Range:** estimate ± 1.28 × the backtest RMSE at that horizon (aiming at 80 %). With ≥ 20 backtest errors, the empirical 10th–90th percentiles are used instead. The range never goes below 0. **Coverage:** each held-out estimate is checked against the range built only from the same-horizon errors known at its origin (≥ 3); the card shows "x of y inside".
5. **Labels:**
   - **High**: ≥ 26 complete weeks, held-out WAPE ≤ 15%, and ≥ 70% of ≥ 10 held-out estimates inside their range.
   - **Medium**: held-out WAPE ≤ 30% and ≥ 50% of ≥ 4 held-out estimates inside their range.
   - **Low**: held-out WAPE ≤ 50% (and every baseline shown without a comparison).
   - **Withheld**: held-out WAPE above 50%, or no sales in the held-out periods.

   The label never exceeds the cap in §5.1.
6. **Days without sales (as built 2026-12-28, replacing the closed-day rule):** Silvix has no shop operating calendar, and no sale does not prove the shop was closed. A weekday's days without sales count as 0 in its average; its estimate is not forced to 0, and the card says "No sales recorded on n of the last 8 Tuesdays", never "closed".
7. **Not modelled:** festivals, wedding seasons and one-off large orders. The forecast banner says so.
8. **As built (Phase 4, 2026-12-28):**
   - **No hindsight.** Every backtest fit uses only the periods before its origin; the choice uses only the older origins and the reported accuracy only the newer ones (item 3). The range shown for the future uses all backtest errors of the method shown.
   - **Rolling origins:** 7 days: K = min(24, weeks − 4) ≥ 4, fitted on up to 8 earlier weeks; 4 weeks: K = min(24, weeks − 8), horizons 1–4 each; months: K = min(24, months − 3).
   - **Incomplete periods:** today, the current week and the current month are never used; the first horizon is the current week (month). The partial go-live week is not a complete week.
   - **Sparse categories:** under 30 pieces in 12 weeks a category is listed with "too few sales to estimate", no figure. Days of cover needs ≥ 10 pieces sold.
   - **Limitations:** the held-out window is short at first (4 origins), so labels move as weeks are added; ranges assume the next weeks behave like the backtest weeks; festivals and large one-off orders are not modelled; days the shop was really closed count as days without sales; stock tagged at go-live has no earlier history.
   - **Category ₹** is an *estimated value allocation*: the shop's 4-week estimate shared out by each category's 12-week share of item value, not a separate forecast per category.

### 5.3 Suggestions

**Superseded for V1 by §9** (owner approval 2026-12-29), which is what the code does. The table below is the original
proposal, kept for the rules deferred from V1.

Each suggestion is a fixed rule with minimum evidence, and its text is a template filled with calculated figures. A card shows:
- what we saw;
- why it matters;
- what you could do;
- the confidence;
- what it is based on (dates and records, with a link).

It is shown only to users who may see all of its evidence.

| Rule | Fires when (proposed) | Minimum evidence |
|---|---|---|
| Category growing / falling | change ≥ 20% | Comparison rule; ≥ 10 pieces in both periods |
| May run out | Days of cover < 30 days (owner 2026-12-28), confidence ≥ Medium | As §5.1 |
| Slow stock | Any of the three separate Phase 4 signals (owner 2026-12-28): no sale for 90 days; > 30% of a category's available pieces in stock 90 days or more (from the Inward Date, or D0 if earlier); over 182 days to clear at the recent pace | 90 days of records since D0; ≥ 20 pieces in stock (proposed) |
| Bought ahead of sold | purchased weight > sold weight by > 15%, 2 months running | Two complete months |
| Margin change | ≥ 3 points | Coverage ≥ 80% in both periods; comparison rule |
| Missing cost | any bill without cost | — |
| Discounts rising | share up ≥ 1 point | Comparison rule |
| Returning customers falling | share down ≥ 5 points | ≥ 50 buying customers per period; C2 Ready |
| Unusual day | beyond the weekday median ± 3 median absolute deviations | 8 complete weeks |
| Old dues | bills owed > 30 days | — |
| Rate move | base rate ± 5% in 30 days | 30 days of rates |

## 6. Architecture

**Backend: `app/modules/analytics/`**
- `sources.py`
- `series.py`
- `coverage.py`
- `trends.py`
- `forecast.py`
- `insights.py`
- `schemas.py`
- `router.py`

The router is registered with one line in `app/main.py`. The endpoints are read-only:
- `GET /api/analytics/trends?date_from&date_to[&basis=week|month|fy|custom][&refresh=true]` (Phase 1; a `basis` whose shape the period does not have is a 422): the coverage (D0, days, complete weeks, early),
  the comparison period and state, and the sales section (null without `sale:read`); Phase 2 adds `purchases`, `dealers_owed`,
  `stock`, `customers` and `silver_rate`, each null without its permission (§3.2); Phase 3 adds `profit` (null without
  `report:profit_loss`). Coverage is part of this response; a
  separate `/coverage` is added only if the Forecast tab needs it.
  **API extension (2026-12-29, intentional, additive):** `purchases.bought_vs_sold_unreconciled` (boolean, default
  `false`) is `true` only when P3 is withheld because its months do not add up to the report totals (§6.3); then
  `bought_vs_sold` is null and the tab says the chart is temporarily unavailable. It is the only field added; every other
  field, figure, filter and chart series is unchanged. It is computed in analytics only and changes no report or business
  calculation. The Silvix frontend is the endpoint's only consumer.
- `GET /api/analytics/forecast[?refresh=true]` (Phase 4, `sale:read`): as of yesterday; every estimate, or its waiting
  entry with the first date it can be shown; `stock` null without `inventory:read`. Cached 5 minutes, like Trends.
  Stock outlook per category: in stock (the Stock Report's rule), reserved for a Product Order, available (in stock −
  reserved), pieces sold from open stock in the last N = min(12, weeks) complete weeks (order delivery bills left out),
  needed for the cover target (pace per day × 30), days of cover (available ÷ pace per day, from 10 pieces sold), last
  sale, and the signals of §5.1.
- `/insights?date_from&date_to`

**Frontend: `features/analytics/`**
- `TrendsTab.tsx`, `ForecastTab.tsx`, `api.ts`.
- `analyticsRules.ts`: labels and formatting only, no money arithmetic; unit-tested.
- `components/charts/`: `LineChart` and `BarList` (Phase 1), plus `InsightCard`, `WaitingCard` later. The KPI card is local to `TrendsTab.tsx` until a second tab needs it.
- Phase 1 tests: `backend/tests/test_analytics_trends.py` (rules with worked examples; reconciliation with Sales Report,
  P&L and Customer Outstanding; bills, cancellation and coupon deltas; cache, permissions, period checks) and
  `frontend/tests/analyticsRules.test.ts`. Phase 2: `backend/tests/test_analytics_phase2.py` (rules; reconciliation with
  Purchase, Dealer Outstanding, Stock, Stock Ageing, Sales and Summary; K5 and R1 against the Silver Rate; the walk-in
  check; cost and section permissions); `TrendsSections.tsx` holds the Phase 2 sections. Phase 3:
  `backend/tests/test_analytics_profit.py` (field-by-field equality with P&L; known and unknown-cost bills; the display
  rule on complete, incomplete and 80 % coverage periods; comparison; permissions); the profit sections are in
  `TrendsSections.tsx`. Phase 4: `app/modules/analytics/forecast.py`, `backend/tests/test_analytics_forecast.py` (the §4
  dates; WAPE, ranges and labels; a worked 8-week backtest; Holt by hand and on a 26-week linear series; months and
  seasons; 30-day cover and 90-day slow-moving rules and settings; the 89/90-day boundary; reserved and order pieces;
  the assembly on synthetic 26-week and 2-week histories; series reconciled with the Sales Report and Business Trends;
  permissions), `ForecastTab.tsx`.

### 6.1 Reconciliation with the GST work

`sources.py` is the only file that calls Reports code, and it calls public functions only:
- `reports.service`: `sales_report`, `purchase_report`, `profit_loss`
- `reports.details`: `sale_bills` (its totals row only)
- `reports.outstanding`: `customer_outstanding`, `dealer_outstanding`
- `reports.stock`: `stock_report`
- `metal_rates.service`: `get_daily_rates`, `get_history`

`series.py` holds only the figures and breakdowns no report gives (§6.3); for bills and purchases it uses the Reports
filters `details.sale_filters` and `details.purchase_filters`, called, not copied. Neither file calls private helpers such as `_pl_months` or `_pl_categories`. On the integration branch, GST changes those helpers' signatures, while it keeps `ProfitLoss`'s field names and only adds fields with defaults (checked 2026-12-27 against `0271706`). When the GST work reaches `master`, analytics shows the new P&L with no duplicated calculation. The reconciliation tests (analytics = P&L) keep guarding that.

### 6.2 Performance and security

- **No migration**: the date columns used are already indexed.
- **Calculated on request.** Trends are cached in memory for 5 minutes, keyed by endpoint, period, permission set and business date; Refresh computes again. Forecasts are cached for 5 minutes in the same way (keyed by business date and stock permission). Since Phase 5 every analytics cache (`analytics/cache.py`) has **single-flight**: identical requests that arrive while a result is being computed wait for that one computation; a Refresh always starts a new one and replaces the kept result (an older computation never replaces a newer result); a failed computation is not kept. Customer Outstanding is kept for 5 minutes too, shared by Business Trends and the suggestions (the report is called with the same arguments, so its figures are unchanged).
- **Process-local.** The caches and the single-flight live in the memory of one API process. The shop runs one process (WhatsApp sending already requires it), so every user shares one computation. With several processes each would compute and keep its own; a restart empties them. Nothing is shared across processes.
- **No background job** unless Phase 6 measures a call over 1 s on a large synthetic database. A job would need approval; a pre-computed table would be a migration.
- **Measured 2026-12-29** (synthetic copies of a scratch database, 366 days, 18,244 and 54,115 bills; a loaded laptop, so
  medians): the Trends tab for 366 days takes about 10 s and 19 s, mostly in the reports it reads (Sales Report about
  13 s and 31 s, Customer Outstanding 3–9 s, Stock Report, P&L); the forecasts take about 1.5–1.8 s. A cached answer takes
  under 1 ms. The cache is per server process and does not stop two simultaneous cold requests from both computing; while
  one computes, the server's other requests can wait up to 2–4 s. Making the reports faster, or computing each cache key
  once at a time, is separate work for the owner to schedule; no report is changed for the dashboard. (Computing each
  key once at a time is done since Phase 5: single-flight, above.)
- **Phase 5, measured 2026-12-29** with the code (same synthetic copies; the laptop's CPU was at 34–99%): a cold
  suggestions request takes about 2.1 s at 18,244 bills and 5.6–6.6 s at 54,115 (mostly Customer Outstanding, Sales
  Bills totals, the stock outlook and the Sales report); another view of the kept result under 1 ms; three
  simultaneous cold requests run one computation; the Forecast tab's two requests compute the stock outlook once.
  Billing-like writes (a write transaction every 100 ms) waited at most 0.2 s and 0.7 s during a cold computation,
  against 0.03 s without it; none failed (SQLite gives up after 5 s). One Refresh run of 22 s with a 3.6 s write wait
  was seen with the CPU near 99%; three repeats took 6.3–6.6 s.
- **Reads only**: short transactions, no locks, nothing written.
- **Permissions:** existing ones only, as in §3.2. Cost and profit are never shown, or used in a suggestion, without their permission.
- **No external service.**

### 6.3 Source of truth for every figure (owner 2026-12-29)

**Rule.** Before a dashboard figure is added or changed, the existing application is searched for it. If a report or
service already calculates it, analytics calls that function and uses its output unchanged (same filters, exclusions and
rounding). Only a figure that exists nowhere gets a dashboard-specific definition, kept in `analytics/`, defined here,
tested (unit, boundary, reconciliation). Reports and business modules are never changed for the dashboard. A
report that cannot give a figure is never altered to give it: that is raised with the owner first.

| Figure (phase) | Source of truth | Kind |
|---|---|---|
| Net sales, bills, items, gross sales, discount, GST, collections, categories (1) | `sales_report` | Report output |
| Average bill: customer bills and their net sales (1) | `sale_bills(party_type=customer).totals` (`sources.customer_bills`) | Report output |
| To collect, overdue, ageing (1) | `customer_outstanding` | Report output |
| Purchases, gross value and weight, dealers (2) | `purchase_report` | Report output |
| Bought and sold gross weight by month, P3 (2) | `series.bought_by_month`, `series.sold_by_month`; shown only when the months add up exactly to `purchase_report(...).totals.gross_wt` and `sale_bills(...).totals.gross_wt` for the period; otherwise the chart's place says it is temporarily unavailable (`bought_vs_sold_unreconciled`) and the rest of the purchases section stays | Checked breakdown |
| Daily net sales and bills, forecasts (4) | `series.daily_sales`; used only when the days add up exactly to `sale_bills(...).totals` bills and net sales for the same dates; otherwise the Forecast tab shows "Forecasts are temporarily unavailable" (409, reason `not_reconciled`), with no automatic retry, and the other tabs are unaffected | Checked breakdown |
| Sell-through pieces sold, K3 (2) | `sale_bills(...).totals.items` (`sources.pieces_sold`) | Report output |
| Stock pieces, weight, cost, ageing, K1, K2 (2) | `stock_report` | Report output |
| Dealers owed, P4 (2) | `dealer_outstanding` | Report output |
| Profit, margin, cost coverage, by month and category (3) | `profit_loss` | Report output |
| D0 (first active bill date), complete weeks and months (1–4) | `series.records_start`, `coverage` | Dashboard-specific |
| Tagged and sold pieces by day, K6; pieces tagged by go-live (2) | `series.pieces_by_day`, `series.tagged_by` (the Summary's "Tagged in period" condition; tested to add up to it) | Dashboard-specific |
| Weight-priced stock weight by purity, K5 (2) | `series.stock_weight_by_purity` (Piece Rate pieces left out by design) | Dashboard-specific |
| Customers buying, first in Silvix, returning, top 10 (2) | `series.customer_totals` | Dashboard-specific |
| First silver rate date (2) | `series.first_rate_date` | Dashboard-specific |
| Category demand pieces and value, 12 weeks (4) | `series.category_sold` (by category id; see note) | Dashboard-specific |
| Pieces sold from open stock, order deliveries left out (4) | `series.category_sold(from_stock=True)` | Dashboard-specific |
| Stock outlook: in stock, reserved, available, held since go-live (4) | `series.category_stock` (in-stock pieces tested equal to the Stock Report's per category) | Dashboard-specific |
| Last recorded sale per category (4) | `series.category_last_sale` | Dashboard-specific |
| Forecasts, ranges, confidence, signals (4) | `forecast.py` | Dashboard-specific |

Note on category demand: the Sales Report's `by_category` groups by category id and the name saved on each bill line, and
adds a Repair Services row; Phase 4 groups by category id only. The two differ when a category was renamed after it was
sold, and in the order of categories with equal pieces, so Phase 4 keeps its own grouping (the totals are reconciled in
`test_analytics_forecast.py`).

**Checked breakdown.** No report gives a figure by month or by day for a whole period (the Sales Report's day view is
limited to 366 days and computes much the dashboard does not use). Such a breakdown is computed in `series.py` with the
report's own filter, and `sources.py` shows it only when it adds up exactly (Decimal, no tolerance) to the report's own total
for the same dates; otherwise it is withheld and a warning is logged (fail-closed). One report call replaces one per month
(P3) or per 366 days (forecasts): on a synthetic 18,000-bill year the per-month report calls took 16 s against 1.4 s
(§6.2).

The parity tests in `backend/tests/test_analytics_sources.py` compare each figure with the query it replaced
(2026-12-29), the whole Trends and Forecast responses either way, and the fail-closed cases.

## 7. Phases

Each phase is a vertical slice with its own pull request. Tests are run by risk while working, with the full regression before each pull request. Manual checks use a scratch database only. No phase adds a migration, a dependency or a permission.

| Phase | Scope | Accepted when |
|---|---|---|
| 0 | This document; DECISION_LOG and PROJECT_STATUS entries | Owner approves the documents |
| 1 | Foundation (`sources`, `coverage`, `series`), S1–S8, M1–M3, the Business Trends tab (toolbar, coverage, headline, KPI cards, sales chart, categories), chart components, cache | Every figure equals Reports to the paisa, including cancelled, edited, repair, dealer and coupon bills; "No comparison yet" before D0; Summary, Orders and Savings Scheme unchanged |
| 2 | P1–P4, K1–K3, K5–K6, C1–C3, R1; opening-stock age and walk-in checks | Totals equal Purchase, Stock, Stock Ageing, Customer and Dealer Outstanding reports; cost only with `sale:view_cost` |
| 3 | G1–G7 through `profit_loss()`; profit display rule | Identical to P&L for complete and incomplete periods; incomplete profit never shown as shop profit |
| 4 | `forecast.py`, eligibility, the Forecast tab, the K4 stock outlook | With today's data, every card waits with the right date; synthetic 26-week series match hand calculations |
| 5 | `insights.py`, `InsightCard`, Going well / Needs attention, suggestions | Each rule fires and stays silent on fixtures; no suggestion without its evidence |
| 6 | Purchase-quantity ranges, S9–S11, C4, performance on a 50,000-bill synthetic database, final docs | Each call < 1 s at that size |

## 8. Open decisions (recommendation in brackets)

1. **Release path:** CLAUDE.md §4 sends releases to `master` from the integration branch only. [Phase PRs into `feature/data-analysis`. A release PR `feature/data-analysis` → `master` at milestones, approved by the owner as with PR #81, followed by a `master` → integration sync.]
2. **Thresholds:**
   - slow-moving: **decided** (owner 2026-12-28): 90 days without a recorded sale, configurable (`ANALYTICS_SLOW_MOVING_DAYS`);
   - cover target: **decided** (owner 2026-12-28): 30 days, configurable (`ANALYTICS_COVER_TARGET_DAYS`);
   - purchase lead time [ask the dealers];
   - margin hidden below cost coverage of [80%];
   - "about the same" band [±5%].
3. **Product level** for best and slow sellers. [Subcategory, with category totals.]
4. **Average bill** on customer bills only. [Yes.]
5. **Trends cache delay** of 5 minutes, with Refresh. [Yes.]

## 9. Suggestions: Going well / Needs attention (Phase 5, owner approval 2026-12-29)

`GET /api/analytics/insights[?refresh=true]` (`sale:read`), shown as the Suggestions panel of the Forecast &
Suggestions tab. Code: `analytics/insights.py` (rules, the shared result, the per-user filter), `variation.py` (the
check formulas), `cache.py`; screen: `InsightsPanel.tsx`, wording in `analyticsRules.ts`. Plain rules on the shop's
own records: no LLM, no AI service. **Boundary:** no business module, report, workflow, permission, setting,
migration or dependency is changed; reports are only called and their outputs read (§6.3).

### 9.1 Scope

| Column | V1 cards |
|---|---|
| Going well | GW1 category selling more · GW2 shop sales up · GW4 margin up |
| Needs attention | NA1 category selling less (and no sales in the latest window) · NA13 shop sales down · NA6 discounts a bigger share · NA7 margin down · NA8 bought more than sold · NA2a may run low · NA2b none left to sell · NA3 ageing stock · NA4 no recent sale · NA5 slow to clear · NA9 overdue customer dues · NA10 bills without a recorded cost · NA11 regular customers with no recent activity |

Deferred: GW3, GW5, NA12 and stale-while-revalidate.

### 9.2 Shared rules

- D0 = the first active bill date (`series.records_start`). Business date IST (`business_today`).
- **Comparison cards**: the last 4 complete Monday–Sunday weeks against the 4 before (`coverage.insight_windows`), both
  wholly after D0 (≥ 8 complete weeks), the minimums in each window and the clear-change check (§9.3).
- **NA8**: the last 2 complete calendar months, both wholly after D0.
- Every line is marked Fact or Estimate. Panel note: "A missing card does not mean nothing changed: only clear changes
  are shown. Business Trends has every figure."

### 9.3 Clear-change check (2.5×, fail-closed)

Each bill is one unit. Totals: |ln(V₁/V₀)| ≥ 2.5·√(Σv₀²/V₀² + Σv₁²/V₁²). Ratios: |s₁ − s₀| ≥ 2.5·√(Var₀ + Var₁) with
s = Σn/Σd and Var = Σ(n − s·d)²/(Σd)². A total or denominator of 0 gives no comparison.

| Cards | Per-bill value | Must add up exactly (Decimal, no tolerance) to |
|---|---|---|
| GW1, NA1 | the category's active line value on the bill | Sales report `by_category` value and pieces |
| GW2, NA13 | the bill's taxable value | `revenue.taxable` and `revenue.bills` |
| NA6 | discount (line + bill) and subtotal | `revenue.discount`, `revenue.subtotal` |
| GW4, NA7 | taxable − purchase value, and taxable, on P&L's known-cost bills (without P&L's `incomplete` ids) | `known_net_sales`, `known_cost`, `known_bills` |

If a sum differs, that insight is withheld, a warning is logged and the panel says some suggestions could not be
checked (P1); the others still show.

**Category names (option A, owner 2026-12-29).** Category names are not unique (no unique index, no check on
create or rename), and the Sales report (grouped by category id and the name saved on the line) and the stock
outlook (by category id) give one row per category, so two rows can share a name; the report's rows carry no id.
Cards are keyed by name, so a name on more than one row of either window's Sales report or of the stock outlook
gets **no category or stock card** (two categories are never combined), with a logged warning and the P1 notice for
those who may see such cards. A renamed category is shown as the report shows it: old bills keep the old name, so
the old and new names are separate rows (the old one can read "No sales recorded … in the last four complete
weeks").

### 9.4 Card rules

| Card | Fires when (in each window or month) |
|---|---|
| GW1 / NA1 | category value change ≥ +20% / ≤ −20%; ≥ 10 pieces; check passes. The Repair Services row is left out (P3); repair revenue stays in shop sales |
| NA1, no sales | ≥ 10 pieces in the earlier window and no row in the latest; the latest per-bill rows must have none (else withheld). Fact: "No sales recorded for this category in the last four complete weeks." with the earlier ₹ and pieces; no percentage, no check |
| NA1, none available | added to an NA1 card when the stock outlook shows 0 available (`inventory:read`) |
| GW2 / NA13 | net sales change ≥ ±10%; ≥ 20 bills; check passes. Parts: B = money((N₁ − N₀)(A₀ + A₁)/2) from customer bills, A = ΔC − B from the average bill, D = ΔNet − ΔC from dealer bills (A = Trends' `money(C/N)`); B + A + D = ΔNet exactly; the largest is the greatest absolute value with its sign, ties B, A, D; without customer bills in a window only ΔC and D |
| NA6 | discount share (Trends' `discount ÷ subtotal`) up ≥ 1 point; ≥ 20 bills; check passes |
| GW4 / NA7 | P&L margin change ≥ ±3 points; coverage (`known_net_sales ÷ net_sales`) ≥ 80% and ≥ 20 known-cost bills in both windows; check passes |
| NA8 | in each of the 2 months on its own: Sales Bills `totals.bills` ≥ 20 **and** `totals.items` ≥ 20 (owner 2026-12-29: an activity threshold, not a stock quantity), sold weight > 0, and (bought − returned − sold) ÷ sold > 15%. Bought: Purchase report `totals.gross_wt`; returned: its returns section `gross_wt` (return date); sold: Sales Bills `gross_wt`. Repair bills count in `bills` but add no items or weight, so 19 repair bills + 1 sale bill of 3 pieces do not qualify. Needs `purchase:read` and `purchase_return:read` (the Purchase report shows returns only with the latter). Wording: "Purchases are counted by their transaction date and returns by their return date. A returned tagged piece counts at its current weight. The figure is the net weight bought after returns in that month; it does not correct the month of the original purchase." |
| NA2a (Estimate) | stock outlook `may_run_out`, available > 0, outlook Ready (12 complete weeks) |
| NA2b | available 0 and pace "ok" |
| NA3 / NA4 / NA5 | `slow_share_high` / `no_recent_sale` with available > 0 / `slow_to_clear` (Estimate); from D0 + 90 days |
| NA9 | Customer Outstanding ageing 31–60, 61–90 and over 90 days overdue: total > 0 (a bill without a due date never counts) |
| NA10 | P&L `incomplete_bills` ≥ 1 over [max(D0, yesterday − 27), yesterday] |
| NA11 | regular customers (active bills on ≥ 2 dates; active, not deleted; not the walk-in record, `cov.is_shared_record`) with no active bill, non-cancelled Product Order (order date) or active savings payment (payment date) in the last 120 days, after 180 days of records. Last purchase from `customers.financials` (must equal the pre-filter, else withheld). "No active bill or other recorded activity in the last 120 days." Names (at most 20, oldest activity first) only with `customer:read`; never mobile numbers or addresses |

### 9.5 Calculation mapping

Existing figures are read from the report that defines them, unchanged: net sales and bills (`sales_report.revenue`),
categories (`by_category`), customer bills and their net sales (`sources.customer_bills`, Sales Bills), discount share,
margin and coverage (`profit_loss`), sold weight, bills and pieces (`sources.sale_totals`), bought and returned weight
(`purchase_report(with_returns=True)`), overdue dues (`customer_outstanding.ageing`), bills without a cost
(`profit_loss.incomplete_*`), the stock signals (the Forecast tab's `CoverRow`, from its cache), last purchase
(`customers.financials`). New arithmetic (analytics only, tested): the per-bill rows (each reconciled), B, A and D, the
NA8 percentage, NA11's "regular" and "other recorded activity", the NA9 bucket sum.

### 9.6 Permissions (server-enforced on every response)

The result is computed once per business date with full access and kept internally (`insights._Shared`); it is never
returned. Each request reads the user's current permissions and `for_user` builds a new response with only what they
allow; card lists (and so the counts), "Coming later" and the P1 warning are worked out after that filtering.

| Without | Never returned |
|---|---|
| `customer:read` | NA11 names, codes, last-purchase and last-activity dates (the count only) |
| `report:profit_loss` | GW4, NA7, NA10 and their figures and "Coming later" entries |
| `inventory:read` | NA2a–NA5 and NA1's "none available" line |
| `purchase:read`, or `purchase_return:read` (NA8 needs both; owner 2026-12-29) | NA8: no card, bought, returned, net or sold weight, or "Coming later" entry |
| `sale:read` | anything (403) |

A permission change applies at the next request; cache expiry and Refresh replace only the internal result. Tests:
all 32 combinations of the five optional permissions on the filter, and over the real endpoint the shared result
served to users with different permissions, Refresh by one of them, a permission change and an expired entry.

### 9.7 Display

One card per subject per column (a category's NA1 and stock lines share its card; the shop's sales, discount and margin
lines share one), in the fixed order GW1, GW2, GW4, NA1, NA13, NA6, NA7, NA8, NA2a, NA2b, NA3, NA4, NA5, NA9, NA10,
NA11; 3 per column with "Show more"; "Hide for 4 weeks" kept in this browser. The panel loads on its own. Refresh with
`inventory:read` recalculates the suggestions (and so the stock outlook) and the forecast then reads that result. The
Business Trends tab shows the counts only when the suggestions are already loaded, otherwise a link (P2).

### 9.8 Availability (illustrative D0 15-12-2026)

Now: NA9 · D0 + 1 day: NA10 · 18-01-2027: NA2b · 15-02-2027: GW1, GW2, GW4, NA1, NA6, NA7, NA13 · 01-03-2027: NA8 ·
15-03-2027: NA2a, NA3, NA4, NA5 · 13-06-2027: NA11. Constants are in `coverage.py` (no new settings).
