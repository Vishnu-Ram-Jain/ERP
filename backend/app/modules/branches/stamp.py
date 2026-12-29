"""Writes the branch on every payment, ledger entry and event when it is saved, so no screen or service can forget it.

* A new row belongs to the branch the person works in, never to the branch of the bill, order or chit it is about.
* A reversal (``reverses_id``) belongs to the branch of the entry it takes back: the money leaves where it was entered.
* A row whose branch the caller names keeps it. With "All branches" chosen nothing can be saved.

The database refuses a later change of the branch (``REFUSED_UPDATES``; migration d7f3b1a9c5e8 has its own copy).
"""
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.audit.models import AuditLog
from app.common.models import OfBranchMixin
from app.core.exceptions import ConflictError, ValidationError
from app.modules.branches.models import Branch
from app.modules.customers.ledger import CustomerLedgerEntry
from app.modules.dealer_transactions.models import DealerTransaction
from app.modules.dealers.ledger import DealerLedgerEntry
from app.modules.expenses.models import ExpensePayment
from app.modules.gst.document_models import GstDocument
from app.modules.gst.portal_models import GstPayment
from app.modules.gst.triggers import changed, protect
from app.modules.metal_stock.models import ShopMetalMovement
from app.modules.orders.models import (
    ProductOrderAcquisition, ProductOrderAcquisitionPayment, ProductOrderEvent, ProductOrderPayment,
)
from app.modules.purchases.models import PurchasePayment
from app.modules.sales.models import SaleEvent, SalePayment
from app.modules.schemes.models import SchemeDisbursementEntry, SchemeEvent, SchemeGiftIssue, SchemePayment

HERE = "branch_id"                     # session.info: the branch the person works in; None = "All branches"
CLOSED_HERE = "branch_closed"           # session.info: the name of that branch, when it is closed
CHOOSE = "Choose one branch at the top of the page first. This cannot be saved for All branches."

MONEY = (SalePayment, ProductOrderPayment, DealerTransaction, SchemePayment, SchemeDisbursementEntry, PurchasePayment,
         ProductOrderAcquisitionPayment, ExpensePayment, GstPayment)
DONE_AT = (DealerLedgerEntry, CustomerLedgerEntry, SaleEvent, ProductOrderEvent, SchemeEvent, SchemeGiftIssue,
           ProductOrderAcquisition, GstDocument, ShopMetalMovement)
REFUSED_UPDATES = tuple((m.__tablename__, "branch_fixed", changed("branch_id"), "The branch of a saved record cannot be changed")
                        for m in (*MONEY, *DONE_AT))
protect((*MONEY, *DONE_AT), REFUSED_UPDATES, (), ())


def only_branch(rows) -> int:
    """For work without a person (a job, the setup): possible while there is one branch."""
    if len(rows) != 1:
        raise ValidationError(CHOOSE if rows else "No branch configured")
    return rows[0]


ALL = select(Branch.id).where(Branch.is_deleted.is_(False)).order_by(Branch.id).limit(2)


def chosen(info: dict) -> int:
    """The branch of the request, when something may be saved there."""
    if info[HERE] is None:
        raise ValidationError(CHOOSE)
    if info.get(CLOSED_HERE):
        raise ConflictError(f"{info[CLOSED_HERE]} is closed. Choose another branch at the top of the page. Nothing was saved.")
    return info[HERE]


def _here(session: Session) -> int:
    return chosen(session.info) if HERE in session.info else only_branch(session.execute(ALL).scalars().all())


@event.listens_for(Session, "before_flush")
def _write_branch(session: Session, _context, _instances) -> None:
    for row in session.new:
        if isinstance(row, OfBranchMixin):
            if row.branch_id is None:
                back = getattr(row, "reverses_id", None)
                original = session.get(type(row), back) if back else None
                row.branch_id = original.branch_id if original is not None else _here(session)
        elif isinstance(row, AuditLog) and row.branch_id is None:
            row.branch_id = session.info.get(HERE)
