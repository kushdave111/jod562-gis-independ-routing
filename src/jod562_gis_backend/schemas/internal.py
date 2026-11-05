from datetime import datetime

from pydantic import BaseModel, Field


class EnterpriseCreateRequest(BaseModel):
    id: str = Field(..., min_length=1, max_length=64, description="Enterprise ID")
    name: str = Field(..., min_length=1, max_length=255, description="Enterprise Name")
    status: str = Field(
        default="active", max_length=32, description="Enterprise Status"
    )


class EnterpriseUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    status: str | None = Field(default=None, max_length=32)


class EnterpriseResponse(BaseModel):
    id: str
    name: str
    status: str
    created_at: datetime
    updated_at: datetime
    organizations_count: int | None = None
    api_keys_count: int | None = None


class OrganizationCreateRequest(BaseModel):
    id: str = Field(..., min_length=1, max_length=64, description="Organization ID")
    enterprise_id: str = Field(
        ..., min_length=1, max_length=64, description="Parent Enterprise ID"
    )
    name: str = Field(
        ..., min_length=1, max_length=255, description="Organization Name"
    )
    status: str = Field(
        default="active", max_length=32, description="Organization Status"
    )
    provision_schema: bool = Field(
        default=True,
        description="Automatically provision PostgreSQL tenant schema and fleet tables",
    )


class OrganizationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    status: str | None = Field(default=None, max_length=32)


class OrganizationResponse(BaseModel):
    id: str
    enterprise_id: str
    name: str
    status: str
    schema_name: str
    schema_provisioned: bool = False
    created_at: datetime
    updated_at: datetime
    api_keys_count: int | None = None
