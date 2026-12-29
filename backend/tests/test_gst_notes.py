"""Which documents a change of a bill needs (GST Phase 1B): pure figures, no database.

``Book`` keeps the documents of one bill as the database would, so thousands of random edit histories can prove the one
rule that matters: the documents always add up to exactly the bill.
"""
import random
from dataclasses import replace
from decimal import Decimal

import pytest

from app.modules.gst import notes, supply
from app.modules.sales import pricing

D = Decimal
Z = D("0")
INTRA = pricing.TaxRates(D("1.5"), D("1.5"), Z)
INTER = pricing.TaxRates(Z, Z, D("3"))


def line(key, taxable, hsn="7113", net="10") -> notes.Line:
    return notes.Line(key=key, description=f"Ring {key}", hsn=hsn, unit="GMS", quantity=D(net), pcs=1, taxable=D(taxable),
                      net=D(net))


def make(values: dict[int, str], *, pct=None, final=None, rates=INTRA, hsn=None) -> notes.Bill:
    vals = [D(v) for v in values.values()]
    kw = dict(mode="final", final_amount=final) if final is not None else dict(mode="percent", discount_pct=D(pct)) if pct else dict(mode="none")
    t = pricing.totals(vals, [Z] * len(vals), rates=rates, **kw)
    shares = pricing.allocate(t.bill_discount, vals)
    lines = [line(k, v - s, (hsn or {}).get(k, "7113")) for (k, v), s in zip(zip(values, vals), shares)]
    lines[max(range(len(lines)), key=lambda n: lines[n].taxable)].taxable += t.taxable - sum((x.taxable for x in lines), Z)
    return notes.Bill(lines, t.cgst, t.sgst, t.igst, t.bill_total,
                      {"cgst": rates.cgst, "sgst": rates.sgst, "igst": rates.igst})


NOTHING = notes.Bill([], Z, Z, Z, Z, {"cgst": D("1.5"), "sgst": D("1.5"), "igst": Z})


class Book:
    def __init__(self, bill: notes.Bill):
        lines = notes.with_tax(bill)
        self.issued = [notes.Issued(ln, 1, None, True) for ln in lines]
        self.total, self.documented, self.docs = bill.total, Z, 1
        assert sum((ln.total for ln in lines), Z) == bill.total

    def month_ends(self):
        for i in self.issued:
            i.current = False
        self.documented += self.total or Z
        self.total = None

    def change(self, bill: notes.Bill, correct=False) -> notes.Result:
        r = notes.changes(self.issued, self.total, bill, self.documented, correct=correct)
        for sign, group in ((-1, r.credits), (1, r.debits)):
            for c in group:
                assert c.line.taxable > 0
                c.issued.line = replace(c.issued.line, **{k: getattr(c.issued.line, k) + sign * getattr(c.line, k)
                                                          for k in ("taxable", *notes.TAXES)})
                self.documented += sign * c.line.total
        self.documented += r.debit_round - r.credit_round
        if r.cancel_invoice:
            self.issued, self.total = [i for i in self.issued if not i.current], None
        elif r.invoice is not None:
            self.docs += 1
            self.issued = [i for i in self.issued if not i.current]
            new = [notes.Issued(ln, self.docs, None, True) for ln in r.invoice]
            for i in self.issued:
                i.active = i.active and i.line.key not in {n.line.key for n in new}
            self.issued += new
            self.total = sum((ln.total for ln in r.invoice), Z) + r.invoice_round
        for i in self.issued:            # no line is credited below zero; an invoice's GST by a few paise at most
            assert i.line.taxable >= 0
            for t in notes.TAXES:
                assert sum((getattr(x.line, t) for x in self.issued if x.document == i.document), Z) >= D("-0.05")
        # Exact, unless no note was due (this month's added invoice was cancelled): a paisa then waits for the next note.
        off = D("0.05") if not (r.credits or r.debits or r.invoice) else Z
        for t in notes.TAXES:
            assert abs(sum((getattr(i.line, t) for i in self.issued), Z) - getattr(bill, t)) <= off, t
        assert abs(sum((i.line.taxable for i in self.issued), Z) - sum((ln.taxable for ln in bill.lines), Z)) <= off
        assert abs(self.documented + (self.total or Z) - bill.total) <= 3 * off
        return r


def figures(changes):
    return [(c.line.key, c.line.taxable, c.line.cgst + c.line.sgst + c.line.igst) for c in changes]


def test_in_the_month_the_invoice_is_revised_or_cancelled():
    b = Book(make({1: "4000", 2: "2000"}))
    r = b.change(make({1: "4000", 3: "3000"}))
    assert (r.credits, r.debits, [ln.key for ln in r.invoice]) == ([], [], [1, 3])
    assert b.change(make({1: "4000", 3: "3000"})).nothing
    assert b.change(NOTHING).cancel_invoice


def test_after_the_month_the_difference_goes_into_notes():
    b = Book(make({1: "4000", 2: "2000"}))
    b.month_ends()
    r = b.change(make({1: "4000"}))
    assert figures(r.credits) == [(2, D("2000"), D("60.00"))] and not r.debits and r.invoice is None
    r = b.change(make({1: "4000", 3: "3000"}))
    assert not r.credits and [(ln.key, ln.taxable) for ln in r.invoice] == [(3, D("3000"))]
    r = b.change(make({1: "4000"}))
    assert r.cancel_invoice and not r.credits                    # the added invoice is still in its own month
    assert figures(b.change(NOTHING).credits) == [(1, D("4000"), D("120.00"))]


def test_an_exchange_after_the_month_is_a_credit_note_and_a_new_invoice():
    """Example 6: 4,000 out, 6,000 in."""
    b = Book(make({1: "4000"}))
    b.month_ends()
    r = b.change(make({2: "6000"}))
    assert figures(r.credits) == [(1, D("4000"), D("120.00"))]
    assert sum((ln.total for ln in r.invoice), Z) == D("6180.00")


def test_a_corrected_tax_type_credits_the_whole_invoice():
    """Example 7: CGST + SGST was charged instead of IGST."""
    b = Book(make({1: "10000"}))
    b.month_ends()
    r = b.change(make({1: "10000"}, rates=INTER), correct=True)
    assert figures(r.credits) == [(1, D("10000"), D("300.00"))]
    assert [(ln.taxable, ln.cgst, ln.igst) for ln in r.invoice] == [(D("10000"), Z, D("300.00"))]


@pytest.mark.parametrize("seed", range(8))
def test_random_histories_always_add_up(seed):
    rnd = random.Random(seed)
    for _ in range(150):
        rates = rnd.choice((INTRA, INTRA, INTER))
        key, on = 0, {}

        def add():
            nonlocal key
            key += 1
            on[key] = f"{rnd.randint(1, 9000)}.{rnd.randint(0, 99):02d}"
        for _n in range(rnd.randint(1, 5)):
            add()
        pct = str(rnd.randint(1, 2000) / 100)
        b = Book(make(on, pct=pct, rates=rates))
        for _step in range(rnd.randint(2, 9)):
            if rnd.random() < 0.35:
                b.month_ends()
            if rnd.random() < 0.5 and len(on) > 1:
                on.pop(rnd.choice(list(on)))
            if rnd.random() < 0.4:
                add()
            if rnd.random() < 0.4:
                pct = str(rnd.randint(1, 2000) / 100)
            b.change(make(on, pct=pct, rates=rates))
        b.change(replace(NOTHING, rates={"cgst": rates.cgst, "sgst": rates.sgst, "igst": rates.igst}))
        assert b.documented == 0 and b.total is None, b.documented


@pytest.mark.parametrize("kw,expected", [
    ({}, ("intra", "counter", "36")),
    ({"buyer_state": "27"}, ("intra", "counter_other_state", "36")),
    ({"buyer_state": "27", "delivery_mode": "courier", "delivery_state": "27"}, ("inter", "delivered", "27")),
    ({"buyer_state": "27", "delivery_mode": "delivered", "delivery_state": "36"}, ("intra", "delivered", "36")),
    ({"gstin": "27AAPFU0939F1ZV"}, ("inter", "registered", "27")),
    ({"gstin": "36AABCU9603R1ZO", "delivery_mode": "courier", "delivery_state": "27"}, ("intra", "registered", "36")),
    ({"buyer_state": "27", "repair": True}, ("inter", "service", "27")),
    ({"repair": True}, ("intra", "service", "36")),
])
def test_place_of_supply(kw, expected):
    s = supply.suggest("36", **kw)
    assert (s.supply, s.rule, s.place) == expected
