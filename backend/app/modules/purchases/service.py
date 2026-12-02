"""Dealer Purchase business logic.

Calculation formulas here are best-effort silver-trade defaults (documented at
each step) and are meant to be refined once the shop confirms exact rules.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.audit.service import record_audit
from app.common.list_query import ListParams, apply_list_query, paginate
from app.common.locking import lock_row
from app.common.money import money
from app.core.config import settings
from app.core.exceptions import ConflictError, PermissionDeniedError, ValidationError
from app.core.uploads import has_file
from app.modules.branches.models import Branch
from app.modules.dealers.models import Dealer
from app.modules.purchases import lifecycle, pricing
from app.modules.inventory.models import Product
from app.modules.inventory.service import STATUS_IN_STOCK, STATUS_REVERSED
from app.modules.purchases.models import (
    STATUS_CANCELLED,
    STATUS_POSTED,
    Purchase,
    PurchaseChangeLog,
    PurchaseItem,
)
from app.modules.purchases.schemas import (
    ChangeLogOut,
    DealerCrDr,
    PurchaseAmend,
    PurchaseCreate,
    PurchaseDetail,
    PurchaseItemRow,
    PurchaseListRow,
    PurchaseSummary,
    PurchaseUpdate,
)
from app.modules.taxes.models import Tax
from app.rbac.models import User

_WT_Q = Decimal("0.001")
_MONEY_Q = Decimal("0.01")
_ZERO = Decimal("0")


def _d(v) -> Decimal:
    return Decimal(v or 0)


def _q(v, q) -> Decimal:
    return Decimal(v or 0).quantize(q)


def _fy_code(day: dt.date) -> str:
    """Indian financial year (Apr-Mar) as a 4-digit code, e.g. FY2025-26 -> '2526'."""
    start = day.year if day.month >= 4 else day.year - 1
    end = start + 1
    return f"{start % 100:02d}{end % 100:02d}"


async def _next_receipt_no(session: AsyncSession, branch_code: str, day: dt.date) -> str:
    prefix = f"{branch_code}{_fy_code(day)}RMO"
    rows = (
        await session.execute(select(Purchase.receipt_no).where(Purchase.receipt_no.like(f"{prefix}%")))
    ).scalars().all()
    max_seq = 0
    for no in rows:
        tail = no[len(prefix):]
        if tail.isdigit():
            max_seq = max(max_seq, int(tail))
    return f"{prefix}{max_seq + 1:04d}"


async def _tax_rate_map(session: AsyncSession, tax_ids: set[int]) -> dict[int, Decimal]:
    tax_ids = {t for t in tax_ids if t}
    if not tax_ids:
        return {}
    rows = (await session.execute(select(Tax.id, Tax.rate).where(Tax.id.in_(tax_ids)))).all()
    return {r.id: _d(r.rate) for r in rows}


def _compute_item(src, tax_rates: dict[int, Decimal]) -> dict:
    """Per-line derived fields. See inline notes for the assumed formulas.

    The line's Transaction Type picks the pricing method (see ``pricing``):
    ``piece`` -> Piece Rate x Pcs only; ``gm`` -> the weight-based formulas only;
    legacy (None) -> the original combined calculation, unchanged.

    Money (``app.common.money``): every currency figure is rounded to the nearest paisa
    (ROUND_HALF_UP) where it is produced, and totals are sums of those rounded figures,
    so sub total + tax = total exactly. Weights keep their own 3-dp quantization."""
    if src.transaction_type == pricing.PIECE:
        return _compute_piece_item(src, tax_rates)
    by_weight_only = src.transaction_type == pricing.GM
    gross = _d(src.gross_wt)
    net = _d(src.net_wt) or gross  # blank Net Wt falls back to Gross Wt
    pcs = int(src.pcs or 0)
    wastage = _d(src.wastage)
    # Tot Wst: interpret the entered wastage per Wst Type.
    if src.wst_type == "%":
        tot_wst = net * wastage / Decimal("100")
    elif src.wst_type == "/gm":
        tot_wst = net * wastage
    elif src.wst_type == "/pcs":
        tot_wst = Decimal(pcs) * wastage
    else:  # flat
        tot_wst = wastage
    # Fineness: Touch% drives it when Calc Type uses touch; else declared Purity.
    use_touch = src.calc_type in ("Touch in %", "Both") and _d(src.touch_pct) > 0
    fineness = _d(src.touch_pct) if use_touch else _d(src.purity)
    base_fine = net * fineness / Decimal("100")
    # Wastage adds fine metal when Calc Type includes wastage.
    add_wst = tot_wst if src.calc_type in ("Wastage", "Both") else _ZERO
    pure_wt = base_fine + add_wst
    # Making charge.
    mc_value = money(src.mc_value)
    if src.mc_units == "gm":
        mc_per_gram = mc_value
        mc_amt = money(mc_value * net)
    else:  # flat
        mc_amt = mc_value
        mc_per_gram = money(mc_value / net) if net else _ZERO
    # Piece rate (legacy lines only: a gm line is priced by weight alone).
    piece_rate = _ZERO if by_weight_only else money(src.piece_rate)
    tot_piece_rate = money(piece_rate * net if src.piece_rate_units == "gm" else piece_rate * Decimal(pcs))
    # Sub total = metal value (pure x rate/gm) + charges. The metal value uses the
    # unrounded pure weight, as before (weight rounding is a separate, open decision).
    rate_per_gram = money(src.rate_per_gram)
    misc = money(src.misc_cost)
    stone = money(src.stone_cost)
    sub_total = money(pure_wt * rate_per_gram + mc_amt + tot_piece_rate + misc + stone)
    tax_val = money(sub_total * tax_rates.get(src.tax_id, _ZERO) / Decimal("100"))
    return {
        "net_wt": _q(net, _WT_Q),
        "tot_wst": _q(tot_wst, _WT_Q),
        "pure_wt": _q(pure_wt, _WT_Q),
        "mc_per_gram": mc_per_gram,
        "mc_amt": mc_amt,
        "tot_piece_rate": tot_piece_rate,
        "sub_total": sub_total,
        "tax_val": tax_val,
        "total_with_tax": sub_total + tax_val,
    }


def _compute_piece_item(src, tax_rates: dict[int, Decimal]) -> dict:
    """A Piece line: Tot P.Rate = Piece Rate x Pcs. No weight-based figure is
    calculated or added (weights, purity, wastage, touch, MC, misc, rate/gm)."""
    tot_piece_rate = money(money(src.piece_rate) * Decimal(int(src.pcs or 0)))
    sub_total = tot_piece_rate + money(src.stone_cost)
    tax_val = money(sub_total * tax_rates.get(src.tax_id, _ZERO) / Decimal("100"))
    return {
        "net_wt": _q(src.net_wt, _WT_Q),
        "tot_wst": _q(_ZERO, _WT_Q),
        "pure_wt": _q(_ZERO, _WT_Q),
        "mc_per_gram": money(_ZERO),
        "mc_amt": money(_ZERO),
        "tot_piece_rate": tot_piece_rate,
        "sub_total": sub_total,
        "tax_val": tax_val,
        "total_with_tax": sub_total + tax_val,
    }


def _compute_header(data, items: list[PurchaseItem], tax_rates: dict[int, Decimal]) -> dict:
    pcs = sum(int(i.pcs or 0) for i in items)
    gross = sum((_d(i.gross_wt) for i in items), _ZERO)
    net = sum((_d(i.net_wt) for i in items), _ZERO)
    pure = sum((_d(i.pure_wt) for i in items), _ZERO)
    # Line money figures are already rounded to the paisa: their sums are exact.
    mc_amt = sum((money(i.mc_amt) for i in items), _ZERO)
    piece_rate = sum((money(i.tot_piece_rate) for i in items), _ZERO)
    stone = sum((money(i.stone_cost) for i in items), _ZERO)
    misc = sum((money(i.misc_cost) for i in items), _ZERO)
    line_sub = sum((money(i.sub_total) for i in items), _ZERO)
    line_tax = sum((money(i.tax_val) for i in items), _ZERO)

    rate = money(data.current_rate)
    charges = mc_amt + piece_rate + misc + stone
    by = data.bill_value_by
    if by == "Pure Weight":
        bill_value = pure * rate
    elif by == "Net Weight":
        bill_value = net * rate
    elif by == "MC & Other Charge":
        bill_value = charges
    elif by == "Net Weight & Value":
        bill_value = net * rate + charges
    elif by == "Pure Weight & Value":
        bill_value = pure * rate + charges
    elif by == "Cash For Purchase":
        bill_value = line_sub
    else:  # NIL
        bill_value = _ZERO
    bill_value = money(bill_value)

    hm_charge = money(data.hallmark_charge)
    hm_tax_value = money(hm_charge * _d(data.hm_tax_pct) / Decimal("100"))
    hm_tax_with_charge = hm_charge + hm_tax_value

    # Header tax: from the chosen Tax Details rate on the bill value, else the
    # sum of the line taxes.
    if data.tax_detail_id:
        tax_amount = money(bill_value * tax_rates.get(data.tax_detail_id, _ZERO) / Decimal("100"))
    else:
        tax_amount = line_tax

    round_off = money(data.round_off)
    tcs = money(data.tcs_collected)
    total_with_tax = bill_value + hm_tax_with_charge + tax_amount + tcs + round_off

    tds_amt = money(money(data.tds_applicable_amt) * _d(data.tds_slab_pct) / Decimal("100"))
    pay_amount = total_with_tax - tds_amt

    return {
        "total_pcs": pcs,
        "gross_wt": _q(gross, _WT_Q), "net_wt": _q(net, _WT_Q), "pure_wt": _q(pure, _WT_Q),
        "mc_amt": mc_amt, "tot_piece_rate": piece_rate,
        "stone_cost": stone, "misc_cost": misc,
        "hm_tax_value": hm_tax_value,
        "hm_tax_with_charge": hm_tax_with_charge,
        "bill_value": bill_value,
        "tax_amount": tax_amount,
        "total_with_tax": money(total_with_tax),
        "tds_amount": tds_amt,
        "pay_amount": money(pay_amount),
        "curr_txn_value": money(total_with_tax),
        "curr_txn_metal": _q(pure, _WT_Q),
    }


def _cr_dr(purchase: Purchase) -> DealerCrDr:
    d = purchase.dealer
    credit_value = _d(d.credit_value) if d else _ZERO
    debit_value = _d(d.debit_value) if d else _ZERO
    return DealerCrDr(
        credit_value=credit_value, debit_value=debit_value,
        credit_metal=_d(d.credit_metal) if d else _ZERO,
        debit_metal=_d(d.debit_metal) if d else _ZERO,
        curr_txn_value=_d(purchase.curr_txn_value),
        curr_txn_metal=_d(purchase.curr_txn_metal),
        bal_value=money(credit_value + _d(purchase.curr_txn_value) - debit_value),
    )


def _to_list_row(purchase: Purchase) -> PurchaseListRow:
    row = PurchaseListRow.model_validate(purchase)
    lines = purchase.active_items
    cats = {i.category.name for i in lines if i.category}
    subs = {i.subcategory.name for i in lines if i.subcategory}
    floors = {i.section.floor.label for i in lines if i.section and i.section.floor}
    secs = {i.section.name for i in lines if i.section}
    row.category_display = ", ".join(sorted(cats)) if cats else "-"
    row.subcategory_display = ", ".join(sorted(subs)) if subs else "-"
    row.floor_display = ", ".join(sorted(floors)) if floors else "-"
    row.section_display = ", ".join(sorted(secs)) if secs else "-"
    return row


async def list_purchases(session: AsyncSession, params: ListParams, *, filters=None):
    dealer_alias = aliased(Dealer)
    stmt = (
        select(Purchase)
        .options(selectinload(Purchase.items))
        .outerjoin(dealer_alias, Purchase.dealer_id == dealer_alias.id)
        .where(Purchase.is_deleted.is_(False))
    )
    columns = {
        "receipt_no": Purchase.receipt_no,
        "invoice_no": Purchase.invoice_no,
        "transaction_date": Purchase.transaction_date,
        "dealer": dealer_alias.name,
        "received_type": Purchase.received_type,
        "status": Purchase.status,
    }
    stmt = apply_list_query(
        stmt, columns, params,
        search_fields=["receipt_no", "invoice_no"],
        filters=filters, default_sort=Purchase.transaction_date.desc(),
    )
    result = await paginate(session, stmt, params.page, params.page_size)
    rows = [_to_list_row(p) for p in result.items]

    # Cancelled purchases stay listed but don't count towards the totals.
    base = select(Purchase).where(
        Purchase.is_deleted.is_(False), Purchase.status != STATUS_CANCELLED
    )
    base = apply_list_query(
        base, columns, ListParams(search=params.search, page=1, page_size=1),
        search_fields=["receipt_no", "invoice_no"], filters=filters,
    )
    sub = base.subquery()
    agg = (
        await session.execute(
            select(
                func.count(),
                func.coalesce(func.sum(sub.c.gross_wt), 0),
                func.coalesce(func.sum(sub.c.net_wt), 0),
                func.coalesce(func.sum(sub.c.pure_wt), 0),
                func.coalesce(func.sum(sub.c.bill_value), 0),
                func.coalesce(func.sum(sub.c.total_with_tax), 0),
            ).select_from(sub)
        )
    ).one()
    summary = PurchaseSummary(
        count=agg[0], gross_wt=_d(agg[1]), net_wt=_d(agg[2]), pure_wt=_d(agg[3]),
        bill_value=_d(agg[4]), total_with_tax=_d(agg[5]),
    )
    return rows, result.total, summary


async def get_purchase(session: AsyncSession, purchase_id: int) -> Purchase:
    return await lifecycle.load(session, purchase_id)


async def _user_names(session: AsyncSession, ids: set) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (
        await session.execute(select(User.id, User.full_name, User.username).where(User.id.in_(ids)))
    ).all()
    return {r.id: (r.full_name or r.username) for r in rows}


def image_url(purchase_id: int, key: str | None) -> str:
    """Authenticated API URL of the bill image ('' if none) — never the storage key."""
    if not has_file(key):
        return ""
    version = key.rsplit("/", 1)[-1].split(".", 1)[0][:12]
    return f"{settings.api_prefix}/purchases/{purchase_id}/image?v={version}"


async def build_detail(session: AsyncSession, purchase: Purchase) -> PurchaseDetail:
    """Full detail incl. per-line tagging status and which fields are locked."""
    tagged = await lifecycle.tagged_for(session, purchase)
    detail = PurchaseDetail.model_validate(purchase)
    detail.image_path = image_url(purchase.id, purchase.image_path)
    row = _to_list_row(purchase)
    for f in ("category_display", "subcategory_display", "floor_display", "section_display"):
        setattr(detail, f, getattr(row, f))
    items: list[PurchaseItemRow] = []
    for it in purchase.active_items:
        r = PurchaseItemRow.model_validate(it)
        t_qty, t_g = tagged.get(it.id, (0, _ZERO))
        r.tagged_qty, r.tagged_g_wt = t_qty, _q(t_g, _WT_Q)
        r.pending_qty = max(int(it.pcs or 0) - t_qty, 0)
        r.locked_fields = sorted(lifecycle.LINE_IDENTITY) if t_qty else []
        items.append(r)
    detail.items = items
    detail.tagged_qty = sum(i.tagged_qty for i in items)
    detail.cr_dr = _cr_dr(purchase)
    names = await _user_names(session, {purchase.posted_by, purchase.cancelled_by})
    detail.posted_by_name = names.get(purchase.posted_by, "")
    detail.cancelled_by_name = names.get(purchase.cancelled_by, "")
    detail.amendment_count = (
        await session.execute(
            select(func.count(func.distinct(PurchaseChangeLog.amendment_no))).where(
                PurchaseChangeLog.purchase_id == purchase.id,
                PurchaseChangeLog.change_type.in_(["update", "add_line", "remove_line", "image"]),
            )
        )
    ).scalar_one()
    return detail


async def _recompute(session: AsyncSession, purchase: Purchase) -> None:
    """Recompute every derived line and header figure from the stored inputs."""
    lines = purchase.active_items
    tax_ids = {i.tax_id for i in lines} | {purchase.tax_detail_id}
    tax_rates = await _tax_rate_map(session, {t for t in tax_ids if t})
    for it in lines:
        for k, v in _compute_item(it, tax_rates).items():
            setattr(it, k, v)
    for k, v in _compute_header(purchase, lines, tax_rates).items():
        setattr(purchase, k, v)


async def create_purchase(
    session: AsyncSession, data: PurchaseCreate, actor_user_id: int, branch_id: int,
) -> Purchase:
    """Create a DRAFT. Its Receipt No is issued only when it is posted."""
    purchase = Purchase(
        branch_id=branch_id, receipt_no=None,
        created_by=actor_user_id, updated_by=actor_user_id,
    )
    purchase.items = []
    await lifecycle.validate_master_references(session, purchase, data)
    await lifecycle.validate_classification(session, purchase, data)
    lifecycle.reconcile(purchase, data, {}, locked=False)
    lifecycle.validate_pricing(purchase)
    await _recompute(session, purchase)
    # PUR-029: under the dealer lock, before the purchase is written.
    await lifecycle.ensure_invoice_unique(session, purchase)
    session.add(purchase)
    await session.flush()
    await record_audit(
        session, actor_user_id=actor_user_id, action="create",
        entity_type="purchase", entity_id=purchase.id,
        after={"status": purchase.status, "invoice_no": purchase.invoice_no},
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def update_draft(
    session: AsyncSession, purchase_id: int, data: PurchaseUpdate, actor_user_id: int,
) -> Purchase:
    """Edit a DRAFT. Lines are reconciled in place — ids are preserved."""
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    lifecycle.ensure_can(purchase, "edit")  # posted -> amend; cancelled -> final
    await lifecycle.validate_master_references(session, purchase, data)
    tagged = await lifecycle.tagged_for(session, purchase)
    await lifecycle.validate_classification(session, purchase, data, tagged)
    pair_before = lifecycle.invoice_pair(purchase)
    lifecycle.reconcile(purchase, data, tagged, locked=False)
    lifecycle.validate_pricing(purchase)
    await _recompute(session, purchase)
    if lifecycle.invoice_pair(purchase) != pair_before:
        # PUR-029: purchase lock (taken by load) first, then the dealer lock.
        await lifecycle.ensure_invoice_unique(session, purchase)
    purchase.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="update",
        entity_type="purchase", entity_id=purchase.id, after={"status": purchase.status},
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def post_purchase(
    session: AsyncSession, purchase_id: int, actor_user_id: int, branch_code: str,
) -> Purchase:
    """DRAFT -> POSTED: validate, issue the Receipt No, lock."""
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    # Before validation and before any Receipt No is generated: only a draft posts.
    lifecycle.ensure_can(purchase, "post")
    await lifecycle.validate_for_posting(session, purchase)
    # Serialise Receipt No issuance per branch: without this, simultaneous posts read
    # the same max sequence and collide on the unique constraint.
    await lock_row(session, Branch, purchase.branch_id, "code")
    # PUR-029: posting re-checks the invoice under the dealer lock (taken last).
    await lifecycle.ensure_invoice_unique(session, purchase)
    receipt_no = await _next_receipt_no(session, branch_code, purchase.transaction_date)
    await lifecycle.post(session, purchase, actor=actor_user_id, receipt_no=receipt_no)
    await record_audit(
        session, actor_user_id=actor_user_id, action="post",
        entity_type="purchase", entity_id=purchase.id, after={"receipt_no": receipt_no},
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def amend_purchase(
    session: AsyncSession, purchase_id: int, data: PurchaseAmend, actor_user_id: int,
) -> Purchase:
    """Controlled, field-audited change to a POSTED purchase (lines updated in place)."""
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    lifecycle.ensure_can(purchase, "amend")
    await lifecycle.validate_master_references(session, purchase, data)
    tagged = await lifecycle.tagged_for(session, purchase)
    before = lifecycle.snapshot_totals(purchase)
    await lifecycle.validate_classification(session, purchase, data, tagged)
    pair_before = lifecycle.invoice_pair(purchase)
    changes = lifecycle.reconcile(purchase, data, tagged, locked=True)
    if not changes:
        raise ValidationError("No changes to amend.")
    lifecycle.validate_pricing(purchase)
    await _recompute(session, purchase)
    if lifecycle.invoice_pair(purchase) != pair_before:
        # PUR-029: purchase lock (taken by load) first, then the dealer lock.
        await lifecycle.ensure_invoice_unique(session, purchase)
    # R6: the amended purchase must still satisfy every posting rule. Checked on the
    # final state, before any history, audit or inventory change is written.
    await lifecycle.validate_amended_state(session, purchase)
    changes += lifecycle.derived_changes(before, purchase)
    purchase.updated_by = actor_user_id
    reason = data.reason.strip()
    amendment_no = await lifecycle.next_amendment_no(session, purchase.id)
    await lifecycle.write_log(
        session, purchase, changes, reason=reason, actor=actor_user_id, amendment_no=amendment_no,
    )
    synced = await lifecycle.propagate_to_inventory(session, purchase, changes, actor=actor_user_id)
    await record_audit(
        session, actor_user_id=actor_user_id, action="amend",
        entity_type="purchase", entity_id=purchase.id,
        after={
            "receipt_no": purchase.receipt_no, "amendment_no": amendment_no,
            "fields": sorted({c.field for c in changes}),
            "inventory_rows_synced": synced, "reason": reason,
        },
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def delete_purchase(session: AsyncSession, purchase_id: int, actor_user_id: int) -> None:
    """Only DRAFTS can be deleted (soft). A posted purchase owns a Receipt No and may
    have tagged inventory, so it is never deleted — it is cancelled instead."""
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    lifecycle.ensure_can(purchase, "delete")
    now = dt.datetime.now(dt.timezone.utc)
    purchase.is_deleted = True
    purchase.deleted_at = now
    purchase.updated_by = actor_user_id
    for it in purchase.active_items:  # soft only — line ids stay intact
        it.is_deleted = True
        it.deleted_at = now
    await record_audit(
        session, actor_user_id=actor_user_id, action="delete",
        entity_type="purchase", entity_id=purchase.id, before={"status": purchase.status},
    )
    await session.commit()


async def _reverse_pieces(
    session: AsyncSession, purchase: Purchase, pieces: list[Product], actor_user_id: int,
) -> None:
    """in_stock -> reversed, as a compare-and-set on each piece's current state.

    The caller holds the purchase lock, and every piece mutation of a receipt-tagged
    piece (tagging, voiding, amendment) takes that lock first, so the pieces read are
    still current. The predicate keeps that true even if a writer ever skips the lock:
    a piece that is no longer live and in stock is never overwritten (a voided piece
    can't become reversed); the whole cancellation is refused instead and rolls back.
    On PostgreSQL (READ COMMITTED) the predicate is re-checked against the latest
    committed row version after any row-lock wait."""
    if not pieces:
        return
    result = await session.execute(
        update(Product)
        .where(
            Product.id.in_([p.id for p in pieces]),
            Product.status == STATUS_IN_STOCK,
            Product.is_deleted.is_(False),
        )
        .values(status=STATUS_REVERSED, updated_by=actor_user_id)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != len(pieces):
        raise ConflictError(
            f"Cannot cancel {purchase.receipt_no}: its tagged inventory changed while it was "
            "being cancelled. Nothing was changed — please review the pieces and try again."
        )


async def cancel_purchase(
    session: AsyncSession, purchase_id: int, actor_user_id: int, *, reason: str,
) -> Purchase:
    """Controlled cancellation / reversal of a POSTED purchase.

    Nothing is deleted. The purchase keeps its id, Receipt No and lines and becomes
    CANCELLED (fully immutable). Every tagged piece from it keeps its Tag Number and
    purchase_item_id but moves from ``in_stock`` to ``reversed`` — out of live stock.
    Refused if any tagged piece is no longer in stock (e.g. sold): that stock can't be
    reversed by cancelling the purchase.
    """
    reason = reason.strip()
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    lifecycle.ensure_can(purchase, "cancel")

    item_ids = [it.id for it in purchase.items]
    pieces = (
        await session.execute(
            select(Product).where(
                Product.purchase_item_id.in_(item_ids), Product.is_deleted.is_(False)
            ).order_by(Product.id)
        )
    ).scalars().all()
    blocked = [p.tag_number for p in pieces if p.status != STATUS_IN_STOCK]
    if blocked:
        raise ConflictError(
            f"Cannot cancel {purchase.receipt_no}: tagged piece(s) {', '.join(blocked)} are no "
            "longer in stock. Only in-stock inventory can be reversed."
        )

    line_no = {it.id: it for it in purchase.items}
    changes = [lifecycle.Change("status", STATUS_POSTED, STATUS_CANCELLED, "cancel")]
    for p in pieces:
        changes.append(lifecycle.Change(
            f"Tag {p.tag_number}", STATUS_IN_STOCK, STATUS_REVERSED, "reverse",
            item=line_no.get(p.purchase_item_id),
        ))
    await _reverse_pieces(session, purchase, pieces, actor_user_id)
    now = dt.datetime.now(dt.timezone.utc)
    purchase.status = STATUS_CANCELLED
    purchase.cancelled_at = now
    purchase.cancelled_by = actor_user_id
    purchase.cancel_reason = reason
    purchase.updated_by = actor_user_id
    await lifecycle.write_log(
        session, purchase, changes, reason=reason, actor=actor_user_id,
        amendment_no=await lifecycle.next_amendment_no(session, purchase.id),
    )
    await record_audit(
        session, actor_user_id=actor_user_id, action="cancel",
        entity_type="purchase", entity_id=purchase.id,
        after={
            "receipt_no": purchase.receipt_no, "reason": reason,
            "reversed_tags": [p.tag_number for p in pieces],
        },
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def set_image(
    session: AsyncSession, purchase_id: int, path: str, actor_user_id: int,
    *, perms: set[str], reason: str = "",
) -> None:
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    superuser = "*" in perms
    lifecycle.ensure_can(purchase, "image")
    if purchase.status == STATUS_POSTED:
        if not (superuser or "purchase:amend" in perms):
            raise PermissionDeniedError("A posted purchase is locked.")
        if len(reason.strip()) < 5:
            raise ValidationError(
                "A reason is required to change the bill image of a posted purchase."
            )
        await lifecycle.write_log(
            session, purchase,
            [lifecycle.Change("image_path", purchase.image_path, path, "image")],
            reason=reason.strip(), actor=actor_user_id,
            amendment_no=await lifecycle.next_amendment_no(session, purchase.id),
        )
    elif not (superuser or "purchase:update" in perms):
        raise PermissionDeniedError("You do not have permission to edit purchases.")
    purchase.image_path = path
    purchase.updated_by = actor_user_id
    await session.commit()


async def history(session: AsyncSession, purchase_id: int) -> list[ChangeLogOut]:
    await lifecycle.load(session, purchase_id)
    rows = (
        await session.execute(
            select(PurchaseChangeLog)
            .where(PurchaseChangeLog.purchase_id == purchase_id)
            .order_by(PurchaseChangeLog.changed_at.desc(), PurchaseChangeLog.id)
        )
    ).scalars().all()
    names = await _user_names(session, {r.changed_by for r in rows})
    out = []
    for r in rows:
        o = ChangeLogOut.model_validate(r)
        if r.change_type == "update":
            o.field = lifecycle.label(r.field)
        o.changed_by_name = names.get(r.changed_by, "")
        out.append(o)
    return out
