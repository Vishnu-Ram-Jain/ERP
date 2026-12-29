"""The goods of a transfer: what a line is about, whether it may leave this branch now, and what is written down as sent.

The value on the challan is only declared on the paper, without GST (owner 2026-12-28, G4), worked out for the day the goods are
sent (owner 2026-12-29, which replaces "net weight x rate" of S2):

* a tagged piece: its Sale Value, by the formula of the sales screen (``sales/pricing.price_line``), before discount and GST;
* untagged goods with a weight: round2(pure weight with the wastage of the purchase x the 99.9 rate) + the making charge of the
  purchase for this weight; both are 0 when the purchase has none. Bought by the piece: the value the sender types;
* old silver and pure silver: pure weight x the 99.9 rate;
* a customer's repair item: its approximate weight x the 99.9 rate, or the value the sender types.
"""
from collections import Counter, defaultdict
from collections.abc import Callable
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.branches import service as branches
from app.modules.dealers.models import Dealer
from app.modules.hsn_codes import service as hsn_codes
from app.modules.inventory import tagging
from app.modules.inventory.models import IN_STOCK, IN_TRANSIT, LOST, Product
from app.modules.metal_rates.models import Purity
from app.modules.metal_stock import service as metal_stock
from app.modules.orders.models import OPEN_STATUSES, ProductOrder
from app.modules.orders.models import REPAIR as REPAIR_ORDER
from app.modules.product_categories.models import ProductCategory
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.purchase_returns import lots
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem
from app.modules.sales import pricing
from app.modules.sales.models import ACTIVE as SALE_ACTIVE
from app.modules.sales.models import OS_RECEIVED, OldSilverItem, Sale
from app.modules.sales.service import piece_input
from app.modules.transfers import balances
from app.modules.transfers.models import METAL, OLD_SILVER, PIECE, REPAIR, UNTAGGED, StockTransferLine
from app.modules.transfers.schemas import GoodsOut, LineIn, PurchaseHere

_ZERO = Decimal("0")
SILVER_CODE, SCRAP_CODE = "7106", "7112"
SENT = {"counted": "sent", "do": "send", "doing": "sending"}
STATUS_WORDS = {IN_TRANSIT: "on the way to another branch", LOST: "lost on the way to another branch"}
w3 = balances.w3


def of(ln: StockTransferLine) -> LineIn:
    """The entry a saved draft line was made from."""
    no_weight = ln.challan_value if ln.challan_value and not ln.net_wt else None
    return LineIn(kind=ln.kind, tag_number=ln.tag_number if ln.kind == PIECE else "",
                  purchase_item_id=ln.purchase_item_id if ln.kind == UNTAGGED else None, old_silver_item_id=ln.old_silver_item_id,
                  order_id=ln.order_id, pieces=ln.sent_pcs if ln.kind == UNTAGGED else 0,
                  weight=ln.sent_wt if ln.kind in (UNTAGGED, METAL) else _ZERO,
                  value=None if no_weight is None or ln.kind == PIECE else money(no_weight / ln.sent_pcs))


async def describe(session: AsyncSession, wanted: list[LineIn], branch_id: int, rate: Decimal | None, *, sending: bool = False
                   ) -> list[dict]:
    """The columns of each line, as it would be sent from the branch now. Every refusal is named at once, by line.
    ``sending``: it is dispatched, so the cost of the day is written down and no value may be missing."""
    errors: dict[int, str] = {}
    out: list[dict | None] = [None] * len(wanted)
    for what, find in _FIND.items():
        mine = [n for n, x in enumerate(wanted) if x.kind == what]
        if mine:
            await find(session, wanted, mine, branch_id, out, errors, sending, rate)
    same = Counter((x.kind, x.tag_number.lower(), x.purchase_item_id, x.old_silver_item_id, x.order_id) for x in wanted)
    for n, x in enumerate(wanted):
        if n not in errors and same[(x.kind, x.tag_number.lower(), x.purchase_item_id, x.old_silver_item_id, x.order_id)] > 1:
            errors[n] = f"{out[n]['item_name']}{' ' + x.tag_number if x.tag_number else ''} is on this transfer twice."
    no_value = [n for n, line in enumerate(out) if n not in errors and not line["challan_value"]]
    if sending and rate is None and any(out[n]["net_wt"] > 0 for n in no_value):
        raise ValidationError(f"No 99.9 silver rate is set for {business_today():%d-%m-%Y}. The challan needs it. Set the rate first.",
                              details={"field": "silver_rate"})
    for n in no_value:
        line = out[n]
        if line["net_wt"] <= 0:
            errors[n] = (f"{line['item_name']}: enter the value of {'one piece' if line['kind'] == UNTAGGED else 'the item'} for the "
                         "challan, because the ERP has no weight for it.")
        elif sending:
            errors[n] = f"{line['item_name']}: its value on the challan would be zero."
    if errors:
        raise ValidationError("Nothing was saved. " + " ".join(errors[n] for n in sorted(errors)[:10]),
                              details={"field_errors": {f"lines.{n}": errors[n] for n in sorted(errors)}})
    return out


def _line(kind: str, name: str, **values) -> dict:
    return {"kind": kind, "product_id": None, "purchase_item_id": None, "old_silver_item_id": None, "order_id": None, "tag_number": "",
            "item_name": name[:200], "purchase_ref": "", "dealer_name": "", "sent_pcs": 1, "sent_wt": _ZERO, "gross_wt": _ZERO,
            "net_wt": _ZERO, "pure_wt": _ZERO, "purity_pct": None, "hsn_code": "", "cost_as_sent": None, "challan_value": _ZERO, **values}


def _worth(pure: Decimal, rate: Decimal | None) -> Decimal:
    return money(pure * rate) if rate else _ZERO                      # a draft before the rate of the day: not known yet


def _sale_value(p: Product, rate: Decimal | None) -> Decimal:
    """What the sales screen shows for the piece. ``PricingError`` when it cannot price it, whether or not there is a rate."""
    price = pricing.price_line(piece_input(p), rate or Decimal(1))
    return price.sale_value if rate or price.pricing == pricing.FIXED else _ZERO


def _pure_of(ln: PurchaseItem, net: Decimal, pure: Decimal) -> Decimal:
    """``pure`` counts the purity the dealer billed. After a correction of the purity the goods are worth the right one."""
    by_touch = ln.calc_type in ("Touch in %", "Both") and Decimal(ln.touch_pct or 0) > 0
    if ln.billed_purity is None or by_touch:
        return pure
    return w3(pure + net * (Decimal(ln.purity or 0) - Decimal(ln.billed_purity)) / 100)


def status_words(status: str) -> str:
    return STATUS_WORDS.get(status, status.replace("_", " "))


async def _not_here(session: AsyncSession, branch_id: int) -> str:
    return f"is at {(await branches.names(session)).get(branch_id, 'another branch')}, not here"


async def _pieces(session, wanted, mine, branch_id, out, errors, sending, rate) -> None:
    tags = [wanted[n].tag_number.lower() for n in mine]
    found = {p.tag_number.lower(): p for p in (await session.execute(
        select(Product).where(func.lower(Product.tag_number).in_(tags), Product.is_deleted.is_(False))
        .execution_options(populate_existing=True))).unique().scalars()}
    codes = await hsn_codes.for_pieces(session, found.values())
    dealers = dict((await session.execute(select(Dealer.id, Dealer.name).where(
        Dealer.id.in_({p.dealer_id for p in found.values() if p.dealer_id})))).all())
    purities = dict((await session.execute(select(Purity.id, Purity.value).where(
        Purity.id.in_({p.purity_id for p in found.values() if p.purity_id})))).all())
    mine_branches = await branches.own(session)
    for n in mine:
        p = found.get(wanted[n].tag_number.lower())
        if p is None or p.branch_id not in mine_branches:
            errors[n] = f"No piece with Tag Number {wanted[n].tag_number}."
        elif p.status != IN_STOCK:
            errors[n] = f"{p.tag_number} is {status_words(p.status)}; only pieces in stock can be sent."
        elif p.branch_id != branch_id:
            errors[n] = f"{p.tag_number} {await _not_here(session, p.branch_id)}."
        else:
            try:
                value = _sale_value(p, rate)
            except pricing.PricingError as e:
                errors[n] = f"{e} The challan needs its Sale Value."
                continue
            out[n] = _line(PIECE, p.name, product_id=p.id, purchase_item_id=p.purchase_item_id, tag_number=p.tag_number,
                           purchase_ref=p.receipt_number or "", dealer_name=dealers.get(p.dealer_id, ""), sent_wt=w3(p.gross_wt),
                           gross_wt=w3(p.gross_wt), net_wt=w3(p.net_wt), pure_wt=w3(p.pure_wt), purity_pct=purities.get(p.purity_id),
                           hsn_code=codes[p.id], cost_as_sent=p.purchase_value if sending else None,
                           challan_value=value)


async def _untagged(session, wanted, mine, branch_id, out, errors, sending, rate) -> None:
    rows = {ln.id: (ln, p) for ln, p in (await session.execute(
        select(PurchaseItem, Purchase).join(Purchase, PurchaseItem.purchase_id == Purchase.id)
        .where(PurchaseItem.id.in_([wanted[n].purchase_item_id for n in mine])).execution_options(populate_existing=True))).unique().all()}
    lines = [ln for ln, _ in rows.values()]
    here = await balances.line_use(session, lines, branch_id=branch_id)
    whole = await balances.line_use(session, lines)
    held = await balances.holding(session, {p.id for _, p in rows.values()}, [branch_id])
    codes = await hsn_codes.for_pieces(session, lines)
    names = await _names(session, lines)
    dealers = dict((await session.execute(select(Dealer.id, Dealer.name).where(
        Dealer.id.in_({p.dealer_id for _, p in rows.values()})))).all())
    for n in mine:
        x = wanted[n]
        ln, p = rows.get(x.purchase_item_id, (None, None))
        if ln is None or ln.is_deleted or p.is_deleted or (p.branch_id != branch_id and p.id not in held):
            errors[n] = "A purchase line on this transfer was not found here."
            continue
        name = f"{names[ln.id]} ({p.receipt_no})"
        if p.status != STATUS_POSTED:
            errors[n] = f"{name}: its purchase is not posted."
            continue
        gross = w3(x.weight)
        if problem := lots.untagged_problem(ln, here[ln.id], x.pieces, gross, SENT):
            errors[n] = f"{name}: {problem}"
            continue
        net, pure, charge = lots.untagged_weights(ln, gross)
        silver = _worth(_pure_of(ln, net, pure), rate)
        cost = (await lots.untagged_cost(session, ln, whole[ln.id], x.pieces, gross))[0] if sending else None
        out[n] = _line(UNTAGGED, names[ln.id], purchase_item_id=ln.id, purchase_ref=p.receipt_no or "",
                       dealer_name=dealers.get(p.dealer_id, ""), sent_pcs=x.pieces, sent_wt=gross, gross_wt=gross, net_wt=net, pure_wt=pure,
                       purity_pct=ln.purity if balances.weighted(ln) else None, hsn_code=codes[ln.id], cost_as_sent=cost,
                       challan_value=money((x.value or 0) * x.pieces) if net <= 0 else silver + charge if silver else _ZERO)


async def _names(session: AsyncSession, lines: list[PurchaseItem]) -> dict[int, str]:
    cats = dict((await session.execute(select(ProductCategory.id, ProductCategory.name).where(
        ProductCategory.id.in_({ln.category_id for ln in lines})))).all())
    subs = dict((await session.execute(select(ProductSubcategory.id, ProductSubcategory.name).where(
        ProductSubcategory.id.in_({ln.subcategory_id for ln in lines if ln.subcategory_id})))).all())
    return {ln.id: " ".join(x for x in (cats.get(ln.category_id), subs.get(ln.subcategory_id)) if x) or "Untagged goods" for ln in lines}


async def _metal(session, wanted, mine, branch_id, out, errors, sending, rate) -> None:
    balance = metal_stock.w3((await metal_stock.stock(session, branch_id)).balance)
    for n in mine:
        g = w3(wanted[n].weight)
        if g > balance:
            errors[n] = f"Pure silver: only {balance:.3f} g is in the metal stock of this branch; {g:.3f} g entered."
        else:
            out[n] = _line(METAL, "Pure silver", sent_pcs=0, sent_wt=g, gross_wt=g, net_wt=g, pure_wt=g, purity_pct=Decimal("99.9"),
                           hsn_code=SILVER_CODE, challan_value=_worth(g, rate))


def silver_name(x: OldSilverItem) -> str:
    return " ".join(p for p in ("Old silver", x.category_name, x.subcategory_name) if p)


async def _old_silver(session, wanted, mine, branch_id, out, errors, sending, rate) -> None:
    rows = {x.id: (x, s) for x, s in (await session.execute(
        select(OldSilverItem, Sale).join(Sale, OldSilverItem.sale_id == Sale.id)
        .where(OldSilverItem.id.in_([wanted[n].old_silver_item_id for n in mine])).execution_options(populate_existing=True))).unique().all()}
    for n in mine:
        x, s = rows.get(wanted[n].old_silver_item_id, (None, None))
        if x is None or x.branch_id not in await branches.own(session):
            errors[n] = "An old silver item on this transfer was not found."
            continue
        ref = f"Old silver of {s.bill_no} line {x.line_no}"
        if x.own_product:
            errors[n] = f"{ref} is the shop's own piece; send it by its Tag Number."
        elif s.is_deleted or s.status != SALE_ACTIVE or x.status != OS_RECEIVED:
            errors[n] = f"{ref} cannot be sent: it is {'cancelled' if s.status != SALE_ACTIVE else status_words(x.status)}."
        elif x.branch_id != branch_id:
            errors[n] = f"{ref} {await _not_here(session, x.branch_id)}."
        else:
            out[n] = _line(OLD_SILVER, silver_name(x), old_silver_item_id=x.id, purchase_ref=s.bill_no, sent_wt=w3(x.gross_wt),
                           gross_wt=w3(x.gross_wt), net_wt=w3(x.net_wt), pure_wt=w3(x.pure_wt), purity_pct=x.purity_pct, hsn_code=SCRAP_CODE,
                           cost_as_sent=money(x.value) if sending else None, challan_value=_worth(w3(x.pure_wt), rate))


async def _repairs(session, wanted, mine, branch_id, out, errors, sending, rate) -> None:
    rows = {o.id: o for o in (await session.execute(select(ProductOrder).where(
        ProductOrder.id.in_([wanted[n].order_id for n in mine])).execution_options(populate_existing=True))).unique().scalars()}
    for n in mine:
        o = rows.get(wanted[n].order_id)
        if o is None or not {o.branch_id, o.item_branch_id} & set(await branches.own(session)):
            errors[n] = "A repair order on this transfer was not found."
        elif o.order_type != REPAIR_ORDER:
            errors[n] = f"{o.order_no} is not a Repair order; send its pieces by their Tag Numbers."
        elif o.status not in OPEN_STATUSES:
            errors[n] = f"{o.order_no} is {o.status}; its item cannot be sent."
        elif o.item_branch_id != branch_id:
            errors[n] = f"The item of {o.order_no} " + (await _not_here(session, o.item_branch_id) if o.item_branch_id else
                                                         "is on the way or was settled with the customer") + "."
        else:
            grams = sum((w3(i.approx_wt) * i.qty for i in o.active_items), _ZERO)
            codes = await hsn_codes.for_pieces(session, o.active_items)
            out[n] = _line(REPAIR, "; ".join(i.label for i in o.active_items), order_id=o.id, purchase_ref=o.order_no, sent_wt=grams,
                           gross_wt=grams, net_wt=grams, hsn_code=next(iter(codes.values()), ""),
                           challan_value=_worth(grams, rate) if grams else money(wanted[n].value or 0))


_FIND: dict[str, Callable] = {PIECE: _pieces, UNTAGGED: _untagged, METAL: _metal, OLD_SILVER: _old_silver, REPAIR: _repairs}


# ------------------------------------------------------------------ what can be sent (the form)
async def piece(session: AsyncSession, tag: str, branch_id: int) -> GoodsOut:
    line = (await describe(session, [LineIn(kind=PIECE, tag_number=tag)], branch_id, None))[0]
    from app.modules.orders.reservations import reserved_for
    held = (await reserved_for(session, [line["product_id"]])).get(line["product_id"])
    return GoodsOut(kind=PIECE, tag_number=line["tag_number"], item_name=line["item_name"], purchase_ref=line["purchase_ref"], pieces=1,
                    weight=line["gross_wt"], note=f"Kept for {held[1]}; it stays kept for it." if held else "")


async def of_purchase(session: AsyncSession, receipt_no: str, branch_id: int) -> list[GoodsOut]:
    p = (await session.execute(select(Purchase).where(func.lower(Purchase.receipt_no) == receipt_no.strip().lower(),
                                                      Purchase.is_deleted.is_(False)))).unique().scalar_one_or_none()
    if p is not None and p.branch_id != branch_id and not await balances.holding(session, [p.id], [branch_id]):
        p = None
    if p is None or p.status != STATUS_POSTED:
        raise ValidationError(f"No posted purchase {receipt_no.strip()} with goods in this branch.")
    lines = list((await session.execute(select(PurchaseItem).where(PurchaseItem.purchase_id == p.id, PurchaseItem.is_deleted.is_(False))
                                        .order_by(PurchaseItem.line_no))).unique().scalars())
    use, names = await balances.line_use(session, lines, branch_id=branch_id), await _names(session, lines)
    return [GoodsOut(kind=UNTAGGED, purchase_item_id=ln.id, item_name=f"{names[ln.id]} (line {ln.line_no})", purchase_ref=p.receipt_no,
                     pieces=use[ln.id].pending_qty, weight=use[ln.id].pending_g, by_weight=balances.weighted(ln),
                     needs_value=not balances.weighted(ln))
            for ln in lines if use[ln.id].pending_qty > 0]


async def purchases(session: AsyncSession, q: str, branch_id: int) -> list[PurchaseHere]:
    """The purchases with untagged goods in this branch whose Purchase ID contains ``q``, the latest first."""
    found = await tagging.receipt_suggestions(session, q, least=0)
    lines = list((await session.execute(
        select(PurchaseItem).join(Purchase, PurchaseItem.purchase_id == Purchase.id)
        .where(Purchase.receipt_no.in_([x.receipt_no for x in found]), Purchase.is_deleted.is_(False), PurchaseItem.is_deleted.is_(False))
        )).unique().scalars())
    use = await balances.line_use(session, lines, branch_id=branch_id)
    refs = dict((await session.execute(select(Purchase.id, Purchase.receipt_no).where(
        Purchase.id.in_({ln.purchase_id for ln in lines})))).all())
    grams: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    for ln in lines:
        if use[ln.id].pending_qty > 0:
            grams[refs[ln.purchase_id]] += use[ln.id].pending_g
    return [PurchaseHere(receipt_no=x.receipt_no, original_receipt_no=x.original_receipt_no, dealer_name=x.dealer_name,
                         transaction_date=x.transaction_date, pieces=x.pending_qty, weight=grams[x.receipt_no]) for x in found]


async def old_silver(session: AsyncSession, branch_id: int) -> list[GoodsOut]:
    return [GoodsOut(kind=OLD_SILVER, old_silver_item_id=x.id, item_name=silver_name(x), purchase_ref=no, pieces=1, weight=w3(x.gross_wt))
            for x, no in (await session.execute(
                select(OldSilverItem, Sale.bill_no).join(Sale, OldSilverItem.sale_id == Sale.id)
                .where(OldSilverItem.branch_id == branch_id, OldSilverItem.status == OS_RECEIVED, OldSilverItem.own_product.is_(False),
                       Sale.status == SALE_ACTIVE, Sale.is_deleted.is_(False)).order_by(OldSilverItem.id.desc()))).unique().all()]


async def repairs(session: AsyncSession, branch_id: int) -> list[GoodsOut]:
    out = []
    for o in (await session.execute(select(ProductOrder).where(
            ProductOrder.order_type == REPAIR_ORDER, ProductOrder.item_branch_id == branch_id, ProductOrder.status.in_(OPEN_STATUSES))
            .order_by(ProductOrder.id.desc()))).unique().scalars():
        grams = sum((w3(i.approx_wt) * i.qty for i in o.active_items), _ZERO)
        out.append(GoodsOut(kind=REPAIR, order_id=o.id, item_name="; ".join(i.label for i in o.active_items), purchase_ref=o.order_no,
                            pieces=1, weight=grams, needs_value=not grams, note=o.customer_name))
    return out


async def metal(session: AsyncSession, branch_id: int) -> list[GoodsOut]:
    g = metal_stock.w3((await metal_stock.stock(session, branch_id)).balance)
    return [GoodsOut(kind=METAL, item_name="Pure silver", weight=g)] if g > 0 else []
