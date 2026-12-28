# Instances and branches (ERP-DEV-099)

Approved by the owner on 2026-12-28 (architecture, database design version 2, safeguards S1–S3). Built on the branch
`feature/multi-instance-multi-branch` in nine checkpoints and one pull request. Not released.

| Word | Meaning |
|---|---|
| Instance | A complete ERP of its own: own address, database, logins, files and settings. **Main** and **Secondary** share nothing |
| Branch | A shop inside one instance. Customers, dealers, prices and rules are shared; stock, cash and documents belong to a branch |

## 1. Who the instance is (`app/modules/instance/identity.py`)

- `INSTANCE_LETTER` (empty for Main, else B, C or D), `INSTANCE_NAME` and `INSTANCE_UID` are server settings. The setup
  (`python -m app.seed`) writes them once into `instance_identity`, with the range of Tag Numbers. The database refuses any
  later change.
- At every start the settings are compared with the database. On a difference **the ERP does not start**, so a backup of
  one instance restored into the other is never used by mistake.
- Extending a used-up range of Tag Numbers is a migration, never a setting.

| Instance | Letter | Tag Numbers (with check digit) |
|---|---|---|
| Main | none | 10000008 – 19999994 |
| Secondary | B | 20000006 – 29999992 |
| next two | C, D | 30000004 – 39999990, 40000002 – 49999998 |

A valid Tag Number of another range is answered with "belongs to the ERP with the letter B".

## 2. Numbers (`app/modules/instance/numbers.py`)

One row of `number_series` for each kind, branch and financial year. `issue` adds 1 in the caller's save, in one statement;
the row stays locked until the save ends. Two saves never get the same number, and a failed save gives its number back.
**It is the last lock of a save.** Customers, dealers, employees and coupon lots have one series for the whole instance.

| Number | Main, branch 01 | Main, branch 02 | Secondary, branch 01 |
|---|---|---|---|
| Bill and invoice | S2627-00001 | S2627-02-00001 | BS2627-00001 |
| Purchase, Dealer Transaction, Purchase Return | Y2627AMA0001, DT…, PR… | Y2627-02-AMA0001 | BY2627AMA0001 |
| Order, expense | O2627-00001, EXP… | O2627-02-00001 | BO2627-00001 |
| Melting, Old Silver Receipt | ML2627-0001, OS… | ML2627-02-0001 | BML2627-0001 |
| Credit / Debit Note, Metal Invoice, Purchase Voucher, Self-Invoice | CN2627-00001 … | CN2627-02-00001 | BCN2627-00001 |
| Stock Transfer, Cash Transfer | ST2627-00001, CT… | ST2627-02-00001 | BST2627-00001 |
| Scheme receipt, payout | M2627CPY0001, M…DISB… | M2627-02-CPY0001 | B2627CPY0001 |
| Customer, dealer, employee | MCUST000001, MDLR…, M0926emp001 | same series | BCUST000001 |
| Coupon lot, coupon code, Chit ID | CL001 | same series | B in front |

- The year is the financial year of the document's date (Indian time), never of the clock at the moment of saving. A document
  dated 31 March and saved on 1 April takes the next number of the old year.
- Tax documents and challans have at most 16 characters (the legal limit), so one branch can make 99,999 of a kind in a
  year; then the save is refused. Other numbers grow.
- Numbers issued before stay as they are. Migration `c1a7e4f9b2d6` starts each series from the highest number in use,
  cancelled documents and invoices added to older bills included.
