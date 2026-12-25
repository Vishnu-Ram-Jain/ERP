# Product Orders (ERP-DEV-093)

A customer orders a product the shop does not have in stock, pays an advance, and the order is delivered on one sales bill
once every piece is tagged. Owner-approved design 2026-12-21; code in `backend/app/modules/orders/` and
`frontend/src/features/orders/`. Menu: **Sales → Product Orders** (also **Reports → Product Orders**), the Dashboard
**Orders** tab and the Customer Details **Orders** tab.

## 1. Lifecycle

| Status | Reached by | Workflow Action (detail page and first gear entry) |
|---|---|---|
| Ordered | saving the order with its advance | Start Processing |
| In Progress | Start Processing (maker details are information only) | Tag Product, or Continue Tagging ("x/y tagged") |
| Ready to Deliver | **automatically**, when every piece of every active item is reserved | Deliver Order |
| Delivered | saving the delivery bill | View Sales Bill |
| Cancelled | Cancel Order, any time before delivery | View Order |

Only a successful server operation changes the status. Releasing a piece, undoing a tagging or raising a quantity moves a
Ready order back to In Progress; lowering a quantity can make it Ready. A missing permission disables the action with the
reason, and the server refuses as well. Order No: `O` + financial year + 5 digits (`O2627-00001`).

## 2. Advances (not income; no separate GST collected)

- An advance above ₹0 is required when the order is created; more advances can follow. Each prints an **Order Receipt**
  (`<order no>/<n>`, A4) marked **"Not a tax invoice"**, showing the estimate, the amount received, the total advance and the
  estimated balance. It shows no GST, cost, dealer, maker or Purchase Value.
- **The amount entered is the amount collected**: no separate GST amount is added to an advance. At final billing GST is
  calculated on the full invoice value at the applicable rate, then the advance is deducted from the invoice total (never
  from the taxable value). This is the owner's final decision for New and Repair orders alike and needs no accountant
  confirmation to operate. **Confirmed for the GST module (owner 2026-12-25, ERP-DEV-096)**: GST on a repair advance is
  still charged only on the final bill; nothing in this workflow changes. Phase 1B adds a monthly report of advances still
  open at a month's end, so the accountant sees them ([GST_MODULE.md](GST_MODULE.md)). Receipts do not describe an advance
  as GST-exempt.
- An advance is a Day Book receipt (source "Order advances") on the day it is received. It is never revenue and never a
  customer ledger entry while the order is open. "Advances held" (Dashboard) is the total of the open orders' advances.

## 3. Tagging: the Order ID as an acquisition source

The existing Tagging screen accepts a **Purchase / Receipt / Order ID**. Entering an Order ID shows the order's panel and its
items (prefilled, editable), with the usual validations. Each item is filled in one of three ways:

| Way | What it records | Money |
|---|---|---|
| **Bought directly for this order** | new pieces with `products.order_item_id` (the permanent source; Purchase ID column shows the Order ID); cost per piece without GST becomes its Purchase Value | who was paid and the payments, which must equal the total cost exactly. Day Book source "Order acquisitions", once, against the Order ID. Not an expense, no dealer ledger entry, no Purchase Return |
| **From a recorded purchase** | an ordinary purchase tagging (Purchase ID and its costing kept), reserved for the item | none: the purchase and its own settlement already account for it |
| **Reserve a piece in stock** | a reservation of an existing piece | none |

Tagging is atomic and idempotent (`Idempotency-Key`). Partial tagging is allowed; the order keeps "x/y tagged". The
Non-Tag Entry screen is never used for orders, and recording a purchase is never required.

## 4. Reservations

The source (`order_item_id`) never changes. The reservation (`product_order_pieces`) is a separate link, active or ended
(released, or consumed by the delivery bill); a piece has at most one active reservation. A reserved piece cannot be sold on
an ordinary bill, returned to a dealer, voided, removed by cancelling its purchase or by cancelling an exchange bill that
restocked it, or reserved by another order. Inventory and Asset Details show "Reserved for O…" and the source order link.

## 5. Corrections: which tool for which mistake

| Case | Tool | What changes | What is kept |
|---|---|---|---|
| A. Wrong weight, purity, category, MC, sale details | **Asset Edit** (existing, audited; shows the Purchase Value read only to cost holders) | the piece's editable fields; recorded in the asset history | Tag Number, source Order ID, reservation, cost and payments. Purchase Value is not editable for any tagged piece |
| B. Wrong cost or payment of a direct acquisition | **Undo tagging**, then tag again (owner decision) | the old entry as in C; a new entry with the right cost and payments | the old entry as Undone, for the record |
| C. Acquisition entered by mistake or twice | **Undo tagging** (gear on "Bought directly for this order"; reason required; `order:update` + `inventory:delete`) | all pieces of that entry are voided (Tag Numbers never reused), their reservations end, the entry is marked Undone with its reason and leaves the Day Book; the order's readiness is reassessed | the entry, its payments and reason (shown as Undone), the history event, the voided pieces' audit |
| D. A good piece no longer wanted for this order | **Release** (reason required) | the reservation only; the piece returns to normal stock | Tag Number, source, Purchase Value, payments |

Undo is refused when any piece of the entry is sold, returned, voided or reserved by another order (release it first, or
correct the sale). It is offered only for direct acquisitions: a piece from a recorded purchase or from stock is released,
never undone, so a dealer purchase and its payment are never reversed by an order operation. Voiding a single
order-acquired piece in Inventory is refused (cost and payment would no longer agree).

**Decided (B, owner 2026-12-22):** a wrong cost or payment split is corrected by **Undo tagging and tagging again**
(new Tag Numbers). There is no in-place acquisition amendment.

## 6. Delivery and the sales bill

Deliver opens Add Sale with `?order=`: the bill holds exactly the order's reserved pieces (no others, no discount mode).
The final price per piece is GST-inclusive and starts at the piece's Sale Value from tagging when it has one above 0
(owner 2026-12-22; editable); GST is worked back once on the total, and the taxable value is shared by price
with any leftover paisa on the largest line (`sales/pricing.py`, mirrored in `orderRules.ts`). The advance held is applied
automatically and shown separately ("Less: Advance (Order …)"); it is not a second receipt in the Day Book. Old silver
exchange and the usual payments and due amounts apply. An advance above the bill is refunded (Day Book money out) or kept
as Customer Credit, chosen on the bill.

Worked example: Ring 5,200 + Chain 3,100 = 8,300; taxable 8,058.26 (5,048.55 + 3,009.71), CGST and SGST 120.87 each.

After delivery: **Sales Edit** keeps the order's pieces and prices (payments and details only); no other product can be added (Product Owner decision 2026-12-22, kept for this release; other goods on a separate bill). **Sales Cancel** treats
the applied advance like any other money paid on the bill (refund or Customer Credit, as for a normal cancellation); the
pieces go back to normal stock unreserved, and the order stays Delivered, shown as "Bill cancelled" in every order list
(its final bill amount struck through, balance 0). Profit & Loss and the Sales report leave the cancelled bill out.

## 7. Cancellation

Before delivery only, with a reason (5+ characters). The whole advance held is refunded (by mode, exactly equal) or moved to
Customer Credit; the shop keeps nothing. Reservations are released. Tags, sources, Purchase Values, acquisition payments
and purchases are kept: the pieces are sold normally afterwards. A **Cancellation Receipt** (`<order no>/C`, "Not a tax
invoice") prints from the History entry.

## 8. Reports and dashboard

- **Day Book**: advances and refunds (source "Order advances"), direct acquisition payments (source "Order acquisitions"),
  each once. Applying the advance on the bill adds no row.
- **Sales report, Profit & Loss**: the bill's taxable value is revenue; cost of goods is the pieces' Purchase Value (the
  actual linked cost). Acquisition payments are never expenses. `sale:view_cost` still hides cost and markup.
- **Customer Outstanding / Pending Payments / Customer Details**: "Order advance" column on order bills; Orders tab.
- **Stock report**: source "Product Order".
- **Dashboard → Orders**: Overdue, Due today, Due in 3 days, Not started, In progress, Ready to deliver, Advances held.
  Each card opens the order list filtered (`/products/orders?due=…` or `?status=…`).
- **Product Orders list and Customer Details → Orders**: the estimate while open; once delivered, the final bill total
  and the balance still due on the bill. Status tabs, filters, server-side sorting, Excel (page / all), PDF and Print.

## 9. Permissions

`order:read`, `order:create`, `order:update`, `order:cancel` (Admin has all). Tagging for an order also needs
`inventory:create`; delivery also needs `sale:create`.

## 10. Schema

Migration `a8d3f6c1e9b5` (after `f3c6a9d2e7b4`), additive: seven `product_order*` tables, `products.order_item_id`,
`sales.order_id`, `sales.order_advance` (0 on existing bills), `sale_items.order_price`. The downgrade is refused once any
order exists ([DATABASE_AND_MIGRATIONS.md](DATABASE_AND_MIGRATIONS.md)).

## 11. Repair orders (ERP-DEV-095, owner 2026-12-22)

- **Order Type** New or Repair, chosen when the order is created and never changed; existing orders are New. Lists,
  Customer Details → Orders and the Dashboard show the type; the list filters by it (`?order_type=repair`).
- Statuses: Ordered → In Progress (Start Processing) → Delivered, or Cancelled before delivery. A repair is **never
  tagged**: no piece, reservation, Ready status or stock movement (the server refuses tagging).
- In Progress, the Workflow Action is **Bill Repair**: Sales opens in Repair mode with only **Amount Charged** (> 0). It is
  the bill's taxable value; GST is **18 %** from the tax master (purpose `Repair` CGST 9 + SGST 9, `Repair_Others` IGST 18).
  Example: ₹1,000 + ₹90 + ₹90 = ₹1,180; with an advance of ₹300 the customer pays ₹880. No items, old-silver exchange,
  discount or coupon. Normal invoice number and invoice (one service row "Repair charges: <items>"); payments, credit,
  Pending Payments, bill edit (no discount) and cancellation as for any bill.
- **Advances** (owner's final review 2026-12-22): exactly as for a New order (§2): above ₹0 at creation, more advances,
  split modes and references, the **Repair Order Receipt**, history, application to the bill (the excess refunded or
  kept as Customer Credit), cancellation refunds. The advance never reduces the taxable value: ₹1,000 + ₹180 = ₹1,180,
  advance ₹300, ₹880 payable. No separate GST is collected on the advance (§2). **For the GST module (ERP-DEV-096)**: the
  ERP keeps for each repair (service) advance the date, customer, Order ID, receipt number, amount, mode and reference,
  names it apart from goods advances ("Repair advance" / "Repair advance refund" in the Day Book; the Product Orders
  list filtered by Repair) and keeps its later application, refund or credit in the order history, so the tax
  liability, its period and later adjustments can be accounted without double taxation.
- **Reports**: revenue = Amount Charged excluding GST, **no cost of goods** (markup = taxable), so P&L gross profit rises by
  the charge; Sales report bill rows show a Repair charge column; every category-type breakdown (Sales report category,
  subcategory, product type and section, Dashboard products sold, P&L by category) has a **"Repair Services"** row, so
  the groups reconcile with revenue. Employee Sales and Customer / Dealer split are bill-based and include repairs. Dashboard → Orders: the New-order cards count New orders only; "Repairs open" and "Repairs in
  progress" open the filtered list. No order or bill is counted twice.

## 12. Savings scheme transfers (owner 2026-12-23)

A New order can take an advance **from a closed scheme** (Transfer from Scheme; mode Chit, `product_order_payments.disbursement_entry_id`),
same customer only, never on a Repair order. Shown apart ("of which savings scheme"); each transfer can be returned
while the order is open. Cancellation refunds only the money part; the scheme part returns to its disbursement.
Delivery applies the scheme part first and is refused when it exceeds the bill (return it first); delivery-bill
cancellation returns it. No Day Book row. Detail: [SAVINGS_SCHEME.md §6](SAVINGS_SCHEME.md).
