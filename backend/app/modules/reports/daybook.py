"""Day Book / daily money movement (Reporting Phase 2, owner 2026-12-19). Read-only.

Only money that actually moved, by the date it moved, from the rows the source modules already
record (one row per payment, nothing derived):

* Sales (``sale_payments`` by the event date): payments at billing and later collections
  (money in), refunds and exchange excess paid out (money out), an excess payout returned when a
  bill is cancelled (money in). Customer Balance is not money and is left out; so are old silver
  exchanged and the amount still due.
* Dealer Transactions (money rows of the **current version** of active transactions, by the
  transaction date): Receive is money in, Pay is money out. Metal rows, and metal bought or sold
  "with money" inside a settlement, are not money movements. Dealer sale bills and Purchase
  Returns are settled here, so the creation of a receivable is never money.
* Cash and Carry purchases (``purchase_payments`` of posted purchases, by the transaction date):
  money out. Credit purchases are paid through Dealer Transactions only, so nothing is counted
  twice.
* Product Orders (2026-12-21): advances received (money in) and advances refunded (money out), by
  the date they moved. An advance applied to the delivery bill is not a movement on that day.
* Order acquisitions: what was paid, with the tagging, for pieces bought directly for an order
  (money out; an undone entry counts nothing). It is cost, so only for ``sale:view_cost``.
* Expenses (payments of the **current version** of active expenses, by the expense date): money
  out.
* Savings Scheme (2026-12-23): instalments received (money in), the **current version** of each
  active receipt. A current receipt on its payment date; a late entry (money received earlier,
  entered now) on the day it was entered, marked "entered later"; a corrected receipt is marked
  "corrected". Imported history from the old system and voided receipts are never listed. A refund
  of a disbursement (the exception, Batch B) is money out on the day it was paid.
* GST paid to the government (GST Phase 2): active challans, by the day they were paid (money out). Using a balance that is
  already on the portal is no movement of money and is never listed.

Each source is shown only to a user who may read that module (``SOURCES``); a user sees neither
the rows nor the totals of a source they cannot read. Cancelled or superseded records count
nothing: a cancelled Dealer Transaction or expense, an amended version's earlier payments, a
removed purchase payment. A sale refund is its own money-out row on the day it was paid.

* Money between branches (ERP-DEV-099): out of the branch that sent it, into the branch that counted it.

Every row is of the branch where the money moved, whichever branch its bill, order or chit belongs to. The Day Book shows the
branches the person has chosen; a document of a branch that is not theirs is named, not opened.

There is no opening cash or bank balance here, so no closing balance is claimed (``NOTES``). The Cash Book
(``cash_book/balance.py``) reads the same rows (``moves``) for the drawer of one branch."""
import datetime as dt
from collections.abc import Iterable
from decimal import Decimal

from sqlalchemy import String, and_, case, cast, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.common.list_query import SortParams, ilike, name_of, order_for
from app.common.money import money
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.cash_book.models import RECEIVED as CT_RECEIVED
from app.modules.cash_book.models import RETURNED as CT_RETURNED
from app.modules.cash_book.models import SENT as CT_SENT
from app.modules.cash_book.models import CashTransfer, CashTransferEvent
from app.modules.dealer_transactions.models import ACTIVE as DT_ACTIVE
from app.modules.dealer_transactions.models import MONEY as DT_MONEY
from app.modules.dealer_transactions.models import RECEIVE as DT_RECEIVE
from app.modules.dealer_transactions.models import DealerTransaction, DealerTransactionExchange
from app.modules.dealers.models import Dealer
from app.modules.expenses.models import ACTIVE as EXP_ACTIVE
from app.modules.expenses.models import Expense, ExpensePayment
from app.modules.gst.portal_models import ACTIVE as GST_ACTIVE
from app.modules.gst.portal_models import GstPayment
from app.modules.orders.models import (
    ACQ_ACTIVE, K_ADVANCE, REPAIR, ProductOrder, ProductOrderAcquisition, ProductOrderAcquisitionPayment, ProductOrderEvent,
    ProductOrderPayment,
)
from app.modules.orders import places as order_places
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchasePayment
from app.modules.purchases.pricing import CASH_AND_CARRY
from app.rbac.models import User
from app.modules.reports.schemas import DayBook, DayBookMode, DayBookRow, DayBookSource, Period
from app.modules.sales.models import (
    EV_COLLECTION, EV_SALE, K_PAID_BACK, K_PAYMENT, K_PAYOUT, K_REFUND, Sale, SaleEvent, SalePayment,
)
from app.modules.sales.service import CUSTOMER_BALANCE, MONEY_MODES
from app.modules.schemes.models import IMPORTED as SCH_IMPORTED
from app.modules.schemes.models import LATE as SCH_LATE
from app.modules.schemes.models import PAY_ACTIVE as SCH_ACTIVE
from app.modules.schemes.models import E_REFUND as SCH_REFUND
from app.modules.schemes.models import SCHEME_MODE
from app.modules.schemes.models import SchemeChit, SchemeDisbursement, SchemeDisbursementEntry, SchemePayment

_ZERO = Decimal("0")

SALE = "sale"
DEALER_TXN = "dealer_transaction"
PURCHASE = "purchase"
EXPENSE = "expense"
ORDER = "order"
ORDER_COST = "order_cost"
SCHEME = "scheme"
GST = "gst"
BETWEEN = "cash_transfer"
# source -> (label, the permission that shows it)
SOURCES = {
    SALE: ("Sales", "sale:read"),
    DEALER_TXN: ("Dealer Transactions", "dealer_transaction:read"),
    PURCHASE: ("Cash and Carry purchases", "purchase:read"),
    EXPENSE: ("Expenses", "expense:read"),
    ORDER: ("Order advances", "order:read"),
    ORDER_COST: ("Order acquisitions", "sale:view_cost"),
    SCHEME: ("Savings Scheme", "scheme:read"),
    GST: ("GST paid", "gst:read"),
    BETWEEN: ("Money between branches", "cash_transfer:read"),
}

NOTES = [
    "Only money actually received or paid, by the date it moved. Customer Balance used on a bill, old silver "
    "exchanged, metal, amounts still due and receivables (dealer sale bills, Purchase Returns) are not money "
    "movements and are not listed.",
    "A payment received today on an earlier bill is today's money in (and not today's sales).",
    "Dealer Transactions: money rows of the current version only; metal, and metal bought or sold with money "
    "inside a settlement, are excluded. Credit purchases are paid through Dealer Transactions only.",
    "Cancelled Dealer Transactions and expenses, and the earlier versions of amended ones, count nothing. A sale "
    "refund is shown as money out on the day it was paid.",
    "Order advances are money received for a Product Order, not sales; the delivery bill shows only what was paid at "
    "delivery. Order acquisitions are what was paid for pieces bought directly for an order; they are neither expenses "
    "nor purchases, and are listed once, against the Order ID.",
    "GST paid is a payment to the government (challan), not an expense. Only its interest and late fee are a cost, in Profit "
    "& Loss when the return is filed.",
    "There is no opening or closing balance here: the cash in the drawer is in the Cash Book. The Cash filter shows the cash "
    "movement only.",
]


def allowed_sources(codes: set[str], sources: Iterable[str] = tuple(SOURCES)) -> list[str]:
    return [s for s in sources if "*" in codes or SOURCES[s][1] in codes]


def _sale_rows(p: Period):
    E, P = SaleEvent, SalePayment
    money_in = case((P.kind.in_((K_PAYMENT, K_PAID_BACK)), P.amount), else_=0)
    money_out = case((P.kind.in_((K_REFUND, K_PAYOUT)), P.amount), else_=0)
    kind = case(
        (and_(P.kind == K_PAYMENT, E.kind == EV_SALE), literal("Sale payment")),
        (and_(P.kind == K_PAYMENT, E.kind == EV_COLLECTION), literal("Customer collection")),
        (P.kind == K_PAYMENT, literal("Bill payment")),
        (P.kind == K_REFUND, literal("Customer refund")),
        (P.kind == K_PAYOUT, literal("Exchange excess paid out")),
        else_=literal("Exchange payout returned"))
    return (select(
        E.event_date.label("day"), literal(SALE).label("source"), kind.label("txn_type"),
        Sale.bill_no.label("doc_no"), Sale.id.label("doc_id"), Sale.party_name.label("party"),
        P.mode.label("mode"), P.reference.label("reference"), money_in.label("money_in"),
        money_out.label("money_out"), E.created_by.label("user_id"), Sale.status.label("status"),
        P.created_at.label("created_at"), (literal("s") + cast(P.id, String)).label("key"), P.branch_id.label("branch_id"))
        .join(E, P.event_id == E.id).join(Sale, P.sale_id == Sale.id)
        .where(Sale.is_deleted.is_(False), P.mode != CUSTOMER_BALANCE,
               P.kind.in_((K_PAYMENT, K_REFUND, K_PAYOUT, K_PAID_BACK)),
               E.event_date >= p.date_from, E.event_date <= p.date_to))


def _dealer_rows(p: Period):
    T, X = DealerTransaction, DealerTransactionExchange
    receive = T.direction == DT_RECEIVE
    return (select(
        T.txn_date.label("day"), literal(DEALER_TXN).label("source"),
        case((receive, literal("Dealer Receive")), else_=literal("Dealer Pay")).label("txn_type"),
        T.txn_no.label("doc_no"), T.id.label("doc_id"), Dealer.name.label("party"), X.mode.label("mode"),
        X.reference.label("reference"), case((receive, X.amount), else_=0).label("money_in"),
        case((receive, 0), else_=X.amount).label("money_out"),
        func.coalesce(T.updated_by, T.created_by).label("user_id"), T.status.label("status"),
        X.created_at.label("created_at"), (literal("d") + cast(X.id, String)).label("key"), T.branch_id.label("branch_id"))
        .join(T, and_(X.transaction_id == T.id, X.version == T.version)).join(Dealer, T.dealer_id == Dealer.id)
        .where(X.kind == DT_MONEY, T.status == DT_ACTIVE, T.is_deleted.is_(False),
               T.txn_date >= p.date_from, T.txn_date <= p.date_to))


def _purchase_rows(p: Period):
    P, PP = Purchase, PurchasePayment
    return (select(
        P.transaction_date.label("day"), literal(PURCHASE).label("source"),
        literal("Cash and Carry purchase").label("txn_type"), P.receipt_no.label("doc_no"), P.id.label("doc_id"),
        func.coalesce(Dealer.name, "").label("party"), PP.mode.label("mode"), PP.reference.label("reference"),
        literal(0).label("money_in"), PP.amount.label("money_out"),
        func.coalesce(P.updated_by, P.created_by).label("user_id"), P.status.label("status"),
        PP.created_at.label("created_at"), (literal("p") + cast(PP.id, String)).label("key"), PP.branch_id.label("branch_id"))
        .join(P, PP.purchase_id == P.id).outerjoin(Dealer, P.dealer_id == Dealer.id)
        .where(PP.is_deleted.is_(False), P.is_deleted.is_(False), P.status == STATUS_POSTED,
               P.business_model == CASH_AND_CARRY, P.transaction_date >= p.date_from,
               P.transaction_date <= p.date_to))


def _expense_rows(p: Period):
    E, EP = Expense, ExpensePayment
    return (select(
        E.expense_date.label("day"), literal(EXPENSE).label("source"), literal("Expense").label("txn_type"),
        E.expense_no.label("doc_no"), E.id.label("doc_id"), E.paid_to.label("party"), EP.mode.label("mode"),
        EP.reference.label("reference"), literal(0).label("money_in"), EP.amount.label("money_out"),
        func.coalesce(E.updated_by, E.created_by).label("user_id"), E.status.label("status"),
        E.updated_at.label("created_at"), (literal("e") + cast(EP.id, String)).label("key"), EP.branch_id.label("branch_id"))
        .join(E, and_(EP.expense_id == E.id, EP.version == E.version))
        .where(E.status == EXP_ACTIVE, E.expense_date >= p.date_from, E.expense_date <= p.date_to))


def _order_rows(p: Period):
    O, E, P = ProductOrder, ProductOrderEvent, ProductOrderPayment
    got = P.kind == K_ADVANCE
    return (select(
        E.event_date.label("day"), literal(ORDER).label("source"),
        # A Repair order's advance is an advance for a service (owner 2026-12-22): named apart for the accountant.
        case((and_(got, O.order_type == REPAIR), literal("Repair advance")), (got, literal("Order advance")),
             (O.order_type == REPAIR, literal("Repair advance refund")), else_=literal("Order advance refund")).label("txn_type"),
        O.order_no.label("doc_no"), O.id.label("doc_id"), O.customer_name.label("party"), P.mode.label("mode"),
        P.reference.label("reference"), case((got, P.amount), else_=0).label("money_in"),
        case((got, 0), else_=P.amount).label("money_out"), E.created_by.label("user_id"), O.status.label("status"),
        E.created_at.label("created_at"), (literal("o") + cast(P.id, String)).label("key"), P.branch_id.label("branch_id"))
        .join(E, P.event_id == E.id).join(O, P.order_id == O.id)
        .where(E.event_date >= p.date_from, E.event_date <= p.date_to, P.mode != SCHEME_MODE))


def _order_cost_rows(p: Period):
    O, A, AP = ProductOrder, ProductOrderAcquisition, ProductOrderAcquisitionPayment
    return (select(
        A.acquired_on.label("day"), literal(ORDER_COST).label("source"), literal("Order acquisition").label("txn_type"),
        O.order_no.label("doc_no"), O.id.label("doc_id"), A.paid_to.label("party"), AP.mode.label("mode"),
        AP.reference.label("reference"), literal(0).label("money_in"), AP.amount.label("money_out"),
        A.created_by.label("user_id"), A.status.label("status"), A.created_at.label("created_at"),
        (literal("a") + cast(AP.id, String)).label("key"), AP.branch_id.label("branch_id"))
        .join(A, AP.acquisition_id == A.id).join(O, A.order_id == O.id)
        .where(A.status == ACQ_ACTIVE, A.acquired_on >= p.date_from, A.acquired_on <= p.date_to))


def _scheme_rows(p: Period):
    C, P = SchemeChit, SchemePayment
    kind = case((and_(P.entry_kind == SCH_LATE, P.version > 1), literal("Scheme payment (entered later, corrected)")),
                (P.entry_kind == SCH_LATE, literal("Scheme payment (entered later)")),
                (P.version > 1, literal("Scheme payment (corrected)")), else_=literal("Scheme payment"))
    return (select(
        P.posting_date.label("day"), literal(SCHEME).label("source"), kind.label("txn_type"),
        P.receipt_no.label("doc_no"), C.id.label("doc_id"), C.customer_name.label("party"), P.mode.label("mode"),
        P.reference.label("reference"), P.amount.label("money_in"), literal(0).label("money_out"),
        P.created_by.label("user_id"), P.status.label("status"), P.created_at.label("created_at"),
        (literal("c") + cast(P.id, String)).label("key"), P.branch_id.label("branch_id"))
        .join(C, P.chit_id == C.id)
        .where(P.status == SCH_ACTIVE, P.entry_kind != SCH_IMPORTED, P.posting_date >= p.date_from,
               P.posting_date <= p.date_to))


def _scheme_refund_rows(p: Period):
    C, D, E = SchemeChit, SchemeDisbursement, SchemeDisbursementEntry
    return (select(
        E.entry_date.label("day"), literal(SCHEME).label("source"), literal("Scheme refund").label("txn_type"),
        D.disb_no.label("doc_no"), C.id.label("doc_id"), C.customer_name.label("party"), E.mode.label("mode"),
        E.reference.label("reference"), literal(0).label("money_in"), E.amount.label("money_out"),
        E.created_by.label("user_id"), D.status.label("status"), E.created_at.label("created_at"),
        (literal("r") + cast(E.id, String)).label("key"), E.branch_id.label("branch_id"))
        .join(D, E.disbursement_id == D.id).join(C, D.chit_id == C.id)
        .where(E.kind == SCH_REFUND, E.entry_date >= p.date_from, E.entry_date <= p.date_to))


def _gst_rows(p: Period):
    G = GstPayment
    return (select(
        G.paid_on.label("day"), literal(GST).label("source"), literal("GST paid").label("txn_type"), G.reference.label("doc_no"),
        G.id.label("doc_id"), (literal("Government, GST for ") + func.substr(G.period, 6, 2) + "-" + func.substr(G.period, 1, 4)).label("party"), G.mode.label("mode"),
        G.reference.label("reference"), literal(0).label("money_in"),
        (G.cgst + G.sgst + G.igst + G.interest + G.late_fee).label("money_out"), G.created_by.label("user_id"), G.status.label("status"),
        G.created_at.label("created_at"), (literal("g") + cast(G.id, String)).label("key"), G.branch_id.label("branch_id"))
        .where(G.status == GST_ACTIVE, G.paid_on >= p.date_from, G.paid_on <= p.date_to))


def _between_rows(p: Period):
    """Money between two branches of the shop: it leaves one and arrives in the other, so it is in both branches' figures."""
    E, T, Other = CashTransferEvent, CashTransfer, aliased(Branch)
    sent = E.kind == CT_SENT
    return (select(
        E.event_date.label("day"), literal(BETWEEN).label("source"),
        case((sent, literal("Sent to another branch")), (E.kind == CT_RECEIVED, literal("Received from another branch")),
             else_=literal("Came back from another branch")).label("txn_type"),
        T.transfer_no.label("doc_no"), T.id.label("doc_id"), Other.name.label("party"), T.method.label("mode"),
        T.reference.label("reference"), case((sent, 0), else_=E.amount).label("money_in"), case((sent, E.amount), else_=0).label("money_out"),
        E.created_by.label("user_id"), T.status.label("status"), E.created_at.label("created_at"),
        (literal("b") + cast(E.id, String)).label("key"), E.branch_id.label("branch_id"))
        .join(T, E.transfer_id == T.id)
        .join(Other, Other.id == case((E.branch_id == T.from_branch_id, T.to_branch_id), else_=T.from_branch_id))
        .where(E.kind.in_((CT_SENT, CT_RECEIVED, CT_RETURNED)), E.event_date >= p.date_from, E.event_date <= p.date_to))


_BUILDERS = {BETWEEN: _between_rows, GST: _gst_rows, SCHEME: _scheme_rows, ORDER: _order_rows, ORDER_COST: _order_cost_rows, SALE: _sale_rows, DEALER_TXN: _dealer_rows, PURCHASE: _purchase_rows, EXPENSE: _expense_rows}


def moves(p: Period, sources: Iterable[str]):
    """The rows of these sources as one table."""
    parts = [_BUILDERS[s](p) for s in sources]
    if SCHEME in sources:
        parts.append(_scheme_refund_rows(p))
    return (union_all(*parts) if len(parts) > 1 else parts[0]).subquery("moves")


async def not_opened(session: AsyncSession, documents: Iterable[tuple[str, int]]) -> set[tuple[str, int]]:
    """Those of the documents (source, id) that belong to a branch the person does not work in."""
    ids: dict[str, set[int]] = {}
    for source, doc_id in documents:
        ids.setdefault(source, set()).add(doc_id)
    own, out = await branches.own(session), set()
    for source, model in ((SALE, Sale), (DEALER_TXN, DealerTransaction), (PURCHASE, Purchase)):
        if source in ids:
            out |= {(source, i) for i in (await session.execute(select(model.id).where(
                model.id.in_(ids[source]), model.branch_id.not_in(own)))).scalars()}
    if orders := ids.get(ORDER, set()) | ids.get(ORDER_COST, set()):
        for i in orders - await order_places.opened(session, orders):
            out |= {(ORDER, i), (ORDER_COST, i)}
    return out


async def day_book(session: AsyncSession, p: Period, codes: set[str], *, source: str | None = None,
                   mode: str | None = None, search: str | None = None, direction: str | None = None,
                   page: int = 1, page_size: int = 50, sort: SortParams | None = None) -> DayBook:
    """Totals cover every row matching the filters (not only the page)."""
    known = [s for s in SOURCES if s != BETWEEN or await branches.names(session)]        # only with more than one branch
    visible = allowed_sources(codes, known)
    sources = [s for s in visible if not source or s == source]
    hidden = [SOURCES[s][0] for s in known if s not in visible]
    if not sources:
        return DayBook(period=p, sources=[], hidden_sources=hidden, rows=[], total=0, money_in=money(0),
                       money_out=money(0), net=money(0), count=0, by_mode=[], by_source=[], cash_only=mode == "Cash",
                       notes=NOTES)
    u = moves(p, sources)
    here, places = await branches.seen(session), await branches.names(session)
    where = [u.c.branch_id.in_(here)]
    if mode:
        where.append(u.c.mode == mode)
    if direction == "in":
        where.append(u.c.money_in > 0)
    elif direction == "out":
        where.append(u.c.money_out > 0)
    if search and search.strip():
        where.append(or_(ilike(u.c.doc_no, search), ilike(u.c.party, search), ilike(u.c.reference, search)))
    s = func.coalesce
    n, got, paid = (await session.execute(
        select(func.count(), s(func.sum(u.c.money_in), 0), s(func.sum(u.c.money_out), 0)).where(*where))).one()
    modes = (await session.execute(
        select(u.c.mode, s(func.sum(u.c.money_in), 0), s(func.sum(u.c.money_out), 0), func.count())
        .where(*where).group_by(u.c.mode))).all()
    by_src = {r[0]: r for r in (await session.execute(
        select(u.c.source, s(func.sum(u.c.money_in), 0), s(func.sum(u.c.money_out), 0), func.count())
        .where(*where).group_by(u.c.source))).all()}
    rows = (await session.execute(
        select(u, User.full_name, User.username).outerjoin(User, User.id == u.c.user_id).where(*where)
        .order_by(*order_for(sort, {
            "day": u.c.day, "src": case({k: v[0] for k, v in SOURCES.items()}, value=u.c.source),
            "type": u.c.txn_type, "doc": u.c.doc_no, "party": u.c.party, "mode": u.c.mode, "ref": u.c.reference,
            "branch": name_of(Branch, "name", u.c.branch_id), "in": func.nullif(u.c.money_in, 0), "out": func.nullif(u.c.money_out, 0),
            "user": func.coalesce(func.nullif(User.full_name, ""), User.username), "status": u.c.status,
        }, [u.c.day, u.c.created_at], [u.c.key])).limit(page_size).offset((page - 1) * page_size))).all()
    closed = await not_opened(session, [(r.source, r.doc_id) for r in rows]) if places else set()
    mode_map = {m: (g, pd, c) for m, g, pd, c in modes}
    order = [*MONEY_MODES, *sorted(set(mode_map) - set(MONEY_MODES))]
    return DayBook(
        period=p, sources=[{"key": k, "label": SOURCES[k][0]} for k in visible], hidden_sources=hidden,
        rows=[DayBookRow(branch=places.get(r.branch_id, "") if len(here) > 1 else "", can_open=(r.source, r.doc_id) not in closed, day=r.day, source=r.source, source_label=SOURCES[r.source][0], txn_type=r.txn_type,
                         doc_no=r.doc_no or "", doc_id=r.doc_id, party=r.party or "", mode=r.mode,
                         reference=r.reference or "", money_in=money(r.money_in), money_out=money(r.money_out),
                         user=r.full_name or r.username or "", status=r.status or "", key=r.key) for r in rows],
        total=int(n), money_in=money(got), money_out=money(paid), net=money(money(got) - money(paid)), count=int(n),
        by_mode=[DayBookMode(mode=m, money_in=money(mode_map[m][0]), money_out=money(mode_map[m][1]),
                             net=money(money(mode_map[m][0]) - money(mode_map[m][1])), count=int(mode_map[m][2]))
                 for m in order if m in mode_map],
        by_source=[DayBookSource(source=k, label=SOURCES[k][0], money_in=money(by_src[k][1]),
                                 money_out=money(by_src[k][2]), count=int(by_src[k][3]))
                   for k in sources if k in by_src],
        cash_only=mode == "Cash", notes=NOTES)
