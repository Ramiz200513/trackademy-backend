import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, utcnow
from app.models.enums import AttendanceStatus
from app.models.schedule import Lesson
from app.models.user import User


class Attendance(Base, TenantMixin, TimestampMixin):
    __tablename__ = "attendances"
    __table_args__ = (
        # One mark per student per lesson: re-marking updates the row (upsert).
        UniqueConstraint("lesson_id", "student_id", name="uq_attendances_lesson_student"),
        Index("ix_attendances_org_created", "organization_id", "created_at"),
    )

    lesson_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[AttendanceStatus] = mapped_column(Integer)
    grade: Mapped[int | None] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(String(1000))
    is_paid: Mapped[bool] = mapped_column(default=False)
    marked_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    lesson: Mapped[Lesson] = relationship(lazy="joined")
    student: Mapped[User] = relationship(lazy="joined", foreign_keys=[student_id])
