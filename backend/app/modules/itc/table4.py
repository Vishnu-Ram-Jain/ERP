"""Input credit as GSTR-3B asks for it: tables 3.1(d) and 4(A) to 4(D) of one month, worked out from the credit register and
the GSTR-2B (GST Phase 2, section 10 of the design; Circular 170/02/2022). Nothing is written here.

The register says what is claimed, given back and claimed again. The return wants more: every credit the GSTR-2B of the
month shows is first counted in 4(A), and what is not claimed is taken out again in 4(B). So each amount is one of

* a movement of the register in this month (it changes the net credit), or
* a pair of the same amount in 4(A) and 4(B): blocked credit in 4(B)(1), credit on hold in 4(B)(2). A credit on hold that is
  confirmed in a later month is shown there as reclaimed.

The net credit, 4(C), is therefore always the change of the claimed credit in the register. What makes 4(A)(5) differ from the
GSTR-2B is listed line by line (``Bridge``); a line nobody has decided on stays open.
"""
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gst.document_models import CN
from app.modules.itc import engine, filing, matching
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import (
    ACTIVE,
    AVAILABLE,
    BLOCKED,
    CLAIMED,
    CURRENT,
    HOLD,
    MOVE,
    NOT_OURS,
    PENDING,
    PLACE,
    REDUCED,
    REVERSE,
    TEMPORARY,
    TIME_LIMIT,
    UNAVAILABLE,
    WITHDRAWN,
    Gstr2bDocument,
    Gstr2bImport,
    ItcDocument,
    ItcEntry,
)

A3, A5, B1, B2, D1, D2, WAITING = "4A3", "4A5", "4B1", "4B2", "4D1", "4D2", "wait"
TABLES = (A3, A5, B1, B2, WAITING, D1, D2)
_ZERO = Decimal("0")
KINDS = {
    "claimed": "Claimed", "reclaimed": "Claimed again: the reason has ended", "from_hold": "Was on hold in an earlier return",
    "restored": "The supplier's credit note was cancelled", "blocked": "Can never be claimed", "lost": "Given back for good",
    "temporary": "Given back for now", "note": "Supplier's credit note", "note_by_hand": "Supplier's credit note not in a GSTR-2B yet",
    "held": "On hold", "not_claimed": "Not confirmed yet", "not_ours": "Not our invoice", "amended_later": "Amended by the supplier later",
    "unavailable": "GSTR-2B says not available", "too_late": "Time limit or place of supply",
}


class Amount(BaseModel):
    cgst: Decimal = _ZERO
    sgst: Decimal = _ZERO
    igst: Decimal = _ZERO

    @property
    def tax(self) -> Tax:
        return Tax(self.cgst, self.sgst, self.igst)


class Row(Amount):
    """One amount in one table. In 4(B) and 4(D) an amount is written as the return shows it, above zero."""
    table: str
    kind: str
    text: str
    document_id: int | None = None
    ref: str = ""
    supplier_name: str = ""
    doc_no: str = ""


class Bridge(Amount):
    """A reason why 4(A)(5) is not the figure of the GSTR-2B."""
    kind: str
    text: str
    open: bool = False                         # nobody has decided on it yet
    line_id: int | None = None
    document_id: int | None = None
    ref: str = ""
    supplier_name: str = ""
    doc_no: str = ""


class Liability(Amount):
    """One reverse charge document whose tax is due with this return."""
    document_id: int
    ref: str
    supplier_name: str
    taxable: Decimal


class Credit(BaseModel):
    period: str
    uploaded: bool                             # the GSTR-2B of the month
    rows: list[Row] = []
    bridge: list[Bridge] = []
    liabilities: list[Liability] = []
    portal: dict[str, Amount] = {}             # what the GSTR-2B puts in 4(A)(3), 4(A)(5) and 4(D)(2)
    held: dict[str, Amount] = {}               # credit on hold in this and earlier returns, not claimed since

    def of(self, table: str) -> Tax:
        out = NONE
        for r in self.rows:
            if r.table == table:
                out = out.plus(r.tax)
        return out

    @property
    def net(self) -> Tax:
        """4(C). What waits for its table is taken off too, wherever it will go."""
        return self.of(A3).plus(self.of(A5)).minus(self.of(B1)).minus(self.of(B2)).minus(self.of(WAITING))

    @property
    def liability(self) -> Tax:
        out = NONE
        for r in self.liabilities:
            out = out.plus(r.tax)
        return out


def _key(ln: Gstr2bDocument) -> str:
    """One invoice, whatever its supplier amended since."""
    return "|".join(str(x) for x in (matching.original_identity(ln) if ln.original_no else matching.line_identity(ln)))


@dataclass
class _Group:
    """What the GSTR-2B of the month says about one invoice or note."""
    lines: list[Gstr2bDocument]
    tax: Tax = NONE
    documents: set[int] = field(default_factory=set)
    decision: str = ""


@dataclass
class _Work:
    """One month while it is worked out."""
    period: str
    out: Credit
    groups: dict[str, _Group]
    joined: dict[int, str]                     # {our document: the invoice of the GSTR-2B it is joined to}
    note_months: dict[int, str]                # {supplier's credit note: the month of the GSTR-2B that shows it}
    by_hand: str | None                        # the confirmed table for a note no GSTR-2B shows
    docs: dict[int, ItcDocument] = field(default_factory=dict)
    entries: dict[int, list[ItcEntry]] = field(default_factory=dict)
    fresh: dict[str, Tax] = field(default_factory=dict)            # {invoice of this GSTR-2B: newly claimed}
    taken: dict[int, Tax] = field(default_factory=dict)            # {credit note of this GSTR-2B: taken off by this return}

    def row(self, table: str, kind: str, tax: Tax, d: ItcDocument | None = None, ln: Gstr2bDocument | None = None) -> None:
        if any(tax):
            self.out.rows.append(Row(table=table, kind=kind, text=KINDS[kind], **tax.heads(), **_about(d, ln)))

    def pair(self, table: str, kind: str, tax: Tax, d: ItcDocument | None, ln: Gstr2bDocument | None, above: str = A5) -> None:
        self.row(above, kind, tax, d, ln)
        self.row(table, kind, tax, d, ln)

    def differs(self, kind: str, text: str, tax: Tax, d: ItcDocument | None = None, ln: Gstr2bDocument | None = None, *,
                open_: bool = False) -> None:
        if any(tax):
            self.out.bridge.append(Bridge(kind=kind, text=text, open=open_, line_id=ln.id if ln is not None else None, **tax.heads(),
                                          **_about(d, ln)))

    def hold(self, key: str, tax: Tax) -> None:
        self.out.held[key] = _amount(self.out.held[key].tax.plus(tax) if key in self.out.held else tax)

    # .............................................. the movements of the register
    def movement(self, e: ItcEntry, d: ItcDocument, note_table: str | None) -> None:
        tax, reverse = Tax.of(e), d.route == REVERSE
        above = A3 if reverse else A5
        if e.to_state == CLAIMED and e.from_state in (TEMPORARY, REDUCED):
            kind = "reclaimed" if e.from_state == TEMPORARY else "restored"
            first = next((x for x in self.entries[d.id] if x.id == e.reverses_id), None)
            self.row(above, kind, tax, d)
            if kind == "reclaimed" or first is not None and first.report_table == B2:
                self.row(D1, kind, tax, d)
            if not reverse:
                self.differs(kind, KINDS[kind], tax, d)
        elif e.to_state == CLAIMED:
            key = "" if reverse else self.joined.get(d.id, "")
            again = tax.lower(self.out.held[key].tax) if key in self.out.held else NONE
            if again.total:
                self.hold(key, NONE.minus(again))
                self.row(A5, "from_hold", again, d)
                self.row(D1, "from_hold", again, d)
                self.differs("from_hold", KINDS["from_hold"], again, d)
            new = tax.minus(again)
            self.row(above, "claimed", new, d)
            if key in self.groups:
                self.fresh[key] = self.fresh.get(key, NONE).plus(new)
            elif not reverse:
                self.differs("earlier_2b", "In the GSTR-2B of an earlier month", new, d)
        elif e.from_state == CLAIMED and e.to_state == TEMPORARY:
            self.row(B2, "temporary", tax, d)
        elif e.from_state == CLAIMED and e.to_state == REDUCED and self.note_months.get(e.credit_note_id) == self.period:
            self.row(A5, "note", NONE.minus(tax), d)
            self.taken[e.credit_note_id] = self.taken.get(e.credit_note_id, NONE).plus(tax)
        elif e.from_state == CLAIMED and e.to_state == REDUCED:
            self.by_hand_note(tax, d, note_table, gross=False)
        elif e.from_state == CLAIMED:
            self.row(B1, "lost", tax, d)

    def by_hand_note(self, tax: Tax, d: ItcDocument, table: str | None, *, gross: bool) -> None:
        """A note that no GSTR-2B shows yet. ``gross``: the invoice was never claimed, but its GSTR-2B line counts in full."""
        if table == A5:
            if not gross:
                self.row(A5, "note_by_hand", NONE.minus(tax), d)
            self.differs("note_by_hand", KINDS["note_by_hand"], NONE.minus(tax), d)
        elif gross:
            self.pair(table or WAITING, "note_by_hand", tax, d, None)
        else:
            self.row(table or WAITING, "note_by_hand", tax, d)

    # .............................................. the lines of the GSTR-2B
    def invoice(self, key: str, g: _Group) -> None:
        """What the GSTR-2B shows and the register does not claim now."""
        docs, ln = [self.docs[i] for i in sorted(g.documents)], g.lines[-1]
        d = docs[0] if docs else None
        rest = g.tax.minus(self.fresh.get(key, NONE))
        if not any(x.original_no for x in g.lines):
            rest = rest.minus(_sum(Tax.of(e) for x in docs for e in self.entries[x.id]
                                   if e.kind == MOVE and e.to_state == CLAIMED and e.status != WITHDRAWN and e.period < self.period
                                   and e.from_state not in (TEMPORARY, REDUCED)))
        self.differs("lowered", "The supplier lowered this invoice: check the claimed credit", NONE.minus(rest).above_zero(), d, ln, open_=True)
        rest = rest.above_zero()
        for x in docs:
            for note, amount in _never_claimed(self.entries[x.id], self.period).items():
                part, seen = amount.lower(rest), self.note_months.get(note)
                rest = rest.minus(part)
                if seen == self.period:        # both lines are in this GSTR-2B and cancel out
                    self.taken[note] = self.taken.get(note, NONE).plus(part)
                elif seen is not None and seen < self.period:
                    self.differs("note_before", f"Its credit note was in the GSTR-2B of {seen}", NONE.minus(part), x)
                else:
                    self.by_hand_note(part, x, self.by_hand, gross=True)
        for x in docs:
            part = engine.balance(self.entries[x.id]).now[BLOCKED].lower(rest)
            rest = rest.minus(part)
            self.pair(B1, "blocked", part, x, None)
        if g.decision == NOT_OURS:
            self.pair(B1, "not_ours", rest, None, ln)
        elif g.decision:
            kind = {HOLD: "held", "amended_later": "amended_later"}.get(g.decision, "not_claimed")
            self.pair(B2, kind, rest, d, ln)
            if any(rest):
                self.hold(key, rest)
        else:
            self.differs("undecided", "In the GSTR-2B, and nobody has decided on it", NONE.minus(rest), None, ln, open_=True)

    def note(self, g: _Group) -> None:
        """A credit note of the GSTR-2B: the part that this return does not take off."""
        docs, ln = [self.docs[i] for i in sorted(g.documents)], g.lines[-1]
        left = g.tax.minus(_sum(self.taken.get(x.credit_note_id, NONE) for x in docs))
        text = ("Credit note already given back earlier, or never claimed: declare that on the portal" if docs else
                "Credit note on hold" if g.decision == HOLD else "Credit note that is not ours" if g.decision == NOT_OURS else
                "Credit note amended later" if g.decision else "Credit note in the GSTR-2B, and nobody has decided on it")
        self.differs("note_already" if docs else "note_other" if g.decision else "undecided", text, left, docs[0] if docs else None, ln,
                     open_=not g.decision)


def _about(d: ItcDocument | None, ln: Gstr2bDocument | None) -> dict:
    if d is not None:
        return {"document_id": d.id, "ref": d.source_ref, "supplier_name": d.supplier_name, "doc_no": d.doc_no}
    return {"supplier_name": ln.supplier_name or ln.supplier_gstin, "doc_no": ln.doc_no} if ln is not None else {}


def _amount(t: Tax) -> Amount:
    return Amount(**t.heads())


def _sum(taxes: Iterable[Tax]) -> Tax:
    out = NONE
    for t in taxes:
        out = out.plus(t)
    return out


def _never_claimed(entries: list[ItcEntry], period: str) -> dict[int, Tax]:
    """{credit note received by this month: what it took off GST that was never claimed}"""
    out: dict[int, Tax] = {}
    for e in entries:
        if e.kind != MOVE or e.status == WITHDRAWN or e.credit_note_id is None or e.period > period:
            continue
        if e.to_state == REDUCED and e.from_state in (PENDING, BLOCKED):
            out[e.credit_note_id] = out.get(e.credit_note_id, NONE).plus(Tax.of(e))
        elif e.from_state == REDUCED and e.to_state in (PENDING, BLOCKED):
            out[e.credit_note_id] = out.get(e.credit_note_id, NONE).minus(Tax.of(e))
    return {k: v.above_zero() for k, v in out.items() if v.total}


# ------------------------------------------------------------------ reading
def _grouped(period: str, lines: list[tuple], matches: list) -> tuple[dict[str, _Group], dict[int, str], dict[int, str]]:
    """{invoice: its group} of this GSTR-2B, {our document: its invoice} and {our document: the month of its line} over all."""
    keys, month_of = {ln.id: _key(ln) for ln, _ in lines}, {ln.id: imp.period for ln, imp in lines}
    found = {m.itc_document_id: m.gstr2b_document_id for m in matches if m.itc_document_id and m.gstr2b_document_id in keys}
    decided: dict[int, list] = {}
    for m in matches:
        decided.setdefault(m.gstr2b_document_id, []).append(m)
    out: dict[str, _Group] = {}
    before: dict[str, Tax] = {}                # what earlier lines of the same invoice already said
    for ln, _ in lines:
        if month_of[ln.id] > period or ln.list != AVAILABLE or ln.reverse_charge:
            continue
        key, tax = keys[ln.id], matching.line_tax(ln)
        change = tax.minus(before.get(key, NONE)) if ln.original_no else tax
        before[key] = before.get(key, NONE).plus(change)
        if month_of[ln.id] != period:
            continue
        g = out.setdefault(key, _Group([]))
        g.lines.append(ln)
        g.tax = g.tax.plus(change)
        for m in decided.get(ln.id, []):
            g.decision = g.decision or m.decision
            if m.itc_document_id:
                g.documents.add(m.itc_document_id)
    later = {keys[ln.id] for ln, _ in lines if ln.original_no and month_of[ln.id] > period}
    for key, g in out.items():
        if not g.decision and key in later:
            g.decision = "amended_later"
    return out, {d: keys[i] for d, i in found.items()}, {d: month_of[i] for d, i in found.items()}


async def month(session: AsyncSession, period: str, held: dict[str, Amount]) -> Credit:
    """``held``: the credit on hold in earlier returns (``Credit.held`` of the month before)."""
    E, D = ItcEntry, ItcDocument
    lines = await matching.current_lines(session)
    groups, joined, months = _grouped(period, lines, await matching.active_matches(session))
    moves = [tuple(r) for r in (await session.execute(
        select(E, D).join(D, D.id == E.document_id).where(E.period == period, E.kind == MOVE, E.status != WITHDRAWN)
        .order_by(E.document_id, E.id).execution_options(populate_existing=True))).all()]
    reverse = list((await session.execute(select(D).where(D.route == REVERSE, D.liability_period == period, D.status == ACTIVE)
                                          .order_by(D.id))).scalars())
    docs = {d.id: d for d in [*(d for _, d in moves), *reverse]}
    if more := {i for g in groups.values() for i in g.documents} - set(docs):
        docs.update({d.id: d for d in (await session.execute(select(D).where(D.id.in_(more)))).scalars()})
    notes = dict((await session.execute(select(D.id, D.credit_note_id).where(D.credit_note_id.is_not(None)))).all())
    uploaded = (await session.execute(select(Gstr2bImport.id).where(Gstr2bImport.period == period, Gstr2bImport.status == CURRENT)
                                      )).scalar_one_or_none() is not None
    out = Credit(period=period, uploaded=uploaded, held={k: v.model_copy() for k, v in held.items()})
    w = _Work(period, out, groups, joined, {notes[d]: m for d, m in months.items() if d in notes}, await filing.manual_note_table(session),
              docs, await engine.entries_of(session, docs))
    for e, d in moves:
        w.movement(e, d, w.by_hand)
    for key, g in groups.items():
        if g.lines[0].doc_type != CN:
            w.invoice(key, g)
    for g in groups.values():
        if g.lines[0].doc_type == CN:
            w.note(g)

    for d in reverse:
        out.liabilities.append(Liability(document_id=d.id, ref=d.source_ref, supplier_name=d.supplier_name, taxable=d.taxable,
                                         **Tax.of(d).heads()))
        w.pair(B1, "blocked", engine.balance(w.entries[d.id]).now[BLOCKED], d, None, above=A3)
    mine = [ln for ln, imp in lines if imp.period == period]
    for ln in mine:
        if ln.list == UNAVAILABLE and ln.doc_type != CN:
            w.row(D2, "unavailable", matching.line_tax(ln), None, ln)
    by_portal = {i for i, m in months.items() if m == period}
    for e, d in moves:
        if e.from_state == PENDING and e.to_state == BLOCKED and e.cause in (TIME_LIMIT, PLACE) and d.id not in by_portal:
            w.row(D2, "too_late", Tax.of(e), d)
    out.portal = {A3: _amount(_sum(matching.line_tax(ln) for ln in mine if ln.list == AVAILABLE and ln.reverse_charge and ln.doc_type != CN)),
                  A5: _amount(_sum(NONE.minus(g.tax) if g.lines[0].doc_type == CN else g.tax for g in groups.values())),
                  D2: _amount(_sum(matching.line_tax(ln) for ln in mine if ln.list == UNAVAILABLE and ln.doc_type != CN))}
    out.held = {k: v for k, v in out.held.items() if any(v.tax)}
    return out
