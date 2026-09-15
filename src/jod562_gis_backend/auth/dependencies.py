from typing import Annotated

from fastapi import Depends, Header

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.auth.api_key import ApiKeyContext, verify_api_key


async def get_current_api_key(
    x_api_key: Annotated[str, Header(..., alias="X-API-Key")],
    redis: RedisDep,
    db: DbSessionDep,
) -> ApiKeyContext:
    return await verify_api_key(redis, x_api_key, db=db)


CurrentApiKey = Annotated[ApiKeyContext, Depends(get_current_api_key)]
