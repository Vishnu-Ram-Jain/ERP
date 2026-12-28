"""Own-product exchange (ERP-DEV-075, owner 2026-12-12).

One of the shop's own pieces, brought back in an old silver exchange, goes straight back into
stock: the same asset row and Tag Number, with every purchase, inventory and selling field
unchanged (its Purchase Value is kept: owner decision). Any customer may bring it.

Valuation (no day's Silver Rate):

* Original Net Sale Value V = the piece's latest sale line value after its discount (line
  discount, or its share of a bill % / Final Amount discount), without GST;
* Net Wt W = that line's Net Wt; Purity P is entered (0 < P <= 100);
* Rate/g (information) = round2(V / W); Value = round2(V x P / 100); pure wt = round3(W x P / 100).

Eligibility: the piece is sold on an active bill, on a line that is delivered (the customer
has it) and not already taken back; it has a Net Wt; it is not twice on the exchange.

Lifecycle: saving the exchange bill marks the source line ``exchanged`` (it stays active: the
sale stands, Sold Items keep it) and the piece ``sold -> in_stock`` (compare-and-set). Then:

* the source bill cannot be cancelled, the piece cannot be taken off it, and an edit may not
  change that line's value (``source_blockers``);
* cancelling the exchange bill puts the piece back to ``sold`` on the source line while it is
  still in stock; once it has been sold again (or edited, voided ...) the cancellation is
  refused (``exchange_blockers`` / ``reverse``).
"""
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.money import money
from app.modules.inventory import numbering
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Product
from app.modules.orders.reservations import refuse_reserved, reserved_for, reserved_message
from app.modules.sales import pricing
from app.modules.sales.models import (
    ACTIVE,
    D_FINAL,
    D_PERCENT,
    DISC_BILL,
    OS_CANCELLED,
    OS_RESTOCKED,
    OldSilverItem,
    Sale,
    SaleItem,
)

STATUS_SOLD = "sold"
_ZERO = Decimal("0")


def source_value(item: SaleItem, sale: Sale) -> Decimal:
    """The line's Original Net Sale Value (after discount, without GST). A bill % / Final
    Amount bill saved before ERP-DEV-074 has no per-line share: it is worked out the same way
    (by Sale Value over the bill's active lines) from the bill discount saved on the bill."""
    if item.discount_type == DISC_BILL or sale.discount_mode not in (D_PERCENT, D_FINAL):
        return money(item.line_value)
    lines = [i for i in sale.items if i.is_active]
    shares = pricing.allocate(Decimal(sale.bill_discount or 0), [Decimal(i.sale_value) for i in lines])
    share = next((s for i, s in zip(lines, shares) if i.id == item.id), _ZERO)
    return money(Decimal(item.sale_value) - share)


async def find(session: AsyncSession, tag: str) -> tuple[Product | None, SaleItem | None, Sale | None, str | None]:
    """(piece, source line, source bill, reason it cannot be taken back or None)."""
    tag = (tag or "").strip()
    if not tag:
        return None, None, None, "Enter the Tag Number of the shop's piece."
    p = (await session.execute(select(Product).where(func.upper(Product.tag_number) == tag.upper())
                               .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if p is None:
        return None, None, None, numbering.lookup_miss_message(tag, f"No asset has the Tag Number {tag}.")
    if p.is_deleted:
        return None, None, None, f"No asset has the Tag Number {tag}."
    if p.status == inventory.STATUS_IN_STOCK:
        return p, None, None, f"{p.tag_number} is in stock; only a piece that was sold can be taken back."
    if p.status != STATUS_SOLD:
        return p, None, None, f"{p.tag_number} is {p.status}; it cannot be taken back."
    row = (await session.execute(
        select(SaleItem, Sale).join(Sale, SaleItem.sale_id == Sale.id)
        .where(SaleItem.product_id == p.id, SaleItem.is_active.is_(True), SaleItem.exchanged.is_(False),
               Sale.status == ACTIVE, Sale.is_deleted.is_(False))
        .execution_options(populate_existing=True))).first()
    if row is None:
        return p, None, None, f"{p.tag_number} is not on any active bill."
    item, sale = row
    if not item.delivered:
        return p, item, sale, (f"{p.tag_number} has not been delivered on bill {sale.bill_no}: the customer does "
                               "not have it yet. Take it off that bill with Edit Bill instead.")
    if Decimal(item.net_wt or 0) <= 0:
        return p, item, sale, f"{p.tag_number} has no Net Wt, so it cannot be valued in an exchange."
    return p, item, sale, None


def row(item: SaleItem, sale: Sale, purity: Decimal) -> pricing.ExchangeRow:
    """The exchange row of a piece taken back (see the module docstring)."""
    v = source_value(item, sale)
    net = pricing.w3(item.net_wt)
    p = Decimal(purity)
    if p <= 0 or p > 100:
        raise pricing.PricingError("Enter a purity greater than 0 and at most 100.")
    gross = max(pricing.w3(item.gross_wt), net)
    return pricing.ExchangeRow(gross_wt=gross, less_wt=gross - net, net_wt=net, purity=p,
                               rate=money(v / net), pure_wt=pricing.w3(net * p / 100), value=money(v * p / 100))


async def restore(session: AsyncSession, x: OldSilverItem, sale: Sale, actor: int, tag: str = "") -> None:
    """Saving the exchange: the source line is marked taken back; the piece goes back to stock, at the branch that took it."""
    res = await session.execute(
        update(SaleItem).where(SaleItem.id == x.source_sale_item_id, SaleItem.is_active.is_(True),
                               SaleItem.exchanged.is_(False))
        .values(exchanged=True).execution_options(synchronize_session=False))
    moved = await session.execute(
        update(Product).where(Product.id == x.product_id, Product.status == STATUS_SOLD, Product.is_deleted.is_(False))
        .values(status=inventory.STATUS_IN_STOCK, branch_id=sale.branch_id, updated_by=actor).execution_options(synchronize_session=False))
    if res.rowcount != 1 or moved.rowcount != 1:
        from app.core.exceptions import ConflictError
        raise ConflictError(f"{tag or 'The piece'} was just taken back or changed by another request. "
                            "Nothing was saved.")
    await record_audit(session, actor_user_id=actor, action="returned_by_exchange", entity_type="product",
                       entity_id=x.product_id, before={"status": STATUS_SOLD},
                       after={"status": inventory.STATUS_IN_STOCK, "exchange_bill_no": sale.bill_no,
                              "exchange_sale_id": sale.id, "source_sale_item_id": x.source_sale_item_id,
                              "source_value": str(x.source_value)})


def _restocked(sale: Sale) -> list[OldSilverItem]:
    return [x for x in sale.old_silver if x.own_product and x.status == OS_RESTOCKED]


async def exchange_blockers(session: AsyncSession, sale: Sale) -> list[str]:
    """Why the exchange bill cannot be cancelled: a piece it took back is no longer in stock."""
    out: list[str] = []
    for x in _restocked(sale):
        p = await session.get(Product, x.product_id)
        if p is None or p.status != inventory.STATUS_IN_STOCK or p.is_deleted:
            out.append(f"{x.tag_number} taken back on this bill is no longer in stock "
                       f"({p.status if p else 'missing'}); the exchange cannot be reversed.")
        elif p.branch_id != sale.branch_id:
            out.append(f"{x.tag_number} taken back on this bill is now at another branch. Send it back first.")
    held = await reserved_for(session, [x.product_id for x in _restocked(sale)])
    for x in _restocked(sale):
        if x.product_id in held:
            out.append(reserved_message(x.tag_number, held[x.product_id][1]))
    return out


async def reverse(session: AsyncSession, sale: Sale, actor: int) -> list[int]:
    """Cancelling the exchange bill: each piece goes back to ``sold`` on its source line, at the branch of that sale."""
    from app.core.exceptions import ConflictError
    done: list[int] = []
    for x in _restocked(sale):
        moved = await session.execute(
            update(Product).where(Product.id == x.product_id, Product.status == inventory.STATUS_IN_STOCK)
            .values(status=STATUS_SOLD, updated_by=actor, branch_id=select(Sale.branch_id).join(
                SaleItem, SaleItem.sale_id == Sale.id).where(SaleItem.id == x.source_sale_item_id).scalar_subquery()).execution_options(synchronize_session=False))
        line = await session.execute(
            update(SaleItem).where(SaleItem.id == x.source_sale_item_id, SaleItem.exchanged.is_(True))
            .values(exchanged=False).execution_options(synchronize_session=False))
        if moved.rowcount != 1 or line.rowcount != 1:
            raise ConflictError(f"{x.tag_number} is no longer in stock; the exchange cannot be reversed. "
                                "Nothing was changed.")
        await refuse_reserved(session, [x.product_id])
        x.status = OS_CANCELLED
        done.append(x.product_id)
        await record_audit(session, actor_user_id=actor, action="exchange_reversed", entity_type="product",
                           entity_id=x.product_id, before={"status": inventory.STATUS_IN_STOCK},
                           after={"status": STATUS_SOLD, "exchange_bill_no": sale.bill_no,
                                  "source_sale_item_id": x.source_sale_item_id})
    return done


async def taken_back(session: AsyncSession, item_ids: list[int]) -> dict[int, str]:
    """{source sale line id: exchange bill no} of the lines whose piece is taken back."""
    if not item_ids:
        return {}
    rows = (await session.execute(
        select(OldSilverItem.source_sale_item_id, Sale.bill_no).join(Sale, OldSilverItem.sale_id == Sale.id)
        .where(OldSilverItem.source_sale_item_id.in_(item_ids), OldSilverItem.status == OS_RESTOCKED))).all()
    return {r[0]: r[1] for r in rows}
