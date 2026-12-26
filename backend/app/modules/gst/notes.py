"""Which tax documents a change of a bill needs (GST Phase 1B, section 3.3). Pure figures, no database: the preview and
the save call the same function, so the amount shown is the amount issued.

Every bill line was issued on one invoice. While that invoice's month runs, a change makes a new revision of it. Once
the month has ended, the difference goes into a Credit Note (less) or a Debit Note (more), and a new line into a new
invoice. The new documents always add up to exactly what the bill changed by, tax and paisa included.
"""
from dataclasses import dataclass, field, replace
from decimal import Decimal

from app.common.money import money

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
TAXES = ("cgst", "sgst", "igst")
# A change this small on a line nobody touched comes from sharing a bill discount again: it goes into the main change.
SMALL = Decimal("1.00")
# A difference this small, left by rounding when nothing else changed, makes no note of its own: the next one takes it in.
PAISA = Decimal("0.05")


class DocumentsDisagree(ValueError):
    """The issued documents and the bill do not fit together: nothing may be saved."""


@dataclass
class Line:
    key: int                                   # the sale item; 0 = the repair charge
    description: str
    hsn: str
    unit: str
    quantity: Decimal
    pcs: int
    taxable: Decimal
    gross: Decimal | None = None
    net: Decimal | None = None
    purity: Decimal | None = None
    cgst: Decimal = _ZERO
    sgst: Decimal = _ZERO
    igst: Decimal = _ZERO

    @property
    def total(self) -> Decimal:
        return self.taxable + self.cgst + self.sgst + self.igst


@dataclass
class Bill:
    """The bill's figures: its lines (taxable values) and the tax and total worked out on the whole bill."""
    lines: list[Line]
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    total: Decimal
    rates: dict[str, Decimal]


@dataclass
class Issued:
    """An invoice line as it stands after its notes."""
    line: Line
    document: int | None                       # None: a bill from before the register
    line_id: int | None
    current: bool                              # its invoice belongs to the month still running
    active: bool = True                        # the newest invoice line of this bill line


@dataclass
class Change:
    issued: Issued
    line: Line                                 # the amount credited or debited


@dataclass
class Result:
    credits: list[Change] = field(default_factory=list)
    debits: list[Change] = field(default_factory=list)
    invoice: list[Line] | None = None          # the current month's invoice, new or revised; None = unchanged
    cancel_invoice: bool = False
    credit_round: Decimal = _ZERO
    debit_round: Decimal = _ZERO
    invoice_round: Decimal = _ZERO

    @property
    def nothing(self) -> bool:
        return not self.credits and not self.debits and self.invoice is None and not self.cancel_invoice


def share(total: Decimal, values: list[Decimal]) -> list[Decimal]:
    """``total`` over the lines by value; the paisa left over goes to the largest one."""
    base = sum(values, _ZERO)
    if not values or base <= 0:
        if total and values:
            return [total] + [_ZERO] * (len(values) - 1)
        return [_ZERO for _ in values]
    out = [money(total * v / base) for v in values]
    out[max(range(len(values)), key=lambda i: values[i])] += total - sum(out, _ZERO)
    return out


def with_tax(bill: Bill) -> list[Line]:
    """The lines of a new invoice, each with its share of the bill's tax."""
    shares = {t: share(getattr(bill, t), [ln.taxable for ln in bill.lines]) for t in TAXES}
    return [replace(ln, **{t: shares[t][n] for t in TAXES}) for n, ln in enumerate(bill.lines)]


def _same(a: Line, b: Line) -> bool:
    return (a.taxable, a.hsn, a.description, a.pcs, a.net) == (b.taxable, b.hsn, b.description, b.pcs, b.net)


def changes(issued: list[Issued], invoice_total: Decimal | None, bill: Bill, documented: Decimal, *,
            correct: bool = False) -> Result:
    """The documents a change needs.

    ``issued``: every invoice line with what is left of it. ``invoice_total``: the total of the invoice of the running
    month (None = there is none). ``documented``: what all documents of ended months add up to. ``bill``: the bill after
    the change (no lines when it is cancelled). ``correct``: the tax type, the buyer or a code is corrected, so every
    earlier line is credited in full and billed again."""
    closed = [i for i in issued if not i.current]
    old = {i.line.key: i.line for i in issued if i.current}
    held = {i.line.key for i in closed if i.active}
    now = list(bill.lines) if correct else [ln for ln in bill.lines if ln.key not in held]
    want = {} if correct else {ln.key: ln.taxable for ln in bill.lines}
    changed = correct or {ln.key for ln in now} != set(old) or any(not _same(ln, old[ln.key]) for ln in now)

    todo: list[list] = []                      # [issued, difference]
    for i in closed:
        target = want.get(i.line.key, _ZERO) if i.active else _ZERO
        if target != i.line.taxable:
            todo.append([i, target - i.line.taxable])
    small = [t for t in todo if abs(t[1]) <= SMALL]
    large = [t for t in todo if abs(t[1]) > SMALL]
    now = [replace(ln) for ln in now]
    if small and not correct:
        net = sum((t[1] for t in small), _ZERO)
        downs, ups = [t for t in large if t[1] < 0], [t for t in large if t[1] > 0]
        if changed and now:
            big = max(now, key=lambda ln: ln.taxable)
            if big.taxable + net >= 0:
                big.taxable += net
                todo = large
        elif downs:
            rise = sum((t[1] for t in small if t[1] > 0), _ZERO)
            big = min(downs, key=lambda t: t[1])
            if big[1] + rise < 0:
                big[1] += rise
                todo = large + [t for t in small if t[1] < 0]
        elif ups:
            big = max(ups, key=lambda t: t[1])
            if big[1] + net > 0:
                big[1] += net
                todo = large
        elif abs(net) <= PAISA:
            todo = []

    if now and not changed and closed and not any(i.line.taxable for i in closed if not any(t[0] is i for t in todo)) and (
            all(t[1] == -t[0].line.taxable for t in todo)) and any(
            sum((getattr(ln, t) for ln in old.values()), _ZERO) != getattr(bill, t) for t in TAXES):
        changed = True                         # only the month's invoice is left: it carries the bill's exact GST
    out = Result(cancel_invoice=bool(old) and not now)
    left = {t: sum((getattr(i.line, t) for i in closed), _ZERO) for t in TAXES}
    for i, d in todo:
        amount, full = abs(d), d < 0 and -d == i.line.taxable
        if d < 0 and amount > i.line.taxable:
            raise DocumentsDisagree(f"{i.line.description}: a credit note cannot be more than what is left of its invoice")
        tax = {}
        for t in TAXES:
            had = getattr(i.line, t)
            v = had if full else money(amount * bill.rates.get(t, _ZERO) / _HUNDRED)
            tax[t] = min(v, had) if d < 0 else v
            left[t] += tax[t] if d > 0 else -tax[t]
        ln = replace(i.line, taxable=amount, **tax)
        if not full:
            ln.quantity, ln.pcs = _ZERO, 0     # only the value changes, not the goods
        (out.debits if d > 0 else out.credits).append(Change(i, ln))
    if out.credits and all(i.line.taxable + sum((-c.line.taxable for c in out.credits if c.issued is i), _ZERO) == 0
                           for i in closed) and not out.debits:
        # Nothing is left of the earlier invoices: a paisa an earlier note took too much or too little ends here too.
        big = max(out.credits, key=lambda c: c.line.taxable)
        for t in TAXES:
            if left[t] and abs(left[t]) <= SMALL and getattr(big.line, t) + left[t] >= 0:
                setattr(big.line, t, getattr(big.line, t) + left[t])
                left[t] = _ZERO
    # The bill's tax is rounded once, on the whole bill: what remains belongs to the current invoice, else to the notes.
    for t in TAXES:
        rest = getattr(bill, t) - left[t]
        if changed and now:
            if rest < 0 or abs(rest - sum((ln.taxable for ln in now), _ZERO) * bill.rates.get(t, _ZERO) / _HUNDRED) > SMALL:
                raise DocumentsDisagree("The tax of the bill does not agree with its issued documents")
            for ln, v in zip(now, share(rest, [ln.taxable for ln in now])):
                setattr(ln, t, v)
            continue
        _spread(out, closed, t, rest - (sum((getattr(ln, t) for ln in old.values()), _ZERO) if now else _ZERO))
    if changed and now:
        out.invoice = now
    # A difference of a paisa between the bill's total and its tax (a corrected tax type) is shown as round-off.
    after = documented + sum((c.line.total for c in out.debits), _ZERO) - sum((c.line.total for c in out.credits), _ZERO)
    if out.invoice is not None:
        out.invoice_round = bill.total - after - sum((ln.total for ln in now), _ZERO)
    else:
        rest = bill.total - after - (invoice_total if invoice_total is not None and now else _ZERO)
        if out.credits:
            out.credit_round = -rest
        elif out.debits:
            out.debit_round = rest
        elif abs(rest) > SMALL:
            raise DocumentsDisagree("The total of the bill does not agree with its issued documents")
    if max(abs(out.invoice_round), abs(out.credit_round), abs(out.debit_round)) > SMALL:
        raise DocumentsDisagree("The total of the bill does not agree with its issued documents")
    return out


def _spread(out: Result, closed: list[Issued], tax: str, rest: Decimal) -> None:
    """A leftover paisa of tax goes to the largest line of the notes."""
    if not rest:
        return
    for c in sorted(out.credits, key=lambda c: -c.line.taxable):
        v = getattr(c.line, tax) - rest
        if 0 <= v <= getattr(c.issued.line, tax):
            setattr(c.line, tax, v)
            return
    for c in sorted(out.debits, key=lambda c: -c.line.taxable):
        if getattr(c.line, tax) + rest >= 0:
            setattr(c.line, tax, getattr(c.line, tax) + rest)
            return
    # Lines credited in full have no paisa left of their own. Best is one whose invoice still has other lines; if there is
    # none, the note is a paisa above its invoice, and the bill as a whole still agrees exactly.
    def room(c: Change) -> Decimal:
        return sum((getattr(i.line, tax) for i in closed if i.document == c.issued.document), _ZERO) - sum(
            (getattr(x.line, tax) for x in out.credits if x.issued.document == c.issued.document), _ZERO)
    if out.credits and -SMALL <= rest < 0:
        c = max(out.credits, key=lambda c: (room(c) + rest >= 0, c.line.taxable))
        setattr(c.line, tax, getattr(c.line, tax) - rest)
        return
    if abs(rest) <= SMALL:
        return                                 # no note can take it now; it waits for the next one
    raise DocumentsDisagree("The tax of the bill does not agree with its issued documents")
