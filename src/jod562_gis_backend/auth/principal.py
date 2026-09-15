from pydantic import BaseModel

from jod562_gis_backend.auth.api_key import ApiKeyContext


class UserContext(BaseModel):
    user_id: str
    email: str | None = None
    role: str = "consumer"
    org_id: str | None = None
    tenant_id: str | None = None
    jti: str | None = None
    issued_at: int | None = None
    expires_at: int | None = None


class AuthPrincipal(BaseModel):
    user: UserContext | None = None
    api_key: ApiKeyContext | None = None

    @property
    def is_user(self) -> bool:
        return self.user is not None

    @property
    def is_api_key(self) -> bool:
        return self.api_key is not None

    @property
    def id(self) -> str:
        if self.user:
            return self.user.user_id
        if self.api_key:
            return self.api_key.key_id
        return ""

    @property
    def tenant_id(self) -> str | None:
        if self.user:
            return self.user.tenant_id
        if self.api_key:
            return self.api_key.tenant_id
        return None

    @property
    def org_id(self) -> str | None:
        if self.user:
            return self.user.org_id
        if self.api_key:
            return self.api_key.org_id
        return None

    @property
    def caller_type(self) -> str:
        return "user" if self.is_user else "api_key"
