"""Assignments: created by the teacher of a group, visible to the group's students."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime

from fastapi import Response, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload

from app.core.config import Settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.db.base import as_utc, utcnow
from app.models import Assignment, StoredFile, Submission, User, group_students
from app.models.enums import Role, StudentAssignmentStatus, SubmissionStatus
from app.repositories.academic import AssignmentRepository, GroupRepository
from app.schemas.assignment import (
    AssignmentFilter,
    AssignmentItem,
    AssignmentOut,
    AssignmentUpdate,
    MyAssignments,
    StudentSubmission,
)
from app.schemas.common import Paged, Ref
from app.services.access import ensure_teaches, visible_assignments
from app.services.file_service import FileService
from app.services.submission_service import submission_detail
from app.storage import FileStorage


class AssignmentService:
    def __init__(self, session: AsyncSession, user: User, storage: FileStorage, settings: Settings) -> None:
        self.session = session
        self.user = user
        org = user.organization_id
        self.assignments = AssignmentRepository(session, org)
        self.groups = GroupRepository(session, org)
        self.files = FileService(storage, settings, user)

    async def create(
        self, group_id: uuid.UUID, description: str, due_date: datetime, upload: UploadFile | None
    ) -> uuid.UUID:
        description = description.strip()
        if not description:
            raise BadRequestError("Description is required")
        group = await self.groups.get_or_404(group_id)
        ensure_teaches(self.user, group.teacher_id)

        async with self.files.cleanup_on_error():
            attachment = await self.files.store(upload) if upload is not None and upload.filename else None
            assignment = self.assignments.add(
                Assignment(
                    group_id=group.id,
                    description=description,
                    due_date=due_date,
                    created_by_id=self.user.id,
                    attachment=attachment,
                )
            )
            await self.session.commit()
        return assignment.id

    async def list(self, f: AssignmentFilter) -> Paged[AssignmentOut]:
        stmt = visible_assignments(self.assignments.scoped(), self.user)
        if f.group_id:
            stmt = stmt.where(Assignment.group_id == f.group_id)
        stmt = stmt.order_by(Assignment.created_at.desc(), Assignment.id)
        items, total, number, size = await self.assignments.paginate(stmt, f)
        return Paged[AssignmentOut].build(await self._to_out(items), total, number, size)

    async def get(self, assignment_id: uuid.UUID) -> AssignmentOut:
        return (await self._to_out([await self._visible_or_404(assignment_id)]))[0]

    async def update(self, assignment_id: uuid.UUID, data: AssignmentUpdate) -> AssignmentOut:
        assignment = await self.assignments.get_or_404(assignment_id)
        ensure_teaches(self.user, assignment.group.teacher_id)
        assignment.description = data.description.strip()
        assignment.due_date = data.due_date
        await self.session.commit()
        return await self.get(assignment_id)

    async def delete(self, assignment_id: uuid.UUID) -> None:
        assignment = await self.assignments.get_or_404(assignment_id)
        ensure_teaches(self.user, assignment.group.teacher_id)

        keys = list(
            await self.session.scalars(
                select(StoredFile.storage_key)
                .join(Submission, StoredFile.submission_id == Submission.id)
                .where(Submission.assignment_id == assignment.id)
            )
        )
        attachment = assignment.attachment
        # Submissions and their file rows are removed by ON DELETE CASCADE in the database.
        await self.session.delete(assignment)
        await self.session.flush()
        if attachment is not None:
            keys.append(attachment.storage_key)
            await self.session.delete(attachment)
        await self.session.commit()
        # Bytes are removed only after the commit succeeded: a rolled back delete never loses files.
        await self.files.delete_keys(keys)

    async def attachment_response(self, assignment_id: uuid.UUID) -> Response:
        assignment = await self._visible_or_404(assignment_id)
        if assignment.attachment is None:
            raise NotFoundError("Assignment has no attachment")
        return await self.files.response(assignment.attachment)

    async def my_assignments(self) -> MyAssignments:
        assignments = list(
            await self.session.scalars(
                visible_assignments(self.assignments.scoped(), self.user).order_by(Assignment.due_date, Assignment.id)
            )
        )
        submissions = {
            s.assignment_id: s
            for s in await self.session.scalars(
                select(Submission)
                .where(Submission.student_id == self.user.id, Submission.assignment_id.in_([a.id for a in assignments]))
                .options(raiseload("*"))
            )
        }
        result = MyAssignments()
        now = utcnow()
        for a in assignments:
            s = submissions.get(a.id)
            if s is not None and s.status == SubmissionStatus.GRADED:
                status, bucket = StudentAssignmentStatus.GRADED, result.graded
            elif s is not None and s.status == SubmissionStatus.SUBMITTED:
                status, bucket = StudentAssignmentStatus.SUBMITTED, result.submitted
            elif as_utc(a.due_date) < now:
                status, bucket = StudentAssignmentStatus.OVERDUE, result.overdue
            else:
                status, bucket = StudentAssignmentStatus.PENDING, result.pending
            bucket.append(
                AssignmentItem(
                    assignment_id=a.id,
                    description=a.description,
                    assigned_date=a.assigned_date,
                    due_date=a.due_date,
                    submission_id=s.id if s else None,
                    status=status,
                    score=s.score if s else None,
                    group=Ref(id=a.group.id, name=a.group.name),
                    subject=Ref(id=a.group.subject.id, name=a.group.subject.name),
                )
            )
        return result

    async def _visible_or_404(self, assignment_id: uuid.UUID) -> Assignment:
        assignment = await self.session.scalar(
            visible_assignments(self.assignments.scoped(), self.user).where(Assignment.id == assignment_id)
        )
        if assignment is None:
            raise NotFoundError("Assignment not found")
        return assignment

    async def _to_out(self, assignments: list[Assignment]) -> list[AssignmentOut]:
        """Assignments + rosters + submissions (+ their files) in a constant number of queries."""
        if not assignments:
            return []
        is_student = self.user.role == Role.STUDENT
        group_ids = {a.group_id for a in assignments}

        rosters: dict[uuid.UUID, list[tuple[uuid.UUID, str, str]]] = defaultdict(list)
        if is_student:
            for group_id in group_ids:
                rosters[group_id] = [(self.user.id, self.user.full_name, self.user.login)]
        else:
            rows = await self.session.execute(
                select(group_students.c.group_id, User.id, User.full_name, User.login)
                .join(User, User.id == group_students.c.student_id)
                .where(group_students.c.group_id.in_(group_ids), User.is_deleted.is_(False))
                .order_by(User.full_name)
            )
            for group_id, *student in rows:
                rosters[group_id].append(tuple(student))

        stmt = (
            select(Submission)
            .where(Submission.assignment_id.in_([a.id for a in assignments]))
            # files are batched by their selectin loader; the rest is already known here
            .options(raiseload(Submission.assignment), raiseload(Submission.student))
        )
        stmt = (
            stmt.where(Submission.student_id == self.user.id)
            if is_student
            else stmt.where(
                Submission.status != SubmissionStatus.DRAFT  # teachers do not see unfinished drafts
            )
        )
        submissions = {(s.assignment_id, s.student_id): s for s in await self.session.scalars(stmt)}

        result = []
        for a in assignments:
            student_submissions = []
            for student_id, full_name, login in rosters[a.group_id]:
                s = submissions.get((a.id, student_id))
                student_submissions.append(
                    StudentSubmission(
                        student_id=student_id,
                        student_name=full_name,
                        student_login=login,
                        submission=submission_detail(s) if s else None,
                    )
                )
            result.append(
                AssignmentOut(
                    id=a.id,
                    description=a.description,
                    group_id=a.group_id,
                    assigned_date=a.assigned_date,
                    due_date=a.due_date,
                    has_attachment=a.attachment is not None,
                    attachment_name=a.attachment.original_file_name if a.attachment else None,
                    attachment_size=a.attachment.file_size if a.attachment else None,
                    group=Ref(id=a.group.id, name=a.group.name),
                    subject_name=a.group.subject.name,
                    student_submissions=student_submissions,
                )
            )
        return result
