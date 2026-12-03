import uuid
from datetime import date, time

from pydantic import Field, model_validator

from app.models.enums import AttendanceStatus
from app.schemas.common import CamelModel, LooseDate, PageRequest


class AttendanceMark(CamelModel):
    student_id: uuid.UUID
    status: AttendanceStatus
    grade: int | None = Field(default=None, ge=0, le=100)
    comment: str | None = Field(default=None, max_length=1000)


class MarkBulkRequest(CamelModel):
    lesson_id: uuid.UUID
    attendances: list[AttendanceMark] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _unique_students(self) -> "MarkBulkRequest":
        ids = [m.student_id for m in self.attendances]
        if len(ids) != len(set(ids)):
            raise ValueError("A student can appear only once per request")
        return self


class MarkBulkResult(CamelModel):
    message: str
    marked: int


class AttendanceFilter(PageRequest):
    group_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    status: AttendanceStatus | None = None
    date_from: LooseDate | None = None
    date_to: LooseDate | None = None


class AttendanceRecord(CamelModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    student_login: str
    group_id: uuid.UUID
    lesson_id: uuid.UUID
    date: date
    status: int
    status_name: str
    is_paid: bool
    grade: int | None
    comment: str | None
    subject_name: str
    group_name: str
    teacher_name: str
    start_time: time
    end_time: time


class GroupStats(CamelModel):
    group_id: uuid.UUID
    group_name: str
    group_code: str
    subject_name: str
    total_students: int
    total_lessons: int
    attended_count: int
    missed_count: int
    attendance_rate: float
    previous_period_rate: float
    trend: float


class StudentStats(CamelModel):
    student_id: uuid.UUID
    student_name: str
    student_login: str
    total_lessons: int
    attended_lessons: int
    late_lessons: int
    missed_lessons: int
    attendance_rate: float


class GroupDetails(CamelModel):
    groupn_id: uuid.UUID  # sic: the mobile client reads "groupnId"
    group_id: uuid.UUID
    group_name: str
    subject_name: str
    students: list[StudentStats]
