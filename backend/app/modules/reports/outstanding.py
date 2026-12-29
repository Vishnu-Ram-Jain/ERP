"""Customer and Dealer Outstanding (Reporting Phase 2, owner 2026-12-19). Read-only, **current**
position only: neither report reconstructs a balance as of an earlier date.

Customer Outstanding
    From the customer ledger (the balance the Customer Details screen shows: + Credit = the shop
    owes the customer, - Debit = the customer owes) and the bills' own amount due. A customer can
    owe on one bill and hold credit from another; the two are shown apart and never netted across
    customers:

    * Receivable = Σ amount due of the customer's active bills.
    * Net balance = the ledger balance.
    * Available credit = net balance + receivable (what the ledger holds as credit). It is never
      negative: a negative value means the ledger and the bills disagree and is reported as such
      (``mismatch``).

    With several branches the bills due (receivable, overdue, ageing) are those of the branches shown. A customer has one
    balance with the whole shop, so the net balance and the credit are always whole, and a credit is listed at every branch:
    it can be used at any of them. Never add the credit of two branches.

    Ageing uses each bill's Due Date against today; a bill without a Due Date is "No due date",
    never overdue.

Dealer Outstanding
    One call per dealer to the Dealer Transaction outstanding service (the same open items the
    Dealer Transaction screen settles: opening balance, credit purchases, dealer sale bills,
    Purchase Returns, after settlements and returns), so no second allocation calculation
    exists. The shop has one balance with a dealer, so this report is the same at every branch; each item names the branch of its
    document. Money and metal, payable (+ Cr) and receivable (- Dr), are totalled separately; an
    optional net is labelled as such. Due dates: a purchase's Credit Date, a sale bill's Due
    Date; others have none."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.common.dates import business_today
from app.common.list_query import Reversed, SortParams, ilike, name_of, order_for, sort_items
from app.common.money import money
from app.modules.branches import service as branches
from app.modules.customers.ledger import (
    OP_CANCEL_CREDIT, OP_CREDIT_USED, OP_EDIT_CREDIT, OP_EXCHANGE_CREDIT, OP_ORDER_CREDIT, OPERATION_LABELS, SOURCE_SALE,
    CustomerLedgerEntry,
)
from app.modules.customers.models import Customer
from app.modules.dealer_transactions import service as dt_service
from app.modules.dealers import ledger as dealer_ledger
from app.modules.dealers.history import posting_date
from app.modules.dealers.models import Dealer
from app.modules.orders import places as order_places
from app.modules.orders.billing import SOURCE as SOURCE_ORDER
from app.modules.purchase_returns.models import PurchaseReturn
from app.modules.purchases.models import Purchase
from app.modules.reports.schemas import (
    AgeingBucket, CreditMovement, CreditMovements, CustomerOutstanding, CustomerOutstandingRow, DealerOutstandingItem, DealerOutstandingReport,
    DealerOutstandingRow, OutstandingBill,
)
from app.modules.sales.models import ACTIVE as SALE_ACTIVE
from app.modules.sales.models import CUSTOMER as SALE_CUSTOMER
from app.modules.sales.models import K_PAYMENT, Sale, SaleEvent, SalePayment
from app.modules.sales.service import CUSTOMER_BALANCE

_ZERO = Decimal("0")
_WQ = Decimal("0.001")

BUCKETS = ("Not yet due", "1-30 days overdue", "31-60 days overdue", "61-90 days overdue", "Over 90 days overdue",
           "No due date")


def _w(v) -> Decimal:
    return Decimal(v or 0).quantize(_WQ)


def bucket_of(due: dt.date | None, today: dt.date) -> tuple[str, int]:
    """(bucket, days overdue). No Due Date is its own bucket, never overdue."""
    if due is None:
        return BUCKETS[5], 0
    days = (today - due).days
    if days <= 0:
        return BUCKETS[0], 0
    if days <= 30:
        return BUCKETS[1], days
    if days <= 60:
        return BUCKETS[2], days
    if days <= 90:
        return BUCKETS[3], days
    return BUCKETS[4], days


# ================================================================= Customer Outstanding
def _due_bills(here=None):
    """``here``: of these branches; None: of the whole shop."""
    return and_(*([] if here is None else [Sale.branch_id.in_(here)]), Sale.is_deleted.is_(False), Sale.status == SALE_ACTIVE, Sale.party_type == SALE_CUSTOMER,
                Sale.customer_id.is_not(None), Sale.amount_due > 0)


async def customer_outstanding(session: AsyncSession, *, search: str | None = None, only: str | None = None,
                               page: int = 1, page_size: int = 50, sort: SortParams | None = None
                               ) -> CustomerOutstanding:
    """``only``: "receivable" (customers who owe) or "credit" (customers the shop owes)."""
    today = business_today()
    rows = await _customer_rows(session, today)
    everybody = len(rows)
    if search and search.strip():
        q = search.strip().lower()
        rows = [r for r in rows if q in r.name.lower() or q in r.mobile or q in r.code.lower()]
    if only == "receivable":
        rows = [r for r in rows if r.receivable > 0]
    elif only == "credit":
        rows = [r for r in rows if r.credit > 0]
    rows.sort(key=lambda r: (-r.receivable, -r.credit, r.name, r.customer_id))
    # Each customer's balances need the whole ledger, so this list is built in Python: sorted here, then paged.
    rows = sort_items(rows, sort, {
        "name": lambda r: r.name, "code": lambda r: r.code, "mobile": lambda r: r.mobile, "bills": lambda r: r.bills,
        "rec": lambda r: r.receivable, "cr": lambda r: r.credit, "net": lambda r: r.net_balance,
        "oldest": lambda r: r.oldest_bill_date, "due": lambda r: r.earliest_due_date, "od": lambda r: r.overdue,
        "days": lambda r: r.days_overdue, "last": lambda r: r.last_payment_date, "mm": lambda r: int(r.mismatch)})
    ages = await _customer_ageing(session, today, None if len(rows) == everybody else [r.customer_id for r in rows])
    return CustomerOutstanding(
        one_branch=not await branches.whole(session), as_of=today, customers=len(rows), customers_owing=sum(1 for r in rows if r.receivable > 0),
        receivable=money(sum((r.receivable for r in rows), _ZERO)),
        credit=money(sum((r.credit for r in rows), _ZERO)), bills=sum(r.bills for r in rows),
        overdue=money(sum((r.overdue for r in rows), _ZERO)), overdue_bills=sum(r.overdue_bills for r in rows),
        ageing=ages, mismatches=sum(1 for r in rows if r.mismatch), total=len(rows),
        rows=rows[(page - 1) * page_size: page * page_size])


# The ledger operations that make or spend a customer's credit (a bill's own due and its collections are the
# receivable side, shown in Bills due).
CREDIT_OPS = (OP_EXCHANGE_CREDIT, OP_CANCEL_CREDIT, OP_EDIT_CREDIT, OP_ORDER_CREDIT, OP_CREDIT_USED)


async def credit_movements(session: AsyncSession, *, customer_id: int | None = None, search: str | None = None,
                           page: int = 1, page_size: int = 50, sort: SortParams | None = None) -> CreditMovements:
    """Where the credit of the customers who hold credit now came from and where it was spent: their open
    (not reversed) credit entries, oldest first. Read-only."""
    holders = [r for r in await _customer_rows(session, business_today()) if r.credit > 0]
    if customer_id:
        holders = [r for r in holders if r.customer_id == customer_id]
    if search and search.strip():
        q = search.strip().lower()
        holders = [r for r in holders if q in r.name.lower() or q in r.mobile or q in r.code.lower()]
    names = {r.customer_id: r for r in holders}
    L, R = CustomerLedgerEntry, aliased(CustomerLedgerEntry)
    where = [L.customer_id.in_(list(names) or [0]), L.operation.in_(CREDIT_OPS), L.reverses_id.is_(None),
             L.id.not_in(select(R.reverses_id).where(R.reverses_id.is_not(None)))]
    total, cr, used = (await session.execute(select(
        func.count(L.id), func.coalesce(func.sum(case((L.amount > 0, L.amount), else_=0)), 0),
        func.coalesce(func.sum(case((L.amount < 0, -L.amount), else_=0)), 0)).where(*where))).one()
    sorts = {
        "date": L.entry_date, "cust": name_of(Customer, "name", L.customer_id),
        "mob": name_of(Customer, "mobile", L.customer_id), "no": L.source_ref,
        "src": case({op: OPERATION_LABELS.get(op, op) for op in CREDIT_OPS}, value=L.operation, else_=L.operation),
        "cr": case((L.amount > 0, L.amount)), "used": case((L.amount < 0, -L.amount))}
    entries = list((await session.execute(select(L).where(*where).order_by(*order_for(sort, sorts, [L.entry_date], [L.id]))
                                          .limit(page_size).offset((page - 1) * page_size))).scalars())
    places = await branches.names(session)
    sales = set((await session.execute(select(Sale.id).where(
        Sale.id.in_([e.source_id for e in entries if e.source_type == SOURCE_SALE]), Sale.branch_id.in_(await branches.own(session))))).scalars())
    orders = await order_places.opened(session, {e.source_id for e in entries if e.source_type == SOURCE_ORDER})
    items = [CreditMovement(
        entry_id=e.id, date=e.entry_date, customer_id=e.customer_id, customer=names[e.customer_id].name,
        mobile=names[e.customer_id].mobile, sale_id=e.source_id if e.source_type == SOURCE_SALE and e.source_id in sales else None,
        order_id=e.source_id if e.source_type == SOURCE_ORDER and e.source_id in orders else None, branch=places.get(e.branch_id, ""),
        bill_no=e.source_ref or "", source=OPERATION_LABELS.get(e.operation, e.operation),
        credit=money(e.amount) if e.amount > 0 else money(0), used=money(-e.amount) if e.amount < 0 else money(0))
        for e in entries]
    return CreditMovements(total=int(total), credit=money(cr), used=money(used), items=items)


async def _customer_rows(session: AsyncSession, today: dt.date) -> list[CustomerOutstandingRow]:
    """Every customer with a balance or a bill due: what they owe and the credit the shop holds."""
    L = CustomerLedgerEntry
    balances = {cid: money(v) for cid, v in (await session.execute(
        select(L.customer_id, func.sum(L.amount)).group_by(L.customer_id))).all()}
    overdue = and_(Sale.due_date.is_not(None), Sale.due_date < today)
    bills = {r[0]: r for r in (await session.execute(
        select(Sale.customer_id, func.count(Sale.id), func.sum(Sale.amount_due), func.min(Sale.bill_date),
               func.min(Sale.due_date), func.sum(case((overdue, Sale.amount_due), else_=0)),
               func.sum(case((overdue, 1), else_=0)))
        .where(_due_bills(await branches.seen(session))).group_by(Sale.customer_id))).all()}
    owed = dict((await session.execute(select(Sale.customer_id, func.sum(Sale.amount_due))      # at every branch
                                       .where(_due_bills()).group_by(Sale.customer_id))).all())
    last_paid = dict((await session.execute(
        select(Sale.customer_id, func.max(SaleEvent.event_date)).select_from(SalePayment)
        .join(SaleEvent, SalePayment.event_id == SaleEvent.id).join(Sale, SalePayment.sale_id == Sale.id)
        .where(Sale.customer_id.is_not(None), SalePayment.kind == K_PAYMENT, SalePayment.mode != CUSTOMER_BALANCE)
        .group_by(Sale.customer_id))).all())
    # One who owes only at another branch is in that branch's list; a credit, or a difference to be looked at, is in every list.
    ids = {c for c, v in balances.items() if v != 0 and money(v + (owed.get(c) or 0)) != 0} | set(bills)
    # Only what the report shows, of every customer: after some years nearly all of them are in ``ids``.
    custs = {c.id: c for c in (await session.execute(select(Customer.id, Customer.name, Customer.code, Customer.mobile))).all()}
    rows: list[CustomerOutstandingRow] = []
    for cid in ids:
        c = custs.get(cid)
        if c is None:
            continue
        b = bills.get(cid)
        receivable = money(b[2] if b else 0)
        bal = money(balances.get(cid, 0))
        credit = money(bal + money(owed.get(cid, 0)))
        earliest_due = b[4] if b else None
        _bucket, days = bucket_of(earliest_due, today)
        rows.append(CustomerOutstandingRow(
            customer_id=cid, name=c.name, code=c.code, mobile=c.mobile, bills=int(b[1]) if b else 0,
            receivable=receivable, credit=credit if credit > 0 else money(0), net_balance=bal,
            oldest_bill_date=b[3] if b else None, earliest_due_date=earliest_due,
            overdue=money(b[5] if b else 0), overdue_bills=int(b[6]) if b else 0,
            days_overdue=days if b and b[5] else 0, last_payment_date=last_paid.get(cid),
            mismatch=credit < 0))
    return rows


async def _customer_ageing(session: AsyncSession, today: dt.date, ids: list[int] | None) -> list[AgeingBucket]:
    """``ids``: of these customers; None: of everybody with a bill due."""
    acc = {b: [0, _ZERO] for b in BUCKETS}
    for due, n, amt in (await session.execute(
            select(Sale.due_date, func.count(Sale.id), func.sum(Sale.amount_due))
            .where(_due_bills(await branches.seen(session)), *([] if ids is None else [Sale.customer_id.in_(ids or [0])]))
            .group_by(Sale.due_date))).all():
        b, _ = bucket_of(due, today)
        acc[b][0] += int(n)
        acc[b][1] += money(amt)
    return [AgeingBucket(bucket=b, count=a[0], value=money(a[1])) for b, a in acc.items()]


async def outstanding_bills(session: AsyncSession, *, customer_id: int | None = None, bucket: str | None = None,
                            search: str | None = None, page: int = 1, page_size: int = 50,
                            sort: SortParams | None = None) -> tuple[list[OutstandingBill], int]:
    today = business_today()
    where = [_due_bills(await branches.seen(session))]
    if customer_id:
        where.append(Sale.customer_id == customer_id)
    if search and search.strip():
        where.append(or_(ilike(Sale.bill_no, search), ilike(Sale.party_name, search), ilike(Sale.party_mobile, search)))
    if bucket:
        where.append(_bucket_clause(bucket, today))
    total = (await session.execute(select(func.count(Sale.id)).where(*where))).scalar_one()
    rows = (await session.execute(
        select(Sale.id, Sale.bill_no, Sale.bill_date, Sale.due_date, Sale.customer_id, Sale.party_name,
               Sale.party_mobile, Sale.net_payable, Sale.amount_paid, Sale.credit_used, Sale.amount_due,
               Sale.order_advance)
        .where(*where).order_by(*order_for(sort, {
            "date": Sale.bill_date, "no": Sale.bill_no, "cust": Sale.party_name, "mob": Sale.party_mobile,
            "np": Sale.net_payable, "paid": Sale.amount_paid, "adv": Sale.order_advance, "cu": Sale.credit_used, "due": Sale.amount_due,
            "dd": Sale.due_date, "bucket": Reversed(Sale.due_date), "days": Reversed(Sale.due_date),
        }, [Sale.due_date.is_(None), Sale.due_date, Sale.bill_date], [Sale.id]))
        .limit(page_size).offset((page - 1) * page_size))).all()
    out = []
    for sid, no, bd, due, cid, name, mob, npay, paid, cu, amt, adv in rows:
        b, days = bucket_of(due, today)
        out.append(OutstandingBill(sale_id=sid, bill_no=no, bill_date=bd, due_date=due, customer_id=cid,
                                   customer=name, mobile=mob or "", net_payable=money(npay), paid=money(paid),
                                   order_advance=money(adv), credit_used=money(cu), due=money(amt), bucket=b, days_overdue=days,
                                   age_days=(today - bd).days))
    return out, int(total)


def _bucket_clause(bucket: str, today: dt.date):
    d = Sale.due_date
    if bucket == BUCKETS[5]:
        return d.is_(None)
    if bucket == BUCKETS[0]:
        return d >= today
    lo, hi = {BUCKETS[1]: (1, 30), BUCKETS[2]: (31, 60), BUCKETS[3]: (61, 90), BUCKETS[4]: (91, None)}[bucket]
    clause = d <= today - dt.timedelta(days=lo)
    return and_(clause, d >= today - dt.timedelta(days=hi)) if hi else clause


# ================================================================= Dealer Outstanding
async def _document_branches(session: AsyncSession, rows) -> dict[tuple[str, int], int]:
    """{(id column, id): branch} of the documents of these open items."""
    out: dict[tuple[str, int], int] = {}
    for column, model in _DOCUMENTS:
        if wanted := {getattr(r, column) for r in rows} - {None}:
            out |= {(column, i): b for i, b in (await session.execute(select(model.id, model.branch_id).where(model.id.in_(wanted)))).all()}
    return out


_DOCUMENTS = (("purchase_id", Purchase), ("sale_id", Sale), ("purchase_return_id", PurchaseReturn))


async def dealer_outstanding(session: AsyncSession, *, dealer_id: int | None = None,
                             search: str | None = None) -> DealerOutstandingReport:
    today = business_today()
    E = dealer_ledger.DealerLedgerEntry
    stmt = select(Dealer).where(Dealer.is_deleted.is_(False)).order_by(Dealer.name)
    if dealer_id:
        stmt = stmt.where(Dealer.id == dealer_id)
    if search and search.strip():
        stmt = stmt.where(or_(ilike(Dealer.name, search), ilike(Dealer.short_code, search)))
    dealers = list((await session.execute(stmt)).scalars())
    sums = {d: (money(v), _w(m), last) for d, v, m, last in (await session.execute(
        select(E.dealer_id, func.sum(E.value), func.sum(E.metal), func.max(E.created_at)).group_by(E.dealer_id))).all()}
    rows: list[DealerOutstandingRow] = []
    places, own = await branches.names(session), await branches.own(session)
    for d in dealers:
        ov, om = dealer_ledger.opening_of(d)
        lv, lm, last = sums.get(d.id, (_ZERO, _ZERO, None))
        if not (ov or om or d.id in sums):
            continue
        o = await dt_service.outstanding(session, d.id)
        credit_dates = dict((await session.execute(
            select(Purchase.id, Purchase.credit_date).where(
                Purchase.id.in_([r.purchase_id for r in o.rows if r.purchase_id] or [0])))).all())
        items = []
        at = await _document_branches(session, o.rows) if places else {}
        for r in o.rows:
            branch_id = next((at[c, i] for c, _ in _DOCUMENTS if (i := getattr(r, c)) and (c, i) in at), None)
            due = r.due_date if r.target == "sale" else credit_dates.get(r.purchase_id) if r.purchase_id else None
            b, days = bucket_of(due, today)
            items.append(DealerOutstandingItem(
                branch=places.get(branch_id, ""), can_open=branch_id is None or branch_id in own,
                target=r.target, ref=r.ref, date=r.date, due_date=due, purchase_id=r.purchase_id, sale_id=r.sale_id,
                purchase_return_id=r.purchase_return_id, original_value=r.original_value,
                original_metal=r.original_metal, settled_value=r.settled_value, settled_metal=r.settled_metal,
                returned_value=r.returned_value, returned_metal=r.returned_metal,
                remaining_value=r.remaining_value, remaining_metal=r.remaining_metal, bucket=b, days_overdue=days))

        def part(target: str, metal: bool = False) -> Decimal:
            v = sum(((i.remaining_metal if metal else i.remaining_value) for i in items if i.target == target), _ZERO)
            return _w(v) if metal else money(v)

        overdue_items = [i for i in items if i.days_overdue > 0]
        dated = [i.date for i in items if i.date and i.target != "opening"]
        rows.append(DealerOutstandingRow(
            dealer_id=d.id, dealer=d.name, code=d.short_code or "", contact=d.contact_number or "",
            opening_value=money(ov), opening_metal=_w(om), balance_value=o.balance_value,
            balance_metal=o.balance_metal, opening_remaining_value=part("opening"),
            opening_remaining_metal=part("opening", True), purchases_value=part("purchase"),
            purchases_metal=part("purchase", True), sales_receivable=part("sale"),
            returns_value=part("purchase_return"), returns_metal=part("purchase_return", True),
            bill_credit_value=part("sale_credit"),
            last_transaction_date=posting_date(last) if last else None,
            oldest_document_date=min(dated) if dated else None,
            overdue_value=money(sum((i.remaining_value for i in overdue_items), _ZERO)),
            overdue_metal=_w(sum((i.remaining_metal for i in overdue_items), _ZERO)), items=items,
            unexplained_value=money(o.balance_value - sum((i.remaining_value for i in items), _ZERO)),
            unexplained_metal=_w(o.balance_metal - sum((i.remaining_metal for i in items), _ZERO))))
    rows = [r for r in rows if r.balance_value or r.balance_metal or r.items]

    def tot(attr: str, sign: int, metal: bool = False) -> Decimal:
        v = sum((getattr(r, attr) for r in rows if (getattr(r, attr) > 0 if sign > 0 else getattr(r, attr) < 0)), _ZERO)
        v = abs(v)
        return _w(v) if metal else money(v)

    pay_v, rec_v = tot("balance_value", 1), tot("balance_value", -1)
    pay_m, rec_m = tot("balance_metal", 1, True), tot("balance_metal", -1, True)
    return DealerOutstandingReport(
        as_of=today, dealers=sum(1 for r in rows if r.balance_value or r.balance_metal),
        money_payable=pay_v, money_receivable=rec_v, metal_payable=pay_m, metal_receivable=rec_m,
        net_money=money(pay_v - rec_v), net_metal=_w(pay_m - rec_m), rows=rows)
