"""Purchase Value of tagged pieces (Sales Stage 2, owner decision 2026-12-11).

A piece's Purchase Value is its share of its purchase line's stored **Sub Total** (what the
purchase engine ``purchases.service._compute_item`` calculated: Touch / Purity fineness,
wastage, Pure Wt x Rate/Grm, MC, Misc and Stone; no GST). Per-gram parts scale with the
piece's weight and flat parts (flat MC, flat or /pcs wastage, Misc, Stone) are shared by
weight (owner decision 1), so the share equals the purchase formulas applied to the piece.
Nothing is recalculated from today's rates and the piece's sale wastage is never used.

Allocation, deterministic and exact to the paisa: the line's live pieces (not voided) are
taken in tagging order (asset id) and

    PV_i = round2(S x W<=i / L) - round2(S x W<i / L)

where S = line Sub Total, L = line Gross Wt (Pcs for a Piece line) and W = cumulative gross
weight (piece count on a Piece line). A fully tagged line adds up exactly to S; a partly
tagged line leaves the rest unallocated; flat charges are never counted twice.

Unknown cost (NULL, shown "Not Available", never 0): a direct entry (no purchase line), or a
line whose Sub Total or basis is not positive.

Untagged Purchase Returns (owner 2026-12-16, D5): quantity / weight of a line returned to the
dealer without being tagged takes its place in the same sequence, after the pieces that existed
when it was saved (``seq_after_product_id``). Its cost is fixed when it is saved; pieces tagged
later come after it, so the same cost is never allocated twice, and a line consumed entirely by
pieces and untagged returns adds up exactly to S (``purchase_returns.lots``).

Old Silver Receipts (ERP-DEV-087): a piece retagged from exchange old silver belongs to an Old
Silver Receipt line (``old_silver_line_id``) instead of a purchase line. The same allocation
applies with S = the exchange item's value and L = its Gross Wt (partial tagging leaves the rest
unallocated). A line CLOSED with weight left untagged shares its exact remainder: the in-stock
pieces take S minus the kept values of the others, by weight, so the line adds up to S exactly.

Only pieces in stock (``RECALC_STATUSES``, the same allow-list as purchase re-rating) are
ever rewritten. A piece in any other state (sold, reversed) keeps its value; its weight
still counts in W, so in-stock pieces never take over its share. Every change to an
existing piece writes one audit entry (old -> new). Callers hold the purchase lock.
"""
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.money import money
from app.modules.inventory.models import Product

PIECE = "piece"
RECALC_STATUSES = frozenset({"in_stock", "in_transit"})       # on the way to another branch it is still the shop's stock
_ZERO = Decimal("0")


def allocate(sub_total, basis, weights: list[Decimal], *, before: Decimal = _ZERO) -> list[Decimal | None]:
    """Purchase Values of pieces with ``weights``, in order, after ``before`` of the basis
    has already been allocated. None for every piece when the cost cannot be determined."""
    s = Decimal(sub_total or 0)
    total = Decimal(basis or 0)
    if s <= 0 or total <= 0:
        return [None for _ in weights]
    out: list[Decimal | None] = []
    w = Decimal(before or 0)
    prev = money(s * w / total)
    for weight in weights:
        w += Decimal(weight or 0)
        cur = money(s * w / total)
        out.append(cur - prev)
        prev = cur
    return out


def basis_of(line) -> Decimal:
    """L: Pcs for a Piece line, else the line's Gross Wt (the weight tagging counts)."""
    if line.transaction_type == PIECE:
        return Decimal(int(line.pcs or 0))
    return Decimal(line.gross_wt or 0)


def weight_of(product: Product) -> Decimal:
    return Decimal(1) if product.transaction_type == PIECE else Decimal(product.gross_wt or 0)


async def untagged_returns(session: AsyncSession, line_id: int):
    from app.modules.purchase_returns.queries import untagged_consumers   # no import cycle
    return await untagged_consumers(session, line_id)


def piece_values(line, pieces, returns) -> list[Decimal | None]:
    """Purchase Values of ``pieces`` (live, by id) when the line's untagged returns
    ``returns`` [(seq_after_product_id, item id, basis, ...)] sit in the same sequence."""
    seq: list[tuple[tuple, Decimal, int | None]] = [((p.id, 1, 0), weight_of(p), i) for i, p in enumerate(pieces)]
    seq += [((after, 2, rid), basis, None) for after, rid, basis, *_ in returns]
    seq.sort(key=lambda e: e[0])
    values = allocate(line.sub_total, basis_of(line), [w for _, w, _ in seq])
    out: list[Decimal | None] = [None] * len(pieces)
    for (_, _, idx), value in zip(seq, values):
        if idx is not None:
            out[idx] = value
    return out


async def recalc_line(session: AsyncSession, line, *, actor: int | None, action: str,
                      new_ids: set[int] | None = None, context: dict | None = None) -> int:
    """Recalculate the Purchase Value of the in-stock pieces of purchase line ``line``.

    ``new_ids``: pieces created in this transaction (their value is recorded by the tagging
    audit, so no separate entry). Returns how many existing pieces changed."""
    await session.flush()
    pieces = (
        await session.execute(
            select(Product)
            .where(Product.purchase_item_id == line.id, Product.is_deleted.is_(False))
            .order_by(Product.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    values = piece_values(line, pieces, await untagged_returns(session, line.id))
    return await _apply(session, pieces, values, actor=actor, action=action, new_ids=new_ids, context=context)


def old_silver_values(line, pieces) -> list[Decimal | None]:
    """Purchase Values of the live pieces (by id) of Old Silver Receipt line ``line``."""
    if not line.closed:
        return allocate(line.value, line.gross_wt, [weight_of(p) for p in pieces])
    kept = [p.status not in RECALC_STATUSES for p in pieces]
    fixed = sum((money(p.purchase_value) for p, k in zip(pieces, kept) if k and p.purchase_value is not None),
                _ZERO)
    live = [weight_of(p) for p, k in zip(pieces, kept) if not k]
    shares = iter(allocate(money(Decimal(line.value) - fixed), sum(live, _ZERO), live))
    return [p.purchase_value if k else next(shares) for p, k in zip(pieces, kept)]


async def recalc_old_silver_line(session: AsyncSession, line, *, actor: int | None, action: str,
                                 new_ids: set[int] | None = None, context: dict | None = None) -> int:
    """``recalc_line`` for an Old Silver Receipt line. Callers hold the receipt's lock."""
    await session.flush()
    pieces = (
        await session.execute(
            select(Product)
            .where(Product.old_silver_line_id == line.id, Product.is_deleted.is_(False))
            .order_by(Product.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    return await _apply(session, pieces, old_silver_values(line, pieces), actor=actor, action=action,
                        new_ids=new_ids, context=context)


async def _apply(session: AsyncSession, pieces, values, *, actor: int | None, action: str,
                 new_ids: set[int] | None, context: dict | None) -> int:
    """Write the new values of the in-stock pieces (compare-and-set, one audit entry each)."""
    new_ids = new_ids or set()
    changed = 0
    for p, value in zip(pieces, values):
        if p.status not in RECALC_STATUSES:
            continue
        old = p.purchase_value
        if (old is None and value is None) or (old is not None and value is not None
                                               and money(old) == value):
            continue
        if p.id in new_ids:
            p.purchase_value = value
            continue
        # Compare-and-set on the status, like purchase re-rating.
        res = await session.execute(
            update(Product)
            .where(Product.id == p.id, Product.status.in_(RECALC_STATUSES),
                   Product.is_deleted.is_(False))
            .values(purchase_value=value, updated_by=actor)
            .execution_options(synchronize_session=False)
        )
        if not res.rowcount:
            continue
        p.purchase_value = value
        changed += 1
        await record_audit(
            session, actor_user_id=actor, action=action,
            entity_type="product", entity_id=p.id,
            before={"tag": p.tag_number, "purchase_value": None if old is None else str(old)},
            after={"purchase_value": None if value is None else str(value), **(context or {})},
        )
    return changed
