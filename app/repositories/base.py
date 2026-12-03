"""Repository base bound to one organization.

A repository is created per request with the organization_id of the authenticated user. Every query
starts from `self.scoped()`, which already contains `WHERE organization_id = :org`, so an endpoint
cannot accidentally read or modify another learning center's data.
"""

import uuid
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.base import Base
from app.schemas.common import PageRequest


class TenantRepository[M: Base]:
    model: type[M]
    entity_name: str = "Entity"

    def __init__(self, session: AsyncSession, organization_id: uuid.UUID) -> None:
        self.session = session
        self.organization_id = organization_id

    def scoped(self, *options: Any) -> Select[tuple[M]]:
        stmt = select(self.model).where(self.model.organization_id == self.organization_id)
        return stmt.options(*options) if options else stmt

    async def get(self, entity_id: uuid.UUID, *options: Any) -> M | None:
        return await self.session.scalar(self.scoped(*options).where(self.model.id == entity_id))

    async def get_or_404(self, entity_id: uuid.UUID, *options: Any) -> M:
        entity = await self.get(entity_id, *options)
        if entity is None:
            # Same answer for "does not exist" and "belongs to another tenant": no information leak.
            raise NotFoundError(f"{self.entity_name} not found")
        return entity

    async def get_for_update(self, entity_id: uuid.UUID) -> M:
        """SELECT ... FOR UPDATE: the row stays locked until the current transaction ends.

        `FOR UPDATE OF <table>` locks only this model's row: eager-loaded LEFT JOINs stay allowed
        (Postgres refuses to lock the nullable side of an outer join). populate_existing refreshes
        an object that is already in the session with the locked, current values.
        """
        stmt = (
            select(self.model)
            .where(self.model.organization_id == self.organization_id, self.model.id == entity_id)
            .execution_options(populate_existing=True)
            .with_for_update(of=self.model)
        )
        entity = await self.session.scalar(stmt)
        if entity is None:
            raise NotFoundError(f"{self.entity_name} not found")
        return entity

    def add(self, entity: M) -> M:
        entity.organization_id = self.organization_id
        self.session.add(entity)
        return entity

    async def paginate(self, stmt: Select[tuple[M]], page: PageRequest) -> tuple[list[M], int, int, int]:
        """Offset pagination. Returns (items, total, page_number, page_size)."""
        number, size = page.normalized()
        total = await self.session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
        result = await self.session.scalars(stmt.limit(size).offset((number - 1) * size))
        return list(result.unique()), total, number, size
