import uuid

from fastapi import APIRouter

from app.core.dependencies import CurrentUser, SessionDep, TeacherUser
from app.schemas.attendance import (
    AttendanceFilter,
    AttendanceRecord,
    GroupDetails,
    GroupStats,
    MarkBulkRequest,
    MarkBulkResult,
)
from app.schemas.common import Paged, PageRequest
from app.services.attendance_service import AttendanceService

router = APIRouter(prefix="/Attendance", tags=["attendance"])


@router.post("/mark-bulk", response_model=MarkBulkResult)
async def mark_bulk(data: MarkBulkRequest, user: TeacherUser, session: SessionDep):
    """Attendance and grades for one lesson. Re-sending updates existing marks (upsert)."""
    return await AttendanceService(session, user).mark_bulk(data)


@router.post("/get-all-attendances", response_model=Paged[AttendanceRecord])
async def list_attendances(f: AttendanceFilter, user: CurrentUser, session: SessionDep):
    return await AttendanceService(session, user).list_records(f)


@router.post("/stats/groups", response_model=Paged[GroupStats])
async def group_stats(page: PageRequest, user: TeacherUser, session: SessionDep):
    return await AttendanceService(session, user).group_stats(page)


@router.get("/stats/groups/{group_id}/details", response_model=GroupDetails)
async def group_details(group_id: uuid.UUID, user: TeacherUser, session: SessionDep):
    return await AttendanceService(session, user).group_details(group_id)
