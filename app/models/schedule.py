import uuid
from datetime import date, time

from sqlalchemy import Date, ForeignKey, Index, String, Time, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin
from app.models.academic import Group, Room, Subject
from app.models.enums import LessonStatus
from app.models.user import User


class Schedule(Base, TenantMixin, TimestampMixin):
    """A recurring timetable rule. Concrete Lesson rows are generated from it."""

    __tablename__ = "schedules"

    name: Mapped[str] = mapped_column(String(200))
    group_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("groups.id", ondelete="CASCADE"))
    room_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("rooms.id", ondelete="SET NULL"))
    # ISO weekdays, comma separated: "1,3,5" = Monday, Wednesday, Friday
    days_of_week: Mapped[str] = mapped_column(String(20))
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date] = mapped_column(Date)
    is_deleted: Mapped[bool] = mapped_column(default=False)

    group: Mapped[Group] = relationship(lazy="joined")


class Lesson(Base, TenantMixin, TimestampMixin):
    __tablename__ = "lessons"
    __table_args__ = (Index("ix_lessons_org_date", "organization_id", "date"),)

    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("schedules.id", ondelete="SET NULL"), index=True
    )
    group_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("subjects.id", ondelete="RESTRICT"))
    teacher_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    room_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("rooms.id", ondelete="SET NULL"))
    date: Mapped[date] = mapped_column(Date)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    status: Mapped[str] = mapped_column(String(20), default=LessonStatus.PLANNED)
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    note: Mapped[str | None] = mapped_column(String(1000))
    is_make_up: Mapped[bool] = mapped_column(default=False)

    group: Mapped[Group] = relationship(lazy="joined")
    subject: Mapped[Subject] = relationship(lazy="joined")
    teacher: Mapped[User] = relationship(lazy="joined")
    room: Mapped[Room | None] = relationship(lazy="joined")
