"""One record of every kind that belongs to one branch, made through the API by whoever ``h`` says is working there."""
from types import SimpleNamespace

from tests.test_dealer_ledger import _dealer
from tests.test_dealer_transactions import _save as dealer_entry
from tests.test_dealer_transactions import cash as paid
from tests.test_dealer_transactions import opening
from tests.test_expenses import added as expense_added
from tests.test_expenses import body as expense_body
from tests.test_expenses import category
from tests.test_old_silver_process import _entry, _exchange_bill
from tests.test_product_orders import order
from tests.test_purchase_returns import _one, _purchase, _tag_gm, tagged
from tests.test_purchase_transaction_type import _ctx, gm_line
from tests.test_sales import bill, exchange_row, saved, weight_pieces
from tests.test_savings_scheme import chit, ok_pay, stype


async def make(client, h) -> SimpleNamespace:
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_value="500")
    purchase = await _purchase(client, h, c, dealer, [gm_line(c, pcs=3, gross="30")])          # one piece stays untagged
    piece, back = await _tag_gm(client, h, purchase, [10, 10])
    ret = await _one(client, h, dealer, [tagged(back)])
    txn = await dealer_entry(client, h, dealer, [opening(value_by_money="100")], payments=[paid("100")])
    sold, [melted, waiting] = await _exchange_bill(client, h, c, [exchange_row(), exchange_row(gross_wt="5", less_wt="0")])
    melting = await _entry(client, h, "melting", [melted])
    due = await saved(client, h, bill(sold["customer_id"], await weight_pieces(client, h, c)))
    expense = await expense_added(client, h, expense_body(await category(client, h)))
    booked = await order(client, h, c, cust=sold["customer_id"])
    member = await chit(client, h, await stype(client, h), cust=sold["customer_id"])
    member = await ok_pay(client, h, member)
    tag = (await client.get(f"/api/inventory/{piece}", headers=h)).json()["tag_number"]
    return SimpleNamespace(
        c=c, dealer=dealer, purchase=purchase, piece=piece, tag=tag, ret=ret, txn=txn, sold=sold, waiting=waiting, melting=melting,
        due=due, expense=expense, order=booked, customer=sold["customer_id"], chit=member,
        numbers=[tag, purchase["receipt_no"], ret["return_no"], txn["txn_no"], sold["bill_no"], due["bill_no"], melting["batch_no"],
                 expense["expense_no"], booked["order_no"], sold["items"][0]["tag_number"], due["items"][0]["tag_number"]])
