import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile

from app.core.dependencies import CurrentUser, SessionDep, SettingsDep, StorageDep, StudentUser, TeacherUser
from app.schemas.assignment import DirectUrl, GradeRequest, ReturnRequest, SubmissionDetail, SubmissionOut
from app.services.submission_service import SubmissionService

router = APIRouter(prefix="/Submission", tags=["submissions"])


@router.post("/assignment/{assignment_id}", response_model=SubmissionOut)
async def save_draft(
    assignment_id: uuid.UUID,
    user: StudentUser,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
    text_content: Annotated[str | None, Form(alias="textContent", max_length=10000)] = None,
    files: Annotated[list[UploadFile] | None, File()] = None,
):
    """Creates or updates the student's draft (multipart: textContent + files)."""
    service = SubmissionService(session, user, storage, settings)
    return await service.save_draft(assignment_id, text_content, files or [])


@router.post("/{submission_id}/submit", response_model=SubmissionDetail)
async def submit(
    submission_id: uuid.UUID, user: StudentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
):
    return await SubmissionService(session, user, storage, settings).submit(submission_id)


@router.get("/file/{file_id}")
async def download_file(
    file_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
):
    return await SubmissionService(session, user, storage, settings).file_response(file_id)


@router.get("/file/{file_id}/url", response_model=DirectUrl)
async def file_url(
    file_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
):
    """Presigned S3/MinIO link (no Bearer header needed), or the API path for local storage."""
    return await SubmissionService(session, user, storage, settings).file_url(file_id)


@router.get("/{submission_id}", response_model=SubmissionDetail)
async def get_submission(
    submission_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep, settings: SettingsDep
):
    return await SubmissionService(session, user, storage, settings).get(submission_id)


@router.post("/{submission_id}/grade", response_model=SubmissionDetail)
async def grade(
    submission_id: uuid.UUID,
    data: GradeRequest,
    user: TeacherUser,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
):
    return await SubmissionService(session, user, storage, settings).grade(submission_id, data)


@router.post("/{submission_id}/return", response_model=SubmissionDetail)
async def return_for_rework(
    submission_id: uuid.UUID,
    data: ReturnRequest,
    user: TeacherUser,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
):
    return await SubmissionService(session, user, storage, settings).return_for_rework(submission_id, data.comment)
