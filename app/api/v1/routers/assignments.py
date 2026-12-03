import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile, status
from fastapi.responses import PlainTextResponse
from pydantic import TypeAdapter, ValidationError

from app.core.dependencies import CurrentUser, SessionDep, SettingsDep, StorageDep, StudentUser, TeacherUser
from app.core.exceptions import BadRequestError
from app.schemas.assignment import AssignmentFilter, AssignmentOut, AssignmentUpdate, MyAssignments
from app.schemas.common import DueDate, Paged
from app.services.assignment_service import AssignmentService

router = APIRouter(prefix="/Assignment", tags=["assignments"])
_due_date = TypeAdapter(DueDate)


@router.post("/create-with-file", response_class=PlainTextResponse, status_code=status.HTTP_201_CREATED)
async def create_assignment(
    user: TeacherUser,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
    group_id: Annotated[uuid.UUID, Form(alias="groupId")],
    description: Annotated[str, Form(max_length=5000)],
    due_date: Annotated[str, Form(alias="dueDate")],
    file: Annotated[UploadFile | None, File()] = None,
) -> PlainTextResponse:
    """Multipart form. Returns the new id as plain text (the mobile client reads the body as a String)."""
    try:
        due = _due_date.validate_python(due_date)
    except ValidationError as exc:
        raise BadRequestError("dueDate must be an ISO date or date-time") from exc
    new_id = await AssignmentService(session, user, storage, settings).create(group_id, description, due, file)
    return PlainTextResponse(str(new_id), status_code=status.HTTP_201_CREATED)


@router.post("/get-assignments", response_model=Paged[AssignmentOut])
async def list_assignments(
    f: AssignmentFilter, user: CurrentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
):
    return await AssignmentService(session, user, storage, settings).list(f)


@router.post("/my-assignments", response_model=MyAssignments)
async def my_assignments(user: StudentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep):
    return await AssignmentService(session, user, storage, settings).my_assignments()


@router.get("/{assignment_id}", response_model=AssignmentOut)
async def get_assignment(
    assignment_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
):
    return await AssignmentService(session, user, storage, settings).get(assignment_id)


@router.put("/{assignment_id}", response_model=AssignmentOut)
async def update_assignment(
    assignment_id: uuid.UUID,
    data: AssignmentUpdate,
    user: TeacherUser,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
):
    return await AssignmentService(session, user, storage, settings).update(assignment_id, data)


@router.delete("/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(
    assignment_id: uuid.UUID, user: TeacherUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
) -> None:
    await AssignmentService(session, user, storage, settings).delete(assignment_id)


@router.get("/{assignment_id}/download")
async def download_attachment(
    assignment_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
):
    return await AssignmentService(session, user, storage, settings).attachment_response(assignment_id)
