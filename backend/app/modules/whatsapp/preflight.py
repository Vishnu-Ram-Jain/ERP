"""The PDF printer check (Settings -> WhatsApp Integration): prints a sample invoice to a PDF and sends nothing.

It answers one question before sending is switched on: can this API process print an invoice PDF? It uses the same
path as a real send: the headless browser (``pdf.render``), the render page with the shop's invoice component, the
render endpoint and the **current** sale-invoice print settings, logo and artwork. What it prints is a built-in
**sample** invoice: no bill, customer or other record is read or written.

- **Nothing is sent and nothing is kept**: Meta's client is not used; no message, document, upload or render-ticket
  row is created; the PDF is checked (``pdf.check``) and dropped. One audit row records who ran the check.
- **Its own ticket**: one use, 60 seconds, held in this process's memory as a SHA-256 only (a render-ticket row needs
  a bill and a message). The render endpoint takes it only from a local caller, as for a bill's ticket, and answers
  it with the sample invoice only.
- **The status is this process's**: the last result is kept in memory, so after a restart it reads "Not checked since
  the API started"; whether the Playwright package can be imported is looked up on each read.
- **One API process** (WHATSAPP_SETUP §5.1): the ticket lives in this process. If the page fails and the ticket was
  never spent here, its call went to another process (``--workers``) or to no API: the check says so.
- **Always answers**: ``pdf.render`` bounds every wait (``pdf.TIMEOUT_S``), so a check ends with a result and the
  one-at-a-time flag is always released.
"""
import datetime as dt
import logging
import secrets
import time
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.core.exceptions import ConflictError
from app.modules.sales.schemas import InvoiceLine, InvoiceOut, InvoiceParty, InvoiceSeller
from app.modules.whatsapp import pdf, render

ENTITY = "whatsapp_settings"
SAMPLE_BILL_NO = "SAMPLE"
NOT_CHECKED = "Not checked since the API started."
NOT_REACHED = ("The invoice page did not reach this API with its ticket: run the API as one process (no --workers) and "
               "check that the frontend at WHATSAPP_RENDER_BASE_URL sends /api to this API.")

_tickets: dict[str, dt.datetime] = {}          # SHA-256 of a ticket -> when it expires
_busy = False                                  # one check at a time
log = logging.getLogger(__name__)
_last: dict = {"state": "not_checked", "checked_at": None, "pages": None, "size_bytes": None, "duration_ms": None,
               "message": NOT_CHECKED}


def issue() -> str:
    """A new one-use ticket for the sample invoice, valid for 60 seconds. Only its digest is kept."""
    t = render.now()
    for h in [h for h, until in _tickets.items() if until <= t]:
        del _tickets[h]
    ticket = secrets.token_urlsafe(32)
    _tickets[render.digest(ticket)] = t + render.TICKET_TTL
    return ticket


def consume(ticket: str | None) -> bool:
    """Spend a check ticket: True once, within its 60 seconds; False for anything else (then it is not one)."""
    if not ticket or len(ticket) > 100:
        return False
    until = _tickets.pop(render.digest(ticket), None)
    return until is not None and until > render.now()


def sample_invoice(general) -> InvoiceOut:
    """A sample invoice, marked as one: one silver line, cash paid. The seller is the print settings' shop."""
    z, d = Decimal("0"), lambda v: Decimal(v)
    line = InvoiceLine(
        serial=1, tag="SAMPLE", category="Sample", description="Sample item (PDF printer check)", hsn="7113",
        purity=d("92.50"), pcs=1, gross_wt=d("10.000"), net_wt=d("10.000"), rate=d("100.00"), silver_rate=d("100.00"),
        wastage=z, wastage_type="%", wastage_wt=z, sale_mc=z, mc_type="/gm", mc_value=z, pricing="calculated",
        sale_value=d("1000.00"), discount=z, amount=d("1000.00"), delivered=True)
    return InvoiceOut(
        bill_no=SAMPLE_BILL_NO, bill_date=render.now().date(), bill_time="", status="active", cancelled_at=None,
        party_type="customer", b2b=False, supply="intra",
        seller=InvoiceSeller(name=general.company_name, address=general.address, gstin=general.gstin),
        buyer=InvoiceParty(name="Sample Customer", code="", mobile="", address="", state="", gstin=""),
        employee_name="", silver_rate=d("100.00"), cgst_rate=d("1.50"), sgst_rate=d("1.50"), igst_rate=z,
        lines=[line], exchange=[], payments=[],
        subtotal=d("1000.00"), line_discount=z, bill_discount=z, taxable_value=d("1000.00"),
        cgst=d("15.00"), sgst=d("15.00"), igst=z, bill_total=d("1030.00"), exchange_value=z, net_payable=d("1030.00"),
        exchange_excess=z, amount_paid=d("1030.00"), credit_used=z, amount_due=z,
        payment_status="paid", delivery_status="delivered")


async def payload(session: AsyncSession) -> dict:
    """What the render page prints for a check ticket: the sample invoice with the current print settings."""
    settings, version, logo_key, heading, watermark = await render.current_look(session)
    return {"invoice": sample_invoice(settings.general), "settings": settings, "settings_version": version,
            "coupon": None, **render.images(logo_key, heading, watermark)}


def status() -> dict:
    """The PDF printer as this API process sees it now."""
    return {**_last, "package_installed": pdf.installed()}


async def run(session: AsyncSession, *, actor: int) -> dict:
    """Print the sample invoice once and record the result. One check at a time (409 while one is running)."""
    global _busy
    if _busy:
        raise ConflictError("A PDF printer check is already running.")
    _busy, started, ticket = True, time.monotonic(), issue()
    try:
        data, pages = await pdf.render(ticket)
        result = {"state": "ok", "pages": pages, "size_bytes": len(data),
                  "message": f"A sample invoice was printed to a PDF ({pages} page{'s' if pages != 1 else ''})."}
        del data                                       # checked by pdf.render; never written anywhere
    except pdf.RenderError as exc:
        unspent = render.digest(ticket) in _tickets            # the page's call never reached this process
        message = NOT_REACHED if str(exc) == pdf.PAGE_ERROR and unspent else str(exc)
        result = {"state": "failed", "pages": None, "size_bytes": None, "message": message}
    except Exception:
        log.exception("PDF printer check failed")
        result = {"state": "failed", "pages": None, "size_bytes": None, "message": "Could not prepare the PDF."}
    finally:
        _busy = False
        _tickets.pop(render.digest(ticket), None)      # unused or spent: never valid after the check
    result.update(checked_at=render.now(), duration_ms=int((time.monotonic() - started) * 1000))
    _last.update(result)
    await record_audit(session, actor_user_id=actor, action="pdf_check", entity_type=ENTITY, entity_id=1,
                       after={"ok": result["state"] == "ok", "detail": result["message"]})
    await session.commit()
    return status()
