"""Which credit pays which tax (GST Phase 2, batch 4). Pure calculation, no database."""
import itertools
import random
from decimal import Decimal as D

import pytest

from app.modules.gst.credit_use import Use, available, cash, problems, propose
from app.modules.itc.amounts import Tax


def T(c, s, i) -> Tax:
    return Tax(D(str(c)), D(str(s)), D(str(i)))


def test_example_13_of_the_design():
    have, due = T(9373, 9373, 6000), T(15600, 15600, 0)
    use = propose(have, due)
    assert (use.igst_cgst, use.igst_sgst, use.cgst_cgst, use.sgst_sgst) == (3000, 3000, 9373, 9373)
    assert cash(use, due) == T(3227, 3227, 0) and problems(use, have, due) == []


@pytest.mark.parametrize("have, due, wanted", [
    (T(0, 0, 500), T(100, 100, 300), dict(igst_igst=300, igst_cgst=100, igst_sgst=100)),
    (T(500, 0, 0), T(100, 100, 300), dict(cgst_cgst=100, cgst_igst=300)),                    # never the state tax
    (T(0, 500, 0), T(100, 100, 300), dict(sgst_sgst=100, sgst_igst=300)),
    (T(100, 100, 100), T(100, 100, 0), dict(igst_cgst=50, igst_sgst=50, cgst_cgst=50, sgst_sgst=50)),   # it goes first
    (T(100, 0, 100), T(100, 100, 0), dict(igst_sgst=100, cgst_cgst=100)),                    # where it saves cash
    (T("0", "0", "0.03"), T(1, 1, 0), dict(igst_cgst="0.02", igst_sgst="0.01")),
    (T(50, 50, 50), T(0, 0, 0), {}),
])
def test_the_order_of_the_law(have, due, wanted):
    use = propose(have, due)
    assert use == Use(**{k: D(str(v)) for k, v in wanted.items()})
    assert problems(use, have, due) == []


def test_the_proposal_always_follows_the_rules_and_needs_the_least_cash():
    """Against every allowed use, on small whole amounts."""
    rng = random.Random(7)
    for _ in range(120):
        have, due = T(*(rng.randint(0, 5) for _ in range(3))), T(*(rng.randint(0, 5) for _ in range(3)))
        use = propose(have, due)
        assert problems(use, have, due) == [], (have, due, use)
        least = min(cash(u, due).total for u in _allowed(have, due))
        assert cash(use, due).total == least, (have, due, use)


def _allowed(have: Tax, due: Tax):
    def r(a, b):
        return range(int(min(a, b)) + 1)
    for ii, ic, i_s in itertools.product(r(have.igst, due.igst), r(have.igst, due.cgst), r(have.igst, due.sgst)):
        if ii + ic + i_s > have.igst:
            continue
        for cc, ci, ss, si in itertools.product(r(have.cgst, due.cgst), r(have.cgst, due.igst), r(have.sgst, due.sgst), r(have.sgst, due.igst)):
            u = Use(igst_igst=ii, igst_cgst=ic, igst_sgst=i_s, cgst_cgst=cc, cgst_igst=ci, sgst_sgst=ss, sgst_igst=si)
            if not problems(u, have, due):
                yield u


@pytest.mark.parametrize("use, text", [
    (dict(cgst_cgst=101), "More central tax credit"),
    (dict(igst_cgst=100, igst_sgst=1), "More central tax is paid"),
    (dict(cgst_cgst=50), "used up before"),
    (dict(igst_cgst=60), "pays integrated tax first"),
    (dict(igst_igst=-1), "below zero"),
])
def test_a_use_against_the_rules_is_refused(use, text):
    have, due = T(100, 100, 60), T(90, 90, 20)
    assert any(text in p for p in problems(Use(**use), have, due)), problems(Use(**use), have, due)


def test_own_tax_comes_before_integrated_tax():
    assert any("Central credit pays central" in p for p in problems(Use(cgst_igst=50), T(50, 0, 0), T(50, 0, 50)))
    assert any("State credit pays state" in p for p in problems(Use(sgst_igst=50), T(0, 50, 0), T(0, 50, 50)))


def test_a_net_credit_below_the_opening_balance_is_owed():
    assert available(T(100, 0, 0), T(-30, 0, 5)) == (T(70, 0, 5), T(0, 0, 0))
    assert available(T(10, 0, 0), T(-30, 0, 0)) == (T(0, 0, 0), T(20, 0, 0))
