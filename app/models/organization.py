import secrets
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin

# No 0/O/1/I: the code is read aloud and typed by hand.
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_invite_code(length: int = 8) -> str:
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(length))


class Organization(Base, TimestampMixin):
    """A learning center: the tenant boundary of the platform."""

    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(200))
    # Shareable code that students use to join this learning center (can be rotated by an admin).
    invite_code: Mapped[str] = mapped_column(String(16), unique=True, default=generate_invite_code)
    is_active: Mapped[bool] = mapped_column(default=True)


class ActivationKey(Base, TenantMixin, TimestampMixin):
    """One-time key that lets the owner of a learning center register its first administrator.

    Only the SHA-256 hash is stored: a database leak does not reveal usable keys.
    """

    __tablename__ = "activation_keys"

    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # None = no expiry; keys issued by scripts/create_organization.py live 7 days by default.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
