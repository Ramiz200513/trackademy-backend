"""Auth endpoints. Paths and casing match the Trackademy mobile client."""

from fastapi import APIRouter, Request, status

from app.core.dependencies import CacheDep, CurrentUser, SessionDep, SettingsDep
from app.schemas.auth import (
    JoinByInviteRequest,
    LoginRequest,
    LoginResponse,
    RefreshRequest,
    RegisterAdminRequest,
    UserProfile,
)
from app.services.auth_service import AuthService

router = APIRouter(tags=["auth"])


def _client_ip(request: Request) -> str:
    # Behind a proxy uvicorn --proxy-headers puts the real address from X-Forwarded-For here.
    return request.client.host if request.client else "unknown"


def _service(session, settings, cache) -> AuthService:
    return AuthService(session, settings, cache)


@router.post("/Auth/login", response_model=LoginResponse)
async def login(data: LoginRequest, request: Request, session: SessionDep, settings: SettingsDep, cache: CacheDep):
    return await _service(session, settings, cache).login(data, _client_ip(request))


@router.post("/Auth/refresh", response_model=LoginResponse)
async def refresh(data: RefreshRequest, session: SessionDep, settings: SettingsDep, cache: CacheDep):
    return await _service(session, settings, cache).refresh(data.refresh_token)


@router.post("/Auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(data: RefreshRequest, session: SessionDep, settings: SettingsDep, cache: CacheDep) -> None:
    await _service(session, settings, cache).logout(data.refresh_token)


@router.get("/Auth/me", response_model=UserProfile)
async def me(user: CurrentUser) -> UserProfile:
    return UserProfile(
        id=user.id,
        login=user.login,
        full_name=user.full_name,
        role=int(user.role),
        organization_id=user.organization_id,
        organization_name=user.organization.name,
        has_accepted_terms=user.has_accepted_terms,
    )


@router.post("/auth/register-admin", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
async def register_admin(
    data: RegisterAdminRequest, request: Request, session: SessionDep, settings: SettingsDep, cache: CacheDep
):
    """First administrator of a learning center, authorized by a one-time activation key."""
    return await _service(session, settings, cache).register_admin(data, _client_ip(request))


@router.post("/auth/join", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
async def join_by_invite(
    data: JoinByInviteRequest, request: Request, session: SessionDep, settings: SettingsDep, cache: CacheDep
):
    """Student self-registration with the organization's invite code."""
    return await _service(session, settings, cache).join_by_invite(data, _client_ip(request))
