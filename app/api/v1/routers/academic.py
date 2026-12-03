"""Groups, rooms and subjects. Lists are filtered by role; creation is for administrators."""

import uuid

from fastapi import APIRouter, status

from app.core.dependencies import AdminUser, CurrentUser, SessionDep
from app.schemas.academic import GroupCreate, GroupFilter, GroupStudentsUpdate, NamedCreate
from app.schemas.common import MessageResponse, Paged, PageRequest, Ref
from app.services.academic_service import AcademicService

router = APIRouter(tags=["groups, rooms, subjects"])

# The client also sends organizationId in request bodies. It is ignored on purpose:
# the tenant always comes from the verified token, never from user input.


@router.post("/Group/get-groups", response_model=Paged[Ref])
async def list_groups(f: GroupFilter, user: CurrentUser, session: SessionDep):
    return await AcademicService(session, user).list_groups(f)


@router.post("/Group", response_model=Ref, status_code=status.HTTP_201_CREATED)
async def create_group(data: GroupCreate, user: AdminUser, session: SessionDep):
    return await AcademicService(session, user).create_group(data)


@router.put("/Group/{group_id}/students", response_model=MessageResponse)
async def set_group_students(group_id: uuid.UUID, data: GroupStudentsUpdate, user: AdminUser, session: SessionDep):
    await AcademicService(session, user).set_group_students(group_id, data.student_ids)
    return MessageResponse(message="Group students updated")


@router.post("/Room/GetAllRooms", response_model=Paged[Ref])
async def list_rooms(page: PageRequest, user: CurrentUser, session: SessionDep):
    return await AcademicService(session, user).list_rooms(page)


@router.post("/Room", response_model=Ref, status_code=status.HTTP_201_CREATED)
async def create_room(data: NamedCreate, user: AdminUser, session: SessionDep):
    return await AcademicService(session, user).create_room(data)


@router.post("/Subject/get-subjects", response_model=Paged[Ref])
async def list_subjects(page: PageRequest, user: CurrentUser, session: SessionDep):
    return await AcademicService(session, user).list_subjects(page)


@router.post("/Subject", response_model=Ref, status_code=status.HTTP_201_CREATED)
async def create_subject(data: NamedCreate, user: AdminUser, session: SessionDep):
    return await AcademicService(session, user).create_subject(data)
