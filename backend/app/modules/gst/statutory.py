"""The points the accountant has to confirm (GST Phase 1B, section 7): one list, numbered as in the approved design. The
program never treats a point as confirmed by itself: it is open until the Admin records the accountant's written answer.

``needed_for``: ``release`` = before the program is installed in the shop; ``start`` = before the GST start date is set, and
in every month that has such a case; ``recorded`` = nothing waits for it.
"""
from dataclasses import dataclass

RELEASE, START, RECORDED = "release", "start", "recorded"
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
          "Dated today, with the real sale date printed and listed.", START),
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
          "billed on charges only?", "Invoice at the day's rate; older purchases are listed.", START),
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
)
