"""Student submissions: draft -> submit (coins if on time) -> graded or returned for rework."""

import uuid

from fastapi import Response, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.db.base import as_utc, utcnow
from app.models import Submission, User, group_students
from app.models.enums import CoinReason, Role, SubmissionStatus
from app.repositories.academic import AssignmentRepository, FileRepository, SubmissionRepository
from app.schemas.assignment import DirectUrl, GradeRequest, SubmissionDetail, SubmissionOut
from app.services.access import ensure_teaches
from app.services.coin_service import CoinService
from app.services.file_service import FileService, file_out
from app.storage import FileStorage

EDITABLE = (SubmissionStatus.DRAFT, SubmissionStatus.RETURNED)
MAX_FILES_PER_SUBMISSION = 10


def submission_file_url(file_id: uuid.UUID) -> str:
    return f"api/Submission/file/{file_id}"


def submission_out(s: Submission) -> SubmissionOut:
    return SubmissionOut(
        id=s.id,
        assignment_id=s.assignment_id,
        text_content=s.text_content,
        status=s.status,
        files=[file_out(f, submission_file_url(f.id)) for f in s.files],
    )


def submission_detail(s: Submission, coins_awarded: int = 0) -> SubmissionDetail:
    return SubmissionDetail(
        **submission_out(s).model_dump(),
        status_name=SubmissionStatus(s.status).title,
        score=s.score,
        teacher_comment=s.teacher_comment,
        submitted_at=s.submitted_at,
        graded_at=s.graded_at,
        coins_awarded=coins_awarded,
    )


class SubmissionService:
    def __init__(self, session: AsyncSession, user: User, storage: FileStorage, settings: Settings) -> None:
        self.session = session
        self.user = user
        self.settings = settings
        org = user.organization_id
        self.assignments = AssignmentRepository(session, org)
        self.submissions = SubmissionRepository(session, org)
        self.file_rows = FileRepository(session, org)
        self.files = FileService(storage, settings, user)
        self.coins = CoinService(session, org)

    async def save_draft(self, assignment_id: uuid.UUID, text: str | None, uploads: list[UploadFile]) -> SubmissionOut:
        assignment = await self.assignments.get_or_404(assignment_id)
        is_member = await self.session.scalar(
            select(group_students.c.student_id).where(
                group_students.c.group_id == assignment.group_id, group_students.c.student_id == self.user.id
            )
        )
        if is_member is None:
            raise ForbiddenError("You are not a member of this group")

        submission = await self.session.scalar(
            self.submissions.scoped()
            .where(Submission.assignment_id == assignment.id, Submission.student_id == self.user.id)
            .with_for_update(of=Submission)
            .execution_options(populate_existing=True)
        )
        if submission is None:
            submission = self.submissions.add(
                Submission(
                    assignment_id=assignment.id, student_id=self.user.id, status=SubmissionStatus.DRAFT, files=[]
                )
            )
        elif submission.status not in EDITABLE:
            raise ConflictError("The work is already submitted")

        uploads = [u for u in uploads if u.filename or u.size]
        if len(submission.files) + len(uploads) > MAX_FILES_PER_SUBMISSION:
            raise BadRequestError(f"At most {MAX_FILES_PER_SUBMISSION} files per submission")
        if text is not None:
            submission.text_content = text.strip() or None

        async with self.files.cleanup_on_error():
            for upload in uploads:
                submission.files.append(await self.files.store(upload))
            try:
                await self.session.commit()
            except IntegrityError as exc:  # two first drafts in parallel: the unique (assignment, student) wins
                raise ConflictError("Submission is being created, retry") from exc
        return submission_out(submission)

    async def submit(self, submission_id: uuid.UUID) -> SubmissionDetail:
        # The lock makes a double tap on "Submit" (or a retry) see the already submitted state.
        submission = await self.submissions.get_for_update(submission_id)
        if submission.student_id != self.user.id:
            raise NotFoundError("Submission not found")
        if submission.status not in EDITABLE:
            raise ConflictError("The work is already submitted")
        if not submission.text_content and not submission.files:
            raise BadRequestError("Add a text or a file before submitting")

        now = utcnow()
        submission.status = SubmissionStatus.SUBMITTED
        submission.submitted_at = now
        coins = 0
        amount = self.settings.coins_for_on_time_submission
        if now <= as_utc(submission.assignment.due_date):
            # Same transaction as the status change: either both are saved or neither.
            reference = f"submission:{submission.id}:on-time"  # resubmitting after rework does not pay again
            if await self.coins.award(self.user.id, amount, CoinReason.ASSIGNMENT, reference):
                coins = amount
        await self.session.commit()
        return submission_detail(submission, coins)

    async def get(self, submission_id: uuid.UUID) -> SubmissionDetail:
        submission = await self.submissions.get_or_404(submission_id)
        self._ensure_can_view(submission)
        return submission_detail(submission)

    async def grade(self, submission_id: uuid.UUID, data: GradeRequest) -> SubmissionDetail:
        submission = await self.submissions.get_for_update(submission_id)
        ensure_teaches(self.user, submission.assignment.group.teacher_id)
        if submission.status not in (SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED):
            raise ConflictError("Only submitted work can be graded")
        submission.status = SubmissionStatus.GRADED
        submission.score = data.score
        submission.teacher_comment = data.comment
        submission.graded_at = utcnow()
        await self.session.commit()
        return submission_detail(submission)

    async def return_for_rework(self, submission_id: uuid.UUID, comment: str) -> SubmissionDetail:
        submission = await self.submissions.get_for_update(submission_id)
        ensure_teaches(self.user, submission.assignment.group.teacher_id)
        if submission.status != SubmissionStatus.SUBMITTED:
            raise ConflictError("Only submitted work can be returned")
        submission.status = SubmissionStatus.RETURNED
        submission.teacher_comment = comment
        await self.session.commit()
        return submission_detail(submission)

    async def file_response(self, file_id: uuid.UUID) -> Response:
        return await self.files.response(await self._viewable_file(file_id))

    async def file_url(self, file_id: uuid.UUID) -> DirectUrl:
        file = await self._viewable_file(file_id)
        return await self.files.direct_url(file, submission_file_url(file.id))

    async def _viewable_file(self, file_id: uuid.UUID):
        file = await self.file_rows.get_or_404(file_id)
        if file.submission_id is None:
            raise NotFoundError("File not found")
        self._ensure_can_view(await self.submissions.get_or_404(file.submission_id))
        return file

    def _ensure_can_view(self, submission: Submission) -> None:
        if submission.student_id == self.user.id:
            return
        # Other students and teachers of other groups get 404: the id reveals nothing.
        if self.user.role == Role.STUDENT or submission.status == SubmissionStatus.DRAFT:
            raise NotFoundError("Submission not found")
        try:
            ensure_teaches(self.user, submission.assignment.group.teacher_id)
        except ForbiddenError as exc:
            raise NotFoundError("Submission not found") from exc
