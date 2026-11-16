import json
from decimal import Decimal
from typing import Any, Self

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from jod562_gis_backend.schemas.common import Coordinate


class POISearchRequest(BaseModel):
    """Query parameters for searching points of interest."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    query: str | None = Field(None, description="Text search term")
    category: str | None = Field(
        None,
        validation_alias=AliasChoices("category", "category_group"),
        description="Category filter (e.g. food, tourism)",
    )
    category_group: str | None = Field(
        None,
        validation_alias=AliasChoices("category_group", "category"),
        description="Backward-compatible category filter",
    )
    type: str | None = Field(
        None,
        validation_alias=AliasChoices("type", "place_type"),
        description="Specific place type",
    )
    place_type: str | None = Field(
        None,
        validation_alias=AliasChoices("place_type", "type"),
        description="Backward-compatible place type filter",
    )
    state_code: str | None = Field(
        None,
        description="Optional state code filter (e.g. GJ, MH) for partition pruning",
    )
    location: Coordinate | None = Field(
        None, description="Center coordinate for radial search"
    )
    radius_meters: float = Field(
        default=5000.0, ge=0.0, description="Radial search distance in meters"
    )
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def sync_filter_aliases(self) -> Self:
        if not self.category and self.category_group:
            self.category = self.category_group
        elif not self.category_group and self.category:
            self.category_group = self.category

        if not self.type and self.place_type:
            self.type = self.place_type
        elif not self.place_type and self.type:
            self.place_type = self.type
        return self


class POIResponse(BaseModel):
    """API contract for Point of Interest records (32 attributes with aliases and state partitioning)."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    state_code: str | None = "IN"
    place_id: str | int | None = None
    name: str | None = Field(
        None,
        validation_alias=AliasChoices("name", "place_name"),
        description="Name of the place of interest",
    )
    place_name: str | None = Field(
        None,
        validation_alias=AliasChoices("place_name", "name"),
        description="Backward-compatible alias for name",
    )
    category: str | None = Field(
        None,
        validation_alias=AliasChoices("category", "category_group"),
        description="Category of the POI",
    )
    category_group: str | None = Field(
        None,
        validation_alias=AliasChoices("category_group", "category"),
        description="Backward-compatible alias for category",
    )
    subcategories: str | None = None
    type: str | None = Field(
        None,
        validation_alias=AliasChoices("type", "place_type"),
        description="Specific place type",
    )
    place_type: str | None = Field(
        None,
        validation_alias=AliasChoices("place_type", "type"),
        description="Backward-compatible alias for type",
    )
    priority: int | None = 0
    min_zoom: int | None = 11
    display_on_map: bool | None = True
    is_custom: bool | None = False
    price_rate: str | None = None
    rating_value: float | Decimal | None = None
    review_count: int | None = 0
    address: str | None = Field(
        None,
        validation_alias=AliasChoices("address", "full_address"),
        description="Full formatted address",
    )
    full_address: str | None = Field(
        None,
        validation_alias=AliasChoices("full_address", "address"),
        description="Backward-compatible alias for address",
    )
    phone: str | None = Field(
        None,
        validation_alias=AliasChoices("phone", "contact_number"),
        description="Contact phone number",
    )
    contact_number: str | None = Field(
        None,
        validation_alias=AliasChoices("contact_number", "phone"),
        description="Backward-compatible alias for phone",
    )
    website: str | None = None
    hours: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    emails: str | None = None
    socials: dict[str, Any] | list[Any] | None = None
    check_in_time: str | None = None
    check_out_time: str | None = None
    transit_info: dict[str, Any] | list[Any] | None = None
    location: Coordinate = Field(
        ...,
        validation_alias=AliasChoices("location", "geom"),
        description="Coordinates of the POI (lat, lng)",
    )
    status: str = "active"
    created_by: str | None = None
    updated_by: str | None = None
    qc_status: str | None = "passed"

    @field_validator("state_code", mode="before")
    @classmethod
    def default_state_code(cls, v: Any) -> str:
        if not v:
            return "IN"
        return str(v)

    @field_validator("transit_info", "socials", mode="before")
    @classmethod
    def parse_json_object_or_list(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, str):
            s = v.strip()
            if not s or s.lower() in ("null", "none", "undefined"):
                return None
            if s in ("[]", "{}"):
                return None
            try:
                parsed = json.loads(s)
                if parsed == [] or parsed == {}:
                    return None
                return parsed
            except Exception:
                return {"raw": s}
        if v == [] or v == {}:
            return None
        return v

    @field_validator("subcategories", "emails", mode="before")
    @classmethod
    def parse_str_list(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, (list, tuple)):
            filtered = [str(x).strip() for x in v if str(x).strip()]
            return ", ".join(filtered) if filtered else None
        if isinstance(v, str):
            s = v.strip()
            if not s or s.lower() in ("[]", "null", "none"):
                return None
            return s
        return str(v)

    @model_validator(mode="after")
    def sync_aliases(self) -> Self:
        if not self.place_name and self.name:
            self.place_name = self.name
        elif not self.name and self.place_name:
            self.name = self.place_name
        elif self.name is None:
            self.name = self.place_name
        elif self.place_name is None:
            self.place_name = self.name

        if not self.category_group and self.category:
            self.category_group = self.category
        elif not self.category and self.category_group:
            self.category = self.category_group
        elif self.category is None:
            self.category = self.category_group
        elif self.category_group is None:
            self.category_group = self.category

        if not self.place_type and self.type:
            self.place_type = self.type
        elif not self.type and self.place_type:
            self.type = self.place_type
        elif self.type is None:
            self.type = self.place_type
        elif self.place_type is None:
            self.place_type = self.type

        if not self.full_address and self.address:
            self.full_address = self.address
        elif not self.address and self.full_address:
            self.address = self.full_address
        elif self.address is None:
            self.address = self.full_address
        elif self.full_address is None:
            self.full_address = self.address

        if not self.contact_number and self.phone:
            self.contact_number = self.phone
        elif not self.phone and self.contact_number:
            self.phone = self.contact_number
        elif self.phone is None:
            self.phone = self.contact_number
        elif self.contact_number is None:
            self.contact_number = self.phone

        return self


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
