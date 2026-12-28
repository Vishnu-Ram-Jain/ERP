"""GST in the Profit & Loss (GST Phase 2, section 7): expenses without the GST that can be claimed, and what of the GST that
can never be claimed belongs to the period. ``itc.cost`` records each part once; this only reads it.

Each part belongs to one branch: an expense to the branch that paid it, a gift to the branch that gave it, goods lost on the way
to the branch that sent them, a sold piece to the branch of its bill, and anything else to the branch of the supplier's document."""
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.money import money
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.dealer_transactions.models import DealerTransaction
from app.modules.expenses.models import ACTIVE as EXP_ACTIVE
from app.modules.expenses.models import Expense, ExpenseCategory
from app.modules.gst.dealer_models import PurchaseReturnCreditNote
from app.modules.gst.document_models import GstPeriod
from app.modules.gst.return_models import GSTR3B, GstPeriodFiling
from app.modules.inventory.models import Product
from app.modules.itc.models import (
    ACTIVE,
    AMENDED,
    AT_EXPENSE,
    AT_GIFT,
    AT_LOST,
    AT_METAL,
    AT_OTHER,
    AT_SOLD,
    GIFT,
    ON_THE_BILL,
    OTHER,
    RECORDED,
    GstCostEntry,
    ItcDocument,
    ItcEntry,
    SupplierBill,
)
from app.modules.orders.models import ProductOrderAcquisition
from app.modules.purchase_returns.models import PurchaseReturn
from app.modules.purchases.models import Purchase
from app.modules.reports.schemas import GstCostRow
from app.modules.sales.models import Sale, SaleItem
from app.modules.schemes.models import GIFT_ISSUED, SchemeGiftIssue
from app.modules.transfers.models import StockTransfer, StockTransferEvent

C, D, E, G = GstCostEntry, ItcDocument, ItcEntry, SchemeGiftIssue
LOST = (AT_SOLD, AT_METAL, AT_OTHER)
IN_COST, NOT_RECOVERABLE, IN_GIFTS, IN_EXPENSES, INTEREST, IN_LOSS = (
    "in_cost", "not_recoverable", "gifts", "expenses", "interest", "transfer_loss")
_WHERE = {AT_SOLD: "Sold before it was known", AT_METAL: "Silver received", AT_OTHER: "No goods of it in the ERP"}


@dataclass
class Costs:
    expenses: list[tuple[dt.date, str, Decimal]] = field(default_factory=list)      # (day, category, amount)
    gifts: list[tuple[dt.date, Decimal]] = field(default_factory=list)
    lost: list[tuple[dt.date, Decimal]] = field(default_factory=list)
    transfer_loss: list[tuple[dt.date, Decimal]] = field(default_factory=list)      # goods lost on the way to a branch
    interest: list[tuple[dt.date, Decimal]] = field(default_factory=list)           # interest and late fee of filed returns
    rows: list[GstCostRow] = field(default_factory=list)


async def _interest(session: AsyncSession, out: Costs, date_from: dt.date, date_to: dt.date) -> None:
    """Interest and late fee as filed in a GSTR-3B, once, on the day it was filed: also when a balance on the portal paid them."""
    F = GstPeriodFiling
    for f, period in (await session.execute(select(F, GstPeriod.period).join(GstPeriod, GstPeriod.id == F.period_id).where(
            F.form == GSTR3B, F.filed_on >= date_from, F.filed_on <= date_to).order_by(F.filed_on, F.id))).all():
        tables = f.portal_totals.get("tables") or {}
        for key, name in (("interest", "Interest"), ("late_fee", "Late fee")):
            amount = money(sum((Decimal(v) for v in (tables.get(key) or {}).values()), Decimal("0")))
            if amount:
                out.interest.append((f.filed_on, amount))
                out.rows.append(GstCostRow(line=INTEREST, day=f.filed_on, amount=amount, about=f"{name} in the GSTR-3B of {period}",
                                           supplier="Government", doc_no=f.arn))


def _document_branch():
    """The branch of the supplier's document ``D``: a purchase, a silver entry, the dealer's note for one of them, or a bill."""
    def one(column, *where):
        return select(column).where(*where).correlate(D).scalar_subquery()
    N, B, A = PurchaseReturnCreditNote, SupplierBill, ProductOrderAcquisition
    return func.coalesce(
        one(Purchase.branch_id, Purchase.id == D.purchase_id),
        one(DealerTransaction.branch_id, DealerTransaction.id == D.dealer_transaction_id),
        one(PurchaseReturn.branch_id, PurchaseReturn.id == N.purchase_return_id, N.id == D.credit_note_id),
        one(Purchase.branch_id, Purchase.id == N.purchase_id, N.id == D.credit_note_id),
        one(Expense.branch_id, Expense.id == B.expense_id, B.id == D.supplier_bill_id),
        one(A.branch_id, A.id == B.acquisition_id, B.id == D.supplier_bill_id),
        one(func.min(Product.tagged_branch_id), Product.supplier_bill_id == D.supplier_bill_id),       # a Non-Tag Entry
        select(func.min(Branch.id)).scalar_subquery())


def _cost_branch():
    """The branch of one part of the GST in cost (module docstring)."""
    bill = (select(Sale.branch_id).join(SaleItem, SaleItem.sale_id == Sale.id)
            .where(SaleItem.product_id == C.product_id, Sale.bill_date <= C.entry_date).order_by(SaleItem.id.desc()).limit(1)
            .correlate(C).scalar_subquery())
    sender = (select(StockTransfer.from_branch_id).join(StockTransferEvent, StockTransferEvent.transfer_id == StockTransfer.id)
              .where(StockTransferEvent.id == C.transfer_event_id).correlate(C).scalar_subquery())
    return case((C.place == AT_EXPENSE, Expense.branch_id), (C.place == AT_GIFT, G.branch_id), (C.place == AT_LOST, sender),
                (C.place == AT_SOLD, func.coalesce(bill, _document_branch())), else_=_document_branch())


async def of(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> Costs:
    out = Costs()
    here = await branches.seen(session)
    # The amount paid, less the GST of its bill: that comes back as a cost only when it can never be claimed. Under reverse
    # charge the supplier is paid no GST, so there is nothing to take off.
    gst = func.coalesce(D.cgst + D.sgst + D.igst, 0)
    paid = (await session.execute(
        select(Expense.expense_date, ExpenseCategory.name, func.sum(Expense.amount), func.sum(gst))
        .join(ExpenseCategory, Expense.category_id == ExpenseCategory.id)
        .outerjoin(SupplierBill, and_(SupplierBill.expense_id == Expense.id, SupplierBill.status == ACTIVE))
        .outerjoin(D, and_(D.supplier_bill_id == SupplierBill.id, D.status == ACTIVE, D.route == OTHER))
        .where(Expense.status == EXP_ACTIVE, Expense.branch_id.in_(here), Expense.expense_date >= date_from, Expense.expense_date <= date_to)
        .group_by(Expense.expense_date, ExpenseCategory.name).order_by(Expense.expense_date, ExpenseCategory.name))).all()
    out.expenses = [(day, cat, money(money(amount) - money(tax))) for day, cat, amount, tax in paid]

    await _interest(session, out, date_from, date_to)
    # What the bill of an expense says belongs to the day of the expense, a gift to the day it was given; a later decision
    # to the day it was made.
    day = case((and_(C.place == AT_EXPENSE, E.cause.in_((ON_THE_BILL, RECORDED, AMENDED))), Expense.expense_date),
               (and_(C.place == AT_GIFT, E.cause == GIFT), G.issue_date), else_=C.entry_date).label("day")
    rows = (await session.execute(
        select(C.place, day, func.sum(C.amount), D.id, D.supplier_name, D.doc_no, D.source_ref, Product.tag_number, G.item,
               Expense.expense_no, ExpenseCategory.name)
        .join(D, C.document_id == D.id).outerjoin(E, C.itc_entry_id == E.id).outerjoin(G, C.gift_id == G.id)
        .outerjoin(Product, C.product_id == Product.id).outerjoin(Expense, C.expense_id == Expense.id)
        .outerjoin(ExpenseCategory, Expense.category_id == ExpenseCategory.id)
        .where(day >= date_from, day <= date_to, _cost_branch().in_(here),
               C.place.in_((*LOST, AT_LOST)) | and_(C.place == AT_GIFT, G.status == GIFT_ISSUED) | and_(C.place == AT_EXPENSE, Expense.status == EXP_ACTIVE))
        .group_by(C.place, day, D.id, D.supplier_name, D.doc_no, D.source_ref, Product.tag_number, G.item, Expense.expense_no,
                  ExpenseCategory.name).order_by(day, D.id, Product.tag_number))).all()
    for place, on, total, doc_id, supplier, doc_no, ref, tag, item, expense_no, category in rows:
        if not (amount := money(total)):
            continue
        on = on if isinstance(on, dt.date) else dt.date.fromisoformat(on)
        if place in LOST:
            line, about = NOT_RECOVERABLE, f"{tag}: {_WHERE[place]}" if tag else _WHERE[place]
            out.lost.append((on, amount))
        elif place == AT_LOST:
            line, about = IN_LOSS, f"{tag}: lost on the way to a branch" if tag else "Untagged goods lost on the way to a branch"
            out.transfer_loss.append((on, amount))
        elif place == AT_GIFT:
            line, about = IN_GIFTS, item
            out.gifts.append((on, amount))
        else:
            line, about = IN_EXPENSES, f"{expense_no} ({category})"
            out.expenses.append((on, category, amount))
        out.rows.append(GstCostRow(line=line, day=on, amount=amount, about=about, supplier=supplier, doc_no=doc_no or ref, document_id=doc_id))
    return out


async def sold(session: AsyncSession, known: list) -> list[GstCostRow]:
    """The pieces behind "GST in cost of goods sold"."""
    return [GstCostRow(line=IN_COST, day=day, amount=money(amount), about=f"{tag}: bill {no}", sale_id=sale)
            for day, amount, tag, no, sale in (await session.execute(
                select(Sale.bill_date, SaleItem.gst_cost, SaleItem.tag_number, Sale.bill_no, Sale.id)
                .join(Sale, SaleItem.sale_id == Sale.id).where(*known, SaleItem.is_active.is_(True), SaleItem.gst_cost != 0)
                .order_by(Sale.bill_date, Sale.id, SaleItem.line_no))).all()]
