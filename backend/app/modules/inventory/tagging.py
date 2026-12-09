"""Receipt-based inventory tagging.

Turns purchased quantities into individual tagged inventory items. Each physical
piece becomes one ``Product`` (pcs = 1) with a unique, auto-generated Tag Number,
linked to its purchase line (``purchase_item_id``) and Receipt No. Tagged Qty can
never exceed Purchased Qty, and the tagged gross weight of a weight-based line can
never exceed its purchased Gross Wt (GM-012: zero tolerance). Both are hard blocks,
checked under the purchase lock before anything is written (quantity first).

How a line is tagged follows the line's own, persisted Transaction Type:

* ``gm`` (and legacy lines): one entry per piece with its weight details; purity
  comes from the line and the Purity master.
* ``piece``: only a quantity. Each piece becomes one asset with no weight or purity,
  carrying the line's Piece Rate and Transaction Type. No gram-based valuation or
  weight check applies.

Tagging never changes the purchase or its value.

Idempotency: every tagging request carries a client-generated key (``Idempotency-Key``
header). The key is recorded in ``inventory_tag_requests`` in the same transaction as
the pieces, so a retry of a request that was already committed (e.g. its response was
lost) gets the original result back and creates nothing. The same key with a
different request is refused. Concurrent requests with one key are serialised by the
purchase lock, and the unique index on the key is the final guard.
"""
import datetime as dt
import hashlib
import json
import re
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.audit.service import record_audit
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import Ref, validate_references
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationError
from app.modules.inventory.models import Product, TagRequestRecord
from app.modules.inventory.schemas import (
    LabelRef,
    NameRef,
    ReceiptLine,
    ReceiptStatus,
    TaggedItemOut,
    TagRequest,
    TagRequestStatus,
    TagResult,
)
from app.modules.inventory.service import build_tag_number
from app.modules.lookups.models import LookupCategory, LookupItem
from app.modules.metal_rates.models import Purity
from app.modules.product_categories.models import ProductCategory
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem
from app.modules.purchases.pricing import PIECE

# Purity segment of a piece-priced item's Tag Number (it has no purity).
PIECE_TAG_CODE = "PC"

_WT_Q = Decimal("0.001")
_ZERO = Decimal("0")


class TagWeightExceededError(ConflictError):
    """GM-012: the request would tag more gross weight than the line has left."""

    code = "tag_weight_exceeded"


def _q(v, q) -> Decimal:
    return Decimal(v or 0).quantize(q)


def check_weight_available(line: PurchaseItem, already_g: Decimal, items) -> None:
    """GM-012 (owner-confirmed): the cumulative tagged gross weight of a line may equal
    but never exceed its purchased Gross Wt — no tolerance. Weights are compared exactly
    as they are stored (3 decimals): each piece rounded like ``gross_wt`` is stored, the
    already-tagged total (live assets; voided ones excluded) and the purchased weight.
    Called under the purchase lock, after the quantity check and before anything is
    written, so a refusal creates nothing and concurrent requests cannot together
    exceed the line."""
    attempted = sum((_q(Decimal(str(i.gross_wt)), _WT_Q) for i in items), _ZERO)
    available = _q(Decimal(line.gross_wt or 0), _WT_Q) - _q(already_g, _WT_Q)
    if attempted > available:
        shown = max(available, _ZERO)
        raise TagWeightExceededError(
            f"Cannot tag {attempted:.3f} g. Only {shown:.3f} g is available for tagging "
            "against this purchase.",
            details={"attempted_g": f"{attempted:.3f}", "available_g": f"{shown:.3f}",
                     "purchased_g": f"{_q(line.gross_wt, _WT_Q):.3f}",
                     "tagged_g": f"{_q(already_g, _WT_Q):.3f}"},
        )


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
    key = receipt_no.strip().lower()
    pid = None
    # The current Receipt No first, then the number issued before the 2026-12-09 format
    # (ERP-DEV-006: printed receipts and labels may still carry it).
    for column in (Purchase.receipt_no, Purchase.original_receipt_no):
        pid = (await session.execute(select(Purchase.id).where(
            func.lower(column) == key, Purchase.is_deleted.is_(False)))).scalar_one_or_none()
        if pid is not None:
            break
    where = (Purchase.id == pid, Purchase.is_deleted.is_(False))
    if lock and pid is not None:
        # Take the purchase's write lock BEFORE reading anything we validate, so
        # concurrent tagging / amendment / cancellation of this purchase serialise
        # (FOR UPDATE alone is a no-op on SQLite).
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
        line_no=it.line_no,
        transaction_type=it.transaction_type,
        category=_nref(it.category),
        subcategory=_nref(it.subcategory),
        section=_nref(it.section),
        purity=Decimal(it.purity or 0),
        total_qty=int(it.pcs or 0),
        total_g_wt=_q(gross, _WT_Q),
        wst=_q(it.tot_wst, _WT_Q),
        mc=money(it.mc_amt),
        stone_cost=money(it.stone_cost),
        tagged_qty=tagged_qty,
        tagged_g_wt=_q(tagged_g, _WT_Q),
        pending_qty=max(int(it.pcs or 0) - tagged_qty, 0),
        pending_g_wt=_q(gross - tagged_g, _WT_Q),
        category_id=it.category_id,
        subcategory_id=it.subcategory_id,
        section_id=it.section_id,
        mc_value=money(it.mc_value),
        mc_units=it.mc_units,
        wastage=Decimal(it.wastage or 0),
        wst_type=it.wst_type,
        piece_rate=money(it.piece_rate),
        piece_rate_units=it.piece_rate_units,
        sub_total=money(it.sub_total),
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
        purchase_id=purchase.id,
        invoice_no=purchase.invoice_no or "",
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


class IdempotencyConflictError(ConflictError):
    """The key already belongs to a DIFFERENT completed tagging request (distinct code:
    clients must not read it like an ordinary refusal).

    The conflicting request itself never changes anything: the conflict is raised
    before any piece or key record is written, and the transaction is rolled back.
    ``details`` tells the client what the key's record means for ITS operation:

    * ``resolution = "recorded_for_this_line"`` — the record was made by the same user
      for the same receipt line: it IS the outcome of the client's operation under
      this key (a client sends one payload per key; a different fingerprint means the
      request's canonical form changed). ``recorded`` is that original result.
    * ``resolution = "not_this_operation"`` — the record belongs to another user or
      another line. A key holds exactly one committed tagging, so the client's
      operation was never committed under this key. Nothing about the other
      operation is disclosed.
    * ``resolution = "undetermined"`` — the server cannot establish the outcome.
    ``tagging_performed`` is always False (for this request).
    """

    code = "idempotency_conflict"


class _Replayed(Exception):
    def __init__(self, result: TagResult):
        self.result = result


IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_\-:.]{8,128}$")


def validate_idempotency_key(key: str | None) -> str:
    key = (key or "").strip()
    if not key:
        raise ValidationError(
            "An Idempotency-Key header is required: generate one per tagging operation "
            "and send the same key again only when retrying that operation."
        )
    if not IDEMPOTENCY_KEY_RE.match(key):
        raise ValidationError(
            "Idempotency-Key must be 8-128 characters: letters, digits, '-', '_', ':' or '.'."
        )
    return key


def request_hash(req: TagRequest) -> str:
    """Canonical fingerprint of a tagging request (declared fields only)."""
    canonical = json.dumps(req.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _replay(
    session: AsyncSession, key: str, req_hash: str, actor_user_id: int, req: TagRequest,
) -> TagResult | None:
    """The original result of an already-completed request with this key, or None.
    Raises IdempotencyConflictError (with a resolution) if the key belongs to another request."""
    rec = (
        await session.execute(
            select(TagRequestRecord)
            .where(TagRequestRecord.idempotency_key == key)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if rec is None:
        return None
    if rec.actor_user_id != actor_user_id or rec.request_hash != req_hash:
        raise _conflict(rec, actor_user_id, req)
    return TagResult.model_validate(rec.response)


def _conflict(rec: TagRequestRecord, actor_user_id: int, req: TagRequest) -> IdempotencyConflictError:
    same_line = (
        rec.actor_user_id == actor_user_id
        and rec.purchase_item_id == req.purchase_item_id
        and (rec.receipt_no or "").strip().lower() == req.receipt_no.strip().lower()
    )
    if same_line and isinstance(rec.response, dict):
        return IdempotencyConflictError(
            "This request key was already used for a different version of a tagging request on "
            "this receipt line, and that tagging is recorded. Nothing new was tagged. Its recorded "
            "result is returned with this answer.",
            details={
                "tagging_performed": False, "resolution": "recorded_for_this_line",
                "recorded": rec.response,
                "recorded_at": rec.created_at.isoformat() if rec.created_at else None,
            },
        )
    if same_line:
        return IdempotencyConflictError(
            "This request key was already used on this receipt line, but its outcome cannot be "
            "established. Nothing new was tagged.",
            details={"tagging_performed": False, "resolution": "undetermined"},
        )
    return IdempotencyConflictError(
        "This request key belongs to a different tagging operation. Nothing was tagged by this "
        "request, and no tagging was ever recorded under this key for this receipt line.",
        details={"tagging_performed": False, "resolution": "not_this_operation"},
    )


async def tag_items(
    session: AsyncSession, req: TagRequest, actor_user_id: int, branch_id: int,
    *, idempotency_key: str,
) -> tuple[TagResult, bool]:
    """Tag pieces once per idempotency key. Returns (result, replayed)."""
    key = validate_idempotency_key(idempotency_key)
    req_hash = request_hash(req)
    done = await _replay(session, key, req_hash, actor_user_id, req)  # reads only
    if done is not None:
        return done, True
    key_checked = {"under_lock": False}  # set once the key is re-checked under the purchase lock
    try:
        return await _tag_items(session, req, actor_user_id, branch_id, key, req_hash, key_checked), False
    except _Replayed as r:
        await session.rollback()  # releases the purchase lock; nothing was written
        return r.result, True
    except IdempotencyConflictError:
        await session.rollback()  # found under the lock: undo the lock, nothing else was written
        raise
    except AppError as e:
        # Raised AFTER the key was re-checked under the purchase lock and found unused, and
        # rolled back: proof that no tagging is committed under this key (a commit needs
        # that lock and writes the key). Refusals raised before that point (401/403 from
        # authorisation, a receipt that cannot be loaded or locked) carry no marker, so a
        # client retrying an earlier, possibly committed request keeps it unresolved.
        await session.rollback()
        if key_checked["under_lock"]:
            e.details = {**(e.details or {}), "idempotency_checked": True}
        raise
    except IntegrityError:
        # A concurrent request with the same key committed first (unique key index).
        await session.rollback()
        done = await _replay(session, key, req_hash, actor_user_id, req)
        if done is not None:
            return done, True
        raise


async def tag_request_status(session: AsyncSession, key: str, actor_user_id: int) -> TagRequestStatus:
    """The completed tagging recorded under ``key`` FOR THIS USER (recovery of a request
    whose answer was lost, e.g. after the user lost permission to tag). Another user's
    record is never disclosed: it is reported exactly like "nothing recorded"."""
    key = validate_idempotency_key(key)
    rec = (
        await session.execute(select(TagRequestRecord).where(TagRequestRecord.idempotency_key == key))
    ).scalar_one_or_none()
    if rec is None or rec.actor_user_id != actor_user_id or not isinstance(rec.response, dict):
        raise NotFoundError(
            "No completed tagging is recorded under this request key for you.",
            details={"recorded": False},
        )
    return TagRequestStatus(
        status="recorded", receipt_no=rec.receipt_no or "", purchase_item_id=rec.purchase_item_id,
        recorded_at=rec.created_at, result=TagResult.model_validate(rec.response),
    )


async def _tag_items(
    session: AsyncSession, req: TagRequest, actor_user_id: int, branch_id: int,
    key: str, req_hash: str, key_checked: dict,
) -> TagResult:
    purchase = await _get_purchase(session, req.receipt_no, lock=True)
    # Re-check under the purchase lock: a request with this key may have committed
    # while we waited for the lock.
    done = await _replay(session, key, req_hash, actor_user_id, req)
    if done is not None:
        raise _Replayed(done)
    key_checked["under_lock"] = True
    line = next((it for it in purchase.active_items if it.id == req.purchase_item_id), None)
    if line is None:
        raise ValidationError("That purchase line does not belong to this receipt.")
    await validate_references(session, [
        Ref("inward_type_id", "Inward Type", LookupItem, req.inward_type_id, LookupCategory.INWARD_TYPE),
    ])
    by_piece = line.transaction_type == PIECE
    if by_piece:
        if req.items:
            raise ValidationError(
                f"Line {line.line_no} is priced per piece (Transaction Type: Piece): give the "
                "number of pieces to tag, without weight details."
            )
        if not req.quantity:
            raise ValidationError(
                f"Line {line.line_no} is priced per piece: enter how many pieces to tag."
            )
        count = req.quantity
    else:
        if req.quantity is not None:
            raise ValidationError(
                f"Line {line.line_no} is priced by weight: enter each piece's weight details "
                "instead of a quantity."
            )
        if not req.items:
            raise ValidationError("Enter at least one piece to tag.")
        count = len(req.items)

    # Hard block: never allow Tagged Qty > Purchased Qty (recount inside the txn,
    # under the purchase lock, so repeated or concurrent requests can't over-tag).
    tagged = await tagged_totals(session, [line.id])
    already, already_g = tagged.get(line.id, (0, _ZERO))
    pending = int(line.pcs or 0) - already
    if count > pending:
        raise ConflictError(
            f"Only {pending} piece(s) pending for this line; cannot tag {count}."
        )
    if not by_piece:
        # GM-012: then the gross weight, on the same recount under the same lock.
        check_weight_available(line, already_g, req.items)

    # Claim the key inside this transaction, before any piece is created. It is
    # committed together with the pieces, or rolled back with them.
    record = TagRequestRecord(
        idempotency_key=key, actor_user_id=actor_user_id, purchase_item_id=line.id,
        receipt_no=purchase.receipt_no or "", request_hash=req_hash,
    )
    session.add(record)
    await session.flush()

    # Purchase-derived classification comes from the purchase line itself — never
    # from the client — so a piece (and its permanent Tag Number) always matches
    # the line it was tagged from.
    cat = await session.get(ProductCategory, line.category_id) if line.category_id else None
    sub = await session.get(ProductSubcategory, line.subcategory_id) if line.subcategory_id else None
    name = (sub.name if sub else (cat.name if cat else "Item"))

    if by_piece:
        created = await _tag_piece_line(
            session, req, purchase, line, cat, sub, name, count, actor_user_id, branch_id,
        )
        return await _finish(session, purchase, line, created, already, already_g, _ZERO,
                             [], actor_user_id, record)

    purity_row = await _purity_for_line(session, purchase, line)
    pv = Decimal(purity_row.value)

    created: list[Product] = []
    new_g = _ZERO
    for item in req.items:
        # Weight Details are captured per piece. L.Wt is no longer part of the
        # workflow: net weight == gross weight.
        gross = Decimal(item.gross_wt or 0)
        net = gross
        pure = net * pv / Decimal("100") if pv else _ZERO
        # Net MC: per-piece when charged /pcs, else rate × net weight (/gm).
        # Money (nearest paisa, half-up): inputs are normalised before they are used.
        mc_amount = money(item.mc)
        net_mc = mc_amount if item.mc_type == "/pcs" else money(mc_amount * net)
        hm_charge = money(item.hm_charge)
        hm_tax_pct = Decimal(item.hm_tax_pct or 0)
        hm_with_tax = hm_charge + money(hm_charge * hm_tax_pct / Decimal("100"))
        p = Product(
            branch_id=branch_id, created_by=actor_user_id, updated_by=actor_user_id,
            tag_number=f"__pending__{req.purchase_item_id}_{len(created)}_{dt.datetime.now().timestamp()}",
            receipt_number=purchase.receipt_no, purchase_item_id=line.id,
            transaction_type=line.transaction_type,  # inherited, never re-chosen
            inward_date=dt.date.today(), name=name,
            product_type_id=purchase.product_type_id, category_id=line.category_id,
            subcategory_id=line.subcategory_id, purity_id=purity_row.id,
            section_id=line.section_id,
            floor_id=line.section.floor_id if line.section else None,  # floor of that section
            inward_type_id=req.inward_type_id,
            dealer_id=purchase.dealer_id, purchase_order_number=purchase.invoice_no,
            # INV-015: the line's Rate/Grm (per gram of pure weight), inherited at tagging.
            purchase_rate=money(line.rate_per_gram),
            pcs=1, pcs_rate=money(item.piece_rate),
            gross_wt=_q(gross, _WT_Q), less_wt=_ZERO,
            net_wt=_q(net, _WT_Q), pure_wt=_q(pure, _WT_Q), avail_wt=_q(net, _WT_Q),
            mc=money(mc_amount), mc_type=item.mc_type, net_mc=money(net_mc),
            wastage=Decimal(item.wastage or 0), wastage_type=item.wastage_type,
            hm_charge=money(hm_charge), hm_tax_pct=hm_tax_pct,
            hm_with_tax=money(hm_with_tax),
            huid="", rfid_tag_number="",
            is_stone_product=req.is_stone_product,
            stone_wt=_q(req.stone_wt, _WT_Q), stone_cost=money(req.stone_cost),
            product_video=req.product_video or "", status="in_stock",
            total_amount=money(item.piece_rate),
            specifications=[], additional_charges=[],
        )
        session.add(p)
        await session.flush()  # assigns p.id
        p.tag_number = build_tag_number(cat, sub, purity_row, p.id)
        created.append(p)
        new_g += _q(gross, _WT_Q)  # as stored, so the returned Pending G.Wt matches the DB

    # The weight limit was enforced before anything was written (check_weight_available).
    return await _finish(session, purchase, line, created, already, already_g, new_g,
                         [], actor_user_id, record)


async def _tag_piece_line(
    session: AsyncSession, req: TagRequest, purchase: Purchase, line: PurchaseItem,
    cat, sub, name: str, count: int, actor_user_id: int, branch_id: int,
) -> list[Product]:
    """One asset per physical piece of a Piece line. No weight, purity or gram-based
    figure: each piece carries the line's Piece Rate as its rate and value, so the
    pieces of a fully tagged line add up to the line's piece value (Qty x Piece Rate)."""
    rate = money(line.piece_rate)
    created: list[Product] = []
    for i in range(count):
        p = Product(
            branch_id=branch_id, created_by=actor_user_id, updated_by=actor_user_id,
            tag_number=f"__pending__{line.id}_{i}_{dt.datetime.now().timestamp()}",
            receipt_number=purchase.receipt_no, purchase_item_id=line.id,
            transaction_type=PIECE, inward_date=dt.date.today(), name=name,
            product_type_id=purchase.product_type_id, category_id=line.category_id,
            subcategory_id=line.subcategory_id, purity_id=None,
            section_id=line.section_id,
            floor_id=line.section.floor_id if line.section else None,
            inward_type_id=req.inward_type_id,
            dealer_id=purchase.dealer_id, purchase_order_number=purchase.invoice_no,
            pcs=1, pcs_rate=rate,
            gross_wt=_ZERO, less_wt=_ZERO, net_wt=_ZERO, pure_wt=_ZERO, avail_wt=_ZERO,
            mc=_ZERO, mc_type="/pcs", net_mc=_ZERO,
            wastage=_ZERO, wastage_type="/pcs",
            hm_charge=_ZERO, hm_tax_pct=_ZERO, hm_with_tax=_ZERO,
            huid="", rfid_tag_number="",
            is_stone_product=req.is_stone_product,
            stone_wt=_q(req.stone_wt, _WT_Q), stone_cost=money(req.stone_cost),
            product_video=req.product_video or "", status="in_stock",
            total_amount=rate,
            specifications=[], additional_charges=[],
        )
        session.add(p)
        await session.flush()  # assigns p.id
        p.tag_number = build_tag_number(cat, sub, None, p.id, purity_code=PIECE_TAG_CODE)
        created.append(p)
    return created


async def _finish(
    session: AsyncSession, purchase: Purchase, line: PurchaseItem, created: list[Product],
    already: int, already_g: Decimal, new_g: Decimal, warnings: list[str], actor_user_id: int,
    record: TagRequestRecord,
) -> TagResult:
    updated_line = _line_status(line, already + len(created), already_g + new_g)
    updated_line.product_type_id = purchase.product_type_id
    result = TagResult(
        created=[TaggedItemOut.model_validate(p) for p in created],
        line=updated_line,
        warnings=warnings,
    )
    record.response = result.model_dump(mode="json")
    await record_audit(
        session, actor_user_id=actor_user_id, action="tag",
        entity_type="purchase_item", entity_id=line.id,
        after={
            "receipt_no": purchase.receipt_no, "tagged": len(created),
            "transaction_type": line.transaction_type,
            "tags": [p.tag_number for p in created],
            "idempotency_key": record.idempotency_key,
        },
    )
    await session.commit()
    return result
