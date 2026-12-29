"""Purchase Return (owner-approved design and decisions D1-D9, 2026-12-16).

Goods bought from dealers go back to them: tagged pieces (scanned) and / or untagged goods of a
purchase line (Lot Return). One submission may cover several dealers; it creates one return
(one Purchase Return Note) per dealer, atomically.

Ledger (append-only, owner sign convention): a return is its own ledger event, a Debit (-) of
the settled money and / or metal (``settlement.py``). Each item's debit first reduces what is
still open on the item's OWN purchase (the Dealer Transaction row of that purchase), money and
metal separately; whatever is left is owed by the dealer on the note and is settled later by a
Dealer Transaction Receive. Nothing is netted against any other purchase or the opening
balance (D3, D4). Every application row posts one ledger entry (source ``purchase_return``);
the rows of a version add up exactly to the version's ledger value and metal, so

    dealer balance = opening + sum(entries) = sum of the remaining amounts of every row

stays true for purchases, sale bills and notes alike. The original purchase entries are never
touched.

Edits are new versions (reversal of the open entries + new entries; earlier item and
application rows kept), cancellations reverse the open entries. While a Receive settles part of
a note, only its remark (and amount reason) may change: anything with an accounting or
inventory effect, and cancellation, are refused naming the transaction.

Inventory: a returned piece moves in_stock -> returned (compare-and-set) and keeps its Tag
Number and every detail; removing it from the return or cancelling brings the same row back to
in_stock. Untagged goods are counted against the line (``lots.py``) and never become assets.

Concurrency (one lock order everywhere): purchases (ascending id) -> sale bills -> Purchase
Return Notes (ascending id) -> branch (numbering, create only) -> dealers (ascending id). Then
everything is re-read and re-validated. A create needs an Idempotency-Key (per submission); an
edit or cancel names the version it changes.
"""
import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.list_query import ListParams, apply_list_query, ilike, paginate, user_name_of
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.transfers import balances
from app.modules.dealer_transactions import guards as dt_guards
from app.modules.dealer_transactions import service as dt_service
from app.modules.dealer_transactions.guards import active_join
from app.modules.dealer_transactions.models import PURCHASE as DT_PURCHASE
from app.modules.dealer_transactions.models import PURCHASE_RETURN as DT_RETURN
from app.modules.dealer_transactions.models import DealerTransaction, DealerTransactionAllocation
from app.modules.dealers import ledger
from app.modules.dealers.models import Dealer
from app.modules.gst import imports as gst_imports
from app.modules.instance import numbers
from app.modules.inventory import costing
from app.modules.inventory.models import Product
from app.modules.inventory.service import STATUS_IN_STOCK, STATUS_RETURNED
from app.modules.orders import reservations
from app.modules.print_settings import service as print_settings
from app.modules.purchase_returns import credit_notes, lots, queries
from app.modules.purchase_returns.models import (
    ACTIVE,
    CANCELLED,
    GROSS,
    METAL_VALUE,
    PURE,
    TAGGED,
    TARGET_PURCHASE,
    TARGET_RETURN,
    UNTAGGED,
    VALUE,
    PurchaseReturn,
    PurchaseReturnApplication,
    PurchaseReturnBatch,
    PurchaseReturnItem,
)
from app.modules.purchase_returns.schemas import (
    ApplicationOut,
    BatchOut,
    BlockOut,
    HistoryOut,
    ItemOut,
    LotLineOut,
    LotOut,
    PieceOut,
    ReturnAmend,
    ReturnCancel,
    ReturnCreate,
    ReturnDetail,
    ReturnListRow,
    ReturnSummary,
)
from app.modules.purchase_returns.settlement import (
    ItemFigures,
    item_default_amount,
    item_metal,
    method_label,
    method_problem,
    share,
    w3,
)
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem
from app.rbac.models import User

ENTITY = "purchase_return"
SOURCE = "purchase_return"
OP_POST = "pr_post"
OP_AMEND = "pr_amend"
OP_AMEND_REVERSAL = "pr_amend_rev"
OP_CANCEL_REVERSAL = "pr_cancel_rev"
SOLD = "sold"

_ZERO = Decimal("0")
_W0 = Decimal("0.000")
R = PurchaseReturn
I = PurchaseReturnItem  # noqa: E741
P = PurchaseReturnApplication
A = DealerTransactionAllocation


# ------------------------------------------------------------------ loading helpers
async def _products(session: AsyncSession, ids) -> dict[int, Product]:
    ids = sorted({i for i in ids if i})
    if not ids:
        return {}
    return {p.id: p for p in (await session.execute(
        select(Product).where(Product.id.in_(ids)).execution_options(populate_existing=True))).unique().scalars()}


async def _lines(session: AsyncSession, ids) -> dict[int, PurchaseItem]:
    ids = sorted({i for i in ids if i})
    if not ids:
        return {}
    return {ln.id: ln for ln in (await session.execute(
        select(PurchaseItem).where(PurchaseItem.id.in_(ids)).execution_options(populate_existing=True)
    )).unique().scalars()}


async def _purchases(session: AsyncSession, ids) -> dict[int, Purchase]:
    ids = sorted({i for i in ids if i})
    if not ids:
        return {}
    return {p.id: p for p in (await session.execute(
        select(Purchase).where(Purchase.id.in_(ids)).execution_options(populate_existing=True)
    )).unique().scalars()}


async def _dealer(session: AsyncSession, dealer_id: int) -> Dealer | None:
    return (await session.execute(select(Dealer).where(Dealer.id == dealer_id, Dealer.is_deleted.is_(False))
                                  .execution_options(populate_existing=True))).unique().scalar_one_or_none()


def _dealer_document(d: Dealer, shop: dict | None = None) -> dict:
    """Frozen dealer details for the note (D8), with the address of a branch that has its own."""
    address = ", ".join(x for x in (d.landmark, d.taluk, d.district, d.state, d.pincode, d.country) if x)
    return {"dealer_name": d.name, "short_code": d.short_code or "", "unique_id": d.unique_id or "",
            "contact_number": f"{d.country_code or ''} {d.contact_number or ''}".strip(), "email": d.email or "",
            "gstin": d.gstin_number or "", "address": address, **({"shop": shop} if shop else {})}


async def _purchase_ids_of(session: AsyncSession, items) -> set[int]:
    """Purchases the request's items come from (for the locks; re-validated after)."""
    pids = set()
    prod_ids = [i.product_id for i in items if i.product_id]
    if prod_ids:
        line_ids = (await session.execute(select(Product.purchase_item_id).where(Product.id.in_(prod_ids)))).scalars()
        pids |= set((await session.execute(select(PurchaseItem.purchase_id).where(
            PurchaseItem.id.in_([x for x in line_ids if x])))).scalars())
    line_ids = [i.purchase_item_id for i in items if i.purchase_item_id]
    if line_ids:
        pids |= set((await session.execute(select(PurchaseItem.purchase_id).where(
            PurchaseItem.id.in_(line_ids)))).scalars())
    return pids


# ------------------------------------------------------------------ planning
@dataclass
class ItemPlan:
    kind: str
    purchase: Purchase
    line: PurchaseItem
    qty: int
    figures: ItemFigures
    net_wt: Decimal
    snapshot: dict
    product: Product | None = None
    cost_discrepancy: Decimal | None = None
    seq_after: int | None = None
    default_amount: Decimal = _ZERO
    settle_value: Decimal = _ZERO
    debit_metal: Decimal = _W0
    line_no: int = 0


@dataclass
class BlockPlan:
    dealer: Dealer
    method: str
    basis: str | None
    items: list[ItemPlan]
    default_amount: Decimal
    settle_amount: Decimal
    amount_reason: str
    settle_metal: Decimal
    remark: str
    applications: list[dict] = field(default_factory=list)   # target, purchase_id, ref, value, metal
    balance_before: tuple[Decimal, Decimal] = (_ZERO, _W0)
    warnings: list[str] = field(default_factory=list)

    @property
    def ledger(self) -> tuple[Decimal, Decimal]:
        return money(-self.settle_amount), w3(-self.settle_metal)

    def applied(self, target: str) -> tuple[Decimal, Decimal]:
        rows = [a for a in self.applications if a["target"] == target]
        return (money(sum((a["value"] for a in rows), _ZERO)), w3(sum((a["metal"] for a in rows), _ZERO)))

    @property
    def balance_after(self) -> tuple[Decimal, Decimal]:
        lv, lm = self.ledger
        return money(self.balance_before[0] + lv), w3(self.balance_before[1] + lm)


def _key(kind: str, product_id, line_id, qty, gross) -> tuple:
    return (kind, product_id or 0, line_id or 0, int(qty or 0), w3(gross or 0))


def _item_key(it: PurchaseReturnItem) -> tuple:
    return _key(it.kind, it.product_id, it.purchase_item_id if it.kind == UNTAGGED else 0,
                it.qty if it.kind == UNTAGGED else 0, it.gross_wt if it.kind == UNTAGGED else 0)


def _request_key(i) -> tuple:
    if i.product_id:
        return _key(TAGGED, i.product_id, 0, 0, 0)
    return _key(UNTAGGED, None, i.purchase_item_id, i.qty, i.gross_wt or 0)


async def plan_block(session: AsyncSession, block, *, dealer: Dealer, errors: dict[str, str], prefix: str,
                     ret: PurchaseReturn | None = None, prev_items: list[PurchaseReturnItem] = (),
                     seen_products: set[int] | None = None) -> BlockPlan | None:
    """Validate and calculate one dealer's return. Problems go to ``errors`` (field paths
    under ``prefix``); returns None when the block cannot be calculated."""
    seen_products = seen_products if seen_products is not None else set()
    ret_id = ret.id if ret is not None else None
    prev_by_key = {_item_key(it): it for it in prev_items}
    prev_products = {it.product_id for it in prev_items if it.product_id}
    restoring = prev_products - {i.product_id for i in block.items if i.product_id}   # back in stock
    products = await _products(session, [i.product_id for i in block.items])
    line_ids = [i.purchase_item_id for i in block.items] + [p.purchase_item_id for p in products.values()]
    lines = await _lines(session, line_ids)
    purchases = await _purchases(session, [ln.purchase_id for ln in lines.values()])
    untagged = [lines[i.purchase_item_id] for i in block.items if i.purchase_item_id in lines]
    use = await lots.line_use(session, untagged, exclude_return_id=ret_id)
    here = await branches.current_id(session) if ret is None else ret.branch_id
    use_here = await lots.line_use(session, untagged, branch_id=here, exclude_return_id=ret_id)
    held = await balances.holding(session, {ln.purchase_id for ln in untagged}, [here])
    plans: list[ItemPlan] = []
    seen_lines: set[int] = set()
    for n, req in enumerate(block.items):
        name = f"{prefix}.items.{n}"
        if req.product_id:
            p = products.get(req.product_id)
            if await branches.known(session, p) is None or p.is_deleted:
                errors[name] = "This piece was not found (it may have been voided)."
                continue
            tag = p.tag_number
            if req.product_id in seen_products:
                errors[name] = f"Tag {tag} is entered twice."
                continue
            seen_products.add(req.product_id)
            ok_state = p.status == STATUS_IN_STOCK or (p.status == STATUS_RETURNED and p.id in prev_products)
            if not ok_state:
                state = {SOLD: "sold", STATUS_RETURNED: "already returned to its dealer"}.get(p.status, p.status)
                errors[name] = f"Tag {tag} is {state}; only pieces in stock can be returned."
                continue
            if at := await branches.elsewhere(session, p.branch_id):
                errors[name] = f"Tag {tag} is at {at}; it is returned from there."
                continue
            if p.old_silver_line_id is not None:
                errors[name] = (f"Tag {tag} was retagged from exchange old silver (Old Silver Receipt "
                                f"{p.receipt_number}); it has no dealer and cannot be returned.")
                continue
            if p.order_item_id is not None:
                errors[name] = (f"Tag {tag} was acquired directly for Product Order {p.receipt_number}; it has no "
                                "purchase and cannot be returned.")
                continue
            held = (await reservations.reserved_for(session, [p.id])).get(p.id)
            if held is not None:
                errors[name] = reservations.reserved_message(tag, held[1])
                continue
            line = lines.get(p.purchase_item_id) if p.purchase_item_id else None
            if line is None:
                errors[name] = (f"Tag {tag} was entered directly (Non-Tag Entry) and has no purchase; it cannot be "
                                "returned to a dealer.")
                continue
            purchase = purchases.get(line.purchase_id)
            if purchase is None or purchase.status != STATUS_POSTED or purchase.is_deleted:
                errors[name] = f"Tag {tag}: its purchase is not posted, so it cannot be returned."
                continue
            if purchase.dealer_id != dealer.id:
                errors[name] = f"Tag {tag} was bought from another dealer; it belongs to that dealer's return."
                continue
            prev = prev_by_key.get(_request_key(req))
            if prev is not None:
                plans.append(ItemPlan(TAGGED, purchase, line, 1, ItemFigures(
                    prev.weighted, w3(prev.gross_wt), w3(prev.pure_wt), money(prev.mc_amount),
                    None if prev.purchase_value is None else money(prev.purchase_value)),
                    w3(prev.net_wt), prev.snapshot, product=p))
                continue
            weighted = Decimal(p.gross_wt or 0) > 0
            plans.append(ItemPlan(TAGGED, purchase, line, 1, ItemFigures(
                weighted, w3(p.gross_wt), w3(p.pure_wt), money(p.net_mc),
                None if p.purchase_value is None else money(p.purchase_value)),
                w3(p.net_wt), lots.piece_snapshot(purchase, line, p), product=p))
        else:
            line = lines.get(req.purchase_item_id)
            purchase = purchases.get(line.purchase_id) if line is not None else None
            if purchase is not None and purchase.id not in held:
                purchase = await branches.known(session, purchase)
            if purchase is None or line.is_deleted:
                errors[name] = "This purchase line was not found."
                continue
            ref = purchase.receipt_no or f"#{line.purchase_id}"
            if purchase.id not in held and (at := await branches.elsewhere(session, purchase.branch_id)):
                errors[name] = f"{ref} is a purchase of {at}; its untagged goods are returned from there."
                continue
            if line.id in seen_lines:
                errors[name] = f"{ref} line {line.line_no} is entered twice; enter its untagged goods once."
                continue
            seen_lines.add(line.id)
            if purchase.status != STATUS_POSTED or purchase.is_deleted:
                errors[name] = f"Purchase {ref} is not posted, so its goods cannot be returned."
                continue
            if purchase.dealer_id != dealer.id:
                errors[name] = f"Purchase {ref} is from another dealer; its goods belong to that dealer's return."
                continue
            gross = w3(req.gross_wt or 0)
            prev = prev_by_key.get(_request_key(req))
            if prev is not None:
                plans.append(ItemPlan(UNTAGGED, purchase, line, prev.qty, ItemFigures(
                    prev.weighted, w3(prev.gross_wt), w3(prev.pure_wt), money(prev.mc_amount),
                    None if prev.purchase_value is None else money(prev.purchase_value)),
                    w3(prev.net_wt), prev.snapshot, cost_discrepancy=prev.cost_discrepancy,
                    seq_after=prev.seq_after_product_id))
                continue
            problem = lots.untagged_problem(line, use_here[line.id], req.qty, gross)
            if problem:
                errors[name] = f"{ref}: {problem}"
                continue
            net, pure, mc = lots.untagged_weights(line, gross)
            value, discrepancy, seq_after = await lots.untagged_cost(session, line, use[line.id], req.qty, gross,
                                                                     exclude_return_id=ret_id, restoring=restoring)
            snap = lots.line_snapshot(purchase, line)
            plans.append(ItemPlan(UNTAGGED, purchase, line, req.qty, ItemFigures(
                lots.is_weight_line(line), gross, pure, mc, value), net, snap,
                cost_discrepancy=discrepancy, seq_after=seq_after))
    if any(k.startswith(prefix + ".") for k in errors):
        return None
    if not plans:
        errors[f"{prefix}.items"] = "Add at least one item to return."
        return None
    problem = method_problem([p.figures for p in plans], block.method, block.metal_basis)
    if problem:
        errors[f"{prefix}.method"] = problem
        return None
    basis = block.metal_basis if block.method == METAL_VALUE else None
    for n, p in enumerate(plans, 1):
        p.line_no = n
        p.default_amount = item_default_amount(p.figures, block.method)
        p.debit_metal = item_metal(p.figures, block.method, basis)
    default = money(sum((p.default_amount for p in plans), _ZERO))
    agreed = default
    reason = (block.amount_reason or "").strip()
    if block.method in (GROSS, PURE):
        if block.settle_amount is not None and money(block.settle_amount) != 0:
            errors[f"{prefix}.settle_amount"] = ("Gross Weight and Pure Weight settle metal only: no financial amount "
                                                 "is recovered. Use Metal + Value to recover an amount as well.")
            return None
        reason = ""
    else:
        agreed = money(block.settle_amount) if block.settle_amount is not None else default
        if agreed != default and len(reason) < 5:
            errors[f"{prefix}.amount_reason"] = (f"The agreed amount {agreed:,.2f} differs from the default "
                                                 f"{default:,.2f}: enter the reason (at least 5 characters).")
            return None
        if agreed == default:
            reason = ""
    for p, value in zip(plans, share(agreed, [p.default_amount for p in plans])):
        p.settle_value = value
    metal = w3(sum((p.debit_metal for p in plans), _ZERO))
    if agreed == 0 and metal == 0:
        errors[f"{prefix}.settle_amount"] = ("Nothing to settle: the items have no Purchase Value and no metal under "
                                             "this method. Enter the agreed amount, with the reason.")
        return None
    plan = BlockPlan(dealer, block.method, basis, plans, default, agreed, reason, metal, block.remark or "")
    await _apply(session, plan, ret)
    for p in plans:
        tag = p.snapshot.get("tag_number") or f"{p.snapshot.get('receipt_no')} line {p.line.line_no}"
        if block.method == VALUE and p.figures.purchase_value is None:
            plan.warnings.append(f"{tag}: its Purchase Value is not available, so its default amount is 0.")
        if p.cost_discrepancy:
            plan.warnings.append(
                f"{tag}: the line's costs do not reconcile exactly ({p.cost_discrepancy:+,.2f}); the proportional "
                "value is used and the difference is recorded, not moved onto other records.")
    return plan


async def _apply(session: AsyncSession, plan: BlockPlan, ret: PurchaseReturn | None) -> None:
    """Split the debit: first what is open on each item's own purchase (money and metal
    separately), the rest owed by the dealer on the note. Also the balance before."""
    rows = await dt_service.rows_of(session, plan.dealer, exclude_return_id=ret.id if ret else None)
    by_purchase: dict[int, list[Decimal]] = {}
    for p in plan.items:
        v = by_purchase.setdefault(p.purchase.id, [_ZERO, _ZERO])
        v[0] += p.settle_value
        v[1] += p.debit_metal
    rest_v, rest_m = plan.settle_amount, plan.settle_metal
    for pid in sorted(by_purchase):
        dv, dm = money(by_purchase[pid][0]), w3(by_purchase[pid][1])
        row = rows.get((DT_PURCHASE, pid))
        rem_v, rem_m = row.remaining if row is not None else (_ZERO, _W0)
        av = min(dv, rem_v) if rem_v > 0 else _ZERO
        am = min(dm, rem_m) if rem_m > 0 else _W0
        if av or am:
            ref = next(p.purchase.receipt_no for p in plan.items if p.purchase.id == pid) or f"#{pid}"
            plan.applications.append({"target": TARGET_PURCHASE, "purchase_id": pid, "ref": ref,
                                      "value": money(av), "metal": w3(am)})
            rest_v -= av
            rest_m -= am
    rest_v, rest_m = money(rest_v), w3(rest_m)
    if rest_v or rest_m:
        plan.applications.append({"target": TARGET_RETURN, "purchase_id": None, "ref": "Owed by the dealer",
                                  "value": rest_v, "metal": rest_m})
    bal = await ledger.balance(session, plan.dealer)
    before = (money(bal.value), w3(bal.metal))
    if ret is not None and ret.status == ACTIVE:
        before = (money(before[0] - Decimal(ret.ledger_value)), w3(before[1] - Decimal(ret.ledger_metal)))
    plan.balance_before = before


def _block_out(plan: BlockPlan) -> BlockOut:
    items = [ItemOut(
        line_no=p.line_no, kind=p.kind, product_id=p.product.id if p.product else None, purchase_id=p.purchase.id,
        purchase_item_id=p.line.id, qty=p.qty, weighted=p.figures.weighted, gross_wt=p.figures.gross_wt,
        net_wt=p.net_wt, pure_wt=p.figures.pure_wt, mc_amount=p.figures.mc_amount,
        purchase_value=p.figures.purchase_value, cost_discrepancy=p.cost_discrepancy,
        default_amount=p.default_amount, settle_value=p.settle_value, debit_value=p.settle_value,
        debit_metal=p.debit_metal, snapshot=p.snapshot) for p in plan.items]
    applied, due = plan.applied(TARGET_PURCHASE), plan.applied(TARGET_RETURN)
    d = plan.dealer
    return BlockOut(
        dealer_id=d.id, dealer_name=d.name, short_code=d.short_code or "", contact_number=d.contact_number or "",
        method=plan.method, metal_basis=plan.basis, method_label=method_label(plan.method, plan.basis), items=items,
        total_pcs=sum(p.qty for p in plan.items),
        gross_wt=w3(sum((p.figures.gross_wt for p in plan.items), _ZERO)),
        net_wt=w3(sum((p.net_wt for p in plan.items), _ZERO)),
        pure_wt=w3(sum((p.figures.pure_wt for p in plan.items), _ZERO)),
        purchase_value=money(sum((p.figures.purchase_value or _ZERO for p in plan.items), _ZERO)),
        mc_total=money(sum((p.figures.mc_amount for p in plan.items), _ZERO)),
        default_amount=plan.default_amount, settle_amount=plan.settle_amount, amount_reason=plan.amount_reason,
        settle_metal=plan.settle_metal, ledger_value=plan.ledger[0], ledger_metal=plan.ledger[1],
        applications=[ApplicationOut(**{k: a[k] for k in ("target", "purchase_id", "ref", "value", "metal")})
                      for a in plan.applications],
        applied_value=applied[0], applied_metal=applied[1], due_value=due[0], due_metal=due[1],
        balance_before_value=plan.balance_before[0], balance_before_metal=plan.balance_before[1],
        balance_after_value=plan.balance_after[0], balance_after_metal=plan.balance_after[1],
        remark=plan.remark, warnings=plan.warnings)


async def _plan_all(session: AsyncSession, blocks, *, ret: PurchaseReturn | None = None,
                    prev_items: list[PurchaseReturnItem] = ()) -> list[BlockPlan]:
    errors: dict[str, str] = {}
    plans: list[BlockPlan] = []
    seen: set[int] = set()
    for n, block in enumerate(blocks):
        prefix = f"dealers.{n}" if ret is None else "return"
        dealer = await _dealer(session, block.dealer_id)
        if dealer is None:
            errors[f"{prefix}.dealer_id"] = "Dealer not found."
            continue
        plan = await plan_block(session, block, dealer=dealer, errors=errors, prefix=prefix, ret=ret,
                                prev_items=prev_items, seen_products=seen)
        if plan is not None:
            plans.append(plan)
    raise_field_errors(errors, "Cannot save the return: ")
    return plans


async def preview(session: AsyncSession, blocks, *, return_id: int | None = None) -> list[BlockOut]:
    """Check and calculate without saving (nothing is locked or written)."""
    ret, prev = None, []
    if return_id is not None:
        ret = await _load(session, return_id)
        prev = await _current_items(session, ret)
        if len(blocks) != 1 or blocks[0].dealer_id != ret.dealer_id:
            raise ValidationError(f"Purchase Return {ret.return_no} belongs to {ret.dealer.name}; its dealer cannot "
                                  "change.")
        await gst_imports.guard(session, "purchase_return", ret.id)
    return [_block_out(p) for p in await _plan_all(session, blocks, ret=ret, prev_items=prev)]


# ------------------------------------------------------------------ writing
async def _set_status(session: AsyncSession, product_ids, frm: str, to: str, *, actor: int, return_no: str) -> None:
    """Compare-and-set the status of pieces; refuses (whole save rolls back) if any piece
    changed in the meantime."""
    ids = sorted(set(product_ids))
    if not ids:
        return
    res = await session.execute(
        update(Product).where(Product.id.in_(ids), Product.status == frm, Product.is_deleted.is_(False))
        .values(status=to, updated_by=actor).execution_options(synchronize_session=False))
    if res.rowcount != len(ids):
        raise ConflictError("Some pieces changed while the return was being saved (sold, edited or returned at the "
                            "same moment). Nothing was saved: reload and try again.")
    if to == STATUS_RETURNED:
        await reservations.refuse_reserved(session, ids)
    tags = dict((await session.execute(select(Product.id, Product.tag_number).where(Product.id.in_(ids)))).all())
    for pid in ids:
        await record_audit(session, actor_user_id=actor, action="returned" if to == STATUS_RETURNED else
                           "return_restored", entity_type="product", entity_id=pid,
                           before={"status": frm}, after={"status": to, "tag": tags.get(pid), "return_no": return_no})


async def _open_entries(session: AsyncSession, return_id: int) -> list[ledger.DealerLedgerEntry]:
    entries = list((await session.execute(
        select(ledger.DealerLedgerEntry)
        .where(ledger.DealerLedgerEntry.source_type == SOURCE, ledger.DealerLedgerEntry.source_id == return_id)
        .order_by(ledger.DealerLedgerEntry.id))).scalars())
    return ledger._open(entries)


async def _reverse(session: AsyncSession, ret: PurchaseReturn, operation: str, actor: int, version: int) -> list[int]:
    new = [ledger.DealerLedgerEntry(
        dealer_id=e.dealer_id, entry_date=business_today(), source_type=SOURCE, source_id=ret.id,
        source_ref=ret.return_no, operation=operation, amendment_no=version,
        value=-money(e.value), metal=-Decimal(e.metal), reverses_id=e.id,
        narration=f"Reversal of {e.operation} entry #{e.id} ({ret.return_no})", created_by=actor,
    ) for e in await _open_entries(session, ret.id)]
    session.add_all(new)
    await session.flush()
    return [e.id for e in new]


def _set_header(ret: PurchaseReturn, plan: BlockPlan) -> None:
    out = _block_out(plan)
    ret.method, ret.metal_basis = plan.method, plan.basis
    ret.total_pcs, ret.gross_wt, ret.net_wt, ret.pure_wt = out.total_pcs, out.gross_wt, out.net_wt, out.pure_wt
    ret.purchase_value, ret.mc_total = out.purchase_value, out.mc_total
    ret.default_amount, ret.settle_amount, ret.amount_reason = plan.default_amount, plan.settle_amount, plan.amount_reason
    ret.settle_metal = plan.settle_metal
    ret.ledger_value, ret.ledger_metal = plan.ledger
    ret.applied_value, ret.applied_metal = out.applied_value, out.applied_metal
    ret.due_value, ret.due_metal = out.due_value, out.due_metal
    ret.balance_before_value, ret.balance_before_metal = plan.balance_before
    ret.balance_after_value, ret.balance_after_metal = plan.balance_after
    ret.remark = plan.remark


async def _write_version(session: AsyncSession, ret: PurchaseReturn, plan: BlockPlan, operation: str,
                         actor: int) -> list[int]:
    """Item, application and ledger rows of the return's current version."""
    for p in plan.items:
        session.add(I(
            return_id=ret.id, version=ret.version, is_current=True, line_no=p.line_no, kind=p.kind,
            product_id=p.product.id if p.product else None, purchase_id=p.purchase.id, purchase_item_id=p.line.id,
            qty=p.qty, seq_after_product_id=p.seq_after if p.kind == UNTAGGED else None, weighted=p.figures.weighted,
            gross_wt=p.figures.gross_wt, net_wt=p.net_wt, pure_wt=p.figures.pure_wt, mc_amount=p.figures.mc_amount,
            purchase_value=p.figures.purchase_value, cost_discrepancy=p.cost_discrepancy,
            settle_value=p.settle_value, debit_value=p.settle_value, debit_metal=p.debit_metal, snapshot=p.snapshot))
    label = method_label(plan.method, plan.basis)
    entry_ids = []
    for a in plan.applications:
        what = (f"goods of {a['ref']} returned" if a["target"] == TARGET_PURCHASE else "owed by the dealer")
        entry = ledger.DealerLedgerEntry(
            dealer_id=ret.dealer_id, entry_date=ret.return_date, source_type=SOURCE, source_id=ret.id,
            source_ref=ret.return_no, operation=operation, amendment_no=ret.version,
            value=money(-a["value"]), metal=w3(-a["metal"]),
            narration=f"Purchase Return {ret.return_no}: {what} ({label})", created_by=actor)
        session.add(entry)
        await session.flush()
        entry_ids.append(entry.id)
        session.add(P(return_id=ret.id, version=ret.version, target=a["target"], purchase_id=a["purchase_id"],
                      value=a["value"], metal=a["metal"], ledger_entry_id=entry.id))
    await session.flush()
    return entry_ids


def _summary(plan: BlockPlan) -> dict:
    out = _block_out(plan)
    return {
        "method": plan.method, "metal_basis": plan.basis, "settle_amount": str(plan.settle_amount),
        "default_amount": str(plan.default_amount), "amount_reason": plan.amount_reason,
        "settle_metal": str(plan.settle_metal), "ledger_value": str(out.ledger_value),
        "ledger_metal": str(out.ledger_metal), "applied_value": str(out.applied_value),
        "applied_metal": str(out.applied_metal), "due_value": str(out.due_value), "due_metal": str(out.due_metal),
        "items": [{"kind": i.kind, "tag": i.snapshot.get("tag_number"), "receipt_no": i.snapshot.get("receipt_no"),
                   "line_no": i.snapshot.get("line_no"), "qty": i.qty, "gross_wt": str(i.gross_wt),
                   "purchase_value": None if i.purchase_value is None else str(i.purchase_value),
                   "settle_value": str(i.settle_value), "debit_metal": str(i.debit_metal)} for i in out.items],
    }


async def _recalc_lines(session: AsyncSession, line_ids, *, actor: int, return_no: str) -> None:
    """Re-sequence the in-stock pieces of lines whose untagged returns changed or whose pieces
    came back in stock (the existing, audited costing rule; sold or returned pieces keep their
    values)."""
    for line in (await _lines(session, line_ids)).values():
        await costing.recalc_line(session, line, actor=actor, action="purchase_value_recalc",
                                  context={"purchase_return": return_no})


# ------------------------------------------------------------------ idempotency
_KEY_RE = re.compile(r"^[A-Za-z0-9_\-:.]{8,128}$")


class IdempotencyConflictError(ConflictError):
    code = "idempotency_conflict"


def _idem_key(key: str | None) -> str:
    key = (key or "").strip()
    if not key:
        raise ValidationError("An Idempotency-Key header is required: generate one per new submission and send the "
                              "same key again only when retrying that save.")
    if not _KEY_RE.match(key):
        raise ValidationError("Idempotency-Key must be 8-128 characters: letters, digits, '-', '_', ':' or '.'.")
    return key


def _hash(body: ReturnCreate) -> str:
    canonical = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> int | None:
    batch = (await session.execute(select(PurchaseReturnBatch).where(PurchaseReturnBatch.idempotency_key == key)
                                   .execution_options(populate_existing=True))).scalar_one_or_none()
    if batch is None:
        return None
    if batch.created_by != actor or batch.request_hash != req_hash:
        raise IdempotencyConflictError("This request key was already used for a different submission. Nothing was "
                                       "saved by this request.", details={"saved": False})
    return batch.id


class _Replayed(Exception):
    def __init__(self, batch_id: int):
        self.batch_id = batch_id


# ------------------------------------------------------------------ create / edit / cancel
async def create(session: AsyncSession, body: ReturnCreate, actor: int, branch_id: int, *,
                 idempotency_key: str | None) -> tuple[int, bool]:
    """Save one submission once per key: one return per dealer. Returns (batch id, replayed)."""
    key = _idem_key(idempotency_key)
    req_hash = _hash(body)
    done = await _replay(session, key, req_hash, actor)
    if done is not None:
        return done, True
    try:
        return await _create(session, body, actor, branch_id, key, req_hash), False
    except _Replayed as r:
        await session.rollback()
        return r.batch_id, True
    except IntegrityError:
        await session.rollback()     # a concurrent request with the same key committed first
        done = await _replay(session, key, req_hash, actor)
        if done is not None:
            return done, True
        raise


async def _create(session: AsyncSession, body: ReturnCreate, actor: int, branch_id: int, key: str,
                  req_hash: str) -> int:
    pids = await _purchase_ids_of(session, [i for b in body.dealers for i in b.items])
    for pid in sorted(pids):
        await lock_row(session, Purchase, pid, "updated_at")
    await lock_row(session, Branch, branch_id, "code")
    for did in sorted({b.dealer_id for b in body.dealers}):
        if await _dealer(session, did) is not None:
            await lock_row(session, Dealer, did, "updated_at")
    done = await _replay(session, key, req_hash, actor)          # re-checked under the locks
    if done is not None:
        raise _Replayed(done)
    plans = await _plan_all(session, body.dealers)
    day = business_today()                                       # D9: never back-dated
    batch = PurchaseReturnBatch(idempotency_key=key, request_hash=req_hash, created_by=actor)
    session.add(batch)
    await session.flush()
    for plan in plans:
        return_no = await numbers.issue(session, numbers.PURCHASE_RETURN, day, branch_id, short_code=plan.dealer.short_code)
        ret = R(return_no=return_no, batch_id=batch.id,
                branch_id=branch_id, dealer_id=plan.dealer.id, return_date=day, status=ACTIVE, version=1,
                reason=body.reason, method=plan.method, document=_dealer_document(plan.dealer, await print_settings.place(session, branch_id)),
                created_by=actor, updated_by=actor)
        _set_header(ret, plan)
        session.add(ret)
        await session.flush()
        entries = await _write_version(session, ret, plan, OP_POST, actor)
        await _set_status(session, [p.product.id for p in plan.items if p.product], STATUS_IN_STOCK, STATUS_RETURNED,
                          actor=actor, return_no=ret.return_no)
        await record_audit(session, actor_user_id=actor, action="create", entity_type=ENTITY, entity_id=ret.id,
                           after={"return_no": ret.return_no, "version": 1, "batch_id": batch.id,
                                  "return_date": day.isoformat(), "reason": body.reason, **_summary(plan),
                                  "ledger_entries": entries})
    await session.commit()
    return batch.id


async def _load(session: AsyncSession, return_id: int) -> PurchaseReturn:
    ret = (await session.execute(select(R).where(R.id == return_id, R.is_deleted.is_(False))
                                 .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if ret is None:
        raise NotFoundError("Purchase Return not found")
    return ret


def _ensure_current(ret: PurchaseReturn, version: int, action: str) -> None:
    if ret.status == CANCELLED:
        raise ConflictError(f"Purchase Return {ret.return_no} is cancelled. A cancelled return cannot be "
                            f"{'cancelled again' if action == 'cancel' else 'edited'}.")
    if ret.version != version:
        raise ConflictError(f"Purchase Return {ret.return_no} was changed by someone else (now version {ret.version}). "
                            "Reload it and try again. Nothing was saved.", details={"version": ret.version})


async def _current_items(session: AsyncSession, ret: PurchaseReturn) -> list[PurchaseReturnItem]:
    return list((await session.execute(select(I).where(I.return_id == ret.id, I.version == ret.version)
                                       .order_by(I.line_no))).scalars())


async def _current_applications(session: AsyncSession, ret: PurchaseReturn) -> list[PurchaseReturnApplication]:
    """Of the goods. The GST of the dealer's credit notes is shown beside them."""
    return list((await session.execute(select(P).where(P.return_id == ret.id, P.version == ret.version, P.credit_note_id.is_(None))
                                       .order_by(P.id))).scalars())


async def _lock_for_change(session: AsyncSession, ret: PurchaseReturn, extra_items=()) -> None:
    """Lock order: purchases (ascending) -> this note -> its dealer."""
    pids = {it.purchase_id for it in await _current_items(session, ret)} | await _purchase_ids_of(session, extra_items)
    for pid in sorted(pids):
        await lock_row(session, Purchase, pid, "updated_at")
    await lock_row(session, R, ret.id)
    await lock_row(session, Dealer, ret.dealer_id, "updated_at")


async def _settled_blocker(session: AsyncSession, ret: PurchaseReturn, what: str) -> None:
    nos = await dt_guards.return_txn_nos(session, ret.id)
    if nos:
        raise ConflictError(
            f"Purchase Return {ret.return_no} is partly or fully settled by Dealer Transaction {', '.join(nos)}, so "
            f"{what}. Edit or cancel those settlements first (only the remark can change meanwhile).",
            details={"transactions": ", ".join(nos)})


async def amend(session: AsyncSession, return_id: int, body: ReturnAmend, actor: int) -> int:
    """A new version (dealer and Return ID locked): reversal of the open entries + new entries."""
    ret = await _load(session, return_id)
    _ensure_current(ret, body.version, "edit")
    await _lock_for_change(session, ret, body.items)
    ret = await _load(session, return_id)                        # re-read under the locks
    _ensure_current(ret, body.version, "edit")
    await gst_imports.guard(session, "purchase_return", ret.id)   # GST Phase 1A: reported or unclassified import
    prev = await _current_items(session, ret)
    same_items = sorted(_item_key(it) for it in prev) == sorted(_request_key(i) for i in body.items)
    # None = the default amount (unchanged items keep the saved default).
    requested_amount = (money(body.settle_amount) if body.settle_amount is not None
                        else money(ret.default_amount) if body.method in (VALUE, METAL_VALUE) else money(0))
    same_money = (body.method == ret.method and (body.metal_basis if body.method == METAL_VALUE else None)
                  == ret.metal_basis and requested_amount == money(ret.settle_amount))
    if same_items and same_money:
        custom = money(ret.settle_amount) != money(ret.default_amount)
        new_reason = (body.amount_reason or "").strip()
        text_changed = (body.remark or "") != (ret.remark or "") or (custom and new_reason != (ret.amount_reason or ""))
        if not text_changed:
            raise ValidationError("Nothing to save: no part of the return was changed.")
        if custom and len(new_reason) < 5:
            raise ValidationError("Enter the reason the agreed amount differs from the default (at least 5 "
                                  "characters).", details={"field_errors": {"return.amount_reason": "required"}})
        # Text only (no accounting or inventory effect): allowed even while settled; no new version.
        before = {"remark": ret.remark, "amount_reason": ret.amount_reason}
        ret.remark = body.remark or ""
        if custom:
            ret.amount_reason = new_reason
        ret.updated_by = actor
        await record_audit(session, actor_user_id=actor, action="amend_text", entity_type=ENTITY, entity_id=ret.id,
                           before=before, after={"return_no": ret.return_no, "version": ret.version,
                                                 "remark": ret.remark, "amount_reason": ret.amount_reason,
                                                 "reason": body.reason})
        await session.commit()
        return ret.id
    await _settled_blocker(session, ret, "its items, method and amounts cannot change")
    await credit_notes.guard_change(session, ret)
    block = _AsBlock(ret.dealer_id, body)
    plan = (await _plan_all(session, [block], ret=ret, prev_items=prev))[0]
    before = {"version": ret.version, **{k: str(getattr(ret, k)) for k in (
        "method", "metal_basis", "settle_amount", "settle_metal", "ledger_value", "ledger_metal")}}
    new_version = ret.version + 1
    reversed_ids = await _reverse(session, ret, OP_AMEND_REVERSAL, actor, new_version)
    await session.execute(update(I).where(I.return_id == ret.id).values(is_current=False)
                          .execution_options(synchronize_session=False))
    await session.flush()
    old_products = {it.product_id for it in prev if it.product_id}
    new_products = {p.product.id for p in plan.items if p.product}
    await _set_status(session, old_products - new_products, STATUS_RETURNED, STATUS_IN_STOCK, actor=actor,
                      return_no=ret.return_no)
    await _set_status(session, new_products - old_products, STATUS_IN_STOCK, STATUS_RETURNED, actor=actor,
                      return_no=ret.return_no)
    ret.version = new_version
    _set_header(ret, plan)
    ret.updated_by = actor
    entries = await _write_version(session, ret, plan, OP_AMEND, actor)
    kept = {_item_key(it) for it in prev} & {_key(p.kind, p.product.id if p.product else None,
                                                  p.line.id if p.kind == UNTAGGED else 0,
                                                  p.qty if p.kind == UNTAGGED else 0,
                                                  p.figures.gross_wt if p.kind == UNTAGGED else 0)
                                             for p in plan.items}
    changed_lines = {it.purchase_item_id for it in prev if it.kind == UNTAGGED and _item_key(it) not in kept}
    # Pieces back in stock take their place in the line's current sequence (D5).
    changed_lines |= {it.purchase_item_id for it in prev if it.product_id in old_products - new_products}
    if changed_lines:
        await _recalc_lines(session, changed_lines, actor=actor, return_no=ret.return_no)
    await record_audit(session, actor_user_id=actor, action="amend", entity_type=ENTITY, entity_id=ret.id,
                       before=before, after={"return_no": ret.return_no, "version": new_version, **_summary(plan),
                                             "reason": body.reason, "reversed_entries": reversed_ids,
                                             "ledger_entries": entries})
    await session.commit()
    return ret.id


@dataclass
class _AsBlock:
    """An edit body seen as the dealer block of its (fixed) dealer."""
    dealer_id: int
    body: ReturnAmend

    def __getattr__(self, name):
        return getattr(self.body, name)


async def cancel(session: AsyncSession, return_id: int, body: ReturnCancel, actor: int) -> int:
    ret = await _load(session, return_id)
    _ensure_current(ret, body.version, "cancel")
    await _lock_for_change(session, ret)
    ret = await _load(session, return_id)
    _ensure_current(ret, body.version, "cancel")
    await gst_imports.guard(session, "purchase_return", ret.id)
    await _settled_blocker(session, ret, "it cannot be cancelled")
    await credit_notes.guard_change(session, ret)
    prev = await _current_items(session, ret)
    reversed_ids = await _reverse(session, ret, OP_CANCEL_REVERSAL, actor, ret.version)
    await session.execute(update(I).where(I.return_id == ret.id).values(is_current=False)
                          .execution_options(synchronize_session=False))
    await session.flush()
    await _set_status(session, [it.product_id for it in prev if it.product_id], STATUS_RETURNED, STATUS_IN_STOCK,
                      actor=actor, return_no=ret.return_no)
    ret.status = CANCELLED
    ret.cancel_reason = body.reason
    ret.cancelled_at = dt.datetime.now(dt.timezone.utc)
    ret.cancelled_by = actor
    ret.updated_by = actor
    # Untagged goods leave the sequence and restored pieces take their place in it again (D5).
    lines = {it.purchase_item_id for it in prev}
    if lines:
        await _recalc_lines(session, lines, actor=actor, return_no=ret.return_no)
    await record_audit(session, actor_user_id=actor, action="cancel", entity_type=ENTITY, entity_id=ret.id,
                       before={"status": ACTIVE}, after={"return_no": ret.return_no, "status": CANCELLED,
                                                         "reason": body.reason, "reversed_entries": reversed_ids})
    await session.commit()
    return ret.id


# ------------------------------------------------------------------ Dealer Transaction settlements
async def refresh_settled(session: AsyncSession, return_ids, *, actor: int, txn_no: str, action: str) -> list[dict]:
    """Recompute what active Receives settle of each note (the caller holds the note locks).
    Raises ConflictError (whole save rolls back) if a note would be settled beyond what it owes."""
    ids = sorted({i for i in return_ids if i})
    if not ids:
        return []
    await session.flush()
    rows = dict(((rid, (money(v), w3(m))) for rid, v, m in (await session.execute(
        select(A.purchase_return_id, func.coalesce(func.sum(A.value_by_money + A.value_by_metal + A.value_by_gst), 0),
               func.coalesce(func.sum(A.metal_by_metal + A.metal_by_money), 0))
        .join(DealerTransaction, active_join())
        .where(A.target == DT_RETURN, A.purchase_return_id.in_(ids))
        .group_by(A.purchase_return_id))).all()))
    changes = []
    for rid in ids:
        ret = await _load(session, rid)
        value, metal = rows.get(rid, (money(0), _W0))
        if value > money(ret.due_value) or metal > w3(ret.due_metal):
            raise ConflictError(f"Purchase Return {ret.return_no} would be settled by more than the dealer owes on it. "
                                "Nothing was saved.")
        before = {"dealer_settled_value": str(money(ret.dealer_settled_value)),
                  "dealer_settled_metal": str(w3(ret.dealer_settled_metal))}
        ret.dealer_settled_value, ret.dealer_settled_metal = value, metal
        after = {"dealer_settled_value": str(value), "dealer_settled_metal": str(metal)}
        if after != before:
            await record_audit(session, actor_user_id=actor, action="dealer_settlement", entity_type=ENTITY,
                               entity_id=rid, before=before,
                               after={**after, "return_no": ret.return_no, "txn_no": txn_no, "by": action})
            changes.append({"purchase_return_id": rid, "return_no": ret.return_no, **after})
    await session.flush()
    return changes


# ------------------------------------------------------------------ purchase safeguards
async def guard_purchase_amendment(session: AsyncSession, purchase: Purchase, changes, *, dealer_before,
                                   model_before) -> None:
    """While an active return holds goods of this purchase: no dealer or Business Model change,
    and nothing but the remark may change on the lines involved (their quantities, weights,
    purity, rates, MC, wastage, tax and classification are what the return is based on)."""
    if purchase.dealer_id != dealer_before:
        await credit_notes.guard_purchase(session, purchase, "its dealer cannot change")
    held = await queries.returned_line_ids(session, purchase.id)
    if not held:
        return
    nos = ", ".join(sorted({no for v in held.values() for no in v}))
    ref = purchase.receipt_no or f"#{purchase.id}"
    if purchase.dealer_id != dealer_before or purchase.business_model != model_before:
        raise ConflictError(f"Purchase {ref} has goods on Purchase Return {nos}, so its dealer and Business Model "
                            "cannot change. Edit or cancel the return first.", details={"purchase_returns": nos})
    for c in changes:
        item = getattr(c, "item", None)
        if item is None or item.id not in held or getattr(c, "field", "") == "remark":
            continue
        raise ConflictError(f"Purchase {ref} line {item.line_no} has goods on Purchase Return "
                            f"{', '.join(held[item.id])}: only its remark can change while the return stands. "
                            "Edit or cancel the return first.", details={"purchase_returns": ", ".join(held[item.id])})


async def guard_purchase_cancel(session: AsyncSession, purchase: Purchase) -> None:
    await credit_notes.guard_purchase(session, purchase, "it cannot be cancelled")
    nos = await queries.return_nos_for_purchase(session, purchase.id)
    if nos:
        raise ConflictError(f"Purchase {purchase.receipt_no or purchase.id} has goods on Purchase Return "
                            f"{', '.join(nos)}. Cancel those returns before cancelling the purchase.",
                            details={"purchase_returns": ", ".join(nos)})


# ------------------------------------------------------------------ eligibility (scan / lot)
def _piece_out(p: Product, line: PurchaseItem, purchase: Purchase) -> PieceOut:
    d = purchase.dealer
    return PieceOut(
        product_id=p.id, tag_number=p.tag_number, status=p.status, dealer_id=purchase.dealer_id,
        dealer_name=d.name if d else "", short_code=(d.short_code or "") if d else "", purchase_id=purchase.id,
        receipt_no=purchase.receipt_no or "", purchase_date=purchase.transaction_date, purchase_item_id=line.id,
        line_no=line.line_no, transaction_type=p.transaction_type or line.transaction_type or "",
        weighted=Decimal(p.gross_wt or 0) > 0, category=p.category.name if p.category else "",
        subcategory=p.subcategory.name if p.subcategory else "",
        purity=p.purity.value if p.purity else line.purity, gross_wt=w3(p.gross_wt), net_wt=w3(p.net_wt),
        pure_wt=w3(p.pure_wt), wastage=Decimal(p.wastage or 0), wst_type=p.wastage_type or "", mc=money(p.mc),
        mc_type=p.mc_type or "", mc_amount=money(p.net_mc), purchase_rate=money(p.purchase_rate),
        piece_rate=money(p.pcs_rate), purchase_value=None if p.purchase_value is None else money(p.purchase_value))


async def piece_for_tag(session: AsyncSession, tag: str) -> PieceOut:
    """A scanned Tag Number: the piece and why it can or cannot be returned (422)."""
    tag = (tag or "").strip()
    p = (await session.execute(select(Product).where(func.lower(Product.tag_number) == tag.lower())
                               .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    p = await branches.known(session, p)
    if p is None or p.is_deleted:
        raise NotFoundError(f"No piece with Tag Number '{tag}' (it may have been voided).")
    if p.status != STATUS_IN_STOCK:
        on = await queries.active_return_for_product(session, p.id)
        state = (f"already on Purchase Return {on}" if on else
                 {SOLD: "sold"}.get(p.status, p.status.replace("_", " ")))
        raise ValidationError(f"Tag {p.tag_number} is {state}; only pieces in stock can be returned.")
    if name := await branches.elsewhere(session, p.branch_id):
        raise ValidationError(f"Tag {p.tag_number} is at {name}; it is returned from there.")
    if p.old_silver_line_id is not None:
        raise ValidationError(f"Tag {p.tag_number} was retagged from exchange old silver (Old Silver Receipt "
                              f"{p.receipt_number}); it has no dealer and cannot be returned.")
    if p.order_item_id is not None:
        raise ValidationError(f"Tag {p.tag_number} was acquired directly for Product Order {p.receipt_number}; it has "
                              "no purchase and cannot be returned.")
    held = (await reservations.reserved_for(session, [p.id])).get(p.id)
    if held is not None:
        raise ValidationError(reservations.reserved_message(p.tag_number, held[1]))
    if not p.purchase_item_id:
        raise ValidationError(f"Tag {p.tag_number} was entered directly (Non-Tag Entry) and has no purchase; it cannot "
                              "be returned to a dealer.")
    line = (await _lines(session, [p.purchase_item_id]))[p.purchase_item_id]
    purchase = (await _purchases(session, [line.purchase_id]))[line.purchase_id]
    if purchase.status != STATUS_POSTED:
        raise ValidationError(f"Tag {p.tag_number}: its purchase {purchase.receipt_no} is not posted.")
    if not purchase.dealer_id:
        raise ValidationError(f"Tag {p.tag_number}: its purchase has no dealer.")
    return _piece_out(p, line, purchase)


async def lot(session: AsyncSession, receipt_no: str, *, return_id: int | None = None) -> LotOut:
    """A purchase's lines: what is tagged, sold, returned, pending, the eligible pieces and the
    cost reconciliation. ``return_id``: as an edit of that return (its own goods available)."""
    key = (receipt_no or "").strip().lower()
    purchase = (await session.execute(
        select(Purchase).options(selectinload(Purchase.items))
        .where(or_(func.lower(Purchase.receipt_no) == key, func.lower(Purchase.original_receipt_no) == key),
               Purchase.is_deleted.is_(False)).execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if purchase is not None and not await balances.holding(session, [purchase.id], await branches.own(session)):
        purchase = await branches.known(session, purchase)
    if purchase is None:
        raise NotFoundError(f"No purchase found for Purchase ID '{receipt_no}'")
    if purchase.status != STATUS_POSTED:
        raise ValidationError(f"Purchase {purchase.receipt_no} is {purchase.status}; only posted purchases can be "
                              "returned.")
    if not purchase.dealer_id:
        raise ValidationError(f"Purchase {purchase.receipt_no} has no dealer.")
    lines = [ln for ln in purchase.items if not ln.is_deleted]
    here = await branches.current_id(session)
    use = await lots.line_use(session, lines, branch_id=here, exclude_return_id=return_id)
    own = set()
    if return_id is not None:
        own = {it.product_id for it in (await session.execute(
            select(I).where(I.return_id == return_id, I.is_current.is_(True)))).scalars() if it.product_id}
    out_lines = []
    for ln in lines:
        pieces = list((await session.execute(
            select(Product).where(Product.purchase_item_id == ln.id, Product.is_deleted.is_(False))
            .order_by(Product.id))).unique().scalars())
        consumers = await queries.untagged_consumers(session, ln.id)
        returned_pv = [pv for *_, pv in consumers]                 # returned to the dealer, or lost on the way
        tagged_known = all(p.purchase_value is not None for p in pieces)
        tagged_value = money(sum((money(p.purchase_value) for p in pieces if p.purchase_value is not None), _ZERO))
        untagged_value = money(sum((money(v) for v in returned_pv if v is not None), _ZERO))
        known = tagged_known and all(v is not None for v in returned_pv)
        u = use[ln.id]
        eligible = [p for p in pieces if p.branch_id == here and (p.status == STATUS_IN_STOCK or p.id in own)]
        out_lines.append(LotLineOut(
            purchase_item_id=ln.id, line_no=ln.line_no, transaction_type=ln.transaction_type or "",
            weighted=lots.is_weight_line(ln), category=ln.category.name if ln.category else "",
            subcategory=ln.subcategory.name if ln.subcategory else "", purity=ln.purity, pcs=int(ln.pcs or 0),
            gross_wt=w3(ln.gross_wt), net_wt=w3(ln.net_wt), pure_wt=w3(ln.pure_wt), mc_amount=money(ln.mc_amt),
            sub_total=money(ln.sub_total), rate_per_gram=money(ln.rate_per_gram), piece_rate=money(ln.piece_rate),
            wastage=Decimal(ln.wastage or 0), wst_type=ln.wst_type or "", tagged_qty=u.tagged_qty,
            tagged_g_wt=u.tagged_g, sold_qty=sum(1 for p in pieces if p.status == SOLD),
            returned_tagged_qty=sum(1 for p in pieces if p.status == STATUS_RETURNED and p.id not in own),
            other_qty=sum(1 for p in pieces if p.status not in (STATUS_IN_STOCK, SOLD, STATUS_RETURNED)),
            returned_untagged_qty=u.returned_qty, returned_untagged_g_wt=u.returned_g,
            pending_qty=max(u.pending_qty, 0), pending_g_wt=max(u.pending_g, _W0),
            tagged_value=tagged_value if tagged_known else None,
            untagged_returned_value=untagged_value if all(v is not None for v in returned_pv) else None,
            unallocated_value=money(Decimal(ln.sub_total or 0) - tagged_value - untagged_value) if known else None,
            pieces=[_piece_out(p, ln, purchase) for p in eligible]))
    d = purchase.dealer
    return LotOut(purchase_id=purchase.id, receipt_no=purchase.receipt_no or "", purchase_date=purchase.transaction_date,
                  dealer_id=purchase.dealer_id, dealer_name=d.name if d else "",
                  short_code=(d.short_code or "") if d else "", lines=out_lines)


# ------------------------------------------------------------------ reading
async def _names(session: AsyncSession, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (await session.execute(select(User.id, User.full_name, User.username).where(User.id.in_(ids)))).all()
    return {r.id: (r.full_name or r.username) for r in rows}


async def detail(session: AsyncSession, return_id: int) -> ReturnDetail:
    ret = await _load(session, return_id)
    items = await _current_items(session, ret)
    apps = await _current_applications(session, ret)
    refs = {pid: no for pid, no in (await session.execute(select(Purchase.id, Purchase.receipt_no).where(
        Purchase.id.in_([a.purchase_id for a in apps if a.purchase_id] or [0])))).all()}
    logs = list((await session.execute(select(AuditLog).where(AuditLog.entity_type == ENTITY,
                                                              AuditLog.entity_id == ret.id).order_by(AuditLog.id))).scalars())
    names = await _names(session, {log.actor_user_id for log in logs} | {ret.created_by})
    batch_ids = list((await session.execute(select(R.id).where(R.batch_id == ret.batch_id).order_by(R.id))).scalars())
    doc = ret.document or {}
    out_items = []
    for it in items:
        o = ItemOut.model_validate(it)
        o.default_amount = item_default_amount(ItemFigures(it.weighted, it.gross_wt, it.pure_wt, it.mc_amount,
                                                           it.purchase_value), ret.method)
        out_items.append(o)

    def _sum(target, attr):
        return sum((getattr(a, attr) for a in apps if a.target == target), _ZERO)

    return ReturnDetail(
        id=ret.id, return_no=ret.return_no, batch_id=ret.batch_id, return_date=ret.return_date, status=ret.status,
        version=ret.version, reason=ret.reason, document=doc, dealer_id=ret.dealer_id,
        dealer_name=doc.get("dealer_name") or ret.dealer.name, short_code=doc.get("short_code", ""),
        contact_number=doc.get("contact_number", ""), method=ret.method, metal_basis=ret.metal_basis,
        method_label=method_label(ret.method, ret.metal_basis), items=out_items, total_pcs=ret.total_pcs,
        gross_wt=w3(ret.gross_wt), net_wt=w3(ret.net_wt), pure_wt=w3(ret.pure_wt),
        purchase_value=money(ret.purchase_value), mc_total=money(ret.mc_total),
        default_amount=money(ret.default_amount), settle_amount=money(ret.settle_amount),
        amount_reason=ret.amount_reason or "", settle_metal=w3(ret.settle_metal), ledger_value=money(ret.ledger_value),
        ledger_metal=w3(ret.ledger_metal),
        applications=[ApplicationOut(target=a.target, purchase_id=a.purchase_id,
                                     ref=refs.get(a.purchase_id) or f"#{a.purchase_id}" if a.purchase_id else
                                     "Owed by the dealer", value=money(a.value), metal=w3(a.metal)) for a in apps],
        applied_value=money(_sum(TARGET_PURCHASE, "value")), applied_metal=w3(_sum(TARGET_PURCHASE, "metal")),
        due_value=money(ret.due_value), due_metal=w3(ret.due_metal),
        goods_due_value=money(_sum(TARGET_RETURN, "value")),
        balance_before_value=money(ret.balance_before_value), balance_before_metal=w3(ret.balance_before_metal),
        balance_after_value=money(ret.balance_after_value), balance_after_metal=w3(ret.balance_after_metal),
        remark=ret.remark or "", warnings=[f"{(it.snapshot or {}).get('receipt_no')} line {(it.snapshot or {}).get('line_no')}: "
                                          f"cost difference {money(it.cost_discrepancy):+,.2f} recorded"
                                          for it in items if it.cost_discrepancy],
        dealer_settled_value=money(ret.dealer_settled_value), dealer_settled_metal=w3(ret.dealer_settled_metal),
        settled_by=await dt_guards.return_txn_nos(session, ret.id), cancel_reason=ret.cancel_reason or "",
        cancelled_at=ret.cancelled_at, created_by_name=names.get(ret.created_by, ""), created_at=ret.created_at,
        batch_return_ids=batch_ids,
        history=[HistoryOut(action=log.action, created_at=log.created_at, actor_name=names.get(log.actor_user_id, ""),
                            reason=(log.after or {}).get("reason", "") if isinstance(log.after, dict) else "",
                            version=(log.after or {}).get("version") if isinstance(log.after, dict) else None)
                 for log in logs])


async def batch(session: AsyncSession, batch_id: int) -> BatchOut:
    ids = list((await session.execute(select(R.id).where(R.batch_id == batch_id, R.is_deleted.is_(False))
                                      .order_by(R.id))).scalars())
    if not ids:
        raise NotFoundError("Purchase Return submission not found")
    return BatchOut(batch_id=batch_id, returns=[await detail(session, i) for i in ids])


@dataclass
class ReturnFilters:
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    dealer_id: int | None = None
    short_code: str | None = None
    contact_number: str | None = None
    return_no: str | None = None
    receipt_no: str | None = None
    tag_number: str | None = None
    category_id: int | None = None
    subcategory_id: int | None = None
    method: str | None = None
    status: str | None = None

    def clauses(self, d) -> list:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValidationError(f"From date ({self.date_from:%d-%m-%Y}) is after To date ({self.date_to:%d-%m-%Y})",
                                  details={"date_from": "must be on or before To date"})
        out = []
        if self.date_from:
            out.append(R.return_date >= self.date_from)
        if self.date_to:
            out.append(R.return_date <= self.date_to)
        if self.dealer_id:
            out.append(R.dealer_id == self.dealer_id)
        for value, column in ((self.return_no, R.return_no), (self.short_code, d.short_code),
                              (self.contact_number, d.contact_number)):
            if value and value.strip():
                out.append(ilike(column, value))
        if self.method:
            out.append(R.method == self.method)
        if self.status:
            out.append(R.status == self.status)
        item = and_(I.return_id == R.id, I.version == R.version)
        if self.receipt_no and self.receipt_no.strip():
            out.append(exists(select(I.id).join(Purchase, Purchase.id == I.purchase_id)
                              .where(item, or_(ilike(Purchase.receipt_no, self.receipt_no),
                                               ilike(Purchase.original_receipt_no, self.receipt_no)))))
        if self.tag_number and self.tag_number.strip():
            out.append(exists(select(I.id).join(Product, Product.id == I.product_id)
                              .where(item, ilike(Product.tag_number, self.tag_number))))
        for value, pcol, lcol in ((self.category_id, Product.category_id, PurchaseItem.category_id),
                                  (self.subcategory_id, Product.subcategory_id, PurchaseItem.subcategory_id)):
            if value:
                out.append(exists(select(I.id).outerjoin(Product, Product.id == I.product_id)
                                  .join(PurchaseItem, PurchaseItem.id == I.purchase_item_id)
                                  .where(item, or_(pcol == value, and_(I.kind == UNTAGGED, lcol == value)))))
        return out


async def list_returns(session: AsyncSession, params: ListParams, panel: ReturnFilters):
    d = aliased(Dealer)
    stmt = select(R).join(d, R.dealer_id == d.id).where(R.is_deleted.is_(False), await branches.shown(session, R.branch_id),
                                                             *panel.clauses(d))
    stmt = apply_list_query(
        stmt, {"return_no": R.return_no, "return_date": R.return_date, "dealer": d.name, "status": R.status,
               "method": R.method, "short_code": d.short_code, "contact_number": d.contact_number,
               "settle_amount": R.settle_amount, "settle_metal": R.settle_metal},
        params, search_fields=["return_no", "dealer", "short_code", "contact_number"],
        default_sort=R.return_date.desc(), tiebreak=R.id, model=R,
        # Sort-only keys (owner 2026-12-20): money columns sort by value; Purchase ID(s) by the first one.
        sorts={"due": R.due_value, "ledger": R.ledger_value, "created_by_name": user_name_of(R.created_by),
               "receipt_nos": (select(func.min(Purchase.receipt_no)).select_from(I)
                               .join(Purchase, Purchase.id == I.purchase_id)
                               .where(I.return_id == R.id, I.version == R.version).correlate(R).scalar_subquery())})
    result = await paginate(session, stmt, params.page, params.page_size)
    rets = list(result.items)
    names = await _names(session, {r.created_by for r in rets})
    receipts_by: dict[int, list[str]] = {}
    if rets:
        rows = (await session.execute(
            select(I.return_id, Purchase.receipt_no).join(Purchase, Purchase.id == I.purchase_id)
            .join(R, and_(R.id == I.return_id, R.version == I.version))
            .where(I.return_id.in_([r.id for r in rets])).distinct())).all()
        for rid, no in rows:
            receipts_by.setdefault(rid, []).append(no or "")
    items = [ReturnListRow(
        id=r.id, return_no=r.return_no, return_date=r.return_date, dealer_id=r.dealer_id,
        dealer_name=(r.document or {}).get("dealer_name") or r.dealer.name,
        short_code=(r.document or {}).get("short_code", r.dealer.short_code or ""),
        contact_number=(r.document or {}).get("contact_number", r.dealer.contact_number or ""), status=r.status,
        version=r.version, method=r.method, metal_basis=r.metal_basis, method_label=method_label(r.method, r.metal_basis),
        total_pcs=r.total_pcs, gross_wt=w3(r.gross_wt), pure_wt=w3(r.pure_wt), purchase_value=money(r.purchase_value),
        settle_amount=money(r.settle_amount), settle_metal=w3(r.settle_metal), ledger_value=money(r.ledger_value),
        ledger_metal=w3(r.ledger_metal), due_value=money(r.due_value), due_metal=w3(r.due_metal),
        dealer_settled_value=money(r.dealer_settled_value), dealer_settled_metal=w3(r.dealer_settled_metal),
        receipt_nos=", ".join(sorted(set(receipts_by.get(r.id, [])))), remark=r.remark or "",
        created_by_name=names.get(r.created_by, "")) for r in rets]
    matching = stmt.with_only_columns(R.id).order_by(None)
    t = (await session.execute(select(
        func.count(), func.coalesce(func.sum(R.total_pcs), 0), func.coalesce(func.sum(R.gross_wt), 0),
        func.coalesce(func.sum(R.pure_wt), 0), func.coalesce(func.sum(R.purchase_value), 0),
        func.coalesce(func.sum(R.settle_amount), 0), func.coalesce(func.sum(R.settle_metal), 0),
        func.coalesce(func.sum(R.due_value), 0), func.coalesce(func.sum(R.due_metal), 0),
        func.coalesce(func.sum(R.dealer_settled_value), 0), func.coalesce(func.sum(R.dealer_settled_metal), 0))
        .where(R.id.in_(matching), R.status == ACTIVE))).one()
    summary = ReturnSummary(count=t[0], total_pcs=int(t[1]), gross_wt=w3(t[2]), pure_wt=w3(t[3]),
                            purchase_value=money(t[4]), settle_amount=money(t[5]), settle_metal=w3(t[6]),
                            due_value=money(t[7]), due_metal=w3(t[8]), outstanding_value=money(t[7] - t[9]),
                            outstanding_metal=w3(Decimal(t[8]) - Decimal(t[10])))
    return items, result.total, summary
