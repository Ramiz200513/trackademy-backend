"""Learning materials: files shared with a group or with the whole organization."""

from __future__ import annotations

import uuid

from fastapi import Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import ForbiddenError, NotFoundError
from app.models import Material, User
from app.models.enums import Role
from app.repositories.academic import GroupRepository, MaterialRepository
from app.schemas.common import Paged, PageRequest
from app.schemas.portal import MaterialOut
from app.services.access import ensure_teaches, visible_materials
from app.services.file_service import FileService
from app.storage import FileStorage


def material_out(m: Material) -> MaterialOut:
    return MaterialOut(
        id=m.id,
        title=m.title,
        description=m.description,
        original_file_name=m.file.original_file_name,
        content_type=m.file.content_type,
        file_size=m.file.file_size,
        is_private=m.is_private,
        group_id=m.group_id,
        group_name=m.group.name if m.group else None,
        uploaded_by_id=m.uploaded_by_id,
        uploaded_by_name=m.uploaded_by.full_name if m.uploaded_by else None,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


class MaterialService:
    def __init__(self, session: AsyncSession, user: User, storage: FileStorage, settings: Settings) -> None:
        self.session = session
        self.user = user
        self.materials = MaterialRepository(session, user.organization_id)
        self.groups = GroupRepository(session, user.organization_id)
        self.files = FileService(storage, settings, user)

    async def list(self, page: PageRequest, group_id: uuid.UUID | None, search: str | None) -> Paged[MaterialOut]:
        stmt = visible_materials(self.materials.scoped(), self.user)
        if group_id:
            stmt = stmt.where(Material.group_id == group_id)
        if search and search.strip():
            stmt = stmt.where(Material.title.ilike(f"%{search.strip()}%"))
        stmt = stmt.order_by(Material.created_at.desc(), Material.id)
        items, total, number, size = await self.materials.paginate(stmt, page)
        return Paged[MaterialOut].build([material_out(m) for m in items], total, number, size)

    async def create(
        self, title: str, description: str | None, group_id: uuid.UUID | None, is_private: bool, upload: UploadFile
    ) -> MaterialOut:
        if group_id is not None:
            group = await self.groups.get_or_404(group_id)
            ensure_teaches(self.user, group.teacher_id)
        async with self.files.cleanup_on_error():
            material = self.materials.add(
                Material(
                    title=title.strip(),
                    description=(description or "").strip() or None,
                    group_id=group_id,
                    is_private=is_private,
                    uploaded_by_id=self.user.id,
                    file=await self.files.store(upload),
                )
            )
            await self.session.commit()
        return material_out(await self.materials.get_or_404(material.id))

    async def file_response(self, material_id: uuid.UUID, inline: bool) -> Response:
        material = await self._visible_or_404(material_id)
        return await self.files.response(material.file, inline=inline)

    async def delete(self, material_id: uuid.UUID) -> None:
        material = await self.materials.get_or_404(material_id)
        if self.user.role != Role.ADMINISTRATOR and material.uploaded_by_id != self.user.id:
            raise ForbiddenError("Only the author or an administrator can delete a material")
        key = material.file.storage_key
        await self.session.delete(material.file)  # the material row goes with it (ON DELETE CASCADE)
        await self.session.commit()
        await self.files.delete_keys([key])

    async def _visible_or_404(self, material_id: uuid.UUID) -> Material:
        material = await self.session.scalar(
            visible_materials(self.materials.scoped(), self.user).where(Material.id == material_id)
        )
        if material is None:
            raise NotFoundError("Material not found")
        return material
