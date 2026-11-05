from pydantic import BaseModel

from jod562_gis_backend.auth.api_key import ApiKeyContext


class UserContext(BaseModel):
    user_id: str
    token_type: str = "user"
    email: str | None = None
    role: str = "consumer"
    org_id: str | None = None
    tenant_id: str | None = None
    gis_driver_id: str | None = None
    key_id: str | None = None
    jti: str | None = None
    issued_at: int | None = None
    expires_at: int | None = None
    kid: str | None = None


class AuthPrincipal(BaseModel):
    user: UserContext | None = None
    api_key: ApiKeyContext | None = None

    @property
    def id(self) -> str:
        if self.user:
            return self.user.user_id
        if self.api_key:
            return self.api_key.key_id
        return ""

    @property
    def tenant_id(self) -> str | None:
        if self.user and self.user.tenant_id:
            return self.user.tenant_id
        if self.api_key and self.api_key.tenant_id:
            return self.api_key.tenant_id
        return None

    @property
    def org_id(self) -> str | None:
        if self.user and self.user.org_id:
            return self.user.org_id
        if self.api_key and self.api_key.org_id:
            return self.api_key.org_id
        return None

    @property
    def gis_driver_id(self) -> str | None:
        if self.user and self.user.gis_driver_id:
            return self.user.gis_driver_id
        return None

    @property
    def key_id(self) -> str | None:
        if self.user and self.user.key_id:
            return self.user.key_id
        if self.api_key and self.api_key.key_id:
            return self.api_key.key_id
        return None

    @property
    def caller_type(self) -> str:
        return "user" if self.user else "api_key"

    @property
    def is_platform_key(self) -> bool:
        return self.api_key.is_platform_key if self.api_key else False
