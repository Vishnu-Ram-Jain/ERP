"""Detail rows of the Sales and Purchase reports (Reporting Phase 2, owner 2026-12-19): one page
of documents with the report's filters, and totals over **every** matching row (not the page).
Read-only. Item figures are aggregated per document in one grouped subquery (no per-row query),
so a bill or purchase with several lines is counted once.

Item filters (product type, category, subcategory, section, Tag Number) select the documents
that contain a matching active line; the document's figures stay whole-document figures.

``here``: the branches shown (``branches.seen``). A bill, purchase or return belongs to the branch that made it."""
import datetime as dt
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.list_query import SortParams, ilike, name_of, order_for, sort_items
from app.common.money import money
from app.modules.branches import service as branches
from app.modules.dealer_transactions import service as dt_service
from app.modules.dealers.models import Dealer
from app.modules.inventory.models import Product
from app.modules.product_types.models import ProductType
from app.modules.purchase_returns.models import PurchaseReturn, PurchaseReturnItem
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem, PurchasePayment
from app.modules.purchases.pricing import CASH_AND_CARRY
from app.rbac.models import User
from app.modules.reports.schemas import (
    PurchaseRow, PurchaseRows, ReturnRow, ReturnRows, SaleBillRow, SaleBillRows, SaleBillTotals,
)
from app.modules.sales.models import ACTIVE as SALE_ACTIVE
from app.modules.sales.models import Sale, SaleItem

_ZERO = Decimal("0")
_WQ = Decimal("0.001")


def _w(v) -> Decimal:
    return Decimal(v or 0).quantize(_WQ)


# ================================================================= Sales: bill rows
def sale_filters(date_from: dt.date, date_to: dt.date, f: dict, here: Sequence[int]) -> list:
    status = f.get("status", "active")
    where = [Sale.is_deleted.is_(False), Sale.branch_id.in_(here), Sale.bill_date >= date_from, Sale.bill_date <= date_to]
    if status:
        where.append(Sale.status == status)
    for key, col in (("party_type", Sale.party_type), ("customer_id", Sale.customer_id),
                     ("dealer_id", Sale.dealer_id), ("employee_id", Sale.employee_id),
                     ("delivery_status", Sale.delivery_status), ("payment_status", Sale.payment_status)):
        if f.get(key):
            where.append(col == f[key])
    if f.get("unassigned"):
        where.append(Sale.employee_id.is_(None))
    if f.get("bill_no"):
        where.append(ilike(Sale.bill_no, f["bill_no"]))
    if f.get("search") and f["search"].strip():
        where.append(or_(ilike(Sale.bill_no, f["search"]), ilike(Sale.party_name, f["search"]),
                         ilike(Sale.party_mobile, f["search"])))
    item = [SaleItem.sale_id == Sale.id, SaleItem.is_active.is_(True)]
    has_item = False
    for key, col in (("category_id", SaleItem.category_id), ("subcategory_id", SaleItem.subcategory_id)):
        if f.get(key):
            item.append(col == f[key])
            has_item = True
    if f.get("tag_number"):
        item.append(ilike(SaleItem.tag_number, f["tag_number"]))
        has_item = True
    if f.get("product_type_id") or f.get("section_id"):
        item.append(exists(select(Product.id).where(
            Product.id == SaleItem.product_id,
            *([Product.product_type_id == f["product_type_id"]] if f.get("product_type_id") else []),
            *([Product.section_id == f["section_id"]] if f.get("section_id") else []))))
        has_item = True
    if has_item:
        where.append(exists(select(SaleItem.id).where(*item)))
    return where


def _item_sums():
    """Per bill: active items, gross / net / pure weight. Pure = Net Wt x purity / 100 of each line."""
    pure = SaleItem.net_wt * func.coalesce(SaleItem.purity, 0) / 100
    return (select(SaleItem.sale_id.label("sid"), func.count(SaleItem.id).label("n_items"),
                   func.coalesce(func.sum(SaleItem.gross_wt), 0).label("gross"),
                   func.coalesce(func.sum(SaleItem.net_wt), 0).label("net"),
                   func.coalesce(func.sum(pure), 0).label("pure"))
            .where(SaleItem.is_active.is_(True)).group_by(SaleItem.sale_id).subquery("items"))


def _sale_sorts(it, cost: bool) -> dict:
    """Sales bills: screen column key -> sort expression (cost columns only with sale:view_cost)."""
    return {
        "date": Sale.bill_date, "no": Sale.bill_no, "party": Sale.party_name, "ptype": Sale.party_type,
        "emp": func.coalesce(func.nullif(Sale.employee_name, ""), "Unassigned"),
        "by": func.coalesce(func.nullif(User.full_name, ""), User.username), "items": func.coalesce(it.c.n_items, 0),
        "gw": it.c.gross, "nw": it.c.net, "pw": it.c.pure, "sub": Sale.subtotal,
        "disc": Sale.line_discount + Sale.bill_discount, "tax": Sale.taxable_value,
        "gst": Sale.cgst + Sale.sgst + Sale.igst, "bt": Sale.bill_total, "ex": Sale.bill_total - Sale.net_payable,
        "np": Sale.net_payable, "paid": Sale.amount_paid, "adv": Sale.order_advance, "cu": Sale.credit_used, "due": Sale.amount_due,
        "rep": Sale.repair_charge, "pay": Sale.payment_status, "del": Sale.delivery_status, "status": Sale.status,
        "pv": Sale.purchase_value if cost else None, "gc": Sale.gst_cost if cost else None, "mk": Sale.markup if cost else None}


async def sale_bills(session: AsyncSession, date_from: dt.date, date_to: dt.date, f: dict, *, cost: bool,
                     page: int = 1, page_size: int = 50, sort: SortParams | None = None) -> SaleBillRows:
    where = sale_filters(date_from, date_to, f, await branches.seen(session))
    it = _item_sums()
    s, c = func.sum, func.coalesce
    gst = Sale.cgst + Sale.sgst + Sale.igst
    applied = Sale.bill_total - Sale.net_payable
    t = (await session.execute(
        select(func.count(Sale.id), c(s(it.c.n_items), 0), c(s(it.c.gross), 0), c(s(it.c.net), 0), c(s(it.c.pure), 0),
               c(s(Sale.subtotal), 0), c(s(Sale.line_discount + Sale.bill_discount), 0), c(s(Sale.taxable_value), 0),
               c(s(gst), 0), c(s(Sale.bill_total), 0), c(s(applied), 0), c(s(Sale.net_payable), 0),
               c(s(Sale.amount_paid), 0), c(s(Sale.credit_used), 0), c(s(Sale.amount_due), 0),
               c(s(Sale.purchase_value), 0), c(s(Sale.markup), 0), c(s(Sale.order_advance), 0), c(s(Sale.repair_charge), 0),
               c(s(Sale.gst_cost), 0))
        .select_from(Sale).outerjoin(it, it.c.sid == Sale.id).where(*where))).one()
    totals = SaleBillTotals(
        bills=int(t[0]), items=int(t[1]), gross_wt=_w(t[2]), net_wt=_w(t[3]), pure_wt=_w(t[4]), subtotal=money(t[5]),
        discount=money(t[6]), taxable=money(t[7]), gst=money(t[8]), bill_total=money(t[9]),
        exchange_applied=money(t[10]), net_payable=money(t[11]), paid=money(t[12]), credit_used=money(t[13]),
        order_advance=money(t[17]), repair_charge=money(t[18]), due=money(t[14]), purchase_value=money(t[15]) if cost else None, markup=money(t[16]) if cost else None,
        gst_cost=money(t[19]) if cost else None)
    rows = (await session.execute(
        select(Sale, it.c.n_items, it.c.gross, it.c.net, it.c.pure, User.full_name, User.username)
        .outerjoin(it, it.c.sid == Sale.id).outerjoin(User, User.id == Sale.created_by).where(*where)
        .order_by(*order_for(sort, _sale_sorts(it, cost), [Sale.bill_date], [Sale.id]))
        .limit(page_size).offset((page - 1) * page_size))).unique().all()
    items = [SaleBillRow(
        id=b.id, bill_no=b.bill_no, bill_date=b.bill_date, party_type=b.party_type, customer_id=b.customer_id,
        dealer_id=b.dealer_id, party_name=b.party_name, employee=b.employee_name or "Unassigned",
        billed_by=fn or un or "", items=int(n or 0), gross_wt=_w(g), net_wt=_w(nt), pure_wt=_w(p),
        subtotal=money(b.subtotal), discount=money(b.line_discount + b.bill_discount), taxable=money(b.taxable_value),
        gst=money(b.cgst + b.sgst + b.igst), bill_total=money(b.bill_total), exchange_applied=money(b.bill_total - b.net_payable),
        net_payable=money(b.net_payable), paid=money(b.amount_paid), credit_used=money(b.credit_used), order_advance=money(b.order_advance),
        repair_charge=money(b.repair_charge) if b.repair_charge is not None else None, due=money(b.amount_due), delivery_status=b.delivery_status, payment_status=b.payment_status, status=b.status,
        purchase_value=money(b.purchase_value) if cost and b.purchase_value is not None else None,
        gst_cost=money(b.gst_cost) if cost else None, markup=money(b.markup) if cost and b.markup is not None else None)
        for b, n, g, nt, p, fn, un in rows]
    return SaleBillRows(total=totals.bills, totals=totals, items=items)


# ================================================================= Purchases: rows
def purchase_filters(date_from: dt.date, date_to: dt.date, f: dict, here: Sequence[int]) -> list:
    where = [Purchase.is_deleted.is_(False), Purchase.branch_id.in_(here), Purchase.transaction_date >= date_from,
             Purchase.transaction_date <= date_to]
    where.append(Purchase.status == (f.get("status") or STATUS_POSTED))
    for key, col in (("dealer_id", Purchase.dealer_id), ("product_type_id", Purchase.product_type_id),
                     ("business_model", Purchase.business_model)):
        if f.get(key):
            where.append(col == f[key])
    if f.get("search") and f["search"].strip():
        where.append(or_(ilike(Purchase.receipt_no, f["search"]), ilike(Purchase.invoice_no, f["search"])))
    item = [PurchaseItem.purchase_id == Purchase.id, PurchaseItem.is_deleted.is_(False)]
    has_item = False
    for key, col in (("category_id", PurchaseItem.category_id), ("subcategory_id", PurchaseItem.subcategory_id),
                     ("section_id", PurchaseItem.section_id)):
        if f.get(key):
            item.append(col == f[key])
            has_item = True
    if has_item:
        where.append(exists(select(PurchaseItem.id).where(*item)))
    return where


# Outstanding value / metal come from the Dealer Transaction outstanding service (Python), not SQL.
_OPEN_SORTS = {"ov": 0, "om": 1}


async def purchase_rows(session: AsyncSession, date_from: dt.date, date_to: dt.date, f: dict, *,
                        page: int = 1, page_size: int = 50, sort: SortParams | None = None) -> PurchaseRows:
    where = purchase_filters(date_from, date_to, f, await branches.seen(session))
    v2 = Purchase.calc_version == 2
    paid = (select(PurchasePayment.purchase_id.label("pid"), func.sum(PurchasePayment.amount).label("paid"))
            .where(PurchasePayment.is_deleted.is_(False)).group_by(PurchasePayment.purchase_id).subquery("paid"))
    rates = (select(PurchaseItem.purchase_id.label("pid"), func.min(PurchaseItem.rate_per_gram).label("lo"),
                    func.max(PurchaseItem.rate_per_gram).label("hi"))
             .where(PurchaseItem.is_deleted.is_(False), PurchaseItem.rate_per_gram > 0)
             .group_by(PurchaseItem.purchase_id).subquery("rates"))
    s, c = func.sum, func.coalesce
    cash = Purchase.business_model == CASH_AND_CARRY
    t = (await session.execute(
        select(func.count(Purchase.id), c(s(Purchase.total_pcs), 0), c(s(Purchase.gross_wt), 0),
               c(s(Purchase.pure_wt), 0), c(s(case((v2, Purchase.gross_value), else_=0)), 0), c(s(Purchase.mc_amt), 0),
               c(s(Purchase.tax_amount), 0), c(s(Purchase.pay_amount), 0), c(s(paid.c.paid), 0),
               c(s(case((cash, Purchase.pay_amount), else_=0)), 0), c(s(case((cash, 0), else_=Purchase.pay_amount)), 0),
               c(s(case((cash, 1), else_=0)), 0), c(s(case((Purchase.calc_version.is_(None), 1), else_=0)), 0))
        .select_from(Purchase).outerjoin(paid, paid.c.pid == Purchase.id).where(*where))).one()
    base = (
        select(Purchase.id, Purchase.receipt_no, Purchase.transaction_date, Purchase.dealer_id, Dealer.name,
               Purchase.invoice_no, Purchase.business_model, Purchase.total_pcs, Purchase.gross_wt, Purchase.pure_wt,
               rates.c.lo, rates.c.hi, Purchase.mc_amt, Purchase.gross_value, Purchase.tax_amount,
               Purchase.pay_amount, paid.c.paid, Purchase.status, Purchase.calc_version, Purchase.product_type_id,
               Purchase.settle_pure_wt, Purchase.credit_date)
        .select_from(Purchase).outerjoin(Dealer, Purchase.dealer_id == Dealer.id)
        .outerjoin(paid, paid.c.pid == Purchase.id).outerjoin(rates, rates.c.pid == Purchase.id).where(*where))
    if sort and sort.sort_by in _OPEN_SORTS:
        # Every matching purchase's open amount (one outstanding call per dealer), sorted, then the page.
        everything = (await session.execute(base.order_by(Purchase.transaction_date, Purchase.id))).all()
        open_all = await _open_on_purchases(session, everything)
        i = _OPEN_SORTS[sort.sort_by]
        ordered = sort_items(everything, sort, {sort.sort_by: lambda r: open_all[r[0]][i] if r[0] in open_all else None})
        rows = ordered[(page - 1) * page_size: page * page_size]
        open_items = {r[0]: open_all[r[0]] for r in rows if r[0] in open_all}
    else:
        sorts = {
            "date": Purchase.transaction_date, "no": Purchase.receipt_no, "dealer": Dealer.name,
            "inv": Purchase.invoice_no, "bm": Purchase.business_model,
            "pt": name_of(ProductType, "name", Purchase.product_type_id), "pcs": Purchase.total_pcs,
            "gw": Purchase.gross_wt, "pw": Purchase.pure_wt, "rate": rates.c.lo, "mc": Purchase.mc_amt,
            "pv": case((v2, Purchase.gross_value)), "gst": Purchase.tax_amount, "np": Purchase.pay_amount,
            "paid": func.coalesce(paid.c.paid, 0), "st": Purchase.status}
        rows = (await session.execute(
            base.order_by(*order_for(sort, sorts, [Purchase.transaction_date], [Purchase.id]))
            .limit(page_size).offset((page - 1) * page_size))).all()
        open_items = await _open_on_purchases(session, rows)
    types = dict((await session.execute(select(ProductType.id, ProductType.name))).all())
    items = []
    for r in rows:
        ov, om = open_items.get(r[0], (None, None))
        items.append(PurchaseRow(
            id=r[0], receipt_no=r[1] or "", date=r[2], dealer_id=r[3], dealer=r[4] or "", invoice_no=r[5] or "",
            business_model=r[6] or "", product_type=types.get(r[19], ""), pcs=int(r[7] or 0), gross_wt=_w(r[8]),
            pure_wt=_w(r[9]), rate_from=money(r[10]) if r[10] is not None else None,
            rate_to=money(r[11]) if r[11] is not None else None, mc=money(r[12]),
            purchase_value=money(r[13]) if r[18] == 2 else None, gst=money(r[14]), net_payable=money(r[15]),
            paid_at_purchase=money(r[16] or 0), outstanding_value=ov, outstanding_metal=om, status=r[17],
            historical=r[18] is None, settle_pure_wt=_w(r[20]), credit_date=r[21]))
    return PurchaseRows(
        total=int(t[0]), count=int(t[0]), pcs=int(t[1]), gross_wt=_w(t[2]), pure_wt=_w(t[3]),
        purchase_value=money(t[4]), mc=money(t[5]), gst=money(t[6]), net_payable=money(t[7]),
        paid_at_purchase=money(t[8]), cash_and_carry=money(t[9]), credit=money(t[10]), cash_and_carry_count=int(t[11]),
        historical=int(t[12]), items=items)


async def _open_on_purchases(session: AsyncSession, rows) -> dict[int, tuple[Decimal, Decimal]]:
    """What is still open on each credit purchase of the page, from the Dealer Transaction
    outstanding service (one call per dealer on the page, never a second calculation)."""
    credit = {r[0] for r in rows if r[3] and r[6] != CASH_AND_CARRY and r[18] == 2}
    dealer_ids = sorted({r[3] for r in rows if r[0] in credit})
    out: dict[int, tuple[Decimal, Decimal]] = {}
    for did in dealer_ids:
        dealer = await session.get(Dealer, did)
        for (target, pid), row in (await dt_service.rows_of(session, dealer)).items():
            if target == "purchase" and pid in credit:        # Cash and Carry: paid, nothing outstanding
                out[pid] = (money(row.remaining[0]), _w(row.remaining[1]))
    for pid in credit - set(out):
        out[pid] = (money(0), _w(0))
    return out


# ================================================================= Purchase Returns: rows
async def return_rows(session: AsyncSession, date_from: dt.date, date_to: dt.date, f: dict, *,
                      page: int = 1, page_size: int = 50, sort: SortParams | None = None) -> ReturnRows:
    R = PurchaseReturn
    where = [R.is_deleted.is_(False), await branches.shown(session, R.branch_id), R.return_date >= date_from,
             R.return_date <= date_to]
    status = f.get("status", "active")
    if status:
        where.append(R.status == status)
    if f.get("dealer_id"):
        where.append(R.dealer_id == f["dealer_id"])
    if f.get("search") and f["search"].strip():
        where.append(ilike(R.return_no, f["search"]))
    s, c = func.sum, func.coalesce
    t = (await session.execute(select(
        func.count(R.id), c(s(R.total_pcs), 0), c(s(R.gross_wt), 0), c(s(R.pure_wt), 0), c(s(R.purchase_value), 0),
        c(s(R.settle_metal), 0), c(s(R.settle_amount), 0)).where(*where))).one()
    I = PurchaseReturnItem
    line = (I.return_id == R.id, I.is_current.is_(True))
    sorts = {
        "date": R.return_date, "no": R.return_no, "dealer": name_of(Dealer, "name", R.dealer_id),
        "ref": select(func.min(Purchase.receipt_no)).join(I, I.purchase_id == Purchase.id).where(*line)
        .correlate(R).scalar_subquery(),
        "tags": select(func.min(Product.tag_number)).join(I, I.product_id == Product.id).where(*line)
        .correlate(R).scalar_subquery(),
        "pcs": R.total_pcs, "gw": R.gross_wt, "pw": R.pure_wt, "pv": R.purchase_value, "m": R.method,
        "mb": R.metal_basis, "ma": R.settle_metal, "va": R.settle_amount, "st": R.status}
    rows = list((await session.execute(select(R).where(*where)
                                       .order_by(*order_for(sort, sorts, [R.return_date], [R.id]))
                                       .limit(page_size).offset((page - 1) * page_size))).unique().scalars())
    refs: dict[int, list[str]] = {}
    tags: dict[int, list[str]] = {}
    if rows:
        for rid, rno, tag in (await session.execute(
                select(PurchaseReturnItem.return_id, Purchase.receipt_no, Product.tag_number)
                .join(Purchase, PurchaseReturnItem.purchase_id == Purchase.id)
                .outerjoin(Product, PurchaseReturnItem.product_id == Product.id)
                .where(PurchaseReturnItem.return_id.in_([r.id for r in rows]), PurchaseReturnItem.is_current.is_(True))
                .order_by(PurchaseReturnItem.return_id, PurchaseReturnItem.line_no))).all():
            if rno and rno not in refs.setdefault(rid, []):
                refs[rid].append(rno)
            tags.setdefault(rid, []).append(tag or "untagged")
    items = [ReturnRow(
        id=r.id, return_no=r.return_no, date=r.return_date, dealer_id=r.dealer_id, dealer=r.dealer.name if r.dealer else "",
        purchases=", ".join(refs.get(r.id, [])), products=", ".join(tags.get(r.id, [])), pcs=r.total_pcs,
        gross_wt=_w(r.gross_wt), pure_wt=_w(r.pure_wt), purchase_value=money(r.purchase_value), method=r.method,
        metal_basis=r.metal_basis or "", metal_adjustment=_w(r.settle_metal), value_adjustment=money(r.settle_amount),
        status=r.status) for r in rows]
    return ReturnRows(total=int(t[0]), count=int(t[0]), pcs=int(t[1]), gross_wt=_w(t[2]), pure_wt=_w(t[3]),
                      purchase_value=money(t[4]), metal_adjustment=_w(t[5]), value_adjustment=money(t[6]), items=items)
