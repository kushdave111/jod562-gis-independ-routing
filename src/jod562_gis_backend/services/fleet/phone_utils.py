import re

from jod562_gis_backend.core.exceptions import BadRequestError

# Standard Indian mobile numbers: 10 digits typically starting with 6, 7, 8, or 9
_INDIAN_MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
_E164_GENERAL_RE = re.compile(r"^\+[1-9]\d{7,14}$")


def clean_phone_number(raw: str) -> str:
    """Strip spaces, tabs, dashes, dots, and parentheses from phone string."""
    if not raw or not isinstance(raw, str):
        return ""
    # Retain '+' if present, remove all whitespace, hyphens, parentheses, and dots
    cleaned = re.sub(r"[\s\-\(\)\.]+", "", raw.strip())
    return cleaned


def normalize_phone_number(raw: str, default_country_code: str = "+91") -> str:
    """
    Normalize phone number to canonical E.164 format (+91XXXXXXXXXX for India).

    Supported formats:
    - +91 98765 43210 -> +919876543210
    - +919876543210   -> +919876543210
    - 9876543210      -> +919876543210
    - 09876543210     -> +919876543210
    - 919876543210    -> +919876543210
    - +14155552671    -> +14155552671 (international E.164)
    """
    if not raw or not isinstance(raw, str):
        raise BadRequestError("Phone number is required and cannot be empty")

    cleaned = clean_phone_number(raw)
    if not cleaned:
        raise BadRequestError("Phone number cannot be blank")

    # 1. Starts with '+'
    if cleaned.startswith("+"):
        if cleaned.startswith("+91"):
            national_part = cleaned[3:]
            if len(national_part) == 10 and national_part.isdigit():
                return f"+91{national_part}"
            raise BadRequestError(
                f"Invalid Indian mobile number '{raw}'. Expected 10 digits after +91."
            )
        # International number with '+'
        digits_only = cleaned[1:]
        if digits_only.isdigit() and len(digits_only) >= 3:
            return cleaned
        raise BadRequestError(f"Invalid international phone number format: '{raw}'")

    # 2. Starts with leading '0' (trunk prefix in India, e.g. 09876543210)
    if cleaned.startswith("0") and len(cleaned) == 11 and cleaned[1:].isdigit():
        national_part = cleaned[1:]
        return f"+91{national_part}"

    # 3. Starts with '91' and has 12 digits (e.g. 919876543210)
    if cleaned.startswith("91") and len(cleaned) == 12 and cleaned[2:].isdigit():
        national_part = cleaned[2:]
        return f"+91{national_part}"

    # 4. Pure 10-digit national number (e.g. 9876543210)
    if len(cleaned) == 10 and cleaned.isdigit():
        return f"+91{cleaned}"

    raise BadRequestError(
        f"Invalid phone number format: '{raw}'. Expected 10-digit mobile or international format with leading +."
    )


def get_phone_lookup_variants(phone: str) -> list[str]:
    """
    Generate possible stored variations of a phone number to match against legacy unnormalized DB records.

    For +919876543210:
    - '+919876543210'
    - '9876543210'
    - '09876543210'
    - '919876543210'
    - '+91 9876543210'
    - '+91 98765 43210'
    """
    try:
        norm = normalize_phone_number(phone)
    except BadRequestError:
        norm = clean_phone_number(phone)

    variants: set[str] = {phone.strip(), norm}
    cleaned = clean_phone_number(phone)
    if cleaned:
        variants.add(cleaned)

    if norm.startswith("+91") and len(norm) == 13:
        nat = norm[3:]  # 10 digits
        variants.add(nat)
        variants.add(f"0{nat}")
        variants.add(f"91{nat}")
        variants.add(f"+91{nat}")
        variants.add(f"+91 {nat}")
        variants.add(f"+91 {nat[:5]} {nat[5:]}")
        variants.add(f"{nat[:5]} {nat[5:]}")
        variants.add(f"{nat[:5]}-{nat[5:]}")
    elif norm.startswith("+"):
        variants.add(norm[1:])

    return sorted(list(variants))
