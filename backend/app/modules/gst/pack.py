"""The Accountant pack (GST Phase 1B, section 2): the month as sheets of one Excel file. The screen writes the file; this
only gives the content. Every sheet carries the month, its status and the time. No telephone number, piece cost or
markup is part of it.
"""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_tz
from app.modules.gst import credit_use, document_views, gstr3b, months, portal, registers, returns
from app.modules.gst.document_models import CN, DN, INV, MI, PV, SI, SUPERSEDED, GstDocument
from app.modules.gst.returns import FIGURES, first_day, last_day
from app.modules.itc import unpaid_views, views
from app.modules.itc.models import HEADS
from app.modules.sales import service as sales
from app.rbac.models import User

STATUS = {"open": "Month still running", "ended": "Ended, not reviewed", "reviewed": "Reviewed", "gstr1_filed": "GSTR-1 filed",
          "gstr3b_filed": "GSTR-3B filed"}
_TAX = [("Taxable", "money"), ("CGST", "money"), ("SGST", "money"), ("IGST", "money")]
_DOC = [("Number", "text"), ("Revision", "int"), ("Date", "date"), ("Party", "text"), ("GSTIN", "text"), ("Place of supply", "text"),
        *_TAX, ("Total", "money"), ("Status", "text")]


_THREE = [("CGST", "money"), ("SGST", "money"), ("IGST", "money")]


class Sheet(BaseModel):
    name: str
    columns: list[tuple[str, str]]             # title, kind (frontend/src/core/xlsx.ts)
    rows: list[list]


class Pack(BaseModel):
    period: str
    status: str
    heading: list[str]                         # above the table on every sheet
    sheets: list[Sheet]


def _figures(x) -> list:
    return [getattr(x, k) for k in FIGURES]


async def credit_sheets(session: AsyncSession, period: str, r: gstr3b.Return3b, cost: bool, add) -> None:
    """The sheets of Phase 2: GSTR-3B, credit use and the lists behind them."""
    def heads(x) -> list:
        return [x.cgst, x.sgst, x.igst]
    cols = [(f"{who} {k}", "money") for who in ("Calculated", "Portal", "Filed") for k in ("taxable", "CGST", "SGST", "IGST")]
    add("GSTR-3B", [("Table", "text"), *cols], [
        [r.heading, *[None] * 12],
        *([x.title, *(v for f in (x.calculated, x.portal, x.filed) for v in (_figures(f) if f is not None else [None] * 4))] for x in r.lines),
        *([f"3.2 Consumers in {x.place_of_supply}", *_figures(x), *[None] * 8] for x in r.other_states),
        *([f"To look at: {x.text} ({x.count or 0})", x.value, None, None, None, *[None] * 8] for x in r.missing if x.count)])
    if r.missed_sales:
        add("Missed sales interest", [("Invoice", "text"), ("Sold on", "date"), ("GST was due on", "date"), ("Paid on", "date"), ("Days", "int"),
                                      ("Rate %", "number"), ("GST of the sale", "money"), ("Interest", "money")],
            ([x.doc_no, x.sold_on, x.due_on, x.paid_on, x.days, x.rate, x.tax.tax.total, x.interest.tax.total] for x in r.missed_sales))
    if w := r.late_fee_work:
        add("Late fee", [("Item", "text"), ("Amount", "money"), ("Note", "text")], [
            ["Tax to pay before credit", w.tax, "nil return" if w.nil else ""],
            ["Fee for each day", w.per_day, f"{w.days} days late"], ["Fee before the limit", w.before_limit, ""],
            ["Highest fee", w.limit, w.limit_name], ["Late fee", w.fee, "NOT KNOWN YET: " + ", ".join(w.missing) if w.missing else
                                                     "" if w.nil else f"turnover of {w.turnover_year}"]])
    use = r.filed.use if r.filed else r.use
    state = "filed" if r.filed else "proposed"
    add("Credit use", [("Item", "text"), *_THREE, ("Total", "money"), ("Note", "text")], [
        *([f"{x.name}: opening", *heads(x.opening), x.opening.tax.total, "" if x.known else "NOT ENTERED"] for x in r.ledgers),
        ["Credit that can be used", *heads(r.available), r.available.tax.total, ""],
        ["Tax that credit may pay", *heads(r.due), r.due.tax.total, ""],
        *([f"Paid with {credit_use.NAMES[k]} credit", *(getattr(use, f"{k}_{h}", None) for h in HEADS),
           sum((getattr(use, w) for w, ends in credit_use.WAYS.items() if ends[0] == k), Decimal("0")), state] for k in ("igst", "cgst", "sgst")),
        ["Tax paid in cash, reverse charge included", *gstr3b.cash_tax(r), gstr3b.cash_tax(r).total, state],
        *([f"{x.name}: closing", *heads(x.closing), x.closing.tax.total, "calculated"] for x in r.ledgers)])
    add("GST payments", [("Paid on", "date"), ("Challan", "text"), ("Mode", "text"), *_THREE, ("Interest", "money"), ("Late fee", "money"),
                         ("Total", "money"), ("Status", "text")],
        ([x.paid_on, x.reference, x.mode, *heads(x), x.interest, x.late_fee, x.total, x.status]
         for x in await portal.payments(session, portal.P.period == period)))
    add("GSTR-3B open points", [("Title", "text"), ("Details", "text"), ("Amount", "money"), ("State", "text"), ("Note", "text")],
        ([x.title, x.text, x.amount, "OPEN" if gstr3b.is_open(x) else "Explained", x.note] for x in r.points))

    every = await views.register(session, views.Filter())
    # The month's own entries, and every older one that still waits or moved in this return.
    moved = {x.document_id for x in (r.credit.rows if r.credit else []) if x.document_id}
    add("Input credit register", [
        ("Record", "text"), ("Entry date", "date"), ("Supplier", "text"), ("GSTIN", "text"), ("Invoice", "text"), ("Invoice date", "date"),
        ("Taxable", "money"), ("GST", "money"), ("Pending", "money"), ("Confirmed", "money"), ("Claimed", "money"), ("Blocked", "money"),
        ("Given back for now", "money"), ("Given back for good", "money"), ("Credit notes", "money"), ("GSTR-2B", "text"),
        ("Waiting for", "text"), ("Time limit", "date")],
        ([x.ref, x.entry_date, x.supplier_name, x.supplier_gstin, x.doc_no, x.doc_date, x.taxable, x.tax, x.pending, x.eligible, x.claimed,
          x.blocked, x.temporary, x.permanent, x.reduced, x.match_result, x.waiting_for, x.claim_limit]
         for x in every if x.period == period or x.id in moved or x.period < period and (x.pending or x.eligible)))
    found = await views.compare(session, period)
    add("GSTR-2B reconciliation", [("Result", "text"), ("Supplier", "text"), ("GSTIN", "text"), ("Invoice", "text"), ("Invoice date", "date"),
                                   ("Our record", "text"), ("GST in GSTR-2B", "money"), ("Our GST", "money"), ("Difference", "money"),
                                   ("Decision", "text"), ("Reason", "text")],
        ([x.result, x.supplier_name, x.supplier_gstin, x.doc_no, x.doc_date, x.ref, x.line.tax if x.line else None, x.our_tax, x.difference,
          x.decision, x.reason] for x in found.rows))
    add("180 days", [("Record", "text"), ("Supplier", "text"), ("Invoice", "text"), ("Last day", "date"), ("Invoice total", "money"),
                     ("Unpaid", "money"), ("GST at risk", "money"), ("Given back", "money"), ("State", "text")],
        ([x.ref, x.supplier_name, x.doc_no, x.last_day, x.invoice, x.unpaid, x.at_risk, x.reversed, x.state]
         for x in await unpaid_views.listing(session)))
    rows = r.credit.rows if r.credit else []

    def lines(keep) -> list:
        return [[gstr3b.TITLES[x.table], x.text, x.ref, x.supplier_name, x.doc_no, *heads(x), x.tax.total] for x in rows if keep(x)]
    listed = [("Table", "text"), ("Why", "text"), ("Record", "text"), ("Supplier", "text"), ("Invoice", "text"), *_THREE, ("GST", "money")]
    add("Reversals and reclaims", listed, lines(lambda x: x.kind in ("temporary", "reclaimed", "restored", "lost", "from_hold", "held", "note", "note_by_hand")))
    add("Blocked GST", listed + ([("GST in cost", "money")] if cost else []),
        [x + ([x[-1]] if cost else []) for x in lines(lambda x: x.table in ("4B1", "4D2"))])
    add("Reverse charge", [("Record", "text"), ("Supplier", "text"), ("Value", "money"), *_THREE, ("GST", "money")],
        ([x.ref, x.supplier_name, x.taxable, *heads(x), x.tax.total] for x in (r.credit.liabilities if r.credit else [])))


async def build(session: AsyncSession, period: str, user: User) -> Pack:
    d = await months.detail(session, period)
    m = await returns.month(session, period)
    one = await returns.gstr1(session, m)
    three = await gstr3b.work(session, period)
    rows = [r for r in await document_views.rows_out(session, m.documents) if r.status != SUPERSEDED]
    vouchers = await document_views.rows_out(session, list((await session.execute(select(GstDocument).where(
        GstDocument.doc_type == PV, GstDocument.status != SUPERSEDED, GstDocument.document_date >= first_day(period),
        GstDocument.document_date <= last_day(period)).order_by(GstDocument.id))).scalars()))
    made = dt.datetime.now(business_tz())
    sheets: list[Sheet] = []

    def add(name: str, columns, body) -> None:
        sheets.append(Sheet(name=name, columns=columns, rows=[list(r) for r in body]))

    def doc(r) -> list:
        return [r.doc_no, r.revision_no, r.document_date, r.party_name, r.party_gstin, r.place_of_supply, *_figures(r), r.total, r.status]

    add("Summary", [("Item", "text"), *_TAX], [
        ["Documents of the month", *_figures(one.documents)], ["Amendments of earlier months", *_figures(one.amendments_total)],
        ["GSTR-1 working paper", *_figures(one.total)],
        *([f"{months.FORM_NAMES[f.form]} as filed on {f.filed_on:%d-%m-%Y}, {f.arn}", *_figures(f.portal)] for f in d.filings)])
    for t, name in ((INV, "Sales"), (CN, "Credit Notes"), (DN, "Debit Notes"), (MI, "Metal Invoices"), (SI, "Self-Invoices")):
        mine = [r for r in rows if r.doc_type == t]
        if t == SI and not mine:
            continue
        note = t in (CN, DN)
        source = [("Bill or entry", "text")] + ([("Original", "text"), ("Reason", "text"), ("Lowers GST", "text")] if note else [])
        add(name, _DOC + source, ([*doc(r), r.source_ref, *([
            ", ".join(k.no + (f" of {k.date:%d-%m-%Y}" if k.date else "") for k in r.links), r.reason,
            "yes" if r.gst_effective else "no, too late"] if note else [])] for r in mine))
    add("Purchases", [("Record", "text"), ("Number", "text"), ("Date", "date"), ("Dealer", "text"), ("GSTIN", "text"),
                      ("Dealer invoice", "text"), ("Invoice date", "date"), *_TAX, ("GST", "money"), ("Reverse charge", "text"),
                      ("To check", "text")],
        ([("Purchase" if r.kind == "purchase" else "Silver received"), r.ref, r.date, r.dealer_name, r.dealer_gstin, r.invoice_no,
          r.invoice_date, r.taxable, r.cgst, r.sgst, r.igst, r.tax, "yes" if r.reverse_charge else "", "; ".join(r.warnings)]
         for r in await registers.purchases(session, period)))
    add("Dealer Credit Notes", [("Return or purchase", "text"), ("Its date", "date"), ("Dealer", "text"), ("GSTIN", "text"),
                                ("Kind", "text"), ("Dealer note", "text"),
                                ("Note date", "date"), ("Received", "date"), *_TAX, ("GST", "money"), ("State", "text")],
        ([r.return_no, r.return_date, r.dealer_name, r.dealer_gstin, "Debit note" if r.kind == "DN" else "Credit note", r.note_no, r.note_date, r.received_on, r.taxable, r.cgst, r.sgst,
          r.igst, r.tax, r.state] for r in await registers.dealer_notes(session, period)))
    add("Purchase Vouchers", [("Number", "text"), ("Date", "date"), ("Party", "text"), ("Bill", "text"), ("Value", "money"),
                              ("Status", "text"), ("Note", "text")],
        ([r.doc_no, r.document_date, r.party_name, r.source_ref, r.total, r.status, "Internal document"] for r in vouchers))
    add("GSTR-1 tables", [("Table", "text"), ("Title", "text"), ("Documents", "int"), *_TAX],
        ([r.table, r.title, r.documents, *_figures(r)] for r in one.tables))
    add("GSTR-1 documents", [("Table", "text"), ("Type", "text"), ("Number", "text"), ("Date", "date"), ("Party", "text"),
                             ("GSTIN", "text"), ("Place of supply", "text"), ("Rate %", "number"), *_TAX, ("Total", "money"), ("Original", "text")],
        ([r.table, r.title, r.doc_no, r.document_date, r.party_name, r.party_gstin, r.place_of_supply, r.rate, *_figures(r), r.total,
          r.original] for r in one.rows))
    add("Table 7 consumers", [("Place of supply", "text"), ("Tax type", "text"), ("Rate %", "number"), *_TAX],
        ([r.place_of_supply, "IGST" if r.supply == "inter" else "CGST + SGST", r.rate, *_figures(r)] for r in one.consumers))
    add("Amendments", [("Table", "text"), ("Number", "text"), ("Date", "date"), ("Month", "text"), ("GSTIN", "text"),
                       ("Filed value", "money"), ("Right value", "money"), ("Filed GST", "money"), ("Right GST", "money"), ("Reported", "text")],
        ([r.table, r.doc_no, r.document_date, r.period, r.party_gstin, r.filed.taxable, r.correct.taxable, r.filed.tax, r.correct.tax,
          "yes" if r.reported else "not yet"] for r in one.amendments))
    add("HSN summary", [("Buyers", "text"), ("HSN / SAC", "text"), ("Unit", "text"), ("Quantity", "weight"), ("Rate %", "number"), *_TAX],
        (["Business" if r.business else "Consumers", r.hsn_code, r.unit_code, r.quantity, r.rate, *_figures(r)] for r in one.hsn))
    add("Documents issued", [("Series", "text"), ("Nature (to check)", "text"), ("First", "text"), ("Last", "text"), ("Total", "int"),
                             ("Cancelled", "int"), ("Net", "int")],
        ([r.doc_type, r.nature, r.first_no, r.last_no, r.total, r.cancelled, r.net] for r in one.series))
    await credit_sheets(session, period, three, sales.can_view_cost(user), add)
    add("Reconciliation", [("Check", "int"), ("Title", "text"), ("Rule", "text"), ("Result", "text"), ("Left", "money"),
                           ("Right", "money"), ("Details", "text")],
        ([c.no, c.title, c.rule, {"agrees": "Agrees", "differs": "DIFFERS", "waiting": "Not filed yet"}[c.state], c.left, c.right,
          "; ".join(c.problems)] for c in d.checks))
    add("Open points", [("Type", "text"), ("Point", "int"), ("Title", "text"), ("Details", "text"), ("Reference", "text"),
                        ("Amount", "money"), ("State", "text"), ("Note", "text"), ("Given by", "text"), ("Given on", "date"),
                        ("Written in", "text")],
        ([e.type, e.point, e.title, e.text + (f" (from {e.period})" if e.carried else ""), e.ref, e.amount,
          {"open": "OPEN", "explained": "Explained", "accountant_position": "Accountant's position"}[e.state], e.note, e.given_by,
          e.given_on, e.reference] for e in d.exceptions))
    add("Corrections", [("Kind", "text"), ("Document", "text"), ("Month", "text"), ("Reported in", "text"), ("Route", "text"),
                        ("State", "text"), ("Filed value", "money"), ("Right value", "money"), ("Reason", "text")],
        ([c.kind, c.doc_no, c.period, c.target_period, c.route, c.status, c.filed.taxable, c.correct.taxable, c.reason]
         for c in await months.list_corrections(session, period)))
    add("For the accountant", [("No", "int"), ("Point", "text"), ("Question", "text"), ("What the ERP does", "text"), ("Needed for", "text"),
                               ("Answered", "text"), ("Answer", "text"), ("Given by", "text"), ("Given on", "date")],
        ([p.no, p.title, p.question, p.done, p.needed_for, "yes" if p.answered else "NOT CONFIRMED", p.note, p.given_by, p.given_on]
         for p in await months.points(session)))
    await record_audit(session, actor_user_id=user.id, action="export", entity_type="gst_pack", entity_id=None,
                       after={"period": period, "status": d.status})
    await session.commit()
    # Numbers go out as text of exact decimals, never as floats.
    for s in sheets:
        s.rows = [[str(v) if isinstance(v, Decimal) else v for v in r] for r in s.rows]
    return Pack(period=period, status=STATUS[d.status], sheets=sheets, heading=[
        f"GST month {period}", f"Status: {STATUS[d.status]}", f"Made on {made:%d-%m-%Y %H:%M}",
        "Working paper from the ERP. Not a filed return."])
