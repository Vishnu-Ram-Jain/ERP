"""Helpers for the input credit tests (GST Phase 2): made-up suppliers, GST bills and GSTR-2B files in the portal's layout."""
import datetime as dt
import itertools
import json
from decimal import Decimal

from app.common.gstin import check_character
from tests.gst_register import GSTIN
from tests.test_expenses import added, body, category

D = Decimal
_numbers = itertools.count(1)
CREDIT = "/api/gst/input-credit"
G2B = "/api/gst/gstr2b"


def supplier(state="36", pan: str | None = None) -> str:
    """A made-up GSTIN nobody else in the test database has."""
    first = f"{state}{pan or f'AAACT{next(_numbers):04d}Q'}1Z"
    return first + check_character(first)


def half(tax) -> dict:
    return {"cgst": f"{D(tax) / 2:.2f}", "sgst": f"{D(tax) / 2:.2f}"}


def gst_bill(gstin, no, day, taxable="1000", rate="18", **kw) -> dict:
    out = {"supplier_name": "Test Supplies", "supplier_gstin": gstin, "invoice_no": no, "invoice_date": str(day),
           "taxable": taxable, "rate": rate}
    tax = D(taxable) * D(rate) / 100
    return {**out, **(half(tax) if gstin[:2] in ("36", "") else {"igst": f"{tax:.2f}"}), **kw}


async def expense(client, h, clock, g, amount=None, **kw) -> dict:
    """An expense dated today with this GST bill."""
    total = sum(D(g.get(k, "0")) for k in ("taxable", "cgst", "sgst", "igst", "round_off"))
    cid = await category(client, h)
    return await added(client, h, body(cid, amount=amount or f"{total:.2f}", expense_date=str(clock.today), gst_bill=g, **kw))


async def credit_of(client, h, e) -> dict:
    """The credit record of an expense's bill."""
    r = await client.get(f"{CREDIT}/of/bill/{e['gst_bill']['id']}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ the file
def line(gstin, no, day: dt.date, taxable="1000", tax="180", *, typ=None, itcavl="Y", rev="N", original=None, igst=False,
         rsn="") -> dict:
    """One document. ``typ``: C or D for a note. ``original``: (number, date) makes it an amendment."""
    return {"gstin": gstin, "no": no, "day": day, "taxable": D(taxable), "tax": D(tax), "typ": typ, "itcavl": itcavl, "rev": rev,
            "original": original, "igst": igst, "rsn": rsn}


def _num(v) -> float:
    return float(v)


def _doc(x, items: bool) -> tuple[str, dict]:
    note = x["typ"] is not None
    section = ("cdnr" if note else "b2b") + ("a" if x["original"] else "")
    tax = {"igst": _num(x["tax"]), "cgst": 0, "sgst": 0} if x["igst"] else {"igst": 0, "cgst": _num(x["tax"] / 2), "sgst": _num(x["tax"] / 2)}
    d = {"ntnum" if note else "inum": x["no"], "typ": x["typ"] or "R", "dt": f"{x['day']:%d-%m-%Y}",
         "val": _num(x["taxable"] + x["tax"]), "pos": "36", "rev": x["rev"], "itcavl": x["itcavl"], "rsn": x["rsn"], "diffprcnt": 1}
    if note:
        d["suptyp"] = "R"
    if x["original"]:
        no, day = x["original"]
        d |= {"ontnum": no, "ontdt": f"{day:%d-%m-%Y}", "onttyp": x["typ"]} if note else {"oinum": no, "oidt": f"{day:%d-%m-%Y}"}
    values = {"txval": _num(x["taxable"]), **tax, "cess": 0}
    return section, {**d, **({"items": [{"num": 1, "rt": 18, **values}]} if items else values)}


def _summary(rows) -> dict:
    out: dict[str, dict] = {}
    for section, x in rows:
        s = out.setdefault(section, {}).setdefault(x["gstin"], {
            "ctin": x["gstin"], "trdnm": "Test Supplies", "supprd": "", "supfildt": "", "ttldocs": 0, "txval": 0, "igst": 0, "cgst": 0,
            "sgst": 0, "cess": 0})
        s["ttldocs"] += 1
        s["txval"] = _num(D(str(s["txval"])) + x["taxable"])
        for k in ("igst",) if x["igst"] else ("cgst", "sgst"):
            s[k] = _num(D(str(s[k])) + x["tax"] / (1 if x["igst"] else 2))
    return {k: list(v.values()) for k, v in out.items()}


def content(period, lines, *, rejected=(), layout="totals", gstin=GSTIN, mark="") -> dict:
    """``mark`` makes two files with the same documents different ones."""
    items = layout == "items"

    def tree(found) -> dict:
        out: dict[str, dict] = {}
        for x in found:
            section, d = _doc(x, items)
            s = out.setdefault(section, {}).setdefault(x["gstin"], {
                "ctin": x["gstin"], "trdnm": "Test Supplies", "supprd": f"{period[5:]}{period[:4]}", "supfildt": "", "nt" if x["typ"] else "inv": []})
            s["nt" if x["typ"] else "inv"].append(d)
        return {k: list(v.values()) for k, v in out.items()}
    data = {"gstin": gstin, "rtnprd": f"{period[5:]}{period[:4]}", "version": "1.0", "gendt": "14-01-2027", "itcsumm": {},
            "cpsumm": _summary([(_doc(x, items)[0], x) for x in lines]), "docdata": tree(lines)}
    if not items:
        data |= {"docRejdata": tree(rejected), "cpSummRej": _summary([(_doc(x, items)[0], x) for x in rejected])}
    return {"chksum": mark, "data": data}


def files(*contents) -> list:
    return [("files", (f"part{n}.json", c if isinstance(c, bytes) else json.dumps(c).encode(), "application/json"))
            for n, c in enumerate(contents, start=1)]


async def check(client, h, period, *contents):
    return await client.post(f"{G2B}/{period}/check", headers=h, files=files(*contents))


async def upload(client, h, period, *contents) -> dict:
    r = await check(client, h, period, *contents)
    assert r.status_code == 200, r.text
    r = await client.post(f"{G2B}/{period}/import", headers=h, files=files(*contents), data={"sha256": r.json()["sha256"]})
    assert r.status_code == 201, r.text
    return r.json()


async def compared(client, h, period, search=None) -> dict[str, dict]:
    """{invoice number: its row} of a month's comparison."""
    r = await client.get(f"{G2B}/{period}/compare", headers=h, params={"page_size": 200, **({"search": search} if search else {})})
    assert r.status_code == 200, r.text
    return {x["doc_no"]: x for x in r.json()["items"]}


async def act(client, h, detail, what, status=200, **data):
    r = await client.post(f"{CREDIT}/{detail['row']['id']}/{what}", headers=h, json=data)
    assert r.status_code == status, r.text
    return r.json()


async def confirm(client, h, detail, status=200, **kw):
    amount = {k: detail["can_confirm"][k] for k in ("cgst", "sgst", "igst")}
    return await act(client, h, detail, "confirm", status, **{"amount": amount, **kw})


def states(detail) -> dict[str, str]:
    """The states that hold GST, with their totals; planned movements included."""
    return {k: v["total"] for k, v in detail["states"].items() if D(v["total"])}
