"""Sales service (Stage 3, owner approval 2026-12-11): save a bill, read bills, list them.

Saving is ONE transaction: the bill, its lines, exchange rows, the sale event, payment
rows, customer or dealer ledger entries, the pieces' move from ``in_stock`` to ``sold`` and
the audit records are written together, or nothing is. The server prices everything from
the pieces, the header Silver Rate and the Tax Master (``pricing.py``); totals sent by a
client are never used.

Locks, taken before anything is read for validation (lock order as everywhere else:
purchase -> branch -> party): the purchases of the pieces (so a purchase amendment or
cancellation cannot interleave), the branch (Bill No counter), then the party (customer
credit). Each piece then moves with a compare-and-set update ``in_stock -> sold``; a piece
no longer in stock refuses the whole save. A partial unique index allows one active sale
line per piece.

Idempotency: ``Idempotency-Key`` is required, as on Dealer Transactions. The same key
with the same body returns the saved bill; with another body it is refused.
"""
import datetime as dt
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common import gstin as gstin_rules
from app.common.dates import business_today
from app.common.list_query import ListParams, apply_list_query, ilike, paginate, user_name_of
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.customers import ledger as cledger
from app.modules.customers.models import Customer
from app.modules.dealer_transactions.service import today_rate
from app.modules.dealers import ledger as dledger
from app.modules.dealers.models import Dealer
from app.modules.gst import corrections, options
from app.modules.gst import sale_documents as tax_docs
from app.modules.gst import service as gst
from app.modules.gst.reference import REPAIR_CODE
from app.modules.hsn_codes import service as hsn_codes
from app.modules.instance import numbers
from app.modules.inventory import numbering
from app.modules.inventory import service as inventory
from app.modules.inventory.models import IN_TRANSIT, LOST, Product
from app.modules.print_settings import service as print_settings
from app.modules.product_categories.models import ProductCategory
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.purchases.models import Purchase, PurchaseItem
from app.modules.employees.models import Employee
from app.modules.orders import billing, places, reservations
from app.modules.orders.models import ProductOrder
from app.modules.sales import own_product, pricing
from app.modules.schemes import redemption as scheme
from app.modules.sales.models import (
    ACTIVE,
    CUSTOMER,
    D_FINAL,
    D_LINE,
    D_NONE,
    D_PERCENT,
    DEALER,
    EV_SALE,
    INTER,
    INTRA,
    EXCESS_CASH,
    EXCESS_CREDIT,
    K_PAYMENT,
    K_PAYOUT,
    DISC_BILL,
    DISC_SCHEME,
    OS_RECEIVED,
    OS_RESTOCKED,
    OldSilverItem,
    Sale,
    SaleEvent,
    SaleItem,
    SalePayment,
)
from app.modules.sales.schemas import (
    BalanceEntry,
    BalanceHistory,
    BalanceOut,
    EventOut,
    DealerSettlementOut,
    ExchangeOut,
    PaymentOut,
    EmployeeOption,
    OwnProductOut,
    SaleContext,
    MissedSale,
    SaleCreate,
    SaleDetail,
    SaleLineOut,
    SaleListRow,
    SaleSummary,
    SellablePiece,
    SupplyTaxes,
)
from app.modules.taxes.models import Tax
from app.rbac.models import User

ENTITY = "sale"
SOURCE = "sale"           # ledger source_type of sale entries (customer and dealer)
STATUS_SOLD = "sold"
CUSTOMER_BALANCE = "Customer Balance"
MONEY_MODES = ("Cash", "UPI", "Debit Card", "Credit Card", "Bank Transfer", "Cheque")
PAYMENT_MODES = MONEY_MODES + (CUSTOMER_BALANCE,)
PAYOUT_MODES = ("Cash", "UPI", "Bank Transfer")   # an exchange excess paid out (owner 2026-12-12)
TAX_PURPOSE_INTRA = "Sale"          # CGST + SGST rows (owner decision 2)
TAX_PURPOSE_INTER = "Sale_Others"   # IGST row
# A Repair order's bill (owner 2026-12-22): 18 % on the repair charge, from rows of their own.
TAX_PURPOSE_REPAIR_INTRA = "Repair"
TAX_PURPOSE_REPAIR_INTER = "Repair_Others"
_ZERO = Decimal("0")
_KEY_RE = re.compile(r"^[A-Za-z0-9_\-:.]{8,128}$")


class IdempotencyConflictError(ConflictError):
    code = "idempotency_conflict"


# ------------------------------------------------------------------ helpers
def check_key(key: str | None) -> str:
    key = (key or "").strip()
    if not key:
        raise ValidationError("An Idempotency-Key header is required: generate one per new save and send the "
                              "same key again only when retrying that save.")
    if not _KEY_RE.match(key):
        raise ValidationError("Idempotency-Key must be 8-128 characters: letters, digits, '-', '_', ':' or '.'.")
    return key


def request_hash(body) -> str:
    data = body.model_dump(mode="json")
    # Product Order and GST delivery fields count only when used, so other bodies hash as they always did.
    for f in ("order_id", "advance_excess", "advance_refunds", "delivery_mode", "delivery_address",
              "delivery_state_code", "supply_reason", "gst_bill"):
        if f in data and not data[f]:
            del data[f]
    for ln in data.get("lines") or []:
        if ln.get("order_price", "") is None:
            del ln["order_price"]
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def can_view_cost(user: User) -> bool:
    return inventory.can_view_cost(set(user.effective_permission_codes))


async def user_names(session: AsyncSession, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (await session.execute(select(User.id, User.full_name, User.username).where(User.id.in_(ids)))).all()
    return {r.id: (r.full_name or r.username) for r in rows}


async def sale_taxes(session: AsyncSession, supply: str, day: dt.date, *, repair: bool = False) -> tuple[pricing.TaxRates, list[dict]]:
    """The Tax Master rows a sale uses (owner decision 2): CGST and SGST with purpose
    "Sale" (intra-state), or IGST with purpose "Sale_Others" (inter-state). Exactly one
    active row of each type that applies on the bill date ``day`` is needed; anything else refuses the save. A repair bill uses
    the "Repair" / "Repair_Others" rows instead."""
    intra, inter = (TAX_PURPOSE_REPAIR_INTRA, TAX_PURPOSE_REPAIR_INTER) if repair else (TAX_PURPOSE_INTRA,
                                                                                        TAX_PURPOSE_INTER)
    purpose, types = (inter, ("IGST",)) if supply == INTER else (intra, ("CGST", "SGST"))
    rows = (await session.execute(select(Tax).where(
        Tax.is_deleted.is_(False), Tax.is_active.is_(True), Tax.purpose == purpose,
        Tax.tax_type.in_(types), *gst.within(Tax, day)).order_by(Tax.id))).scalars().all()
    rates = pricing.TaxRates()
    snapshot = []
    for t in types:
        found = [r for r in rows if r.tax_type == t]
        if len(found) != 1:
            raise ValidationError(
                f"The Tax Master needs exactly one active {t} row with purpose \"{purpose}\" for "
                f"{'inter' if supply == INTER else 'intra'}-state sales; it has {len(found)}. "
                "Fix the Tax Master and save again. Nothing was saved.")
        r = found[0]
        setattr(rates, t.lower(), Decimal(r.rate))
        snapshot.append({"id": r.id, "label": r.label, "type": r.tax_type, "rate": str(r.rate),
                         **({"code": REPAIR_CODE} if repair else {})})      # the service code, kept with the bill
    return rates, snapshot


async def _supply_taxes(session: AsyncSession, supply: str, day: dt.date, repair: bool = False) -> SupplyTaxes:
    try:
        rates, snap = await sale_taxes(session, supply, day, repair=repair)
    except ValidationError as e:
        return SupplyTaxes(error=e.message)
    return SupplyTaxes(cgst=rates.cgst, sgst=rates.sgst, igst=rates.igst, labels=[t["label"] for t in snap])


async def context(session: AsyncSession, day: dt.date) -> SaleContext:
    out = {s: await _supply_taxes(session, s, day) for s in (INTRA, INTER)}
    repair = {s: await _supply_taxes(session, s, day, repair=True) for s in (INTRA, INTER)}
    employees = (await session.execute(select(Employee).where(
        Employee.is_active.is_(True), Employee.is_deleted.is_(False)).order_by(Employee.name))).scalars().all()
    return SaleContext(bill_date=day, silver_rate=await today_rate(session, day), intra=out[INTRA], inter=out[INTER],
                       repair_intra=repair[INTRA], repair_inter=repair[INTER],
                       employees=[EmployeeOption(id=e.id, code=e.code, name=e.name) for e in employees])


async def employee_for(session: AsyncSession, employee_id: int | None, errors: dict[str, str]) -> Employee | None:
    """ERP-DEV-067: the chosen employee (active, not deleted), or a field error."""
    if employee_id is None:
        errors["employee_id"] = "Choose the employee who made this sale."
        return None
    e = await session.get(Employee, employee_id)
    if e is None or e.is_deleted or not e.is_active:
        errors["employee_id"] = "Choose an active employee."
        return None
    return e


async def own_product_lookup(session: AsyncSession, tag: str) -> OwnProductOut:
    """ERP-DEV-075: the shop piece behind a Tag Number and its Original Net Sale Value."""
    p, item, sale, reason = await own_product.find(session, tag)
    if reason:
        if p is None:
            raise NotFoundError(reason)
        raise ConflictError(reason)
    v = own_product.source_value(item, sale)
    return OwnProductOut(
        product_id=p.id, tag_number=p.tag_number, item_name=item.item_name, category_id=item.category_id,
        category_name=item.category_name, subcategory_id=item.subcategory_id, subcategory_name=item.subcategory_name,
        gross_wt=item.gross_wt, net_wt=item.net_wt, source_value=v, rate_per_g=money(v / Decimal(item.net_wt)),
        source_bill_no=sale.bill_no, source_bill_date=sale.bill_date, source_sale_item_id=item.id)


def piece_input(p: Product) -> pricing.PieceInput:
    return pricing.PieceInput(
        tag=p.tag_number, transaction_type=p.transaction_type, sale_price=p.sale_price,
        purity=Decimal(p.purity.value) if p.purity is not None else None, net_wt=Decimal(p.net_wt or 0),
        wastage=Decimal(p.sale_wastage or 0), wastage_type=p.sale_wastage_type or "%",
        sale_mc=Decimal(p.sale_mc or 0), mc_type=p.sale_mc_type or "/gm",
        purchase_wastage=Decimal(p.wastage or 0), purchase_wastage_type=p.wastage_type or "%")


def edited(ln) -> bool:
    """The request line's Sale MC or Sale Value was edited (owner 2026-12-24)."""
    return getattr(ln, "sale_mc", None) is not None or getattr(ln, "sale_value", None) is not None


def price_edit(tag: str, before: pricing.LinePrice, before_mc, after: pricing.LinePrice, after_mc) -> dict:
    """The audit record of an edited line price: the original and the edited figures."""
    def fig(lp: pricing.LinePrice, mc) -> dict:
        return {"sale_mc": str(money(mc)) if mc is not None and lp.pricing == pricing.CALCULATED else None,
                "mc_value": str(lp.mc_value), "sale_value": str(lp.sale_value)}
    return {"tag": tag, "pricing": before.pricing, "metal_value": str(before.metal_value),
            "original": fig(before, before_mc), "edited": fig(after, after_mc)}


def price_request_line(p: Product, silver_rate, ln) -> tuple[pricing.LinePrice, Decimal, dict | None]:
    """A request line's price: the piece's (``price_line``), with this sale's edited Sale MC or Sale Value when sent
    (``pricing.reprice``). Returns (price, the Sale MC kept on the line, the audit record of the edit or None). Raises
    ``PricingError``."""
    pin = piece_input(p)
    lp = pricing.price_line(pin, silver_rate)
    if not edited(ln):
        return lp, Decimal(p.sale_mc or 0), None
    new, mc = pricing.reprice(lp, tag=p.tag_number, mc_type=pin.mc_type, net_wt=pin.net_wt,
                              sale_mc=ln.sale_mc, sale_value=ln.sale_value)
    mc = Decimal(p.sale_mc or 0) if mc is None else mc
    return new, mc, price_edit(p.tag_number, lp, pin.sale_mc, new, mc)


async def _active_bill_of(session: AsyncSession, product_id: int) -> str | None:
    return (await session.execute(
        select(Sale.bill_no).join(SaleItem, SaleItem.sale_id == Sale.id)
        .where(SaleItem.product_id == product_id, SaleItem.is_active.is_(True),
               SaleItem.exchanged.is_(False)))).scalar_one_or_none()


async def not_sellable_reason(session: AsyncSession, p: Product | None, tag: str = "", *,
                              order_id: int | None = None) -> str | None:
    """Why a piece cannot be sold, or None when it can. A piece reserved for a Product Order is sold
    only on the bill that delivers that order (``order_id``)."""
    if await branches.known(session, p) is None:
        # After the exact lookup: an 8-digit number with a wrong check digit was probably mistyped.
        return numbering.lookup_miss_message(tag, f"No asset has the Tag Number {tag}.")
    if p.status == inventory.STATUS_VOIDED:
        return f"{p.tag_number} was voided and cannot be sold."
    if p.status == inventory.STATUS_REVERSED:
        return f"{p.tag_number} was reversed (its purchase was cancelled) and cannot be sold."
    if p.status == STATUS_SOLD:
        bill = await _active_bill_of(session, p.id)
        return f"{p.tag_number} is already sold{f' on bill {bill}' if bill else ''}."
    if p.status == inventory.STATUS_GIFTED:
        return f"{p.tag_number} was given as a gift and cannot be sold. Cancel the gift first if it came back."
    if p.status == IN_TRANSIT:
        return f"{p.tag_number} is on the way to another branch. It can be sold when it has arrived."
    if p.status == LOST:
        return f"{p.tag_number} was written off as lost on the way to another branch."
    if p.status != inventory.STATUS_IN_STOCK or p.is_deleted or not inventory.is_tagged(p):
        return f"{p.tag_number} is not in stock ({p.status})."
    if name := await branches.elsewhere(session, p.branch_id):
        return f"{p.tag_number} is at {name}. Goods of another branch come here with a Stock Transfer first."
    held = (await reservations.reserved_for(session, [p.id])).get(p.id)
    if held is not None and held[0] != order_id:
        return reservations.reserved_message(p.tag_number, held[1])
    return None


async def sellable(session: AsyncSession, tag: str, user: User) -> SellablePiece:
    tag = (tag or "").strip()
    if not tag:
        raise ValidationError("Enter a Tag Number.")
    p = (await session.execute(select(Product).where(func.upper(Product.tag_number) == tag.upper())
                               .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    reason = await not_sellable_reason(session, p, tag)
    if reason:
        if await branches.known(session, p) is None:
            raise NotFoundError(reason)
        raise ConflictError(reason)
    hsn = (await hsn_codes.for_pieces(session, [p]))[p.id]
    cost = can_view_cost(user)
    fixed = p.sale_price is not None and Decimal(p.sale_price) > 0
    return SellablePiece(
        product_id=p.id, tag_number=p.tag_number, item_name=p.name or "",
        category_name=p.category.name if p.category else "", subcategory_name=p.subcategory.name if p.subcategory else "",
        hsn_code=hsn, transaction_type=p.transaction_type,
        purity=Decimal(p.purity.value) if p.purity else None, purity_label=(p.purity.label or str(p.purity.value)) if p.purity else "",
        pcs=int(p.pcs or 1), gross_wt=Decimal(p.gross_wt or 0), net_wt=Decimal(p.net_wt or 0),
        wastage=Decimal(p.sale_wastage or 0), wastage_type=p.sale_wastage_type or "%",
        purchase_wastage=Decimal(p.wastage or 0), purchase_wastage_type=p.wastage_type or "%",
        sale_mc=Decimal(p.sale_mc or 0), mc_type=p.sale_mc_type or "/gm", sale_price=p.sale_price,
        pricing=pricing.FIXED if fixed else pricing.CALCULATED,
        purchase_value=p.purchase_value if cost else None, gst_cost=p.gst_cost if cost else None, cost_visible=cost)


# ------------------------------------------------------------------ party
@dataclass
class Party:
    type: str
    id: int
    code: str
    name: str
    mobile: str
    address: str
    state: str
    gstin: str


async def load_party(session: AsyncSession, party_type: str, customer_id: int | None, dealer_id: int | None) -> Party:
    if party_type == CUSTOMER:
        if not customer_id or dealer_id:
            raise ValidationError("Choose the customer for this bill.", details={"field_errors": {
                "customer_id": "Choose a customer."}})
        c = (await session.execute(select(Customer).where(Customer.id == customer_id, Customer.is_deleted.is_(False))
                                   .execution_options(populate_existing=True))).unique().scalar_one_or_none()
        if c is None:
            raise ValidationError(f"Customer #{customer_id} was not found.",
                                  details={"field_errors": {"customer_id": "Customer not found."}})
        address = ", ".join(x for x in (c.address, c.city, c.district, c.state, c.pincode) if x)
        return Party(CUSTOMER, c.id, c.code or "", c.name, c.mobile or "", address, c.state or "", c.gstin or "")
    if not dealer_id or customer_id:
        raise ValidationError("Choose the dealer for this bill.", details={"field_errors": {
            "dealer_id": "Choose a dealer."}})
    d = (await session.execute(select(Dealer).where(Dealer.id == dealer_id, Dealer.is_deleted.is_(False))
                               .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if d is None:
        raise ValidationError(f"Dealer #{dealer_id} was not found.",
                              details={"field_errors": {"dealer_id": "Dealer not found."}})
    parts = [d.address1, d.address2, d.landmark, d.district, d.state, d.pincode]
    return Party(DEALER, d.id, d.short_code or "", d.name, d.contact_number or "",
                 ", ".join(x for x in parts if x), d.state or "", gstin_rules.normalise(d.gstin_number))


# ------------------------------------------------------------------ create
class _Replayed(Exception):
    def __init__(self, sale_id: int):
        self.sale_id = sale_id


async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> int | None:
    sale = (await session.execute(select(Sale).where(Sale.idempotency_key == key)
                                  .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if sale is None:
        return None
    if sale.created_by != actor or sale.request_hash != req_hash:
        raise IdempotencyConflictError(
            "This request key was already used for a different bill. Nothing was saved by this request.",
            details={"saved": False})
    return sale.id


async def create(session: AsyncSession, body: SaleCreate, actor: User, *, idempotency_key: str | None,
                 before_commit: Callable[[Sale], Awaitable[None]] | None = None,
                 supply_date: dt.date | None = None) -> tuple[int, bool]:
    """Save a new bill once per idempotency key. Returns (id, replayed). ``before_commit`` runs inside the same
    transaction, just before it is committed; if it raises, nothing is saved (ERP-DEV-094: coupons)."""
    key = check_key(idempotency_key)
    req_hash = request_hash(body)
    done = await _replay(session, key, req_hash, actor.id)
    if done is not None:
        return done, True
    try:
        return await _create(session, body, actor, key, req_hash, before_commit, supply_date=supply_date), False
    except _Replayed as r:
        await session.rollback()
        await session.refresh(actor)     # a rollback expires the user; the answer still reads its rights
        return r.sale_id, True
    except IntegrityError:
        await session.rollback()     # a concurrent request with the same key committed first
        await session.refresh(actor)
        done = await _replay(session, key, req_hash, actor.id)
        if done is not None:
            return done, True
        raise


async def create_missed(session: AsyncSession, body: MissedSale, actor: User, *, idempotency_key: str | None) -> tuple[int, bool]:
    """GST Phase 1B: the bill, its invoice, stock and payments are dated today; the real date is printed
    on the invoice and the case is listed in GST → Reconciliation. It never enters the earlier month."""
    today = business_today()
    start = await options.register_start(session)
    if start is None or start > today:
        raise ConflictError("A missed sale is entered only after the GST register has started. Before that, use Add Sale.")
    if not await options.register_on(session):
        raise ConflictError("The GST register is switched off. A missed sale needs its invoice: switch the register on first.")
    if body.bill_date not in (None, today):
        raise ValidationError("A missed sale is dated today.", details={"field_errors": {"bill_date": "must be today"}})
    if not start <= body.supply_date < today.replace(day=1):
        raise ValidationError("The real date must be in an earlier month of the GST register.", details={"field_errors": {
            "supply_date": f"must be from {start:%d-%m-%Y} to the end of last month"}})
    if body.order_id is not None:          # an order handed over then, whose bill was forgotten: delivered with this bill
        taken = (await session.execute(select(ProductOrder.order_date).where(ProductOrder.id == body.order_id))).scalar()
        if taken is not None and body.supply_date < taken:
            raise ValidationError("The real date is before the order was taken.", details={"field_errors": {
                "supply_date": f"cannot be before {taken:%d-%m-%Y}, the day the order was taken"}})
    return await create(session, body, actor, idempotency_key=idempotency_key, supply_date=body.supply_date)


async def _purchase_ids(session: AsyncSession, product_ids: list[int]) -> list[int]:
    return sorted({pid for pid in (await session.execute(
        select(PurchaseItem.purchase_id).join(Product, Product.purchase_item_id == PurchaseItem.id)
        .where(Product.id.in_(product_ids)))).scalars() if pid})


async def lock_for_sale(session: AsyncSession, product_ids: list[int], party_type: str, party_id: int,
                        bid: int | None, sale_ids: list[int] | None = None, order_id: int | None = None,
                        disbursement_id: int | None = None) -> None:
    """Lock order: purchases (ascending id) -> sale bills (the source bills of own-product
    exchange rows, ascending id) -> the Product Order delivered -> the scheme chit -> its disbursement ->
    branch -> party."""
    for pid in await _purchase_ids(session, product_ids):
        await lock_row(session, Purchase, pid, "updated_at")
    for sid in sorted(set(sale_ids or [])):
        await lock_row(session, Sale, sid, "updated_at")
    if order_id is not None:
        await reservations.locked(session, order_id)
    if disbursement_id is not None:
        await scheme.locked(session, disbursement_id)
    if bid is not None:
        await lock_row(session, Branch, bid, "code")
    await lock_row(session, Customer if party_type == CUSTOMER else Dealer, party_id, "updated_at")


class SchemeQuote(Exception):
    """``_create(..., quote=True)`` stops here, before anything is written: the figures a scheme bill would get
    (Batch C). Raised, never returned, so no write can follow it."""

    def __init__(self, figures: dict):
        super().__init__("quote")
        self.figures = figures


async def _create(session: AsyncSession, body: SaleCreate, actor: User, key: str, req_hash: str,
                  before_commit: Callable[[Sale], Awaitable[None]] | None = None, quote: bool = False,
                  supply_date: dt.date | None = None) -> int:
    errors: dict[str, str] = {}
    day = body.bill_date or business_today()
    if day > business_today():
        raise ValidationError("The bill date cannot be in the future.", details={"field_errors": {
            "bill_date": "cannot be in the future"}})
    await tax_docs.check_date(session, day)
    product_ids = [ln.product_id for ln in body.lines]
    dupes = {pid for pid in product_ids if product_ids.count(pid) > 1}
    if dupes:
        raise ValidationError("The same piece is on the bill more than once. Each tag can be sold once per bill.")
    party = await load_party(session, body.party_type, body.customer_id, body.dealer_id)
    bid = await (branches.current_id if body.order_id else branches.new_work_id)(session)      # an order's delivery is no new work
    # ERP-DEV-075: the bills the shop's own pieces were sold on are locked too.
    source_bills = [src.id for x in body.exchange if x.own_product
                    for _, _, src, _ in [await own_product.find(session, x.tag_number or "")] if src is not None]
    await lock_for_sale(session, product_ids, party.type, party.id, bid, source_bills, body.order_id,
                        body.scheme.disbursement_id if body.scheme else None)
    done = await _replay(session, key, req_hash, actor.id)          # re-checked under the locks
    if done is not None:
        raise _Replayed(done)
    party = await load_party(session, body.party_type, body.customer_id, body.dealer_id)
    delivery = await billing.prepare(session, body, party.type, party.id, day, errors)
    repair = delivery is not None and delivery.is_repair
    if not body.lines and not repair:
        errors["lines"] = "Add at least one item to the bill."
    # Savings Scheme (Batch C): a closed chit's disbursement pays part of the bill (mode "Chit").
    use: scheme.BillUse | None = None
    if body.scheme is not None:
        chit, disb = await scheme.locked(session, body.scheme.disbursement_id)       # already locked: a re-read
        if repair:
            errors["scheme"] = "A Repair bill cannot be paid from a savings scheme."
        elif delivery is not None:
            errors["scheme"] = (f"This bill delivers {delivery.order.order_no}: transfer the scheme to the order as an "
                                "advance while it is open, not on its bill.")
        else:
            scheme.check_use(chit, disb, customer_id=party.id if party.type == CUSTOMER else None, errors=errors)
        use = scheme.BillUse(chit, disb, scheme.effective_type(chit, disb), None)
    raise_field_errors(errors, "Cannot save this bill: ")

    # Pieces, re-read under the locks.
    pieces = {p.id: p for p in (await session.execute(
        select(Product).where(Product.id.in_(product_ids))
        .execution_options(populate_existing=True))).unique().scalars()}
    for i, ln in enumerate(body.lines):
        reason = await not_sellable_reason(session, pieces.get(ln.product_id), f"#{ln.product_id}",
                                           order_id=body.order_id)
        if reason:
            errors[f"lines.{i}"] = reason
    employee = (None if quote and body.employee_id is None
                else await employee_for(session, body.employee_id, errors))
    raise_field_errors(errors, "Cannot save this bill: ")

    # Party, B2B and supply.
    gstin = body.buyer_gstin or (party.gstin if body.b2b else "")
    if body.b2b:
        if not gstin:
            errors["buyer_gstin"] = "A B2B bill needs the buyer's GSTIN."
        else:
            try:
                gstin = gstin_rules.check(gstin, required=True)
            except ValueError as e:
                errors["buyer_gstin"] = f"Buyer GSTIN: {e}."
            else:
                # A number typed on the bill is a new one: its check character must fit too (GST Phase 1A).
                if gstin != gstin_rules.normalise(party.gstin) and (why := gstin_rules.problem(gstin)):
                    errors["buyer_gstin"] = f"Buyer {why}."
    rates, tax_snapshot = await sale_taxes(session, body.supply, day, repair=repair)
    place = await tax_docs.check_supply(
        session, day, supply_type=body.supply, party=party, gstin=gstin if body.b2b else "", repair=repair,
        delivery_mode=body.delivery_mode, delivery_address=body.delivery_address,
        delivery_state=body.delivery_state_code, reason=body.supply_reason, errors=errors)

    # Silver Rate: the one sent, or the bill date's 99.9 rate (never an older day's).
    needs_rate = (delivery is None and any(not (pieces[ln.product_id].sale_price and Decimal(pieces[ln.product_id].sale_price) > 0)
                     for ln in body.lines)) or any(x.rate_per_g is None and not x.own_product for x in body.exchange)
    if use is not None and (use.disb.basis == "WEIGHT" or use.kind in scheme.WAIVER_TYPES):
        needs_rate = True         # grams are valued, and wastage waived, at the bill's Silver Rate
    silver_rate = body.silver_rate
    if silver_rate is not None and silver_rate <= 0:
        errors["silver_rate"] = "The Silver Rate must be greater than 0."
        silver_rate = None
    elif silver_rate is None and needs_rate:
        silver_rate = await today_rate(session, day)
        if silver_rate is None:
            errors["silver_rate"] = (f"Enter the Silver Rate: no 99.9 rate is set for {day:%d-%m-%Y}, and this "
                                     "bill has pieces or exchange rows priced from it.")

    # Lines.
    hsn = await hsn_codes.for_pieces(session, pieces.values())
    priced: list[tuple[Product, pricing.LinePrice, str]] = []
    kept_mc: dict[int, Decimal] = {}          # owner 2026-12-24: an edited line's Sale MC, by line index
    price_edits: list[dict] = []
    # An order bill's lines carry their share of the taxable value of its GST-inclusive total.
    shares = pricing.order_totals(delivery.prices, rates=rates)[0] if delivery is not None and not repair else []
    for i, ln in enumerate(body.lines):
        p = pieces[ln.product_id]
        code = hsn[p.id]
        if not code:
            errors[f"lines.{i}"] = (f"{p.tag_number}: its category has no HSN code, so it "
                                    "cannot be billed. Add one and try again.")
            continue
        if delivery is not None:
            if edited(ln):
                errors[f"lines.{i}"] = (f"{p.tag_number}: this bill delivers an order, so its price is the final "
                                        "price entered; the Sale MC and Sale Value cannot be edited.")
                continue
            priced.append((p, pricing.LinePrice(pricing.FIXED, None, _ZERO, _ZERO, _ZERO, shares[i]), code))
            continue
        try:
            lp, kept_mc[i], rec = price_request_line(p, silver_rate, ln)
            priced.append((p, lp, code))
            if rec is not None:
                price_edits.append(rec)
        except pricing.PricingError as e:
            if f"lines.{i}" not in errors and "silver_rate" not in errors:
                errors[f"lines.{i}"] = str(e)
    raise_field_errors(errors, "Cannot save this bill: ")

    # Savings Scheme waiver (the two NO_ types): a pre-GST line discount on each covered line.
    if use is not None:
        use.rate = money(silver_rate) if silver_rate is not None else None
        await scheme.waivers(session, use, [(i, p, piece_input(p), lp, ln) for i, (ln, (p, lp, _))
                                            in enumerate(zip(body.lines, priced))], body.scheme.cover_lines, errors)
        if use.waiver_total > 0 and body.discount_mode in (D_PERCENT, D_FINAL):
            errors["discount_mode"] = ("The scheme waives wastage and making charge as line discounts, so a bill % or "
                                       "Final Amount discount cannot be used with it. Use line discounts on the other "
                                       "items.")
        if body.scheme.expected_waiver is not None and money(body.scheme.expected_waiver) != use.waiver_total:
            errors["scheme"] = (f"The scheme waiver is now {use.waiver_total:,.2f}, not "
                                f"{money(body.scheme.expected_waiver):,.2f} as shown. Nothing was saved: check the bill "
                                "again.")
        raise_field_errors(errors, "Cannot save this bill: ")

    # Discounts (one mode per bill; a mix is refused, also through the API).
    mode = body.discount_mode
    waived = use is not None and use.waiver_total > 0
    if waived:
        mode = D_LINE             # the waiver is a line discount; the other lines keep theirs (0 when none)
    has_line = [ln.discount_type is not None or ln.discount_value is not None for ln in body.lines]
    discounts: list[Decimal] = []
    if waived:
        for i, (ln, (_, lp, _)) in enumerate(zip(body.lines, priced)):
            w = use.waiver_of(i)
            if w > 0 or ln.discount_type is None or ln.discount_value is None:
                discounts.append(w)
                continue
            try:
                discounts.append(pricing.line_discount(lp.sale_value, ln.discount_type, ln.discount_value))
            except pricing.PricingError as e:
                errors[f"lines.{i}.discount"] = f"{pieces[ln.product_id].tag_number}: {e}"
                discounts.append(_ZERO)
        if body.discount_pct is not None or body.final_amount is not None:
            errors["discount_mode"] = "Line discounts and a bill discount cannot be used together."
    elif mode == D_LINE:
        for i, (ln, (_, lp, _)) in enumerate(zip(body.lines, priced)):
            if ln.discount_type is None or ln.discount_value is None:
                errors[f"lines.{i}.discount"] = "Enter a discount for every line (0 allowed) or use a bill discount."
                discounts.append(_ZERO)
                continue
            try:
                discounts.append(pricing.line_discount(lp.sale_value, ln.discount_type, ln.discount_value))
            except pricing.PricingError as e:
                errors[f"lines.{i}.discount"] = f"{pieces[ln.product_id].tag_number}: {e}"
                discounts.append(_ZERO)
        if body.discount_pct is not None or body.final_amount is not None:
            errors["discount_mode"] = "Line discounts and a bill discount cannot be used together."
    else:
        if any(has_line):
            errors["discount_mode"] = "Line discounts and a bill discount cannot be used together."
        discounts = [_ZERO for _ in body.lines]
        if mode == D_NONE and (body.discount_pct is not None or body.final_amount is not None):
            errors["discount_mode"] = "Choose the bill discount type (% or Final Amount)."
        if mode == D_PERCENT and body.final_amount is not None:
            errors["discount_mode"] = "Use either a discount % or a Final Amount, not both."
        if mode == D_FINAL and body.discount_pct is not None:
            errors["discount_mode"] = "Use either a discount % or a Final Amount, not both."

    # Exchange rows. Own products (ERP-DEV-075) carry (piece, source line, Original Net Sale Value).
    exchange: list[tuple[int, object, pricing.ExchangeRow, str, str, tuple | None]] = []
    taken: set[int] = set()
    for i, x in enumerate(body.exchange):
        if x.own_product:
            p, item, src, reason = await own_product.find(session, x.tag_number or "")
            if reason is None and p.id in taken:
                reason = f"{p.tag_number} is taken back twice on this bill."
            if reason:
                errors[f"exchange.{i}.tag_number"] = f"Exchange row {i + 1}: {reason}"
                continue
            taken.add(p.id)
            try:
                row = own_product.row(item, src, x.purity_pct)
            except pricing.PricingError as e:
                errors[f"exchange.{i}"] = f"Exchange row {i + 1}: {e}"
                continue
            exchange.append((i, x, row, item.category_name, item.subcategory_name,
                             (p, item, own_product.source_value(item, src))))
            continue
        if x.gross_wt is None:
            errors[f"exchange.{i}.gross_wt"] = f"Exchange row {i + 1}: enter the Gross Wt."
            continue
        cat = sub = None
        if x.category_id:
            cat = await session.get(ProductCategory, x.category_id)
            if cat is None or cat.is_deleted:
                errors[f"exchange.{i}.category_id"] = f"Exchange row {i + 1}: category not found."
        if x.subcategory_id:
            sub = await session.get(ProductSubcategory, x.subcategory_id)
            if sub is None or sub.is_deleted:
                errors[f"exchange.{i}.subcategory_id"] = f"Exchange row {i + 1}: subcategory not found."
            elif x.category_id and sub.category_id and sub.category_id != x.category_id:
                errors[f"exchange.{i}.subcategory_id"] = (f"Exchange row {i + 1}: the subcategory does not belong "
                                                          "to the chosen category.")
        rate = x.rate_per_g
        if rate is None:
            if silver_rate is None:
                continue          # reported under silver_rate
            rate = pricing.default_exchange_rate(silver_rate, x.purity_pct) if x.purity_pct > 0 else _ZERO
        try:
            row = pricing.exchange_row(x.gross_wt, x.less_wt, x.purity_pct, rate)
        except pricing.PricingError as e:
            errors[f"exchange.{i}"] = f"Exchange row {i + 1}: {e}"
            continue
        exchange.append((i, x, row, cat.name if cat is not None else "", sub.name if sub is not None else "", None))
    raise_field_errors(errors, "Cannot save this bill: ")

    exchange_total = sum((row.value for _, _, row, *_ in exchange), _ZERO)
    try:
        t = (pricing.totals([delivery.repair_charge], [_ZERO], mode=D_NONE, rates=rates) if repair else
             pricing.order_totals(delivery.prices, rates=rates, exchange_value=exchange_total)[1]
             if delivery is not None else
             pricing.totals([lp.sale_value for _, lp, _ in priced], discounts, mode=mode, rates=rates,
                            discount_pct=body.discount_pct, final_amount=body.final_amount,
                            exchange_value=exchange_total))
    except pricing.PricingError as e:
        raise ValidationError(f"Cannot save this bill: {e}", details={"field_errors": {"discount_mode": str(e)}})
    # ERP-DEV-074: a bill % / Final Amount discount is shared over the lines by Sale Value.
    allocated = mode in (D_PERCENT, D_FINAL)
    if allocated:
        discounts = pricing.allocate(t.bill_discount, [lp.sale_value for _, lp, _ in priced])
    await tax_docs.check_new(session, day, party=party, b2b=body.b2b, taxable=t.taxable,
                             rate=rates.cgst + rates.sgst + rates.igst,
                             codes={} if repair else {f"lines.{i}": code for i, (_, _, code) in enumerate(priced)},
                             errors=errors)
    raise_field_errors(errors, "Cannot save this bill: ")

    # A Product Order's advance is applied first (read here under the order's lock).
    advance = _ZERO
    if delivery is not None:
        billing.settle(delivery, t.net_payable, body, errors, MONEY_MODES)
        advance = delivery.applied
    payable = money(t.net_payable - advance)
    # Then the savings scheme, after GST (not money: never in the Day Book, never Customer Credit).
    scheme_paid = _ZERO
    if use is not None:
        scheme_paid = scheme.pay(use, payable, body.scheme.amount, errors)
        if (not errors and body.scheme.expected_amount is not None
                and money(body.scheme.expected_amount) != scheme_paid):
            errors["scheme"] = (f"The scheme now pays {scheme_paid:,.2f}, not {money(body.scheme.expected_amount):,.2f} "
                                "as shown. Nothing was saved: check the bill again.")
        raise_field_errors(errors, "Cannot save this bill: ")
        if quote:
            raise SchemeQuote({"use": use, "totals": t, "payable_before": payable, "amount": scheme_paid,
                               "lines": [(p.tag_number, lp.sale_value, d) for (p, lp, _), d in zip(priced, discounts)]})
        payable = money(payable - scheme_paid)

    # Payments.
    seen: set[str] = set()
    paid, credit = _ZERO, _ZERO
    for i, pay in enumerate(body.payments):
        f = f"payments.{i}"
        if pay.mode not in PAYMENT_MODES:
            errors[f] = f"Choose a payment mode: {', '.join(PAYMENT_MODES)}."
        elif pay.mode in seen:
            errors[f] = f"{pay.mode} is entered twice; enter one amount per payment mode."
        elif pay.amount <= 0:
            errors[f] = f"{pay.mode}: the amount must be greater than 0."
        elif pay.mode == CUSTOMER_BALANCE and party.type != CUSTOMER:
            errors[f] = "Customer Balance can be used only on customer bills."
        seen.add(pay.mode)
        if pay.mode == CUSTOMER_BALANCE:
            credit += pay.amount
        else:
            paid += pay.amount
    paid, credit = money(paid), money(credit)
    if body.payments and payable == 0 and not errors:
        errors["payments"] = (f"Nothing is payable on this bill (the {'order advance' if advance > 0 else 'scheme' if scheme_paid > 0 else 'exchange'} "
                              "covers it), so no payment can be entered.")
    elif paid + credit > payable and not errors:
        errors["payments"] = (f"The payments ({paid + credit:,.2f}) are more than the "
                              f"{'amount left after the advance' if advance > 0 else 'Net Payable'} ({payable:,.2f}).")
    if credit > 0 and not errors:
        available = cledger.available_credit(await cledger.balance(session, party.id))
        if credit > available:
            errors["payments"] = (f"Customer Balance: only {available:,.2f} of credit is available; "
                                  f"{credit:,.2f} was entered.")
    raise_field_errors(errors, "Cannot save this bill: ")

    status = pricing.payment_status(t.net_payable, money(paid + advance + scheme_paid), credit)
    delivered = [ln.delivered for ln in body.lines]

    # Due date (owner 2026-12-12): required when an amount is left due, on or after the bill
    # date; not kept on a bill with nothing due.
    due_date = None
    if status.amount_due > 0:
        if body.due_date is None:
            errors["due_date"] = f"Choose the due date for the {status.amount_due:,.2f} left due."
        elif body.due_date < day:
            errors["due_date"] = "The due date cannot be before the bill date."
        else:
            due_date = body.due_date
    # Exchange excess (owner 2026-12-12): credit to the party, or paid out now in cash.
    excess_settlement, payout_mode = "", ""
    if t.exchange_excess > 0:
        excess_settlement = body.excess_settlement
        if excess_settlement == EXCESS_CASH:
            payout_mode = body.excess_payout_mode
            if payout_mode not in PAYOUT_MODES:
                errors["excess_payout_mode"] = (f"Choose how the excess {t.exchange_excess:,.2f} is paid out: "
                                                f"{', '.join(PAYOUT_MODES)}.")
            await tax_docs.check_cash(session, party.type, party.id, day, t.exchange_excess, payout_mode)
    raise_field_errors(errors, "Cannot save this bill: ")

    # Cost and markup (internal).
    lines_out = []
    markups: list[Decimal | None] = []
    for ln, (p, lp, code), disc in zip(body.lines, priced, discounts):
        line_value = lp.sale_value - disc
        m, pct = pricing.markup(line_value, p.purchase_value, p.gst_cost)
        markups.append(m)
        lines_out.append((ln, p, lp, code, disc, line_value, m, pct))
    known = all(m is not None for m in markups)
    pv_total = money(sum((Decimal(p.purchase_value) for _, p, *_ in lines_out), _ZERO)) if known else None
    gst_cost = money(sum((Decimal(p.gst_cost) for _, p, *_ in lines_out), _ZERO))
    # Line values already carry their share of a bill discount: it is not deducted again.
    bill_markup = money(sum(markups, _ZERO) - (_ZERO if allocated else t.bill_discount)) if known else None
    if repair:
        # No stock piece and no acquisition cost: the repair charge is all margin (no inventory cost of goods).
        pv_total, bill_markup = _ZERO, t.taxable

    settings, _, _ = await print_settings.current(session, branch_id=bid)
    g = settings.general
    now = dt.datetime.now(dt.timezone.utc)
    sale = Sale(
        bill_no=await numbers.issue(session, numbers.SALE, day, bid), bill_date=day, branch_id=bid, party_type=party.type,
        customer_id=party.id if party.type == CUSTOMER else None, dealer_id=party.id if party.type == DEALER else None,
        party_code=party.code, party_name=party.name, party_mobile=party.mobile, party_address=party.address,
        party_state=party.state, b2b=body.b2b, buyer_gstin=gstin if body.b2b else "", supply=body.supply,
        seller=await gst.seller(session, g, day), branch_print=await print_settings.place(session, bid),
        silver_rate=silver_rate, employee_id=employee.id, employee_name=employee.name, taxes=tax_snapshot, cgst_rate=rates.cgst, sgst_rate=rates.sgst, igst_rate=rates.igst,
        subtotal=t.subtotal, discount_mode=mode, discount_pct=body.discount_pct if mode == D_PERCENT else None,
        final_amount=body.final_amount if mode == D_FINAL else None, line_discount=t.line_discount,
        bill_discount=t.bill_discount, taxable_value=t.taxable, cgst=t.cgst, sgst=t.sgst, igst=t.igst,
        bill_total=t.bill_total, exchange_value=t.exchange_value, net_payable=t.net_payable,
        exchange_excess=t.exchange_excess, purchase_value=pv_total, gst_cost=gst_cost, markup=bill_markup,
        amount_paid=paid, credit_used=credit, amount_due=status.amount_due, payment_status=status.payment_status,
        due_date=due_date, excess_settlement=excess_settlement, excess_payout_mode=payout_mode,
        delivery_status="delivered" if repair else pricing.delivery_status(delivered), status=ACTIVE,
        remark=body.remark, order_id=body.order_id, order_advance=advance, scheme_paid=scheme_paid,
        repair_charge=delivery.repair_charge if repair else None,
        **({} if place is None else dict(
            buyer_state_code=place.buyer_state, delivery_mode=place.delivery_mode, delivery_address=place.delivery_address,
            delivery_state_code=place.delivery_state, supply_rule=place.rule, supply_reason=place.reason)),
        idempotency_key=key, request_hash=req_hash, created_by=actor.id, updated_by=actor.id)
    sale.supply_date = supply_date            # a missed sale of an earlier month (GST Phase 1B)
    session.add(sale)
    await session.flush()
    event = SaleEvent(sale_id=sale.id, event_no=1, kind=EV_SALE, event_date=day, created_by=actor.id,
                      details={"lines": len(body.lines), "exchange_rows": len(exchange),
                               "employee": employee.name,
                               "taken_back": [own[0].tag_number for *_, own in exchange if own],
                               **({"order_no": delivery.order.order_no, "order_advance": str(advance)}
                                  if delivery is not None else {}),
                               **({"repair_charge": str(delivery.repair_charge)} if repair else {}),
                               **({"price_edits": price_edits} if price_edits else {})})
    session.add(event)
    await session.flush()

    for n, (ln, p, lp, code, disc, line_value, m, pct) in enumerate(lines_out, start=1):
        session.add(SaleItem(
            sale_id=sale.id, line_no=n, product_id=p.id, is_active=True, tag_number=p.tag_number,
            item_name=p.name or "", transaction_type=p.transaction_type, category_id=p.category_id,
            category_name=p.category.name if p.category else "", subcategory_id=p.subcategory_id,
            subcategory_name=p.subcategory.name if p.subcategory else "", hsn_code=code,
            purity_id=p.purity_id, purity=Decimal(p.purity.value) if p.purity else None, pcs=int(p.pcs or 1),
            gross_wt=Decimal(p.gross_wt or 0), net_wt=Decimal(p.net_wt or 0), wastage=Decimal(p.sale_wastage or 0),
            wastage_type=p.sale_wastage_type or "%", wastage_wt=lp.wastage_wt, sale_mc=kept_mc.get(n - 1, Decimal(p.sale_mc or 0)),
            mc_type=p.sale_mc_type or "/gm", pricing=lp.pricing,
            sale_price=p.sale_price if delivery is None else lp.sale_value,
            order_price=None if delivery is None else delivery.prices[n - 1], line_rate=lp.line_rate,
            silver_rate=lp.silver_rate, pricing_purity=lp.pricing_purity,
            metal_value=lp.metal_value, mc_value=lp.mc_value, sale_value=lp.sale_value,
            discount_type=(DISC_SCHEME if waived and use.waiver_of(n - 1) > 0 else
                           (ln.discount_type if not waived or ln.discount_type is not None else None)
                           if mode == D_LINE else (DISC_BILL if allocated else None)),
            discount_input=(disc if waived and use.waiver_of(n - 1) > 0 else
                            (money(ln.discount_value) if ln.discount_type == pricing.AMOUNT else ln.discount_value)
                            if mode == D_LINE else None),
            discount_amount=disc, line_value=line_value, purchase_value=p.purchase_value, gst_cost=p.gst_cost, markup=m,
            markup_pct=pct,
            delivered=ln.delivered, delivered_at=now if ln.delivered else None,
            delivered_by=actor.id if ln.delivered else None))
    taken_back: list[OldSilverItem] = []
    for n, (i, x, row, cat_name, sub_name, own) in enumerate(exchange, start=1):
        osi = OldSilverItem(
            sale_id=sale.id, line_no=n, category_id=own[1].category_id if own else x.category_id,
            category_name=cat_name, subcategory_id=own[1].subcategory_id if own else x.subcategory_id,
            subcategory_name=sub_name,
            gross_wt=row.gross_wt, less_wt=row.less_wt, net_wt=row.net_wt, purity_pct=row.purity,
            rate_per_g=row.rate, pure_wt=row.pure_wt, value=row.value,
            status=OS_RESTOCKED if own else OS_RECEIVED, own_product=bool(own),
            product_id=own[0].id if own else None, source_sale_item_id=own[1].id if own else None,
            source_value=own[2] if own else None)
        session.add(osi)
        if own:
            taken_back.append(osi)
    await session.flush()
    # ERP-DEV-075: the shop's own pieces go back to stock (the same asset and Tag Number).
    tags = {own[0].id: own[0].tag_number for *_, own in exchange if own}
    for osi in taken_back:
        await own_product.restore(session, osi, sale, actor.id, tags.get(osi.product_id, ""))

    # Ledger entries.
    entries = await post_sale_entries(session, sale, event, party, credit=credit, actor=actor.id)
    for pay in body.payments:
        session.add(SalePayment(sale_id=sale.id, event_id=event.id, kind=K_PAYMENT, mode=pay.mode, amount=pay.amount,
                                reference=pay.reference,
                                ledger_entry_id=entries.get("credit_used") if pay.mode == CUSTOMER_BALANCE else None))
    if excess_settlement == EXCESS_CASH:
        session.add(SalePayment(sale_id=sale.id, event_id=event.id, kind=K_PAYOUT, mode=payout_mode,
                                amount=t.exchange_excess, reference=""))

    # Pieces: in_stock -> sold (compare-and-set).
    for p, *_ in priced:
        res = await session.execute(
            update(Product).where(Product.id == p.id, Product.status == inventory.STATUS_IN_STOCK,
                                  Product.gst_cost == p.gst_cost, Product.is_deleted.is_(False))
            .values(status=STATUS_SOLD, updated_by=actor.id).execution_options(synchronize_session=False))
        if res.rowcount != 1:
            raise ConflictError(f"{p.tag_number} is no longer in stock. Nothing was saved.")
        await record_audit(session, actor_user_id=actor.id, action="sold", entity_type="product", entity_id=p.id,
                           before={"status": inventory.STATUS_IN_STOCK},
                           after={"status": STATUS_SOLD, "bill_no": sale.bill_no, "sale_id": sale.id})
    if delivery is not None:
        await billing.complete(session, delivery, sale, actor.id)
    if use is not None:
        e = await scheme.record_bill(session, use, sale, actor.id)
        event.details = {**(event.details or {}), "scheme": {"disb_no": use.disb.disb_no, "amount": str(scheme_paid),
                                                             "waiver": str(use.waiver_total), "entry_id": e.id}}
    # After the compare-and-set: a piece reserved meanwhile for an order is refused here.
    await reservations.refuse_reserved(session, product_ids)
    event.details = {**(event.details or {}), "ledger_entries": entries.get("ids", [])}
    await record_audit(session, actor_user_id=actor.id, action="create", entity_type=ENTITY, entity_id=sale.id,
                       after={"bill_no": sale.bill_no, "party": f"{party.type}:{party.id}",
                              "bill_total": str(sale.bill_total), "net_payable": str(sale.net_payable),
                              "amount_paid": str(paid), "credit_used": str(credit),
                              **({"scheme_paid": str(scheme_paid)} if use is not None else {}),
                              "amount_due": str(sale.amount_due), "tags": [p.tag_number for p, *_ in priced],
                              **({"price_edits": price_edits} if price_edits else {}),
                              "ledger_entries": entries.get("ids", [])})
    if before_commit is not None:
        await before_commit(sale)
    await tax_docs.on_created(session, sale, event, actor.id)         # GST Phase 1B: the number series are locked last
    if supply_date is not None:
        await corrections.missed_sale(session, sale, body.reason, actor.id)
    await session.commit()
    return sale.id


async def post_sale_entries(session: AsyncSession, sale: Sale, event: SaleEvent, party: Party, *, credit: Decimal,
                            actor: int) -> dict:
    """Ledger entries of a new bill: the amount due (Dr), credit used (Dr, customer only)
    and an exchange excess kept as credit (Cr; one paid out in cash posts nothing). Customer bills post to the customer ledger; dealer bills
    to the dealer ledger (money only, source "sale")."""
    out: dict = {"ids": []}
    rows: list[tuple[str, Decimal, str]] = []
    if sale.amount_due > 0:
        rows.append((cledger.OP_SALE_DUE, -sale.amount_due, f"Balance due on bill {sale.bill_no}"))
    if credit > 0:
        rows.append((cledger.OP_CREDIT_USED, -credit, f"Customer Balance used on bill {sale.bill_no}"))
    if sale.exchange_excess > 0 and sale.excess_settlement == EXCESS_CREDIT:
        rows.append((cledger.OP_EXCHANGE_CREDIT, sale.exchange_excess,
                     f"Exchange worth more than bill {sale.bill_no}"))
    for op, amount, narration in rows:
        if party.type == CUSTOMER:
            e = cledger.CustomerLedgerEntry(
                customer_id=party.id, entry_date=sale.bill_date, source_type=SOURCE, source_id=sale.id,
                source_ref=sale.bill_no, event_id=event.id, operation=op, amount=amount, narration=narration,
                created_by=actor)
        else:
            e = dledger.DealerLedgerEntry(
                dealer_id=party.id, entry_date=sale.bill_date, source_type=SOURCE, source_id=sale.id,
                source_ref=sale.bill_no, operation=op, value=amount, metal=_ZERO, narration=narration,
                created_by=actor)
        session.add(e)
        await session.flush()
        out["ids"].append(e.id)
        if op == cledger.OP_CREDIT_USED:
            out["credit_used"] = e.id
    return out


# ------------------------------------------------------------------ read
async def load(session: AsyncSession, sale_id: int) -> Sale:
    s = (await session.execute(select(Sale).where(Sale.id == sale_id, Sale.is_deleted.is_(False))
                               .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if s is None:
        raise NotFoundError("Bill not found")
    return s


async def payments_of(session: AsyncSession, sale_id: int) -> list[tuple[SalePayment, SaleEvent]]:
    return list((await session.execute(
        select(SalePayment, SaleEvent).join(SaleEvent, SalePayment.event_id == SaleEvent.id)
        .where(SalePayment.sale_id == sale_id).order_by(SaleEvent.event_no, SalePayment.id))).all())


async def events_of(session: AsyncSession, sale_id: int) -> list[SaleEvent]:
    return list((await session.execute(select(SaleEvent).where(SaleEvent.sale_id == sale_id)
                                       .order_by(SaleEvent.event_no))).scalars())


def _line_out(item: SaleItem, cost: bool) -> SaleLineOut:
    out = SaleLineOut.model_validate(item)
    if not cost:
        out = out.model_copy(update={"purchase_value": None, "gst_cost": None, "markup": None, "markup_pct": None})
    return out


async def detail(session: AsyncSession, sale_id: int, user: User) -> SaleDetail:
    s = await load(session, sale_id)
    cost, at = can_view_cost(user), await branches.names(session)
    pays = await payments_of(session, s.id)
    events = await events_of(session, s.id)
    names = await user_names(session, {s.created_by, s.cancelled_by, *(e.created_by for e in events)})
    return SaleDetail(
        **{f: getattr(s, f) for f in (
            "id", "branch_id", "bill_no", "bill_date", "party_type", "customer_id", "dealer_id", "party_code", "party_name",
            "party_mobile", "party_address", "party_state", "b2b", "buyer_gstin", "supply", "silver_rate", "taxes",
            "cgst_rate", "sgst_rate", "igst_rate", "subtotal", "discount_mode", "discount_pct", "final_amount",
            "line_discount", "bill_discount", "taxable_value", "cgst", "sgst", "igst", "bill_total",
            "exchange_value", "net_payable", "exchange_excess", "amount_paid", "credit_used", "amount_due",
            "dealer_settled", "payment_status", "delivery_status", "status", "remark", "cancel_reason", "cancelled_at",
            "cancel_settlement", "created_at", "due_date", "excess_settlement", "excess_payout_mode",
            "employee_id", "employee_name", "order_id", "order_advance", "scheme_paid", "repair_charge",
            "delivery_address", "delivery_state_code", "supply_reason")},
        delivery_mode=s.delivery_mode or "", branch_name=at.get(s.branch_id, ""),
        scheme=await scheme.on_bill(session, s.id) if s.scheme_paid > 0 else None,
        order_no=(await order_nos(session, [s.order_id])).get(s.order_id, ""),
        repair_summary=await repair_summary(session, s),
        cancelled_by_name=names.get(s.cancelled_by, ""), created_by_name=names.get(s.created_by, ""),
        purchase_value=s.purchase_value if cost else None, gst_cost=s.gst_cost if cost else None, markup=s.markup if cost else None,
        cost_visible=cost,
        items=[_line_out(i, cost) for i in s.items],
        exchange=[ExchangeOut.model_validate(x) for x in s.old_silver],
        dealer_settlements=await dealer_settlements_of(session, s.id) if s.party_type == DEALER else [],
        payments=[PaymentOut(id=p.id, event_no=e.event_no, event_kind=e.kind, date=e.event_date, kind=p.kind,
                             mode=p.mode, amount=p.amount, reference=p.reference or "",
                             branch_name=at.get(p.branch_id, "")) for p, e in pays],
        events=[EventOut(event_no=e.event_no, kind=e.kind, date=e.event_date, reason=e.reason or "",
                         details=_event_details(e.details, cost), actor_name=names.get(e.created_by, ""),
                         created_at=e.created_at) for e in events])


async def repair_summary(session: AsyncSession, s: Sale) -> str:
    """What a repair bill was for: its order's items ("" on any other bill)."""
    if s.repair_charge is None or s.order_id is None:
        return ""
    o = await session.get(ProductOrder, s.order_id)
    return ", ".join(f"{i.label} x{i.qty}" if i.qty > 1 else i.label for i in o.active_items) if o else ""


async def order_nos(session: AsyncSession, ids) -> dict[int, str]:
    ids = [i for i in ids if i]
    return dict((await session.execute(select(ProductOrder.id, ProductOrder.order_no)
                                       .where(ProductOrder.id.in_(ids)))).all()) if ids else {}


async def dealer_settlements_of(session: AsyncSession, sale_id: int) -> list[DealerSettlementOut]:
    """Active Dealer Transaction allocations against the bill (current versions), oldest first."""
    from app.modules.dealer_transactions.guards import active_join
    from app.modules.dealer_transactions.models import SALE as DT_SALE
    from app.modules.dealer_transactions.models import DealerTransaction, DealerTransactionAllocation as DTA
    rows = (await session.execute(
        select(DTA, DealerTransaction).join(DealerTransaction, active_join())
        .where(DTA.target == DT_SALE, DTA.sale_id == sale_id)
        .order_by(DealerTransaction.txn_date, DealerTransaction.id))).all()
    return [DealerSettlementOut(transaction_id=t.id, txn_no=t.txn_no, txn_date=t.txn_date, version=t.version,
                                value_by_money=a.value_by_money, value_by_metal=a.value_by_metal,
                                value_by_gst=a.value_by_gst,
                                conversion_rate=a.conversion_rate) for a, t in rows]


def _event_details(details: dict | None, cost: bool) -> dict | None:
    if details is None or cost:
        return details
    return {k: v for k, v in details.items() if k != "cost_review"}


@dataclass
class SaleFilters:
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    bill_no: str | None = None
    party_type: str | None = None
    customer_id: int | None = None
    dealer_id: int | None = None
    party_name: str | None = None
    party_mobile: str | None = None
    payment_status: str | None = None
    delivery_status: str | None = None
    status: str | None = None
    # Pending Payments (Stage 4, ERP-DEV-041): active customer bills with an amount due.
    pending: bool = False
    due_from: dt.date | None = None
    due_to: dt.date | None = None
    overdue: bool = False        # Due Date before today (business day)

    def clauses(self) -> list:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValidationError(
                f"From date ({self.date_from:%d-%m-%Y}) is after To date ({self.date_to:%d-%m-%Y})",
                details={"date_from": "must be on or before To date"})
        if self.due_from and self.due_to and self.due_from > self.due_to:
            raise ValidationError(
                f"Due From ({self.due_from:%d-%m-%Y}) is after Due To ({self.due_to:%d-%m-%Y})",
                details={"due_from": "must be on or before Due To"})
        out = []
        if self.pending:
            out += [Sale.party_type == CUSTOMER, Sale.status == ACTIVE, Sale.amount_due > 0]
        if self.due_from:
            out.append(Sale.due_date >= self.due_from)
        if self.due_to:
            out.append(Sale.due_date <= self.due_to)
        if self.overdue:
            out += [Sale.amount_due > 0, Sale.due_date < business_today()]
        if self.date_from:
            out.append(Sale.bill_date >= self.date_from)
        if self.date_to:
            out.append(Sale.bill_date <= self.date_to)
        for value, column in ((self.bill_no, Sale.bill_no), (self.party_name, Sale.party_name),
                              (self.party_mobile, Sale.party_mobile)):
            if value and value.strip():
                out.append(ilike(column, value))
        for value, column in ((self.party_type, Sale.party_type), (self.customer_id, Sale.customer_id),
                              (self.dealer_id, Sale.dealer_id), (self.payment_status, Sale.payment_status),
                              (self.delivery_status, Sale.delivery_status), (self.status, Sale.status)):
            if value:
                out.append(column == value)
        return out


def _list_sorts(cost: bool) -> dict:
    """Sort-only keys of the Sales List (owner 2026-12-20). Cost and markup sort only for holders of
    sale:view_cost: the order would otherwise give them away."""
    def items(*extra):
        return (select(func.count()).select_from(SaleItem).where(SaleItem.sale_id == Sale.id, *extra)
                .correlate(Sale).scalar_subquery())
    return {
        "items": case((Sale.status == ACTIVE, items(SaleItem.is_active.is_(True))), else_=items()),
        "created_by_name": user_name_of(Sale.created_by),
        **({} if cost else {"purchase_value": None, "gst_cost": None, "markup": None}),
    }


async def list_sales(session: AsyncSession, params: ListParams, panel: SaleFilters, user: User):
    cost = can_view_cost(user)
    stmt = select(Sale).where(Sale.is_deleted.is_(False), await branches.shown(session, Sale.branch_id), *panel.clauses())
    stmt = apply_list_query(
        stmt, {"bill_no": Sale.bill_no, "bill_date": Sale.bill_date, "party_name": Sale.party_name,
               "party_mobile": Sale.party_mobile, "party_type": Sale.party_type, "bill_total": Sale.bill_total,
               "net_payable": Sale.net_payable, "amount_due": Sale.amount_due, "due_date": Sale.due_date,
               "status": Sale.status,
               "payment_status": Sale.payment_status, "delivery_status": Sale.delivery_status},
        params, search_fields=["bill_no", "party_name", "party_mobile"],
        default_sort=Sale.bill_date.desc(), tiebreak=Sale.id, sorts=_list_sorts(cost), model=Sale)
    result = await paginate(session, stmt, params.page, params.page_size)
    sales = list(result.items)
    counts = dict((await session.execute(
        select(SaleItem.sale_id, func.count()).where(SaleItem.sale_id.in_([s.id for s in sales]))
        .group_by(SaleItem.sale_id))).all()) if sales else {}
    # An active bill counts the items still on it (an edit may have taken some off).
    active_counts = dict((await session.execute(
        select(SaleItem.sale_id, func.count()).where(SaleItem.sale_id.in_([s.id for s in sales]),
                                                     SaleItem.is_active.is_(True))
        .group_by(SaleItem.sale_id))).all()) if sales else {}
    names = await user_names(session, {s.created_by for s in sales})
    numbers = await order_nos(session, [s.order_id for s in sales])
    rows = [SaleListRow(
        id=s.id, bill_no=s.bill_no, bill_date=s.bill_date, party_type=s.party_type, customer_id=s.customer_id,
        dealer_id=s.dealer_id, party_name=s.party_name, party_mobile=s.party_mobile, b2b=s.b2b, supply=s.supply,
        items=(active_counts if s.status == ACTIVE else counts).get(s.id, 0), bill_total=s.bill_total, exchange_value=s.exchange_value,
        net_payable=s.net_payable, amount_paid=s.amount_paid, credit_used=s.credit_used, amount_due=s.amount_due,
        dealer_settled=s.dealer_settled, due_date=s.due_date, payment_status=s.payment_status, delivery_status=s.delivery_status, status=s.status,
        created_by_name=names.get(s.created_by, ""), created_at=s.created_at, employee_name=s.employee_name or "",
        order_id=s.order_id, order_no=numbers.get(s.order_id, ""), order_advance=s.order_advance,
        repair_charge=s.repair_charge, purchase_value=s.purchase_value if cost else None, gst_cost=s.gst_cost if cost else None,
        markup=s.markup if cost else None) for s in sales]
    matching = stmt.with_only_columns(Sale.id).order_by(None)
    agg = (await session.execute(select(
        func.count(), func.coalesce(func.sum(Sale.bill_total), 0), func.coalesce(func.sum(Sale.exchange_value), 0),
        func.coalesce(func.sum(Sale.net_payable), 0), func.coalesce(func.sum(Sale.amount_paid), 0),
        func.coalesce(func.sum(Sale.amount_due), 0), func.count(Sale.markup), func.coalesce(func.sum(Sale.markup), 0),
        func.coalesce(func.sum(Sale.credit_used), 0), func.coalesce(func.sum(Sale.order_advance), 0))
        .where(Sale.id.in_(matching), Sale.status == ACTIVE))).one()
    overdue_n, overdue_amt = (await session.execute(select(
        func.count(), func.coalesce(func.sum(Sale.amount_due), 0))
        .where(Sale.id.in_(matching), Sale.status == ACTIVE, Sale.amount_due > 0,
               Sale.due_date < business_today()))).one()
    summary = SaleSummary(count=agg[0], bill_total=money(agg[1]), exchange_value=money(agg[2]),
                          net_payable=money(agg[3]), amount_paid=money(agg[4]), amount_due=money(agg[5]),
                          markup=money(agg[7]) if cost and agg[6] == agg[0] else None,
                          credit_used=money(agg[8]), order_advance=money(agg[9]), overdue_count=int(overdue_n), overdue_amount=money(overdue_amt))
    return rows, result.total, summary, cost


# ------------------------------------------------------------------ customer balance
async def customer_balance(session: AsyncSession, customer_id: int) -> BalanceOut:
    c = await session.get(Customer, customer_id)
    if c is None or c.is_deleted:
        raise NotFoundError("Customer not found")
    bal = await cledger.balance(session, customer_id)
    return BalanceOut(customer_id=customer_id, balance=bal, available_credit=cledger.available_credit(bal))


async def balance_history(session: AsyncSession, customer_id: int) -> BalanceHistory:
    c = await session.get(Customer, customer_id)
    if c is None or c.is_deleted:
        raise NotFoundError("Customer not found")
    entries = await cledger.entries_of(session, customer_id)
    names = await user_names(session, {e.created_by for e in entries})
    branch_names, own = await branches.names(session), await branches.own(session)
    of = {t: {e.source_id for e in entries if e.source_type == t} for t in (SOURCE, billing.SOURCE)}
    bills = set((await session.execute(select(Sale.id).where(Sale.id.in_(of[SOURCE]), Sale.branch_id.in_(own)))).scalars())
    orders = await places.opened(session, of[billing.SOURCE])
    running = _ZERO
    out = []
    for e in entries:
        running = money(running + Decimal(e.amount))
        out.append(BalanceEntry(
            id=e.id, date=e.entry_date, source_ref=e.source_ref or "",
            sale_id=e.source_id if e.source_type == SOURCE and e.source_id in bills else None,
            order_id=e.source_id if e.source_type == billing.SOURCE and e.source_id in orders else None,
            operation=e.operation, operation_label=cledger.OPERATION_LABELS.get(e.operation, e.operation),
            amount=money(e.amount), running_balance=running, narration=e.narration or "",
            actor_name=names.get(e.created_by, ""), created_at=e.created_at, branch_name=branch_names.get(e.branch_id, "")))
    return BalanceHistory(customer_id=customer_id, balance=running, entries=out)


async def open_dues(session: AsyncSession, customer_id: int, *, exclude_sale_id: int | None = None) -> Decimal:
    """Total amount due on the customer's other active bills."""
    stmt = select(func.coalesce(func.sum(Sale.amount_due), 0)).where(
        Sale.customer_id == customer_id, Sale.status == ACTIVE, Sale.is_deleted.is_(False))
    if exclude_sale_id is not None:
        stmt = stmt.where(Sale.id != exclude_sale_id)
    return money((await session.execute(stmt)).scalar_one())

