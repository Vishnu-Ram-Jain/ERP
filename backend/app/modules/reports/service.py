"""Reports (owner 2026-12-18, Reporting Phase 1). Read-only aggregates; nothing here writes.

Every report reuses the calculations of the screens it summarises (the dashboard's sales,
payments-by-mode and purchase figures, the dealer ledger's posting dates and signs) so a figure
is the same wherever it is shown. Revenue is counted by **bill date** (active bills, their current
figures after any edit; a cancelled bill counts nothing); collections are money by the **date it
moved**, which is a different question. Profit & Loss is a management report, not a statutory
statement (see ``profit_loss``)."""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.common.dates import business_today
from app.common.money import money
from app.modules.dashboard import service as dash
from app.modules.dealers import ledger
from app.modules.dealers.history import posting_date
from app.modules.dealers.models import Dealer
from app.modules.expenses.models import ACTIVE as EXP_ACTIVE
from app.modules.expenses.models import Expense, ExpenseCategory, ExpensePayment, ExpenseSubcategory
from app.modules.purchase_returns.models import ACTIVE as RET_ACTIVE
from app.modules.purchase_returns.models import PurchaseReturn
from app.modules.purchases.models import STATUS_POSTED, Purchase
from app.modules.reports.schemas import (
    DealerLedgerReport, DealerLedgerRow, DealerPurchaseRow, DealerReturnRow, EmployeeRow, ExpenseCategoryTotal,
    ExpenseGroupRow, ExpenseModeRow, ExpenseMonthRow, ExpenseReport, IncompleteBill, IncompleteItem, Period,
    ProfitLoss, PurchaseReport, ReturnsSection, RevenueRow, RevenueTotals, SalesReport,
)
from app.modules.sales.models import ACTIVE as SALE_ACTIVE
from app.modules.sales.models import OS_RESTOCKED, OldSilverItem, Sale, SaleItem
from app.modules.sales.service import MONEY_MODES

_ZERO = Decimal("0")
_WT_Q = Decimal("0.001")
COST_UNKNOWN = "Cost unknown"
REACQUIRED = "Reacquired own product: cost carried from its first purchase (ERP-DEV-077)"


def _w3(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


def period(date_from: dt.date, date_to: dt.date) -> Period:
    dash.check_period(date_from, date_to, business_today())
    return Period(date_from=date_from, date_to=date_to)


def _bills(p: Period):
    return and_(Sale.is_deleted.is_(False), Sale.status == SALE_ACTIVE,
                Sale.bill_date >= p.date_from, Sale.bill_date <= p.date_to)


# ================================================================= Sales report
async def sales_report(session: AsyncSession, date_from: dt.date, date_to: dt.date, group: str = "day") -> SalesReport:
    p = period(date_from, date_to)
    where = _bills(p)
    gst = Sale.cgst + Sale.sgst + Sale.igst
    applied = Sale.bill_total - Sale.net_payable
    s = func.sum
    t = (await session.execute(select(
        func.count(Sale.id), s(Sale.subtotal), s(Sale.line_discount + Sale.bill_discount), s(Sale.taxable_value),
        s(Sale.cgst), s(Sale.sgst), s(Sale.igst), s(Sale.bill_total), s(applied), s(Sale.net_payable)).where(where))).one()
    revenue = RevenueTotals(
        bills=int(t[0]), subtotal=money(t[1]), discount=money(t[2]), taxable=money(t[3]), cgst=money(t[4]),
        sgst=money(t[5]), igst=money(t[6]), gst=money((t[4] or 0) + (t[5] or 0) + (t[6] or 0)),
        bill_total=money(t[7]), exchange_applied=money(t[8]), net_payable=money(t[9]))
    daily = (await session.execute(
        select(Sale.bill_date, func.count(Sale.id), s(Sale.taxable_value), s(gst), s(Sale.bill_total), s(applied),
               s(Sale.net_payable)).where(where).group_by(Sale.bill_date).order_by(Sale.bill_date))).all()
    rows: dict[str, list] = {}
    for d, n, tx, g, bt, ap, npay in daily:           # months are rolled up here (any database)
        key = d.strftime("%Y-%m") if group == "month" else d.isoformat()
        acc = rows.setdefault(key, [0, _ZERO, _ZERO, _ZERO, _ZERO, _ZERO])
        for i, v in enumerate((n, tx, g, bt, ap, npay)):
            acc[i] += v or 0
    by_period = [RevenueRow(period=k, bills=int(a[0]), taxable=money(a[1]), gst=money(a[2]), bill_total=money(a[3]),
                            exchange_applied=money(a[4]), net_payable=money(a[5])) for k, a in rows.items()]
    emp = (await session.execute(
        select(Sale.employee_name, func.count(Sale.id), s(Sale.taxable_value), s(Sale.bill_total))
        .where(where).group_by(Sale.employee_name).order_by(s(Sale.taxable_value).desc()))).all()
    summary = await dash._sales(session, p.date_from, p.date_to)
    modes = await dash._payments_by_mode(session, p.date_from, p.date_to, True, False)
    return SalesReport(
        period=p, revenue=revenue, by_period=by_period, by_category=summary.by_product,
        by_employee=[EmployeeRow(employee=e or "Not recorded", bills=int(n), taxable=money(tx), bill_total=money(bt))
                     for e, n, tx, bt in emp],
        collections=modes.sales, collections_total=modes.sales_total, summary=summary)


# ================================================================= Purchase report
async def purchase_report(session: AsyncSession, date_from: dt.date, date_to: dt.date, *,
                          dealer_id: int | None = None, with_returns: bool) -> PurchaseReport:
    p = period(date_from, date_to)
    summary = await dash._purchases(session, p.date_from, p.date_to)
    where = [Purchase.is_deleted.is_(False), Purchase.status == STATUS_POSTED,
             Purchase.transaction_date >= p.date_from, Purchase.transaction_date <= p.date_to]
    if dealer_id:
        where.append(Purchase.dealer_id == dealer_id)
    v2 = Purchase.calc_version == 2
    s = func.sum
    rows = (await session.execute(
        select(Purchase.dealer_id, Dealer.name, func.count(Purchase.id), s(Purchase.gross_wt), s(Purchase.net_wt),
               s(Purchase.pure_wt), s(case((v2, Purchase.gross_value), else_=0)), s(Purchase.mc_amt),
               s(Purchase.tax_amount), s(Purchase.pay_amount),
               s(case((Purchase.calc_version.is_(None), 1), else_=0)))
        .select_from(Purchase).outerjoin(Dealer, Purchase.dealer_id == Dealer.id).where(*where)
        .group_by(Purchase.dealer_id, Dealer.name).order_by(Dealer.name))).all()
    by_dealer = [DealerPurchaseRow(
        dealer_id=d, dealer=name or "No dealer", purchases=int(n), gross_wt=_w3(gw), net_wt=_w3(nw), pure_wt=_w3(pw),
        gross_value=money(gv), mc=money(mc), tax=money(tx), net_payable=money(npay), earlier_calculation=int(old))
        for d, name, n, gw, nw, pw, gv, mc, tx, npay, old in rows]
    returns = await _returns(session, p, dealer_id) if with_returns else None
    return PurchaseReport(period=p, totals=summary.totals, by_business_model=summary.by_business_model,
                          by_dealer=by_dealer, daily=summary.daily, returns=returns)


async def _returns(session: AsyncSession, p: Period, dealer_id: int | None) -> ReturnsSection:
    R = PurchaseReturn
    where = [R.is_deleted.is_(False), R.status == RET_ACTIVE, R.return_date >= p.date_from, R.return_date <= p.date_to]
    if dealer_id:
        where.append(R.dealer_id == dealer_id)
    s = func.sum
    rows = (await session.execute(
        select(R.dealer_id, Dealer.name, func.count(R.id), s(R.total_pcs), s(R.gross_wt), s(R.pure_wt),
               s(R.purchase_value), s(R.settle_amount), s(R.settle_metal))
        .join(Dealer, R.dealer_id == Dealer.id).where(*where).group_by(R.dealer_id, Dealer.name)
        .order_by(Dealer.name))).all()
    items = [DealerReturnRow(dealer_id=d, dealer=name, notes=int(n), pcs=int(pcs or 0), gross_wt=_w3(gw),
                             pure_wt=_w3(pw), purchase_value=money(pv), value_returned=money(sv),
                             metal_returned=_w3(sm))
             for d, name, n, pcs, gw, pw, pv, sv, sm in rows]
    total = DealerReturnRow(
        dealer_id=0, dealer="Total", notes=sum(r.notes for r in items), pcs=sum(r.pcs for r in items),
        gross_wt=_w3(sum((r.gross_wt for r in items), _ZERO)), pure_wt=_w3(sum((r.pure_wt for r in items), _ZERO)),
        purchase_value=money(sum((r.purchase_value for r in items), _ZERO)),
        value_returned=money(sum((r.value_returned for r in items), _ZERO)),
        metal_returned=_w3(sum((r.metal_returned for r in items), _ZERO)))
    return ReturnsSection(totals=total, by_dealer=items)


# ================================================================= Dealer ledger
async def dealer_ledger_report(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> DealerLedgerReport:
    """Every dealer's statement for the period, from the same ledger, signs and posting dates as
    Dealer Details -> Transactions: brought forward = opening + entries posted before From Date;
    closing = brought forward + the period's entries. One pass over the ledger (no per-dealer query)."""
    p = period(date_from, date_to)
    dealers = list((await session.execute(select(Dealer).where(Dealer.is_deleted.is_(False))
                                           .order_by(Dealer.name))).scalars())
    E = ledger.DealerLedgerEntry
    acc: dict[int, dict] = {}
    for d in dealers:
        ov, om = ledger.opening_of(d)
        acc[d.id] = {"bf_v": money(ov), "bf_m": _w3(om), "dr_v": _ZERO, "cr_v": _ZERO, "dr_m": _ZERO, "cr_m": _ZERO,
                     "n": 0}
    for did, v, m, created in (await session.execute(
            select(E.dealer_id, E.value, E.metal, E.created_at).order_by(E.id))).all():
        a = acc.get(did)
        if a is None:
            continue
        day = posting_date(created)
        if day > p.date_to:
            continue
        v, m = money(v), _w3(m)
        if day < p.date_from:
            a["bf_v"], a["bf_m"] = money(a["bf_v"] + v), _w3(a["bf_m"] + m)
            continue
        a["n"] += 1
        if v < 0:
            a["dr_v"] -= v
        else:
            a["cr_v"] += v
        if m < 0:
            a["dr_m"] -= m
        else:
            a["cr_m"] += m

    def row(did: int, name: str, code: str, a: dict) -> DealerLedgerRow:
        cv = money(a["bf_v"] - a["dr_v"] + a["cr_v"])
        cm = _w3(a["bf_m"] - a["dr_m"] + a["cr_m"])
        return DealerLedgerRow(
            dealer_id=did, dealer=name, code=code, brought_forward_value=money(a["bf_v"]),
            brought_forward_metal=_w3(a["bf_m"]), debit_value=money(a["dr_v"]), credit_value=money(a["cr_v"]),
            debit_metal=_w3(a["dr_m"]), credit_metal=_w3(a["cr_m"]), closing_value=cv, closing_metal=cm,
            entries=a["n"])

    items = [row(d.id, d.name, d.unique_id or "", acc[d.id]) for d in dealers
             if acc[d.id]["n"] or acc[d.id]["bf_v"] or acc[d.id]["bf_m"]]
    tot = {k: sum((Decimal(getattr(r, f)) for r in items), _ZERO) for k, f in (
        ("bf_v", "brought_forward_value"), ("bf_m", "brought_forward_metal"), ("dr_v", "debit_value"),
        ("cr_v", "credit_value"), ("dr_m", "debit_metal"), ("cr_m", "credit_metal"))}
    tot["n"] = sum(r.entries for r in items)
    return DealerLedgerReport(period=p, items=items, totals=row(0, "Total", "", tot))


# ================================================================= Expense report
def _expense_where(p: Period, category_id: int | None, subcategory_id: int | None) -> list:
    where = [Expense.status == EXP_ACTIVE, Expense.expense_date >= p.date_from, Expense.expense_date <= p.date_to]
    if category_id:
        where.append(Expense.category_id == category_id)
    if subcategory_id:
        where.append(Expense.subcategory_id == subcategory_id)
    return where


async def expense_report(session: AsyncSession, date_from: dt.date, date_to: dt.date, *,
                         category_id: int | None = None, subcategory_id: int | None = None) -> ExpenseReport:
    p = period(date_from, date_to)
    where = _expense_where(p, category_id, subcategory_id)
    s = func.sum
    n, amount = (await session.execute(select(func.count(Expense.id), s(Expense.amount)).where(*where))).one()
    groups = (await session.execute(
        select(Expense.category_id, ExpenseCategory.name, Expense.subcategory_id, ExpenseSubcategory.name,
               func.count(Expense.id), s(Expense.amount))
        .join(ExpenseCategory, Expense.category_id == ExpenseCategory.id)
        .outerjoin(ExpenseSubcategory, Expense.subcategory_id == ExpenseSubcategory.id).where(*where)
        .group_by(Expense.category_id, ExpenseCategory.name, Expense.subcategory_id, ExpenseSubcategory.name)
        .order_by(ExpenseCategory.name, ExpenseSubcategory.name))).all()
    by_category: list[ExpenseGroupRow] = []
    cats: dict[int, ExpenseGroupRow] = {}
    for cid, cname, sid, sname, cnt, amt in groups:
        if cid not in cats:
            cats[cid] = ExpenseGroupRow(category_id=cid, category=cname, subcategory_id=None, subcategory="",
                                        count=0, amount=_ZERO)
            by_category.append(cats[cid])
        cats[cid].count += int(cnt)
        cats[cid].amount = money(cats[cid].amount + money(amt))
        by_category.append(ExpenseGroupRow(category_id=cid, category=cname, subcategory_id=sid,
                                           subcategory=sname or "(no subcategory)", count=int(cnt), amount=money(amt)))
    daily = (await session.execute(select(Expense.expense_date, func.count(Expense.id), s(Expense.amount))
                                   .where(*where).group_by(Expense.expense_date)
                                   .order_by(Expense.expense_date))).all()
    months: dict[str, list] = {}
    for d, cnt, amt in daily:
        a = months.setdefault(d.strftime("%Y-%m"), [0, _ZERO])
        a[0] += int(cnt)
        a[1] += amt or 0
    mode_rows = dict((await session.execute(
        select(ExpensePayment.mode, s(ExpensePayment.amount))
        .join(Expense, and_(ExpensePayment.expense_id == Expense.id, ExpensePayment.version == Expense.version))
        .where(*where).group_by(ExpensePayment.mode))).all())
    order = [*MONEY_MODES, *sorted(set(mode_rows) - set(MONEY_MODES))]
    return ExpenseReport(
        period=p, count=int(n), amount=money(amount), by_category=by_category,
        by_month=[ExpenseMonthRow(month=k, count=a[0], amount=money(a[1])) for k, a in months.items()],
        by_mode=[ExpenseModeRow(mode=m, amount=money(mode_rows[m])) for m in order if m in mode_rows])


# ================================================================= Profit & Loss
NOTES = [
    "Management report, not a statutory accounting statement.",
    "Revenue is by bill date: active bills with their current figures after any edit; cancelled bills count "
    "nothing. A later edit or cancellation of an earlier bill changes that earlier period.",
    "Net sales exclude GST (collected for the government). Gross profit = net sales - the recorded acquisition "
    "cost (Purchase Value) of the items sold.",
    "Exchange (old silver and our own products taken back) reduces what the customer pays, not the sales; the "
    "silver received is stock under the approved stock rules, not income or expense.",
    "Purchases, Dealer Transactions (dealer settlements), Purchase Returns and customer refunds are not operating "
    "expenses and are not in this report.",
    "Not in scope: a money value for melting loss (kept in grams), stock valuation adjustments, opening / closing "
    "stock, depreciation and statutory accounts.",
]


async def profit_loss(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> ProfitLoss:
    p = period(date_from, date_to)
    where = _bills(p)
    s = func.sum
    n, net, gst = (await session.execute(select(func.count(Sale.id), s(Sale.taxable_value),
                                                s(Sale.cgst + Sale.sgst + Sale.igst)).where(where))).one()

    # Items whose cost is unknown (no Purchase Value, or 0) or unreliable (a reacquired own
    # product: its cost is still the one from its first purchase, ERP-DEV-077).
    Back = aliased(OldSilverItem)
    BackSale = aliased(Sale)
    reacquired = exists(select(Back.id).join(BackSale, Back.sale_id == BackSale.id).where(
        Back.own_product.is_(True), Back.status == OS_RESTOCKED, Back.product_id == SaleItem.product_id,
        BackSale.status == SALE_ACTIVE, Back.sale_id < SaleItem.sale_id))
    unknown = or_(SaleItem.purchase_value.is_(None), SaleItem.purchase_value <= 0)
    flagged = (await session.execute(
        select(Sale.id, Sale.bill_no, Sale.bill_date, SaleItem.tag_number, SaleItem.item_name, SaleItem.line_value,
               unknown.label("unknown"))
        .join(Sale, SaleItem.sale_id == Sale.id)
        .where(where, SaleItem.is_active.is_(True), or_(unknown, reacquired))
        .order_by(Sale.bill_date, Sale.id, SaleItem.line_no))).all()
    items = [IncompleteItem(sale_id=sid, bill_no=no, bill_date=d, tag_number=tag, item_name=name or "",
                            line_value=money(lv), reason=COST_UNKNOWN if unk else REACQUIRED)
             for sid, no, d, tag, name, lv, unk in flagged]
    bad_ids = sorted({i.sale_id for i in items})
    per_bill: dict[int, int] = {}
    for i in items:
        per_bill[i.sale_id] = per_bill.get(i.sale_id, 0) + 1
    bad_bills = [] if not bad_ids else (await session.execute(
        select(Sale.id, Sale.bill_no, Sale.bill_date, Sale.party_name, Sale.taxable_value)
        .where(Sale.id.in_(bad_ids)).order_by(Sale.bill_date, Sale.id))).all()
    incomplete = [IncompleteBill(sale_id=i, bill_no=no, bill_date=d, party_name=pn, taxable=money(tx),
                                 items=per_bill[i]) for i, no, d, pn, tx in bad_bills]
    known = [where, Sale.id.not_in(bad_ids)] if bad_ids else [where]
    kn, kns, kc = (await session.execute(select(func.count(Sale.id), s(Sale.taxable_value), s(Sale.purchase_value))
                                         .where(*known))).one()
    known_sales, known_cost = money(kns), money(kc)
    gross = money(known_sales - known_cost)
    margin = (gross * 100 / known_sales).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if known_sales else None

    exp = (await session.execute(
        select(ExpenseCategory.name, s(Expense.amount)).join(ExpenseCategory, Expense.category_id == ExpenseCategory.id)
        .where(*_expense_where(p, None, None)).group_by(ExpenseCategory.name).order_by(ExpenseCategory.name))).all()
    by_cat = [ExpenseCategoryTotal(category=c, amount=money(a)) for c, a in exp]
    expenses = money(sum((r.amount for r in by_cat), _ZERO))

    tb_n, tb_v = (await session.execute(
        select(func.count(OldSilverItem.id), s(OldSilverItem.value)).join(Sale, OldSilverItem.sale_id == Sale.id)
        .where(where, OldSilverItem.own_product.is_(True), OldSilverItem.status == OS_RESTOCKED))).one()

    complete = not incomplete
    warning = "" if complete else (
        f"Incomplete profit: {len(incomplete)} bill(s) with {len(items)} item(s) have an unknown or unreliable "
        f"acquisition cost ({money(sum((b.taxable for b in incomplete), _ZERO)):,.2f} of net sales). They are left "
        "out of the gross and net profit, which cover the other bills only; their cost is never taken as 0.")
    return ProfitLoss(
        period=p, bills=int(n), net_sales=money(net), gst=money(gst), known_bills=int(kn), known_net_sales=known_sales,
        known_cost=known_cost, gross_profit=gross, gross_margin_pct=margin, incomplete_bills=len(incomplete),
        incomplete_net_sales=money(sum((b.taxable for b in incomplete), _ZERO)), incomplete=incomplete,
        incomplete_items=items, expenses=expenses, expenses_by_category=by_cat, net_profit=money(gross - expenses),
        is_complete=complete, warning=warning, own_product_takebacks=int(tb_n),
        own_product_takeback_value=money(tb_v), notes=NOTES)

