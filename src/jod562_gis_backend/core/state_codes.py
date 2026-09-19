"""State code mappings and helper utilities for Indian states and Union Territories."""

from __future__ import annotations

import re

# Comprehensive mapping: canonical 2-letter code to state info
STATE_CODE_MAP: dict[str, str] = {
    "AN": "Andaman & Nicobar",
    "AP": "Andhra Pradesh",
    "AR": "Arunachal Pradesh",
    "AS": "Assam",
    "BR": "Bihar",
    "CH": "Chandigarh",
    "CG": "Chhattisgarh",
    "DD": "Dadra & Nagar Haveli and Daman & Diu",
    "DL": "Delhi",
    "GA": "Goa",
    "GJ": "Gujarat",
    "HR": "Haryana",
    "HP": "Himachal Pradesh",
    "JK": "Jammu & Kashmir",
    "JH": "Jharkhand",
    "KA": "Karnataka",
    "KL": "Kerala",
    "LA": "Ladakh",
    "LD": "Lakshadweep",
    "MP": "Madhya Pradesh",
    "MH": "Maharashtra",
    "MN": "Manipur",
    "ML": "Meghalaya",
    "MZ": "Mizoram",
    "NL": "Nagaland",
    "OD": "Odisha",
    "PY": "Puducherry",
    "PB": "Punjab",
    "RJ": "Rajasthan",
    "SK": "Sikkim",
    "TN": "Tamil Nadu",
    "TS": "Telangana",
    "TR": "Tripura",
    "UP": "Uttar Pradesh",
    "UK": "Uttarakhand",
    "WB": "West Bengal",
    "IN": "India (Default/Disputed)",
}

# Lookup by normalized name / alias to 2-letter code
NAME_TO_CODE: dict[str, str] = {
    "ANDAMAN_&_NICOBAR": "AN",
    "ANDAMAN_AND_NICOBAR": "AN",
    "ANDAMAN_AND_NICOBAR_ISLANDS": "AN",
    "ANDHRA_PRADESH": "AP",
    "ARUNACHAL_PRADESH": "AR",
    "ASSAM": "AS",
    "BIHAR": "BR",
    "CHANDIGARH": "CH",
    "CHHATTISGARH": "CG",
    "DADRA_&_NAGAR_HAVELI_&_DAMAN_&_DIU": "DD",
    "DADRA_AND_NAGAR_HAVELI_AND_DAMAN_AND_DIU": "DD",
    "DAMAN_AND_DIU": "DD",
    "DELHI": "DL",
    "NCT_OF_DELHI": "DL",
    "GOA": "GA",
    "GUJARAT": "GJ",
    "HARYANA": "HR",
    "HIMACHAL_PRADESH": "HP",
    "JAMMU_AND_KASHMIR": "JK",
    "JAMMU_&_KASHMIR": "JK",
    "JHARKHAND": "JH",
    "KARNATAKA": "KA",
    "KERALA": "KL",
    "LADAKH": "LA",
    "LAKSHADWEEP": "LD",
    "MADHYA_PRADESH": "MP",
    "MAHARASHTRA": "MH",
    "MANIPUR": "MN",
    "MEGHALAYA": "ML",
    "MIZORAM": "MZ",
    "NAGALAND": "NL",
    "ODISHA": "OD",
    "ORISSA": "OD",
    "PUDUCHERRY": "PY",
    "PONDICHERRY": "PY",
    "PUNJAB": "PB",
    "RAJASTHAN": "RJ",
    "RAJATHAN": "RJ",
    "SIKKIM": "SK",
    "TAMIL_NADU": "TN",
    "TELANGANA": "TS",
    "TG": "TS",
    "TRIPURA": "TR",
    "UTTAR_PRADESH": "UP",
    "UTTARAKHAND": "UK",
    "UTTARKHAND": "UK",
    "UTTARANCHAL": "UK",
    "WEST_BENGAL": "WB",
}

# Add two-letter codes pointing to themselves
for code in STATE_CODE_MAP:
    NAME_TO_CODE[code] = code
# Alternate standard aliases
NAME_TO_CODE["CT"] = "CG"
NAME_TO_CODE["OR"] = "OD"
NAME_TO_CODE["UT"] = "UK"
NAME_TO_CODE["TG"] = "TS"
NAME_TO_CODE["DN"] = "DD"


def normalize_name(raw_name: str) -> str:
    """Normalize state name or filename removing extension and non-alphanumeric chars."""
    clean = raw_name.upper().strip().removesuffix(".GPKG")
    # Replace whitespace and hyphens with underscores
    clean = re.sub(r"[\s\-]+", "_", clean)
    return clean


def resolve_state_code(raw_name: str) -> tuple[str, str]:
    """Resolve raw name, filename, or code to (2-letter code, canonical name)."""
    norm = normalize_name(raw_name)

    if norm.startswith("DISPUTED_"):
        return "IN", f"Disputed Border Region ({norm})"

    if norm in NAME_TO_CODE:
        code = NAME_TO_CODE[norm]
        return code, STATE_CODE_MAP.get(code, norm)

    # Partial match fallback
    for name_key, code in NAME_TO_CODE.items():
        if name_key in norm or norm in name_key:
            return code, STATE_CODE_MAP.get(code, norm)

    return "IN", raw_name


def parse_state_list(states_input: str | list[str] | None) -> set[str]:
    """Parse comma-separated or list of state names/codes into resolved 2-letter codes."""
    if not states_input:
        return set()

    if isinstance(states_input, str):
        items = [s.strip() for s in states_input.split(",") if s.strip()]
    else:
        items = [str(s).strip() for s in states_input if str(s).strip()]

    resolved = set()
    for item in items:
        code, _ = resolve_state_code(item)
        resolved.add(code)
        # Also retain normalized raw string for filename matching
        resolved.add(normalize_name(item))
    return resolved
