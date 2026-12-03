import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, utcnow
from app.models.academic import Group
from app.models.assignment import StoredFile
from app.models.user import User


class Material(Base, TenantMixin, TimestampMixin):
    """Learning material: a file shared with one group or with the whole organization."""

    __tablename__ = "materials"
    __table_args__ = (Index("ix_materials_org_created", "organization_id", "created_at"),)

    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("files.id", ondelete="CASCADE"))
    # None = visible to the whole organization
    group_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    is_private: Mapped[bool] = mapped_column(default=False)
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    file: Mapped[StoredFile] = relationship(lazy="joined")
    group: Mapped[Group | None] = relationship(lazy="joined")
    uploaded_by: Mapped[User | None] = relationship(lazy="joined")
