"""Old Silver Register, Shop Metal Stock movements and Employee Sales (Reporting Phase 2, owner
2026-12-19). Read-only.

Old Silver Register
    * Exchange register: items taken in on **active** bills dated in the period (bill date),
      other products and our own products, with their processing status and reference. A
      cancelled bill's items are not received silver.
    * Old Silver Receipts and Meltings: batches dated in the period (processing date). Cancelled
      batches are listed (status Cancelled) but count in no processed or recovered total.
    * The same silver is never counted twice: exchange items are the input; a receipt's tagged
      pieces are saleable stock; a melting's recovered metal is Shop Metal Stock. Totals of each
      stage are shown separately.
    Receipt figures reconcile with the Old Silver Process screen: tagged weight / pieces are the
    live pieces of the receipt's lines, pending weight = line gross - tagged gross for lines not
    closed, allocated cost = Σ the pieces' Purchase Value (the costing service's allocation),
    remaining cost = receipt value - allocated.

Shop Metal Stock
    The append-only movement ledger. Brought forward = Σ movements dated before From; closing =
    brought forward + the period's movements; the running balance is in date order (movement
    date, then posting order). Reversals are their own rows (``reverses_id``). Only physical
    pure-equivalent metal is in this ledger; money settlements are not.

Employee Sales
    By the Employee saved on each bill (not the current employee record): Unassigned when none.
    Billed By (the user who saved the bill) is separate. A bill counts once; items removed from
    a bill by an edit are counted apart. Gross profit only for ``sale:view_cost`` and only on
    bills whose every item has a known, reliable cost (the Profit & Loss rule)."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.list_query import SortParams, ilike, order_for
from app.common.money import money
from app.modules.branches import service as branches
from app.modules.inventory.models import Product
from app.modules.metal_stock.models import ShopMetalMovement as M
from app.modules.old_silver.models import CANCELLED, MELTING, PROCESSED, RECEIPT, OldSilverBatch, OldSilverBatchLine
from app.rbac.models import User
from app.modules.reports.schemas import (
    BatchRow, EmployeeSalesReport, EmployeeSalesRow, ExchangeRegisterRow, MetalMovementRow, MetalReport,
    OldSilverRegister, OldSilverSummary, Period,
)
from app.modules.sales.models import (
    ACTIVE as SALE_ACTIVE, OS_IN_TRANSIT, OS_LOST, OS_PROCESSED, OS_PROCESSING, OS_RECEIVED, OS_RESTOCKED, OldSilverItem, Sale, SaleItem,
)

_ZERO = Decimal("0")
_WQ = Decimal("0.001")
PROCESS_LABEL = {OS_RECEIVED: "Awaiting processing", OS_PROCESSING: "Processing pending", OS_PROCESSED: "Processed",
                 OS_RESTOCKED: "Back in stock (our product)", OS_IN_TRANSIT: "On the way to another branch",
                 OS_LOST: "Lost on the way to another branch"}


def _w(v) -> Decimal:
    return Decimal(v or 0).quantize(_WQ)


# ================================================================= Old Silver Register
async def old_silver_register(session: AsyncSession, p: Period, *, cost: bool, kind: str | None = None,
                              status: str | None = None, search: str | None = None, page: int = 1,
                              page_size: int = 50, sort: SortParams | None = None) -> OldSilverRegister:
    """``kind``: "own" or "other"; ``status``: an exchange item status."""
    X, L, B = OldSilverItem, OldSilverBatchLine, OldSilverBatch
    base = [Sale.is_deleted.is_(False), await branches.shown(session, Sale.branch_id), Sale.status == SALE_ACTIVE, Sale.bill_date >= p.date_from,
            Sale.bill_date <= p.date_to, X.status.in_(tuple(PROCESS_LABEL))]
    s, c = func.sum, func.coalesce
    agg = {r[0]: r for r in (await session.execute(
        select(X.own_product, func.count(X.id), c(s(X.gross_wt), 0), c(s(X.net_wt), 0), c(s(X.pure_wt), 0),
               c(s(X.value), 0)).join(Sale, X.sale_id == Sale.id).where(*base).group_by(X.own_product))).all()}
    by_status = {r[0]: r for r in (await session.execute(
        select(X.status, func.count(X.id), c(s(X.gross_wt), 0), c(s(X.pure_wt), 0))
        .join(Sale, X.sale_id == Sale.id).where(*base, X.own_product.is_(False)).group_by(X.status))).all()}
    where = list(base)
    if kind:
        where.append(X.own_product.is_(kind == "own"))
    if status:
        where.append(X.status == status)
    if search and search.strip():
        where.append(or_(ilike(Sale.bill_no, search), ilike(Sale.party_name, search), ilike(X.category_name, search)))
    total = (await session.execute(select(func.count(X.id)).join(Sale, X.sale_id == Sale.id).where(*where))).scalar_one()
    rows = (await session.execute(
        select(X, Sale.bill_no, Sale.bill_date, Sale.party_name, B.batch_no, B.kind, Product.tag_number)
        .join(Sale, X.sale_id == Sale.id)
        .outerjoin(L, and_(L.old_silver_item_id == X.id, L.is_active.is_(True)))
        .outerjoin(B, and_(L.batch_id == B.id, B.status != CANCELLED))
        .outerjoin(Product, X.product_id == Product.id)
        .where(*where).order_by(*order_for(sort, {
            "date": Sale.bill_date, "bill": Sale.bill_no, "cust": Sale.party_name,
            "kind": case((X.own_product.is_(True), literal("Our product")), else_=literal("Other old silver")),
            "tag": Product.tag_number, "cat": X.category_name, "gw": X.gross_wt, "lw": X.less_wt, "nw": X.net_wt,
            "pur": X.purity_pct, "pw": X.pure_wt, "val": X.value if cost else None,
            "st": case(PROCESS_LABEL, value=X.status, else_=X.status), "ref": B.batch_no,
        }, [Sale.bill_date, Sale.id, X.line_no], [X.id])).limit(page_size).offset((page - 1) * page_size)
    )).all()
    items = [ExchangeRegisterRow(
        id=x.id, sale_id=x.sale_id, bill_no=no, bill_date=bd, customer=party, own_product=x.own_product,
        tag_number=tag or "", category=x.category_name, gross_wt=_w(x.gross_wt), less_wt=_w(x.less_wt),
        net_wt=_w(x.net_wt), purity_pct=x.purity_pct, pure_wt=_w(x.pure_wt), value=money(x.value) if cost else None,
        status=PROCESS_LABEL.get(x.status, x.status), reference=bno or "",
        reference_kind={MELTING: "Melting", RECEIPT: "Old Silver Receipt"}.get(bk, ""))
        for x, no, bd, party, bno, bk, tag in rows]
    receipts, meltings = await _batches(session, p, cost)

    def g(own: bool, i: int):
        r = agg.get(own)
        return r[i] if r else 0

    def st(code: str, i: int):
        r = by_status.get(code)
        return r[i] if r else 0
    live_melt = [m for m in meltings if m.status == PROCESSED]
    summary = OldSilverSummary(
        items=int(g(False, 1)) + int(g(True, 1)), gross_wt=_w(Decimal(g(False, 2)) + Decimal(g(True, 2))),
        net_wt=_w(Decimal(g(False, 3)) + Decimal(g(True, 3))), pure_wt=_w(Decimal(g(False, 4)) + Decimal(g(True, 4))),
        value=money(Decimal(g(False, 5)) + Decimal(g(True, 5))) if cost else None,
        own_items=int(g(True, 1)), own_gross_wt=_w(g(True, 2)), other_items=int(g(False, 1)),
        other_gross_wt=_w(g(False, 2)), awaiting_items=int(st(OS_RECEIVED, 1)), awaiting_gross_wt=_w(st(OS_RECEIVED, 2)),
        pending_items=int(st(OS_PROCESSING, 1)), pending_gross_wt=_w(st(OS_PROCESSING, 2)),
        processed_items=int(st(OS_PROCESSED, 1)), processed_gross_wt=_w(st(OS_PROCESSED, 2)),
        receipts=sum(1 for r in receipts if r.status != CANCELLED),
        receipt_gross_wt=_w(sum((r.gross_wt for r in receipts if r.status != CANCELLED), _ZERO)),
        meltings_completed=len(live_melt), melting_input_wt=_w(sum((m.gross_wt for m in live_melt), _ZERO)),
        recovered_pure_wt=_w(sum((m.recovered_pure_wt or _ZERO for m in live_melt), _ZERO)),
        melting_loss_wt=_w(sum((m.loss_wt or _ZERO for m in live_melt), _ZERO)))
    return OldSilverRegister(period=p, summary=summary, items=items, total=int(total), receipts=receipts,
                             meltings=meltings)


async def _batches(session: AsyncSession, p: Period, cost: bool) -> tuple[list[BatchRow], list[BatchRow]]:
    B, L = OldSilverBatch, OldSilverBatchLine
    batches = list((await session.execute(
        select(B).where(await branches.shown(session, B.branch_id), B.batch_date >= p.date_from, B.batch_date <= p.date_to).order_by(B.batch_date, B.id)
    )).unique().scalars())
    ids = [b.id for b in batches]
    pieces = {}
    if ids:
        for bid, ln_id, closed, gross, n, tg, pv in (await session.execute(
                select(L.batch_id, L.id, L.closed, L.gross_wt, func.count(Product.id),
                       func.coalesce(func.sum(Product.gross_wt), 0), func.coalesce(func.sum(Product.purchase_value), 0))
                .outerjoin(Product, and_(Product.old_silver_line_id == L.id, Product.is_deleted.is_(False)))
                .where(L.batch_id.in_(ids), L.is_active.is_(True)).group_by(L.batch_id, L.id, L.closed, L.gross_wt))).all():
            a = pieces.setdefault(bid, [0, _ZERO, _ZERO, _ZERO])
            a[0] += int(n)
            a[1] += Decimal(tg or 0)
            a[2] += _ZERO if closed else max(Decimal(gross or 0) - Decimal(tg or 0), _ZERO)
            a[3] += Decimal(pv or 0)
        bills = {}
        for bid, no in (await session.execute(
                select(L.batch_id, L.bill_no).where(L.batch_id.in_(ids), L.is_active.is_(True))
                .group_by(L.batch_id, L.bill_no).order_by(L.batch_id, L.bill_no))).all():
            bills.setdefault(bid, []).append(no)
        users = dict((await session.execute(select(User.id, User.full_name))).all())
    receipts, meltings = [], []
    for b in batches:
        a = pieces.get(b.id, [0, _ZERO, _ZERO, _ZERO])
        row = BatchRow(
            id=b.id, batch_no=b.batch_no, kind=b.kind, date=b.batch_date, status=b.status,
            bills=", ".join(bills.get(b.id, [])), items=b.item_count, gross_wt=_w(b.gross_wt), net_wt=_w(b.net_wt),
            pure_wt=_w(b.pure_wt), value=money(b.value) if cost else None, tagged_pieces=a[0], tagged_wt=_w(a[1]),
            pending_wt=_w(a[2]) if b.kind == RECEIPT and b.status != CANCELLED else _w(0),
            allocated_cost=money(a[3]) if cost and b.kind == RECEIPT else None,
            remaining_cost=money(Decimal(b.value or 0) - a[3]) if cost and b.kind == RECEIPT and b.status != CANCELLED
            else None, melting_pct=b.melting_pct, recovered_pure_wt=_w(b.recovered_pure_wt) if b.recovered_pure_wt is not None
            else None, loss_wt=_w(b.loss_wt) if b.loss_wt is not None else None,
            processed_by=users.get(b.processed_by, "") if b.processed_by else "")
        (receipts if b.kind == RECEIPT else meltings).append(row)
    return receipts, meltings


# ================================================================= Shop Metal Stock movements
SOURCE_LABELS = {"opening": "Opening stock", "adjustment": "Adjustment", "melting": "Melting recovered",
                 "dealer_transaction": "Dealer Transaction metal", "transfer_out": "Sent to another branch",
                 "transfer_in": "Received from another branch"}
OWN_ENTRIES, BETWEEN = ("opening", "adjustment"), ("transfer_out", "transfer_in")


async def metal_report(session: AsyncSession, p: Period, *, source: str | None = None, page: int = 1,
                       page_size: int = 50, sort: SortParams | None = None) -> MetalReport:
    c = func.coalesce
    here = await branches.shown(session, M.branch_id)
    bf = _w((await session.execute(select(c(func.sum(M.pure_wt), 0)).where(here, M.movement_date < p.date_from))).scalar_one())
    period = [here, M.movement_date >= p.date_from, M.movement_date <= p.date_to]
    traded = M.source_type.notin_((*OWN_ENTRIES, *BETWEEN))
    got, out, adj, moved, n = (await session.execute(select(
        c(func.sum(case((and_(M.pure_wt > 0, traded), M.pure_wt), else_=0)), 0),
        c(func.sum(case((and_(M.pure_wt < 0, traded), -M.pure_wt), else_=0)), 0),
        c(func.sum(case((M.source_type.in_(OWN_ENTRIES), M.pure_wt), else_=0)), 0),
        c(func.sum(case((M.source_type.in_(BETWEEN), M.pure_wt), else_=0)), 0), func.count(M.id))
        .where(*period))).one()
    closing = _w(bf + Decimal(got) - Decimal(out) + Decimal(adj) + Decimal(moved))
    current = _w((await session.execute(select(c(func.sum(M.pure_wt), 0)).where(here))).scalar_one())
    running = (bf + func.sum(M.pure_wt).over(order_by=(M.movement_date, M.id))).label("running")
    inner = select(M, running).where(*period).subquery()
    where = [inner.c.source_type == source] if source else []
    total = (await session.execute(select(func.count()).select_from(inner).where(*where))).scalar_one()
    rows = (await session.execute(
        select(inner, User.full_name, User.username).outerjoin(User, User.id == inner.c.created_by).where(*where)
        .order_by(*order_for(sort, {   # the running balance is computed in posting order above, never re-sorted
            "date": inner.c.movement_date, "src": inner.c.source_type,
            "mv": case(SOURCE_LABELS, value=inner.c.source_type, else_=inner.c.source_type),
            "ref": inner.c.reference, "gw": inner.c.gross_wt, "pur": inner.c.purity_pct,
            "in": case((inner.c.pure_wt > 0, inner.c.pure_wt)), "out": case((inner.c.pure_wt < 0, -inner.c.pure_wt)),
            "run": inner.c.running, "user": func.coalesce(func.nullif(User.full_name, ""), User.username),
            "rem": inner.c.reason,
        }, [inner.c.movement_date], [inner.c.id])).limit(page_size).offset((page - 1) * page_size))).all()
    items = [MetalMovementRow(
        id=r.id, date=r.movement_date, source=r.source_type,
        movement=("Reversal: " if r.reverses_id else "") + SOURCE_LABELS.get(r.source_type, r.source_type),
        reference=r.reference, gross_wt=_w(r.gross_wt) if r.gross_wt is not None else None, purity_pct=r.purity_pct,
        pure_in=_w(r.pure_wt) if r.pure_wt > 0 else _w(0), pure_out=_w(-r.pure_wt) if r.pure_wt < 0 else _w(0),
        running=_w(r.running), user=r.full_name or r.username or "", remarks=r.reason or "",
        is_reversal=r.reverses_id is not None) for r in rows]
    return MetalReport(period=p, brought_forward=bf, metal_in=_w(got), metal_out=_w(out), adjustments=_w(adj), transfers=_w(moved),
                       closing=closing, current=current, movements=int(n), items=items, total=int(total))


# ================================================================= Employee Sales
async def employee_sales(session: AsyncSession, p: Period, where: list, *, cost: bool,
                         bad_ids: set[int]) -> EmployeeSalesReport:
    """``where``: the Sales report bill filters (``details.sale_filters``); ``bad_ids``: bills whose
    cost is unknown or unreliable (Profit & Loss rule), left out of gross profit. ``by_branch``: the same employees at each
    branch, when several are shown together."""
    rows, tot = await _employee_rows(session, where, cost, bad_ids)
    by_branch = []
    if len(here := await branches.seen(session)) > 1:
        names = await branches.names(session)
        for branch_id in here:
            part, _ = await _employee_rows(session, [*where, Sale.branch_id == branch_id], cost, bad_ids)
            by_branch += [r.model_copy(update={"branch": names.get(branch_id, "")}) for r in part]
        by_branch.sort(key=lambda r: r.employee)
    return EmployeeSalesReport(period=p, rows=rows, totals=tot, can_view_cost=cost, incomplete_bills=len(bad_ids), by_branch=by_branch)


async def _employee_rows(session: AsyncSession, where: list, cost: bool, bad_ids: set[int]) -> tuple[list[EmployeeSalesRow], EmployeeSalesRow]:
    s, c = func.sum, func.coalesce
    key = (Sale.employee_id, Sale.employee_name)
    bills = (await session.execute(
        select(*key, func.count(Sale.id), c(s(Sale.subtotal), 0), c(s(Sale.line_discount + Sale.bill_discount), 0),
               c(s(Sale.taxable_value), 0), c(s(Sale.bill_total), 0)).where(*where).group_by(*key))).all()
    pure = SaleItem.net_wt * func.coalesce(SaleItem.purity, 0) / 100
    items = {(r[0], r[1]): r for r in (await session.execute(
        select(*key, c(s(case((SaleItem.is_active.is_(True), 1), else_=0)), 0),
               c(s(case((SaleItem.is_active.is_(True), SaleItem.gross_wt), else_=0)), 0),
               c(s(case((SaleItem.is_active.is_(True), pure), else_=0)), 0),
               c(s(case((SaleItem.is_active.is_(False), 1), else_=0)), 0))
        .join(Sale, SaleItem.sale_id == Sale.id).where(*where).group_by(*key))).all()}
    gp = {}
    if cost:
        known = [*where, Sale.id.not_in(bad_ids)] if bad_ids else list(where)
        gp = {(r[0], r[1]): r for r in (await session.execute(
            select(*key, func.count(Sale.id), c(s(Sale.taxable_value), 0), c(s(Sale.purchase_value + Sale.gst_cost), 0))
            .where(*known).group_by(*key))).all()}
    rows = []
    for eid, name, n, sub, disc, tx, bt in bills:
        it = items.get((eid, name))
        g = gp.get((eid, name))
        rows.append(EmployeeSalesRow(
            employee_id=eid, employee=name or "Unassigned" if eid or name else "Unassigned", bills=int(n),
            items=int(it[2]) if it else 0, gross_sales=money(sub), discount=money(disc), net_sales=money(tx),
            bill_total=money(bt), average_bill=money(Decimal(tx) / n if n else 0),
            gross_wt=_w(it[3]) if it else _w(0), pure_wt=_w(it[4]) if it else _w(0),
            removed_items=int(it[5]) if it else 0,
            known_cost_bills=int(g[2]) if g else (0 if cost else None),
            gross_profit=money(Decimal(g[3]) - Decimal(g[4])) if g else (money(0) if cost else None)))
    rows.sort(key=lambda r: (-r.net_sales, r.employee))
    tot = EmployeeSalesRow(
        employee_id=None, employee="Total", bills=sum(r.bills for r in rows), items=sum(r.items for r in rows),
        gross_sales=money(sum((r.gross_sales for r in rows), _ZERO)), discount=money(sum((r.discount for r in rows), _ZERO)),
        net_sales=money(sum((r.net_sales for r in rows), _ZERO)), bill_total=money(sum((r.bill_total for r in rows), _ZERO)),
        average_bill=money(0), gross_wt=_w(sum((r.gross_wt for r in rows), _ZERO)),
        pure_wt=_w(sum((r.pure_wt for r in rows), _ZERO)), removed_items=sum(r.removed_items for r in rows),
        known_cost_bills=sum(r.known_cost_bills or 0 for r in rows) if cost else None,
        gross_profit=money(sum((r.gross_profit or _ZERO for r in rows), _ZERO)) if cost else None)
    tot.average_bill = money(tot.net_sales / tot.bills if tot.bills else 0)
    return rows, tot
