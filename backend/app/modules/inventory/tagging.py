"""Receipt-based inventory tagging.

Turns purchased quantities into individual tagged inventory items. Each physical
piece becomes one ``Product`` (pcs = 1) with a unique, auto-generated Tag Number,
linked to its purchase line (``purchase_item_id``) and Receipt No. Tagged Qty can
never exceed Purchased Qty, and the tagged gross weight of a weight-based line can
never exceed its purchased Gross Wt (GM-012: zero tolerance). Both are hard blocks,
checked under the purchase lock before anything is written (quantity first).

How a line is tagged follows the line's own, persisted Transaction Type:

* ``gm`` (and legacy lines): one entry per piece with its weight details; purity
  comes from the line and the Purity master. The piece's Purchase MC and wastage are taken
  from the line (``inventory/charges.py``, owner 2026-12-12); its Sale MC, Sale MC Type,
  Sale Wastage and type are entered. H/M is no longer entered (0).
* ``piece``: only a quantity. Each piece becomes one asset with no weight or purity,
  carrying the line's Piece Rate (its Purchase Piece Price) and Transaction Type, and the
  Sale Piece Price entered (required, > 0). No gram-based valuation or weight check applies.

Selling price and cost (Sales Stage 2, owner 2026-12-11): a weight piece stores the Sale
Rate entered per piece (``sale_price``; 0 = priced at sale) and its Total Amount is that
Sale Rate; its ``pcs_rate`` stays 0. Every new piece gets its Purchase Value
(``inventory/costing.py``).

Tagging never changes the purchase or its value.

Idempotency: every tagging request carries a client-generated key (``Idempotency-Key``
header). The key is recorded in ``inventory_tag_requests`` in the same transaction as
the pieces, so a retry of a request that was already committed (e.g. its response was
lost) gets the original result back and creates nothing. The same key with a
different request is refused. Concurrent requests with one key are serialised by the
purchase lock, and the unique index on the key is the final guard.
"""
import hashlib
import json
import re
from decimal import Decimal

from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.audit.service import record_audit
from app.common.list_query import ilike
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import Ref, validate_references
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.inventory import charges, costing, numbering
from app.modules.inventory.models import Product, TagRequestRecord
from app.modules.inventory.schemas import (
    LabelRef,
    NameRef,
    ReceiptLine,
    ReceiptStatus,
    ReceiptSuggestion,
    TaggedItemOut,
    TagOrderOut,
    TagRequest,
    TagRequestStatus,
    TagResult,
)
from app.modules.itc import cost as gst_cost
from app.modules.lookups.models import LookupCategory, LookupItem
from app.modules.metal_rates.models import Purity
from app.modules.orders import reservations
from app.modules.product_categories.models import ProductCategory
from app.modules.product_sections.models import ProductSection
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType
from app.modules.dealers.models import Dealer
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem
from app.modules.purchases.pricing import PIECE
from app.modules.purchase_returns.models import UNTAGGED, PurchaseReturn, PurchaseReturnItem
from app.modules.transfers import balances
from app.modules.transfers.models import StockTransfer, StockTransferLine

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
    already-used total (live assets, voided ones excluded, plus weight returned to the dealer
    untagged) and the purchased weight.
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
    # Goods of a purchase that were sent to a branch are tagged there.
    if p is not None and not await balances.holding(session, [p.id], await branches.own(session)):
        p = await branches.known(session, p)
    if p is None:
        raise NotFoundError(f"No purchase found for Purchase ID '{receipt_no}'")
    if p.status != STATUS_POSTED:
        state = "cancelled" if p.status == "cancelled" else "not posted yet"
        raise ValidationError(f"Purchase '{receipt_no}' is {state}; only posted purchases can be tagged.")
    return p


def _line_status(it: PurchaseItem, use: balances.LineUse) -> ReceiptLine:
    """``use``: the part of the line that is, or was, at this branch."""
    gross = use.gross if balances.weighted(it) else Decimal(it.gross_wt or 0)
    return ReceiptLine(
        purchase_item_id=it.id,
        line_no=it.line_no,
        transaction_type=it.transaction_type,
        category=_nref(it.category),
        subcategory=_nref(it.subcategory),
        section=_nref(it.section),
        purity=Decimal(it.purity or 0),
        total_qty=use.pcs,
        total_g_wt=_q(gross, _WT_Q),
        elsewhere_qty=int(it.pcs or 0) - use.pcs,
        wst=_q(it.tot_wst, _WT_Q),
        mc=money(it.mc_amt),
        stone_cost=money(it.stone_cost),
        tagged_qty=use.tagged_qty,
        tagged_g_wt=_q(use.tagged_g, _WT_Q),
        pending_qty=max(use.pending_qty, 0),
        pending_g_wt=_q(gross - use.tagged_g - use.returned_g, _WT_Q),
        returned_qty=use.returned_qty,
        returned_g_wt=_q(use.returned_g, _WT_Q),
        category_id=it.category_id,
        subcategory_id=it.subcategory_id,
        section_id=it.section_id,
        mc_value=money(it.mc_value),
        mc_units=it.mc_units,
        wastage=Decimal(it.wastage or 0),
        wst_type=it.wst_type,
        piece_rate=money(it.piece_rate),
        piece_rate_units=it.piece_rate_units,
        rate_per_gram=money(it.rate_per_gram),
        sub_total=money(it.sub_total),
    )


SUGGEST_MIN_CHARS = 5
SUGGEST_LIMIT = 10


async def receipt_suggestions(session: AsyncSession, q: str, limit: int = SUGGEST_LIMIT, *, least: int = SUGGEST_MIN_CHARS
                              ) -> list[ReceiptSuggestion]:
    """Purchases the Add Product type-ahead offers for ``q`` (Phase 3, item 8).

    Only purchases that can be tagged: posted (not drafts, not cancelled), not deleted, with
    at least one piece still to tag. ``q`` matches the current or the earlier Purchase ID
    anywhere, ignoring case. Pending pieces are counted per line exactly as the tagging
    screen counts them (pieces - live tagged pieces, never below 0), in one aggregate query.
    Eligibility is checked again when tagging (``tag_items``). ``least``: a new Stock Transfer offers the
    latest purchases before anything is typed."""
    q = q.strip()
    if len(q) < least:
        return []
    # What this branch bought and received, less what it sent, tagged and returned (transfers/balances.py), in one query.
    here = await branches.seen(session)
    T, L = StockTransfer, StockTransferLine
    tagged = (
        select(Product.purchase_item_id.label("item_id"), func.count().label("n"))
        .where(Product.purchase_item_id.is_not(None), Product.is_deleted.is_(False), Product.tagged_branch_id.in_(here))
        .group_by(Product.purchase_item_id)
        .subquery()
    )
    # Purchase Return (2026-12-16): quantities returned untagged are no longer pending.
    returned = (
        select(PurchaseReturnItem.purchase_item_id.label("item_id"), func.sum(PurchaseReturnItem.qty).label("n"))
        .join(PurchaseReturn, PurchaseReturnItem.return_id == PurchaseReturn.id)
        .where(PurchaseReturnItem.kind == UNTAGGED, PurchaseReturnItem.is_current.is_(True), PurchaseReturn.branch_id.in_(here))
        .group_by(PurchaseReturnItem.purchase_item_id)
        .subquery()
    )
    moves = (
        select(L.purchase_item_id.label("item_id"),
               func.sum(case((T.to_branch_id.in_(here), L.received_pcs), else_=0)
                        + case((T.from_branch_id.in_(here), L.returned_pcs - L.sent_pcs), else_=0)).label("n"))
        .join(T, L.transfer_id == T.id).where(L.kind == UNTAGGED, balances.SENT_LINE)
        .group_by(L.purchase_item_id)
        .subquery()
    )
    pcs = case((Purchase.branch_id.in_(here), func.coalesce(PurchaseItem.pcs, 0)), else_=0) + func.coalesce(moves.c.n, 0)
    done = func.coalesce(tagged.c.n, 0) + func.coalesce(returned.c.n, 0)
    line_pending = case((pcs > done, pcs - done), else_=0)
    pending = func.sum(line_pending).label("pending")
    stmt = (
        select(Purchase.receipt_no, Purchase.original_receipt_no, Dealer.name,
               Purchase.transaction_date, pending)
        .join(PurchaseItem, (PurchaseItem.purchase_id == Purchase.id) & PurchaseItem.is_deleted.is_(False))
        .outerjoin(tagged, tagged.c.item_id == PurchaseItem.id)
        .outerjoin(returned, returned.c.item_id == PurchaseItem.id)
        .outerjoin(moves, moves.c.item_id == PurchaseItem.id)
        .outerjoin(Dealer, Dealer.id == Purchase.dealer_id)
        .where(
            Purchase.is_deleted.is_(False),
            Purchase.status == STATUS_POSTED,
            Purchase.receipt_no.is_not(None),
            or_(ilike(Purchase.receipt_no, q), ilike(Purchase.original_receipt_no, q)),
        )
        .group_by(Purchase.id, Purchase.receipt_no, Purchase.original_receipt_no, Dealer.name,
                  Purchase.transaction_date)
        .having(func.sum(line_pending) > 0)
        .order_by(Purchase.transaction_date.desc(), Purchase.id.desc())
        .limit(min(max(limit, 1), SUGGEST_LIMIT))
    )
    return [
        ReceiptSuggestion(receipt_no=r[0], original_receipt_no=r[1], dealer_name=r[2] or "",
                          transaction_date=r[3], pending_qty=int(r[4] or 0))
        for r in (await session.execute(stmt)).all()
    ]


async def receipt_status(session: AsyncSession, receipt_no: str) -> ReceiptStatus:
    purchase = await _get_purchase(session, receipt_no)
    here = await branches.current_id(session)
    if here != purchase.branch_id and not await balances.holding(session, [purchase.id], [here]):
        here = purchase.branch_id                                # read from a branch that has nothing of it
    used = await balances.line_use(session, purchase.active_items, branch_id=here)
    lines: list[ReceiptLine] = []
    tot_qty = tag_qty = ret_qty = 0
    tot_g = tag_g = ret_g = _ZERO
    for it in purchase.active_items:
        line = _line_status(it, used[it.id])
        line.product_type_id = purchase.product_type_id
        lines.append(line)
        tot_qty += line.total_qty
        tag_qty += line.tagged_qty
        ret_qty += line.returned_qty
        tot_g += line.total_g_wt
        tag_g += line.tagged_g_wt
        ret_g += line.returned_g_wt
    return ReceiptStatus(
        receipt_no=purchase.receipt_no,
        purchase_id=purchase.id,
        invoice_no=purchase.invoice_no or "",
        dealer=_nref(purchase.dealer),
        transaction_date=purchase.transaction_date,
        product_type=LabelRef(id=purchase.product_type.id, label=purchase.product_type.label)
        if purchase.product_type else None,
        product_type_id=purchase.product_type_id,
        total_qty=tot_qty, tagged_qty=tag_qty, pending_qty=max(tot_qty - tag_qty - ret_qty, 0),
        total_g_wt=_q(tot_g, _WT_Q), tagged_g_wt=_q(tag_g, _WT_Q),
        pending_g_wt=_q(tot_g - tag_g - ret_g, _WT_Q),
        returned_qty=ret_qty, returned_g_wt=_q(ret_g, _WT_Q),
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
            "Products → Master Data → Purity (or correct the purchase line) before tagging."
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
    data = req.model_dump(mode="json")
    if data.get("order_item_id") is None:
        data.pop("order_item_id", None)      # requests without an order hash as they always did
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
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
            "this purchase line, and that tagging is recorded. Nothing new was tagged. Its recorded "
            "result is returned with this answer.",
            details={
                "tagging_performed": False, "resolution": "recorded_for_this_line",
                "recorded": rec.response,
                "recorded_at": rec.created_at.isoformat() if rec.created_at else None,
            },
        )
    if same_line:
        return IdempotencyConflictError(
            "This request key was already used on this purchase line, but its outcome cannot be "
            "established. Nothing new was tagged.",
            details={"tagging_performed": False, "resolution": "undetermined"},
        )
    return IdempotencyConflictError(
        "This request key belongs to a different tagging operation. Nothing was tagged by this "
        "request, and no tagging was ever recorded under this key for this purchase line.",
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


async def _classification(
    session: AsyncSession, line: PurchaseItem, ids: tuple[int | None, int | None, int | None], where: str,
) -> tuple[ProductCategory, ProductSubcategory, ProductSection]:
    """Category, Subcategory and Section of one piece (Phase 3, item 10).

    Each defaults to the purchase line's; the employee may choose others for a piece. All
    three are required, must exist (not deleted), and the Subcategory must belong to the
    Category (its own, or one tied to no Category: the purchase rule). The purchase line
    itself is never changed. ``where`` names the piece in messages ("Piece 2: ")."""
    cat_id = ids[0] or line.category_id
    sub_id = ids[1] or line.subcategory_id
    sec_id = ids[2] or line.section_id
    for value, label in ((cat_id, "Category"), (sub_id, "Subcategory"), (sec_id, "Section")):
        if not value:
            raise ValidationError(f"{where}{label} is required to tag a piece.")
    cat = await session.get(ProductCategory, cat_id)
    sub = await session.get(ProductSubcategory, sub_id)
    sec = await session.get(ProductSection, sec_id)
    for obj, label in ((cat, "Category"), (sub, "Subcategory"), (sec, "Section")):
        if obj is None or getattr(obj, "is_deleted", False):
            raise ValidationError(f"{where}the selected {label} is not available.")
    if sub.category_id is not None and sub.category_id != cat.id:
        raise ValidationError(f"{where}Subcategory '{sub.name}' does not belong to Category '{cat.name}'.")
    return cat, sub, sec


async def _tag_items(
    session: AsyncSession, req: TagRequest, actor_user_id: int, branch_id: int,
    key: str, req_hash: str, key_checked: dict,
) -> TagResult:
    purchase = await _get_purchase(session, req.receipt_no, lock=True)
    if purchase.branch_id != branch_id and not await balances.holding(session, [purchase.id], [branch_id]):
        name = await branches.elsewhere(session, purchase.branch_id)
        raise ConflictError(f"Purchase {purchase.receipt_no} belongs to {name}. Choose {name} at the top of the page to tag it. "
                            "Nothing was tagged.")
    # Re-check under the purchase lock: a request with this key may have committed
    # while we waited for the lock.
    done = await _replay(session, key, req_hash, actor_user_id, req)
    if done is not None:
        raise _Replayed(done)
    key_checked["under_lock"] = True
    line = next((it for it in purchase.active_items if it.id == req.purchase_item_id), None)
    if line is None:
        raise ValidationError("That purchase line does not belong to this purchase.")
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
        if req.sale_price is None or money(req.sale_price) <= 0:
            raise ValidationError(
                "Enter the Sale Piece Price of these pieces (greater than 0).",
                details={"field_errors": {"sale_price": "Sale Piece Price is required and must be greater than 0."}},
            )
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
    # Purchase Return (2026-12-16): units returned untagged are used up too (counted once). Checked twice: what this branch
    # holds, and the whole line in all branches.
    here = (await balances.line_use(session, [line], branch_id=branch_id))[line.id]
    whole = (await balances.line_use(session, [line]))[line.id]
    pending = min(here.pending_qty, whole.pending_qty)
    already_g = Decimal(line.gross_wt or 0) - min(here.pending_g, whole.pending_g)
    if count > pending:
        raise ConflictError(
            f"Only {pending} piece(s) pending for this line; cannot tag {count}."
        )
    if not by_piece:
        # GM-012: then the gross weight, on the same recount under the same lock.
        check_weight_available(line, already_g, req.items)

    # For a Product Order: lock it (purchase -> order) and check it still needs these pieces.
    order = order_item = None
    if req.order_item_id is not None:
        order = await reservations.locked(session, await reservations.order_of_item(session, req.order_item_id))
        order_item = await reservations.check_taggable(session, order, req.order_item_id, count)

    # Each piece's own Category / Subcategory / Section, checked before anything is written
    # (Phase 3, item 10). A Piece line has no per-piece rows: one choice for its pieces.
    if by_piece:
        piece_classes = [await _classification(
            session, line, (req.category_id, req.subcategory_id, req.section_id), "")] * count
    else:
        piece_classes = [
            await _classification(session, line, (it.category_id, it.subcategory_id, it.section_id),
                                  f"Piece {i}: " if count > 1 else "")
            for i, it in enumerate(req.items, start=1)
        ]

    # Claim the key inside this transaction, before any piece is created. It is
    # committed together with the pieces, or rolled back with them.
    record = TagRequestRecord(
        idempotency_key=key, actor_user_id=actor_user_id, purchase_item_id=line.id,
        receipt_no=purchase.receipt_no or "", request_hash=req_hash,
    )
    session.add(record)
    await session.flush()

    # The pieces' final Tag Numbers, from the shop-wide counter: locked AFTER the purchase (the
    # lock order everywhere), issued in this transaction, so a rollback gives them back. A
    # replay never gets here (it returns the recorded pieces above), so it issues no number.
    tags = await numbering.allocate(session, count)

    # Product Type, Purity and Transaction Type always come from the purchase line. Category,
    # Subcategory and Section are the piece's own (above, defaulting to the line's). The Tag
    # Number never changes afterwards.
    if by_piece:
        cat, sub, sec = piece_classes[0]
        created = await _tag_piece_line(
            session, req, purchase, line, cat, sub, sec, sub.name or cat.name or "Item", tags,
            actor_user_id, branch_id,
        )
        return await _finish(session, purchase, line, created, [], actor_user_id, record, order, order_item)

    purity_row = await _purity_for_line(session, purchase, line)
    pv = Decimal(purity_row.value)
    ptype = await session.get(ProductType, purchase.product_type_id) if purchase.product_type_id else None

    created: list[Product] = []
    for item, (cat, sub, sec), tag in zip(req.items, piece_classes, tags, strict=True):
        name = sub.name or cat.name or "Item"
        # Weight Details are captured per piece. L.Wt is no longer part of the
        # workflow: net weight == gross weight.
        gross = Decimal(item.gross_wt or 0)
        net = gross
        pure = net * pv / Decimal("100") if pv else _ZERO
        # Purchase MC and wastage come from the purchase line (decision D, 2026-12-12).
        pc = charges.purchase_charges(line, gross)
        # Sale MC and Sale Wastage, each in its own type (decision E). An earlier client
        # sends no Sale MC Type: its Sale MC is in the MC Type it sent.
        sale_mc = money(item.sale_mc)
        sale_mc_type = item.sale_mc_type or item.mc_type
        net_sale_mc = charges.sale_mc_amount(sale_mc, sale_mc_type, net)
        # ERP-DEV-066: what was entered, else the Silver Articles default.
        sale_wst, sale_wst_type = charges.default_sale_wastage(
            ptype.name if ptype else None, pv, pc["wastage"], pc["wastage_type"])
        p = Product(
            branch_id=branch_id, created_by=actor_user_id, updated_by=actor_user_id,
            tag_number=tag,
            receipt_number=purchase.receipt_no, purchase_item_id=line.id,
            transaction_type=line.transaction_type,  # inherited, never re-chosen
            inward_date=business_today(), name=name,
            product_type_id=purchase.product_type_id, category_id=cat.id,
            subcategory_id=sub.id, purity_id=purity_row.id,
            section_id=sec.id,
            floor_id=sec.floor_id,  # floor of that section
            inward_type_id=req.inward_type_id,
            dealer_id=purchase.dealer_id, purchase_order_number=purchase.invoice_no,
            # INV-015: the line's Rate/Grm (per gram of pure weight), inherited at tagging.
            purchase_rate=money(line.rate_per_gram),
            # Sale Rate (Stage 2): the entered per-piece value; ``piece_rate`` is the name
            # earlier clients used for it. pcs_rate is the purchase-side Piece Rate: 0 here.
            pcs=1, pcs_rate=_ZERO, sale_price=_sale_rate(item),
            gross_wt=_q(gross, _WT_Q), less_wt=_ZERO,
            net_wt=_q(net, _WT_Q), pure_wt=_q(pure, _WT_Q), avail_wt=_q(net, _WT_Q),
            mc=pc["mc"], mc_type=pc["mc_type"], net_mc=pc["net_mc"],
            sale_mc=sale_mc, sale_mc_type=sale_mc_type, net_sale_mc=net_sale_mc,
            wastage=pc["wastage"], wastage_type=pc["wastage_type"],
            sale_wastage=charges.w3(sale_wst if item.sale_wastage is None else item.sale_wastage),
            sale_wastage_type=item.sale_wastage_type or sale_wst_type,
            hm_charge=_ZERO, hm_tax_pct=_ZERO, hm_with_tax=_ZERO,
            huid="", rfid_tag_number="", tray_no=item.tray_no if item.tray_no is not None else req.tray_no,
            is_stone_product=req.is_stone_product,
            stone_wt=_q(req.stone_wt, _WT_Q), stone_cost=money(req.stone_cost),
            product_video=req.product_video or "", status="in_stock",
            total_amount=_sale_rate(item),
            specifications=[], additional_charges=[],
        )
        session.add(p)
        await session.flush()  # assigns p.id
        created.append(p)

    # The weight limit was enforced before anything was written (check_weight_available).
    return await _finish(session, purchase, line, created, [], actor_user_id, record, order, order_item)


async def _tag_piece_line(
    session: AsyncSession, req: TagRequest, purchase: Purchase, line: PurchaseItem,
    cat, sub, sec, name: str, tags: list[str], actor_user_id: int, branch_id: int,
) -> list[Product]:
    """One asset per physical piece of a Piece line. No weight, purity or gram-based
    figure: each piece carries the line's Piece Rate as its rate and value, so the
    pieces of a fully tagged line add up to the line's piece value (Qty x Piece Rate)."""
    rate = money(line.piece_rate)
    created: list[Product] = []
    for tag in tags:
        p = Product(
            branch_id=branch_id, created_by=actor_user_id, updated_by=actor_user_id,
            tag_number=tag,
            receipt_number=purchase.receipt_no, purchase_item_id=line.id,
            transaction_type=PIECE, inward_date=business_today(), name=name,
            product_type_id=purchase.product_type_id, category_id=cat.id,
            subcategory_id=sub.id, purity_id=None,
            section_id=sec.id,
            floor_id=sec.floor_id,
            inward_type_id=req.inward_type_id,
            dealer_id=purchase.dealer_id, purchase_order_number=purchase.invoice_no,
            pcs=1, pcs_rate=rate, sale_price=money(req.sale_price),
            gross_wt=_ZERO, less_wt=_ZERO, net_wt=_ZERO, pure_wt=_ZERO, avail_wt=_ZERO,
            mc=_ZERO, mc_type="/pcs", net_mc=_ZERO,
            wastage=_ZERO, wastage_type="/pcs", sale_mc_type="/pcs", sale_wastage=_ZERO, sale_wastage_type="/pcs",
            hm_charge=_ZERO, hm_tax_pct=_ZERO, hm_with_tax=_ZERO,
            huid="", rfid_tag_number="", tray_no=req.tray_no,
            is_stone_product=req.is_stone_product,
            stone_wt=_q(req.stone_wt, _WT_Q), stone_cost=money(req.stone_cost),
            product_video=req.product_video or "", status="in_stock",
            total_amount=rate,
            specifications=[], additional_charges=[],
        )
        session.add(p)
        await session.flush()  # assigns p.id
        created.append(p)
    return created


def _sale_rate(item) -> Decimal:
    value = item.sale_price if item.sale_price is not None else item.piece_rate
    return money(value or 0)


async def _finish(
    session: AsyncSession, purchase: Purchase, line: PurchaseItem, created: list[Product],
    warnings: list[str], actor_user_id: int,
    record: TagRequestRecord, order=None, order_item=None,
) -> TagResult:
    # Purchase Value of the new pieces (earlier pieces come first, so they keep theirs).
    await costing.recalc_line(session, line, actor=actor_user_id, action="purchase_value_recalc",
                              new_ids={p.id for p in created})
    await gst_cost.tagged(session, line.id, [p.id for p in created], actor_user_id)
    updated_line = _line_status(line, (await balances.line_use(session, [line], branch_id=created[0].branch_id))[line.id])
    updated_line.product_type_id = purchase.product_type_id
    result = TagResult(
        created=[TaggedItemOut.model_validate(p) for p in created],
        line=updated_line,
        warnings=warnings,
    )
    if order is not None:
        # Reserved for the order in the same transaction; its cost and payment are the purchase's.
        await reservations.claim(session, order, order_item, created, reservations.SRC_PURCHASE, actor_user_id)
        await reservations.refresh_status(session, order)
        have = (await reservations.reserved_counts(session, order.id)).get(order_item.id, 0)
        result.order = TagOrderOut(order_id=order.id, order_no=order.order_no, order_item_id=order_item.id,
                                   order_status=order.status, reserved_qty=have, qty=order_item.qty)
        await reservations.add_event(session, order, "tagged", actor_user_id, details={
            "item": order_item.label, "tags": [p.tag_number for p in created], "source": reservations.SRC_PURCHASE,
            "receipt_no": purchase.receipt_no, "order_status": order.status})
    record.response = result.model_dump(mode="json")
    await record_audit(
        session, actor_user_id=actor_user_id, action="tag",
        entity_type="purchase_item", entity_id=line.id,
        after={
            "receipt_no": purchase.receipt_no, "tagged": len(created),
            "transaction_type": line.transaction_type,
            "tags": [p.tag_number for p in created],
            "purchase_values": [None if p.purchase_value is None else str(p.purchase_value) for p in created],
            "sale_prices": [None if p.sale_price is None else str(p.sale_price) for p in created],
            "idempotency_key": record.idempotency_key,
        },
    )
    await session.commit()
    return result
