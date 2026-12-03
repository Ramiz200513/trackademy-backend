"""Attendance marking, the attendance journal and per-group statistics."""

import uuid
from datetime import date, timedelta

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, raiseload

from app.core.exceptions import BadRequestError
from app.db.base import utcnow
from app.models import Attendance, Group, Lesson, User, group_students
from app.models.enums import AttendanceStatus, LessonStatus, Role
from app.repositories.academic import AttendanceRepository, GroupRepository, LessonRepository
from app.schemas.attendance import (
    AttendanceFilter,
    AttendanceRecord,
    GroupDetails,
    GroupStats,
    MarkBulkRequest,
    MarkBulkResult,
    StudentStats,
)
from app.schemas.common import Paged, PageRequest
from app.services.access import ensure_teaches, teacher_group_ids, visible_groups

STATS_PERIOD_DAYS = 30
PRESENT = (AttendanceStatus.ATTENDED, AttendanceStatus.LATE)


def _rate(present: int, total: int) -> float:
    return round(100 * present / total, 1) if total else 0.0


class AttendanceService:
    def __init__(self, session: AsyncSession, user: User) -> None:
        self.session = session
        self.user = user
        org = user.organization_id
        self.groups = GroupRepository(session, org)
        self.lessons = LessonRepository(session, org)
        self.attendances = AttendanceRepository(session, org)

    async def mark_bulk(self, data: MarkBulkRequest) -> MarkBulkResult:
        # Row lock on the lesson: two teachers/devices saving the same lesson are applied one after another.
        lesson = await self.lessons.get_for_update(data.lesson_id)
        ensure_teaches(self.user, lesson.group.teacher_id, lesson.teacher_id)
        if lesson.status == LessonStatus.CANCELLED:
            raise BadRequestError("Cannot mark attendance for a cancelled lesson")

        roster = set(
            await self.session.scalars(
                select(group_students.c.student_id).where(group_students.c.group_id == lesson.group_id)
            )
        )
        if any(mark.student_id not in roster for mark in data.attendances):
            raise BadRequestError("Some students are not members of this group")

        existing = {
            row.student_id: row
            for row in await self.session.scalars(
                select(Attendance).where(Attendance.lesson_id == lesson.id).options(raiseload("*"))
            )
        }
        for mark in data.attendances:
            row = existing.get(mark.student_id) or self.attendances.add(
                Attendance(lesson_id=lesson.id, student_id=mark.student_id)
            )
            row.status = mark.status
            row.grade = mark.grade
            row.comment = mark.comment
            row.marked_by_id = self.user.id
        if lesson.status == LessonStatus.PLANNED:
            lesson.status = LessonStatus.COMPLETED
        await self.session.commit()
        return MarkBulkResult(message="Attendance saved", marked=len(data.attendances))

    async def list_records(self, f: AttendanceFilter) -> Paged[AttendanceRecord]:
        stmt = (
            self.attendances.scoped()
            .join(Lesson, Attendance.lesson_id == Lesson.id)
            .options(contains_eager(Attendance.lesson))
        )
        if self.user.role == Role.STUDENT:
            stmt = stmt.where(Attendance.student_id == self.user.id)
        elif self.user.role == Role.TEACHER:
            stmt = stmt.where(
                or_(Lesson.teacher_id == self.user.id, Lesson.group_id.in_(teacher_group_ids(self.user.id)))
            )
        if f.group_id:
            stmt = stmt.where(Lesson.group_id == f.group_id)
        if f.student_id:
            stmt = stmt.where(Attendance.student_id == f.student_id)
        if f.status:
            stmt = stmt.where(Attendance.status == f.status)
        if f.date_from:
            stmt = stmt.where(Lesson.date >= f.date_from)
        if f.date_to:
            stmt = stmt.where(Lesson.date <= f.date_to)
        stmt = stmt.order_by(Lesson.date.desc(), Lesson.start_time.desc(), Attendance.id)

        items, total, number, size = await self.attendances.paginate(stmt, f)
        records = [
            AttendanceRecord(
                id=a.id,
                student_id=a.student_id,
                student_name=a.student.full_name,
                student_login=a.student.login,
                group_id=a.lesson.group_id,
                lesson_id=a.lesson_id,
                date=a.lesson.date,
                status=a.status,
                status_name=AttendanceStatus(a.status).title,
                is_paid=a.is_paid,
                grade=a.grade,
                comment=a.comment,
                subject_name=a.lesson.subject.name,
                group_name=a.lesson.group.name,
                teacher_name=a.lesson.teacher.full_name,
                start_time=a.lesson.start_time,
                end_time=a.lesson.end_time,
            )
            for a in items
        ]
        return Paged[AttendanceRecord].build(records, total, number, size)

    async def group_stats(self, page: PageRequest) -> Paged[GroupStats]:
        stmt = visible_groups(self.groups.scoped(), self.user).order_by(Group.name, Group.id)
        groups, total, number, size = await self.groups.paginate(stmt, page)
        ids = [g.id for g in groups]

        today = utcnow().date()
        current_from = today - timedelta(days=STATS_PERIOD_DAYS - 1)
        previous_from = current_from - timedelta(days=STATS_PERIOD_DAYS)
        # Aggregates are computed in SQL with GROUP BY: a fixed number of queries for any page size.
        current = await self._marks_by_group(ids, current_from, today)
        previous = await self._marks_by_group(ids, previous_from, current_from - timedelta(days=1))
        lessons = dict(
            (
                await self.session.execute(
                    select(Lesson.group_id, func.count())
                    .where(
                        Lesson.group_id.in_(ids),
                        Lesson.date.between(current_from, today),
                        Lesson.status != LessonStatus.CANCELLED,
                    )
                    .group_by(Lesson.group_id)
                )
            ).all()
        )
        students = dict(
            (
                await self.session.execute(
                    select(group_students.c.group_id, func.count())
                    .where(group_students.c.group_id.in_(ids))
                    .group_by(group_students.c.group_id)
                )
            ).all()
        )

        items = []
        for g in groups:
            present, missed, marked = current.get(g.id, (0, 0, 0))
            prev_present, _, prev_marked = previous.get(g.id, (0, 0, 0))
            rate, prev_rate = _rate(present, marked), _rate(prev_present, prev_marked)
            items.append(
                GroupStats(
                    group_id=g.id,
                    group_name=g.name,
                    group_code=g.code,
                    subject_name=g.subject.name,
                    total_students=students.get(g.id, 0),
                    total_lessons=lessons.get(g.id, 0),
                    attended_count=present,
                    missed_count=missed,
                    attendance_rate=rate,
                    previous_period_rate=prev_rate,
                    trend=round(rate - prev_rate, 1),
                )
            )
        return Paged[GroupStats].build(items, total, number, size)

    async def group_details(self, group_id: uuid.UUID) -> GroupDetails:
        group = await self.groups.get_or_404(group_id)
        ensure_teaches(self.user, group.teacher_id)

        students = await self.session.scalars(
            select(User)
            .join(group_students, group_students.c.student_id == User.id)
            .where(group_students.c.group_id == group.id, User.is_deleted.is_(False))
            .order_by(User.full_name)
        )
        counters = {
            row.student_id: row
            for row in await self.session.execute(
                select(
                    Attendance.student_id,
                    func.count().label("total"),
                    func.sum(case((Attendance.status == AttendanceStatus.ATTENDED, 1), else_=0)).label("attended"),
                    func.sum(case((Attendance.status == AttendanceStatus.LATE, 1), else_=0)).label("late"),
                    func.sum(case((Attendance.status == AttendanceStatus.MISSED, 1), else_=0)).label("missed"),
                )
                .join(Lesson, Attendance.lesson_id == Lesson.id)
                .where(Lesson.group_id == group.id)
                .group_by(Attendance.student_id)
            )
        }
        stats = []
        for student in students:
            c = counters.get(student.id)
            total, attended, late, missed = (c.total, c.attended, c.late, c.missed) if c else (0, 0, 0, 0)
            stats.append(
                StudentStats(
                    student_id=student.id,
                    student_name=student.full_name,
                    student_login=student.login,
                    total_lessons=total,
                    attended_lessons=attended,
                    late_lessons=late,
                    missed_lessons=missed,
                    attendance_rate=_rate(attended + late, total),
                )
            )
        return GroupDetails(
            groupn_id=group.id,
            group_id=group.id,
            group_name=group.name,
            subject_name=group.subject.name,
            students=stats,
        )

    async def _marks_by_group(
        self, group_ids: list[uuid.UUID], date_from: date, date_to: date
    ) -> dict[uuid.UUID, tuple[int, int, int]]:
        rows = await self.session.execute(
            select(
                Lesson.group_id,
                func.sum(case((Attendance.status.in_(PRESENT), 1), else_=0)),
                func.sum(case((Attendance.status == AttendanceStatus.MISSED, 1), else_=0)),
                func.count(Attendance.id),
            )
            .join(Lesson, Attendance.lesson_id == Lesson.id)
            .where(Lesson.group_id.in_(group_ids), Lesson.date.between(date_from, date_to))
            .group_by(Lesson.group_id)
        )
        return {gid: (int(p or 0), int(m or 0), int(t)) for gid, p, m, t in rows}
