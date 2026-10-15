from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from jod562_gis_backend.schemas.common import Coordinate


class POISearchRequest(BaseModel):
    """Query parameters for searching points of interest."""

    model_config = ConfigDict(from_attributes=True)

    query: str | None = Field(None, description="Text search term")
    category_group: str | None = Field(
        None, description="Category filter (e.g. food, tourism)"
    )
    place_type: str | None = Field(None, description="Specific place type")
    location: Coordinate | None = Field(
        None, description="Center coordinate for radial search"
    )
    radius_meters: float = Field(
        default=5000.0, ge=0.0, description="Radial search distance in meters"
    )
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class POIResponse(BaseModel):
    """API contract for Point of Interest records."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    place_id: int | None = None
    place_name: str
    place_type: str | None = None
    category_group: str | None = None
    full_address: str | None = None
    contact_number: str | None = None
    website: str | None = None
    location: Coordinate = Field(
        ...,
        validation_alias=AliasChoices("location", "geom"),
        description="Coordinates of the POI (lat, lng)",
    )
    status: str = "active"


class MultilingualNameResponse(BaseModel):
    """API contract for place names across Indian scheduled languages."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    text: str | None = None
    roman: str | None = None
    hindi: str | None = None
    bengali: str | None = None
    gujarati: str | None = None
    kannada: str | None = None
    malayalam: str | None = None
    marathi: str | None = None
    punjabi: str | None = None
    tamil: str | None = None
    telugu: str | None = None
    urdu: str | None = None
    state_code: str
    location: Coordinate = Field(
        ...,
        validation_alias=AliasChoices("location", "geom"),
        description="Centroid or representative coordinates",
    )


class PincodeLookupResponse(BaseModel):
    """API contract for postal code lookups."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    pincode: str = Field(
        ..., pattern=r"^[1-9][0-9]{5}$", description="6-digit Indian PIN code"
    )
    office_name: str | None = None
    division: str | None = None
    region: str | None = None
    circle: str | None = None
    state_code: str | None = None


class ReverseGeocodeRequest(BaseModel):
    """Request payload for reverse geocoding coordinates to addresses."""

    model_config = ConfigDict(from_attributes=True)

    location: Coordinate
    radius_meters: float = Field(default=1000.0, ge=0.0, le=50000.0)


class ReverseGeocodeResponse(BaseModel):
    """API contract for reverse geocoded address information."""

    model_config = ConfigDict(from_attributes=True)

    location: Coordinate = Field(..., validation_alias=AliasChoices("location", "geom"))
    pincode: str | None = None
    street: str | None = None
    locality: str | None = None
    sub_district: str | None = None
    district: str | None = None
    state: str | None = None
    country: str = "India"
    formatted_address: str


class GeocodeCandidate(BaseModel):
    """API contract for a forward geocoding or autocomplete result candidate."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    primary_text: str | None = None
    secondary_text: str | None = None
    formatted_address: str
    category: str | None = None
    place_type: str | None = None
    location: Coordinate
    confidence_score: float = Field(default=1.0, ge=0.0, le=1.0)
    distance_meters: float | None = None


class GeocodeForwardResponse(BaseModel):
    """API contract for forward geocoding results."""

    query: str
    candidates: list[GeocodeCandidate]


class AutocompleteResponse(BaseModel):
    """API contract for typeahead autocomplete suggestions."""

    query: str
    suggestions: list[GeocodeCandidate]
    query_predictions: list[str] = Field(default_factory=list)


class PlaceSearchTextRequest(BaseModel):
    """Request payload for structured text search across places."""

    model_config = ConfigDict(from_attributes=True)

    text_query: str = Field(..., min_length=1, description="Query text to search for")
    location_bias: Coordinate | None = Field(
        None, description="Center coordinate for proximity bias"
    )
    radius_meters: float = Field(
        default=5000.0, ge=0.0, description="Search radius in meters"
    )
    category_group: str | None = Field(None, description="Category filter")
    place_type: str | None = Field(None, description="Specific place type")
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class PlaceSearchNearbyRequest(BaseModel):
    """Request payload for structured nearby radial search across places."""

    model_config = ConfigDict(from_attributes=True)

    location: Coordinate = Field(..., description="Center coordinate for nearby search")
    radius_meters: float = Field(
        default=1000.0, ge=0.0, le=50000.0, description="Radial search radius in meters"
    )
    category_group: str | None = Field(None, description="Category filter")
    place_type: str | None = Field(None, description="Specific place type")
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


__all__ = [
    "AutocompleteResponse",
    "GeocodeCandidate",
    "GeocodeForwardResponse",
    "MultilingualNameResponse",
    "POIResponse",
    "POISearchRequest",
    "PincodeLookupResponse",
    "PlaceSearchNearbyRequest",
    "PlaceSearchTextRequest",
    "ReverseGeocodeRequest",
    "ReverseGeocodeResponse",
]
