"""Collected for other branches, Paid for other branches (docs/INSTANCES_AND_BRANCHES.md §8). Read-only.

No ledger runs between two branches of one shop. This report compares the branch of each payment with the branch its bill,
order, chit or dealer document belongs to, and lists those that differ. Nothing is saved for it, and a Cash Transfer settles it
in the drawers.

* Money on a bill belongs to the branch of the bill; on an order to the branch that delivered it, before that to the branch that
  booked it; on a chit to the branch that enrolled it.
* A Dealer Transaction is divided over the documents it settled (its current version). Silver is shown in grams.
* Customer Balance is no money: it is in no branch's drawer.

The rows of the Day Book are read (``daybook.moves``), each module only for a person who may read it."""
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.common.list_query import SortParams, sort_items
from app.common.money import money
from app.modules.branches import service as branches
from app.modules.dealer_transactions.models import ACTIVE, RECEIVE, DealerTransaction, DealerTransactionAllocation
from app.modules.dealers.models import Dealer
from app.modules.orders.models import DELIVERED, ProductOrder
from app.modules.purchase_returns.models import PurchaseReturn
from app.modules.purchases.models import Purchase
from app.modules.reports import daybook
from app.modules.reports.schemas import AcrossPair, AcrossReport, AcrossRow, Period
from app.modules.sales.models import Sale
from app.modules.sales.pricing import w3
from app.modules.schemes.models import SchemeChit

_ZERO = Decimal("0")
COLLECTED, PAID = "collected", "paid"
_ON_A_DOCUMENT = (daybook.SALE, daybook.ORDER, daybook.ORDER_COST, daybook.SCHEME)
SOURCES = (*_ON_A_DOCUMENT, daybook.DEALER_TXN)


async def _money_rows(session: AsyncSession, p: Period, sources: list[str]) -> list[dict]:
    u = daybook.moves(p, sources)

    def of(column, model):
        return select(column).where(model.id == u.c.doc_id).correlate(u).scalar_subquery()
    O = ProductOrder
    owner = case((u.c.source == daybook.SALE, of(Sale.branch_id, Sale)), (u.c.source == daybook.SCHEME, of(SchemeChit.branch_id, SchemeChit)),
                 else_=of(case((O.status == DELIVERED, func.coalesce(O.delivery_branch_id, O.branch_id)), else_=O.branch_id), O)).label("of_id")
    return [dict(day=r.day, source=r.source, txn_type=r.txn_type, doc_no=r.doc_no or "", doc_id=r.doc_id, party=r.party or "", mode=r.mode,
                 way=COLLECTED if r.money_in else PAID, amount=money(r.money_in or r.money_out), grams=_ZERO, at_id=r.branch_id,
                 of_id=r.of_id, key=r.key)
            for r in (await session.execute(select(u, owner).where(u.c.branch_id != owner))).all()]


async def _dealer_rows(session: AsyncSession, p: Period) -> list[dict]:
    T, A, First = DealerTransaction, DealerTransactionAllocation, aliased(DealerTransaction)
    owner = func.coalesce(Purchase.branch_id, Sale.branch_id, PurchaseReturn.branch_id, First.branch_id)
    ref = func.coalesce(Purchase.receipt_no, Sale.bill_no, PurchaseReturn.return_no, First.txn_no)
    out = []
    for t, a, dealer, of_id, doc in (await session.execute(
            select(T, A, Dealer.name, owner, ref).join(T, and_(A.transaction_id == T.id, A.version == T.version))
            .join(Dealer, T.dealer_id == Dealer.id).outerjoin(Purchase, A.purchase_id == Purchase.id).outerjoin(Sale, A.sale_id == Sale.id)
            .outerjoin(PurchaseReturn, A.purchase_return_id == PurchaseReturn.id).outerjoin(First, A.gst_txn_id == First.id)
            .where(T.status == ACTIVE, T.is_deleted.is_(False), T.txn_date >= p.date_from, T.txn_date <= p.date_to, owner != T.branch_id)
            .order_by(T.txn_date, T.id, A.id))).unique().all():
        rate = a.conversion_rate or _ZERO
        amount = money(a.value_by_money + (a.metal_by_money * rate))
        grams = w3(a.metal_by_metal + (a.value_by_metal / rate if rate else _ZERO))
        if amount or grams:
            out.append(dict(day=t.txn_date, source=daybook.DEALER_TXN, txn_type=f"Dealer, for {doc}", doc_no=t.txn_no, doc_id=t.id, party=dealer,
                            mode="Silver" if grams and not amount else "Money and silver" if grams else "Money",
                            way=COLLECTED if t.direction == RECEIVE else PAID, amount=amount, grams=grams, at_id=t.branch_id, of_id=of_id,
                            key=f"n{a.id}"))
    return out


async def across(session: AsyncSession, p: Period, codes: set[str], *, way: str, search: str | None = None, page: int = 1,
                 page_size: int = 50, sort: SortParams | None = None) -> AcrossReport:
    """``way``: which of the two lists is paged; the pairs cover both."""
    here, places = await branches.seen(session), await branches.names(session)
    if not places:
        return AcrossReport(period=p, rows=[], total=0, amount=money(0), grams=w3(0), pairs=[], hidden_sources=[])
    readable = daybook.allowed_sources(codes)
    sources = [s for s in _ON_A_DOCUMENT if s in readable]
    rows = await _money_rows(session, p, sources) if sources else []
    if daybook.DEALER_TXN in readable:
        rows += await _dealer_rows(session, p)
    rows = [r for r in rows if r["at_id"] in here or r["of_id"] in here]
    sums: dict[tuple[int, int], dict] = defaultdict(lambda: {COLLECTED: _ZERO, PAID: _ZERO, "grams_in": _ZERO, "grams_out": _ZERO})
    for r in rows:
        s = sums[r["at_id"], r["of_id"]]
        s[r["way"]] += r["amount"]
        s["grams_in" if r["way"] == COLLECTED else "grams_out"] += r["grams"]
    name = lambda i: places.get(i, "")   # noqa: E731
    pairs = [AcrossPair(at=name(a), of=name(o), collected=money(s[COLLECTED]), paid=money(s[PAID]), net=money(s[COLLECTED] - s[PAID]),
                        grams_collected=w3(s["grams_in"]), grams_paid=w3(s["grams_out"])) for (a, o), s in sorted(sums.items())]
    closed = await daybook.not_opened(session, [(r["source"], r["doc_id"]) for r in rows])
    out = [AcrossRow(**{k: v for k, v in r.items() if k not in ("at_id", "of_id")}, at=name(r["at_id"]), of=name(r["of_id"]),
                     can_open=(r["source"], r["doc_id"]) not in closed) for r in rows if r["way"] == way]
    if search and (q := search.strip().casefold()):
        out = [r for r in out if q in r.doc_no.casefold() or q in r.party.casefold() or q in r.txn_type.casefold()]
    out.sort(key=lambda r: (r.day, r.key))
    out = sort_items(out, sort, {k: (lambda r, k=k: getattr(r, k)) for k in
                                 ("day", "txn_type", "doc_no", "party", "mode", "amount", "grams", "at", "of")})
    return AcrossReport(period=p, rows=out[(page - 1) * page_size: page * page_size], total=len(out),
                        amount=money(sum((r.amount for r in out), _ZERO)), grams=w3(sum((r.grams for r in out), _ZERO)), pairs=pairs,
                        hidden_sources=[daybook.SOURCES[s][0] for s in SOURCES if s not in readable])
