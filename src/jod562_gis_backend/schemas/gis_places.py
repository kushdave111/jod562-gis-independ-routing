from pydantic import BaseModel, Field

from jod562_gis_backend.schemas.common import Coordinate


class POIResponse(BaseModel):
    id: int
    place_id: int | None = None
    place_name: str
    place_type: str | None = None
    category_group: str | None = None
    full_address: str | None = None
    contact_number: str | None = None
    website: str | None = None
    location: Coordinate
    status: str = "active"


class MultilingualNameResponse(BaseModel):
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
    location: Coordinate


class PincodeLookupResponse(BaseModel):
    id: int
    pincode: str = Field(..., pattern=r"^[1-9][0-9]{5}$")
    office_name: str | None = None
    division: str | None = None
    region: str | None = None
    circle: str | None = None
    state_code: str | None = None


class ReverseGeocodeResponse(BaseModel):
    location: Coordinate
    pincode: str | None = None
    sub_district: str | None = None
    district: str | None = None
    state: str | None = None
    country: str = "India"
    formatted_address: str
