import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, utcnow
from app.models.academic import Group
from app.models.enums import SubmissionStatus
from app.models.user import User


class StoredFile(Base, TenantMixin, TimestampMixin):
    """Metadata of a file kept in LocalFileStorage (the bytes live on disk, not in the DB)."""

    __tablename__ = "files"

    storage_key: Mapped[str] = mapped_column(String(64), unique=True)
    original_file_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    file_size: Mapped[int] = mapped_column(BigInteger)
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    submission_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("submissions.id", ondelete="CASCADE"), index=True
    )

    @property
    def is_image(self) -> bool:
        return self.content_type.startswith("image/")


class Assignment(Base, TenantMixin, TimestampMixin):
    __tablename__ = "assignments"
    __table_args__ = (Index("ix_assignments_org_created", "organization_id", "created_at"),)

    group_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    description: Mapped[str] = mapped_column(Text)
    assigned_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    due_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    # use_alter breaks the files -> submissions -> assignments -> files cycle: the FK is added after all tables exist.
    attachment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("files.id", ondelete="SET NULL", use_alter=True)
    )

    group: Mapped[Group] = relationship(lazy="joined")
    attachment: Mapped[StoredFile | None] = relationship(lazy="joined", foreign_keys=[attachment_id])


class Submission(Base, TenantMixin, TimestampMixin):
    __tablename__ = "submissions"
    __table_args__ = (
        # One submission per student per assignment; resubmitting edits it.
        UniqueConstraint("assignment_id", "student_id", name="uq_submissions_assignment_student"),
        Index("ix_submissions_org_created", "organization_id", "created_at"),
    )

    assignment_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("assignments.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    text_content: Mapped[str | None] = mapped_column(Text)
    status: Mapped[SubmissionStatus] = mapped_column(Integer, default=SubmissionStatus.DRAFT)
    score: Mapped[int | None] = mapped_column(Integer)
    teacher_comment: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    assignment: Mapped[Assignment] = relationship(lazy="joined")
    student: Mapped[User] = relationship(lazy="joined")
    files: Mapped[list[StoredFile]] = relationship(
        lazy="selectin", foreign_keys=[StoredFile.submission_id], cascade="all, delete-orphan"
    )
