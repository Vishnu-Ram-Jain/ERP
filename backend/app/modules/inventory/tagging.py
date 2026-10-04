"""Receipt-based inventory tagging.

Turns purchased quantities into individual tagged inventory items. Each physical
piece becomes one ``Product`` (pcs = 1) with a unique, auto-generated Tag Number,
linked to its purchase line (``purchase_item_id``) and Receipt No. Tagged Qty can
never exceed Purchased Qty (hard block, transactional); a gross-weight overage
beyond the precision tolerance is a soft warning, not a block.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.audit.service import record_audit
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.inventory.models import Product
from app.modules.inventory.schemas import (
    LabelRef,
    NameRef,
    ReceiptLine,
    ReceiptStatus,
    TaggedItemOut,
    TagRequest,
    TagResult,
)
from app.modules.inventory.service import build_tag_number
from app.modules.metal_rates.models import Purity
from app.modules.product_categories.models import ProductCategory
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem

_WT_Q = Decimal("0.001")
_MONEY_Q = Decimal("0.01")
_ZERO = Decimal("0")
_WT_TOLERANCE = Decimal("0.050")  # gross-weight slack (g) before warning


def _q(v, q) -> Decimal:
    return Decimal(v or 0).quantize(q)


def _nref(obj) -> NameRef | None:
    return NameRef(id=obj.id, name=obj.name) if obj else None


async def tagged_totals(session: AsyncSession, item_ids: list[int]) -> dict[int, tuple[int, Decimal]]:
    """{purchase_item_id: (tagged piece count, tagged gross weight)} for live inventory."""
    if not item_ids:
        return {}
    rows = (
        await session.execute(
            select(
                Product.purchase_item_id,
                func.count(),
                func.coalesce(func.sum(Product.gross_wt), 0),
            )
            .where(Product.purchase_item_id.in_(item_ids), Product.is_deleted.is_(False))
            .group_by(Product.purchase_item_id)
        )
    ).all()
    return {r[0]: (int(r[1]), Decimal(str(r[2]))) for r in rows}


async def _get_purchase(
    session: AsyncSession, receipt_no: str, *, lock: bool = False
) -> Purchase:
    where = (
        func.lower(Purchase.receipt_no) == receipt_no.strip().lower(),
        Purchase.is_deleted.is_(False),
    )
    if lock:
        # Take the purchase's write lock BEFORE reading anything we validate, so
        # concurrent tagging / amendment / cancellation of this purchase serialise
        # (FOR UPDATE alone is a no-op on SQLite).
        pid = (await session.execute(select(Purchase.id).where(*where))).scalar_one_or_none()
        if pid is not None:
            await lock_row(session, Purchase, pid)
    stmt = (
        select(Purchase)
        .options(selectinload(Purchase.items))
        .where(*where)
        .execution_options(populate_existing=True)
    )
    p = (await session.execute(stmt)).scalar_one_or_none()
    if p is None:
        raise NotFoundError(f"No purchase found for Receipt No '{receipt_no}'")
    if p.status != STATUS_POSTED:
        state = "cancelled" if p.status == "cancelled" else "not posted yet"
        raise ValidationError(f"Purchase '{receipt_no}' is {state}; only posted purchases can be tagged.")
    return p


def _line_status(it: PurchaseItem, tagged_qty: int, tagged_g: Decimal) -> ReceiptLine:
    gross = Decimal(it.gross_wt or 0)
    return ReceiptLine(
        purchase_item_id=it.id,
        category=_nref(it.category),
        subcategory=_nref(it.subcategory),
        section=_nref(it.section),
        purity=Decimal(it.purity or 0),
        total_qty=int(it.pcs or 0),
        total_g_wt=_q(gross, _WT_Q),
        wst=_q(it.tot_wst, _WT_Q),
        mc=_q(it.mc_amt, _MONEY_Q),
        stone_cost=_q(it.stone_cost, _MONEY_Q),
        tagged_qty=tagged_qty,
        tagged_g_wt=_q(tagged_g, _WT_Q),
        pending_qty=max(int(it.pcs or 0) - tagged_qty, 0),
        pending_g_wt=_q(gross - tagged_g, _WT_Q),
        category_id=it.category_id,
        subcategory_id=it.subcategory_id,
        section_id=it.section_id,
        mc_value=_q(it.mc_value, _MONEY_Q),
        mc_units=it.mc_units,
        wastage=Decimal(it.wastage or 0),
        wst_type=it.wst_type,
        piece_rate=_q(it.piece_rate, _MONEY_Q),
        piece_rate_units=it.piece_rate_units,
    )


async def receipt_status(session: AsyncSession, receipt_no: str) -> ReceiptStatus:
    purchase = await _get_purchase(session, receipt_no)
    tagged = await tagged_totals(session, [it.id for it in purchase.active_items])
    lines: list[ReceiptLine] = []
    tot_qty = tag_qty = 0
    tot_g = tag_g = _ZERO
    for it in purchase.active_items:
        cnt, g = tagged.get(it.id, (0, _ZERO))
        line = _line_status(it, cnt, g)
        line.product_type_id = purchase.product_type_id
        lines.append(line)
        tot_qty += int(it.pcs or 0)
        tag_qty += cnt
        tot_g += Decimal(it.gross_wt or 0)
        tag_g += g
    return ReceiptStatus(
        receipt_no=purchase.receipt_no,
        dealer=_nref(purchase.dealer),
        transaction_date=purchase.transaction_date,
        product_type=LabelRef(id=purchase.product_type.id, label=purchase.product_type.label)
        if purchase.product_type else None,
        product_type_id=purchase.product_type_id,
        total_qty=tot_qty, tagged_qty=tag_qty, pending_qty=max(tot_qty - tag_qty, 0),
        total_g_wt=_q(tot_g, _WT_Q), tagged_g_wt=_q(tag_g, _WT_Q),
        pending_g_wt=_q(tot_g - tag_g, _WT_Q),
        lines=lines,
    )


async def _purity_for_line(session: AsyncSession, purchase: Purchase, line: PurchaseItem) -> Purity:
    """The Purity master row matching the line's purity % for the purchase's type."""
    target = Decimal(line.purity or 0).quantize(Decimal("0.001"))
    rows = (
        await session.execute(
            select(Purity).where(
                Purity.product_type_id == purchase.product_type_id, Purity.is_deleted.is_(False)
            )
        )
    ).scalars().all()
    match = next((r for r in rows if Decimal(r.value).quantize(Decimal("0.001")) == target), None)
    if match is None:
        raise ValidationError(
            f"Line {line.line_no}: purity {target.normalize()}% is not in the Purity master for this "
            "product type, so its pieces can't get a valid Tag Number. Add it under "
            "Products → Meta Data → Purity (or correct the purchase line) before tagging."
        )
    return match


async def tag_items(
    session: AsyncSession, req: TagRequest, actor_user_id: int, branch_id: int
) -> TagResult:
    purchase = await _get_purchase(session, req.receipt_no, lock=True)
    line = next((it for it in purchase.active_items if it.id == req.purchase_item_id), None)
    if line is None:
        raise ValidationError("That purchase line does not belong to this receipt.")

    # Hard block: never allow Tagged Qty > Purchased Qty (recount inside the txn).
    tagged = await tagged_totals(session, [line.id])
    already, already_g = tagged.get(line.id, (0, _ZERO))
    pending = int(line.pcs or 0) - already
    if len(req.items) > pending:
        raise ConflictError(
            f"Only {pending} piece(s) pending for this line; cannot tag {len(req.items)}."
        )

    # Purchase-derived classification comes from the purchase line itself — never
    # from the client — so a piece (and its permanent Tag Number) always matches
    # the line it was tagged from.
    cat = await session.get(ProductCategory, line.category_id) if line.category_id else None
    sub = await session.get(ProductSubcategory, line.subcategory_id) if line.subcategory_id else None
    purity_row = await _purity_for_line(session, purchase, line)
    pv = Decimal(purity_row.value)
    name = (sub.name if sub else (cat.name if cat else "Item"))

    created: list[Product] = []
    new_g = _ZERO
    for item in req.items:
        # Weight Details are captured per piece. L.Wt is no longer part of the
        # workflow: net weight == gross weight.
        gross = Decimal(item.gross_wt or 0)
        net = gross
        pure = net * pv / Decimal("100") if pv else _ZERO
        # Net MC: per-piece when charged /pcs, else rate × net weight (/gm).
        mc_amount = Decimal(item.mc or 0)
        net_mc = mc_amount if item.mc_type == "/pcs" else mc_amount * net
        hm_charge = Decimal(item.hm_charge or 0)
        hm_tax_pct = Decimal(item.hm_tax_pct or 0)
        hm_with_tax = hm_charge * (Decimal("1") + hm_tax_pct / Decimal("100"))
        p = Product(
            branch_id=branch_id, created_by=actor_user_id, updated_by=actor_user_id,
            tag_number=f"__pending__{req.purchase_item_id}_{len(created)}_{dt.datetime.now().timestamp()}",
            receipt_number=purchase.receipt_no, purchase_item_id=line.id,
            inward_date=dt.date.today(), name=name,
            product_type_id=purchase.product_type_id, category_id=line.category_id,
            subcategory_id=line.subcategory_id, purity_id=purity_row.id,
            section_id=line.section_id,
            floor_id=line.section.floor_id if line.section else None,  # floor of that section
            inward_type_id=req.inward_type_id,
            dealer_id=purchase.dealer_id, purchase_order_number=purchase.invoice_no,
            pcs=1, pcs_rate=_q(item.piece_rate, _MONEY_Q),
            gross_wt=_q(gross, _WT_Q), less_wt=_ZERO,
            net_wt=_q(net, _WT_Q), pure_wt=_q(pure, _WT_Q), avail_wt=_q(net, _WT_Q),
            mc=_q(mc_amount, _MONEY_Q), mc_type=item.mc_type, net_mc=_q(net_mc, _MONEY_Q),
            wastage=Decimal(item.wastage or 0), wastage_type=item.wastage_type,
            hm_charge=_q(hm_charge, _MONEY_Q), hm_tax_pct=hm_tax_pct,
            hm_with_tax=_q(hm_with_tax, _MONEY_Q),
            huid="", rfid_tag_number="",
            is_stone_product=req.is_stone_product,
            stone_wt=_q(req.stone_wt, _WT_Q), stone_cost=_q(req.stone_cost, _MONEY_Q),
            product_video=req.product_video or "", status="in_stock",
            total_amount=_q(item.piece_rate, _MONEY_Q),
            specifications=[], additional_charges=[],
        )
        session.add(p)
        await session.flush()  # assigns p.id
        p.tag_number = build_tag_number(cat, sub, purity_row, p.id)
        created.append(p)
        new_g += gross

    # Soft weight warning (does not block).
    warnings: list[str] = []
    total_after = already_g + new_g
    if total_after > Decimal(line.gross_wt or 0) + _WT_TOLERANCE:
        warnings.append(
            f"Tagged gross weight {_q(total_after, _WT_Q)}g now exceeds the purchased "
            f"{_q(line.gross_wt, _WT_Q)}g for this line."
        )

    await record_audit(
        session, actor_user_id=actor_user_id, action="tag",
        entity_type="purchase_item", entity_id=line.id,
        after={"receipt_no": purchase.receipt_no, "tagged": len(created)},
    )
    await session.commit()

    updated_line = _line_status(line, already + len(created), already_g + new_g)
    updated_line.product_type_id = purchase.product_type_id
    return TagResult(
        created=[TaggedItemOut.model_validate(p) for p in created],
        line=updated_line,
        warnings=warnings,
    )
