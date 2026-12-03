"""Home screens. Every number is an SQL aggregate: the query count does not grow with the data."""

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Assignment, Attendance, Group, Lesson, Submission, User, group_students
from app.models.enums import AttendanceStatus, LessonStatus, SubmissionStatus
from app.repositories.academic import LessonRepository
from app.schemas.portal import ActiveAssignment, RecentGrade, StudentDashboard, TeacherDashboard, TodayLesson
from app.services.access import teacher_group_ids, visible_lessons
from app.services.assignment_service import AssignmentService
from app.storage import FileStorage

PRESENT = (AttendanceStatus.ATTENDED, AttendanceStatus.LATE)
RECENT_GRADES = 5


class DashboardService:
    def __init__(self, session: AsyncSession, user: User, storage: FileStorage, settings: Settings) -> None:
        self.session = session
        self.user = user
        self.settings = settings
        self.storage = storage
        self.lessons = LessonRepository(session, user.organization_id)

    async def teacher(self) -> TeacherDashboard:
        now = self.settings.local_now()
        org = self.user.organization_id
        total_groups = await self.session.scalar(
            select(func.count()).where(Group.organization_id == org, Group.teacher_id == self.user.id)
        )
        ungraded = await self.session.scalar(
            select(func.count())
            .select_from(Submission)
            .join(Assignment, Submission.assignment_id == Assignment.id)
            .where(
                Submission.organization_id == org,
                Submission.status == SubmissionStatus.SUBMITTED,
                Assignment.group_id.in_(teacher_group_ids(self.user.id)),
            )
        )
        lessons = list(
            await self.session.scalars(
                visible_lessons(self.lessons.scoped(), self.user)
                .where(Lesson.date == now.date(), Lesson.status != LessonStatus.CANCELLED)
                .order_by(Lesson.start_time)
            )
        )
        ids = [ln.id for ln in lessons]
        marks = {
            lesson_id: (int(present or 0), int(total))
            for lesson_id, present, total in await self.session.execute(
                select(
                    Attendance.lesson_id,
                    func.sum(case((Attendance.status.in_(PRESENT), 1), else_=0)),
                    func.count(),
                )
                .where(Attendance.lesson_id.in_(ids))
                .group_by(Attendance.lesson_id)
            )
        }
        roster = dict(
            (
                await self.session.execute(
                    select(group_students.c.group_id, func.count())
                    .where(group_students.c.group_id.in_({ln.group_id for ln in lessons}))
                    .group_by(group_students.c.group_id)
                )
            ).all()
        )

        today = []
        for ln in lessons:
            present, marked = marks.get(ln.id, (0, 0))
            today.append(
                TodayLesson(
                    lesson_id=ln.id,
                    start_time=ln.start_time.isoformat(),
                    end_time=ln.end_time.isoformat(),
                    group_name=ln.group.name,
                    subject_name=ln.subject.name,
                    room_name=ln.room.name if ln.room else "",
                    is_past=ln.end_time <= now.time().replace(tzinfo=None),
                    attendance_rate=round(100 * present / marked) if marked else None,
                    present_count=present if marked else None,
                    total_students=roster.get(ln.group_id, 0),
                )
            )
        return TeacherDashboard(
            total_groups=total_groups or 0,
            ungraded_submissions=ungraded or 0,
            lessons_today=len(today),
            today_schedule=today,
        )

    async def student(self) -> StudentDashboard:
        me = self.user.id
        average = await self.session.scalar(
            select(func.avg(Submission.score)).where(
                Submission.student_id == me, Submission.status == SubmissionStatus.GRADED
            )
        )
        present, marked = (
            await self.session.execute(
                select(func.sum(case((Attendance.status.in_(PRESENT), 1), else_=0)), func.count()).where(
                    Attendance.student_id == me
                )
            )
        ).one()
        recent = await self.session.scalars(
            select(Submission)
            .where(Submission.student_id == me, Submission.status == SubmissionStatus.GRADED)
            .order_by(Submission.graded_at.desc())
            .limit(RECENT_GRADES)
        )

        mine = await AssignmentService(self.session, self.user, self.storage, self.settings).my_assignments()
        active = [
            ActiveAssignment(
                assignment_id=item.assignment_id,
                description=item.description,
                subject_name=item.subject.name,
                due_date=item.due_date,
                status="Просрочено" if overdue else "К выполнению",
                is_overdue=overdue,
            )
            for overdue, bucket in ((False, mine.pending), (True, mine.overdue))
            for item in bucket
        ]
        return StudentDashboard(
            average_grade=round(float(average), 1) if average is not None else 0.0,
            attendance_rate=round(100 * int(present or 0) / marked, 1) if marked else 0.0,
            active_assignments=len(active),
            active_assignments_list=active,
            recent_grades=[
                RecentGrade(subject_name=s.assignment.group.subject.name, grade=s.score, graded_at=s.graded_at)
                for s in recent
            ],
        )
