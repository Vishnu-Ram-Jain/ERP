"""WhatsApp recipient numbers (app/modules/whatsapp/phone.py; mirror: frontend/src/features/whatsapp/phoneRules.ts).

The same cases are in frontend/tests/whatsappPhoneRules.test.ts: change both together."""
import pytest

from app.core.exceptions import ValidationError
from app.modules.whatsapp import phone

VALID = [
    ("9848012345", "+919848012345"),
    ("98480 12345", "+919848012345"),
    ("098480-12345", "+919848012345"),
    ("+91 98480 12345", "+919848012345"),
    ("919848012345", "+919848012345"),
    ("0091 98480 12345", "+919848012345"),
    ("6000000000", "+916000000000"),
    ("+971 50 123 4567", "+971501234567"),
    ("+1 (415) 555-0100", "+14155550100"),
]
INVALID = ["", "   ", "12345", "5848012345", "040 2345 6789", "+91 5848012345", "+91 98480", "+12345",
           "+1234567890123456", "98480x12345", "+91-98480-123456", "abc"]


@pytest.mark.parametrize("raw, expected", VALID)
def test_valid_numbers_become_e164(raw, expected):
    assert phone.parse(raw) == expected
    assert phone.require(raw) == expected


@pytest.mark.parametrize("raw", INVALID)
def test_invalid_numbers_are_refused_with_the_field(raw):
    assert phone.parse(raw) is None
    with pytest.raises(ValidationError) as err:
        phone.require(raw, field="whatsapp_number")
    assert err.value.details == {"field": "whatsapp_number"}


def test_the_registered_mobile_is_suggested_only_when_it_is_an_indian_mobile():
    assert phone.from_registered_mobile("98480 12345") == "+919848012345"
    assert phone.from_registered_mobile("+91 98480 12345") == "+919848012345"
    assert phone.from_registered_mobile("+971501234567") is None        # its country cannot be confirmed
    assert phone.from_registered_mobile("040 2345 6789") is None        # landline
    assert phone.from_registered_mobile("") is None


def test_display_and_mask():
    assert phone.display("+919848012345") == "+91 98480 12345"
    assert phone.display("+971501234567") == "+971501234567"
    assert phone.mask("+919848012345") == "+91 98XXX XX345"
    assert phone.mask("+971501234567") == "+971XXXXXX567"
    assert phone.mask(None) == ""
