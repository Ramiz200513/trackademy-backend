"""Groups, rooms and subjects: the reference data of a learning center."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import BadRequestError
from app.models import Group, Room, Subject, User
from app.models.enums import Role
from app.repositories.academic import GroupRepository, RoomRepository, SubjectRepository, UserRepository
from app.schemas.academic import GroupCreate, GroupFilter, NamedCreate
from app.schemas.common import Paged, PageRequest, Ref
from app.services.access import visible_groups


class AcademicService:
    def __init__(self, session: AsyncSession, user: User) -> None:
        self.session = session
        self.user = user
        org = user.organization_id
        self.users = UserRepository(session, org)
        self.groups = GroupRepository(session, org)
        self.rooms = RoomRepository(session, org)
        self.subjects = SubjectRepository(session, org)

    async def list_groups(self, f: GroupFilter) -> Paged[Ref]:
        stmt = visible_groups(self.groups.scoped(), self.user)
        if f.subject_id:
            stmt = stmt.where(Group.subject_id == f.subject_id)
        if f.teacher_id:
            stmt = stmt.where(Group.teacher_id == f.teacher_id)
        if f.search:
            stmt = stmt.where(Group.name.ilike(f"%{f.search.strip()}%"))
        items, total, number, size = await self.groups.paginate(stmt.order_by(Group.name, Group.id), f)
        return Paged[Ref].build([Ref(id=g.id, name=g.name) for g in items], total, number, size)

    async def create_group(self, data: GroupCreate) -> Ref:
        # Every referenced id is resolved through an org-scoped repository: ids of another tenant are 404.
        subject = await self.subjects.get_or_404(data.subject_id)
        teacher = await self.users.get_or_404(data.teacher_id)
        if teacher.role != Role.TEACHER:
            raise BadRequestError("teacherId must reference a teacher")
        students = await self._students(data.student_ids)
        # Roster is passed to the constructor: the object is still transient, so nothing has to be loaded.
        group = self.groups.add(
            Group(
                name=data.name.strip(),
                code=data.code.strip(),
                subject_id=subject.id,
                teacher_id=teacher.id,
                students=students,
            )
        )
        await self.session.commit()
        return Ref(id=group.id, name=group.name)

    async def set_group_students(self, group_id: uuid.UUID, student_ids: list[uuid.UUID]) -> None:
        group = await self.groups.get_or_404(group_id, selectinload(Group.students))
        group.students = await self._students(student_ids)
        await self.session.commit()

    async def _students(self, ids: list[uuid.UUID]) -> list[User]:
        unique = set(ids)
        if not unique:
            return []
        students = list(
            await self.session.scalars(
                self.users.scoped().where(User.id.in_(unique), User.role == Role.STUDENT, User.is_deleted.is_(False))
            )
        )
        if len(students) != len(unique):
            raise BadRequestError("Some students do not exist in this organization")
        return students

    async def list_rooms(self, page: PageRequest) -> Paged[Ref]:
        return await self._list_named(self.rooms, Room, page)

    async def list_subjects(self, page: PageRequest) -> Paged[Ref]:
        return await self._list_named(self.subjects, Subject, page)

    async def create_room(self, data: NamedCreate) -> Ref:
        room = self.rooms.add(Room(name=data.name.strip()))
        await self.session.commit()
        return Ref(id=room.id, name=room.name)

    async def create_subject(self, data: NamedCreate) -> Ref:
        subject = self.subjects.add(Subject(name=data.name.strip()))
        await self.session.commit()
        return Ref(id=subject.id, name=subject.name)

    async def _list_named(self, repo, model, page: PageRequest) -> Paged[Ref]:
        items, total, number, size = await repo.paginate(repo.scoped().order_by(model.name, model.id), page)
        return Paged[Ref].build([Ref(id=x.id, name=x.name) for x in items], total, number, size)
