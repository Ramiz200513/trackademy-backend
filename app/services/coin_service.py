"""Coin ledger. Every balance change of a student happens under a row lock on that student.

Why a lock and not just `balance = balance + x`: the balance is the SUM of an append-only ledger,
and spending has to check "is there enough?" before inserting. Two concurrent operations could both
read the same sum and both pass the check. `SELECT ... FROM users WHERE id = :student FOR UPDATE`
makes all coin operations of one student run one after another inside their transactions, while
different students are never blocked by each other.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.models import CoinTransaction, User
from app.models.enums import CoinReason


class CoinService:
    def __init__(self, session: AsyncSession, organization_id: uuid.UUID) -> None:
        self.session = session
        self.organization_id = organization_id

    async def lock_student(self, student_id: uuid.UUID) -> None:
        locked = await self.session.scalar(
            select(User.id).where(User.id == student_id, User.organization_id == self.organization_id).with_for_update()
        )
        if locked is None:
            raise NotFoundError("Student not found")

    async def balance(self, student_id: uuid.UUID) -> int:
        total = await self.session.scalar(
            select(func.coalesce(func.sum(CoinTransaction.amount), 0)).where(
                CoinTransaction.student_id == student_id,
                CoinTransaction.organization_id == self.organization_id,
            )
        )
        return int(total or 0)

    async def award(self, student_id: uuid.UUID, amount: int, reason: CoinReason, reference: str) -> bool:
        """Credit coins once per reference. Runs in the caller's transaction; the caller commits.

        Returns False when this reference was already credited (retry, double click, resubmission).
        The UNIQUE constraint on `reference` is the last line of defence if a lock is ever bypassed.
        """
        if amount <= 0:
            return False
        await self.lock_student(student_id)
        already = await self.session.scalar(select(CoinTransaction.id).where(CoinTransaction.reference == reference))
        if already is not None:
            return False
        self.session.add(
            CoinTransaction(
                organization_id=self.organization_id,
                student_id=student_id,
                amount=amount,
                reason=reason,
                reference=reference,
            )
        )
        await self.session.flush()
        return True

    async def spend(self, student_id: uuid.UUID, amount: int, reason: CoinReason, reference: str | None = None) -> int:
        """Debit coins if the balance allows it. Returns the new balance."""
        await self.lock_student(student_id)
        balance = await self.balance(student_id)
        if balance < amount:
            raise BadRequestError("Not enough coins")
        self.session.add(
            CoinTransaction(
                organization_id=self.organization_id,
                student_id=student_id,
                amount=-amount,
                reason=reason,
                reference=reference,
            )
        )
        await self.session.flush()
        return balance - amount
