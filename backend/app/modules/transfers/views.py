"""Stock Transfer: the lists, one transfer, the challan and the comparison Admin sees. Read-only."""
import datetime as dt
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.list_query import SortParams, ilike, order_for
from app.common.money import money
from app.core.exceptions import ConflictError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.branches.schemas import BranchName
from app.modules.cash_book import transfers as cash_transfers
from app.modules.dealers.ledger import DealerLedgerEntry
from app.modules.inventory import models as inv
from app.modules.inventory.models import Product
from app.modules.purchase_returns.queries import returned_untagged, untagged_consumers
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem
from app.modules.sales.models import OldSilverItem
from app.modules.sales.service import user_names
from app.modules.transfers import balances, loss, service
from app.modules.transfers.balances import w3
from app.modules.transfers.models import (
    CALLED_BACK,
    CANCELLED,
    COMPLETED,
    DIFFERENCE,
    DRAFT,
    IN_TRANSIT,
    NOT_SENT,
    OLD_SILVER,
    ON_THE_WAY,
    PIECE,
    RECEIVED,
    REOPENED,
    REPAIR,
    REQUESTED,
    RETURNED,
    SETTLED,
    WRITE_OFF_REVERSED,
    WRITTEN_OFF,
    StockTransfer,
    StockTransferEvent,
    StockTransferLine,
)
from app.modules.transfers.schemas import (
    ChallanOut,
    CheckOut,
    CheckRow,
    EventOut,
    GoodsTotal,
    MoneyTotal,
    TransferLineOut,
    TransferOut,
    TransferPage,
    TransferRow,
    Waiting,
)

_ZERO = Decimal("0")
T, L, E = StockTransfer, StockTransferLine, StockTransferEvent
TO_SEND, THE_WAY, TO_RECEIVE, DIFFERENCES, ALL = "to_send", "on_the_way", "to_receive", "differences", "all"
TABS = (TO_SEND, THE_WAY, TO_RECEIVE, DIFFERENCES, ALL)

_LEFT = or_(L.sent_pcs - L.received_pcs - L.returned_pcs - L.written_off_pcs > 0,
            func.round(L.sent_wt - L.received_wt - L.returned_wt - L.written_off_wt - L.difference_wt, 3) > 0)
# Something of the transfer arrived or came back, and something is still missing.
_PARTLY = and_(T.status.in_(ON_THE_WAY), exists().where(L.transfer_id == T.id, L.status == IN_TRANSIT, _LEFT), exists().where(
    L.transfer_id == T.id, L.status != CANCELLED, or_(L.received_pcs > 0, L.received_wt > 0, L.returned_pcs > 0, L.returned_wt > 0)))


def _arriving(here: tuple[int, ...]):
    """Sent to these branches: what can be received now. The small numbers count only this, not what was only asked for."""
    return and_(T.to_branch_id.in_(here), T.status == IN_TRANSIT)


def _tab(tab: str, here: tuple[int, ...]):
    if tab == TO_SEND:                                  # what this branch prepares: its drafts, and what another branch asked for
        return and_(T.from_branch_id.in_(here), T.status.in_((REQUESTED, DRAFT)))
    if tab == THE_WAY:
        return and_(T.from_branch_id.in_(here), T.status.in_(ON_THE_WAY))
    if tab == TO_RECEIVE:
        return or_(_arriving(here), and_(T.to_branch_id.in_(here), T.status.in_((REQUESTED, DRAFT)), T.request_note != ""))
    if tab == DIFFERENCES:
        return and_(service.of_branches(here), _PARTLY)
    return service.of_branches(here)


def _late(today: dt.date, transfer_date: dt.date | None, alert_days: int, status: str) -> tuple[int | None, bool]:
    days = (today - transfer_date).days if transfer_date and status in ON_THE_WAY else None
    return days, days is not None and days >= alert_days


async def waiting(session: AsyncSession, *, goods: bool, cash: bool) -> Waiting:
    """``goods``, ``cash``: what the person may see."""
    here = await branches.seen(session)
    counted = (_tab(TO_SEND, here), _arriving(here), _tab(THE_WAY, here), _tab(DIFFERENCES, here))
    row = (await session.execute(select(*(func.count(case((what, T.id))) for what in counted)).select_from(T)
                                 .where(service.of_branches(here), T.status.not_in((COMPLETED, CANCELLED))))).one()
    today = business_today()
    late = sum(_late(today, day, days, status)[1] for day, days, status in (await session.execute(
        select(T.transfer_date, Branch.transit_alert_days, T.status).join(Branch, Branch.id == T.from_branch_id)
        .where(service.of_branches(here), T.status.in_(ON_THE_WAY)))).all())
    every = (await session.execute(select(Branch).where(Branch.is_deleted.is_(False)).order_by(Branch.sort_order, Branch.number_code))).scalars()
    counts = dict(to_send=row[0], to_receive=row[1], on_the_way=row[2], differences=row[3], late=late) if goods else {}
    return Waiting(**counts, cash_to_receive=await cash_transfers.to_receive(session) if cash else 0,
                   branches=[BranchName(id=b.id, name=b.name, status=branches.status(b)) for b in every])


async def page(session: AsyncSession, *, tab: str, search: str | None, sort: SortParams | None, number: int, size: int) -> TransferPage:
    here = await branches.seen(session)
    where = [_tab(tab, here)]
    if search and search.strip():
        where.append(or_(ilike(T.transfer_no, search), T.id.in_(select(L.transfer_id).where(L.status != CANCELLED, or_(
            ilike(L.tag_number, search), ilike(L.purchase_ref, search), ilike(L.item_name, search))))))
    sums = select(
        L.transfer_id, func.sum(L.sent_pcs).label("pcs"), func.sum(L.gross_wt).label("gross"),
        func.sum(L.sent_pcs - L.received_pcs - L.returned_pcs - L.written_off_pcs).label("left_pcs"),
        func.sum(L.sent_wt - L.received_wt - L.returned_wt - L.written_off_wt - L.difference_wt).label("left_wt"),
    ).where(L.status != CANCELLED).group_by(L.transfer_id).subquery()
    frm, to = Branch.__table__.alias("frm"), Branch.__table__.alias("dest")
    pcs, gross = func.coalesce(sums.c.pcs, 0), func.coalesce(sums.c.gross, 0)
    order = order_for(sort, {"transfer_no": T.transfer_no, "status": T.status, "from_branch": frm.c.name, "to_branch": to.c.name,
                             "transfer_date": T.transfer_date, "created_at": T.created_at, "pieces": pcs, "gross_wt": gross},
                      [T.id.desc()], [T.id.desc()])
    total = (await session.execute(select(func.count()).select_from(T).where(*where))).scalar_one()
    rows = (await session.execute(
        select(T.id, T.transfer_no, T.status, T.from_branch_id, frm.c.name, frm.c.transit_alert_days, T.to_branch_id, to.c.name, T.transfer_date,
               T.created_at, T.request_note, pcs, gross, func.coalesce(sums.c.left_pcs, 0), func.coalesce(sums.c.left_wt, 0))
        .join(frm, frm.c.id == T.from_branch_id).join(to, to.c.id == T.to_branch_id).outerjoin(sums, sums.c.transfer_id == T.id)
        .where(*where).order_by(*order).limit(size).offset((number - 1) * size))).all()
    today, items = business_today(), []
    for i, no, status, f, f_name, alert, t, t_name, day, created, note, p, g, lp, lw in rows:
        days, late = _late(today, day, alert, status)
        sent = status in ON_THE_WAY
        items.append(TransferRow(id=i, transfer_no=no, status=status, from_branch_id=f, from_branch=f_name, to_branch_id=t, to_branch=t_name,
                                 transfer_date=day, created_at=created, request_note=note, pieces=p, gross_wt=w3(g), left_pcs=lp if sent else 0,
                                 left_wt=w3(lw) if sent else _ZERO, days=days, late=late))
    return TransferPage(items=items, total=total, page=number, page_size=size)


def _line_out(ln: L, *, cost: bool) -> TransferLineOut:
    values = {c.key: getattr(ln, c.key) for c in L.__table__.columns if c.key not in ("transfer_id", "product_id", "cost_as_sent")}
    return TransferLineOut(**values, cost_as_sent=ln.cost_as_sent if cost else None, left_pcs=ln.left_pcs, left_wt=ln.left_wt,
                           difference_allowed=service.allowed(ln.sent_wt) if ln.kind != PIECE else _ZERO,
                           can_accept_difference=ln.status == IN_TRANSIT and loss.is_difference(ln))


async def detail(session: AsyncSession, transfer_id: int, *, cost: bool) -> TransferOut:
    t = await service.load(session, transfer_id)
    names = {b.id: b for b in (await session.execute(select(Branch))).scalars()}
    lines = {ln.id: ln for ln in t.lines}
    events = list((await session.execute(select(E).where(E.transfer_id == t.id).order_by(E.event_no, E.part_no))).scalars())
    people = await user_names(session, {e.created_by for e in events})
    undone = {e.reverses_id for e in events if e.reverses_id}
    active = t.active_lines
    sent = t.status in ON_THE_WAY
    days, late = _late(business_today(), t.transfer_date, names[t.from_branch_id].transit_alert_days, t.status)
    return TransferOut(
        id=t.id, transfer_no=t.transfer_no, status=t.status, from_branch_id=t.from_branch_id, from_branch=names[t.from_branch_id].name,
        to_branch_id=t.to_branch_id, to_branch=names[t.to_branch_id].name, transfer_date=t.transfer_date, created_at=t.created_at,
        request_note=t.request_note, pieces=sum(ln.sent_pcs for ln in active), gross_wt=w3(sum((w3(ln.gross_wt) for ln in active), _ZERO)),
        left_pcs=sum(ln.left_pcs for ln in active) if sent else 0, left_wt=sum((ln.left_wt for ln in active), _ZERO) if sent else _ZERO,
        days=days, late=late, version=t.version, carried_by=t.carried_by, vehicle_no=t.vehicle_no, remark=t.remark,
        cancel_reason=t.cancel_reason, called_back=any(e.kind == CALLED_BACK for e in events), lines=[_line_out(ln, cost=cost) for ln in active],
        events=[EventOut(id=e.id, event_no=e.event_no, kind=e.kind, event_date=e.event_date, created_at=e.created_at,
                         branch=names[e.branch_id].name, by=people.get(e.created_by, ""), line_no=lines[e.line_id].line_no if e.line_id else None,
                         item=(f"{lines[e.line_id].item_name} {lines[e.line_id].tag_number}".strip() if e.line_id else ""), pieces=e.pieces,
                         weight=w3(e.weight), measured_wt=e.measured_wt, cost_value=e.cost_value if cost else None, reason=e.reason,
                         expense_id=e.expense_id, reversed=e.id in undone) for e in events])


async def challan(session: AsyncSession, transfer_id: int) -> ChallanOut:
    """The saved paper. It is refused when it is not the one that was saved at the dispatch."""
    t = await service.load(session, transfer_id)
    if t.challan is None:
        raise ConflictError("There is no challan before the goods are dispatched.")
    if service.checksum(t.challan) != t.challan_sha256:
        raise ConflictError(f"The saved challan of {t.transfer_no} was changed outside the ERP. It is not printed.")
    return ChallanOut(challan=t.challan, status=t.status)


# ------------------------------------------------------------------ the comparison
async def check(session: AsyncSession) -> CheckOut:
    """All branches + on the way + tagged + returned + lost + difference = purchased, for every line that was ever sent, and what each
    transfer says against its steps and the state of its goods (approved design: the daily comparison)."""
    problems: list[CheckRow] = []
    transfers = {t.id: t for t in (await session.execute(select(T).where(T.status.not_in(NOT_SENT)).order_by(T.id))).scalars()}
    await _check_lines(session, transfers, problems)
    n = await _check_purchases(session, problems)
    await _check_goods(session, transfers, problems)
    ledger = (await session.execute(select(DealerLedgerEntry.id).where(or_(
        DealerLedgerEntry.source_type == "transfer", DealerLedgerEntry.source_type == "stock_transfer")).limit(20))).scalars().all()
    problems += [CheckRow(check="Dealer ledger", problem=f"Entry {i} comes from a transfer.") for i in ledger]
    goods, cash = await _check_totals(session, transfers, problems), await _check_money(session, problems)
    return CheckOut(checked_at=dt.datetime.now(dt.timezone.utc), goods=goods, money=cash, lines=n, transfers=len(transfers), problems=problems)


async def _check_lines(session: AsyncSession, transfers: dict[int, T], problems: list[CheckRow]) -> None:
    sums: dict[int, dict[str, list]] = defaultdict(lambda: defaultdict(lambda: [0, _ZERO]))
    settled: dict[int, int] = defaultdict(int)
    for line_id, kind, pcs, grams, n in (await session.execute(select(E.line_id, E.kind, func.sum(E.pieces), func.sum(E.weight), func.count())
                                                               .where(E.line_id.is_not(None)).group_by(E.line_id, E.kind))).all():
        sums[line_id][kind] = [int(pcs or 0), w3(grams)]
        settled[line_id] += n if kind == SETTLED else -n if kind == REOPENED else 0
    for t in transfers.values():
        for ln in t.active_lines:
            s = sums[ln.id]
            lost = [s[WRITTEN_OFF][i] - s[WRITE_OFF_REVERSED][i] for i in (0, 1)]
            if ln.kind == REPAIR:
                lost = [1, w3(ln.sent_wt)] if settled[ln.id] > 0 else [0, _ZERO]
            steps = (tuple(s[RECEIVED]), tuple(s[RETURNED]), tuple(lost), s[DIFFERENCE][1])
            saved = ((ln.received_pcs, w3(ln.received_wt)), (ln.returned_pcs, w3(ln.returned_wt)), (ln.written_off_pcs, w3(ln.written_off_wt)),
                     w3(ln.difference_wt))
            if steps != saved:
                problems.append(CheckRow(check="Steps", transfer_no=t.transfer_no, purchase_ref=ln.purchase_ref,
                                         problem=f"Line {ln.line_no} does not equal the sum of its steps."))


async def _check_purchases(session: AsyncSession, problems: list[CheckRow]) -> int:
    lines = list((await session.execute(
        select(PurchaseItem).join(Purchase, PurchaseItem.purchase_id == Purchase.id)
        .where(PurchaseItem.id.in_(select(L.purchase_item_id).where(L.status.in_((IN_TRANSIT, COMPLETED)), L.purchase_item_id.is_not(None))),
               Purchase.status == STATUS_POSTED, PurchaseItem.is_deleted.is_(False)).order_by(PurchaseItem.id))).unique().scalars())
    if not lines:
        return 0
    refs = dict((await session.execute(select(Purchase.id, Purchase.receipt_no).where(Purchase.id.in_({ln.purchase_id for ln in lines})))).all())
    moves, whole = await balances.moved(session, [ln.id for ln in lines]), await balances.line_use(session, lines)
    names = {b.id: b.name for b in (await session.execute(select(Branch))).scalars()}
    here = {b: await balances.line_use(session, lines, branch_id=b) for b in names}
    returned = await returned_untagged(session, [ln.id for ln in lines])
    costs = dict((await session.execute(select(Product.purchase_item_id, func.sum(Product.purchase_value)).where(
        Product.purchase_item_id.in_([ln.id for ln in lines]), Product.is_deleted.is_(False)).group_by(Product.purchase_item_id))).all())
    for ln in lines:
        def say(what: str, problem: str) -> None:
            problems.append(CheckRow(check=what, purchase_ref=refs[ln.purchase_id], problem=f"Line {ln.line_no}: {problem}"))
        w, m, by_weight = whole[ln.id], moves.get(ln.id, balances.Moved()), balances.weighted(ln)
        pcs = sum(h[ln.id].pending_qty for h in here.values()) + m.way[0]
        grams = sum((h[ln.id].pending_g for h in here.values()), _ZERO) + (w3(m.way[1]) if by_weight else _ZERO)
        if (pcs, w3(grams)) != (w.pending_qty, w.pending_g):
            say("Quantity", f"all branches and on the way have {pcs} pieces, {grams:.3f} g, but {w.pending_qty} pieces, {w.pending_g:.3f} g "
                            "are not tagged, returned or lost.")
        for b, h in here.items():
            if h[ln.id].pending_qty < 0 or h[ln.id].pending_g < 0:
                say("Below zero", f"{names[b]} has {h[ln.id].pending_qty} pieces, {h[ln.id].pending_g:.3f} g.")
        used = money(costs.get(ln.id)) + sum((money(v) for *_, v in await untagged_consumers(session, ln.id) if v is not None), _ZERO)
        parts = w.tagged_qty + returned.get(ln.id, (0, _ZERO))[0] + 1
        if used > money(ln.sub_total) + Decimal("0.01") * parts:
            say("Cost", f"its pieces, returns and losses cost {used:,.2f}, more than the line ({money(ln.sub_total):,.2f}).")
    return len(lines)


async def _check_totals(session: AsyncSession, transfers: dict[int, T], problems: list[CheckRow]) -> list[GoodsTotal]:
    """Pieces, weight and cost: every branch + on the way + written off = the shop. What is away comes from the transfers."""
    P, n = Product, func.count(Product.id)
    sums = (n, func.coalesce(func.sum(P.gross_wt), 0), func.coalesce(func.sum(P.purchase_value), 0))
    shop = (await session.execute(select(*sums).where(P.is_deleted.is_(False), P.status.in_((inv.IN_STOCK, inv.IN_TRANSIT, inv.LOST))))).one()
    held = {r[0]: r[1:] for r in (await session.execute(select(P.branch_id, *sums).where(P.is_deleted.is_(False), P.status == inv.IN_STOCK)
                                                        .group_by(P.branch_id))).all()}
    lines = [ln for t in transfers.values() for ln in t.active_lines if ln.kind == PIECE]
    parts = [(b.name, held.get(b.id, (0, 0, 0))) for b in (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))
                                                                                 .order_by(Branch.sort_order, Branch.id))).scalars()]
    for place, ids in (("On the way", [ln.product_id for ln in lines if ln.left_pcs]), ("Written off", [ln.product_id for ln in lines if ln.written_off_pcs])):
        parts.append((place, (await session.execute(select(*sums).where(P.id.in_(ids)))).one()))
    for i, what in enumerate(("pieces", "weight", "cost")):
        if sum((Decimal(p[i] or 0) for _, p in parts), _ZERO) != Decimal(shop[i] or 0):
            problems.append(CheckRow(check="Total", problem=f"The {what} of all branches, on the way and written off is not the {what} of the shop."))
    return [GoodsTotal(place=name, pieces=int(p[0]), gross_wt=w3(p[1])) for name, p in parts if p[0] or name not in ("On the way", "Written off")]


async def _check_money(session: AsyncSession, problems: list[CheckRow]) -> list[MoneyTotal]:
    """For every payment mode: the Day Books of all branches together are the Day Book of the shop."""
    from app.modules.reports import daybook                     # the reports read the transfers
    from app.modules.reports.schemas import Period
    u = daybook.moves(Period(date_from=dt.date(2000, 1, 1), date_to=business_today()), daybook.SOURCES)
    known = (await session.execute(select(Branch.id).where(Branch.is_deleted.is_(False)))).scalars().all()
    net = u.c.money_in - u.c.money_out
    out = []
    for mode, ours, shop in (await session.execute(select(
            u.c.mode, func.sum(case((u.c.branch_id.in_(known), net), else_=0)), func.sum(net)).group_by(u.c.mode).order_by(u.c.mode))).all():
        out.append(MoneyTotal(mode=mode, branches=money(ours), shop=money(shop)))
        if out[-1].branches != out[-1].shop:
            problems.append(CheckRow(check="Money", problem=f"{mode}: the branches have {out[-1].branches:,.2f}, the shop {out[-1].shop:,.2f}."))
    return out


async def _check_goods(session: AsyncSession, transfers: dict[int, T], problems: list[CheckRow]) -> None:
    """What is in transit or lost is what the transfers say, no more and no less."""
    for kind, model, column, name in ((PIECE, Product, "product_id", Product.tag_number), (OLD_SILVER, OldSilverItem, "old_silver_item_id", OldSilverItem.id)):
        said: dict[int, str] = {}
        for t in transfers.values():
            for ln in t.active_lines:
                if ln.kind == kind and (ln.left_pcs or ln.written_off_pcs):
                    said[getattr(ln, column)] = inv.IN_TRANSIT if ln.left_pcs else inv.LOST
        for i, label, status in (await session.execute(select(model.id, name, model.status).where(
                or_(model.status.in_((inv.IN_TRANSIT, inv.LOST)), model.id.in_(said))))).all():
            if said.get(i) != status:
                problems.append(CheckRow(check="State", problem=f"{label if kind == PIECE else f'Old silver item {label}'} is "
                                                                f"{status.replace('_', ' ')}, but no transfer says so."))
