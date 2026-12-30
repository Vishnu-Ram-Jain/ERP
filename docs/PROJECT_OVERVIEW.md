# Project Overview — Silvix ERP

Status labels used in all docs: **Implemented** (in the code on the integration branch, with automated tests) ·
**Manually verified** (the owner tested it by hand and said so) · **Pending** (approved, not done yet) ·
**Future scope** (planned or mentioned, not designed or approved).

## 1. Purpose

Silvix is a custom ERP for a **silver jewellery retail shop**. It replaces the shop's previous system ("Zinger"). The aim is a
maintainable application that the owner controls and that is built **module by module**. Each module is specified by the owner,
implemented, reviewed and tested before the next one starts.

- **Business:** buys silver metal and finished silver articles from **dealers** (suppliers), tags every physical piece into
  inventory, and sells to **customers** (selling is not built yet).
- **Units:** money in INR (2 decimals); weights in grams (3 decimals); purity in % (e.g. 92.5).
- **Rates:** silver price per gram depends on purity. Each day the Admin enters one base rate (99.9 purity) and the other
  purities are derived (`backend/app/modules/metal_rates/service.py`).
- **Scale:** one branch, **Manikonda** (branch code `M`). Branch data exists so more branches can be added later.
- **Data:** the development database contains only dummy data. There is no production deployment and no real shop data in
  the repository. Old-ERP data (including dealer balances) is to be imported later. That import is **future scope**.

## 2. Users and roles

| Who | How they use Silvix | Implementation |
|---|---|---|
| Admin (shop owner) | Everything. Creates employee logins and grants permissions | Role `Admin` (`is_superuser`) holds the wildcard permission `*` |
| Employees | Only the modules the Admin grants them | Role `Employee` has **no permissions by default**; permissions are granted per user (`user_permissions`) |
| Customers, dealers | Do **not** log in | — |

The 36 permission codes are listed in `backend/app/rbac/permissions.py` (e.g. `purchase:post`, `purchase:amend`,
`inventory:create`, `employee.salary:read`). The server checks every request; the UI only hides what the user may not use.

## 3. Major business processes

```mermaid
flowchart LR
    R[Admin enters daily 99.9 base rate] --> RT[Rates for every purity]
    D[Dealer master<br/>incl. opening balances] --> P[Purchase draft]
    P -->|Save & Post: Receipt No issued| PP[Posted purchase]
    PP -->|Credit business model| L[Dealer ledger entry]
    PP --> T[Receipt-based tagging<br/>one asset per piece, Tag Number]
    T --> I[Inventory in_stock<br/>edited with a reason]
    PP -->|amend with reason| PP
    PP -->|cancel with reason| C[Cancelled: tagged pieces reversed,<br/>ledger reversed]
    I -->|void with reason| V[Voided: weight/qty released]
    DT[Dealer Transaction<br/>settles balances] --> L
    I -.->|future| S[Sales]
```

1. **Daily rate**: the Admin enters the 99.9 silver rate. Every active purity's rate for that day is calculated and stored
   (Implemented).
2. **Purchase from a dealer**: draft → **Save & Post** (Receipt No `M<FY>RMO<nnnn>` issued, purchase locked) → optional
   **amendment** (reason required, field-audited) or **cancellation** (reason required). Implemented. See
   [PURCHASE_MODULE.md](PURCHASE_MODULE.md).
3. **Settlement and dealer balance**: the Txn Adjust Type decides what is settled in metal and what in money. A **Credit**
   purchase adds what it settles to the dealer's outstanding balance through the append-only dealer ledger. **Cash and Carry**
   is settled at once and adds nothing (Implemented). Balances are cleared through **Dealer → Dealer Transaction**
   (ERP-DEV-034: Pay / Receive, money and/or metal, edit and cancel by reversal; implemented). See [DEALER_LEDGER_AND_ACCOUNTING.md](DEALER_LEDGER_AND_ACCOUNTING.md).
4. **Tagging**: Products → Add takes a posted Receipt No and turns its lines into individually tagged assets (gm lines: one
   entry per piece with its weight; Piece lines: a quantity). Tagged quantity and gross weight can never exceed what was
   purchased (Implemented).
5. **Inventory**: list, asset details with Change History, Find the Asset, editing and voiding with a reason, and Non-Tag Entry (a manually
   entered item without a purchase receipt). Implemented.
6. **Sales, repairs, orders, transfers, product import**: **Future scope** ("Coming soon" pages).

## 4. Module overview

| Menu | Module | Backend | Frontend | Status |
|---|---|---|---|---|
| Dashboard | Greeting; today's 99.9 rate and the derived purity rates (for users with `metal_rate:read`) | `metal_rates` | `features/dashboard` | Implemented |
| Silver Rates | Daily base rate, derived purity rates, history | `modules/metal_rates` | `features/metal-rates` | Implemented |
| HR → Employee Details | Employees, bank/salary (sensitive, separately permissioned), documents, logins | `modules/employees`, `rbac` | `features/employees` | Implemented |
| Customer → Customer Details | Customer master, `MCUST000001` codes, referrals | `modules/customers` | `features/customers` | Implemented. Sales-related figures are 0 until Sales exists |
| Dealer → Dealer Details | Dealer master, `MDLR000001` codes, manual short code, opening Credit/Debit value and metal | `modules/dealers` | `features/dealers` | Implemented |
| Dealer → Purchase | Purchase entry, posting, amendment, cancellation, settlement, dealer ledger | `modules/purchases`, `modules/dealers/ledger.py` | `features/purchases` | Implemented. Owner's manual test of the settlement round is **Pending** |
| Dealer → Dealer Transaction | `/api/dealer-transactions` | `dealer_transaction:*` | `DealerTransactionListPage`, `DealerTransactionFormPage` | Implemented (ERP-DEV-034); Receive settles Purchase Return notes |
| Dealer → Purchase Return | `/api/purchase-returns` | `purchase_return:*` | `PurchaseReturnListPage`, `PurchaseReturnFormPage`, `PurchaseReturnViewPage`, `PurchaseReturnPrintPage` | Implemented, in `master` (ERP-DEV-085, PR #27) |
| Dealer → Purchase Invoice / Dealer Approved List | — | — | `ComingSoonPage` | Future scope |
| Products → Master Data | Product Type, Product Rate, Metal Standards, Purity, Category, Subcategory, Section, HSN, Specifications | `modules/product_*`, `hsn_codes`, `metal_standards`, `taxes` | `features/products` | Implemented |
| Products → Add / Inventory / Find the Asset / Non-Tag Entry | Receipt tagging, inventory editing and voiding | `modules/inventory` | `features/inventory` | Implemented |
| Products → Product Import, Non Sale, Repair Details; Settings → Stock → Section Transfer | — | — | `ComingSoonPage` | Future scope (Section Transfer: pending implementation). Non Sale Section Transfer removed (owner 2026-12-22) |
| Sales → Product Orders | Customer orders, advances, order tagging, delivery | `modules/orders` | `features/orders` | Implemented, in `master` (ERP-DEV-093, PR #36 / #37; [PRODUCT_ORDERS.md](PRODUCT_ORDERS.md)) |
| Utility → Coupon Code, Find Coupon, Coupon Report, Coupon Redemptions | Promotional ₹ coupons: lots, printing, use on sales bills, reports | `modules/coupons` | `features/coupons` | Implemented, in `master` (ERP-DEV-094, PR #35 / #41; [COUPON_MODULE.md](COUPON_MODULE.md)); printing on paper not yet validated |

Shared foundations: JWT auth with refresh, RBAC, audit log, soft delete, a reusable list-query engine with the `DataTable`
component, lookups (generic dropdown master data), pincode lookup (`geo`), private file uploads.

## 5. Current development phase

Development continues. `master` holds the latest integrated code (PR #41, 2026-12-22); there has been no production
release or deployment, and the ERP is not production-ready. Where the code is, what is pending and what blocks a release:
[PROJECT_STATUS.md](PROJECT_STATUS.md) §1, §4 and §5.

## 6. Scope

**In scope and implemented:** everything marked Implemented above.

**Not yet implemented** (each needs owner requirements and approval before work starts):
- Sales (and with it: sold status, profit, customer financial figures). There are fixed rules Sales must follow; see
  [BUSINESS_RULES.md §9](BUSINESS_RULES.md#9-inventory-and-tagging).
- Purchase Invoice, Dealer Approved List.
- Product Import, Non Sale, Orders, Repairs, Section Transfers, inter-branch transfers.
- Old-ERP data migration (including importing dealer opening balances).
- Tag Printing is built (2026-12-21) and not yet released to the shop: [tag-printing/CURRENT_STATUS.md](tag-printing/CURRENT_STATUS.md).
- Messaging (e.g. "Send Today Quote Notification"), weighing-scale integration.
- Production deployment (server, HTTPS, backups): the package is ready and rehearsed ([SERVER.md](SERVER.md)); nothing is bought or running.

## 7. Where the original requirements are

`requirements/Customer.md`, `requirements/dealers.md`, `requirements/employee.md` and `requirements/purchase.md` are the
owner's original field specifications. Later owner decisions change some of them. For purchases in particular, the settlement
rules replace the original "Bill Value By" and hallmark calculation. The current rule is always the one in
[DECISION_LOG.md](DECISION_LOG.md) and the code.
