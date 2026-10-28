from jod562_gis_backend.schemas.routing import OptimizationObjective, RouteAlternative

obj = OptimizationObjective.FASTEST
print("obj == OptimizationObjective.FASTEST:", obj == OptimizationObjective.FASTEST)
print("str(obj):", str(obj))

a1 = RouteAlternative(
    summary="A1",
    total_distance_meters=110766.0,
    total_duration_seconds=6198.4,
    delta_distance_meters=0,
    delta_duration_seconds=0,
    overview_polyline="",
    geojson={},
    legs=[],
    cost_overlay=None,
    engine_used="valhalla",
)
a2 = RouteAlternative(
    summary="A2",
    total_distance_meters=111464.0,
    total_duration_seconds=6155.8,
    delta_distance_meters=0,
    delta_duration_seconds=0,
    overview_polyline="",
    geojson={},
    legs=[],
    cost_overlay=None,
    engine_used="valhalla",
)

candidates = [a1, a2]
if obj == OptimizationObjective.FASTEST:
    candidates.sort(key=lambda a: (a.total_duration_seconds, a.total_distance_meters))
else:
    candidates.sort(key=lambda a: (a.total_distance_meters, a.total_duration_seconds))

print("Sorted candidates:")
for c in candidates:
    print(c.summary, c.total_distance_meters, c.total_duration_seconds)
