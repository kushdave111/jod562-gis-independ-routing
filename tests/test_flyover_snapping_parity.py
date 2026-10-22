from unittest.mock import AsyncMock, MagicMock

import pytest

from jod562_gis_backend.clients.valhalla import ValhallaClient
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import VehicleProfileType


@pytest.mark.asyncio
async def test_valhalla_snapping_excludes_bridge_by_default():
    """Verify that ValhallaClient applies exclude_bridge on break endpoints to match Google Maps surface behavior."""
    client = ValhallaClient(base_url="http://mock-valhalla")
    client.post = AsyncMock()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "trip": {
            "summary": {"length": 0.376, "time": 49.8},
            "legs": [{"maneuvers": []}],
        }
    }
    client.post.return_value = mock_resp

    loc1 = Coordinate(lat=22.317076, lng=73.168173)  # Easycater HQ
    loc2 = Coordinate(lat=22.3186022, lng=73.1708206)  # Genda Circle

    res = await client.route(
        locations=[loc1, loc2],
        profile=VehicleProfileType.MOTORCYCLE,
    )

    assert res["trip"]["summary"]["length"] == 0.376

    # Verify posted payload structure
    client.post.assert_called_once()
    call_args = client.post.call_args[1]["json"]
    sent_locations = call_args["locations"]
    assert len(sent_locations) == 2

    # Verify exclude_bridge filter is applied on break endpoints
    assert sent_locations[0]["search_filter"] == {
        "exclude_bridge": True,
        "exclude_tunnel": False,
    }
    assert sent_locations[1]["search_filter"] == {
        "exclude_bridge": True,
        "exclude_tunnel": False,
    }


@pytest.mark.asyncio
async def test_valhalla_snapping_custom_override():
    """Verify that custom search_filters are preserved if explicitly supplied by caller."""
    client = ValhallaClient(base_url="http://mock-valhalla")
    client.post = AsyncMock()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"trip": {"summary": {}, "legs": []}}
    client.post.return_value = mock_resp

    custom_loc = {
        "lat": 22.3186,
        "lon": 73.1708,
        "type": "break",
        "search_filter": {"exclude_bridge": False},
    }

    await client.route(locations=[custom_loc])
    call_args = client.post.call_args[1]["json"]
    assert call_args["locations"][0]["search_filter"]["exclude_bridge"] is False
