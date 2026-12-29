"""Old Silver Process (ERP-DEV-087, owner-approved 2026-12-17).

Exchange old silver (``old_silver_items``, not the shop's own pieces) on active bills:

* Awaiting Processing: ``status = 'received'`` (no active line).
* Processing Pending: ``status = 'processing'``: in a pending Melting entry or an open Old
  Silver Receipt whose line is not yet fully tagged or closed.
* Processed: ``status = 'processed'``: melting confirmed, or the receipt line fully tagged or
  closed.

A Melting entry adds its confirmed recovered pure weight to the Shop Metal Stock when it is
processed. An Old Silver Receipt retags the items as inventory pieces (no purchase, no dealer)
whose Purchase Value is the exact allocation of each item's exchange value
(``inventory.costing``). Cancelling an entry releases its items for processing again (the
lines stay, inactive): a Melting entry at any time (after Process only when the stock stays
non-negative), an Old Silver Receipt only while none of its lines has a live tagged piece.

Lock order: sale bills (ascending id) -> old silver entry -> branch -> Shop Metal Stock, after
any purchase lock. A bill cancellation locks the bill and refuses items not ``received``.
"""
import datetime as dt
import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.list_query import SortParams, ilike, order_for
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import Ref, validate_references
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.instance import numbers
from app.modules.inventory import charges, costing, numbering
from app.modules.inventory.models import Product
from app.modules.inventory.schemas import TaggedItemOut
from app.modules.inventory.tagging import _classification, validate_idempotency_key
from app.modules.lookups.models import LookupCategory, LookupItem
from app.modules.metal_rates.models import Purity
from app.modules.metal_stock import service as metal_stock
from app.modules.old_silver.models import (
    CANCELLED,
    COMPLETED,
    MELTING,
    OPEN,
    PENDING,
    PROCESSED,
    RECEIPT,
    OldSilverBatch as B,
    OldSilverBatchLine as L,
    OldSilverTagRequest,
)
from app.modules.old_silver.schemas import (
    BatchCancel,
    BatchCreate,
    BatchDetail,
    BatchOut,
    ExchangeItemOut,
    ExchangeList,
    ExchangeTotals,
    LineClose,
    LineOut,
    MeltingProcess,
    OldSilverTagRequest as TagReq,
    OldSilverTagResult,
    PieceOut,
)
from app.modules.product_types.models import ProductType
from app.modules.sales.models import (
    ACTIVE as SALE_ACTIVE,
    OS_IN_TRANSIT,
    OS_LOST,
    OS_PROCESSED,
    OS_PROCESSING,
    OS_RECEIVED,
    OldSilverItem,
    Sale,
)

ENTITY = "old_silver_batch"
NUMBERS = {MELTING: numbers.MELTING, RECEIPT: numbers.OLD_SILVER}
LIVE_STATUSES = (OS_RECEIVED, OS_PROCESSING, OS_PROCESSED)
SAID = {OS_PROCESSING: "is already being processed", OS_IN_TRANSIT: "is on the way to another branch",
        OS_LOST: "was lost on the way to another branch"}
PROCESS_STATUS = {OS_RECEIVED: "awaiting", OS_PROCESSING: "pending", OS_PROCESSED: "processed"}
STATUS_OF = {v: k for k, v in PROCESS_STATUS.items()}
_WT = Decimal("0.001")
_ZERO = Decimal("0")


def w3(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT, rounding=ROUND_HALF_UP)


def _g(v) -> str:
    return f"{w3(v):,.3f} g"


class IdempotencyConflictError(ConflictError):
    code = "idempotency_conflict"


def _hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ exchange items
def _item_filters(date_from, date_to, search, here):
    where = [here, OldSilverItem.own_product.is_(False), OldSilverItem.status.in_(LIVE_STATUSES),
             Sale.is_deleted.is_(False), Sale.status == SALE_ACTIVE]
    if date_from:
        where.append(Sale.bill_date >= date_from)
    if date_to:
        where.append(Sale.bill_date <= date_to)
    if search and search.strip():
        q = search.strip()
        where.append(or_(ilike(Sale.bill_no, q), ilike(Sale.party_name, q), ilike(OldSilverItem.category_name, q),
                         ilike(OldSilverItem.subcategory_name, q)))
    return where


async def exchange_items(session: AsyncSession, *, status: str | None, date_from: dt.date | None,
                         date_to: dt.date | None, search: str | None, page: int, page_size: int,
                         sort: SortParams | None = None, cost: bool = False) -> ExchangeList:
    where = _item_filters(date_from, date_to, search, await branches.shown(session, OldSilverItem.branch_id))
    totals: dict[str, ExchangeTotals] = {k: ExchangeTotals() for k in PROCESS_STATUS.values()}
    for st, n, g, p, v in (await session.execute(
            select(OldSilverItem.status, func.count(OldSilverItem.id),
                   func.coalesce(func.sum(OldSilverItem.gross_wt), 0), func.coalesce(func.sum(OldSilverItem.pure_wt), 0),
                   func.coalesce(func.sum(OldSilverItem.value), 0))
            .join(Sale, OldSilverItem.sale_id == Sale.id).where(*where).group_by(OldSilverItem.status))).all():
        totals[PROCESS_STATUS[st]] = ExchangeTotals(count=n, gross_wt=w3(g), pure_wt=w3(p), value=money(v))
    if status:
        where.append(OldSilverItem.status == STATUS_OF[status])
    total = (await session.execute(select(func.count(OldSilverItem.id)).join(Sale, OldSilverItem.sale_id == Sale.id)
                                   .where(*where))).scalar()
    rows = (await session.execute(
        select(OldSilverItem, Sale.bill_no, Sale.bill_date, Sale.party_name, B.id, B.batch_no, B.kind)
        .join(Sale, OldSilverItem.sale_id == Sale.id)
        .outerjoin(L, and_(L.old_silver_item_id == OldSilverItem.id, L.is_active.is_(True)))
        .outerjoin(B, L.batch_id == B.id)
        .where(*where).order_by(*order_for(sort, {
            "bill_date": Sale.bill_date, "bill_no": Sale.bill_no, "party_name": Sale.party_name,
            "category": OldSilverItem.category_name, "gross_wt": OldSilverItem.gross_wt,
            "purity_pct": OldSilverItem.purity_pct, "pure_wt": OldSilverItem.pure_wt,
            "value": OldSilverItem.value if cost else None, "status": OldSilverItem.status, "process": B.batch_no,
        }, [Sale.bill_date, Sale.id, OldSilverItem.line_no], [OldSilverItem.id]))
        .offset((page - 1) * page_size).limit(page_size))).all()
    items = [ExchangeItemOut(
        id=x.id, sale_id=x.sale_id, bill_no=bill_no, bill_date=bill_date, party_name=party, line_no=x.line_no,
        category_name=x.category_name, subcategory_name=x.subcategory_name, gross_wt=w3(x.gross_wt),
        net_wt=w3(x.net_wt), purity_pct=x.purity_pct, pure_wt=w3(x.pure_wt), value=money(x.value),
        process_status=PROCESS_STATUS[x.status], batch_id=bid, batch_no=bno or "", batch_kind=bkind or "")
        for x, bill_no, bill_date, party, bid, bno, bkind in rows]
    return ExchangeList(items=items, total=int(total or 0), page=page, page_size=page_size, totals=totals)


# ------------------------------------------------------------------ create
async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> int | None:
    b = (await session.execute(select(B).where(B.idempotency_key == key)
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if b is None:
        return None
    if b.created_by != actor or b.request_hash != req_hash:
        raise IdempotencyConflictError("This request key was already used for a different entry. Nothing was saved "
                                       "by this request.", details={"saved": False})
    return b.id


class _Replayed(Exception):
    def __init__(self, batch_id: int):
        self.batch_id = batch_id


async def create_batch(session: AsyncSession, kind: str, body: BatchCreate, actor: int, branch_id: int, *,
                       idempotency_key: str | None) -> tuple[int, bool]:
    """A Melting entry or an Old Silver Receipt of ``body.item_ids``, once per key."""
    key = validate_idempotency_key(idempotency_key)
    req_hash = _hash({"kind": kind, **body.model_dump(mode="json")})
    done = await _replay(session, key, req_hash, actor)
    if done is not None:
        return done, True
    try:
        return await _create(session, kind, body, actor, branch_id, key, req_hash), False
    except _Replayed as r:
        await session.rollback()
        return r.batch_id, True
    except IntegrityError:
        await session.rollback()
        done = await _replay(session, key, req_hash, actor)
        if done is not None:
            return done, True
        raise ConflictError("One of the selected exchange items was just taken into another process. Reload the "
                            "list and try again. Nothing was saved.")
    except AppError:
        await session.rollback()
        raise


async def _create(session: AsyncSession, kind: str, body: BatchCreate, actor: int, branch_id: int, key: str,
                  req_hash: str) -> int:
    sale_ids = sorted(set((await session.execute(
        select(OldSilverItem.sale_id).where(OldSilverItem.id.in_(body.item_ids)))).scalars()))
    for sid in sale_ids:
        await lock_row(session, Sale, sid)
    await lock_row(session, Branch, branch_id, "code")
    done = await _replay(session, key, req_hash, actor)          # re-checked under the locks
    if done is not None:
        raise _Replayed(done)
    rows = {x.id: (x, s) for x, s in (await session.execute(
        select(OldSilverItem, Sale).join(Sale, OldSilverItem.sale_id == Sale.id)
        .where(OldSilverItem.id.in_(body.item_ids)).execution_options(populate_existing=True))).all()}
    errors: list[str] = []
    for i in body.item_ids:
        if i not in rows or await branches.known(session, rows[i][0]) is None:
            errors.append(f"Exchange item #{i} was not found.")
            continue
        x, s = rows[i]
        ref = f"{s.bill_no} line {x.line_no}"
        if x.branch_id != branch_id:
            errors.append(f"{ref} is at {await branches.elsewhere(session, x.branch_id)}; it is processed there.")
        elif x.own_product:
            errors.append(f"{ref} is the shop's own piece taken back into stock; it is not old silver to process.")
        elif s.is_deleted or s.status != SALE_ACTIVE or x.status == "cancelled":
            errors.append(f"{ref}: its bill is cancelled.")
        elif x.status != OS_RECEIVED:
            errors.append(f"{ref} {SAID.get(x.status, 'is already processed')}.")
    if errors:
        raise ValidationError("Cannot process these items: " + " ".join(errors), details={"items": errors})
    day = body.batch_date or business_today()
    chosen = [rows[i] for i in body.item_ids]
    chosen.sort(key=lambda r: (r[1].bill_date, r[1].id, r[0].line_no))
    batch = B(batch_no=await numbers.issue(session, NUMBERS[kind], day, branch_id), kind=kind, batch_date=day, branch_id=branch_id,
              status=PENDING if kind == MELTING else OPEN, remark=body.remark.strip(), item_count=len(chosen),
              gross_wt=w3(sum((Decimal(x.gross_wt) for x, _ in chosen), _ZERO)),
              net_wt=w3(sum((Decimal(x.net_wt) for x, _ in chosen), _ZERO)),
              pure_wt=w3(sum((Decimal(x.pure_wt) for x, _ in chosen), _ZERO)),
              value=money(sum((Decimal(x.value) for x, _ in chosen), _ZERO)),
              idempotency_key=key, request_hash=req_hash, created_by=actor, updated_by=actor)
    session.add(batch)
    await session.flush()
    for n, (x, s) in enumerate(chosen, start=1):
        session.add(L(batch_id=batch.id, line_no=n, old_silver_item_id=x.id, sale_id=s.id, is_active=True,
                      bill_no=s.bill_no, bill_date=s.bill_date, category_id=x.category_id,
                      category_name=x.category_name, subcategory_id=x.subcategory_id,
                      subcategory_name=x.subcategory_name, gross_wt=w3(x.gross_wt), net_wt=w3(x.net_wt),
                      purity_pct=x.purity_pct, pure_wt=w3(x.pure_wt), value=money(x.value), closed=False))
        x.status = OS_PROCESSING
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="create", entity_type=ENTITY, entity_id=batch.id,
                       after={"batch_no": batch.batch_no, "kind": kind, "date": day.isoformat(),
                              "items": [x.id for x, _ in chosen], "gross_wt": f"{batch.gross_wt:.3f}",
                              "pure_wt": f"{batch.pure_wt:.3f}", "value": f"{batch.value:.2f}"})
    await session.commit()
    return batch.id


# ------------------------------------------------------------------ melting
async def _locked(session: AsyncSession, batch_id: int) -> B:
    await lock_row(session, B, batch_id)
    b = (await session.execute(select(B).where(B.id == batch_id)
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if b is None:
        raise NotFoundError("Old silver entry not found")
    return b


async def _items(session: AsyncSession, b: B, active_only: bool = True) -> dict[int, OldSilverItem]:
    ids = [ln.old_silver_item_id for ln in b.lines if ln.is_active or not active_only]
    return {x.id: x for x in (await session.execute(
        select(OldSilverItem).where(OldSilverItem.id.in_(ids)).execution_options(populate_existing=True))).scalars()}


def recovered(gross: Decimal, body: MeltingProcess) -> tuple[Decimal, Decimal]:
    """(recovered pure, Melting %). The pure weight, when entered, is authoritative and the %
    is recalculated from it; otherwise pure = Gross x % / 100. Both 3 dp half-up."""
    gross = w3(gross)
    if body.recovered_pure_wt is not None:
        pure = w3(body.recovered_pure_wt)
        pct = (pure * 100 / gross).quantize(_WT, rounding=ROUND_HALF_UP)
    else:
        pct = Decimal(body.melting_pct).quantize(_WT, rounding=ROUND_HALF_UP)
        pure = w3(gross * pct / 100)
    if pure <= 0:
        raise ValidationError("The recovered Pure Weight must be greater than 0.")
    if pure > gross:
        raise ValidationError(f"The recovered Pure Weight {_g(pure)} cannot be more than the Gross Wt {_g(gross)}.",
                              details={"field_errors": {"recovered_pure_wt": "More than the Gross Wt."}})
    return pure, pct


async def process_melting(session: AsyncSession, batch_id: int, body: MeltingProcess, actor: int) -> int:
    b = await _locked(session, batch_id)
    if b.kind != MELTING:
        raise ValidationError(f"{b.batch_no} is an Old Silver Receipt, not a Melting entry.")
    if b.status != PENDING:
        raise ConflictError(f"Melting {b.batch_no} is {b.status}; only a pending entry can be processed.")
    pure, pct = recovered(b.gross_wt, body)
    b.recovered_pure_wt, b.melting_pct, b.loss_wt = pure, pct, w3(b.gross_wt) - pure
    b.status = PROCESSED
    b.processed_at = dt.datetime.now(dt.timezone.utc)
    b.processed_by = actor
    b.updated_by = actor
    for x in (await _items(session, b)).values():
        x.status = OS_PROCESSED
    moved = await metal_stock.melting_in(session, b, actor=actor, day=business_today())
    await record_audit(session, actor_user_id=actor, action="process", entity_type=ENTITY, entity_id=b.id,
                       before={"status": PENDING},
                       after={"batch_no": b.batch_no, "status": PROCESSED, "gross_wt": f"{b.gross_wt:.3f}",
                              "recovered_pure_wt": f"{pure:.3f}", "melting_pct": f"{pct:.3f}",
                              "loss_wt": f"{b.loss_wt:.3f}", "metal_movements": moved})
    await session.commit()
    return b.id


# ------------------------------------------------------------------ cancel
async def _live_pieces(session: AsyncSession, line_ids: list[int]) -> dict[int, list[Product]]:
    out: dict[int, list[Product]] = {i: [] for i in line_ids}
    if not line_ids:
        return out
    for p in (await session.execute(
            select(Product).where(Product.old_silver_line_id.in_(line_ids), Product.is_deleted.is_(False))
            .order_by(Product.id).execution_options(populate_existing=True))).unique().scalars():
        out[p.old_silver_line_id].append(p)
    return out


def _receipt_blocker(b: B, pieces: dict[int, list[Product]]) -> str:
    n = sum(len(v) for v in pieces.values())
    if n:
        return (f"Old Silver Receipt {b.batch_no} has {n} tagged piece(s). A receipt can be cancelled only while "
                "none of its items has been tagged (void the pieces first if they were tagged by mistake).")
    return ""


async def cancel_batch(session: AsyncSession, batch_id: int, body: BatchCancel, actor: int) -> int:
    b = await _locked(session, batch_id)
    if b.status == CANCELLED:
        raise ConflictError(f"{b.batch_no} is already cancelled.")
    moved: list[int] = []
    if b.kind == RECEIPT:
        blocker = _receipt_blocker(b, await _live_pieces(session, [ln.id for ln in b.lines if ln.is_active]))
        if blocker:
            raise ConflictError(blocker)
    elif b.status == PROCESSED:
        moved = await metal_stock.melting_reverse(session, b, actor=actor, reason=body.reason)
    before = b.status
    b.status = CANCELLED
    b.cancel_reason = body.reason
    b.cancelled_at = dt.datetime.now(dt.timezone.utc)
    b.cancelled_by = actor
    b.updated_by = actor
    items = await _items(session, b)
    for ln in b.lines:
        ln.is_active = False
    for x in items.values():
        x.status = OS_RECEIVED              # released: Awaiting Processing again
    await record_audit(session, actor_user_id=actor, action="cancel", entity_type=ENTITY, entity_id=b.id,
                       before={"status": before},
                       after={"batch_no": b.batch_no, "status": CANCELLED, "reason": body.reason,
                              "released_items": sorted(items), "metal_movements": moved})
    await session.commit()
    return b.id


# ------------------------------------------------------------------ receipt progress
def _line_done(ln: L, pieces: list[Product]) -> bool:
    return ln.closed or sum((w3(p.gross_wt) for p in pieces), _ZERO) >= w3(ln.gross_wt)


async def refresh_progress(session: AsyncSession, b: B) -> None:
    """Item and receipt status from the lines (after tagging, closing, voiding or a weight edit):
    a line fully tagged or closed makes its item Processed; every line done completes the receipt."""
    if b.kind != RECEIPT or b.status == CANCELLED:
        return
    active = [ln for ln in b.lines if ln.is_active]
    pieces = await _live_pieces(session, [ln.id for ln in active])
    items = await _items(session, b)
    done_all = True
    for ln in active:
        done = _line_done(ln, pieces[ln.id])
        done_all = done_all and done
        x = items.get(ln.old_silver_item_id)
        if x is not None:
            x.status = OS_PROCESSED if done else OS_PROCESSING
    b.status = COMPLETED if done_all else OPEN


async def batch_of_product(session: AsyncSession, product_id: int) -> int | None:
    """The receipt a retagged piece came from (read before any lock; set once at tagging)."""
    return (await session.execute(select(L.batch_id).join(Product, Product.old_silver_line_id == L.id)
                                  .where(Product.id == product_id))).scalar_one_or_none()


async def after_piece_change(session: AsyncSession, product: Product, *, actor: int, context: dict) -> None:
    """A retagged piece was voided or its weight edited (receipt already locked): its line's
    values and the receipt's progress follow."""
    ln = await session.get(L, product.old_silver_line_id)
    if ln is None:
        return
    await costing.recalc_old_silver_line(session, ln, actor=actor, action="purchase_value_recalc", context=context)
    b = (await session.execute(select(B).where(B.id == ln.batch_id)
                               .execution_options(populate_existing=True))).scalar_one()
    await refresh_progress(session, b)


# ------------------------------------------------------------------ receipt tagging
async def tag_line(session: AsyncSession, batch_id: int, line_id: int, req: TagReq, actor: int, branch_id: int, *,
                   idempotency_key: str | None, can_cost: bool) -> tuple[OldSilverTagResult, bool]:
    key = validate_idempotency_key(idempotency_key)
    req_hash = _hash({"batch": batch_id, "line": line_id, **req.model_dump(mode="json")})
    done = await _tag_replay(session, key, req_hash, actor, can_cost)
    if done is not None:
        return done, True
    try:
        return await _tag(session, batch_id, line_id, req, actor, branch_id, key, req_hash, can_cost), False
    except _TagReplayed as r:
        await session.rollback()
        return r.result, True
    except IntegrityError:
        await session.rollback()
        done = await _tag_replay(session, key, req_hash, actor, can_cost)
        if done is not None:
            return done, True
        raise
    except AppError:
        await session.rollback()
        raise


class _TagReplayed(Exception):
    def __init__(self, result: OldSilverTagResult):
        self.result = result


async def _tag_replay(session: AsyncSession, key: str, req_hash: str, actor: int,
                      can_cost: bool) -> OldSilverTagResult | None:
    rec = (await session.execute(select(OldSilverTagRequest).where(OldSilverTagRequest.idempotency_key == key)
                                 .execution_options(populate_existing=True))).scalar_one_or_none()
    if rec is None:
        return None
    if rec.actor_user_id != actor or rec.request_hash != req_hash or not isinstance(rec.response, dict):
        raise IdempotencyConflictError("This request key belongs to a different tagging operation. Nothing was "
                                       "tagged by this request.", details={"tagging_performed": False})
    result = OldSilverTagResult.model_validate(rec.response)
    if not can_cost:
        result.line.value = None
        for p in result.line.pieces:
            p.purchase_value = None
    return result


async def _purity(session: AsyncSession, product_type_id: int, pct: Decimal, where: str) -> Purity:
    target = Decimal(pct).quantize(_WT)
    rows = (await session.execute(select(Purity).where(Purity.product_type_id == product_type_id,
                                                       Purity.is_deleted.is_(False)))).scalars().all()
    match = next((r for r in rows if Decimal(r.value).quantize(_WT) == target), None)
    if match is None:
        raise ValidationError(f"{where}purity {target.normalize():f}% is not in the Purity master for this product type, "
                              "so the piece can't be tagged. Add it under Products → Master Data → Purity.")
    return match


async def _tag(session: AsyncSession, batch_id: int, line_id: int, req: TagReq, actor: int, branch_id: int,
               key: str, req_hash: str, can_cost: bool) -> OldSilverTagResult:
    b = await _locked(session, batch_id)
    done = await _tag_replay(session, key, req_hash, actor, can_cost)     # re-checked under the lock
    if done is not None:
        raise _TagReplayed(done)
    if b.kind != RECEIPT:
        raise ValidationError(f"{b.batch_no} is a Melting entry; only an Old Silver Receipt is tagged.")
    if b.status == CANCELLED:
        raise ConflictError(f"Old Silver Receipt {b.batch_no} is cancelled.")
    ln = next((x for x in b.lines if x.id == line_id), None)
    if ln is None or not ln.is_active:
        raise ValidationError("That line does not belong to this Old Silver Receipt.")
    if ln.closed:
        raise ConflictError(f"Line {ln.line_no} of {b.batch_no} is closed; nothing more can be tagged on it.")
    await validate_references(session, [
        Ref("inward_type_id", "Inward Type", LookupItem, req.inward_type_id, LookupCategory.INWARD_TYPE)])
    item = await session.get(OldSilverItem, ln.old_silver_item_id)
    pieces = (await _live_pieces(session, [ln.id]))[ln.id]
    used = sum((w3(p.gross_wt) for p in pieces), _ZERO)
    attempted = sum((w3(i.gross_wt) for i in req.items), _ZERO)
    available = w3(ln.gross_wt) - used
    if attempted > available:
        raise ConflictError(f"Cannot tag {attempted:.3f} g. Only {max(available, _ZERO):.3f} g of line {ln.line_no} "
                            "is left to tag.", details={"attempted_g": f"{attempted:.3f}",
                                                        "available_g": f"{max(available, _ZERO):.3f}"})
    count = len(req.items)
    defaults = type("Line", (), {"category_id": ln.category_id, "subcategory_id": ln.subcategory_id,
                                 "section_id": None})()
    classes = [await _classification(session, defaults, (it.category_id, it.subcategory_id, it.section_id),
                                     f"Piece {i}: " if count > 1 else "")
               for i, it in enumerate(req.items, start=1)]
    resolved = []
    for i, (cat, sub, sec) in enumerate(classes, start=1):
        where = f"Piece {i}: " if count > 1 else ""
        if not cat.product_type_id:
            raise ValidationError(f"{where}Category '{cat.name}' has no Product Type, so the piece's purity cannot be "
                                  "taken from the Purity master.")
        resolved.append((cat, sub, sec, await _purity(session, cat.product_type_id, ln.purity_pct, where)))
    record = OldSilverTagRequest(idempotency_key=key, actor_user_id=actor, line_id=ln.id, request_hash=req_hash)
    session.add(record)
    await session.flush()

    # The shop-wide Tag Number counter, locked AFTER the receipt; a rollback gives the numbers back.
    tags = await numbering.allocate(session, count)
    created: list[Product] = []
    today = business_today()
    for item_in, (cat, sub, sec, purity_row), tag in zip(req.items, resolved, tags):
        ptype = await session.get(ProductType, cat.product_type_id)
        pv = Decimal(purity_row.value)
        gross = w3(item_in.gross_wt)
        pure = w3(gross * pv / Decimal(100))
        sale_mc = money(item_in.sale_mc)
        sale_mc_type = item_in.sale_mc_type or item_in.mc_type
        sale_wst, sale_wst_type = charges.default_sale_wastage(ptype.name if ptype else None, pv, _ZERO, "%")
        sale_value = money(item_in.sale_price if item_in.sale_price is not None else item_in.piece_rate)
        p = Product(
            branch_id=branch_id, created_by=actor, updated_by=actor,
            tag_number=tag,
            receipt_number=b.batch_no, purchase_item_id=None, old_silver_line_id=ln.id, transaction_type="gm",
            inward_date=today, name=sub.name or cat.name or "Item", product_type_id=cat.product_type_id,
            category_id=cat.id, subcategory_id=sub.id, purity_id=purity_row.id, section_id=sec.id,
            floor_id=sec.floor_id, inward_type_id=req.inward_type_id, dealer_id=None, purchase_order_number="",
            # The exchange rate per gram the old silver was taken at (no dealer, no purchase).
            purchase_rate=money(item.rate_per_g if item else 0),
            pcs=1, pcs_rate=_ZERO, sale_price=sale_value,
            gross_wt=gross, less_wt=_ZERO, net_wt=gross, pure_wt=pure, avail_wt=gross,
            mc=_ZERO, mc_type="/gm", net_mc=_ZERO,
            sale_mc=sale_mc, sale_mc_type=sale_mc_type,
            net_sale_mc=charges.sale_mc_amount(sale_mc, sale_mc_type, gross),
            wastage=_ZERO, wastage_type="%",
            sale_wastage=charges.w3(sale_wst if item_in.sale_wastage is None else item_in.sale_wastage),
            sale_wastage_type=item_in.sale_wastage_type or sale_wst_type,
            hm_charge=_ZERO, hm_tax_pct=_ZERO, hm_with_tax=_ZERO, huid="", rfid_tag_number="",
            is_stone_product=False, stone_wt=_ZERO, stone_cost=_ZERO, product_video="", status="in_stock",
            total_amount=sale_value, specifications=[], additional_charges=[],
        )
        session.add(p)
        await session.flush()
        created.append(p)
    if ln.purity_id is None:
        ln.purity_id = resolved[0][3].id
    await costing.recalc_old_silver_line(session, ln, actor=actor, action="purchase_value_recalc",
                                         new_ids={p.id for p in created})
    await refresh_progress(session, b)
    await session.flush()
    full = (await _lines_out(session, b, can_cost=True))
    result = OldSilverTagResult(created=[TaggedItemOut.model_validate(p) for p in created],
                                line=next(x for x in full if x.id == ln.id), batch_status=b.status)
    record.response = result.model_dump(mode="json")
    await record_audit(session, actor_user_id=actor, action="tag", entity_type=ENTITY, entity_id=b.id,
                       after={"batch_no": b.batch_no, "line_id": ln.id, "tags": [p.tag_number for p in created],
                              "purchase_values": [None if p.purchase_value is None else str(p.purchase_value)
                                                  for p in created],
                              "idempotency_key": key, "status": b.status})
    await session.commit()
    if not can_cost:
        result.line.value = None
        for p in result.line.pieces:
            p.purchase_value = None
    return result


async def close_line(session: AsyncSession, batch_id: int, line_id: int, body: LineClose, actor: int) -> int:
    """Close a receipt line with weight left untagged (e.g. polishing loss): its exchange value is
    then shared exactly by the pieces tagged (``costing.old_silver_values``)."""
    b = await _locked(session, batch_id)
    if b.kind != RECEIPT or b.status == CANCELLED:
        raise ConflictError(f"{b.batch_no} is not an open Old Silver Receipt.")
    ln = next((x for x in b.lines if x.id == line_id and x.is_active), None)
    if ln is None:
        raise ValidationError("That line does not belong to this Old Silver Receipt.")
    if ln.closed:
        raise ConflictError(f"Line {ln.line_no} is already closed.")
    pieces = (await _live_pieces(session, [ln.id]))[ln.id]
    if not pieces:
        raise ValidationError(f"Line {ln.line_no} has no tagged piece. Tag at least one piece before closing it, or "
                              "cancel the receipt to process the item another way.")
    tagged = sum((w3(p.gross_wt) for p in pieces), _ZERO)
    ln.closed = True
    ln.closed_at = dt.datetime.now(dt.timezone.utc)
    ln.closed_by = actor
    changed = await costing.recalc_old_silver_line(session, ln, actor=actor, action="purchase_value_recalc",
                                                   context={"after_close_of": f"{b.batch_no} line {ln.line_no}"})
    await refresh_progress(session, b)
    await record_audit(session, actor_user_id=actor, action="close_line", entity_type=ENTITY, entity_id=b.id,
                       after={"batch_no": b.batch_no, "line_id": ln.id, "gross_wt": f"{w3(ln.gross_wt):.3f}",
                              "tagged_wt": f"{tagged:.3f}", "untagged_wt": f"{w3(ln.gross_wt) - tagged:.3f}",
                              "reason": body.reason, "pieces_revalued": changed, "status": b.status})
    await session.commit()
    return b.id


# ------------------------------------------------------------------ reading
async def _lines_out(session: AsyncSession, b: B, *, can_cost: bool) -> list[LineOut]:
    pieces = await _live_pieces(session, [ln.id for ln in b.lines]) if b.kind == RECEIPT else {}
    out = []
    for ln in b.lines:
        ps = pieces.get(ln.id, [])
        tagged = sum((w3(p.gross_wt) for p in ps), _ZERO)
        out.append(LineOut(
            id=ln.id, line_no=ln.line_no, old_silver_item_id=ln.old_silver_item_id, sale_id=ln.sale_id,
            bill_no=ln.bill_no, bill_date=ln.bill_date, category_id=ln.category_id, category_name=ln.category_name,
            subcategory_id=ln.subcategory_id, subcategory_name=ln.subcategory_name, gross_wt=w3(ln.gross_wt),
            net_wt=w3(ln.net_wt), purity_pct=ln.purity_pct, pure_wt=w3(ln.pure_wt),
            value=money(ln.value) if can_cost else None, is_active=ln.is_active, closed=ln.closed,
            tagged_count=len(ps), tagged_wt=tagged,
            pending_wt=_ZERO if ln.closed else max(w3(ln.gross_wt) - tagged, _ZERO),
            done=b.kind == RECEIPT and _line_done(ln, ps),
            pieces=[PieceOut(id=p.id, tag_number=p.tag_number, gross_wt=w3(p.gross_wt), pure_wt=w3(p.pure_wt),
                             status=p.status, purchase_value=p.purchase_value if can_cost else None) for p in ps]))
    return out


async def _out(session: AsyncSession, b: B, *, can_cost: bool, tagged: int | None = None) -> dict:
    if tagged is None:
        tagged = sum(len(v) for v in (await _live_pieces(session, [ln.id for ln in b.lines])).values()) \
            if b.kind == RECEIPT else 0
    blocker = ""
    if b.status == CANCELLED:
        blocker = "Already cancelled."
    elif b.kind == RECEIPT and tagged:
        blocker = f"{tagged} piece(s) tagged."
    return dict(id=b.id, batch_no=b.batch_no, kind=b.kind, batch_date=b.batch_date, status=b.status, remark=b.remark,
                item_count=b.item_count, gross_wt=w3(b.gross_wt), net_wt=w3(b.net_wt), pure_wt=w3(b.pure_wt),
                value=money(b.value) if can_cost else None, recovered_pure_wt=b.recovered_pure_wt,
                melting_pct=b.melting_pct, loss_wt=b.loss_wt, processed_at=b.processed_at,
                cancel_reason=b.cancel_reason, cancelled_at=b.cancelled_at, created_at=b.created_at,
                tagged_count=tagged, can_cancel=not blocker, cancel_blocker=blocker)


async def detail(session: AsyncSession, batch_id: int, *, can_cost: bool) -> BatchDetail:
    b = (await session.execute(select(B).where(B.id == batch_id)
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if b is None:
        raise NotFoundError("Old silver entry not found")
    lines = await _lines_out(session, b, can_cost=can_cost)
    return BatchDetail(**await _out(session, b, can_cost=can_cost, tagged=sum(x.tagged_count for x in lines)),
                       lines=lines)


async def list_batches(session: AsyncSession, *, kind: str | None, status: str | None, date_from: dt.date | None,
                       date_to: dt.date | None, search: str | None, page: int, page_size: int,
                       can_cost: bool, sort: SortParams | None = None) -> tuple[list[BatchOut], int]:
    where = [await branches.shown(session, B.branch_id)]
    if kind:
        where.append(B.kind == kind)
    if status:
        where.append(B.status == status)
    if date_from:
        where.append(B.batch_date >= date_from)
    if date_to:
        where.append(B.batch_date <= date_to)
    if search and search.strip():
        where.append(ilike(B.batch_no, search.strip()))
    total = (await session.execute(select(func.count(B.id)).where(*where))).scalar()
    tagged = (select(func.count(Product.id)).join(L, Product.old_silver_line_id == L.id)
              .where(L.batch_id == B.id, Product.is_deleted.is_(False)).correlate(B).scalar_subquery())
    order = order_for(sort, {
        "batch_date": B.batch_date, "batch_no": B.batch_no, "item_count": B.item_count, "gross_wt": B.gross_wt,
        "pure_wt": B.pure_wt, "recovered_pure_wt": B.recovered_pure_wt, "melting_pct": B.melting_pct,
        "loss_wt": B.loss_wt, "tagged_count": tagged, "status": B.status}, [B.batch_date.desc(), B.id.desc()], [B.id])
    rows = list((await session.execute(select(B).where(*where).order_by(*order)
                                       .offset((page - 1) * page_size).limit(page_size))).scalars())
    counts = dict((await session.execute(
        select(L.batch_id, func.count(Product.id)).join(Product, Product.old_silver_line_id == L.id)
        .where(L.batch_id.in_([b.id for b in rows]), Product.is_deleted.is_(False))
        .group_by(L.batch_id))).all()) if rows else {}
    return [BatchOut(**await _out(session, b, can_cost=can_cost, tagged=counts.get(b.id, 0))) for b in rows], \
        int(total or 0)


async def process_summary(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> dict[str, tuple]:
    """Awaiting / pending / processed exchange items of bills in the period: (count, gross, pure, value). By the branch of the
    bill, like the exchange figures of the dashboard; where the silver is now is on the Old Silver Process screen."""
    out = {k: (0, _ZERO, _ZERO, _ZERO) for k in PROCESS_STATUS.values()}
    for st, n, g, p, v in (await session.execute(
            select(OldSilverItem.status, func.count(OldSilverItem.id), func.coalesce(func.sum(OldSilverItem.gross_wt), 0),
                   func.coalesce(func.sum(OldSilverItem.pure_wt), 0), func.coalesce(func.sum(OldSilverItem.value), 0))
            .join(Sale, OldSilverItem.sale_id == Sale.id)
            .where(*_item_filters(date_from, date_to, None, await branches.shown(session, Sale.branch_id)))
            .group_by(OldSilverItem.status))).all():
        out[PROCESS_STATUS[st]] = (int(n), w3(g), w3(p), money(v))
    return out


