from jod562_gis_backend.services.fleet.analytics import (
    decode_geohash_center,
    encode_geohash,
    get_fleet_analytics_summary,
    get_fleet_coverage_heatmap,
    get_trip_replay,
)
from jod562_gis_backend.services.fleet.audit import list_audit_logs, record_audit_log
from jod562_gis_backend.services.fleet.dispatch import match_dispatch_drivers
from jod562_gis_backend.services.fleet.geofences import (
    create_geofence,
    delete_geofence,
    evaluate_driver_geofences,
    get_geofence,
    list_geofences,
)
from jod562_gis_backend.services.fleet.optimizer import (
    RouteOptimizerService,
    haversine_distance_meters,
)
from jod562_gis_backend.services.fleet.registries import (
    create_driver,
    create_drivers_batch,
    create_vehicle,
    create_vehicles_batch,
    get_driver,
    get_vehicle,
    list_drivers,
    list_vehicles,
    pair_driver_vehicle,
    update_driver,
    update_vehicle,
)
from jod562_gis_backend.services.fleet.sos import trigger_sos_alert
from jod562_gis_backend.services.fleet.tasks import (
    create_task,
    create_tasks_batch,
    get_task,
    get_trip,
    get_trip_breadcrumbs,
    list_tasks,
    transition_task_status,
    update_trip_waypoint,
)
from jod562_gis_backend.services.fleet.telemetry import (
    get_driver_live_location,
    get_org_live_locations,
    ingest_telemetry_batch,
)
from jod562_gis_backend.services.fleet.webhooks import (
    create_webhook,
    delete_webhook,
    dispatch_webhook_event,
    generate_webhook_signature,
    get_webhook,
    list_webhooks,
)

__all__ = [
    "RouteOptimizerService",
    "create_driver",
    "create_drivers_batch",
    "create_geofence",
    "create_task",
    "create_tasks_batch",
    "create_vehicle",
    "create_vehicles_batch",
    "create_webhook",
    "decode_geohash_center",
    "delete_geofence",
    "delete_webhook",
    "dispatch_webhook_event",
    "encode_geohash",
    "evaluate_driver_geofences",
    "generate_webhook_signature",
    "get_driver",
    "get_driver_live_location",
    "get_fleet_analytics_summary",
    "get_fleet_coverage_heatmap",
    "get_geofence",
    "get_org_live_locations",
    "get_task",
    "get_trip",
    "get_trip_breadcrumbs",
    "get_trip_replay",
    "get_vehicle",
    "get_webhook",
    "haversine_distance_meters",
    "ingest_telemetry_batch",
    "list_audit_logs",
    "list_drivers",
    "list_geofences",
    "list_tasks",
    "list_vehicles",
    "list_webhooks",
    "match_dispatch_drivers",
    "pair_driver_vehicle",
    "record_audit_log",
    "transition_task_status",
    "trigger_sos_alert",
    "update_driver",
    "update_trip_waypoint",
    "update_vehicle",
]
