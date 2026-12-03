import uuid

from fastapi import APIRouter, status

from app.core.dependencies import AdminUser, CurrentUser, SessionDep, TeacherUser
from app.schemas.academic import (
    CancelLessonRequest,
    LessonFilter,
    LessonOut,
    ScheduleCreate,
    ScheduleCreated,
    ScheduleFilter,
)
from app.schemas.common import Paged, Ref
from app.services.schedule_service import ScheduleService

router = APIRouter(tags=["schedule"])


@router.post("/Schedule/get-all-schedules", response_model=Paged[Ref])
async def list_schedules(f: ScheduleFilter, user: CurrentUser, session: SessionDep):
    return await ScheduleService(session, user).list_schedules(f)


@router.post("/Schedule", response_model=ScheduleCreated, status_code=status.HTTP_201_CREATED)
async def create_schedule(data: ScheduleCreate, user: AdminUser, session: SessionDep):
    """Creates a recurring rule and generates its lessons for the whole effective period."""
    return await ScheduleService(session, user).create_schedule(data)


@router.post("/Lesson/by-schedule", response_model=Paged[LessonOut])
async def list_lessons(f: LessonFilter, user: CurrentUser, session: SessionDep):
    return await ScheduleService(session, user).list_lessons(f)


@router.get("/Lesson/GetLessonById/{lesson_id}", response_model=LessonOut)
async def get_lesson(lesson_id: uuid.UUID, user: CurrentUser, session: SessionDep):
    return await ScheduleService(session, user).get_lesson(lesson_id)


@router.post("/Lesson/{lesson_id}/cancel", response_model=LessonOut)
async def cancel_lesson(lesson_id: uuid.UUID, data: CancelLessonRequest, user: TeacherUser, session: SessionDep):
    return await ScheduleService(session, user).cancel_lesson(lesson_id, data.reason)
