import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin
from app.models.enums import MarketItemType, PurchaseStatus


class MarketItem(Base, TenantMixin, TimestampMixin):
    __tablename__ = "market_items"

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    price: Mapped[int] = mapped_column(Integer)
    image_url: Mapped[str | None] = mapped_column(String(500))
    item_type: Mapped[MarketItemType] = mapped_column(Integer, default=MarketItemType.PHYSICAL)
    stock_quantity: Mapped[int] = mapped_column(Integer, default=0)
    max_per_student: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(default=True)


class CoinTransaction(Base, TenantMixin, TimestampMixin):
    """Append-only coin ledger. The balance is the sum of amounts, never a mutable field,
    so it can always be audited and cannot drift."""

    __tablename__ = "coin_transactions"
    __table_args__ = (Index("ix_coin_transactions_org_created", "organization_id", "created_at"),)

    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(30))
    # Makes automatic awards idempotent: e.g. "attendance:<attendance_id>" is credited once.
    reference: Mapped[str | None] = mapped_column(String(100), unique=True)


class Purchase(Base, TenantMixin, TimestampMixin):
    __tablename__ = "purchases"
    __table_args__ = (Index("ix_purchases_org_created", "organization_id", "created_at"),)

    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("market_items.id", ondelete="RESTRICT"))
    price_paid: Mapped[int] = mapped_column(Integer)
    status: Mapped[PurchaseStatus] = mapped_column(Integer, default=PurchaseStatus.PENDING)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    item: Mapped[MarketItem] = relationship(lazy="joined")
