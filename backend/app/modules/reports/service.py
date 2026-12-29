"""Reports (owner 2026-12-18, Reporting Phase 1). Read-only aggregates; nothing here writes.

Every report reuses the calculations of the screens it summarises (the dashboard's sales,
payments-by-mode and purchase figures, the dealer ledger's posting dates and signs) so a figure
is the same wherever it is shown. Revenue is counted by **bill date** (active bills, their current
figures after any edit; a cancelled bill counts nothing); collections are money by the **date it
moved**, which is a different question. Profit & Loss is a management report, not a statutory
statement (see ``profit_loss``)."""
import datetime as dt
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, case, exists, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.common.dates import business_today
from app.common.money import money
from app.modules.branches import service as branches
from app.modules.dashboard import service as dash
from app.modules.dealers import ledger
from app.modules.dealers.history import posting_date
from app.modules.dealers.models import Dealer
from app.modules.expenses.models import ACTIVE as EXP_ACTIVE
from app.modules.expenses.models import Expense, ExpenseCategory, ExpensePayment, ExpenseSubcategory
from app.modules.purchase_returns.models import ACTIVE as RET_ACTIVE
from app.modules.purchase_returns.models import PurchaseReturn
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem
from app.modules.product_categories.models import ProductCategory
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.reports import gst_costs
from app.modules.reports.schemas import (
    DealerBranchRow, DealerLedgerReport, DealerLedgerRow, DealerPurchaseRow, DealerReturnRow, EmployeeRow, ExpenseCategoryTotal,
    ExpenseGroupRow, ExpenseModeRow, ExpenseMonthRow, ExpenseReport, IncompleteBill, IncompleteItem, Period,
    ProfitLoss, PurchaseReport, ReturnsSection, RevenueRow, RevenueTotals, SaleGroupRow, SalesExtra, SalesReport,
)
from app.modules.dashboard.schemas import ProductRow, PurchaseDay
from app.modules.reports.schemas import PLCategory, PLMonth, PurchaseItemGroup
from app.modules.inventory.models import Product
from app.modules.product_sections.models import ProductSection
from app.modules.product_types.models import ProductType
from app.modules.sales.models import ACTIVE as SALE_ACTIVE
from app.modules.sales.models import CUSTOMER as SALE_CUSTOMER
from app.modules.sales.models import DEALER as SALE_DEALER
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


def _bills(p: Period, here):
    return and_(Sale.is_deleted.is_(False), Sale.branch_id.in_(here), Sale.status == SALE_ACTIVE,
                Sale.bill_date >= p.date_from, Sale.bill_date <= p.date_to)


# ================================================================= Sales report
# Repair bills: a separate, non-inventory revenue group in every category-type breakdown (no category, piece or stock).
REPAIR_GROUP = dash.REPAIR_GROUP


async def _repairs(session: AsyncSession, where: list) -> tuple[int, Decimal]:
    n, v = (await session.execute(select(func.count(Sale.id), func.coalesce(func.sum(Sale.repair_charge), 0))
                                  .where(*where, Sale.repair_charge.is_not(None)))).one()
    return int(n), money(v)


def _with_repairs(rows: list[SaleGroupRow], repairs: tuple[int, Decimal]) -> list[SaleGroupRow]:
    n, v = repairs
    return rows + [SaleGroupRow(key="repair", label=REPAIR_GROUP, bills=n, items=0, net_wt=_w3(0), value=v)] if n else rows


async def _sale_groups(session: AsyncSession, where: list, key, label, join=None) -> list[SaleGroupRow]:
    stmt = (select(key, label, func.count(func.distinct(Sale.id)), func.count(SaleItem.id),
                   func.coalesce(func.sum(SaleItem.net_wt), 0), func.coalesce(func.sum(SaleItem.line_value), 0))
            .select_from(SaleItem).join(Sale, SaleItem.sale_id == Sale.id))
    if join is not None:
        stmt = stmt.outerjoin(*join)
    rows = (await session.execute(stmt.where(*where, SaleItem.is_active.is_(True)).group_by(key, label)
                                  .order_by(func.coalesce(func.sum(SaleItem.line_value), 0).desc()))).all()
    return [SaleGroupRow(key=str(k) if k is not None else "", label=lab or "Not set", bills=int(b), items=int(n),
                         net_wt=_w3(w), value=money(v)) for k, lab, b, n, w, v in rows]


async def sales_report(session: AsyncSession, date_from: dt.date, date_to: dt.date, group: str = "day",
                       filters: dict | None = None) -> SalesReport:
    """Bill figures for the bills matching ``filters`` (``details.sale_filters``; active bills by
    default). Collections are money by payment date on any bill (the dashboard's Payments by
    mode), so they follow the period only."""
    from app.modules.reports.details import sale_filters
    p = period(date_from, date_to)
    where = sale_filters(p.date_from, p.date_to, filters or {}, await branches.seen(session))
    gst = Sale.cgst + Sale.sgst + Sale.igst
    applied = Sale.bill_total - Sale.net_payable
    s = func.sum
    c = func.coalesce
    t = (await session.execute(select(
        func.count(Sale.id), s(Sale.subtotal), s(Sale.line_discount + Sale.bill_discount), s(Sale.taxable_value),
        s(Sale.cgst), s(Sale.sgst), s(Sale.igst), s(Sale.bill_total), s(applied), s(Sale.net_payable),
        c(s(Sale.credit_used), 0), c(s(case((Sale.party_type == SALE_CUSTOMER, Sale.amount_due), else_=0)), 0),
        c(s(case((Sale.party_type == SALE_DEALER, Sale.amount_due), else_=0)), 0)).where(*where))).one()
    revenue = RevenueTotals(
        bills=int(t[0]), subtotal=money(t[1]), discount=money(t[2]), taxable=money(t[3]), cgst=money(t[4]),
        sgst=money(t[5]), igst=money(t[6]), gst=money((t[4] or 0) + (t[5] or 0) + (t[6] or 0)),
        bill_total=money(t[7]), exchange_applied=money(t[8]), net_payable=money(t[9]))
    pieces, pending = (await session.execute(
        select(func.count(SaleItem.id), c(s(case((SaleItem.delivered.is_(False), 1), else_=0)), 0))
        .join(Sale, SaleItem.sale_id == Sale.id).where(*where, SaleItem.is_active.is_(True)))).one()
    daily = (await session.execute(
        select(Sale.bill_date, func.count(Sale.id), s(Sale.taxable_value), s(gst), s(Sale.bill_total), s(applied),
               s(Sale.net_payable)).where(*where).group_by(Sale.bill_date).order_by(Sale.bill_date))).all()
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
        .where(*where).group_by(Sale.employee_name).order_by(s(Sale.taxable_value).desc()))).all()
    summary = await dash._sales(session, p.date_from, p.date_to)
    modes = await dash._payments_by_mode(session, p.date_from, p.date_to, True, False)
    repairs = await _repairs(session, where)
    by_cat = _with_repairs(await _sale_groups(session, where, SaleItem.category_id, SaleItem.category_name), repairs)
    party = case((Sale.party_type == SALE_DEALER, literal("Dealer sales")), else_=literal("Customer sales"))
    by_party = await _sale_groups(session, where, Sale.party_type, party)
    if repairs[0]:                                  # a repair bill is a customer bill
        cust = next((r for r in by_party if r.key == SALE_CUSTOMER), None)
        if cust is None:
            by_party.append(SaleGroupRow(key=SALE_CUSTOMER, label="Customer sales", bills=repairs[0], items=0,
                                         net_wt=_w3(0), value=repairs[1]))
        else:
            cust.bills += repairs[0]
            cust.value = money(cust.value + repairs[1])
    return SalesReport(
        period=p, revenue=revenue, by_period=by_period,
        by_category=[ProductRow(category=r.label, pieces=r.items, net_wt=r.net_wt, value=r.value) for r in by_cat],
        by_employee=[EmployeeRow(employee=e or "Unassigned", bills=int(n), taxable=money(tx), bill_total=money(bt))
                     for e, n, tx, bt in emp],
        collections=modes.sales, collections_total=modes.sales_total, summary=summary,
        extra=SalesExtra(pieces=int(pieces), credit_used=money(t[10]), customer_outstanding=money(t[11]),
                         dealer_outstanding=money(t[12]), pending_delivery=int(pending),
                         received=summary.received, refunded=summary.refunded, net_received=summary.net_received),
        by_subcategory=_with_repairs(await _sale_groups(session, where, SaleItem.subcategory_id, SaleItem.subcategory_name), repairs),
        by_product_type=_with_repairs(await _product_groups(session, where, "type"), repairs),
        by_section=_with_repairs(await _product_groups(session, where, "section"), repairs),
        by_party_type=by_party)


async def _product_groups(session: AsyncSession, where: list, kind: str) -> list[SaleGroupRow]:
    """Breakdowns by an attribute of the sold piece (Product Type, Section)."""
    model, fk = (ProductType, Product.product_type_id) if kind == "type" else (ProductSection, Product.section_id)
    stmt = (select(fk, model.name, func.count(func.distinct(Sale.id)), func.count(SaleItem.id),
                   func.coalesce(func.sum(SaleItem.net_wt), 0), func.coalesce(func.sum(SaleItem.line_value), 0))
            .select_from(SaleItem).join(Sale, SaleItem.sale_id == Sale.id)
            .join(Product, SaleItem.product_id == Product.id).outerjoin(model, fk == model.id)
            .where(*where, SaleItem.is_active.is_(True)).group_by(fk, model.name)
            .order_by(func.coalesce(func.sum(SaleItem.line_value), 0).desc()))
    return [SaleGroupRow(key=str(k) if k is not None else "", label=lab or "Not set", bills=int(b), items=int(n),
                         net_wt=_w3(w), value=money(v)) for k, lab, b, n, w, v in (await session.execute(stmt)).all()]


# ================================================================= Purchase report
async def purchase_report(session: AsyncSession, date_from: dt.date, date_to: dt.date, *,
                          dealer_id: int | None = None, with_returns: bool) -> PurchaseReport:
    p = period(date_from, date_to)
    summary = await dash._purchases(session, p.date_from, p.date_to)
    where = [Purchase.is_deleted.is_(False), await branches.shown(session, Purchase.branch_id), Purchase.status == STATUS_POSTED,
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
    from app.modules.reports.details import purchase_rows
    figures = await purchase_rows(session, p.date_from, p.date_to, {"dealer_id": dealer_id}, page_size=1)
    figures.items = []
    months: dict[str, list] = {}
    for d in summary.daily:
        a = months.setdefault(d.date.strftime("%Y-%m"), [0, _ZERO, _ZERO])
        a[0] += d.count
        a[1] += d.gross_value
        a[2] += d.net_payable
    by_type = (await session.execute(
        select(Purchase.product_type_id, ProductType.name, func.count(Purchase.id), s(Purchase.gross_wt),
               s(Purchase.net_wt), s(Purchase.pure_wt), s(case((v2, Purchase.gross_value), else_=0)), s(Purchase.mc_amt),
               s(Purchase.tax_amount), s(Purchase.pay_amount), s(case((Purchase.calc_version.is_(None), 1), else_=0)))
        .select_from(Purchase).outerjoin(ProductType, Purchase.product_type_id == ProductType.id).where(*where)
        .group_by(Purchase.product_type_id, ProductType.name).order_by(ProductType.name))).all()
    return PurchaseReport(
        period=p, totals=summary.totals, by_business_model=summary.by_business_model, by_dealer=by_dealer,
        daily=summary.daily, returns=returns, figures=figures,
        by_month=[PurchaseDay(date=dt.date.fromisoformat(f"{k}-01"), count=a[0], gross_value=money(a[1]),
                              net_payable=money(a[2])) for k, a in months.items()],
        by_category=await _purchase_lines(session, where, PurchaseItem.category_id, ProductCategory.name,
                                          ProductCategory),
        by_subcategory=await _purchase_lines(session, where, PurchaseItem.subcategory_id, ProductSubcategory.name,
                                             ProductSubcategory),
        by_product_type=[DealerPurchaseRow(
            dealer_id=k, dealer=name or "Not set", purchases=int(n), gross_wt=_w3(gw), net_wt=_w3(nw), pure_wt=_w3(pw),
            gross_value=money(gv), mc=money(mc), tax=money(tx), net_payable=money(npay), earlier_calculation=int(old))
            for k, name, n, gw, nw, pw, gv, mc, tx, npay, old in by_type])


async def _purchase_lines(session: AsyncSession, where: list, fk, name, model) -> list[PurchaseItemGroup]:
    v2 = Purchase.calc_version == 2
    s, c = func.sum, func.coalesce
    rows = (await session.execute(
        select(fk, name, func.count(func.distinct(Purchase.id)), c(s(PurchaseItem.pcs), 0),
               c(s(PurchaseItem.gross_wt), 0), c(s(PurchaseItem.pure_wt), 0), c(s(PurchaseItem.mc_amt), 0),
               c(s(case((v2, PurchaseItem.sub_total), else_=0)), 0))
        .select_from(PurchaseItem).join(Purchase, PurchaseItem.purchase_id == Purchase.id)
        .outerjoin(model, fk == model.id).where(*where, PurchaseItem.is_deleted.is_(False))
        .group_by(fk, name).order_by(name))).all()
    return [PurchaseItemGroup(key=str(k) if k is not None else "", label=lab or "Not set", purchases=int(n),
                              pcs=int(pc), gross_wt=_w3(g), pure_wt=_w3(pw), mc=money(mc), sub_total=money(st))
            for k, lab, n, pc, g, pw, mc, st in rows]


async def _returns(session: AsyncSession, p: Period, dealer_id: int | None) -> ReturnsSection:
    R = PurchaseReturn
    where = [R.is_deleted.is_(False), await branches.shown(session, R.branch_id), R.status == RET_ACTIVE,
             R.return_date >= p.date_from, R.return_date <= p.date_to]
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
async def dealer_ledger_report(session: AsyncSession, date_from: dt.date, date_to: dt.date,
                               dealer_id: int | None = None) -> DealerLedgerReport:
    """Every dealer's statement for the period, from the same ledger, signs and posting dates as
    Dealer Details -> Transactions: brought forward = opening + entries posted before From Date;
    closing = brought forward + the period's entries. One pass over the ledger (no per-dealer query).

    A dealer has one balance with the whole shop, so the figures are the same whichever branch is chosen; ``by_branch`` says at
    which branch the entries of the period were made."""
    p = period(date_from, date_to)
    dq = select(Dealer).where(Dealer.is_deleted.is_(False)).order_by(Dealer.name)
    if dealer_id:
        dq = dq.where(Dealer.id == dealer_id)
    dealers = list((await session.execute(dq)).scalars())
    E = ledger.DealerLedgerEntry
    acc: dict[int, dict] = {}
    for d in dealers:
        ov, om = ledger.opening_of(d)
        acc[d.id] = {"bf_v": money(ov), "bf_m": _w3(om), "dr_v": _ZERO, "cr_v": _ZERO, "dr_m": _ZERO, "cr_m": _ZERO,
                     "n": 0, "cur_v": money(ov), "cur_m": _w3(om)}
    places = await branches.names(session)
    at: dict[tuple[int, int], dict] = {}
    for did, v, m, created, branch_id in (await session.execute(
            select(E.dealer_id, E.value, E.metal, E.created_at, E.branch_id).order_by(E.id))).all():
        a = acc.get(did)
        if a is None:
            continue
        v, m = money(v), _w3(m)
        a["cur_v"], a["cur_m"] = money(a["cur_v"] + v), _w3(a["cur_m"] + m)
        day = posting_date(created)
        if day > p.date_to:
            continue
        if day < p.date_from:
            a["bf_v"], a["bf_m"] = money(a["bf_v"] + v), _w3(a["bf_m"] + m)
            continue
        for x in (a, at.setdefault((did, branch_id), {"n": 0, "dr_v": _ZERO, "cr_v": _ZERO, "dr_m": _ZERO, "cr_m": _ZERO})):
            x["n"] += 1
            if v < 0:
                x["dr_v"] -= v
            else:
                x["cr_v"] += v
            if m < 0:
                x["dr_m"] -= m
            else:
                x["cr_m"] += m

    def row(did: int, name: str, code: str, a: dict) -> DealerLedgerRow:
        cv = money(a["bf_v"] - a["dr_v"] + a["cr_v"])
        cm = _w3(a["bf_m"] - a["dr_m"] + a["cr_m"])
        return DealerLedgerRow(
            dealer_id=did, dealer=name, code=code, brought_forward_value=money(a["bf_v"]),
            brought_forward_metal=_w3(a["bf_m"]), debit_value=money(a["dr_v"]), credit_value=money(a["cr_v"]),
            debit_metal=_w3(a["dr_m"]), credit_metal=_w3(a["cr_m"]), closing_value=cv, closing_metal=cm,
            entries=a["n"], current_value=money(a.get("cur_v", _ZERO)), current_metal=_w3(a.get("cur_m", _ZERO)))

    items = [row(d.id, d.name, d.unique_id or "", acc[d.id]) for d in dealers
             if acc[d.id]["n"] or acc[d.id]["bf_v"] or acc[d.id]["bf_m"] or acc[d.id]["cur_v"] or acc[d.id]["cur_m"]]
    tot = {k: sum((Decimal(getattr(r, f)) for r in items), _ZERO) for k, f in (
        ("bf_v", "brought_forward_value"), ("bf_m", "brought_forward_metal"), ("dr_v", "debit_value"),
        ("cr_v", "credit_value"), ("dr_m", "debit_metal"), ("cr_m", "credit_metal"), ("cur_v", "current_value"),
        ("cur_m", "current_metal"))}
    tot["n"] = sum(r.entries for r in items)
    by_branch = [DealerBranchRow(
        dealer_id=d.id, dealer=d.name, branch=name, entries=x["n"], debit_value=money(x["dr_v"]), credit_value=money(x["cr_v"]),
        debit_metal=_w3(x["dr_m"]), credit_metal=_w3(x["cr_m"]))
        for d in dealers for branch_id, name in places.items() if (x := at.get((d.id, branch_id)))]
    return DealerLedgerReport(period=p, items=items, totals=row(0, "Total", "", tot), by_branch=by_branch)


# ================================================================= Expense report
async def _expense_where(session: AsyncSession, p: Period, category_id: int | None, subcategory_id: int | None) -> list:
    where = [Expense.status == EXP_ACTIVE, await branches.shown(session, Expense.branch_id), Expense.expense_date >= p.date_from, Expense.expense_date <= p.date_to]
    if category_id:
        where.append(Expense.category_id == category_id)
    if subcategory_id:
        where.append(Expense.subcategory_id == subcategory_id)
    return where


async def expense_report(session: AsyncSession, date_from: dt.date, date_to: dt.date, *,
                         category_id: int | None = None, subcategory_id: int | None = None) -> ExpenseReport:
    p = period(date_from, date_to)
    where = await _expense_where(session, p, category_id, subcategory_id)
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
    total = money(amount)
    for r in by_category:
        r.pct = (r.amount * 100 / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if total else _ZERO
    paid_to = (await session.execute(
        select(Expense.paid_to, s(Expense.amount)).where(*where).group_by(Expense.paid_to)
        .order_by(s(Expense.amount).desc()))).all()
    return ExpenseReport(
        by_paid_to=[ExpenseModeRow(mode=n or "(not entered)", amount=money(a)) for n, a in paid_to],
        period=p, count=int(n), amount=money(amount), by_category=by_category,
        by_month=[ExpenseMonthRow(month=k, count=a[0], amount=money(a[1])) for k, a in months.items()],
        by_mode=[ExpenseModeRow(mode=m, amount=money(mode_rows[m])) for m in order if m in mode_rows])


# ================================================================= Profit & Loss
BRANCH_NOTES = [
    "A sale and its profit belong to the branch of the bill, also when another branch bought the goods or took the money. A purchase "
    "belongs to the branch that bought, an expense to the branch that paid it, a scheme benefit to the branch that closed the chit, "
    "stock lost in transfer to the branch that sent it. Shared expenses are not divided.",
    "Interest and late fee of a GSTR-3B belong to the one GST registration, not to a branch: they are only in All branches.",
]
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
    "Savings scheme: collections are money held for customers (a liability), never revenue. Bills paid from a "
    "scheme are sales as usual; their waiver is a sales discount. The scheme costs are the bonus and offer at "
    "closure, the Weight rate difference at use and the stored rounding; they are taken from the net profit.",
    "Gifts given: silver pieces from stock given away, at their Purchase Value and the GST on them that can no longer be "
    "claimed, on the day given. Articles bought to be given away are in the expenses already and are not counted again.",
    "Stock lost in transfer: goods written off on the way to another branch, once, at their cost and the GST on them that can no "
    "longer be claimed, on the day written off and at the branch that sent them. Goods found again are taken off on that day. Pure "
    "silver has no rupee value in the ERP, so its loss is in grams only.",
    "GST that the shop can claim back, GST collected on sales and GST paid to the government are never income or cost. GST "
    "that can never be claimed is a cost once: with the piece when it is sold (GST in cost), in its own expense category, or, "
    "when it becomes known after the sale or belongs to silver received, as GST not recoverable in that month.",
    "Interest and late fee of a GSTR-3B are a cost on the day the return was filed, also when a balance on the portal paid them.",
    "Expenses here leave out GST that can still be claimed. The Day Book and the Expense Report show the full amount paid.",
    "Not in scope: a money value for melting loss (kept in grams), stock valuation adjustments, opening / closing "
    "stock, depreciation and statutory accounts.",
]


async def profit_loss(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> ProfitLoss:
    p = period(date_from, date_to)
    here = await branches.seen(session)
    where = _bills(p, here)
    s = func.sum
    n, net, gst, gross_sales, disc = (await session.execute(select(
        func.count(Sale.id), s(Sale.taxable_value), s(Sale.cgst + Sale.sgst + Sale.igst), s(Sale.subtotal),
        s(Sale.line_discount + Sale.bill_discount)).where(where))).one()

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
    kn, kns, kc, kg = (await session.execute(select(func.count(Sale.id), s(Sale.taxable_value), s(Sale.purchase_value), s(Sale.gst_cost))
                                             .where(*known))).one()
    known_sales, known_cost, gst_in_cost = money(kns), money(kc), money(kg)
    gross = money(known_sales - known_cost - gst_in_cost)
    margin = (gross * 100 / known_sales).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if known_sales else None

    costs = await gst_costs.of(session, p.date_from, p.date_to)
    spent: dict[str, Decimal] = {}
    for _, cat, amount in costs.expenses:
        spent[cat] = spent.get(cat, _ZERO) + amount
    by_cat = [ExpenseCategoryTotal(category=c, amount=money(a)) for c, a in sorted(spent.items())]
    expenses = money(sum((r.amount for r in by_cat), _ZERO))

    tb_n, tb_v = (await session.execute(
        select(func.count(OldSilverItem.id), s(OldSilverItem.value)).join(Sale, OldSilverItem.sale_id == Sale.id)
        .where(where, OldSilverItem.own_product.is_(True), OldSilverItem.status == OS_RESTOCKED))).one()

    from app.modules.schemes.gifts import pl_lines as gift_lines
    from app.modules.schemes.reports import pl_lines
    scheme = await pl_lines(session, p.date_from, p.date_to)
    gifts, gift_months, gifts_unknown = await gift_lines(session, p.date_from, p.date_to)
    for day, amount in costs.gifts:
        gifts, gift_months[_month(day)] = money(gifts + amount), gift_months.get(_month(day), _ZERO) + amount
    loss, loss_months, loss_unknown = await _transfer_losses(session, p, costs)
    lost = money(sum((amount for _, amount in costs.lost), _ZERO))
    complete = not incomplete and not gifts_unknown and not loss_unknown
    several = len(await branches.names(session)) > 1
    elsewhere = _ZERO                             # of the whole registration, so of no single branch
    if not await branches.whole(session):
        elsewhere = money(sum((amount for _, amount in costs.interest), _ZERO))
        costs.interest.clear()
        costs.rows = [r for r in costs.rows if r.line != gst_costs.INTEREST]
    late = money(sum((amount for _, amount in costs.interest), _ZERO))
    net_profit = money(gross - lost - late - expenses - gifts - loss - scheme["total"])
    by_month = await _pl_months(session, where, set(bad_ids), costs, scheme["by_month"], gift_months, loss_months)
    by_category = await _pl_categories(session, where, bad_ids)
    warning = "" if not incomplete else (
        f"Incomplete profit: {len(incomplete)} bill(s) with {len(items)} item(s) have an unknown or unreliable "
        f"acquisition cost ({money(sum((b.taxable for b in incomplete), _ZERO)):,.2f} of net sales). They are left "
        "out of the gross and net profit, which cover the other bills only; their cost is never taken as 0.")
    if gifts_unknown:
        warning = " ".join(x for x in (warning, f"{len(gifts_unknown)} gift(s) from stock have no known cost and are not in "
                                                f"Gifts given: {', '.join(gifts_unknown[:5])}.") if x)
    if loss_unknown:
        warning = " ".join(x for x in (warning, f"{len(loss_unknown)} lost item(s) have no known cost and are not in Stock lost in "
                                                f"transfer: {', '.join(loss_unknown[:5])}.") if x)
    return ProfitLoss(
        period=p, bills=int(n), net_sales=money(net), gst=money(gst), known_bills=int(kn), known_net_sales=known_sales,
        known_cost=known_cost, gst_in_cost=gst_in_cost, gst_not_recoverable=lost,
        gst_interest=late, gross_profit=gross, gross_margin_pct=margin, incomplete_bills=len(incomplete),
        incomplete_net_sales=money(sum((b.taxable for b in incomplete), _ZERO)), incomplete=incomplete,
        incomplete_items=items, expenses=expenses, expenses_by_category=by_cat, gifts_given=gifts,
        gifts_unknown=gifts_unknown, transfer_loss=loss, transfer_loss_unknown=loss_unknown, net_profit=net_profit,
        is_complete=complete, warning=warning, own_product_takebacks=int(tb_n),
        own_product_takeback_value=money(tb_v), notes=[*NOTES, *(BRANCH_NOTES if several else [])], gst_interest_elsewhere=elsewhere, gross_sales=money(gross_sales), discount=money(disc),
        operating_margin_pct=_pct(net_profit, known_sales), by_month=by_month, by_category=by_category,
        scheme_benefits=scheme["benefits"], scheme_rate_difference=scheme["rate_difference"],
        scheme_rounding=scheme["rounding"], scheme_costs=scheme["total"],
        gst_costs=[*await gst_costs.sold(session, known), *costs.rows])


def _pct(part: Decimal, whole: Decimal) -> Decimal | None:
    """part / whole as a percentage, 2 dp; None when there is no revenue (no division by zero)."""
    return (part * 100 / whole).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if whole else None


async def incomplete_bill_ids(session: AsyncSession, where) -> set[int]:
    """Bills (of ``where``) with an item whose cost is unknown or unreliable: the Profit & Loss rule."""
    Back = aliased(OldSilverItem)
    BackSale = aliased(Sale)
    reacquired = exists(select(Back.id).join(BackSale, Back.sale_id == BackSale.id).where(
        Back.own_product.is_(True), Back.status == OS_RESTOCKED, Back.product_id == SaleItem.product_id,
        BackSale.status == SALE_ACTIVE, Back.sale_id < SaleItem.sale_id))
    unknown = or_(SaleItem.purchase_value.is_(None), SaleItem.purchase_value <= 0)
    return set((await session.execute(
        select(func.distinct(Sale.id)).select_from(SaleItem).join(Sale, SaleItem.sale_id == Sale.id)
        .where(*(where if isinstance(where, list) else [where]), SaleItem.is_active.is_(True),
               or_(unknown, reacquired)))).scalars())


def _month(day: dt.date) -> str:
    return day.strftime("%Y-%m")


async def _transfer_losses(session: AsyncSession, p: Period, costs: "gst_costs.Costs") -> tuple[Decimal, dict[str, Decimal], list[str]]:
    """(total, by month, goods without a known cost) of what was lost on the way to another branch."""
    from app.modules.transfers import loss
    from app.modules.transfers.models import METAL, WRITTEN_OFF
    months: dict[str, Decimal] = {}
    unknown: dict[int, str] = {}
    for day, e, ln, no in await loss.losses(session, p.date_from, p.date_to, await branches.seen(session)):
        if e.cost_value is not None:
            months[_month(day)] = months.get(_month(day), _ZERO) + (e.cost_value if e.kind == WRITTEN_OFF else -e.cost_value)
        elif ln.kind != METAL:
            if e.kind == WRITTEN_OFF:
                unknown[ln.id] = ln.tag_number or f"{ln.item_name} ({no})"
            else:
                unknown.pop(ln.id, None)
    for day, amount in costs.transfer_loss:
        months[_month(day)] = months.get(_month(day), _ZERO) + amount
    return money(sum(months.values(), _ZERO)), months, list(unknown.values())


async def _pl_months(session: AsyncSession, where, bad: set[int], costs: "gst_costs.Costs",
                     scheme: dict[str, Decimal], gifts: dict[str, Decimal], losses: dict[str, Decimal]) -> list[PLMonth]:
    s = func.sum
    acc: dict[str, list] = defaultdict(lambda: [_ZERO, _ZERO, _ZERO, _ZERO, 0, _ZERO, _ZERO, _ZERO])
    ok = Sale.id.not_in(bad) if bad else literal(True)
    c = func.coalesce
    for d, tx, ktx, kpv, nb, kg in (await session.execute(
            select(Sale.bill_date, c(s(Sale.taxable_value), 0), c(s(case((ok, Sale.taxable_value), else_=0)), 0),
                   c(s(case((ok, Sale.purchase_value), else_=0)), 0), c(s(case((ok, 0), else_=1)), 0),
                   c(s(case((ok, Sale.gst_cost), else_=0)), 0))
            .where(where).group_by(Sale.bill_date))).all():
        a = acc[_month(d)]
        a[0] += money(tx)
        a[1] += money(ktx)
        a[2] += money(kpv)
        a[4] += int(nb)
        a[5] += money(kg)
    for d, _, amount in costs.expenses:
        acc[_month(d)][3] += amount
    for d, amount in costs.lost:
        acc[_month(d)][6] += amount
    for d, amount in costs.interest:
        acc[_month(d)][7] += amount
    for m in (*scheme, *gifts, *losses):
        acc[m]                                         # a month with nothing else in it
    out = []
    for k in sorted(acc):
        ns, ks, kc, ex, nb, kg, lost, late = acc[k]
        gp = money(ks - kc - kg)
        sc = scheme.get(k, _ZERO)
        given = gifts.get(k, _ZERO)
        gone = losses.get(k, _ZERO)
        npf = money(gp - lost - late - ex - given - gone - sc)
        out.append(PLMonth(month=k, net_sales=money(ns), known_net_sales=money(ks), known_cost=money(kc), gst_in_cost=money(kg),
                           gst_not_recoverable=money(lost), gst_interest=money(late), gross_profit=gp, expenses=money(ex), net_profit=npf, scheme_costs=money(sc), gifts_given=money(given),
                           transfer_loss=money(gone),
                           gross_margin_pct=_pct(gp, ks), operating_margin_pct=_pct(npf, ks),
                           incomplete_bills=nb))
    return out


async def _pl_categories(session: AsyncSession, where, bad_ids: list[int]) -> list[PLCategory]:
    s, c = func.sum, func.coalesce
    known = [where, SaleItem.is_active.is_(True)] + ([Sale.id.not_in(bad_ids)] if bad_ids else [])
    rows = (await session.execute(
        select(SaleItem.category_name, func.count(SaleItem.id), c(s(SaleItem.line_value), 0),
               c(s(SaleItem.purchase_value + SaleItem.gst_cost), 0)).join(Sale, SaleItem.sale_id == Sale.id).where(*known)
        .group_by(SaleItem.category_name).order_by(SaleItem.category_name))).all()
    out = [PLCategory(category=cat or "Not set", items=int(n), value=money(v), cost=money(pv),
                      gross_profit=money(money(v) - money(pv)), margin_pct=_pct(money(money(v) - money(pv)), money(v)))
           for cat, n, v, pv in rows]
    n, v = await _repairs(session, [where])         # a service: no cost of goods (owner 2026-12-22)
    if n:
        out.append(PLCategory(category=REPAIR_GROUP, items=0, value=v, cost=_ZERO, gross_profit=v, margin_pct=_pct(v, v)))
    return out

