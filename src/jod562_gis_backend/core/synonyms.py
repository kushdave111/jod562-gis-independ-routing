"""
Synonym expansion for GIS place and POI search.

Maps common query terms (including Indian-English, Hindi transliterations,
and domain-specific aliases) to a list of alternative terms that are also
searched in the database.

Structure:
    SYNONYMS: dict[str, list[str]]
    Key   — the canonical / user-typed term (lowercase)
    Value — list of alternative terms to include in the search OR-clause

Usage:
    from jod562_gis_backend.core.synonyms import expand_query
    terms = expand_query("petrol pump")  # ["petrol pump", "fuel station", "CNG", ...]
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# GIS SYNONYM DICTIONARY
# ---------------------------------------------------------------------------
# Organised into three sections:
#   1. Place / Administrative names  (Indian geography, directional aliases)
#   2. POI / Establishment categories  (commercial, civic, transport, etc.)
#   3. Common abbreviations & misspellings
# ---------------------------------------------------------------------------

SYNONYMS: dict[str, list[str]] = {
    # -----------------------------------------------------------------------
    # 1. PLACE / ADMINISTRATIVE NAMES
    # -----------------------------------------------------------------------
    # City name variants
    "baroda": ["vadodara"],
    "vadodara": ["baroda"],
    "bombay": ["mumbai"],
    "calcutta": ["kolkata"],
    "madras": ["chennai"],
    "bangalore": ["bengaluru"],
    "trivandrum": ["thiruvananthapuram"],
    "pondicherry": ["puducherry"],
    "benaras": ["varanasi", "kashi"],
    "varanasi": ["benaras", "kashi"],
    "kashi": ["varanasi", "benaras"],
    "poona": ["pune"],
    "pune": ["poona"],
    "mysore": ["mysuru"],
    "hubli": ["hubballi"],
    "gauhati": ["guwahati"],
    # Administrative / area suffixes (commonly typed without suffix)
    "nagar": ["nagara", "nagr"],
    "circle": ["chowk", "chokdi", "roundabout", "crossing"],
    "chowk": ["circle", "crossing", "chokdi"],
    "chokdi": ["chowk", "circle", "crossing"],
    "road": ["marg", "path", "rasta", "highway", "rd"],
    "marg": ["road", "path", "rasta"],
    "colony": ["nagar", "society", "township"],
    "society": ["colony", "nagar", "township"],
    "township": ["colony", "nagar", "society"],
    "market": ["bazaar", "bazar", "market", "mart"],
    "bazaar": ["market", "bazar", "mart"],
    "garden": ["park", "udyan", "bagh", "vatika"],
    "park": ["garden", "udyan", "bagh", "vatika"],
    "udyan": ["garden", "park", "bagh"],
    "bagh": ["garden", "park", "udyan"],
    "lake": ["talav", "talab", "pond", "reservoir"],
    "talav": ["lake", "talab", "pond"],
    "river": ["nadi", "stream"],
    "hill": ["pahadi", "tekri"],
    "bridge": ["pul", "flyover", "overbridge"],
    # -----------------------------------------------------------------------
    # 2. POI / ESTABLISHMENT CATEGORIES
    # -----------------------------------------------------------------------
    # Fuel / Transport
    "petrol pump": [
        "fuel station",
        "gas station",
        "filling station",
        "cng station",
        "hpcl",
        "bpcl",
        "iocl",
        "essar",
        "shell",
        "petroleum",
        "hp petrol",
    ],
    "fuel station": [
        "petrol pump",
        "gas station",
        "filling station",
        "cng station",
        "hpcl",
        "bpcl",
        "iocl",
    ],
    "cng": ["cng station", "gas station", "petrol pump"],
    "ev charging": [
        "electric vehicle charging",
        "ev station",
        "ev charger",
        "charging point",
        "tata power ev",
        "ather grid",
    ],
    # Medical / Healthcare
    "hospital": [
        "clinic",
        "medical center",
        "nursing home",
        "dispensary",
        "health center",
        "multispeciality",
        "maternity",
        "trauma center",
        "community health",
    ],
    "clinic": [
        "hospital",
        "dispensary",
        "nursing home",
        "health center",
        "doctor",
        "medical",
    ],
    "pharmacy": [
        "medical store",
        "chemist",
        "drug store",
        "dawai",
        "medico",
        "apollo pharmacy",
        "medplus",
    ],
    "medical store": ["pharmacy", "chemist", "drug store", "dawai"],
    "doctor": ["physician", "clinic", "specialist", "consultant"],
    "dentist": ["dental clinic", "dental hospital", "tooth doctor"],
    "eye hospital": ["ophthalmologist", "eye clinic", "eye care", "netralaya"],
    "ambulance": ["emergency", "108"],
    # Education
    "school": [
        "vidyalaya",
        "shala",
        "pathshala",
        "primary school",
        "high school",
        "secondary school",
        "cbse",
        "icse",
    ],
    "vidyalaya": ["school", "shala"],
    "college": ["university", "institute", "degree college", "polytechnic"],
    "university": ["college", "institute", "deemed university", "campus"],
    "coaching": ["tuition", "classes", "institute", "academy"],
    "library": ["reading room", "granthalaya", "pustkalaya"],
    # Food & Dining
    "restaurant": [
        "dhaba",
        "eatery",
        "canteen",
        "food court",
        "dining",
        "cafe",
        "bistro",
        "bhojanalaya",
        "tiffin",
        "mess",
    ],
    "dhaba": ["restaurant", "eatery", "roadside food", "punjabi dhaba"],
    "cafe": [
        "coffee shop",
        "restaurant",
        "canteen",
        "tea shop",
        "chai",
        "starbucks",
        "cafe coffee day",
        "barista",
    ],
    "bakery": ["cake shop", "patisserie", "confectionery", "bread shop"],
    "sweet shop": ["mithai", "halwai", "confectionery", "sweets"],
    "mithai": ["sweet shop", "halwai", "sweets"],
    "juice bar": ["juice center", "fruit juice", "fresh juice"],
    # Accommodation
    "hotel": [
        "resort",
        "lodge",
        "inn",
        "dharamshala",
        "rest house",
        "guest house",
        "motel",
        "hostel",
        "oyo",
    ],
    "dharamshala": ["hotel", "lodge", "rest house", "guest house"],
    "guest house": ["hotel", "lodge", "inn", "dharamshala"],
    # Finance / Banking
    "atm": [
        "cash machine",
        "cash point",
        "bank atm",
        "sbi atm",
        "hdfc atm",
        "icici atm",
        "axis atm",
    ],
    "bank": [
        "sbi",
        "hdfc",
        "icici",
        "axis",
        "pnb",
        "canara",
        "bank of baroda",
        "union bank",
        "kotak",
    ],
    "post office": ["dak ghar", "speed post", "india post"],
    # Religious Places
    "temple": ["mandir", "shivala", "kovil", "devasthan", "derasar", "jain temple"],
    "mandir": ["temple", "shivala", "devasthan"],
    "mosque": ["masjid", "dargah", "idgah"],
    "masjid": ["mosque", "dargah"],
    "church": ["cathedral", "chapel", "prayer hall", "chapel"],
    "gurudwara": ["sikh temple", "gurdwara"],
    # Shopping / Retail
    "mall": ["shopping mall", "shopping center", "plaza", "retail"],
    "supermarket": [
        "grocery",
        "departmental store",
        "hypermarket",
        "big bazaar",
        "reliance fresh",
        "dmart",
        "walmart",
    ],
    "grocery": ["kirana", "supermarket", "provision store", "general store"],
    "kirana": ["grocery", "general store", "provision store"],
    "showroom": ["dealership", "outlet", "store"],
    "vegetable market": ["sabzi mandi", "mandi", "vegetable bazaar"],
    "sabzi mandi": ["vegetable market", "mandi"],
    # Government / Civic
    "police": ["thana", "chowki", "police station", "police chowki"],
    "thana": ["police", "police station", "chowki"],
    "fire station": ["fire brigade", "fire department", "agni shaman"],
    "government office": [
        "sarkari karyalay",
        "collectorate",
        "taluka office",
        "municipal office",
        "nagarpalika",
    ],
    "court": ["nyayalay", "judicial", "high court", "district court", "sessions court"],
    "municipality": [
        "nagarpalika",
        "municipal corporation",
        "amc",
        "vmc",
        "bmc",
        "civic body",
    ],
    # Transport / Infrastructure
    "bus stop": ["bus stand", "bus station", "busstop"],
    "bus stand": ["bus stop", "bus station", "depot"],
    "railway station": [
        "train station",
        "railway",
        "rail station",
        "junction",
        "terminus",
    ],
    "metro station": ["metro", "subway station"],
    "airport": ["aerodrome", "air terminal"],
    "auto stand": ["auto rickshaw stand", "three wheeler stand"],
    "taxi stand": ["cab stand", "taxi", "auto stand"],
    "parking": ["car park", "parking lot", "parking area", "multilevel parking"],
    # Utilities / Services
    "gym": ["fitness center", "health club", "workout", "crossfit"],
    "salon": ["parlour", "barber", "beauty salon", "hair salon", "hair cut", "spa"],
    "hospital waste": ["biomedical waste"],
    "water": ["water supply", "tanker", "well", "borewll"],
    # -----------------------------------------------------------------------
    # 3. COMMON ABBREVIATIONS & MISSPELLINGS
    # -----------------------------------------------------------------------
    "mcd": ["mcdonalds", "mc donalds"],
    "kfc": ["kentucky fried chicken"],
    "dominos": ["domino's pizza", "pizza"],
    "bsnl": ["telecom", "broadband", "telephone"],
    "lic": ["life insurance", "insurance"],
    "sbi": ["state bank", "state bank of india"],
    "hdfc": ["hdfc bank", "housing development finance"],
    "icici": ["icici bank"],
    "nh": ["national highway", "highway"],
    "sh": ["state highway", "highway"],
    "it park": [
        "software park",
        "tech park",
        "information technology park",
        "it hub",
        "infosys",
        "tcs",
        "wipro",
    ],
    "industrial area": ["gidc", "sidc", "industrial estate", "midc"],
    "gidc": ["industrial area", "industrial estate", "gujarat industrial"],
}

# ---------------------------------------------------------------------------
# COMMON COMMERCIAL & BUILDING PHONETIC TYPOS
# ---------------------------------------------------------------------------
PHONETIC_TYPOS: dict[str, list[str]] = {
    "enterpriz": ["enterprise", "enterprises"],
    "enterprize": ["enterprise", "enterprises"],
    "enterprizes": ["enterprises", "enterprise"],
    "enterprisz": ["enterprise", "enterprises"],
    "enterprises": ["enterprise"],
    "enterprise": ["enterprises"],
    "sentar": ["center", "centre"],
    "centar": ["center", "centre"],
    "centre": ["center"],
    "center": ["centre"],
    "plasa": ["plaza"],
    "plaaza": ["plaza"],
    "plaza": ["plasa"],
    "komplex": ["complex"],
    "complexe": ["complex"],
    "complex": ["komplex"],
    "socity": ["society"],
    "soc": ["society"],
    "society": ["soc"],
    "aprtment": ["apartment", "apartments"],
    "appartment": ["apartment", "apartments"],
    "apartments": ["apartment"],
    "apartment": ["apartments"],
    "bhawan": ["bhavan"],
    "bhavan": ["bhawan"],
    "traider": ["traders", "trader"],
    "traiders": ["traders", "trader"],
    "trader": ["traders"],
    "traders": ["trader"],
    "kemist": ["chemist"],
    "restorant": ["restaurant"],
    "restarent": ["restaurant"],
    "resturant": ["restaurant"],
    "restaurent": ["restaurant"],
    "bazar": ["bazaar"],
    "bazaar": ["bazar"],
    "dukan": ["dokan", "shop"],
    "dokan": ["dukan", "shop"],
    "vadatal": ["vadtal", "wadtal", "wadatal"],
    "wadatal": ["wadtal", "vadtal", "vadatal"],
    "vadtal": ["wadtal", "vadatal", "wadatal"],
    "wadtal": ["vadtal", "wadatal", "vadatal"],
}


def generate_phonetic_variants(word: str) -> set[str]:
    """Generate Indian-English and regional transliteration variants for a single word.

    Handles:
      - Double vowel variations: aa -> a, ee -> i, oo -> u
      - V <-> W interchangeability (Vadodara/Wadodara, Vadtal/Wadtal)
      - Inner vowel elision in Indian placenames: -ata- -> -ta-, -ada- -> -da-
      - Common commercial typos: enterpriz -> enterprise, etc.
    """
    import re

    w = word.strip().lower()
    variants: set[str] = {w}

    # 1. Double vowels normalization: aa -> a, ee -> i, oo -> u
    norm_vowels = re.sub(r"aa+", "a", w)
    norm_vowels = re.sub(r"ee+", "i", norm_vowels)
    norm_vowels = re.sub(r"oo+", "u", norm_vowels)
    if norm_vowels != w:
        variants.add(norm_vowels)

    # 2. V <-> W transliteration swap (both for original and vowel-normalized)
    for base in list(variants):
        if "w" in base:
            variants.add(base.replace("w", "v"))
        if "v" in base:
            variants.add(base.replace("v", "w"))

    # 3. Inner vowel elision (vadatal -> vadtal, wadatal -> wadtal)
    for base in list(variants):
        if "ata" in base:
            variants.add(base.replace("ata", "ta"))
        if "ada" in base:
            variants.add(base.replace("ada", "da"))

    # 4. Dictionary lookup for phonetic typos & replacements
    for base in list(variants):
        if base in PHONETIC_TYPOS:
            variants.update(PHONETIC_TYPOS[base])

    return {v for v in variants if len(v) >= 2}


def expand_query(query: str) -> list[str]:
    """Return the query plus synonym and phonetic expansions.

    The returned list always starts with the original query so the primary
    keyword match is never lost.

    Supports:
      - Category synonyms ("petrol pump" -> ["fuel station", ...])
      - Multi-word phonetic transliteration ("aanand enterpriz" -> ["anand enterprise", ...])
      - V <-> W placename variations ("wadatal" -> ["wadtal", "vadtal", "vadatal", ...])

    Example:
        expand_query("wadatal")
        # -> ["wadatal", "vadtal", "wadtal", "vadatal"]

        expand_query("aanand enterpriz")
        # -> ["aanand enterpriz", "anand enterprise", "anand enterprises", ...]
    """
    import itertools

    q = query.strip().lower()
    seen: set[str] = {q}
    result: list[str] = [query]

    # 1. Direct dictionary lookup (e.g. "petrol pump", "vadodara")
    if q in SYNONYMS:
        for term in SYNONYMS[q]:
            t_low = term.lower()
            if t_low not in seen:
                seen.add(t_low)
                result.append(term)

    # 2. Multi-word phrase expansion (e.g. "aanand enterpriz" -> "anand enterprise")
    tokens = q.split()
    if len(tokens) > 1:
        token_variants = [list(generate_phonetic_variants(tok))[:3] for tok in tokens]
        for combo in itertools.product(*token_variants):
            phrase = " ".join(combo)
            if phrase not in seen:
                seen.add(phrase)
                result.append(phrase)
                if len(result) >= 12:  # Cap expansion size
                    break
    else:
        # Single-word phonetic variants (e.g. "wadatal" -> "vadtal", "wadtal")
        for v in generate_phonetic_variants(q):
            if v not in seen:
                seen.add(v)
                result.append(v)
                if len(result) >= 10:
                    break

    return result
