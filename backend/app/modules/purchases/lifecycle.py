"""Purchase lifecycle: DRAFT -> POSTED (locked), and controlled amendment.

Principles enforced here:

* Purchase lines are **never deleted and recreated**. Every save reconciles the
  submitted lines against the stored ones by id: matching lines are updated in
  place, new lines are appended, and lines left out are *soft*-deleted. Line ids
  therefore stay stable, so tagged inventory (``products.purchase_item_id``)
  always points at the same line.
* A POSTED purchase is locked. Only ``purchase:amend`` holders may change it, and
  only within the field rules below. Every change is recorded field-by-field in
  ``purchase_change_logs`` with old/new values, who, when and why.
* Invariants always hold per line: Purchased Qty >= Tagged Qty, and
  Pending = Purchased - Tagged.

Field rules for a POSTED purchase (see ``docs/ARCHITECTURE.md`` §11.13):

* ``HEADER_LOCKED`` / ``LINE_IDENTITY`` (once tagged) — never editable.
* Everything else is editable by an authorised user with a reason; quantity,
  weight, date and location changes are validated against existing inventory
  and the purchase totals are recomputed.
"""
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import Ref, validate_references
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.dealers.models import Dealer
from app.modules.hsn_codes.models import HsnCode
from app.modules.inventory.models import Product
from app.modules.inventory.tagging import tagged_totals
from app.modules.product_categories.models import ProductCategory
from app.modules.product_sections.models import ProductSection
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType
from app.modules.purchases import gst_snapshot, pricing
from app.modules.purchases.receipts import fy_code
from app.modules.purchases.models import (
    STATUS_CANCELLED,
    STATUS_DRAFT,
    STATUS_POSTED,
    Purchase,
    PurchaseChangeLog,
    PurchaseItem,
    PurchasePayment,
)
from app.modules.taxes.models import Tax

_ZERO = Decimal("0")

# ---------------------------------------------------------------- transitions
# DRAFT -> POSTED -> CANCELLED. CANCELLED is terminal. Every operation that changes a
# purchase states the statuses it may START from (an allow-list: a status not listed
# — including any added later — is refused). Callers check right after taking the
# purchase's row lock and before touching anything, so a refusal changes nothing.
ALLOWED_FROM: dict[str, frozenset[str]] = {
    "edit": frozenset({STATUS_DRAFT}),     # free draft edit (PUT /purchases/{id})
    "post": frozenset({STATUS_DRAFT}),     # issue the Receipt No and lock
    "delete": frozenset({STATUS_DRAFT}),   # soft delete; posted purchases are cancelled
    "amend": frozenset({STATUS_POSTED}),   # controlled, audited change
    "cancel": frozenset({STATUS_POSTED}),  # reversal of tagged stock
    "image": frozenset({STATUS_DRAFT, STATUS_POSTED}),
}


def ensure_can(purchase: Purchase, action: str) -> None:
    """Raise ConflictError (409) unless ``action`` is allowed from the purchase's status."""
    if purchase.status in ALLOWED_FROM[action]:
        return
    raise ConflictError(_refusal(purchase, action))


def _refusal(purchase: Purchase, action: str) -> str:
    ref = purchase.receipt_no or f"#{purchase.id}"
    if purchase.status == STATUS_CANCELLED:
        if action == "cancel":
            return f"Purchase {ref} is already cancelled."
        return (f"Purchase {ref} is cancelled. A cancelled purchase is final: it cannot be "
                "edited, posted again, amended or deleted.")
    if purchase.status == STATUS_POSTED:
        return {
            "edit": f"Purchase {ref} is posted and locked. Only an authorised user can amend it.",
            "post": f"Purchase is already posted as {ref}.",
            "delete": (f"Purchase {ref} is posted and cannot be deleted. Use Cancel Purchase — it "
                       "keeps the record and reverses any tagged inventory."),
        }[action]
    if purchase.status == STATUS_DRAFT:
        return {
            "amend": "This purchase is still a draft — edit it directly.",
            "cancel": "A draft is not cancelled — delete it instead.",
        }[action]
    return f"Purchase {ref} is in an unknown state '{purchase.status}' and cannot be changed."


# ---------------------------------------------------------------- field rules
HEADER_FIELDS = [
    "invoice_no", "supplier_invoice_date", "dealer_id", "product_type_id", "received_type", "txn_type",
    "txn_adjust_type", "business_model", "cr_days", "credit_date", "transaction_date",
    "bill_value_by", "hallmark_charge", "hm_tax_pct", "current_rate", "tax_basis", "tax_type",
    "tax_detail_id", "tax_detail_sgst_id", "reverse_charge", "round_off", "tcs_collected", "payment_mode", "remark",
    "tds_applicable_amt", "tds_slab_pct",
]
# Root classification: drives HSN, purity masters, categories and tag numbering
# of everything received. A wrong type means a wrong document -> delete (only
# possible while nothing is tagged) and re-enter.
HEADER_LOCKED = {"product_type_id"}

LINE_FIELDS = [
    "hsn_id", "category_id", "subcategory_id", "section_id", "transaction_type", "pcs", "gross_wt",
    "net_wt", "purity", "misc_cost", "stone_cost", "calc_type", "wastage", "wst_type",
    "touch_pct", "mc_value", "mc_units", "piece_rate", "piece_rate_units",
    "rate_per_gram", "tax_id", "remark",
]
# Once a piece is tagged from a line these define what the tagged pieces ARE
# (tag-number prefix, piece vs weight asset) and cannot change. Purity is not here since
# owner decision 2026-12-12: on a tagged line it is a *purity correction* (see
# ``_correct_purity``): the purchase keeps calculating from the billed purity
# (``billed_purity``), the pieces still in stock take the new purity, sold pieces, the
# purchase totals and the dealer balance are untouched, and Tag Numbers never change.
LINE_IDENTITY = {"category_id", "subcategory_id", "transaction_type"}

# Derived purchase totals reported in the change log when an amendment moves them.
_DERIVED_TOTALS = [
    "total_pcs", "gross_wt", "net_wt", "pure_wt", "bill_value", "gross_value", "charges_wt",
    "settle_pure_wt", "total_cost_value", "tax_amount", "total_with_tax", "tds_amount", "pay_amount",
]

_LABEL = {
    "dealer_id": "Dealer", "product_type_id": "Product Type", "hsn_id": "HSN",
    "category_id": "Category", "subcategory_id": "Subcategory", "section_id": "Section",
    "tax_id": "Tax", "tax_detail_id": "Tax Details", "tax_detail_sgst_id": "Tax Details (SGST)",
    "tax_basis": "Tax Basis", "tax_type": "Tax Type", "pcs": "Qty (Pcs)",
    "gross_wt": "Gross Wt", "net_wt": "Net Wt", "purity": "Purity",
    "billed_purity": "Billed Purity (used for the purchase figures)",
    "transaction_type": "Transaction Type",
}
_FK_MODELS = {
    "dealer_id": (Dealer, "name"), "product_type_id": (ProductType, "name"),
    "hsn_id": (HsnCode, "hsn_code"), "category_id": (ProductCategory, "name"),
    "subcategory_id": (ProductSubcategory, "name"), "section_id": (ProductSection, "name"),
    "tax_id": (Tax, "label"), "tax_detail_id": (Tax, "label"), "tax_detail_sgst_id": (Tax, "label"),
}


def label(field: str) -> str:
    """A column name made readable ("tds_slab_pct" -> "Tds Slab Pct"); a field already
    written as a label (e.g. "Payment (UPI)") is kept as it is."""
    if field in _LABEL or " " not in field:
        return _LABEL.get(field, field.replace("_", " ").title())
    return field


def _norm(v) -> str:
    """Canonical string for comparison/logging (10.000 == 10, None == '')."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, Decimal):
        n = v.normalize()
        return format(n, "f") if n != 0 else "0"
    if isinstance(v, (int, float)):
        return _norm(Decimal(str(v)))
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return str(v)


@dataclass
class Change:
    field: str
    old: object
    new: object
    change_type: str = "update"
    item: PurchaseItem | None = None


# ---------------------------------------------------------------- loading
async def load(session: AsyncSession, purchase_id: int, *, for_update: bool = False) -> Purchase:
    """Load a purchase with its lines. ``for_update`` first takes the purchase's
    write lock (shared with tagging) so every check that follows is race-free."""
    if for_update:
        await lock_row(session, Purchase, purchase_id)
    stmt = (
        select(Purchase)
        .options(selectinload(Purchase.items))
        .where(Purchase.id == purchase_id, Purchase.is_deleted.is_(False))
        .execution_options(populate_existing=True)
    )
    p = (await session.execute(stmt)).scalar_one_or_none()
    if p is None:
        raise NotFoundError("Purchase not found")
    return p


async def tagged_for(session: AsyncSession, purchase: Purchase) -> dict[int, tuple[int, Decimal]]:
    return await tagged_totals(session, [it.id for it in purchase.items])


# ---------------------------------------------------------------- reconcile
def _effective_net(src) -> Decimal:
    # A blank Net Wt means "same as Gross" (mirrors service._compute_item).
    return Decimal(src.net_wt or 0) or Decimal(src.gross_wt or 0)


def reconcile(
    purchase: Purchase,
    data,
    tagged: dict[int, tuple[int, Decimal]],
    *,
    locked: bool,
) -> list[Change]:
    """Apply ``data`` to ``purchase`` in place and return the changes.

    Raises before touching anything the caller would commit if a rule is broken
    (the caller rolls back on error, so partial application is never persisted).
    """
    changes: list[Change] = []

    # ---- header
    for f in HEADER_FIELDS:
        old, new = getattr(purchase, f), getattr(data, f)
        if _norm(old) == _norm(new):
            continue
        if locked and f in HEADER_LOCKED:
            raise ConflictError(
                f"{label(f)} cannot be changed after posting. If it is wrong, delete the "
                "purchase (only possible while nothing is tagged) and enter it again."
            )
        if locked and f == "transaction_date":
            if new is None:
                raise ValidationError("Transaction Date is required on a posted purchase.")
            if old is not None and fy_code(new) != fy_code(old):
                raise ConflictError(
                    f"Transaction Date must stay in financial year {fy_code(old)} — "
                    f"Purchase ID {purchase.receipt_no} was issued in that year."
                )
        changes.append(Change(f, old, new))
        setattr(purchase, f, new)

    # ---- lines (never delete & recreate)
    current = {it.id: it for it in purchase.active_items}
    seen: set[int] = set()
    next_line = max((it.line_no for it in purchase.items), default=0)

    for src in data.items:
        if src.id is None:
            next_line += 1
            item = PurchaseItem(line_no=next_line, **{f: getattr(src, f) for f in LINE_FIELDS})
            # A new line always has a pricing method; it is never legacy.
            item.transaction_type = src.transaction_type or pricing.GM
            if not Decimal(src.net_wt or 0):
                item.net_wt = src.gross_wt
            purchase.items.append(item)
            changes.append(Change("line", "", f"Line {next_line} added", "add_line", item))
            continue

        item = current.get(src.id)
        if item is None:
            raise ValidationError(f"Line id {src.id} does not belong to this purchase.")
        if src.id in seen:
            raise ValidationError(f"Line id {src.id} appears twice.")
        seen.add(src.id)
        t_qty, t_g = tagged.get(item.id, (0, _ZERO))

        for f in LINE_FIELDS:
            old = getattr(item, f)
            new = _effective_net(src) if f == "net_wt" else getattr(src, f)
            if f == "transaction_type" and new is None:
                new = old  # not sent: the line keeps its method (legacy stays legacy)
            if _norm(old) == _norm(new):
                continue
            if t_qty > 0 and f in LINE_IDENTITY:
                raise ConflictError(
                    f"Line {item.line_no}: {label(f)} cannot change — {t_qty} piece(s) are "
                    "already tagged from this line (their Tag Numbers and purity depend on it)."
                )
            if f == "pcs" and int(new) < t_qty:
                raise ConflictError(
                    f"Line {item.line_no}: Purchased Qty {new} would be less than the "
                    f"{t_qty} piece(s) already tagged. Purchased Qty must be >= Tagged Qty."
                )
            if f == "gross_wt" and t_qty > 0 and Decimal(new) < t_g:
                raise ConflictError(
                    f"Line {item.line_no}: Gross Wt {new} would be less than the "
                    f"{t_g}g already tagged from this line."
                )
            if f == "purity":
                changes.extend(_purity_change(item, old, new, tagged=t_qty > 0))
                continue
            changes.append(Change(f, old, new, item=item))
            setattr(item, f, new)

    for item_id, item in current.items():
        if item_id in seen:
            continue
        t_qty, _ = tagged.get(item_id, (0, _ZERO))
        if t_qty > 0:
            raise ConflictError(
                f"Line {item.line_no} cannot be removed — {t_qty} piece(s) are already "
                "tagged from it. Only untagged lines can be removed."
            )
        item.is_deleted = True
        item.deleted_at = dt.datetime.now(dt.timezone.utc)
        changes.append(Change("line", f"Line {item.line_no}", "removed", "remove_line", item))

    if locked and not purchase.active_items:
        raise ValidationError("A posted purchase must keep at least one line.")
    return changes


def _purity_change(item: PurchaseItem, old, new, *, tagged: bool) -> list[Change]:
    """Owner 2026-12-12. Untagged line: an ordinary change (the purchase is recalculated
    from the new purity; any earlier billed purity is dropped). Tagged line: a purity
    correction: the first one keeps the old purity as ``billed_purity``, so the purchase
    figures (Pure Wt, settlement, dealer balance) never move; correcting back to the
    billed purity clears it."""
    out = [Change("purity", old, new, item=item)]
    billed_before = item.billed_purity
    if tagged:
        billed = old if billed_before is None else billed_before
        billed_after = None if _norm(billed) == _norm(new) else billed
    else:
        billed_after = None
    if _norm(billed_before) != _norm(billed_after):
        out.append(Change("billed_purity", billed_before, billed_after, item=item))
    item.purity = new
    item.billed_purity = billed_after
    return out


async def validate_purity_corrections(session: AsyncSession, purchase: Purchase, changes: list[Change],
                                      tagged: dict[int, tuple[int, Decimal]]) -> None:
    """A corrected purity on a tagged line must be in the Purity master of the purchase's
    Product Type: the pieces in stock take that Purity row (as in tagging)."""
    from app.modules.inventory.tagging import _purity_for_line
    for c in changes:
        if c.field == "purity" and c.item is not None and c.item.id is not None \
                and tagged.get(c.item.id, (0, _ZERO))[0] > 0:
            try:
                await _purity_for_line(session, purchase, c.item)
            except ValidationError:
                raise ValidationError(
                    f"Line {c.item.line_no}: purity {_norm(Decimal(c.new))}% is not in the Purity master for this "
                    "product type, so the pieces in stock cannot take it. Add it under Products → Meta Data → "
                    "Purity, then amend again.") from None


async def propagate_to_inventory(
    session: AsyncSession, purchase: Purchase, changes: list[Change], *, actor: int | None = None,
) -> int:
    """Carry approved purchase-derived changes to tagged pieces through the same
    purchase_item_id link. Only pieces still holding the OLD purchase value are
    updated, so item-specific data (e.g. a later section transfer) is never
    overwritten. Returns the number of product rows touched."""
    item_ids = [it.id for it in purchase.items if it.id is not None]
    if not item_ids:
        return 0
    touched = 0

    async def _apply(where, values):
        nonlocal touched
        res = await session.execute(
            update(Product)
            .where(Product.purchase_item_id.in_(item_ids), Product.is_deleted.is_(False), *where)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        touched += res.rowcount or 0

    for c in changes:
        if c.change_type != "update":
            continue
        if c.item is None and c.field == "dealer_id":
            await _apply([Product.dealer_id.is_(None) if c.old is None else Product.dealer_id == c.old],
                         {"dealer_id": c.new})
        elif c.item is None and c.field == "invoice_no":
            await _apply([Product.purchase_order_number == (c.old or "")],
                         {"purchase_order_number": c.new or ""})
        elif (c.item is not None and c.field == "piece_rate"
              and c.item.transaction_type == pricing.PIECE):
            touched += await _rerate_pieces(session, purchase, c, actor)
        elif (c.item is not None and c.field == "rate_per_gram"
              and c.item.transaction_type != pricing.PIECE):
            touched += await _rerate_weight_assets(session, purchase, c, actor)
        elif (c.item is not None and c.field == "purity"
              and c.item.transaction_type != pricing.PIECE):
            touched += await _correct_purity(session, purchase, c, actor)
        elif c.item is not None and c.field == "section_id":
            new_section = await session.get(ProductSection, c.new) if c.new else None
            res = await session.execute(
                update(Product)
                .where(
                    Product.purchase_item_id == c.item.id,
                    Product.is_deleted.is_(False),
                    Product.section_id.is_(None) if c.old is None else Product.section_id == c.old,
                )
                .values(section_id=c.new, floor_id=new_section.floor_id if new_section else None)
                .execution_options(synchronize_session=False)
            )
            touched += res.rowcount or 0
    # Sales Stage 2: the Purchase Value of every in-stock piece follows its line's amended
    # Sub Total / Gross Wt / Pcs. Sold or reversed pieces keep theirs; the Sale Rate / Sale
    # Piece Price is never touched. Only pieces whose value changes are written (and audited).
    from app.modules.inventory import costing

    for item in purchase.items:
        if item.id is None or getattr(item, "is_deleted", False):
            continue
        touched += await costing.recalc_line(
            session, item, actor=actor, action="purchase_value_amend",
            context={"receipt_no": purchase.receipt_no, "line_no": item.line_no})
    return touched


async def _correct_purity(session: AsyncSession, purchase: Purchase, c: Change, actor: int | None) -> int:
    """Owner 2026-12-12: the pieces of the line still in stock (``RERATE_STATUSES``) take
    the line's new purity: its Purity row and Pure Wt = Net Wt x purity / 100 (3 dp, as in
    tagging). Sold, voided or reversed pieces keep theirs; the Tag Number never changes.
    One audit entry per piece (its Change History)."""
    from app.modules.inventory.tagging import _WT_Q, _purity_for_line, _q
    if c.item.id is None:
        return 0
    rows = [r for r in (await session.execute(
        select(Product.id, Product.tag_number, Product.status, Product.purity_id, Product.net_wt, Product.pure_wt)
        .where(Product.purchase_item_id == c.item.id, Product.is_deleted.is_(False))
        .order_by(Product.id))).all() if r.status in RERATE_STATUSES]
    if not rows:
        return 0     # nothing in stock (an untagged line is an ordinary purity change)
    row = await _purity_for_line(session, purchase, c.item)
    value = Decimal(row.value)
    touched = 0
    for r in rows:
        pure = _q(Decimal(r.net_wt or 0) * value / Decimal("100"), _WT_Q)
        if r.purity_id == row.id and Decimal(r.pure_wt or 0) == pure:
            continue
        res = await session.execute(
            update(Product).where(Product.id == r.id, Product.status.in_(RERATE_STATUSES))
            .values(purity_id=row.id, pure_wt=pure, updated_by=actor)
            .execution_options(synchronize_session=False))
        if not res.rowcount:
            continue
        touched += 1
        await record_audit(
            session, actor_user_id=actor, action="purchase_purity_amend",
            entity_type="product", entity_id=r.id,
            before={"tag": r.tag_number, "purity_id": r.purity_id, "pure_wt": str(r.pure_wt)},
            after={"purity_id": row.id, "pure_wt": str(pure),
                   "receipt_no": purchase.receipt_no, "line_no": c.item.line_no},
        )
    return touched


# Only pieces still in stock take a corrected Piece Rate. Every other state is a
# finished or historical record (reversed by a cancellation, voided, and any later
# state such as a sale) and keeps the rate and value it had: an allow-list, so a
# status added later is protected by default.
RERATE_STATUSES = frozenset({"in_stock"})


async def _rerate_pieces(session: AsyncSession, purchase: Purchase, c: Change, actor: int | None) -> int:
    """Carry an amended Piece Rate to the eligible pieces of that Piece line.

    Eligible = live, in stock, and still holding the OLD purchase rate (a piece whose
    rate was set otherwise is left alone). Each re-rated piece gets its own audit
    entry (old -> new), so its financial history stays traceable."""
    old_rate = money(c.old)
    new_rate = money(c.new)
    rows = (
        await session.execute(
            select(Product.id, Product.tag_number, Product.status, Product.pcs_rate,
                   Product.total_amount)
            .where(
                Product.purchase_item_id == c.item.id,
                Product.is_deleted.is_(False),
                Product.transaction_type == pricing.PIECE,
            )
            .order_by(Product.id)
        )
    ).all()
    eligible = [r for r in rows if r.status in RERATE_STATUSES
                and money(r.pcs_rate) == old_rate]
    if not eligible:
        return 0
    # Compare-and-set: re-checks status and rate in the UPDATE itself.
    res = await session.execute(
        update(Product)
        .where(
            Product.id.in_([r.id for r in eligible]),
            Product.status.in_(RERATE_STATUSES),
            Product.pcs_rate == old_rate,
        )
        .values(pcs_rate=new_rate, total_amount=new_rate, updated_by=actor)
        .execution_options(synchronize_session=False)
    )
    for r in eligible:
        await record_audit(
            session, actor_user_id=actor, action="purchase_rate_amend",
            entity_type="product", entity_id=r.id,
            before={"tag": r.tag_number, "pcs_rate": str(r.pcs_rate), "total_amount": str(r.total_amount)},
            after={"pcs_rate": str(new_rate), "total_amount": str(new_rate),
                   "receipt_no": purchase.receipt_no, "line_no": c.item.line_no},
        )
    return res.rowcount or 0


async def _rerate_weight_assets(session: AsyncSession, purchase: Purchase, c: Change,
                                actor: int | None) -> int:
    """Carry an amended Rate/Grm to the eligible assets of that gm (or legacy) line.

    The asset's Purchase Rate is the line's Rate/Grm — a rate per gram of pure weight —
    stored at tagging (INV-015). Only that stored rate changes: the asset's Pcs Rate,
    MC, H/M and Total Amount are its own tagging values and are never recalculated.
    Eligible = live, in stock (``RERATE_STATUSES``) and still holding the OLD rate, like
    ``_rerate_pieces``; voided, reversed and any later state keep their historical
    rate. Each re-rated asset gets its own audit entry (old -> new)."""
    old_rate = money(c.old)
    new_rate = money(c.new)
    rows = (
        await session.execute(
            select(Product.id, Product.tag_number, Product.status, Product.purchase_rate)
            .where(
                Product.purchase_item_id == c.item.id,
                Product.is_deleted.is_(False),
                or_(Product.transaction_type.is_(None), Product.transaction_type != pricing.PIECE),
            )
            .order_by(Product.id)
        )
    ).all()
    eligible = [r for r in rows if r.status in RERATE_STATUSES
                and money(r.purchase_rate) == old_rate]
    if not eligible:
        return 0
    # Compare-and-set: re-checks status and rate in the UPDATE itself.
    res = await session.execute(
        update(Product)
        .where(
            Product.id.in_([r.id for r in eligible]),
            Product.status.in_(RERATE_STATUSES),
            Product.purchase_rate == old_rate,
        )
        .values(purchase_rate=new_rate, updated_by=actor)
        .execution_options(synchronize_session=False)
    )
    for r in eligible:
        await record_audit(
            session, actor_user_id=actor, action="purchase_rate_amend",
            entity_type="product", entity_id=r.id,
            before={"tag": r.tag_number, "purchase_rate": str(r.purchase_rate)},
            after={"purchase_rate": str(new_rate), "unit": "per gram (pure)",
                   "receipt_no": purchase.receipt_no, "line_no": c.item.line_no},
        )
    return res.rowcount or 0


# ---------------------------------------------------------------- invoice uniqueness
# PUR-029 (owner-confirmed 2026-12-01): a dealer's invoice number may be held by only one
# purchase of that dealer. Drafts and posted purchases hold it; cancelled purchases and
# deleted drafts release it. Comparison ignores leading/trailing spaces and letter case;
# inner spaces and punctuation are significant. A blank invoice (drafts only) never
# conflicts. A database unique index is deferred to the final clean-database step.
INVOICE_RESERVING_STATUSES = (STATUS_DRAFT, STATUS_POSTED)


class DuplicateInvoiceError(ConflictError):
    code = "duplicate_invoice"


def invoice_key(invoice_no: str | None) -> str:
    """The one normalisation used to compare dealer invoice numbers."""
    return (invoice_no or "").strip().casefold()


def invoice_pair(purchase: Purchase) -> tuple[int | None, str]:
    return purchase.dealer_id, invoice_key(purchase.invoice_no)


async def ensure_invoice_unique(session: AsyncSession, purchase: Purchase) -> None:
    """Refuse the save when another live draft/posted purchase of the same dealer holds
    this invoice number.

    Takes the dealer's write lock first, so concurrent saves of the same dealer are
    serialised and the second one sees the first one's committed purchase (on SQLite
    the database write lock; on PostgreSQL the dealer row lock). The lock writes
    ``updated_at`` to itself, so the dealer row is not modified. Callers that also lock
    the purchase take that lock BEFORE this one (lock order: purchase, then dealer)."""
    key = invoice_key(purchase.invoice_no)
    if not key or not purchase.dealer_id:
        return
    await lock_row(session, Dealer, purchase.dealer_id, "updated_at")
    stmt = select(Purchase.invoice_no).where(
        Purchase.dealer_id == purchase.dealer_id,
        Purchase.is_deleted.is_(False),
        Purchase.status.in_(INVOICE_RESERVING_STATUSES),
    )
    if purchase.id is not None:
        stmt = stmt.where(Purchase.id != purchase.id)
    if any(invoice_key(v) == key for v in (await session.execute(stmt)).scalars()):
        shown = (purchase.invoice_no or "").strip()
        raise DuplicateInvoiceError(
            f"{shown} - Invoice Already Generated. Try Another",
            details={"invoice_no": shown, "dealer_id": purchase.dealer_id},
        )
    from app.modules.gst.metal import invoice_used_by   # no import cycle
    day = purchase.supplier_invoice_date or purchase.transaction_date or business_today()
    if used := await invoice_used_by(session, purchase.dealer_id, purchase.invoice_no, day):
        raise DuplicateInvoiceError(
            f"{(purchase.invoice_no or '').strip()} is already entered as the dealer's invoice for silver on {used}.",
            details={"invoice_no": (purchase.invoice_no or "").strip(), "dealer_id": purchase.dealer_id},
        )


_HEADER_REFS = (("dealer_id", "Dealer", Dealer), ("product_type_id", "Product Type", ProductType),
                ("tax_detail_id", "Tax Details", Tax), ("tax_detail_sgst_id", "Tax Details (SGST)", Tax))
_LINE_REFS = (("hsn_id", "HSN", HsnCode), ("category_id", "Category", ProductCategory),
              ("subcategory_id", "Subcategory", ProductSubcategory), ("section_id", "Section", ProductSection),
              ("tax_id", "Tax", Tax))


async def follow_category_codes(session: AsyncSession, purchase: Purchase, lines) -> None:
    """The HSN code of a line is the code of its category (owner 2026-12-27). ``lines``: sent lines, or the purchase's own when
    it is posted. A posted line keeps the code it has: only another category, or Change code, gives it another one."""
    stored = {it.id: it for it in purchase.items if it.id is not None}
    ids = {x.category_id for x in lines if x.category_id}
    codes = dict((await session.execute(select(ProductCategory.id, ProductCategory.hsn_id).where(
        ProductCategory.id.in_(ids)))).all()) if ids else {}
    for x in lines:
        old = stored.get(x.id) if x.id is not None else None
        if purchase.status == STATUS_POSTED and old is not None and old.hsn_id is not None and old.category_id == x.category_id:
            x.hsn_id = old.hsn_id
        elif code := codes.get(x.category_id):
            x.hsn_id = code


async def validate_master_references(session: AsyncSession, purchase: Purchase, data) -> None:
    """Every NEW or CHANGED master-data reference (dealer, product type, tax details;
    per line HSN, category, subcategory, section, tax) must exist and not be deleted —
    a 422 naming the field instead of a database conflict. References a purchase already
    holds are not re-checked, so history never blocks an unrelated edit."""
    stored = {it.id: it for it in purchase.items if it.id is not None}
    refs: list[Ref] = []
    for f, label, model in _HEADER_REFS:
        new = getattr(data, f)
        if purchase.id is None or getattr(purchase, f) != new:
            refs.append(Ref(f, label, model, new))
    for n, src in enumerate(data.items):
        old = stored.get(src.id) if src.id is not None else None
        for f, label, model in _LINE_REFS:
            new = getattr(src, f)
            if old is None or getattr(old, f) != new:
                refs.append(Ref(f"items.{n}.{f}", f"Row {n + 1}: {label}", model, new))
    await validate_references(session, refs)


async def validate_classification(
    session: AsyncSession, purchase: Purchase, data, tagged: dict[int, tuple[int, Decimal]] | None = None,
) -> None:
    """A line's Subcategory must belong to its Category (master data). Checked only
    for new lines and lines whose category/subcategory changes, so historical
    lines are never blocked from unrelated amendments."""
    stored = {it.id: it for it in purchase.items if it.id is not None}
    for n, src in enumerate(data.items, start=1):
        if not (src.category_id and src.subcategory_id):
            continue
        old = stored.get(src.id) if src.id is not None else None
        if old is not None and (old.category_id, old.subcategory_id) == (src.category_id, src.subcategory_id):
            continue
        if old is not None and (tagged or {}).get(old.id, (0, 0))[0] > 0:
            continue  # tagged line: reconcile() reports the (more relevant) lock instead
        sub = await session.get(ProductSubcategory, src.subcategory_id)
        if sub is not None and sub.category_id is not None and sub.category_id != src.category_id:
            raise ValidationError(
                f"Row {n}: Subcategory '{sub.name}' does not belong to the selected Category."
            )


# ---------------------------------------------------------------- calculation inputs
# Inputs of the historical calculation (the Bill Value / Charges section). Under the
# settlement rules they take no part: they must be 0 (Bill Value By is ignored).
_LEGACY_AMOUNTS = {"hallmark_charge": "Hallmark Charge", "hm_tax_pct": "H/M Tax (%)",
                   "current_rate": "Current Rate"}
# A historical purchase keeps these exactly as recorded (its calculation is preserved).
_LEGACY_FROZEN = ("bill_value_by", "hallmark_charge", "hm_tax_pct", "current_rate", "tax_detail_id")
_SETTLEMENT_TAX = {"tax_basis": "", "tax_type": "", "tax_detail_sgst_id": None}


def prepare_inputs(purchase: Purchase, data) -> None:
    """Check and normalise the calculation inputs of a save, BEFORE ``reconcile``.

    Settlement rules (``purchase.calc_version == 2``): Hallmark Charge, H/M Tax and
    Current Rate are no longer used and must be 0; line-level Tax is no longer used
    (tax is purchase-level, Tax Details). Refused rather than silently dropped.

    Historical purchase (amendment of one saved before the settlement rules): its
    Bill Value / Charges inputs, Tax Details and line taxes stay exactly as recorded, so
    its original calculation is preserved; the settlement-only tax fields stay empty."""
    sent = data.model_fields_set
    problems: list[str] = []
    if purchase.is_settlement:
        for f, name in _LEGACY_AMOUNTS.items():
            if f in sent and Decimal(getattr(data, f) or 0) != 0:
                problems.append(f"{name} is no longer used in purchase calculations (leave it at 0)")
            setattr(data, f, Decimal("0"))
        # Not an amount (nothing can be dropped): cleared on the purchase itself too, so a
        # new purchase never takes the column's historical default.
        data.bill_value_by = ""
        purchase.bill_value_by = ""
        # Round Off is deducted, so it is entered as 0 or more (2026-12-09). A negative value a
        # purchase already holds (sign converted by migration e5c1a7d3f9b2: it increased the
        # total) is kept while unchanged, so no posted figure changes silently.
        held = money(purchase.round_off or 0) if purchase.id is not None else Decimal("0")
        if money(data.round_off) < 0 and money(data.round_off) != held:
            problems.append(f"Round Off cannot be negative ({money(data.round_off)}): it is deducted from "
                            "the monetary settlement, so enter the amount to take off (e.g. 0.43 turns "
                            "15000.43 into 15000.00)")
        for n, src in enumerate(data.items, start=1):
            if src.tax_id is not None:
                problems.append(f"Row {n}: line Tax is no longer used — tax is calculated once for "
                                "the whole purchase in Tax Details")
            # Stone Cost is a historical field: never part of a new purchase's figures.
            if Decimal(src.stone_cost or 0) != 0:
                problems.append(f"Row {n}: Stone Cost is no longer used for new purchases (leave it at 0)")
    else:
        for f in _LEGACY_FROZEN:
            if f in sent and _norm(getattr(data, f)) != _norm(getattr(purchase, f)):
                problems.append(f"{label(f)} of a purchase recorded before the current purchase rules "
                                "cannot be changed")
            setattr(data, f, getattr(purchase, f))
        for f, empty in _SETTLEMENT_TAX.items():
            if f in sent and getattr(data, f) not in ("", None):
                problems.append(f"{label(f)} applies only to purchases recorded under the current rules")
            setattr(data, f, empty)
        stored = {it.id: it for it in purchase.items if it.id is not None}
        for n, src in enumerate(data.items, start=1):
            old = stored.get(src.id) if src.id is not None else None
            keep = old.tax_id if old is not None else None
            if "tax_id" in src.model_fields_set and src.tax_id != keep:
                problems.append(f"Row {n}: line Tax of a purchase recorded before the current purchase "
                                "rules cannot be changed")
            src.tax_id = keep
    if problems:
        raise ValidationError("Invalid purchase: " + "; ".join(problems) + ".")


def _pct(rate) -> str:
    """A tax rate as written in the Tax master (1.50 -> 1.5)."""
    d = Decimal(rate or 0).normalize()
    return f"{d:f}"


async def tax_selection_problems(session: AsyncSession, purchase: Purchase, *, posting: bool,
                                 tax_kept: bool = False) -> list[str]:
    """Purchase-level tax (settlement rules). On every save: the chosen Tax master rows
    must be the components of the chosen Tax Type, every row must be a Purchase tax
    (purpose "Purchase"), and the CGST and SGST rates of CGST + SGST must be equal. When
    posting: a started selection must be complete (basis, type and row(s)). Tax master
    records are only read, never changed. ``tax_kept``: an amendment that keeps the purchase's saved rates, so
    the rows it was posted with may since have been switched off or replaced (GST Phase 1A)."""
    if not purchase.is_settlement:
        return []
    from app.modules.gst.self_invoice import problems as gst_problems   # no import cycle
    problems = await gst_problems(session, purchase, posting=posting)
    problems += [] if tax_kept else await gst_snapshot.row_date_problems(session, purchase)
    rows = {f: (await session.get(Tax, getattr(purchase, f)) if getattr(purchase, f) else None)
            for f in ("tax_detail_id", "tax_detail_sgst_id")}
    if purchase.tax_type:
        main, second = pricing.TAX_COMPONENTS[purchase.tax_type]
        row = rows["tax_detail_id"]
        if row is not None and row.tax_type != main:
            problems.append(f"Tax Details must be a {main} tax for {purchase.tax_type} ('{row.label}' is {row.tax_type or 'not set'})")
        srow = rows["tax_detail_sgst_id"]
        if second is None and srow is not None:
            problems.append(f"An SGST tax applies only to CGST + SGST, not {purchase.tax_type}")
        if second is not None and srow is not None and srow.tax_type != second:
            problems.append(f"Tax Details (SGST) must be an SGST tax ('{srow.label}' is {srow.tax_type or 'not set'})")
        if (not tax_kept and second is not None and row is not None and srow is not None
                and Decimal(row.rate or 0) != Decimal(srow.rate or 0)):
            problems.append(
                f"CGST and SGST rates must be equal: '{row.label}' is {_pct(row.rate)}% and "
                f"'{srow.label}' is {_pct(srow.rate)}%")
    elif rows["tax_detail_id"] is not None or rows["tax_detail_sgst_id"] is not None:
        problems.append("Choose the Tax Type (IGST or CGST + SGST) for the selected Tax Details")
    for f, name in (("tax_detail_id", "Tax Details"), ("tax_detail_sgst_id", "Tax Details (SGST)")):
        row = rows[f]
        if row is not None and (row.purpose or "") != pricing.TAX_PURPOSE:
            problems.append(f"{name} must be a {pricing.TAX_PURPOSE} tax ('{row.label}' is for "
                            f"{row.purpose or 'no purpose'})")
    if posting and pricing.tax_selected(purchase) and not pricing.tax_is_complete(purchase):
        problems.append("Tax Details are incomplete: choose the Tax Basis, the Tax Type and its tax(es), "
                        "or clear them")
    return problems


async def validate_tax_selection(session: AsyncSession, purchase: Purchase, *, tax_kept: bool = False) -> None:
    problems = await tax_selection_problems(session, purchase, posting=False, tax_kept=tax_kept)
    if problems:
        raise ValidationError("Invalid Tax Details: " + "; ".join(problems) + ".")


def settlement_problems(purchase: Purchase) -> list[str]:
    """Rules of the Txn Adjust Type for posting (settlement rules; figures recomputed)."""
    adj = purchase.txn_adjust_type or ""
    if not adj:
        return ["Txn Adjust Type is required to post"]
    if pricing.settles(adj) is None:
        return [f"Txn Adjust Type '{adj}' is no longer available; choose another type"]
    problems: list[str] = []
    lines = purchase.active_items
    non_metal = [(name, money(getattr(purchase, f))) for f, name in (
        ("mc_amt", "MC Value"), ("tot_piece_rate", "Piece Value"), ("misc_cost", "Misc Cost"),
        ("stone_cost", "Stone Cost"))]
    if adj == pricing.PURE_WT and any(v != 0 for _, v in non_metal):
        parts = ", ".join(f"{name} {v}" for name, v in non_metal if v != 0)
        problems.append(
            f"Pure Wt settles metal only, but this purchase has non-metal values that would not be "
            f"settled ({parts}). Choose {pricing.PURE_WT_MC} (paid in money)"
            + ("" if money(purchase.tot_piece_rate) != 0 else
               f" or {pricing.PURE_WT_CHARGES_AS_WT} (charges converted to weight)"))
    if adj == pricing.PURE_WT_CHARGES_AS_WT:
        not_gm = [str(it.line_no) for it in lines if it.transaction_type != pricing.GM]
        if not_gm:
            problems.append(
                f"{pricing.PURE_WT_CHARGES_AS_WT} cannot include Piece lines (line {', '.join(not_gm)}): "
                "a Piece line has no Rate/Grm to convert its value to weight. Enter them in a separate "
                "purchase or choose another Txn Adjust Type")
        # A weight line's Rate/Grm, which converts its charges to weight, is required on every
        # weight line (rate_per_gram_problems).
    if adj == pricing.BILL_VALUE and pricing.tax_selected(purchase):
        problems.append("Bill Value does not carry purchase tax: choose Bill Value With Tax, or clear Tax Details")
    if adj == pricing.BILL_VALUE_WITH_TAX and not pricing.tax_is_complete(purchase):
        problems.append("Bill Value With Tax requires Tax Details: choose the Tax Basis, the Tax Type and its tax(es)")
    if money(purchase.round_off) != 0 and not pricing.has_monetary_settlement(purchase):
        problems.append("Round Off applies only when the purchase has a monetary settlement (this one "
                        "settles in metal only)")
    problems.extend(tds_problems(purchase))
    return problems


def tds_problems(purchase: Purchase) -> list[str]:
    """TDS is deducted only from the monetary settlement (Total Cost + Tax + TCS - Round
    Off), never from metal: it must be 0 without a monetary settlement and can never be
    more than it (so Net Payable is never negative)."""
    tds = money(purchase.tds_amount)
    if tds <= 0:
        return []
    if not pricing.has_monetary_settlement(purchase):
        return [f"TDS ({tds}) can only be deducted from a monetary settlement, and this purchase settles "
                "in metal only: TDS must be 0 (clear TDS Applicable Amt or Slab)"]
    available = money(purchase.total_with_tax)
    if tds > available:
        return [f"TDS ({tds}) is more than the available monetary settlement ({available}): reduce "
                "TDS Applicable Amt or Slab"]
    return []


# ---------------------------------------------------------------- change log
async def _display(session: AsyncSession, field: str, value) -> str:
    if field == "transaction_type":
        return pricing.label(value)
    if value is None or value == "":
        return ""
    spec = _FK_MODELS.get(field)
    if spec is None:
        return _norm(value)
    model, attr = spec
    obj = await session.get(model, value)
    return f"{getattr(obj, attr)} (#{value})" if obj is not None else f"#{value}"


async def next_amendment_no(session: AsyncSession, purchase_id: int) -> int:
    cur = (
        await session.execute(
            select(func.coalesce(func.max(PurchaseChangeLog.amendment_no), 0)).where(
                PurchaseChangeLog.purchase_id == purchase_id
            )
        )
    ).scalar_one()
    return int(cur) + 1


async def write_log(
    session: AsyncSession,
    purchase: Purchase,
    changes: list[Change],
    *,
    reason: str,
    actor: int,
    amendment_no: int,
) -> None:
    await session.flush()  # new lines get their ids
    for c in changes:
        if c.change_type == "update":
            old, new = await _display(session, c.field, c.old), await _display(session, c.field, c.new)
        else:
            old, new = _norm(c.old), _norm(c.new)
        session.add(
            PurchaseChangeLog(
                purchase_id=purchase.id, receipt_no=purchase.receipt_no or "",
                amendment_no=amendment_no,
                purchase_item_id=c.item.id if c.item is not None else None,
                line_no=c.item.line_no if c.item is not None else None,
                change_type=c.change_type, field=c.field,
                old_value=old, new_value=new, reason=reason, changed_by=actor,
            )
        )


def snapshot_totals(purchase: Purchase) -> dict[str, object]:
    return {f: getattr(purchase, f) for f in (*_DERIVED_TOTALS, *gst_snapshot.LOGGED)}


def derived_changes(before: dict[str, object], purchase: Purchase) -> list[Change]:
    out = []
    for f, old in before.items():
        new = getattr(purchase, f)
        if _norm(old) != _norm(new):
            out.append(Change(f"{f} (computed)", old, new, "recompute"))
    return out


# ---------------------------------------------------------------- posted-state rules
# The calculation selectors the purchase maths (service._compute_item / _compute_header)
# understands. Any other value would silently fall through to a default branch (e.g. an
# unknown Bill Value By computes a bill of 0), so it is refused on a posted purchase.
SUPPORTED_LINE_VALUES: dict[str, tuple[str, frozenset[str]]] = {
    "calc_type": ("Calc Type", frozenset({"Wastage", "Touch in %", "Both"})),
    "wst_type": ("Wst Type", frozenset({"%", "/gm", "/pcs", "flat"})),
    "mc_units": ("MC Units", frozenset({"flat", "gm"})),
    "piece_rate_units": ("PR Units", frozenset({"flat", "gm"})),
}
SUPPORTED_BILL_VALUE_BY = frozenset({
    "Pure Weight", "Net Weight", "MC & Other Charge", "Net Weight & Value",
    "Pure Weight & Value", "Cash For Purchase", "NIL",
})


# Received Metal Details: every line needs these to be posted or amended (a draft may be
# incomplete). Category and Subcategory are LINE_IDENTITY fields (locked once tagged).
LINE_REQUIRED = (("category_id", "Category"), ("subcategory_id", "Subcategory"), ("section_id", "Section"))
SUBCATEGORY_MASTER = "Products > Master Data > Subcategory"


async def _has_subcategories(session: AsyncSession, category_id: int) -> bool:
    """Whether any subcategory can be chosen for this Category: one of its own, or one not
    tied to any Category (the form offers those for every Category)."""
    found = await session.execute(
        select(ProductSubcategory.id).where(
            ProductSubcategory.is_deleted.is_(False),
            or_(ProductSubcategory.category_id == category_id, ProductSubcategory.category_id.is_(None)),
        ).limit(1)
    )
    return found.first() is not None


def rate_per_gram_problems(lines) -> list[str]:
    """ERP-DEV-009/010 (owner decision 2026-12-09), settlement rules only, posting and every
    amendment: every weight line (any line that is not a Piece line) needs a Rate/Grm greater
    than 0, and all of them must carry the SAME Rate/Grm (compared as Decimals), which the
    Purchase List shows as the purchase's Metal Rate. Piece lines have no Rate/Grm and are
    exempt. A draft may still be saved without them; historical purchases are not checked."""
    weight = [it for it in lines if it.transaction_type != pricing.PIECE]
    problems = [f"Line {it.line_no}: Rate/Grm is required on a weight line (enter a value greater than 0)"
                for it in weight if money(it.rate_per_gram) <= 0]
    rated = [it for it in weight if money(it.rate_per_gram) > 0]
    if len({money(it.rate_per_gram) for it in rated}) > 1:
        rates = ", ".join(f"line {it.line_no} {money(it.rate_per_gram)}" for it in rated)
        problems.append(f"All weight lines must have the same Rate/Grm ({rates}): enter one Rate/Grm "
                        "for the purchase, or record lines at another rate in a separate purchase")
    return problems


async def line_classification_problems(
    session: AsyncSession, purchase: Purchase, tagged: dict[int, tuple[int, Decimal]] | None = None,
) -> list[str]:
    """Every line of a posted purchase needs a Category, a Subcategory belonging to that
    Category, and a Section. Checked when posting and on every amendment
    (``posted_state_problems``); a draft may still be saved without them.

    The one exception: once pieces are tagged from a line, its Category and Subcategory are
    locked (``LINE_IDENTITY``; ``reconcile`` refuses any change), so a historical tagged line
    posted without one can never be corrected. That missing, unchanged, locked field is not
    reported, and neither is the Category/Subcategory match of such a line. Section is never
    locked, so it is always required. New and untagged lines get no exception."""
    tagged = tagged or {}
    problems: list[str] = []
    for it in purchase.active_items:
        locked = it.id is not None and tagged.get(it.id, (0, _ZERO))[0] > 0
        for f, name in LINE_REQUIRED:
            if getattr(it, f) or (locked and f in LINE_IDENTITY):
                continue
            problem = f"Line {it.line_no}: {name} is required"
            if f == "subcategory_id" and it.category_id and not await _has_subcategories(session, it.category_id):
                category = await session.get(ProductCategory, it.category_id)
                problem += (f" (Category '{category.name if category else it.category_id}' has no subcategories: "
                            f"add one under {SUBCATEGORY_MASTER})")
            problems.append(problem)
        if not locked and it.category_id and it.subcategory_id:
            sub = await session.get(ProductSubcategory, it.subcategory_id)
            if sub is not None and sub.category_id is not None and sub.category_id != it.category_id:
                problems.append(f"Line {it.line_no}: Subcategory '{sub.name}' does not belong to the selected Category")
    return problems


# ---------------------------------------------------------------- split payments
# A Cash and Carry purchase records how it was paid as one row per mode (Cash / Bank
# Transfer / UPI / Cheque). To be posted or amended, the rows must add up exactly to its
# Net Payable (after TDS); Net Payable 0 needs none. Credit purchases keep their single
# Payment Mode. Owner decision 2026-12-08; no calculation or ledger change.
PAYMENT_LABEL = "Payment"


def _amount(v) -> str:
    return f"{money(v):.2f}"


def _payment_text(mode: str, amount, reference: str = "") -> str:
    return f"{mode} {_amount(amount)}" + (f" (ref {reference})" if reference else "")


def payment_summary(rows) -> str:
    """``purchases.payment_mode`` of a Cash and Carry purchase: its one mode, "Split" for
    two or more, "" for none."""
    if not rows:
        return ""
    return rows[0].mode if len(rows) == 1 else pricing.SPLIT_PAYMENT


def prepare_payment_inputs(purchase: Purchase, data) -> None:
    """Before ``reconcile``: the Payment Mode a client sends for a Cash and Carry purchase is
    ignored (it is derived from the payment rows by ``reconcile_payments``), so a stale value
    can never be saved. A Credit purchase has no Payment Mode: it is saved blank, whatever a
    client sends (owner decision 2026-12-09, ERP-DEV-007/008); an amendment that clears a
    mode recorded earlier writes that change to the history like any other field."""
    if data.business_model == pricing.CASH_AND_CARRY:
        data.payment_mode = purchase.payment_mode or ""
    elif data.business_model == pricing.CREDIT:
        data.payment_mode = ""


def reconcile_payments(purchase: Purchase, data, *, previous_business_model: str | None,
                       actor: int | None) -> list[Change]:
    """Apply ``data.payments`` to the purchase's payment rows, AFTER ``reconcile`` (so the
    Business Model is the new one). Every save: modes from ``pricing.PAYMENT_MODES``, each
    at most once, amounts >= 0 (schema), payments only on Cash and Carry. Rows are matched by
    mode: updated in place, added, or soft-deleted; never recreated. Sums are a posting rule
    (``payment_problems``), so a draft may be incomplete.

    ``data.payments`` None keeps the stored rows. A Credit purchase may not keep rows: the
    client must send [] to remove them, so switching to Credit never drops payments silently."""
    cash_and_carry = purchase.business_model == pricing.CASH_AND_CARRY
    active = {p.mode: p for p in purchase.active_payments}
    sent = data.payments
    if not cash_and_carry:
        if sent:
            raise ValidationError("Payments can be recorded only for Cash and Carry purchases "
                                  "(a Credit purchase keeps a single Payment Mode).")
        if sent is None and active:
            listed = ", ".join(_payment_text(m, p.amount) for m, p in active.items())
            raise ValidationError(f"A Credit purchase cannot keep split payments: remove the payments "
                                  f"({listed}) before switching to Credit.")
    changes: list[Change] = []
    if sent is not None:
        problems: list[str] = []
        seen: set[str] = set()
        for n, p in enumerate(sent, start=1):
            if p.mode not in pricing.PAYMENT_MODES:
                problems.append(f"Payment {n}: '{p.mode}' is not a Cash and Carry payment mode "
                                f"(choose {', '.join(pricing.PAYMENT_MODES[:-1])} or {pricing.PAYMENT_MODES[-1]})")
            elif p.mode in seen:
                problems.append(f"{p.mode} is listed twice: each payment mode can be used once")
            seen.add(p.mode)
        if problems:
            raise ValidationError("Invalid payments: " + "; ".join(problems) + ".")
        now = dt.datetime.now(dt.timezone.utc)
        next_no = max((p.line_no for p in purchase.payments), default=0)
        for p in sent:
            row = active.get(p.mode)
            field = f"{PAYMENT_LABEL} ({p.mode})"
            if row is None:
                next_no += 1
                purchase.payments.append(PurchasePayment(
                    line_no=next_no, mode=p.mode, amount=p.amount, reference=p.reference,
                    created_by=actor, updated_by=actor))
                changes.append(Change(field, "", _payment_text(p.mode, p.amount, p.reference), "add_payment"))
                continue
            if money(row.amount) != money(p.amount):
                changes.append(Change(field, _amount(row.amount), _amount(p.amount)))
                row.amount, row.updated_by = p.amount, actor
            if (row.reference or "") != p.reference:
                changes.append(Change(f"{field} reference", row.reference or "", p.reference))
                row.reference, row.updated_by = p.reference, actor
        for mode, row in active.items():
            if mode not in seen:
                row.is_deleted, row.deleted_at, row.updated_by = True, now, actor
                changes.append(Change(f"{PAYMENT_LABEL} ({mode})",
                                      _payment_text(mode, row.amount, row.reference), "removed", "remove_payment"))
    switched_in = cash_and_carry and previous_business_model != pricing.CASH_AND_CARRY
    if cash_and_carry and (changes or switched_in):
        summary = payment_summary(purchase.active_payments)
        if _norm(purchase.payment_mode) != summary:
            changes.append(Change("payment_mode", purchase.payment_mode or "", summary))
            purchase.payment_mode = summary
    return changes


def payment_problems(purchase: Purchase) -> list[str]:
    """Posting and every amendment (``posted_state_problems``): a Cash and Carry purchase's
    payments are each > 0 and add up exactly to its Net Payable; Net Payable 0 needs none
    (a negative one is refused, though the settlement rules already prevent it)."""
    if purchase.business_model != pricing.CASH_AND_CARRY:
        return []
    net = money(purchase.pay_amount)
    rows = purchase.active_payments
    if net < 0:
        return [f"Net Payable ({_amount(net)}) cannot be negative"]
    problems = [f"Payment {n} ({p.mode}): amount must be greater than 0"
                for n, p in enumerate(rows, start=1) if money(p.amount) <= 0]
    total = money(sum((money(p.amount) for p in rows), _ZERO))
    if net == 0:
        if rows:
            problems.append("No payments are needed: Net Payable is 0.00. Remove the payment rows")
        return problems
    if total != net:
        diff = net - total
        problems.append(f"Payments total {_amount(total)} but Net Payable is {_amount(net)}: "
                        + (f"{_amount(diff)} still to be paid" if diff > 0 else f"{_amount(-diff)} overpaid"))
    return problems


def payment_state(purchase: Purchase) -> dict[str, object]:
    """Payment figures for the purchase detail (see ``schemas.PurchaseDetail``)."""
    rows = purchase.active_payments
    total = money(sum((money(p.amount) for p in rows), _ZERO))
    net = money(purchase.pay_amount)
    if purchase.business_model != pricing.CASH_AND_CARRY:
        status = "not_applicable"
    elif net == 0 and not rows:
        status = "not_required"
    else:
        status = "complete" if total == net else ("incomplete" if total < net else "overpaid")
    recorded = (purchase.payment_mode or "").strip()
    return {
        "payments_total": total, "payment_balance": money(net - total), "payment_status": status,
        "recorded_payment_mode": recorded if purchase.business_model == pricing.CASH_AND_CARRY
        and not rows and recorded else None,
    }


async def posted_state_problems(
    session: AsyncSession, purchase: Purchase, tagged: dict[int, tuple[int, Decimal]] | None = None, *,
    tax_kept: bool = False,
) -> list[str]:
    """Every rule a POSTED purchase must satisfy, checked on its current (in-memory)
    state with derived figures already recomputed. Shared by posting and amendment, so
    an amendment can never leave a posted purchase in a state posting would refuse.
    ``tagged`` (amendments) is what is tagged from each line, for the locked-field exception
    of ``line_classification_problems``."""
    problems: list[str] = []
    if not purchase.dealer_id:
        problems.append("Dealer is required")
    if not purchase.product_type_id:
        problems.append("Product Type is required")
    if not (purchase.invoice_no or "").strip():
        problems.append("Purchase Invoice No is required")
    if purchase.transaction_date is None:
        problems.append("Transaction Date is required")
    if purchase.supplier_invoice_date and purchase.supplier_invoice_date > business_today():
        problems.append("Supplier Invoice Date cannot be in the future")
    if purchase.credit_date is None:
        problems.append("Credit Date is required")
    problems.extend(payment_problems(purchase))
    lines = purchase.active_items
    if not lines:
        problems.append("At least one purchase line is required")
    for it in lines:
        by_piece = it.transaction_type == pricing.PIECE
        if int(it.pcs or 0) <= 0:
            problems.append(f"Line {it.line_no}: Qty (Pcs) must be greater than 0")
        if by_piece:
            # A Piece row has no weight inputs; its price is Piece Rate x Pcs.
            if Decimal(it.piece_rate or 0) <= 0:
                problems.append(f"Line {it.line_no}: Piece Rate must be greater than 0 on a Piece row")
        else:
            if Decimal(it.gross_wt or 0) <= 0:
                problems.append(f"Line {it.line_no}: Gross Wt must be greater than 0")
            if Decimal(it.purity or 0) <= 0:
                problems.append(f"Line {it.line_no}: Purity % is required")
        problems.extend(pricing.line_pricing_problems(it))
        if Decimal(it.net_wt or 0) > Decimal(it.gross_wt or 0):
            problems.append(f"Line {it.line_no}: Net Wt cannot be more than Gross Wt")
        if Decimal(it.purity or 0) > 100:
            problems.append(f"Line {it.line_no}: Purity % cannot be more than 100")
        for f, (name, allowed) in SUPPORTED_LINE_VALUES.items():
            if getattr(it, f) not in allowed:
                problems.append(f"Line {it.line_no}: {name} '{getattr(it, f)}' is not supported")
    problems.extend(await line_classification_problems(session, purchase, tagged))
    # The stored value was checked when it was saved; a historical legacy type stays valid.
    problems.extend(pricing.adjust_type_problems(purchase, kept=purchase.txn_adjust_type))
    if purchase.is_settlement:
        problems.extend(rate_per_gram_problems(lines))
        problems.extend(settlement_problems(purchase))
        problems.extend(await tax_selection_problems(session, purchase, posting=True, tax_kept=tax_kept))
        if Decimal(purchase.total_with_tax or 0) < 0:
            problems.append("The monetary settlement cannot be negative")
        # A negative Net Payable can only come from TDS above the settlement (tds_problems).
        return problems
    # Historical purchase: its original rules.
    if purchase.bill_value_by not in SUPPORTED_BILL_VALUE_BY:
        problems.append(f"Bill Value By '{purchase.bill_value_by}' is not supported")
    if Decimal(purchase.total_with_tax or 0) < 0:
        problems.append("Total With Tax cannot be negative")
    if Decimal(purchase.pay_amount or 0) < 0:
        problems.append("Pay Amount cannot be negative (TDS is more than the bill)")
    return problems


def credit_terms(purchase: Purchase) -> tuple:
    """The three credit fields, compared before and after a save (ERP-DEV-065)."""
    return (purchase.business_model, purchase.cr_days, purchase.credit_date, purchase.transaction_date)


def validate_credit_terms(purchase: Purchase, *, before: tuple | None = None) -> None:
    """ERP-DEV-065 (owner 2026-12-12): on a Credit purchase, Credit Date = Transaction Date +
    Credit Days, in calendar days; the Credit Date is never before the Transaction Date and
    Credit Days is a whole number >= 0. Checked when a save sets or changes them (``before``
    = the stored values on an edit or amendment), so an older purchase saved before the rule
    is never recalculated and can be amended without touching its credit terms."""
    if purchase.business_model != pricing.CREDIT:
        return
    if before is not None and credit_terms(purchase) == before:
        return
    days, credit, txn = int(purchase.cr_days or 0), purchase.credit_date, purchase.transaction_date
    if days < 0:
        raise ValidationError("Credit Days must be 0 or more.", details={"cr_days": "Must be 0 or more"})
    if credit is None or txn is None:
        return    # a draft may leave a date blank; posting requires both
    if credit < txn:
        raise ValidationError("The Credit Date cannot be before the Transaction Date.",
                              details={"credit_date": "Cannot be before the Transaction Date"})
    if (credit - txn).days != days:
        raise ValidationError(
            f"Credit Days ({days}) and the Credit Date ({credit:%d-%m-%Y}) disagree: the Transaction Date "
            f"{txn:%d-%m-%Y} plus {days} day(s) is {txn + dt.timedelta(days=days):%d-%m-%Y}.",
            details={"cr_days": "Must equal Credit Date minus Transaction Date"})


def validate_pricing(purchase: Purchase, *, previous_adjust_type: str | None = None) -> None:
    """Every save (draft, amendment): each line uses only its Transaction Type's
    inputs, and the Txn Adjust Type is one offered for the Txn Type (a withdrawn type
    only when the purchase already held it: ``previous_adjust_type``). Called right
    after ``reconcile`` and before anything is recomputed or committed."""
    problems = pricing.adjust_type_problems(purchase, kept=previous_adjust_type)
    for it in purchase.active_items:
        problems.extend(pricing.line_pricing_problems(it))
    if problems:
        raise ValidationError("Invalid pricing: " + "; ".join(problems) + ".")


# ---------------------------------------------------------------- posting
async def validate_for_posting(session: AsyncSession, purchase: Purchase) -> None:
    if not purchase.is_settlement:
        # A draft saved before the settlement rules: its stored figures come from the
        # historical calculation. Saving it applies the current rules (shown in the form).
        raise ValidationError(
            "Cannot post this purchase: it was saved before the current purchase rules. Open it, "
            "review the figures and save it, then post.")
    problems = await posted_state_problems(session, purchase)
    if problems:
        raise ValidationError("Cannot post this purchase: " + "; ".join(problems) + ".")


async def validate_amended_state(
    session: AsyncSession, purchase: Purchase, tagged: dict[int, tuple[int, Decimal]] | None = None, *,
    tax_kept: bool = False,
) -> None:
    """The purchase as it WOULD BE after the amendment (lines reconciled, figures
    recomputed, nothing logged or propagated yet) must still be a valid posted
    purchase. Raising here leaves nothing behind: the caller's transaction is never
    committed, so the purchase, its lines, its pieces and its history stay as they were."""
    problems = await posted_state_problems(session, purchase, tagged, tax_kept=tax_kept)
    if problems:
        raise ValidationError("Cannot amend this purchase: " + "; ".join(problems) + ".")


async def post(session: AsyncSession, purchase: Purchase, *, actor: int, receipt_no: str) -> None:
    """Mark a validated draft as POSTED (caller runs ``validate_for_posting``).

    Refuses anything but a receipt-less draft, so a Receipt No is issued at most once
    and never replaced — even if a caller skipped ``ensure_can``."""
    ensure_can(purchase, "post")
    if purchase.receipt_no:
        raise ConflictError(f"This purchase (internal record {purchase.id}) already has Purchase ID {purchase.receipt_no}.")
    purchase.receipt_no = receipt_no
    purchase.status = STATUS_POSTED
    purchase.posted_at = dt.datetime.now(dt.timezone.utc)
    purchase.posted_by = actor
    purchase.updated_by = actor
    await write_log(
        session, purchase,
        [Change("status", STATUS_DRAFT, f"{STATUS_POSTED} ({receipt_no})", "post")],
        reason="Posted", actor=actor, amendment_no=0,
    )
