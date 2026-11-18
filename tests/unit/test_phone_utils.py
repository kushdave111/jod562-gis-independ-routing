import pytest

from jod562_gis_backend.core.exceptions import BadRequestError
from jod562_gis_backend.services.fleet.phone_utils import (
    clean_phone_number,
    get_phone_lookup_variants,
    normalize_phone_number,
)


def test_clean_phone_number():
    assert clean_phone_number("+91 (987) 654-3210") == "+919876543210"
    assert clean_phone_number("  98765 43210  ") == "9876543210"
    assert clean_phone_number("+91.98765.43210") == "+919876543210"
    assert clean_phone_number("") == ""
    assert clean_phone_number(None) == ""


def test_normalize_phone_number_indian():
    # 1. With +91 and spaces
    assert normalize_phone_number("+91 98765 43210") == "+919876543210"
    assert normalize_phone_number("+919876543210") == "+919876543210"

    # 2. 10 digits without prefix
    assert normalize_phone_number("9876543210") == "+919876543210"
    assert normalize_phone_number("98765 43210") == "+919876543210"

    # 3. Leading 0
    assert normalize_phone_number("09876543210") == "+919876543210"

    # 4. Leading 91 without plus
    assert normalize_phone_number("919876543210") == "+919876543210"


def test_normalize_phone_number_international():
    assert normalize_phone_number("+1 415 555 2671") == "+14155552671"
    assert normalize_phone_number("+447911123456") == "+447911123456"


def test_normalize_phone_number_invalid():
    with pytest.raises(BadRequestError):
        normalize_phone_number("")

    with pytest.raises(BadRequestError):
        normalize_phone_number(None)

    with pytest.raises(BadRequestError):
        normalize_phone_number("12345")  # Too short

    with pytest.raises(BadRequestError):
        normalize_phone_number("+9112345")  # Too short for Indian mobile

    with pytest.raises(BadRequestError):
        normalize_phone_number("abcdefghij")  # Non-digits


def test_get_phone_lookup_variants():
    variants = get_phone_lookup_variants("+91 98765 43210")
    assert "+919876543210" in variants
    assert "9876543210" in variants
    assert "09876543210" in variants
    assert "919876543210" in variants
