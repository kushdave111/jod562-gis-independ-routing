"""Vehicle category profiles, road-class speed calibration, legal access rules, and hierarchy weights."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jod562_gis_backend.routing_engine.graph import RoadGraph

IST_TZ = timezone(timedelta(hours=5, minutes=30))


CANONICAL_PROFILES = ("car", "moto", "auto", "hgv", "bus", "bike", "walk")

EXPRESSWAY_CLASSES = frozenset({"motorway", "motorway_link"})
NON_MOTOR_CLASSES = frozenset(
    {
        "steps",
        "footway",
        "pedestrian",
        "bridleway",
        "cycleway",
        "path",
        "under construction",
    }
)
LOCAL_RESIDENTIAL_CLASSES = frozenset({"residential", "living_street", "unclassified"})
TRACK_CLASSES = frozenset(
    {
        "track",
        "track_grade1",
        "track_grade2",
        "track_grade3",
        "track_grade4",
        "track_grade5",
    }
)

# Realistic India operating speeds (km/h) per profile and road class
# Calibrated to match Google Maps free-flow/baseline speeds before junction delays and IST traffic.
PROFILE_CLASS_SPEEDS_KMH: dict[str, dict[str, float]] = {
    "car": {
        "motorway": 80.0,
        "motorway_link": 44.0,
        "trunk": 56.0,
        "trunk_link": 36.0,
        "primary": 40.0,
        "primary_link": 30.0,
        "secondary": 34.0,
        "secondary_link": 26.0,
        "tertiary": 28.0,
        "tertiary_link": 22.0,
        "unclassified": 22.0,
        "residential": 19.0,
        "living_street": 15.0,
        "service": 14.0,
        "busway": 30.0,
        "unknown": 25.0,
        "track": 10.0,
        "track_grade1": 12.0,
        "track_grade2": 10.0,
        "track_grade3": 8.0,
        "track_grade4": 6.0,
        "track_grade5": 6.0,
    },
    "moto": {
        "trunk": 56.0,
        "trunk_link": 36.0,
        "primary": 42.0,
        "primary_link": 32.0,
        "secondary": 36.0,
        "secondary_link": 28.0,
        "tertiary": 30.0,
        "tertiary_link": 24.0,
        "unclassified": 24.0,
        "residential": 22.0,
        "living_street": 17.0,
        "service": 16.0,
        "busway": 28.0,
        "unknown": 25.0,
        "track": 14.0,
        "track_grade1": 16.0,
        "track_grade2": 14.0,
        "track_grade3": 12.0,
        "track_grade4": 10.0,
        "track_grade5": 8.0,
    },
    "auto": {
        "trunk": 38.0,
        "trunk_link": 28.0,
        "primary": 30.0,
        "primary_link": 24.0,
        "secondary": 26.0,
        "secondary_link": 22.0,
        "tertiary": 22.0,
        "tertiary_link": 19.0,
        "unclassified": 19.0,
        "residential": 18.0,
        "living_street": 14.0,
        "service": 13.0,
        "busway": 22.0,
        "unknown": 20.0,
        "track": 10.0,
        "track_grade1": 12.0,
        "track_grade2": 10.0,
        "track_grade3": 8.0,
        "track_grade4": 6.0,
        "track_grade5": 6.0,
    },
    "hgv": {
        "motorway": 64.0,
        "motorway_link": 34.0,
        "trunk": 44.0,
        "trunk_link": 28.0,
        "primary": 30.0,
        "primary_link": 22.0,
        "secondary": 24.0,
        "secondary_link": 18.0,
        "tertiary": 20.0,
        "tertiary_link": 16.0,
        "unclassified": 15.0,
        "residential": 12.0,
        "living_street": 10.0,
        "service": 10.0,
        "busway": 20.0,
        "unknown": 18.0,
        "track": 8.0,
        "track_grade1": 9.0,
        "track_grade2": 8.0,
        "track_grade3": 6.0,
        "track_grade4": 5.0,
        "track_grade5": 5.0,
    },
    "bus": {
        "motorway": 70.0,
        "motorway_link": 38.0,
        "trunk": 48.0,
        "trunk_link": 30.0,
        "primary": 33.0,
        "primary_link": 24.0,
        "secondary": 27.0,
        "secondary_link": 20.0,
        "tertiary": 22.0,
        "tertiary_link": 18.0,
        "unclassified": 17.0,
        "residential": 14.0,
        "living_street": 10.0,
        "service": 11.0,
        "busway": 34.0,
        "unknown": 20.0,
        "track": 8.0,
        "track_grade1": 9.0,
        "track_grade2": 8.0,
        "track_grade3": 6.0,
        "track_grade4": 5.0,
        "track_grade5": 5.0,
    },
    "bike": {
        "trunk": 13.0,
        "trunk_link": 13.0,
        "primary": 15.0,
        "primary_link": 14.0,
        "secondary": 15.0,
        "secondary_link": 14.0,
        "tertiary": 15.0,
        "tertiary_link": 14.0,
        "unclassified": 14.0,
        "residential": 14.0,
        "living_street": 13.0,
        "service": 12.0,
        "cycleway": 17.0,
        "path": 12.0,
        "footway": 9.0,
        "pedestrian": 9.0,
        "unknown": 13.0,
        "track": 11.0,
        "track_grade1": 13.0,
        "track_grade2": 12.0,
        "track_grade3": 11.0,
        "track_grade4": 9.0,
        "track_grade5": 9.0,
    },
    "walk": {
        "trunk": 4.8,
        "trunk_link": 4.8,
        "primary": 4.8,
        "primary_link": 4.8,
        "secondary": 5.0,
        "secondary_link": 5.0,
        "tertiary": 5.0,
        "tertiary_link": 5.0,
        "unclassified": 5.0,
        "residential": 5.0,
        "living_street": 5.0,
        "service": 5.0,
        "footway": 5.2,
        "pedestrian": 5.2,
        "path": 5.0,
        "steps": 3.5,
        "cycleway": 4.8,
        "bridleway": 4.5,
        "unknown": 5.0,
        "track": 4.8,
        "track_grade1": 4.8,
        "track_grade2": 4.8,
        "track_grade3": 4.5,
        "track_grade4": 4.5,
        "track_grade5": 4.5,
    },
}

# Market & collector hints ported from Go engine
OLD_CITY_MARKET_STREETS = frozenset(
    {
        "MG Road",
        "Jail Road",
        "Dandia Bazaar Road",
        "Panigate Road",
        "Raopura Road",
        "Navabazar Road",
        "Jubilee Baug Road",
    }
)
ARTERIAL_COLLECTOR_STREETS = frozenset(
    {
        "Pani Tanki Road",
        "Sawad Main Road",
        "Mental Hospital Road",
        "Muktanand Road",
        "Shri Muktajivan Marg",
        "Warasiya Ring Road",
        "Harni - Warasiya Ring Road",
    }
)


def normalize_profile_key(profile: object) -> str:
    """Normalize any VehicleProfileType or string alias to canonical internal key."""
    p = str(getattr(profile, "value", profile)).lower().strip()
    if p in ("car", "driving", "4w", "four_wheeler"):
        return "car"
    if p in ("motorcycle", "moto", "2w", "two_wheeler", "motorbike"):
        return "moto"
    if p in ("auto", "3w", "three_wheeler", "rickshaw", "autorickshaw", "auto_rickshaw"):
        return "auto"
    if p in ("truck", "hgv", "heavy"):
        return "hgv"
    if p in ("bus", "coach", "transit"):
        return "bus"
    if p in ("bicycle", "cycle", "bike"):
        return "bike"
    if p in ("walk", "pedestrian", "foot"):
        return "walk"
    return "car"


def is_expressway(road_class: str, road_name: str, road_id: str = "") -> bool:
    """Return True if edge belongs to an access-controlled expressway (e.g., NE-1, NE-4)."""
    rc = road_class.lower()
    if rc in EXPRESSWAY_CLASSES:
        return True
    rn = road_name.lower()
    if rc in ("trunk", "trunk_link") and "expressway" in rn:
        return True
    rid = road_id.lower()
    return "ne-1" in rid or "ne1" in rid or "ne-4" in rid or "ne4" in rid


def is_edge_accessible(
    road_class: str,
    road_name: str,
    profile_key: str,
    road_id: str = "",
) -> bool:
    """Determine if a vehicle category is legally allowed on this road edge."""
    rc = road_class.lower()
    if rc == "under construction":
        return False

    expressway = is_expressway(rc, road_name, road_id)

    if profile_key in ("moto", "auto", "bike", "walk"):
        if expressway:
            return False

    if profile_key in ("car", "moto", "auto", "hgv", "bus"):
        if rc in NON_MOTOR_CLASSES:
            return False
    elif profile_key == "bike":
        if rc in ("steps", "bridleway"):
            return False

    return True


def resolve_calibrated_speed_kmh(
    graph: RoadGraph,
    edge_idx: int,
    profile_key: str,
) -> float:
    """Resolve calibrated real-world India speed (km/h) for ETA & search."""
    rc = graph.get_edge_class(edge_idx).lower()
    profile_table = PROFILE_CLASS_SPEEDS_KMH.get(profile_key, PROFILE_CLASS_SPEEDS_KMH["car"])
    if rc in profile_table:
        return profile_table[rc]

    # Fallback defaults if class is unmapped
    if profile_key == "walk":
        return 5.0
    if profile_key == "bike":
        return 14.0
    if profile_key == "hgv":
        return 25.0
    if profile_key == "bus":
        return 28.0
    if profile_key == "auto":
        return 26.0
    if profile_key == "moto":
        return 32.0
    return 32.0


def compute_edge_search_weight(
    graph: RoadGraph,
    edge_idx: int,
    profile_key: str,
    avoid_tolls: bool = False,
    objective: str = "fastest",
) -> float:
    """Compute traversal search cost (inf if forbidden) incorporating road hierarchy & anti-shortcut penalties."""
    if avoid_tolls and graph.edge_toll[edge_idx] != 0:
        return float("inf")

    rc = graph.get_edge_class(edge_idx).lower()
    road_name = graph.get_edge_name(edge_idx)
    road_id = graph.get_edge_road_id(edge_idx)

    if not is_edge_accessible(rc, road_name, profile_key, road_id):
        return float("inf")

    dist = float(graph.edge_dist[edge_idx])
    if objective == "shortest":
        # Even in shortest mode, keep non-walk profiles off tracks/service cuts unless needed
        if rc in TRACK_CLASSES and profile_key not in ("walk", "bike"):
            return dist * 4.0
        return dist

    speed_kmh = resolve_calibrated_speed_kmh(graph, edge_idx, profile_key)
    speed_mps = max(1.0, speed_kmh * 1000.0 / 3600.0)
    duration_sec = dist / speed_mps

    # Walk & bicycle rely purely on distance/time without car-highway bias
    if profile_key == "walk":
        if rc in ("footway", "pedestrian", "path", "living_street"):
            return duration_sec * 0.90
        if rc in ("trunk", "primary"):
            return duration_sec * 1.15
        return duration_sec

    if profile_key == "bike":
        if rc == "cycleway":
            return duration_sec * 0.80
        if rc in ("residential", "tertiary", "living_street", "secondary"):
            return duration_sec * 0.95
        if rc in ("trunk", "trunk_link"):
            return duration_sec * 1.35
        return duration_sec

    # Motor vehicle hierarchy penalties to prevent mid-highway village shortcuts
    is_unnamed = not road_name or road_name == "Unnamed Road"

    if rc in ("motorway", "motorway_link", "expressway"):
        duration_sec *= 0.85
    elif rc in ("trunk", "trunk_link"):
        duration_sec *= 0.90
    elif rc in ("primary", "primary_link"):
        duration_sec *= 0.94
    elif rc in ("secondary", "secondary_link"):
        duration_sec *= 1.05
    elif rc in ("tertiary", "tertiary_link"):
        duration_sec *= 1.12 if not is_unnamed else 1.25
    elif rc in LOCAL_RESIDENTIAL_CLASSES:
        if profile_key in ("hgv", "bus"):
            duration_sec *= 4.00 if not is_unnamed else 5.00
        elif profile_key == "moto":
            duration_sec *= 1.50 if not is_unnamed else 2.10
        elif profile_key == "auto":
            duration_sec *= 1.65 if not is_unnamed else 2.30
        else:  # car
            duration_sec *= 1.90 if not is_unnamed else 2.80
    elif rc == "service":
        if profile_key in ("hgv", "bus"):
            duration_sec *= 5.50
        elif profile_key == "moto":
            duration_sec *= 2.40 if not is_unnamed else 3.20
        else:
            duration_sec *= 3.00 if not is_unnamed else 4.50
    elif rc in TRACK_CLASSES:
        duration_sec *= 4.00 if profile_key == "moto" else 6.50

    # Grade-separated flyover / bridge preference
    rn_lower = road_name.lower()
    if "flyover" in rn_lower or "bridge" in rn_lower:
        duration_sec *= 0.85

    if road_name in OLD_CITY_MARKET_STREETS:
        duration_sec *= 1.80
    elif road_name in ARTERIAL_COLLECTOR_STREETS:
        duration_sec *= 0.92

    return duration_sec


def get_ist_time(now_utc: datetime | None = None) -> datetime:
    """Return current or provided datetime converted to Asia/Kolkata (IST, UTC+05:30)."""
    dt = now_utc or datetime.now(UTC)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(IST_TZ)


def get_ist_traffic_speed_factor(
    road_class: str,
    profile_key: str,
    now_ist: datetime | None = None,
) -> float:
    """Return a Google Maps-style India IST speed multiplier in (0.65, 1.0] for a road class.

    Applies urban congestion across morning peak (09:00-11:30), daytime (11:30-17:30),
    and evening rush (17:30-21:00) IST, while leaving walk/bike and late-night free-flow at 1.0.
    """
    if profile_key in ("walk", "bike"):
        return 1.0

    dt = now_ist if now_ist is not None else get_ist_time()
    hour = dt.hour + (dt.minute / 60.0)
    rc = road_class.lower().strip()

    is_motorway = rc in ("motorway", "motorway_link", "expressway")
    is_trunk = rc in ("trunk", "trunk_link")
    is_moto = profile_key == "moto"

    if hour < 7.0 or hour >= 22.0:
        return 1.0
    if 7.0 <= hour < 9.0:
        if is_motorway:
            return 0.98
        if is_trunk:
            return 0.94 if is_moto else 0.91
        return 0.90 if is_moto else 0.85
    if 9.0 <= hour < 11.5:
        if is_motorway:
            return 0.96
        if is_trunk:
            return 0.92 if is_moto else 0.89
        return 0.83 if is_moto else 0.76
    if 11.5 <= hour < 17.5:
        if is_motorway:
            return 0.98
        if is_trunk:
            return 0.96 if is_moto else 0.93
        return 0.90 if is_moto else 0.85
    if 17.5 <= hour < 21.0:
        if is_motorway:
            return 0.95
        if is_trunk:
            return 0.91 if is_moto else 0.86
        return 0.80 if is_moto else 0.72
    # 21:00 - 22:00 evening wind-down
    if is_motorway:
        return 0.99
    if is_trunk:
        return 0.96
    return 0.92 if is_moto else 0.88


def get_ist_signal_scale(now_ist: datetime | None = None) -> float:
    """Return intersection/signal wait multiplier for current IST period."""
    dt = now_ist if now_ist is not None else get_ist_time()
    hour = dt.hour + (dt.minute / 60.0)
    if hour < 7.0 or hour >= 22.0:
        return 0.80
    if 9.0 <= hour < 11.5 or 17.5 <= hour < 21.0:
        return 1.25
    if 11.5 <= hour < 17.5:
        return 1.10
    return 1.0


def compute_junction_delay_seconds(
    turn_signed_deg: float,
    next_road_class: str,
    is_arterial_crossing: bool,
    profile_key: str,
    traffic: bool = True,
    now_ist: datetime | None = None,
) -> float:
    """Compute realistic India junction delay (turns, U-turns, and signalized crossings)."""
    if profile_key == "walk":
        return 0.0

    abs_deg = abs(turn_signed_deg)
    rc = next_road_class.lower().strip()
    is_major_next = rc in ("trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link")

    if profile_key == "bike":
        if abs_deg > 135.0:
            base = 6.0
        elif abs_deg > 45.0:
            base = 3.5
        elif is_arterial_crossing and rc != "motorway":
            base = 4.0
        else:
            base = 0.0
        return base

    sig_scale = get_ist_signal_scale(now_ist) if traffic else 1.0

    if abs_deg <= 20.0:
        # Straight through: add signalized intersection wait only at major arterial crossings
        if is_arterial_crossing and rc not in ("motorway", "motorway_link"):
            base = 9.0 if profile_key == "moto" else (14.0 if profile_key in ("hgv", "bus") else 12.0)
            return base * sig_scale
        return 0.0

    if abs_deg <= 45.0:
        base = 3.0 if profile_key == "moto" else (6.0 if profile_key in ("hgv", "bus") else 4.5)
    elif abs_deg <= 135.0:
        # Left-hand traffic (India): right turns (turn_signed_deg > 0) cross oncoming lanes
        is_right_turn = turn_signed_deg > 0.0
        if profile_key == "moto":
            base = 7.5 if is_right_turn else 5.5
        elif profile_key in ("hgv", "bus"):
            base = 15.0 if is_right_turn else 12.0
        else:
            base = 11.0 if is_right_turn else 8.0
        if is_major_next:
            base += 4.0 if profile_key == "moto" else 6.0
    elif abs_deg >= 158.0:
        # True U-turn / hairpin loop reversal
        base = 20.0 if profile_key == "moto" else (45.0 if profile_key in ("hgv", "bus") else 35.0)
        if is_major_next:
            base += 5.0
    else:
        # Sharp turn (135..158 deg)
        base = 14.0 if profile_key == "moto" else (28.0 if profile_key in ("hgv", "bus") else 22.0)
        if is_major_next:
            base += 4.0

    return base * sig_scale
