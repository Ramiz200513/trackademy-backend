"""Schedules (recurring rules) and the concrete lessons generated from them."""

import uuid
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.models import Attendance, Group, Lesson, Schedule, User, group_students
from app.models.enums import LessonStatus, Role
from app.repositories.academic import GroupRepository, LessonRepository, RoomRepository, ScheduleRepository
from app.schemas.academic import (
    LessonFilter,
    LessonOut,
    ScheduleCreate,
    ScheduleCreated,
    ScheduleFilter,
    StudentInLesson,
    SubjectInfo,
)
from app.schemas.common import Paged, Ref
from app.services.access import ensure_teaches, visible_groups, visible_lessons


class ScheduleService:
    def __init__(self, session: AsyncSession, user: User) -> None:
        self.session = session
        self.user = user
        org = user.organization_id
        self.groups = GroupRepository(session, org)
        self.rooms = RoomRepository(session, org)
        self.schedules = ScheduleRepository(session, org)
        self.lessons = LessonRepository(session, org)

    # --- schedules -------------------------------------------------------------------------------------

    async def list_schedules(self, f: ScheduleFilter) -> Paged[Ref]:
        groups = select(Group.id).where(Group.organization_id == self.user.organization_id)
        if f.teacher_id:
            groups = groups.where(Group.teacher_id == f.teacher_id)
        if f.subject_id:
            groups = groups.where(Group.subject_id == f.subject_id)
        groups = visible_groups(groups, self.user)

        stmt = self.schedules.scoped().where(Schedule.group_id.in_(groups))
        if not f.include_deleted:
            stmt = stmt.where(Schedule.is_deleted.is_(False))
        if f.group_id:
            stmt = stmt.where(Schedule.group_id == f.group_id)
        if f.room_id:
            stmt = stmt.where(Schedule.room_id == f.room_id)
        items, total, number, size = await self.schedules.paginate(stmt.order_by(Schedule.name, Schedule.id), f)
        return Paged[Ref].build([Ref(id=s.id, name=s.name) for s in items], total, number, size)

    async def create_schedule(self, data: ScheduleCreate) -> ScheduleCreated:
        group = await self.groups.get_or_404(data.group_id)
        room = await self.rooms.get_or_404(data.room_id) if data.room_id else None
        days = sorted(set(data.days_of_week))
        schedule = self.schedules.add(
            Schedule(
                name=(data.name or group.name).strip(),
                group_id=group.id,
                room_id=room.id if room else None,
                days_of_week=",".join(map(str, days)),
                start_time=data.start_time,
                end_time=data.end_time,
                effective_from=data.effective_from,
                effective_to=data.effective_to,
            )
        )
        await self.session.flush()

        created = 0
        day = data.effective_from
        while day <= data.effective_to:
            if day.isoweekday() in days:
                self.lessons.add(
                    Lesson(
                        schedule_id=schedule.id,
                        group_id=group.id,
                        subject_id=group.subject_id,
                        teacher_id=group.teacher_id,
                        room_id=schedule.room_id,
                        date=day,
                        start_time=data.start_time,
                        end_time=data.end_time,
                    )
                )
                created += 1
            day += timedelta(days=1)
        # SQLAlchemy batches these INSERTs (insertmanyvalues): one round trip per ~1000 rows, not per lesson.
        await self.session.commit()
        return ScheduleCreated(id=schedule.id, name=schedule.name, lessons_created=created)

    # --- lessons ---------------------------------------------------------------------------------------

    async def list_lessons(self, f: LessonFilter) -> Paged[LessonOut]:
        if f.to_date < f.from_date:
            raise BadRequestError("toDate must not be before fromDate")
        stmt = self.lessons.scoped().where(Lesson.date >= f.from_date, Lesson.date <= f.to_date)
        for column, value in (
            (Lesson.schedule_id, f.schedule_id),
            (Lesson.group_id, f.group_id),
            (Lesson.teacher_id, f.teacher_id),
            (Lesson.room_id, f.room_id),
            (Lesson.subject_id, f.subject_id),
        ):
            if value:
                stmt = stmt.where(column == value)
        if f.group_ids:
            stmt = stmt.where(Lesson.group_id.in_(f.group_ids))
        stmt = visible_lessons(stmt, self.user).order_by(Lesson.date, Lesson.start_time, Lesson.id)

        items, total, number, size = await self.lessons.paginate(stmt, f)
        return Paged[LessonOut].build(await self._to_out(items), total, number, size)

    async def get_lesson(self, lesson_id: uuid.UUID) -> LessonOut:
        stmt = visible_lessons(self.lessons.scoped(), self.user).where(Lesson.id == lesson_id)
        lesson = await self.session.scalar(stmt)
        if lesson is None:
            raise NotFoundError("Lesson not found")
        return (await self._to_out([lesson]))[0]

    async def cancel_lesson(self, lesson_id: uuid.UUID, reason: str) -> LessonOut:
        lesson = await self.lessons.get_for_update(lesson_id)
        ensure_teaches(self.user, lesson.group.teacher_id, lesson.teacher_id)
        if lesson.status == LessonStatus.COMPLETED:
            raise BadRequestError("A completed lesson cannot be cancelled")
        lesson.status = LessonStatus.CANCELLED
        lesson.cancel_reason = reason.strip()
        await self.session.commit()
        return (await self._to_out([lesson]))[0]

    async def _to_out(self, lessons: list[Lesson]) -> list[LessonOut]:
        """Lessons + rosters + marks in a constant number of queries (no N+1).

        Lessons already come with group/subject/teacher/room via JOINs. Rosters of all groups on the
        page are fetched with one IN query, attendance of all lessons with another one.
        """
        if not lessons:
            return []
        rosters: dict[uuid.UUID, list[tuple[uuid.UUID, str]]] = defaultdict(list)
        if self.user.role == Role.STUDENT:
            # A student sees only themself in the list: no access to classmates' marks and grades.
            for lesson in lessons:
                rosters[lesson.group_id] = [(self.user.id, self.user.full_name)]
        else:
            rows = await self.session.execute(
                select(group_students.c.group_id, User.id, User.full_name)
                .join(User, User.id == group_students.c.student_id)
                .where(group_students.c.group_id.in_({ln.group_id for ln in lessons}), User.is_deleted.is_(False))
                .order_by(User.full_name)
            )
            for group_id, student_id, full_name in rows:
                rosters[group_id].append((student_id, full_name))

        marks = {
            (row.lesson_id, row.student_id): row
            for row in await self.session.execute(
                select(
                    Attendance.lesson_id, Attendance.student_id, Attendance.status, Attendance.grade, Attendance.comment
                ).where(Attendance.lesson_id.in_([ln.id for ln in lessons]))
            )
        }

        result = []
        for lesson in lessons:
            students = []
            for student_id, full_name in rosters[lesson.group_id]:
                mark = marks.get((lesson.id, student_id))
                students.append(
                    StudentInLesson(
                        id=student_id,
                        full_name=full_name,
                        attendance_status=mark.status if mark else None,
                        grade=mark.grade if mark else None,
                        comment=mark.comment if mark else None,
                    )
                )
            result.append(
                LessonOut(
                    id=lesson.id,
                    date=lesson.date,
                    start_time=lesson.start_time,
                    end_time=lesson.end_time,
                    lesson_status=lesson.status,
                    subject=SubjectInfo(subject_id=lesson.subject.id, subject_name=lesson.subject.name),
                    teacher=Ref(id=lesson.teacher.id, name=lesson.teacher.full_name),
                    room=Ref(id=lesson.room.id, name=lesson.room.name) if lesson.room else None,
                    group=Ref(id=lesson.group.id, name=lesson.group.name),
                    cancel_reason=lesson.cancel_reason,
                    note=lesson.note,
                    is_make_up=lesson.is_make_up,
                    students=students,
                )
            )
        return result
