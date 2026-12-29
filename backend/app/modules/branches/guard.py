"""Whose record an API address opens. ``auth.deps.get_current_user`` calls ``check`` for every address with an id in it.

* A record of two branches (a Stock Transfer, a Cash Transfer) belongs to both: ``branch`` then selects two rows, and each step checks its side.
* A record of a branch that is not the person's: the same answer as for an id that does not exist.
* Reading a record of another branch of the person: allowed (a print opens in a tab of its own).
* Changing it: only while working in its branch, so the numbers, money and goods it causes are booked there. ``anywhere`` names the
  few changes that belong to the branch where they are done; ``everyone`` those for people without the record's branch too.

``RECORDS`` names the addresses about records of one branch, ``SHARED`` those about what the whole instance shares. An
address in neither is refused, and ``tests/test_branch_guard.py`` fails for it.
"""
from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import Request
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.branches import service
from app.modules.branches.models import Branch
from app.modules.cash_book.models import CashBookEntry, CashCount, CashTransfer
from app.modules.dealer_transactions.models import DealerTransaction
from app.modules.expenses.models import Expense
from app.modules.gst.document_models import GstDocument
from app.modules.inventory.models import Product
from app.modules.old_silver.models import OldSilverBatch
from app.modules.orders import places
from app.modules.orders.models import ProductOrder
from app.modules.purchase_returns.models import PurchaseReturn
from app.modules.purchases.models import Purchase
from app.modules.sales.models import Sale
from app.modules.schemes.models import SchemeGiftIssue, SchemePayment
from app.modules.transfers.models import StockTransfer
from app.modules.whatsapp.models import WhatsAppMessage


@dataclass(frozen=True)
class Record:
    path: str                                       # with the parameter that names the record
    branch: Callable[[str], Select]                 # its branch
    missing: str                                    # the answer for an id that does not exist
    anywhere: frozenset[str] = field(default_factory=frozenset)  # changes any branch may make: "METHOD rest of the path"
    everyone: frozenset[str] = field(default_factory=frozenset)  # the same without the record's branch: it checks what it shows
    also: Callable[[str, tuple[int, ...]], Select] | None = None  # finds the record when other branches work with it too
    open_to: str = ""                               # permission that reads it in every branch


def _of(model) -> Callable[[str], Select]:
    return lambda value: select(model.branch_id).where(model.id == int(value))


def _tag(value: str) -> Select:
    return select(Product.branch_id).where(func.lower(Product.tag_number) == value.strip().lower()).order_by(Product.id.desc()).limit(1)


def _submission(value: str) -> Select:
    return select(PurchaseReturn.branch_id).where(PurchaseReturn.batch_id == int(value))


def _message(value: str) -> Select:
    return select(Sale.branch_id).join(WhatsAppMessage, WhatsAppMessage.sale_id == Sale.id).where(WhatsAppMessage.id == int(value))


def _order_work(value: str, own: tuple[int, ...]) -> Select:
    return select(ProductOrder.id).where(ProductOrder.id == int(value), places.works_there(own))


def _transfer(model) -> Callable[[str], Select]:
    """A transfer is a record of both of its branches."""
    return lambda value: select(Branch.id).join(model, or_(Branch.id == model.from_branch_id, Branch.id == model.to_branch_id)).where(
        model.id == int(value)).order_by(Branch.id)


BILL = "Bill not found"
OLD_SILVER = "Old silver entry not found"
RECORDS = (
    Record("/purchases/{purchase_id}", _of(Purchase), "Purchase not found"),
    Record("/purchase-returns/batches/{batch_id}", _submission, "Purchase Return submission not found"),
    Record("/purchase-returns/{return_id}", _of(PurchaseReturn), "Purchase Return not found"),
    Record("/inventory/asset/{tag_number}", _tag, "No inventory item found for Tag '{value}'"),
    Record("/inventory/{product_id}", _of(Product), "Product not found"),
    Record("/old-silver/batches/{batch_id}", _of(OldSilverBatch), OLD_SILVER),
    Record("/old-silver/melting/{batch_id}", _of(OldSilverBatch), OLD_SILVER),
    Record("/old-silver/receipts/{batch_id}", _of(OldSilverBatch), OLD_SILVER),
    Record("/expenses/{expense_id}", _of(Expense), "Expense not found"),
    Record("/dealer-transactions/{txn_id}", _of(DealerTransaction), "Dealer transaction not found"),
    Record("/sales/{sale_id}", _of(Sale), BILL, everyone=frozenset({"POST /collect", "GET /receipts/{event_no}"})),
    Record("/whatsapp/sales/{sale_id}", _of(Sale), BILL),
    Record("/whatsapp/messages/{message_id}", _message, "Attempt not found"),
    Record("/coupons/by-bill/{sale_id}", _of(Sale), BILL),
    Record("/orders/{order_id}", _of(ProductOrder), "Order not found", anywhere=frozenset({"POST /advances", "POST /cancel"}),
           also=_order_work),
    Record("/schemes/payments/{payment_id}", _of(SchemePayment), "Payment not found."),
    Record("/schemes/gifts/{gift_id}", _of(SchemeGiftIssue), "Gift issue not found."),
    Record("/stock-transfers/{transfer_id}", _transfer(StockTransfer), "Transfer not found"),
    Record("/cash-transfers/{transfer_id}", _transfer(CashTransfer), "Transfer not found"),
    Record("/cash-book/entries/{entry_id}", _of(CashBookEntry), "Entry not found"),
    Record("/cash-book/counts/{count_id}", _of(CashCount), "Count not found"),
    Record("/gst/documents/{document_id}", _of(GstDocument), "Document not found", open_to="gst:read"),
)

# People, prices, rules and everything of the one GST registration. A look-up by a number checks the branch itself.
SHARED = (
    "/rbac/", "/branches/", "/lookups/", "/geo/", "/employees/", "/customers/", "/dealers/", "/metal-rates/", "/product-types/",
    "/metal-standards/", "/product-categories/", "/product-subcategories/", "/product-specifications/", "/product-labels/",
    "/product-sections/", "/taxes/", "/hsn-codes/", "/expense-categories/", "/expense-subcategories/", "/print-settings/",
    "/purchases/dealer/{dealer_id}/balance",                                     # one balance for the instance
    "/sales/customer-balance/{customer_id}",
    "/inventory/receipt/{receipt_no}", "/orders/by-number/{order_no}",           # look-ups by a number
    "/inventory/tag-requests/{idempotency_key}", "/orders/tag-requests/{idempotency_key}",      # only the person's own
    "/tag-print/",                                                               # the pieces are checked by their tags
    "/coupons/",                                                                 # lots are valid in every branch
    "/whatsapp/customers/{customer_id}/number",
    "/schemes/types/", "/schemes/chits/{chit_id}", "/schemes/disbursements/{disb_id}", "/schemes/transfers/{entry_id}",
    "/schemes/customers/{customer_id}/statement",                                # one chit account, used at any branch
    "/gst/",
)


def rule_for(path: str) -> Record | str | None:
    """The rule of an address without its ``/api``: the longest one that fits."""
    records = [r for r in RECORDS if path == r.path or path.startswith(r.path + "/")]
    shared = [s for s in SHARED if path == s or path.startswith(s if s.endswith("/") else s + "/")]
    return max([*records, *shared], key=lambda x: len(x if isinstance(x, str) else x.path), default=None)


async def check(session: AsyncSession, request: Request, codes: set[str]) -> None:
    if not request.path_params:
        return
    path = request.scope["route"].path.removeprefix(settings.api_prefix)
    rule = rule_for(path)
    if rule is None:
        raise RuntimeError(f"{path} has no branch rule (app/modules/branches/guard.py)")
    if isinstance(rule, str):
        return
    name = rule.path.rsplit("{", 1)[1].rstrip("}")
    value = str(request.path_params[name])
    if name.endswith("_id") and not value.isdecimal():
        return                                                                    # not an id: the endpoint says so
    of = (await session.execute(rule.branch(value))).scalars().all()
    if not of:
        return                                                                    # the endpoint gives its own answer
    changing, what = request.method != "GET", f"{request.method} {path[len(rule.path):]}"
    own = await service.own(session)
    if not (set(of) & set(own) or what in rule.everyone or (rule.open_to and not changing and {"*", rule.open_to} & codes)
            or (rule.also and await session.scalar(rule.also(value, own)))):
        raise NotFoundError(rule.missing.replace("{value}", value))
    if changing and await service.current_id(session) not in of and what not in rule.anywhere | rule.everyone:
        name = " and ".join([(await session.get(Branch, i)).name for i in of])
        raise ConflictError(f"This belongs to {name}. Choose {name if len(of) == 1 else 'one of them'} at the top of the page to change it. Nothing was saved.",
                            details={"belongs_to": of[0]})
