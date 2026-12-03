"""FastAPI dependencies: settings, DB session, the authenticated tenant user and role guards.

Every protected endpoint depends on `get_current_tenant_user`. The organization_id it returns comes
from the verified token and is re-checked against the database, so a client cannot switch tenants
by putting another organizationId into the request body.
"""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from app.core.cache import Cache
from app.core.config import Settings
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import decode_access_token
from app.db.session import get_session
from app.models import Organization, User
from app.models.enums import Role
from app.storage import FileStorage


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_cache(request: Request) -> Cache:
    return request.app.state.cache


def get_storage(request: Request) -> FileStorage:
    return request.app.state.storage


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
CacheDep = Annotated[Cache, Depends(get_cache)]
StorageDep = Annotated[FileStorage, Depends(get_storage)]

_bearer = HTTPBearer(auto_error=False)


async def get_current_tenant_user(
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise UnauthorizedError("Not authenticated")
    claims = decode_access_token(credentials.credentials, settings)

    user = await session.scalar(
        select(User)
        .join(User.organization)
        .options(contains_eager(User.organization))
        .where(
            User.id == claims.user_id,
            User.organization_id == claims.organization_id,
            User.is_deleted.is_(False),
            Organization.is_active.is_(True),
        )
    )
    if user is None:
        # Deleted user, deactivated center or a token for another tenant: all look the same to the caller.
        raise UnauthorizedError("User is not active")
    return user


CurrentUser = Annotated[User, Depends(get_current_tenant_user)]


def require_roles(*roles: Role) -> Callable[[User], Coroutine[Any, Any, User]]:
    allowed = frozenset(roles)

    async def guard(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise ForbiddenError("Not enough permissions")
        return user

    return guard


StudentUser = Annotated[User, Depends(require_roles(Role.STUDENT))]
TeacherUser = Annotated[User, Depends(require_roles(Role.TEACHER, Role.ADMINISTRATOR))]
AdminUser = Annotated[User, Depends(require_roles(Role.ADMINISTRATOR))]
