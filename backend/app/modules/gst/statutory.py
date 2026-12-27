"""The points the accountant has to confirm (GST Phase 1B, section 7): one list, numbered as in the approved design. The
program never treats a point as confirmed by itself: it is open until the Admin records the accountant's written answer.

``needed_for``: ``release`` = before the program is installed in the shop; ``start`` = before the GST start date is set, and
in every month that has such a case; ``return`` = before a GSTR-3B with such a case is recorded; ``recorded`` = nothing waits.
"""
from dataclasses import dataclass

RELEASE, START, RETURN, RECORDED = "release", "start", "return", "recorded"
ENTITY = "statutory_point"


@dataclass(frozen=True)
class Point:
    no: int
    title: str
    question: str
    done: str
    needed_for: str


POINTS = (
    Point(1, "An invoice is revised under the same number until its month ends",
          "The law corrects an issued invoice by a credit or debit note. Is a revised invoice in the same month acceptable, "
          "above all for business buyers?", "Revision 2 under the same number; every revision is kept.", START),
    Point(2, "A bill cancelled in the same month cancels its number, also after delivery",
          "Is cancelling enough once the goods were delivered, or is a credit note needed?",
          "Cancels and keeps the number; delivered goods are marked.", START),
    Point(3, "A counter sale to a consumer from another State is local",
          "Please confirm CGST + SGST in writing, with the reason (IGST Act s.10(1)(ca)).",
          "CGST + SGST; the address is printed.", START),
    Point(4, "No GST on a repair advance",
          "Tax on a service advance is normally due when it is received (CGST Act s.13(2)). Please confirm in writing.",
          "GST only on the final bill; the advances held are listed with the tax inside.", START),
    Point(5, "A credit note is issued also without the customer's address",
          "Rule 53(1A) asks for it. May it be added later by a separate record, also after filing?",
          "Issues the note, warns, and lists it.", START),
    Point(6, "A missed sale of an earlier month is entered with today's date",
          "In which table and month is it reported, and with what interest?",
          "Dated today, with the real sale date printed and listed. GSTR-3B carries its interest: 18% a year on its whole GST, from the "
          "day after its own month was due to the day of payment (section 50(1), Rule 88B(2)).", START),
    Point(7, "A later credit note lowers the shop's GST only until 30 November after the year",
          "Recorded only: a business buyer must reverse the credit.", "Late notes are marked “no tax effect”.", RECORDED),
    Point(8, "A wrong tax type is corrected by a credit note and a new invoice",
          "Recorded only: the refund route of s.77 is not mixed with it.", "The correction record says how it was done.", RECORDED),
    Point(9, "Scheme bonus, offer and Weight gain are payments, not discounts", "Recorded only.", "The full value is taxed.",
          RECORDED),
    Point(10, "Notes against bills from before the register or from Zinger", "How should these be reported?",
          "The note carries the old number and date, and is listed.", START),
    Point(11, "Silver given to a dealer is a Metal Invoice, also for older purchases",
          "Is the day's 99.9 rate the right value, and the code 7106 or 7112? Is an invoice right when the old purchase was "
          "billed on charges only?", "Invoice at the day's rate; the code, 7106 or 7112, is chosen on each entry; older purchases are listed.", START),
    Point(12, "GST on silver received counts in the dealer's account at once",
          "Silver received against goods we sent back: the dealer's invoice, or our credit note on the Metal Invoice?",
          "Records the dealer's invoice; the credit stays pending.", START),
    Point(13, "Codes 711311, 7114, 7118, 7106, 7112 and 9987", "Are all six right for the shop's goods and services?",
          "Uses the codes in Settings → GST.", RELEASE),
    Point(14, "3% on goods, 18% on repairs", "Are the rates right, with no later change?", "Uses the rates by date.", RELEASE),
    Point(15, "Repairs under 9987", "Which entry applies since April 2019, and from which date?", "Shown as “Not confirmed”.", RELEASE),
    Point(16, "Weights are reported in grams (GMS)", "Is GMS right for 7106 and 7112 on the portal?", "Uses the unit in Settings.",
          RELEASE),
    Point(17, "The approved invoice layout", "Does the print carry every compulsory field?", "Prints the approved layout.", RELEASE),
    Point(18, "Documents Issued (Table 13)", "Which document types apply, also for Metal Invoices and Self-Invoices?",
          "Lists each number series, marked “to check”.", START),
    Point(19, "Consumer sales are shown after their notes", "What is entered in Table 7 when a total is below zero?",
          "Shows the true negative figure.", START),
    Point(20, "HSN summary of business and consumer sales", "Is the consumer part compulsory for the shop?",
          "Prepares both parts.", START),
    Point(21, "A dealer settled in silver or by set-off counts as paid",
          "Rule 37 does not name payment in silver or by set-off. Do both count as payment within 180 days?",
          "Counts both on their date, linked to the documents that prove them.", RETURN),
    Point(22, "Interest on credit given back after 180 days",
          "Method A (section 50(1): the whole amount from the claim) or method B (section 50(3) and Rule 88B(3): only the credit "
          "used, from its use)? For B: is the total balance compared for CGST and SGST credit too, and does a part once used stay "
          "used?", "Works out both. None enters a return until the method is entered in Settings, with who confirmed it. The Admin may adjust "
          "the amount with a reason; the ERP's own figure is kept.", RETURN),
    Point(23, "A dealer's credit note lowers the credit in the month it is received",
          "The month of receipt is the shop's own conservative policy, not a deadline of the law. In which table of GSTR-3B is a note "
          "reversed by hand, before the GSTR-2B shows it?",
          "Stands on its own line; the return waits until the table is entered in Settings.", RETURN),
    Point(24, "Suppliers who did not file their GSTR-3B (Rule 37A)",
          "Is one check a year, before 30 September, enough?", "Lists each supplier; the answer from the portal is recorded.", RETURN),
    Point(25, "Reverse charge on rent, transport, an advocate or security",
          "Which cases apply to the shop, with which code, rate and conditions?",
          "Every case is off until it is entered in Settings.", RETURN),
    Point(26, "A late return that also holds a missed sale",
          "The missed sale already carries interest on its whole GST, up to the day the tax was paid. Is it right to leave that GST "
          "out of the ordinary interest of the late return, which runs to the day of filing? When credit pays a part of the return, "
          "does the cash count for the missed sale first, as here, or for the month's own sales?",
          "Leaves it out of the cash tax, so no tax is charged twice for the same days. The payment day is entered apart from the filing "
          "day.", RETURN),
    Point(27, "Highest late fee of a GSTR-3B",
          "Notification 19/2021 (Central Tax) limits the central fee: ₹250 without tax to pay, ₹1,000 up to ₹1.5 crore, ₹2,500 up to "
          "₹5 crore of turnover in the year before; above it section 47 applies. Is the State fee the same, so that the total is double? "
          "Is a return that credit pays in full rightly not a nil return?",
          "Uses the amounts and the turnover group entered in Settings. Without the group the highest fee stays an open point.", RETURN),
)
