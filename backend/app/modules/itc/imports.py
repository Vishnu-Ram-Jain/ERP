"""Upload a GSTR-2B: check, preview, confirm (GST Phase 2, section 4). Our purchases are never changed.

``check`` saves nothing. ``save`` reads the same files again and saves all or nothing. A newer file of a month replaces the
earlier one, which stays readable; decisions on documents that did not change are carried over. The file itself is kept in
the private storage folder; it is never served and never part of the repository.
"""
import datetime as dt
import io
import re
import zipfile
from dataclasses import asdict
from decimal import Decimal

from fastapi import UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.core.exceptions import ConflictError, ValidationError
from app.core.uploads import FileTooLargeError, storage_root
from app.modules.gst import options, periods
from app.modules.gst import service as gst
from app.modules.gst.returns import last_day
from app.modules.itc import engine, gstr2b_file, matching
from app.modules.itc.models import CURRENT, HEADS, LINKED, SUPERSEDED, Gstr2bDocument, Gstr2bImport

ENTITY = "gstr2b_import"
_CHUNK = 64 * 1024
_KEY = re.compile(r"^gstr2b/[0-9a-f]{64}\.zip$")
_SAME = ("section", "list", "supplier_gstin", "doc_type", "doc_no", "doc_date", "reverse_charge", "taxable", *HEADS)


class SectionOut(BaseModel):
    list: str
    section: str
    name: str
    documents: int
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal


class ChangeOut(BaseModel):
    kind: str                                  # new | changed | missing
    supplier_gstin: str
    supplier_name: str
    doc_type: str
    doc_no: str
    doc_date: dt.date
    tax: Decimal
    earlier_tax: Decimal | None = None


class CheckOut(BaseModel):
    """What the file holds and what saving it would do. Nothing is saved yet."""
    period: str
    sha256: str
    layout: str
    generated_on: dt.date | None
    parts: int
    documents: int
    sections: list[SectionOut]
    replaces: int | None                       # the version it replaces
    changes: list[ChangeOut]                   # against that version; empty for the first file
    month_filed: bool


class ImportOut(BaseModel):
    id: int
    period: str
    version: int
    status: str
    parts: int
    generated_on: dt.date | None
    documents: int
    sections: list[SectionOut]
    created_at: dt.datetime
    created_by_name: str


class SavedOut(BaseModel):
    imported: ImportOut
    joined: int
    carried_over: int
    changes: list[ChangeOut]


async def contents(files: list[UploadFile]) -> list[bytes]:
    if not 1 <= len(files) <= gstr2b_file.MAX_PARTS:
        raise ValidationError(f"Choose the GSTR-2B file, or all its parts (at most {gstr2b_file.MAX_PARTS}).")
    out, total = [], 0
    for f in files:
        buf = bytearray()
        while chunk := await f.read(_CHUNK):
            buf += chunk
            total += len(chunk)
            if len(buf) > gstr2b_file.MAX_BYTES or total > 4 * gstr2b_file.MAX_BYTES:
                raise FileTooLargeError("The GSTR-2B file is too large. Nothing was saved.")
        if not buf:
            raise ValidationError("The file is empty. Nothing was saved.")
        out.append(bytes(buf))
    return out


def sections(totals: dict) -> list[SectionOut]:
    out = []
    for key, t in totals.items():
        listed, section = key.split(":")
        out.append(SectionOut(list=listed, section=section, name=gstr2b_file.NAMES[section], **t))
    return sorted(out, key=lambda s: (s.list, s.section))


async def _allowed(session: AsyncSession, f: gstr2b_file.File, period: str) -> None:
    if f.period != period:
        raise ValidationError(f"This file is the GSTR-2B of {f.period}, not of {period}. Nothing was saved.")
    await options.check_month(session, period)
    reg = await gst.registration_on(session, _day_of(period))
    if reg is None:
        raise ValidationError("The shop's GST registration is not entered. Nothing was saved.")
    if f.gstin != reg.gstin:
        raise ValidationError("This GSTR-2B belongs to another GSTIN, not to the shop's. Nothing was saved.")


def _day_of(period: str) -> dt.date:
    return min(last_day(period), business_today())


async def _known(session: AsyncSession, sha: str) -> None:
    row = (await session.execute(select(Gstr2bImport).where(Gstr2bImport.sha256 == sha))).scalar_one_or_none()
    if row is not None:
        raise ConflictError(f"This file was already uploaded for {row.period} (version {row.version}). Nothing was saved.")


async def _current(session: AsyncSession, period: str) -> Gstr2bImport | None:
    return (await session.execute(select(Gstr2bImport).where(
        Gstr2bImport.period == period, Gstr2bImport.status == CURRENT).execution_options(populate_existing=True))).scalar_one_or_none()


async def _lines(session: AsyncSession, import_id: int) -> list[Gstr2bDocument]:
    return list((await session.execute(select(Gstr2bDocument).where(Gstr2bDocument.import_id == import_id)
                                       .order_by(Gstr2bDocument.line_no))).scalars())


def _key(ln) -> tuple:
    return tuple(getattr(ln, k) for k in _SAME)


def _tax(ln) -> Decimal:
    return ln.cgst + ln.sgst + ln.igst


def _changes(old: list, new: list) -> list[ChangeOut]:
    """Documents that are new, have other figures, or are gone, compared with the earlier file of the month."""
    def who(ln) -> tuple:
        return ln.list, ln.section, ln.supplier_gstin, ln.doc_type, ln.doc_no
    before: dict[tuple, list] = {}
    for ln in old:
        before.setdefault(who(ln), []).append(ln)
    out = []

    def row(kind, ln, earlier=None) -> ChangeOut:
        return ChangeOut(kind=kind, supplier_gstin=ln.supplier_gstin, supplier_name=ln.supplier_name, doc_type=ln.doc_type,
                         doc_no=ln.doc_no, doc_date=ln.doc_date, tax=_tax(ln), earlier_tax=earlier)
    for ln in new:
        same = before.get(who(ln))
        if not same:
            out.append(row("new", ln))
            continue
        was = next((x for x in same if _key(x) == _key(ln)), same[0])
        same.remove(was)
        if _key(was) != _key(ln):
            out.append(row("changed", ln, _tax(was)))
    return out + [row("missing", ln, _tax(ln)) for left in before.values() for ln in left]


async def check(session: AsyncSession, period: str, parts: list[bytes]) -> CheckOut:
    f = gstr2b_file.read(parts)
    await _allowed(session, f, period)
    await _known(session, f.sha256)
    now = await _current(session, period)
    return CheckOut(period=period, sha256=f.sha256, layout=f.layout, generated_on=f.generated_on, parts=f.parts,
                    documents=len(f.lines), sections=sections(f.totals), replaces=now.version if now else None,
                    changes=_changes(await _lines(session, now.id), f.lines) if now else [],
                    month_filed=period in await engine.filed_months(session))


def _store(sha: str, parts: list[bytes]) -> str:
    key = f"gstr2b/{sha}.zip"
    assert _KEY.match(key)
    path = storage_root() / key
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, p in enumerate(parts, start=1):
                z.writestr(f"part-{n}.json", p)
        path.write_bytes(buf.getvalue())
    return key


async def save(session: AsyncSession, period: str, parts: list[bytes], sha256: str, actor: int) -> SavedOut:
    f = gstr2b_file.read(parts)
    if f.sha256 != sha256:
        raise ConflictError("These are not the files that were checked. Check them again. Nothing was saved.")
    await _allowed(session, f, period)
    await periods.lock(session, period)                     # one upload at a time for a month
    await _known(session, f.sha256)
    old = await _current(session, period)
    version = 1 + ((await session.execute(select(func.max(Gstr2bImport.version)).where(Gstr2bImport.period == period))).scalar_one()
                   or 0)
    if old is not None:
        old.status = SUPERSEDED
        await session.flush()
    row = Gstr2bImport(period=period, version=version, sha256=f.sha256, file_key=_store(f.sha256, parts), layout=f.layout,
                       parts=f.parts, generated_on=f.generated_on, document_count=len(f.lines), totals=f.totals, status=CURRENT,
                       created_by=actor)
    session.add(row)
    try:
        await session.flush()
    except IntegrityError:
        raise ConflictError("This file was uploaded by someone else at the same moment. Load the page again. Nothing was saved.") from None
    lines = [Gstr2bDocument(import_id=row.id, line_no=n, **asdict(ln)) for n, ln in enumerate(f.lines, start=1)]
    session.add_all(lines)
    await session.flush()
    changes, carried = [], 0
    if old is not None:
        before = await _lines(session, old.id)
        changes = _changes(before, f.lines)
        carried = await _carry_over(session, before, lines, actor)
    joined = await matching.amendments(session, lines, actor)
    joined += await matching.join_all(session, {ln.supplier_gstin for ln in lines}, actor)
    await record_audit(session, actor_user_id=actor, action="import", entity_type=ENTITY, entity_id=row.id,
                       before={"version": old.version} if old is not None else None,
                       after={"period": period, "version": version, "sha256": f.sha256, "documents": len(lines),
                              "totals": f.totals, "joined": joined, "carried_over": carried, "changes": len(changes)})
    await session.commit()
    return SavedOut(imported=(await listing(session, period))[0], joined=joined, carried_over=carried, changes=changes)


async def _carry_over(session: AsyncSession, before: list[Gstr2bDocument], after: list[Gstr2bDocument], actor: int) -> int:
    """Decisions on unchanged documents move to the new file. A changed or missing one is decided again: a claim that is
    not filed yet goes back to pending, a filed claim stays and is listed."""
    earlier = {ln.id: ln for ln in before}
    decided = await matching.active_matches(session, matching.M.gstr2b_document_id.in_(earlier)) if earlier else []
    regs = await engine.opened(session, {m.itc_document_id for m in decided if m.itc_document_id}, actor)
    fresh: dict[tuple, list[Gstr2bDocument]] = {}
    for ln in after:
        fresh.setdefault(_key(ln), []).append(ln)
    n, now = 0, {}
    for m in decided:
        was = m.gstr2b_document_id
        if was not in now:                                 # several of our documents may share one line
            left = fresh.get(_key(earlier[was]))
            now[was] = left.pop(0) if left else None
        same = now[was]
        await matching.undo(session, m, "Replaced by a newer GSTR-2B", actor)
        reg = regs.get(m.itc_document_id)
        if same is not None:
            await matching.add(session, same, reg.doc if reg else None, m.decision, m.result, actor, automatic=m.automatic,
                               reason=m.reason)
            n += 1
        elif m.decision == LINKED and not matching.final(reg):
            await reg.unconfirm("Changed or missing in the newer GSTR-2B")
    return n


async def listing(session: AsyncSession, period: str | None = None) -> list[ImportOut]:
    from app.modules.sales.service import user_names
    stmt = select(Gstr2bImport).order_by(Gstr2bImport.period.desc(), Gstr2bImport.version.desc())
    if period:
        stmt = stmt.where(Gstr2bImport.period == period)
    rows = list((await session.execute(stmt)).scalars())
    names = await user_names(session, {r.created_by for r in rows})
    return [ImportOut(id=r.id, period=r.period, version=r.version, status=r.status, parts=r.parts, generated_on=r.generated_on,
                      documents=r.document_count, sections=sections(r.totals), created_at=r.created_at,
                      created_by_name=names.get(r.created_by, "")) for r in rows]
