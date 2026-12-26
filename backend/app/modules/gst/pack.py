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
from app.modules.gst import document_views, months, registers, returns
from app.modules.gst.document_models import CN, DN, INV, MI, PV, SI, SUPERSEDED, GstDocument
from app.modules.gst.returns import FIGURES, first_day, last_day

STATUS = {"open": "Month still running", "ended": "Ended, not reviewed", "reviewed": "Reviewed", "gstr1_filed": "GSTR-1 filed",
          "gstr3b_filed": "GSTR-3B filed"}
_TAX = [("Taxable", "money"), ("CGST", "money"), ("SGST", "money"), ("IGST", "money")]
_DOC = [("Number", "text"), ("Revision", "int"), ("Date", "date"), ("Party", "text"), ("GSTIN", "text"), ("Place of supply", "text"),
        *_TAX, ("Total", "money"), ("Status", "text")]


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


async def build(session: AsyncSession, period: str, actor: int) -> Pack:
    d = await months.detail(session, period)
    m = await returns.month(session, period)
    one = await returns.gstr1(session, m)
    three = await months.paper_3b(session, m)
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
    add("GSTR-3B provisional", [("Item", "text"), ("Count", "int"), ("Value", "money"), ("GST", "money"), ("CGST", "money"),
                                ("SGST", "money"), ("IGST", "money")], [
        [three.heading, None, None, None, None, None, None],
        *([label, None, x.taxable, x.tax, x.cgst, x.sgst, x.igst] for label, x in (
            ("3.1(a) Sales", three.outward), ("3.1(d) Reverse charge", three.inward_reverse))),
        *([f"3.2 Consumers in {r.place_of_supply}", None, r.taxable, r.tax, None, None, r.igst] for r in three.other_states),
        *([f"Not settled: {x.text}", x.count, x.value, x.tax, None, None, None] for x in three.missing)])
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
    await record_audit(session, actor_user_id=actor, action="export", entity_type="gst_pack", entity_id=None,
                       after={"period": period, "status": d.status})
    await session.commit()
    # Numbers go out as text of exact decimals, never as floats.
    for s in sheets:
        s.rows = [[str(v) if isinstance(v, Decimal) else v for v in r] for r in s.rows]
    return Pack(period=period, status=STATUS[d.status], sheets=sheets, heading=[
        f"GST month {period}", f"Status: {STATUS[d.status]}", f"Made on {made:%d-%m-%Y %H:%M}",
        "Working paper from the ERP. Not a filed return."])
