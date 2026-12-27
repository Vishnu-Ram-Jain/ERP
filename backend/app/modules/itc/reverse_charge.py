"""Reverse charge on bought services and goods (GST Phase 2, section 9 of the design and safeguard 1 of its approval).

Off until the Admin enters a case with its code and rate. The month of the liability follows the statutory time of supply,
never simply the payment date:

* services, CGST Act s.13(3): the earliest of the payment, the 61st day after the supplier's invoice (where the supplier has
  to issue it) and the shop's own Self-Invoice (where the shop has to issue it);
* goods, s.12(3): the earliest of the receipt, the payment and the 31st day after the supplier's invoice;
* when none is known, the day the entry was recorded.
"""
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gst import options
from app.modules.gst.document_models import RCM_ADVOCATE, RCM_CASES, RCM_RENT, RCM_SECURITY, RCM_TRANSPORT, REVERSE_CHARGE

NAMES = {RCM_RENT: "Shop rent from a landlord without GST", RCM_TRANSPORT: "Goods transport by road",
         RCM_ADVOCATE: "Advocate's fee", RCM_SECURITY: "Security guards"}
# The landlord's case exists only for a landlord without a registration: one with a GSTIN charges GST himself.
ONLY_UNREGISTERED = (RCM_RENT,)
RECEIPT, PAYMENT, INVOICE_DAYS, SELF_INVOICE, RECORDED = "receipt", "payment", "invoice_days", "self_invoice", "recorded"
RULES = {RECEIPT: "the day the goods were received", PAYMENT: "the day of payment",
         INVOICE_DAYS: "the time limit after the supplier's invoice", SELF_INVOICE: "the Self-Invoice",
         RECORDED: "the day it was recorded"}


@dataclass(frozen=True)
class Case:
    key: str
    code: str
    rate: Decimal


def parse(key: str, value: str | None) -> Case | None:
    if value in (None, options.OFF):
        return None
    code, _, rate = value.partition("@")
    return Case(key, code, Decimal(rate))


async def case_on(session: AsyncSession, key: str, day: dt.date) -> Case | None:
    """A case counts only while reverse charge itself is on."""
    if key not in RCM_CASES or not await options.is_on(session, REVERSE_CHARGE, day):
        return None
    return parse(key, await options.value_on(session, key, day))


async def cases_on(session: AsyncSession, day: dt.date) -> list[Case]:
    return [c for k in RCM_CASES if (c := await case_on(session, k, day)) is not None]


def _earliest(found: list[tuple[dt.date | None, str]], recorded: dt.date) -> tuple[dt.date, str]:
    known = [(day, n, rule) for n, (day, rule) in enumerate(found) if day is not None]
    if not known:
        return recorded, RECORDED
    day, _, rule = min(known)
    return day, rule


def services(*, paid_on: dt.date | None, invoice_date: dt.date | None, supplier_registered: bool, self_invoice: dt.date | None,
             recorded: dt.date) -> tuple[dt.date, str]:
    after = invoice_date + dt.timedelta(days=61) if supplier_registered and invoice_date else None
    return _earliest([(paid_on, PAYMENT), (after, INVOICE_DAYS), (None if supplier_registered else self_invoice, SELF_INVOICE)],
                     recorded)


def goods(*, received_on: dt.date | None, paid_on: dt.date | None, invoice_date: dt.date | None, recorded: dt.date
          ) -> tuple[dt.date, str]:
    after = invoice_date + dt.timedelta(days=31) if invoice_date else None
    return _earliest([(received_on, RECEIPT), (paid_on, PAYMENT), (after, INVOICE_DAYS)], recorded)
