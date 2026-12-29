"""The input credit register: how GST moves between its states (GST Phase 2, section 3 of the design).

The one place that writes ``itc_entries``. A caller locks the document (``lock``) and then calls the steps below; nothing
here commits. The amount in a state is the sum of the document's entries, so the parts always add up to the GST recorded
and no amount can be in two states.

* A movement for a return is *planned* until that month's GSTR-3B is recorded, then *posted*. A planned one can be
  withdrawn; a posted one never changes.
* A document may be held back for several reasons at once (unpaid 180 days, supplier has not filed, ...). Each reason is
  its own record with its amount (the part of the document's GST that may not be claimed meanwhile) and its evidence. What
  is held back is the largest amount any open reason asks for, never their sum, so nothing is reversed twice; ending one
  reason frees only what no other reason still holds. Pending GST is held back first; claimed credit is given back only as
  far as that is not enough.
"""
import datetime as dt
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.gst.document_models import GSTR3B_FILED, GstPeriod
from app.modules.gst.periods import month_of
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import (
    BLOCKED,
    CLAIMED,
    CONFIRMED,
    CORRECTION,
    CURED,
    ELIGIBLE,
    FILED_CLAIM,
    MOVE,
    NOTE,
    PENDING,
    PERMANENT,
    PLANNED,
    POSTED,
    REASON,
    RECORDED,
    REDUCED,
    REMOVED,
    STATES,
    TEMPORARY,
    UNPAID,
    WITHDRAWN,
    ItcDocument,
    ItcEntry,
)

NAMES = {PENDING: "pending", ELIGIBLE: "eligible", CLAIMED: "claimed", BLOCKED: "blocked", TEMPORARY: "temporarily reversed",
         PERMANENT: "permanently reversed", REDUCED: "reduced by credit notes", REMOVED: "removed"}


@dataclass
class Balance:
    """Where the GST of one document is. ``now`` counts planned movements too: they are reserved."""
    now: dict[str, Tax]
    posted: dict[str, Tax]
    reasons: list[ItcEntry] = field(default_factory=list)          # the open ones

    @property
    def in_play(self) -> Tax:
        """What can still be credit: not blocked, not lost for good, not taken off."""
        return self.now[PENDING].plus(self.now[ELIGIBLE]).plus(self.now[CLAIMED]).plus(self.now[TEMPORARY])

    @property
    def recorded(self) -> Tax:
        """The GST of the document as our records have it, with what credit notes took off since."""
        out = NONE
        for s in STATES:
            if s != REMOVED:
                out = out.plus(self.now[s])
        return out

    @property
    def held(self) -> Tax:
        """What the open reasons hold back together: the largest, for each part."""
        out = NONE
        for r in self.reasons:
            out = out.higher(Tax.of(r))
        return out.lower(self.in_play)

    @property
    def allowed(self) -> Tax:
        """The most that may stand as claimed credit now."""
        return self.in_play.minus(self.held)

    @property
    def to_be_reversed(self) -> Tax:
        """How much of the claimed credit must stand reversed now."""
        taken = self.now[CLAIMED].plus(self.now[TEMPORARY])
        return taken.minus(self.allowed).above_zero()

    @property
    def claimable(self) -> Tax:
        """What may still be confirmed as eligible: pending, less what a reason holds back."""
        return self.allowed.minus(self.now[CLAIMED]).minus(self.now[ELIGIBLE]).above_zero().lower(self.now[PENDING])

    @property
    def pending_held(self) -> bool:
        """Pending GST that an open reason holds back altogether."""
        return bool(self.reasons) and bool(self.now[PENDING].total) and not self.claimable.total


def balance(entries: Iterable[ItcEntry]) -> Balance:
    now, posted = dict.fromkeys(STATES, NONE), dict.fromkeys(STATES, NONE)
    live = [e for e in entries if e.status != WITHDRAWN]
    ended = {e.reverses_id for e in live if e.kind == REASON and e.cause == CURED}
    for e in live:
        if e.kind != MOVE:
            continue
        for sums in (now, posted) if e.status == POSTED else (now,):
            if e.from_state is not None:
                sums[e.from_state] = sums[e.from_state].minus(Tax.of(e))
            sums[e.to_state] = sums[e.to_state].plus(Tax.of(e))
    return Balance(now, posted, [e for e in live if e.kind == REASON and e.cause != CURED and e.id not in ended])


# ------------------------------------------------------------------ reading and locks
async def entries_of(session: AsyncSession, ids: Iterable[int]) -> dict[int, list[ItcEntry]]:
    out: dict[int, list[ItcEntry]] = {i: [] for i in ids}
    keys = list(out)
    for n in range(0, len(keys), 500):
        for e in (await session.execute(select(ItcEntry).where(ItcEntry.document_id.in_(keys[n:n + 500])).order_by(ItcEntry.id)
                                        .execution_options(populate_existing=True))).scalars():
            out[e.document_id].append(e)
    return out


async def lock(session: AsyncSession, ids: Iterable[int]) -> list[ItcDocument]:
    """Lock documents, always in the order of their ids. The GST month, when one is needed, is locked before."""
    ids = sorted(set(ids))
    for i in ids:
        await lock_row(session, ItcDocument, i)
    rows = list((await session.execute(select(ItcDocument).where(ItcDocument.id.in_(ids)).order_by(ItcDocument.id)
                                       .execution_options(populate_existing=True))).scalars())
    if len(rows) != len(ids):
        raise NotFoundError("Input credit record not found")
    return rows


async def filed_months(session: AsyncSession) -> set[str]:
    return set((await session.execute(select(GstPeriod.period).where(GstPeriod.status == GSTR3B_FILED))).scalars())


async def open_month(session: AsyncSession, earliest: str) -> str:
    """The first month from ``earliest`` on whose GSTR-3B is not recorded yet."""
    from app.modules.gst.returns import next_month
    done, p = await filed_months(session), earliest
    while p in done:
        p = next_month(p)
    return p


async def lock_unfiled(session: AsyncSession, period: str) -> None:
    """Lock the month a movement is reported in. Unlike a tax document, credit may be decided after GSTR-1 is filed."""
    from app.modules.gst import periods
    row = await periods.lock(session, period)
    if row.status == GSTR3B_FILED:
        raise ConflictError(f"The GSTR-3B of {period} is already recorded, so its credit cannot change. Choose the next open "
                            "month. Nothing was saved.")


# ------------------------------------------------------------------ writing
@dataclass
class Register:
    """One locked document with its entries. Every step checks the amount left in the state it takes from."""
    session: AsyncSession
    doc: ItcDocument
    entries: list[ItcEntry]
    actor: int
    today: dt.date = field(default_factory=business_today)
    about: object | None = None                # the gift or the lost goods this is about: the cost goes there (``gifts.About``)

    @property
    def balance(self) -> Balance:
        return balance(self.entries)

    async def _add(self, **values) -> ItcEntry:
        e = ItcEntry(document_id=self.doc.id, entry_date=values.pop("entry_date", self.today), created_by=self.actor, **values)
        self.session.add(e)
        await self.session.flush()
        self.entries.append(e)
        if e.kind == MOVE:
            from app.modules.itc import cost
            await cost.follow(self, e)
        return e

    async def _undo(self, e: ItcEntry) -> None:
        e.status = WITHDRAWN
        self._whole()
        await self.session.flush()
        if e.kind == MOVE:
            from app.modules.itc import cost
            await cost.undo(self, e)

    async def move(self, amount: Tax, source: str | None, target: str, cause: str, *, period: str | None = None,
                   planned: bool = False, reason: str = "", **more) -> ItcEntry | None:
        if not amount.total:
            return None
        left = self.balance.now
        if not NONE.within(amount) or source is not None and not amount.within(left[source]):
            have = left[source] if source is not None else NONE
            raise ConflictError(f"Only {have.total:,.2f} of the GST of {self.doc.doc_no or self.doc.source_ref} is "
                                f"{NAMES.get(source, '')} (CGST {have.cgst:,.2f}, SGST {have.sgst:,.2f}, IGST {have.igst:,.2f}). "
                                "Nothing was saved.")
        return await self._add(kind=MOVE, from_state=source, to_state=target, cause=cause, period=period or month_of(self.today),
                               status=PLANNED if planned else POSTED, reason=reason, **amount.heads(), **more)

    # .............................................. recorded, amended, cancelled
    async def record(self, wanted: Tax, cause: str = RECORDED, reason: str = "") -> Tax:
        """Bring the GST recorded to ``wanted``. What is already claimed or decided is left alone; the part that could not
        be taken off is returned and is listed as an exception."""
        change = wanted.minus(self.balance.recorded)
        await self.move(change.above_zero(), None, PENDING, cause, reason=reason)
        less = NONE.minus(change).above_zero()
        if less.total:
            less = less.minus(await self._take(less, PENDING, cause, reason))
        if less.total and self.balance.now[ELIGIBLE].plus(self.planned_claims()).total:
            await self.unconfirm(reason or "Our record was changed")
            less = less.minus(await self._take(less, PENDING, cause, reason))
        if less.total:
            less = less.minus(await self._take(less, BLOCKED, cause, reason))
        return less

    async def _take(self, amount: Tax, source: str, cause: str, reason: str) -> Tax:
        part = amount.lower(self.balance.now[source])
        await self.move(part, source, REMOVED, cause, reason=reason)
        return part

    # .............................................. confirmed and claimed
    def _plans(self, source: str | None = None, target: str | None = None) -> list[ItcEntry]:
        return [e for e in self.entries if e.status == PLANNED and e.kind == MOVE and (source is None or e.from_state == source)
                and (target is None or e.to_state == target)]

    def planned_claims(self) -> Tax:
        out = NONE
        for e in self._plans(ELIGIBLE, CLAIMED):
            out = out.plus(Tax.of(e))
        return out

    async def confirm(self, amount: Tax, period: str, reason: str = "") -> None:
        """Eligible, and claimed in the GSTR-3B of ``period`` once that is recorded."""
        if not amount.total or not amount.within(self.balance.claimable):
            raise ConflictError(f"There is not that much GST left to confirm on {self.doc.doc_no or self.doc.source_ref}. Load the "
                                "page again. Nothing was saved.")
        await self.move(amount, PENDING, ELIGIBLE, CONFIRMED, period=period, reason=reason)
        await self.move(amount, ELIGIBLE, CLAIMED, FILED_CLAIM, period=period, planned=True, reason=reason)

    async def unconfirm(self, reason: str) -> Tax:
        """Take back a confirmation whose return is not recorded yet: the GST is pending again."""
        for e in self._plans(ELIGIBLE, CLAIMED):
            await self.withdraw(e)
        back = self.balance.now[ELIGIBLE]
        await self.move(back, ELIGIBLE, PENDING, CORRECTION, reason=reason)
        return back

    async def withdraw(self, e: ItcEntry) -> None:
        """Take back a plan. Refused when a later step already uses what it moved."""
        await self._undo(e)

    def _whole(self) -> None:
        if not all(NONE.within(v) for v in self.balance.now.values()):
            raise ConflictError(f"A later step on {self.doc.doc_no or self.doc.source_ref} depends on this one. Undo that first. "
                                "Nothing was saved.")

    # .............................................. blocked
    async def block(self, amount: Tax, cause: str, period: str, reason: str) -> None:
        """Never claimable. Pending GST is blocked; a confirmation not yet filed is taken back first."""
        if not amount.within(self.balance.now[PENDING]):
            await self.unconfirm(reason)
        await self.move(amount, PENDING, BLOCKED, cause, period=period, reason=reason)

    async def unblock(self, amount: Tax, period: str, reason: str) -> None:
        await self.move(amount, BLOCKED, PENDING, CORRECTION, period=period, reason=reason)

    # .............................................. held back for a reason, given back, claimed again
    async def hold(self, amount: Tax, cause: str, period: str, reason: str, **evidence) -> ItcEntry:
        """A new reason. The claimed part it adds to what is already reversed goes back in ``period``."""
        r = await self._add(kind=REASON, from_state=None, to_state=TEMPORARY, cause=cause, period=period, status=PLANNED,
                            reason=reason, **amount.heads(), calculation=evidence.get("calculation"))
        if any(e.period >= period for e in self._plans(ELIGIBLE, CLAIMED)):      # an earlier return keeps its claim
            await self._trim_claim(reason)
        await self.settle(cause, period, reason, **evidence)
        return r

    async def cure(self, r: ItcEntry, period: str, reason: str, calculation: dict | None = None, *, keep: bool = False) -> None:
        """End one reason. What no other reason holds may be claimed again (``settle``). One whose return is not recorded yet
        is simply withdrawn, unless ``keep``: the return must show it and its end."""
        if r not in self.balance.reasons:
            raise ConflictError("This reason has already ended. Load the page again. Nothing was saved.")
        if r.status == PLANNED and not keep:
            await self.withdraw(r)
            return
        await self._add(kind=REASON, from_state=None, to_state=TEMPORARY, cause=CURED, period=period, status=PLANNED, reason=reason,
                        reverses_id=r.id, calculation=calculation, **Tax.of(r).heads())

    async def rehold(self, cause: str, amount: Tax, period: str, reason: str, *, redo: bool, calculation: dict | None = None) -> None:
        """The reason ``cause`` now holds ``amount``: more, less, or nothing. ``redo``: a decision whose return is not filed
        yet was wrong and is made again in the same return. Otherwise the return keeps both steps, as the law reports them."""
        was = next((r for r in self.balance.reasons if r.cause == cause), None)
        if was is not None:
            await self.cure(was, period, reason, calculation, keep=not redo)
        if amount.total:
            await self._add(kind=REASON, from_state=None, to_state=TEMPORARY, cause=cause, period=period, status=PLANNED,
                            reason=reason, calculation=calculation, **amount.heads())
            if any(e.period >= period for e in self._plans(ELIGIBLE, CLAIMED)):
                await self._trim_claim(reason)
        more = self.balance.to_be_reversed.minus(self.balance.now[TEMPORARY]).above_zero().total
        await self.settle(cause if more else CURED, period, reason, net=redo, calculation=calculation)

    async def settle(self, cause: str, period: str, reason: str, *, net: bool = True, **evidence) -> Tax:
        """Bring the credit given back to what the open reasons ask for. ``net``: a plan the other way that is not filed yet
        is taken back first, so one return never shows a reversal and its reclaim. Returns what was newly planned."""
        change = self.balance.to_be_reversed.minus(self.balance.now[TEMPORARY])
        out = NONE
        for amount, source, target in ((change.above_zero(), CLAIMED, TEMPORARY), (NONE.minus(change).above_zero(), TEMPORARY, CLAIMED)):
            if not amount.total:
                continue
            for e in reversed(self._plans(target, source)) if net else ():
                back = Tax.of(e)
                if not amount.above_zero().lower(back).total:
                    continue
                e.status = WITHDRAWN                                   # the part still needed is planned again just below
                await self.session.flush()
                amount = amount.minus(back)
                over = NONE.minus(amount).above_zero()
                if over.total:                                             # only a part of that plan was too much
                    await self.move(over, target, source, e.cause, period=e.period, planned=True, reason=e.reason,
                                    calculation=e.calculation)
                    amount = amount.above_zero()
                self._whole()
            e = await self.move(amount, source, target, cause, period=period, planned=True, reason=reason, **evidence)
            out = out.plus(Tax.of(e)) if e is not None else out
        return out

    async def _trim_claim(self, reason: str) -> None:
        """A claim that is only planned is lowered instead of being claimed and given back in the same return."""
        plans = self._plans(ELIGIBLE, CLAIMED)
        filed = self.balance.posted[CLAIMED]
        allowed = self.balance.allowed.minus(filed).above_zero()
        planned = self.planned_claims()
        if planned.within(allowed):
            return
        period = plans[0].period
        await self.unconfirm(reason)
        keep = planned.lower(self.balance.claimable)
        if keep.total:
            await self.confirm(keep, period, reason)

    # .............................................. the supplier's credit note
    async def reduce(self, amount: Tax, note_id: int, period: str, reason: str, unpaid: Callable[[Tax], Tax]) -> Tax:
        """The supplier took ``amount`` of this GST off with a credit note received in ``period``. First what is already given
        back beyond the unpaid share of what is kept, so nothing is reversed twice; then the claimed credit, which goes back
        in ``period``; then what was never claimed. ``unpaid``: what the 180-day rule holds of the GST left. A claim planned
        for ``period`` or later is lowered instead. Returns what could not be taken off."""
        plans = [e for e in self._plans(ELIGIBLE, CLAIMED) if e.period >= period]
        planned = self.planned_claims() if plans else NONE
        if plans:
            await self.unconfirm(reason)
        b = self.balance
        used = amount.lower(b.in_play)
        kept = b.in_play.minus(used)
        given_back, claimed = b.now[TEMPORARY], b.now[CLAIMED]
        others = NONE
        for r in b.reasons:
            if r.cause != UNPAID:
                others = others.higher(Tax.of(r))
        held = unpaid(kept).higher(others).lower(kept)
        pending = b.now[PENDING].minus(used.minus(given_back.plus(claimed)).above_zero()).above_zero()
        still = held.minus(pending).above_zero().lower(kept)
        left = amount
        # The first three cover everything still in play; a larger note goes on to what is blocked or lost for good.
        for source, most, plan in ((TEMPORARY, given_back.minus(still).above_zero(), True), (CLAIMED, claimed, True),
                                   (PENDING, b.now[PENDING], False), (BLOCKED, b.now[BLOCKED], False), (PERMANENT, b.now[PERMANENT], True)):
            part = left.lower(most)
            await self.move(part, source, REDUCED, NOTE, period=period, planned=plan, reason=reason, credit_note_id=note_id)
            left = left.minus(part)
        await self.keep_unpaid(unpaid(self.balance.in_play), period, reason)
        if planned.total:
            again = planned.lower(self.balance.claimable)
            if again.total:
                await self.confirm(again, plans[0].period, reason)
        return left

    async def restore(self, note_id: int, period: str, reason: str, unpaid: Callable[[Tax], Tax]) -> None:
        """The credit note was cancelled: what it took off comes back. A step already filed is answered in ``period``."""
        mine = [e for e in self.entries if e.credit_note_id == note_id and e.kind == MOVE and e.to_state == REDUCED
                and e.status != WITHDRAWN]
        for e in mine:
            if e.status == PLANNED:
                await self._undo(e)
            else:
                await self.move(Tax.of(e), REDUCED, e.from_state, CORRECTION, period=period, reason=reason, credit_note_id=note_id,
                                planned=e.from_state in (CLAIMED, TEMPORARY, PERMANENT), reverses_id=e.id)
        await self.keep_unpaid(unpaid(self.balance.in_play), period, reason)

    async def keep_unpaid(self, hold: Tax, period: str, reason: str) -> None:
        """After a credit note, the 180-day reason holds the unpaid share of what is left. Nothing is claimed again by this:
        what is given back beyond that share stays held until a person confirms the reclaim."""
        b = self.balance
        was = next((r for r in b.reasons if r.cause == UNPAID), None)
        others = NONE
        for r in b.reasons:
            if r is not was:
                others = others.higher(Tax.of(r))
        back, pending = b.now[TEMPORARY], b.now[PENDING].plus(b.now[ELIGIBLE])
        explained = others.minus(pending).above_zero()
        beyond = Tax(*(p + t if t > x else Decimal(0) for p, t, x in zip(pending, back, explained)))
        if was is None and not beyond.total:
            return
        want = hold.higher(beyond).lower(b.in_play)
        if was is not None:
            if Tax.of(was) == want:
                return
            await self.cure(was, period, reason, None)
        if want.total:
            await self._add(kind=REASON, from_state=None, to_state=TEMPORARY, cause=UNPAID, period=period, status=PLANNED,
                            reason=reason, **want.heads())

    async def never(self, amount: Tax, cause: str, period: str, reason: str, *, given_back: bool = False) -> None:
        """GST that can never be claimed: what is not claimed yet is blocked, the rest is given back for good. A claim that is
        only planned stays planned for what is left of it."""
        planned = self.planned_claims()
        month = next((e.period for e in self._plans(ELIGIBLE, CLAIMED)), period)
        now = self.balance.now
        first = NONE if given_back else amount.lower(now[PENDING].plus(now[ELIGIBLE]).plus(planned))
        if first.total:
            await self.block(first, cause, period, reason)
            again = planned.minus(self.planned_claims()).lower(self.balance.claimable)
            if again.total:
                await self.confirm(again, month, reason)
        await self.lose(amount.minus(first), cause, period, reason, given_back=given_back)

    async def lose(self, amount: Tax, cause: str, period: str, reason: str, *, given_back: bool = False) -> None:
        """Lost for good. Normally from the claimed credit: what an open reason holds back stays held. ``given_back``: it is
        the part already given back that is lost; the reasons then hold that much less, never less than what is left."""
        first, second = (TEMPORARY, CLAIMED) if given_back else (CLAIMED, TEMPORARY)
        part = amount.lower(self.balance.now[first])
        held = self.balance.held.minus(part if given_back else NONE).above_zero()
        await self.move(part, first, PERMANENT, cause, period=period, planned=True, reason=reason)
        await self.move(amount.minus(part), second, PERMANENT, cause, period=period, planned=True, reason=reason)
        if given_back:
            for r in self.balance.reasons:
                left = Tax.of(r).lower(held)
                if left != Tax.of(r):
                    await self.cure(r, period, reason)
                    if left.total:
                        await self._add(kind=REASON, from_state=None, to_state=TEMPORARY, cause=r.cause, period=period, status=PLANNED,
                                        reason=r.reason, calculation=r.calculation, **left.heads())


async def opened(session: AsyncSession, ids: Iterable[int], actor: int) -> dict[int, Register]:
    """The locked documents with their entries, ready for the steps above."""
    docs = await lock(session, ids)
    rows = await entries_of(session, [d.id for d in docs])
    return {d.id: Register(session, d, rows[d.id], actor) for d in docs}


async def post_month(session: AsyncSession, period: str, filing_id: int) -> int:
    """The month's GSTR-3B is recorded: every planned movement of the month is now final. The month is locked."""
    rows = list((await session.execute(select(ItcEntry).where(ItcEntry.period == period, ItcEntry.status == PLANNED)
                                       .order_by(ItcEntry.document_id, ItcEntry.id))).scalars())
    await lock(session, {e.document_id for e in rows})
    for e in rows:
        await session.refresh(e)
        if e.status == PLANNED:
            e.status, e.filing_id = POSTED, filing_id
    await session.flush()
    return len(rows)
