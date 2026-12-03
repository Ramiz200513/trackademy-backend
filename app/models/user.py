import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin
from app.models.enums import Role
from app.models.organization import Organization


class User(Base, TenantMixin, TimestampMixin):
    __tablename__ = "users"
    # A login is unique inside a learning center, different centers may reuse it.
    __table_args__ = (UniqueConstraint("organization_id", "login", name="uq_users_org_login"),)

    login: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(100))
    full_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(32))
    birthday: Mapped[date | None] = mapped_column(Date)
    role: Mapped[Role] = mapped_column(Integer)
    has_accepted_terms: Mapped[bool] = mapped_column(default=False)
    is_deleted: Mapped[bool] = mapped_column(default=False)

    # "raise": loading it must be explicit (contains_eager / selectinload), never a hidden query per row.
    organization: Mapped[Organization] = relationship(lazy="raise")


class RefreshToken(Base, TimestampMixin):
    """Server-side record of an issued refresh token (rotation with reuse detection).

    - Only the hash of the token is stored.
    - Every refresh issues a new token in the same family and marks the old one as used.
    - Presenting an already used token means it was stolen: the whole family is revoked.
    """

    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    family_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
