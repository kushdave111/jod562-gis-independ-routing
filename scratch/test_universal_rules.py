import json
import re
from pathlib import Path

# Load rules
rules_path = Path("docker/routing/indian_road_rules.json")
with open(rules_path, encoding="utf-8") as f:
    RULES = json.load(f)

SPEED_CLAMPS = RULES["speed_clamps_kmh"]
SERVICE_KEYWORDS = RULES["service_road_keywords"]
URBAN_CONGESTION_KEYWORDS = RULES["urban_congestion_keywords"]
URBAN_CONGESTION_MAX = RULES["urban_congestion_max_speed_kmh"]

SH_REGEX = re.compile(RULES["highway_patterns"]["state_highway"], re.IGNORECASE)
NH_REGEX = re.compile(RULES["highway_patterns"]["national_highway"], re.IGNORECASE)
EXPRESSWAY_REGEX = re.compile(RULES["highway_patterns"]["expressway"], re.IGNORECASE)


def calculate_universal_speed(
    highway_tag: str,
    road_name: str | None,
    ref: str | None,
    db_car_speed: float | None,
    lane_count: int | None,
    is_oneway: bool,
) -> tuple[int, str]:
    rname = (road_name or "").strip().lower()
    rref = (ref or "").strip()

    # 1. Service road detection
    is_service = any(kw in rname for kw in SERVICE_KEYWORDS) or highway_tag == "service"
    if is_service:
        return 30, "universal:service_road"

    # 2. Check if interstate/state corridor
    is_expressway = bool(
        EXPRESSWAY_REGEX.search(rref) or EXPRESSWAY_REGEX.search(rname)
    )
    is_nh = bool(NH_REGEX.search(rref) or NH_REGEX.search(rname))
    is_sh = bool(SH_REGEX.search(rref) or SH_REGEX.search(rname))
    is_major_corridor = is_expressway or is_nh or is_sh
    is_multilane_divided = (lane_count and lane_count >= 4) or (
        is_oneway and highway_tag in ("primary", "secondary")
    )

    # 3. Urban congestion / bottleneck check (markets, chowks, nakas)
    # Only applies to non-interstate highways
    is_urban_bottleneck = not is_major_corridor and any(
        kw in rname for kw in URBAN_CONGESTION_KEYWORDS
    )

    # Clamp bounds from class
    clamp = SPEED_CLAMPS.get(highway_tag, {"min": 20, "max": 50, "default": 35})

    speed = None
    source = "universal:class_default"

    if db_car_speed is not None and db_car_speed > 0:
        speed = int(db_car_speed)
        source = "universal:db_clamped"
    else:
        speed = clamp["default"]
        source = "universal:class_default"

    # Multi-lane divided & State Highway flow enhancement
    if is_sh or (is_multilane_divided and highway_tag in ("primary", "secondary")):
        speed = max(speed, 65)
        source = "universal:state_arterial_divided"

    # Apply urban congestion ceiling for local urban streets
    if is_urban_bottleneck or (
        not is_major_corridor
        and not is_multilane_divided
        and highway_tag in ("secondary", "tertiary")
    ):
        speed = min(speed, 45 if not is_urban_bottleneck else URBAN_CONGESTION_MAX)
        source = "universal:urban_friction"

    # Clamp within class bounds
    speed = max(clamp["min"], min(clamp["max"], speed))
    return speed, source


# Test scenarios
test_cases = [
    ("secondary", "Sama - Savli Road", "SH 158", 50, 4, True),
    ("secondary", "Guru Gobindsinhji Marg", None, 80, 2, False),
    ("secondary", "Channi Jakat Naka Circle", None, 80, 2, False),
    ("tertiary", "Ahmedabad - Mumbai Highway Service Road", None, None, 2, False),
    ("motorway", "Vadodara - Ahmedabad Expressway", "NE 1", 100, 6, True),
    ("primary", "Western Express Highway", "NH 48", 80, 8, True),
    ("residential", "Gandhi Road Market", None, 60, 2, False),
    ("service", "Service Lane", None, None, 1, True),
]

print(f"{'Road Name':35s} | {'Class':10s} | {'Speed':5s} | {'Source':25s}")
print("-" * 85)
for hw, name, ref, spd, lanes, oneway in test_cases:
    calc_spd, src = calculate_universal_speed(hw, name, ref, spd, lanes, oneway)
    print(f"{name:35s} | {hw:10s} | {calc_spd:5d} | {src:25s}")
