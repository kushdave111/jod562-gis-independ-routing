from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class LayerKey(StrEnum):
    STATES = "states"
    DISTRICTS = "districts"
    RAILWAYS = "railways"
    WATERWAYS = "waterways"
    WATERBODIES = "waterbodies"
    TRANSPORT_AREAS = "transport_areas"
    ROADS = "roads"
    LULC = "lulc"
    ALL = "all"


class TileCoord(BaseModel):
    z: int = Field(..., ge=0, le=22, description="zoom level 0 to 22")
    x: int = Field(..., ge=0, description="Tile x coordinate")
    y: int = Field(..., ge=0, description="Tile y coordinate")


class LayerMetadata(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    layer_key: str
    table_name: str
    description: str
    geometry_type: str
    feature_count: int
    minzoom: int
    maxzoom: int
    bounds: list[float]
    fields: dict[str, str] = Field(default_factory=dict)


class VectorLayerSchema(BaseModel):
    id: str
    fields: dict[str, str]
    description: str | None = None
    minzoom: int
    maxzoom: int


class TileJSON(BaseModel):
    tilejson: str = "3.0.0"
    name: str
    description: str | None = None
    version: str = "1.0.0"
    attribution: str | None = "JOD562 GIS Platform"
    scheme: str = "xyz"
    tiles: list[str]
    minzoom: int = 0
    maxzoom: int = 22
    bounds: list[float] = [68.1, 6.7, 97.4, 35.5]
    center: list[float] = [78.9629, 20.5937, 5]
    vector_layers: list[VectorLayerSchema] = Field(default_factory=list)


class GeoJSONLayerQuery(BaseModel):
    bbox: str | None = Field(
        None, description="Bounding box filter: min_lng,min_lat,max_lng,max_lat"
    )
    state_code: str | None = Field(
        None, description="Optional 2-letter state code filter (e.g. DL, MH, GJ)"
    )
    simplify: float | None = Field(
        None, ge=0.0, le=1.0, description="Tolerance for ST_SimplifyPreserveTopology"
    )
    limit: int = Field(100, ge=1, le=1000, description="Maximum features returned")
    offset: int = Field(0, ge=0, description="Pagination offset")
