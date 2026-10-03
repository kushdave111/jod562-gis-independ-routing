from typing import Annotated

from fastapi import APIRouter, Header, Query, Request, Response

from jod562_gis_backend.auth.dependencies import OptionalPrincipal
from jod562_gis_backend.schemas.static_map import StaticMapFormat, StaticMapStyle
from jod562_gis_backend.services.static_map import StaticMapServiceDep

router = APIRouter()


@router.get(
    "",
    summary="Generate Static Map Snapshot Image",
    response_class=Response,
    responses={
        200: {
            "content": {
                "image/png": {},
                "image/jpeg": {},
                "image/webp": {},
            },
            "description": "Rendered static map image bytes",
        },
        304: {"description": "Image unchanged; matches ETag cached in client"},
    },
)
async def get_static_map(
    request: Request,
    service: StaticMapServiceDep,
    principal: OptionalPrincipal = None,
    center: Annotated[
        str | None,
        Query(
            description="Center coordinates as 'latitude,longitude' (e.g. 28.6139,77.2090). Auto-calculated if omitted."
        ),
    ] = None,
    zoom: Annotated[
        int | None,
        Query(
            ge=0,
            le=20,
            description="Zoom level between 0 and 20. Auto-calculated to fit markers/path if omitted.",
        ),
    ] = None,
    size: Annotated[
        str,
        Query(
            description="Image dimensions as 'WIDTHxHEIGHT' (e.g. 600x400). Maximum 2048x2048."
        ),
    ] = "600x400",
    scale: Annotated[
        int,
        Query(
            ge=1,
            le=2,
            description="Resolution scale factor (1 for standard, 2 for Retina/HiDPI).",
        ),
    ] = 1,
    format: Annotated[
        StaticMapFormat,
        Query(description="Image output format: png, jpg, jpeg, webp."),
    ] = StaticMapFormat.PNG,
    style: Annotated[
        StaticMapStyle,
        Query(
            description="Cartographic visual style: light, dark, satellite-hybrid, topo."
        ),
    ] = StaticMapStyle.LIGHT,
    markers: Annotated[
        list[str] | None,
        Query(
            description="One or more marker specifications (e.g. 'color:red|label:A|icon:restaurant|28.6139,77.2090')."
        ),
    ] = None,
    path: Annotated[
        list[str] | None,
        Query(
            description="One or more polyline paths (e.g. 'color:0x0000ff|weight:5|28.6139,77.2090|28.6200,77.2150' or 'enc:...')."
        ),
    ] = None,
    if_none_match: Annotated[
        str | None,
        Header(alias="If-None-Match"),
    ] = None,
) -> Response:
    """Server-side raster snapshot image generation matching Google Maps Static API specifications.

    - **Auto-Framing**: If center/zoom are omitted, the viewport automatically centers and zooms to fit all markers and path coordinates.
    - **Caching**: Uses Redis cache with ETags and returns HTTP 304 Not Modified when cached in client.
    - **Visual Styling**: Supports 4 themes (light, dark, satellite-hybrid, topo) with Retina 2x scale.
    """
    img_bytes, mime, etag = await service.get_static_map(
        center_str=center,
        zoom=zoom,
        size_str=size,
        scale=scale,
        format_str=format.value,
        style_str=style.value,
        markers_raw=markers,
        paths_raw=path,
    )

    if if_none_match and if_none_match.strip() == etag:
        return Response(status_code=304, headers={"ETag": etag})

    return Response(
        content=img_bytes,
        media_type=mime,
        headers={
            "ETag": etag,
            "Cache-Control": "public, max-age=86400",
        },
    )
