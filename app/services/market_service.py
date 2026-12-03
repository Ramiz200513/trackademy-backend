"""Reward market: items, coin balance and purchases.

Lock order is always: student row -> market item row -> purchase row. Every code path takes locks in
the same order, so two transactions can wait for each other but never deadlock.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.db.base import utcnow
from app.models import MarketItem, Purchase, User
from app.models.enums import CoinReason, MarketItemType, PurchaseStatus, Role
from app.repositories.academic import MarketItemRepository, PurchaseRepository, UserRepository
from app.schemas.portal import CoinBalance, MarketItemCreate, MarketItemOut, PurchaseOut, PurchaseRequest
from app.services.coin_service import CoinService

ITEM_TYPE_NAMES = {
    MarketItemType.PHYSICAL: "Физический товар",
    MarketItemType.DIGITAL: "Цифровой товар",
    MarketItemType.PRIVILEGE: "Привилегия",
}


def item_out(item: MarketItem) -> MarketItemOut:
    return MarketItemOut(
        id=item.id,
        name=item.name,
        description=item.description,
        price=item.price,
        image_url=item.image_url,
        is_available=item.is_active and item.stock_quantity > 0,
        item_type=item.item_type,
        item_type_name=ITEM_TYPE_NAMES[MarketItemType(item.item_type)],
        stock_quantity=item.stock_quantity,
        max_per_student=item.max_per_student,
        is_active=item.is_active,
    )


def purchase_out(p: Purchase) -> PurchaseOut:
    return PurchaseOut(
        id=p.id,
        item_name=p.item.name,
        price_paid=p.price_paid,
        status=p.status,
        status_name=PurchaseStatus(p.status).title,
        created_at=p.created_at,
        processed_at=p.processed_at,
    )


class MarketService:
    def __init__(self, session: AsyncSession, user: User) -> None:
        self.session = session
        self.user = user
        org = user.organization_id
        self.items = MarketItemRepository(session, org)
        self.purchases = PurchaseRepository(session, org)
        self.users = UserRepository(session, org)
        self.coins = CoinService(session, org)

    def check_organization(self, organization_id: uuid.UUID) -> None:
        # The client puts the organization into the URL; it must be the one from the token.
        if organization_id != self.user.organization_id:
            raise NotFoundError("Organization not found")

    async def list_items(self) -> list[MarketItemOut]:
        stmt = self.items.scoped().order_by(MarketItem.price, MarketItem.name)
        if self.user.role != Role.ADMINISTRATOR:
            stmt = stmt.where(MarketItem.is_active.is_(True))
        return [item_out(i) for i in await self.session.scalars(stmt)]

    async def create_item(self, data: MarketItemCreate) -> MarketItemOut:
        item = self.items.add(MarketItem(**data.model_dump()))
        await self.session.commit()
        return item_out(item)

    async def balance(self, student_id: uuid.UUID) -> CoinBalance:
        await self._ensure_can_view_student(student_id)
        return CoinBalance(
            student_id=student_id,
            organization_id=self.user.organization_id,
            balance=await self.coins.balance(student_id),
        )

    async def history(self, student_id: uuid.UUID) -> list[PurchaseOut]:
        await self._ensure_can_view_student(student_id)
        rows = await self.session.scalars(
            self.purchases.scoped().where(Purchase.student_id == student_id).order_by(Purchase.created_at.desc())
        )
        return [purchase_out(p) for p in rows]

    async def purchase(self, data: PurchaseRequest) -> PurchaseOut:
        student_id = data.student_id or self.user.id
        if self.user.role == Role.TEACHER or (self.user.role == Role.STUDENT and student_id != self.user.id):
            raise ForbiddenError("Students buy for themselves; administrators may buy on their behalf")

        # 1) student row: serializes all coin operations of this student
        await self.coins.lock_student(student_id)
        # 2) item row: serializes stock changes of this item across all students
        item = await self.items.get_for_update(data.market_item_id)
        if not item.is_active:
            raise BadRequestError("Item is not available")
        if item.stock_quantity <= 0:
            raise ConflictError("Item is out of stock")
        bought = await self.session.scalar(
            select(func.count()).where(
                Purchase.student_id == student_id,
                Purchase.item_id == item.id,
                Purchase.status != PurchaseStatus.CANCELLED,
            )
        )
        if bought >= item.max_per_student:
            raise ConflictError("Purchase limit for this item is reached")

        purchase = self.purchases.add(
            Purchase(student_id=student_id, item_id=item.id, item=item, price_paid=item.price)
        )
        await self.session.flush()
        await self.coins.spend(student_id, item.price, CoinReason.PURCHASE, reference=f"purchase:{purchase.id}")
        item.stock_quantity -= 1
        await self.session.commit()
        return purchase_out(purchase)

    async def complete(self, purchase_id: uuid.UUID) -> PurchaseOut:
        purchase = await self.purchases.get_for_update(purchase_id)
        if purchase.status != PurchaseStatus.PENDING:
            raise ConflictError("Only pending purchases can be completed")
        purchase.status = PurchaseStatus.COMPLETED
        purchase.processed_at = utcnow()
        await self.session.commit()
        return purchase_out(purchase)

    async def cancel(self, purchase_id: uuid.UUID) -> PurchaseOut:
        """Cancel a pending purchase: coins go back and the item returns to stock."""
        found = await self.purchases.get_or_404(purchase_id)
        await self.coins.lock_student(found.student_id)
        item = await self.items.get_for_update(found.item_id)
        purchase = await self.purchases.get_for_update(purchase_id)
        if purchase.status != PurchaseStatus.PENDING:
            raise ConflictError("Only pending purchases can be cancelled")
        purchase.status = PurchaseStatus.CANCELLED
        purchase.processed_at = utcnow()
        item.stock_quantity += 1
        await self.coins.award(
            purchase.student_id, purchase.price_paid, CoinReason.REFUND, f"purchase:{purchase.id}:refund"
        )
        await self.session.commit()
        return purchase_out(purchase)

    async def _ensure_can_view_student(self, student_id: uuid.UUID) -> None:
        if self.user.role == Role.STUDENT and student_id != self.user.id:
            raise ForbiddenError("Students can see only their own coins")
        student = await self.users.get_or_404(student_id)  # another tenant's id is 404
        if student.role != Role.STUDENT:
            raise NotFoundError("Student not found")
