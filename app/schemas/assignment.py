import uuid
from datetime import datetime

from pydantic import Field

from app.schemas.common import CamelModel, DueDate, PageRequest, Ref


class FileOut(CamelModel):
    id: uuid.UUID
    original_file_name: str
    content_type: str
    file_size: int
    uploaded_at: datetime
    is_image: bool
    download_url: str  # relative API path; the client prefixes the base URL


class SubmissionOut(CamelModel):
    id: uuid.UUID
    assignment_id: uuid.UUID
    text_content: str | None
    status: int
    files: list[FileOut]


class SubmissionDetail(SubmissionOut):
    status_name: str
    score: int | None
    teacher_comment: str | None
    submitted_at: datetime | None
    graded_at: datetime | None
    coins_awarded: int = 0


class StudentSubmission(CamelModel):
    student_id: uuid.UUID
    student_name: str
    student_login: str
    submission: SubmissionDetail | None


class AssignmentOut(CamelModel):
    id: uuid.UUID
    description: str
    group_id: uuid.UUID
    assigned_date: datetime
    due_date: datetime
    has_attachment: bool
    attachment_name: str | None
    attachment_size: int | None
    group: Ref
    subject_name: str
    student_submissions: list[StudentSubmission]


class AssignmentFilter(PageRequest):
    group_id: uuid.UUID | None = None


class AssignmentUpdate(CamelModel):
    description: str = Field(min_length=1, max_length=5000)
    due_date: DueDate


class AssignmentItem(CamelModel):
    assignment_id: uuid.UUID
    description: str
    assigned_date: datetime
    due_date: datetime
    submission_id: uuid.UUID | None
    status: int  # StudentAssignmentStatus
    score: int | None
    group: Ref
    subject: Ref


class MyAssignments(CamelModel):
    pending: list[AssignmentItem] = []
    submitted: list[AssignmentItem] = []
    graded: list[AssignmentItem] = []
    overdue: list[AssignmentItem] = []


class GradeRequest(CamelModel):
    score: int = Field(ge=0, le=100)
    comment: str | None = Field(default=None, max_length=2000)


class ReturnRequest(CamelModel):
    comment: str = Field(min_length=1, max_length=2000)


class DirectUrl(CamelModel):
    url: str
    expires_in: int | None  # seconds; None for an API path that needs the Bearer token
