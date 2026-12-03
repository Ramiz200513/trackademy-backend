import uuid
from datetime import date, time, timedelta

from pydantic import Field, model_validator

from app.schemas.common import CamelModel, LooseDate, PageRequest, Ref

MAX_SCHEDULE_DAYS = 366


class GroupFilter(PageRequest):
    subject_id: uuid.UUID | None = None
    teacher_id: uuid.UUID | None = None
    search: str | None = Field(default=None, max_length=100)


class GroupCreate(CamelModel):
    name: str = Field(min_length=1, max_length=200)
    code: str = Field(default="", max_length=50)
    subject_id: uuid.UUID
    teacher_id: uuid.UUID
    student_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)


class GroupStudentsUpdate(CamelModel):
    student_ids: list[uuid.UUID] = Field(max_length=500)


class NamedCreate(CamelModel):
    name: str = Field(min_length=1, max_length=200)


class ScheduleFilter(PageRequest):
    group_id: uuid.UUID | None = None
    teacher_id: uuid.UUID | None = None
    room_id: uuid.UUID | None = None
    subject_id: uuid.UUID | None = None
    include_deleted: bool = True


class ScheduleCreate(CamelModel):
    name: str | None = Field(default=None, max_length=200)
    group_id: uuid.UUID
    room_id: uuid.UUID | None = None
    days_of_week: list[int] = Field(min_length=1, max_length=7)  # ISO: 1 = Monday ... 7 = Sunday
    start_time: time
    end_time: time
    effective_from: date
    effective_to: date

    @model_validator(mode="after")
    def _check(self) -> "ScheduleCreate":
        if any(d < 1 or d > 7 for d in self.days_of_week):
            raise ValueError("daysOfWeek must contain values from 1 (Monday) to 7 (Sunday)")
        if self.end_time <= self.start_time:
            raise ValueError("endTime must be after startTime")
        if self.effective_to < self.effective_from:
            raise ValueError("effectiveTo must not be before effectiveFrom")
        if self.effective_to - self.effective_from > timedelta(days=MAX_SCHEDULE_DAYS):
            raise ValueError(f"A schedule can span at most {MAX_SCHEDULE_DAYS} days")
        return self


class ScheduleCreated(CamelModel):
    id: uuid.UUID
    name: str
    lessons_created: int


class LessonFilter(PageRequest):
    page_number: int = 0
    page_size: int = 0
    from_date: LooseDate
    to_date: LooseDate
    schedule_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    teacher_id: uuid.UUID | None = None
    room_id: uuid.UUID | None = None
    subject_id: uuid.UUID | None = None
    group_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)


class SubjectInfo(CamelModel):
    subject_id: uuid.UUID
    subject_name: str


class StudentInLesson(CamelModel):
    id: uuid.UUID
    full_name: str
    has_photo: bool = False
    attendance_status: int | None = None
    grade: int | None = None
    comment: str | None = None
    is_frozen: bool = False
    remaining_lessons: int = 0


class LessonOut(CamelModel):
    id: uuid.UUID
    date: date
    start_time: time
    end_time: time
    lesson_status: str
    subject: SubjectInfo
    teacher: Ref
    room: Ref | None
    group: Ref
    cancel_reason: str | None
    note: str | None
    is_make_up: bool
    students: list[StudentInLesson]


class CancelLessonRequest(CamelModel):
    reason: str = Field(min_length=1, max_length=500)
