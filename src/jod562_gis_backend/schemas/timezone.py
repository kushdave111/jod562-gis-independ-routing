from pydantic import BaseModel, ConfigDict, Field

__all__ = ["TimezoneResponse"]


class TimezoneResponse(BaseModel):
    """API contract for geographical timezone resolution."""

    model_config = ConfigDict(from_attributes=True)

    time_zone_id: str = Field(
        ..., description="IANA Time Zone Database identifier, e.g. Asia/Kolkata"
    )
    time_zone_name: str = Field(
        ..., description="Descriptive name of the timezone, e.g. India Standard Time"
    )
    raw_offset_seconds: int = Field(
        ..., description="Offset from UTC in seconds, excluding daylight savings"
    )
    dst_offset_seconds: int = Field(
        default=0, description="Daylight savings time offset in seconds"
    )
    status: str = Field(default="OK", description="Status code of the timezone query")
