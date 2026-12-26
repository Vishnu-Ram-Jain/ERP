"""Compare the credit register with the uploaded GSTR-2B (GST Phase 2, section 4).

A line and a document are joined by the program only when the GSTIN, the kind and the invoice number are the same and
nothing else has them too. Everything less certain (another date, another number, another GSTIN of the same PAN) is only
suggested; a person decides, with a reason. A joined line never changes our purchase, and joining claims nothing.
"""
import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.modules.gst import options, periods
from app.modules.gst.document_models import MATCH_TOLERANCE
from app.modules.gst.service import values
from app.modules.itc import engine
from app.modules.itc.amounts import Tax
from app.modules.itc.models import (
    ACTIVE,
    AMENDMENT,
    AVAILABLE,
    CLAIMED,
    CURRENT,
    DIFFERENCE,
    EXACT,
    LATER,
    LINKED,
    PROBABLE,
    REVERSE,
    TEMPORARY,
    UNAVAILABLE,
    UNDONE,
    Gstr2bDocument,
    Gstr2bImport,
    ItcDocument,
    ItcMatch,
)
from app.modules.itc.register import doc_key

ENTITY = "itc_match"
CREDIT_LISTS = (AVAILABLE, UNAVAILABLE)        # a rejected or reversed line is shown, never joined
TOLERANCE = Decimal("1.00")
L, D, M = Gstr2bDocument, ItcDocument, ItcMatch


async def tolerance(session: AsyncSession) -> Decimal:
    v = await options.value_on(session, MATCH_TOLERANCE, business_today())
    return TOLERANCE if v is None else Decimal(v)


# ------------------------------------------------------------------ one line against one document
def identity(gstin: str, doc_type: str, key: str, day: dt.date | None) -> tuple:
    from app.modules.purchases.receipts import fy_code
    return gstin, doc_type, key, fy_code(day) if day else ""


def line_identity(ln: Gstr2bDocument) -> tuple:
    return identity(ln.supplier_gstin, ln.doc_type, ln.doc_key, ln.doc_date)


def original_identity(ln: Gstr2bDocument) -> tuple:
    """Of the invoice or note an amended line replaces."""
    return identity(ln.supplier_gstin, ln.doc_type, doc_key(ln.original_no), ln.original_date)


def document_identity(d: ItcDocument) -> tuple:
    return identity(d.supplier_gstin, d.doc_type, d.doc_key, d.doc_date)


def differences(ln: Gstr2bDocument, d: ItcDocument) -> dict[str, Decimal]:
    """GSTR-2B less our record."""
    return {f"diff_{k}": Decimal(getattr(ln, k)) - Decimal(getattr(d, k)) for k in ("taxable", "cgst", "sgst", "igst")}


def close(ln: Gstr2bDocument, d: ItcDocument, within: Decimal) -> bool:
    return all(abs(v) <= within for v in differences(ln, d).values())


def result_of(ln: Gstr2bDocument, d: ItcDocument, period: str, within: Decimal) -> str:
    """How sure the pair is; "" = these two do not belong together. ``period``: the month of the GSTR-2B."""
    if ln.doc_type != d.doc_type or ln.reverse_charge != (d.route == REVERSE) or not d.supplier_gstin:
        return ""
    same_number, same_amounts = bool(d.doc_key) and ln.doc_key == d.doc_key, close(ln, d, within)
    if ln.supplier_gstin == d.supplier_gstin:
        if ln.original_no and (same_number or d.doc_key == doc_key(ln.original_no)):
            return AMENDMENT
        if same_number and ln.doc_date == d.doc_date:
            return (LATER if period > periods.month_of(d.entry_date) else EXACT) if same_amounts else DIFFERENCE
        return PROBABLE if same_number or same_amounts else ""
    same_pan = ln.supplier_gstin[2:12] == d.supplier_gstin[2:12]
    return PROBABLE if same_pan and (same_number or same_amounts and ln.doc_date == d.doc_date) else ""


# ------------------------------------------------------------------ reading
async def current_lines(session: AsyncSession, *where) -> list[tuple[Gstr2bDocument, Gstr2bImport]]:
    return [tuple(r) for r in (await session.execute(
        select(L, Gstr2bImport).join(Gstr2bImport, Gstr2bImport.id == L.import_id).where(Gstr2bImport.status == CURRENT, *where)
        .order_by(Gstr2bImport.period, L.line_no))).all()]


async def amended(session: AsyncSession, gstins: Iterable[str]) -> set[tuple]:
    """The invoices and notes of these suppliers that a later GSTR-2B line replaced."""
    gstins = set(gstins)
    return {original_identity(ln) for ln, _ in await current_lines(
        session, L.supplier_gstin.in_(gstins), L.original_no != "", L.list.in_(CREDIT_LISTS))} if gstins else set()


async def active_matches(session: AsyncSession, *where) -> list[ItcMatch]:
    return list((await session.execute(select(M).where(M.status == ACTIVE, *where).order_by(M.id)
                                       .execution_options(populate_existing=True))).scalars())


async def match_of(session: AsyncSession, document_id: int) -> ItcMatch | None:
    return next(iter(await active_matches(session, M.itc_document_id == document_id)), None)


# ------------------------------------------------------------------ writing
async def add(session: AsyncSession, ln: Gstr2bDocument, d: ItcDocument | None, decision: str, result: str, actor: int, *,
              automatic: bool, reason: str = "") -> ItcMatch:
    m = ItcMatch(gstr2b_document_id=ln.id, itc_document_id=d.id if d is not None else None, decision=decision, result=result,
                 automatic=automatic, reason=reason, status=ACTIVE, created_by=actor, **(differences(ln, d) if d is not None else {}))
    session.add(m)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="match", entity_type=ENTITY, entity_id=m.id, after=values(m))
    return m


async def undo(session: AsyncSession, m: ItcMatch, reason: str, actor: int) -> None:
    before = values(m)
    m.status, m.undone_at, m.undone_by, m.undo_reason = UNDONE, dt.datetime.now(dt.timezone.utc), actor, reason
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="undo", entity_type=ENTITY, entity_id=m.id, before=before, after=values(m))


def final(reg: engine.Register) -> bool:
    """GST of this document was claimed in a recorded return."""
    b = reg.balance
    return bool(b.posted[CLAIMED].plus(b.posted[TEMPORARY]).total)


async def forget(session: AsyncSession, reg: engine.Register, reason: str, *, always: bool = False) -> None:
    """Our record changed: its line is compared again, and a confirmation whose return is not recorded yet is taken back.
    The line of a claim already filed stays as the proof of it."""
    m = await match_of(session, reg.doc.id)
    if final(reg):
        return
    await reg.unconfirm(reason)
    if m is not None and (always or m.automatic):
        await undo(session, m, reason, reg.actor)


# ------------------------------------------------------------------ joining by the program
@dataclass
class _Pair:
    line: Gstr2bDocument
    doc: ItcDocument
    result: str


async def _certain(session: AsyncSession, docs: Iterable[ItcDocument]) -> list[_Pair]:
    """The pairs that are certain: one line and one document with this supplier, kind, number and date."""
    docs = [d for d in docs if d.supplier_gstin and d.doc_key and d.doc_date and d.status == ACTIVE]
    if not docs:
        return []
    gstins = {d.supplier_gstin for d in docs}
    lines = await current_lines(session, L.supplier_gstin.in_(gstins), L.list.in_(CREDIT_LISTS))
    taken = await active_matches(session, M.gstr2b_document_id.in_([ln.id for ln, _ in lines])) if lines else []
    used, joined = {m.gstr2b_document_id for m in taken}, {m.itc_document_id for m in taken if m.itc_document_id}
    ours: dict[tuple, int] = {}
    for d in (await session.execute(select(D).where(D.status == ACTIVE, D.supplier_gstin.in_(gstins)))).scalars():
        ours[document_identity(d)] = ours.get(document_identity(d), 0) + 1
    found: dict[tuple, list[tuple[Gstr2bDocument, Gstr2bImport]]] = {}
    for ln, imp in lines:
        found.setdefault(line_identity(ln), []).append((ln, imp))
        if ln.original_no and doc_key(ln.original_no) != ln.doc_key:
            found.setdefault(original_identity(ln), []).append((ln, imp))
    within = await tolerance(session)
    out = []
    for d in docs:
        key = document_identity(d)
        lines_of = found.get(key, [])
        if ours.get(key, 0) != 1 or not lines_of or d.id in joined:
            continue
        # The supplier's amendment takes the place of the invoice it amends; two plain lines are a duplicate for a person.
        plain, amended = [x for x in lines_of if not x[0].original_no], [x for x in lines_of if x[0].original_no]
        if len(plain) > 1 or len(amended) > 1:
            continue
        ln, imp = (amended or plain)[0]
        result = result_of(ln, d, imp.period, within)
        if ln.id not in used and result in (EXACT, LATER, DIFFERENCE, AMENDMENT):
            out.append(_Pair(ln, d, result))
            used.add(ln.id)
    return out


async def rematch(session: AsyncSession, reg: engine.Register) -> None:
    """A document was recorded or changed: is it in a GSTR-2B that was uploaded before?"""
    if reg.doc.status == ACTIVE and await match_of(session, reg.doc.id) is None:
        for p in await _certain(session, [reg.doc]):
            await add(session, p.line, p.doc, LINKED, p.result, reg.actor, automatic=True)


async def join_all(session: AsyncSession, gstins: set[str], actor: int) -> int:
    """After an upload: every document of these suppliers that has no line yet."""
    ids = list((await session.execute(select(D.id).where(D.status == ACTIVE, D.supplier_gstin.in_(gstins),
                                                         ~select(M.id).where(M.itc_document_id == D.id, M.status == ACTIVE).exists())
                                      )).scalars()) if gstins else []
    if not ids:
        return 0
    pairs = await _certain(session, await engine.lock(session, ids))
    for p in pairs:
        await add(session, p.line, p.doc, LINKED, p.result, actor, automatic=True)
    return len(pairs)


async def amendments(session: AsyncSession, lines: list[Gstr2bDocument], actor: int) -> int:
    """An amended invoice or note takes over the document joined to the original line, with the difference shown. A claim
    not filed yet is taken back, to be confirmed again on the supplier's new figures."""
    n = 0
    amended = [ln for ln in lines if ln.original_no and ln.list in CREDIT_LISTS]
    if not amended:
        return 0
    within = await tolerance(session)
    earlier = await active_matches(session, M.itc_document_id.is_not(None), M.itc_document_id.in_(
        select(D.id).where(D.supplier_gstin.in_({ln.supplier_gstin for ln in amended}))))
    regs = await engine.opened(session, {m.itc_document_id for m in earlier}, actor)
    periods_of = {i.id: i.period for i in (await session.execute(select(Gstr2bImport).where(
        Gstr2bImport.id.in_({ln.import_id for ln in amended})))).scalars()}
    for ln in amended:
        pairs = [(m, regs[m.itc_document_id]) for m in earlier
                 if m.status == ACTIVE and result_of(ln, regs[m.itc_document_id].doc, periods_of[ln.import_id], within) == AMENDMENT]
        if len(pairs) != 1:
            continue
        m, reg = pairs[0]
        if not final(reg):
            await reg.unconfirm("Amended by the supplier")
        await undo(session, m, "Amended by the supplier", actor)
        await add(session, ln, reg.doc, LINKED, AMENDMENT, actor, automatic=True)
        n += 1
    return n


def line_tax(ln: Gstr2bDocument) -> Tax:
    return Tax.of(ln)
