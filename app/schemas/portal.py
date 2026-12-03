"""Materials, dashboards, market and profile schemas."""

import uuid
from datetime import datetime

from pydantic import AliasChoices, Field

from app.models.enums import MarketItemType
from app.schemas.auth import NewPassword
from app.schemas.common import CamelModel

# --- materials -------------------------------------------------------------------------------------------


class MaterialOut(CamelModel):
    id: uuid.UUID
    title: str
    description: str | None
    original_file_name: str
    content_type: str
    file_size: int
    is_private: bool
    group_id: uuid.UUID | None
    group_name: str | None
    uploaded_by_id: uuid.UUID | None
    uploaded_by_name: str | None
    created_at: datetime
    updated_at: datetime


# --- dashboards ------------------------------------------------------------------------------------------


class TodayLesson(CamelModel):
    lesson_id: uuid.UUID
    start_time: str
    end_time: str
    group_name: str
    subject_name: str
    room_name: str
    is_past: bool
    attendance_rate: int | None = None
    present_count: int | None = None
    total_students: int | None = None


class TeacherDashboard(CamelModel):
    total_groups: int
    ungraded_submissions: int
    lessons_today: int
    today_schedule: list[TodayLesson]


class ActiveAssignment(CamelModel):
    assignment_id: uuid.UUID
    description: str
    subject_name: str
    due_date: datetime
    status: str  # Russian label: the client compares it with "К выполнению" / "Просрочено"
    is_overdue: bool


class RecentGrade(CamelModel):
    subject_name: str
    grade: int
    graded_at: datetime


class StudentDashboard(CamelModel):
    average_grade: float
    attendance_rate: float
    active_assignments: int
    active_assignments_list: list[ActiveAssignment]
    recent_grades: list[RecentGrade]


# --- market and coins ------------------------------------------------------------------------------------


class MarketItemOut(CamelModel):
    id: uuid.UUID
    name: str
    description: str | None
    price: int
    image_url: str | None
    is_available: bool
    item_type: int
    item_type_name: str
    stock_quantity: int
    max_per_student: int
    is_active: bool


class MarketItemCreate(CamelModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    price: int = Field(ge=1, le=1_000_000)
    image_url: str | None = Field(default=None, max_length=500)
    item_type: MarketItemType = MarketItemType.PHYSICAL
    stock_quantity: int = Field(ge=0, le=1_000_000)
    max_per_student: int = Field(default=1, ge=1, le=1000)


class CoinBalance(CamelModel):
    student_id: uuid.UUID
    organization_id: uuid.UUID
    balance: int


class PurchaseRequest(CamelModel):
    # The client sends "MarketItemId" in PascalCase; camelCase is accepted too.
    market_item_id: uuid.UUID = Field(validation_alias=AliasChoices("MarketItemId", "marketItemId"))
    student_id: uuid.UUID | None = None
    organization_id: str | None = None  # ignored: the organization comes from the token


class PurchaseOut(CamelModel):
    id: uuid.UUID
    item_name: str
    price_paid: int
    status: int
    status_name: str
    created_at: datetime
    processed_at: datetime | None


# --- profile ---------------------------------------------------------------------------------------------


class UpdatePasswordRequest(CamelModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: NewPassword
