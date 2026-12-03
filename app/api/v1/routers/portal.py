"""Materials, dashboards, reward market and profile endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile, status

from app.core.dependencies import (
    AdminUser,
    CacheDep,
    CurrentUser,
    SessionDep,
    SettingsDep,
    StorageDep,
    StudentUser,
    TeacherUser,
)
from app.schemas.common import MessageResponse, Paged, PageRequest
from app.schemas.portal import (
    CoinBalance,
    MarketItemCreate,
    MarketItemOut,
    MaterialOut,
    PurchaseOut,
    PurchaseRequest,
    StudentDashboard,
    TeacherDashboard,
    UpdatePasswordRequest,
)
from app.services.auth_service import AuthService
from app.services.dashboard_service import DashboardService
from app.services.market_service import MarketService
from app.services.material_service import MaterialService

router = APIRouter()

# --- materials ---------------------------------------------------------------------------------------------


@router.get("/Material", response_model=Paged[MaterialOut], tags=["materials"])
async def list_materials(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
    page_number: Annotated[int, Query(alias="PageNumber")] = 1,
    page_size: Annotated[int, Query(alias="PageSize")] = 10,
    group_id: Annotated[uuid.UUID | None, Query(alias="GroupId")] = None,
    search_title: Annotated[str | None, Query(alias="SearchTitle", max_length=100)] = None,
):
    """Query parameters are PascalCase, as the mobile client sends them (OrganizationId is ignored)."""
    page = PageRequest(page_number=page_number, page_size=page_size)
    return await MaterialService(session, user, storage, settings).list(page, group_id, search_title)


@router.post("/Material", response_model=MaterialOut, status_code=status.HTTP_201_CREATED, tags=["materials"])
async def upload_material(
    user: TeacherUser,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
    title: Annotated[str, Form(min_length=1, max_length=300)],
    file: Annotated[UploadFile, File()],
    description: Annotated[str | None, Form(max_length=5000)] = None,
    group_id: Annotated[uuid.UUID | None, Form(alias="groupId")] = None,
    is_private: Annotated[bool, Form(alias="isPrivate")] = False,
):
    service = MaterialService(session, user, storage, settings)
    return await service.create(title, description, group_id, is_private, file)


@router.get("/Material/{material_id}/download", tags=["materials"])
async def download_material(
    material_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
):
    return await MaterialService(session, user, storage, settings).file_response(material_id, inline=False)


@router.get("/Material/{material_id}/preview", tags=["materials"])
async def preview_material(
    material_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
):
    return await MaterialService(session, user, storage, settings).file_response(material_id, inline=True)


@router.delete("/Material/{material_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["materials"])
async def delete_material(
    material_id: uuid.UUID, user: TeacherUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
) -> None:
    await MaterialService(session, user, storage, settings).delete(material_id)


# --- dashboards --------------------------------------------------------------------------------------------


@router.get("/Dashboard/teacher", response_model=TeacherDashboard, tags=["dashboard"])
async def teacher_dashboard(user: TeacherUser, session: SessionDep, storage: StorageDep, settings: SettingsDep):
    return await DashboardService(session, user, storage, settings).teacher()


@router.get("/Dashboard/student", response_model=StudentDashboard, tags=["dashboard"])
async def student_dashboard(user: StudentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep):
    return await DashboardService(session, user, storage, settings).student()


# --- market and coins --------------------------------------------------------------------------------------


@router.get("/MarketItem/organization/{organization_id}", response_model=list[MarketItemOut], tags=["market"])
async def list_market_items(organization_id: uuid.UUID, user: CurrentUser, session: SessionDep):
    service = MarketService(session, user)
    service.check_organization(organization_id)
    return await service.list_items()


@router.post("/MarketItem", response_model=MarketItemOut, status_code=status.HTTP_201_CREATED, tags=["market"])
async def create_market_item(data: MarketItemCreate, user: AdminUser, session: SessionDep):
    return await MarketService(session, user).create_item(data)


@router.get("/Coin/{student_id}/organization/{organization_id}", response_model=CoinBalance, tags=["market"])
async def coin_balance(student_id: uuid.UUID, organization_id: uuid.UUID, user: CurrentUser, session: SessionDep):
    service = MarketService(session, user)
    service.check_organization(organization_id)
    return await service.balance(student_id)


@router.post(
    "/Purchase/organization/{organization_id}",
    response_model=PurchaseOut,
    status_code=status.HTTP_201_CREATED,
    tags=["market"],
)
async def purchase(organization_id: uuid.UUID, data: PurchaseRequest, user: CurrentUser, session: SessionDep):
    service = MarketService(session, user)
    service.check_organization(organization_id)
    return await service.purchase(data)


@router.get(
    "/Purchase/student/{student_id}/organization/{organization_id}",
    response_model=list[PurchaseOut],
    tags=["market"],
)
async def purchase_history(student_id: uuid.UUID, organization_id: uuid.UUID, user: CurrentUser, session: SessionDep):
    service = MarketService(session, user)
    service.check_organization(organization_id)
    return await service.history(student_id)


@router.post("/Purchase/{purchase_id}/complete", response_model=PurchaseOut, tags=["market"])
async def complete_purchase(purchase_id: uuid.UUID, user: AdminUser, session: SessionDep):
    return await MarketService(session, user).complete(purchase_id)


@router.post("/Purchase/{purchase_id}/cancel", response_model=PurchaseOut, tags=["market"])
async def cancel_purchase(purchase_id: uuid.UUID, user: AdminUser, session: SessionDep):
    return await MarketService(session, user).cancel(purchase_id)


# --- profile -----------------------------------------------------------------------------------------------


@router.put("/User/update-password", response_model=MessageResponse, tags=["profile"])
async def update_password(
    data: UpdatePasswordRequest, user: CurrentUser, session: SessionDep, settings: SettingsDep, cache: CacheDep
):
    await AuthService(session, settings, cache).change_password(user, data.current_password, data.new_password)
    return MessageResponse(message="Password updated")
