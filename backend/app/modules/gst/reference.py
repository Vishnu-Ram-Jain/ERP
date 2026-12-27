"""The reference codes a new installation starts with (an existing database gets the same rows from the migration
c7f2a9e4d1b8). ``statutory_from`` stays empty where the current text was not confirmed; the accountant confirms every
code and rate before the production release."""
import datetime as dt

VALID_FROM = dt.date(2025, 9, 22)
_GOODS = "Notification 9/2025-Integrated Tax (Rate), Schedule IV"

# code, kind, description, unit ("" = decided by the bill line), rate, statutory_from, reference
GST_RATES = [
    ("711311", "HSN", "Silver jewellery and its parts", "", "3", VALID_FROM, _GOODS),
    ("7114", "HSN", "Silver articles, utensils, idols and photo frames", "", "3", VALID_FROM, _GOODS),
    ("7118", "HSN", "Silver coins", "", "3", VALID_FROM, _GOODS),
    ("7106", "HSN", "Silver bars, bullion and refined silver", "GMS", "3", VALID_FROM, _GOODS),
    ("7112", "HSN", "Unrefined silver scrap and melting waste", "GMS", "3", VALID_FROM, _GOODS),
    ("9987", "SAC", "Repair services", "", "18", None,
     "Notification 11/2017-Central Tax (Rate), entry 25; current text to be confirmed"),
]

# The service code printed on a repair bill.
REPAIR_CODE = "9987"
# What silver given to or received from a dealer may be (accountant, 2026-12-27): chosen on each entry.
SILVER_CODES = ("7106", "7112")
UNITS = ("", "GMS", "PCS", "NOS", "KGS")
