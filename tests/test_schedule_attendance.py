from datetime import date, time, timedelta

from sqlalchemy import event, func, select

from app.models import Attendance
from app.models.enums import Role
from tests.factories import auth_headers, create_group, create_lesson, create_org, create_user


async def _setup(db, students_count: int = 2):
    org = await create_org(db)
    teacher = await create_user(db, org, Role.TEACHER, full_name="Teacher")
    students = [await create_user(db, org, Role.STUDENT, full_name=f"Student {i}") for i in range(students_count)]
    group = await create_group(db, org, teacher, students)
    return org, teacher, students, group


def _lessons_request(day: date, **extra) -> dict:
    return {"organizationId": "ignored", "fromDate": day.isoformat(), "toDate": day.isoformat(), **extra}


async def test_admin_builds_timetable_and_lessons_are_generated(client, db):
    org = await create_org(db)
    admin = await create_user(db, org, Role.ADMINISTRATOR)
    teacher = await create_user(db, org, Role.TEACHER)
    student = await create_user(db, org, Role.STUDENT)
    h = await auth_headers(client, admin)

    subject = (await client.post("/api/Subject", json={"name": "Physics"}, headers=h)).json()
    room = (await client.post("/api/Room", json={"name": "101"}, headers=h)).json()
    group = await client.post(
        "/api/Group",
        json={
            "name": "PH-1",
            "subjectId": subject["id"],
            "teacherId": str(teacher.id),
            "studentIds": [str(student.id)],
        },
        headers=h,
    )
    assert group.status_code == 201, group.text

    monday = date(2026, 12, 7)
    schedule = await client.post(
        "/api/Schedule",
        json={
            "groupId": group.json()["id"],
            "roomId": room["id"],
            "daysOfWeek": [1, 3, 5],
            "startTime": "10:00",
            "endTime": "11:30",
            "effectiveFrom": monday.isoformat(),
            "effectiveTo": (monday + timedelta(days=13)).isoformat(),
        },
        headers=h,
    )
    assert schedule.status_code == 201, schedule.text
    assert schedule.json()["lessonsCreated"] == 6  # Mon/Wed/Fri x 2 weeks

    lessons = await client.post(
        "/api/Lesson/by-schedule",
        json={
            "organizationId": str(org.id),
            "fromDate": monday.isoformat(),
            "toDate": f"{(monday + timedelta(days=13)).isoformat()}T00:00:00",
            "pageNumber": 0,
            "pageSize": 0,
        },
        headers=await auth_headers(client, teacher),
    )
    body = lessons.json()
    assert body["totalCount"] == 6
    first = body["items"][0]
    assert first["startTime"] == "10:00:00" and first["lessonStatus"] == "Planned"
    assert first["room"]["name"] == "101" and first["subject"]["subjectName"] == "Physics"
    assert [s["id"] for s in first["students"]] == [str(student.id)]


async def test_group_cannot_reference_teacher_of_another_organization(client, db):
    org, other = await create_org(db, "A"), await create_org(db, "B")
    admin = await create_user(db, org, Role.ADMINISTRATOR)
    foreign_teacher = await create_user(db, other, Role.TEACHER)
    h = await auth_headers(client, admin)
    subject = (await client.post("/api/Subject", json={"name": "Math"}, headers=h)).json()

    response = await client.post(
        "/api/Group", json={"name": "X", "subjectId": subject["id"], "teacherId": str(foreign_teacher.id)}, headers=h
    )

    assert response.status_code == 404


async def test_schedule_validation(client, db):
    org = await create_org(db)
    admin = await create_user(db, org, Role.ADMINISTRATOR)
    payload = {
        "groupId": str(org.id),
        "daysOfWeek": [8],
        "startTime": "10:00",
        "endTime": "09:00",
        "effectiveFrom": "2026-01-01",
        "effectiveTo": "2026-02-01",
    }

    response = await client.post("/api/Schedule", json=payload, headers=await auth_headers(client, admin))

    assert response.status_code == 422


async def test_student_sees_only_own_group_and_only_themself(client, db):
    org, teacher, (alice, bob), group = await _setup(db)
    other_group = await create_group(db, org, teacher, [bob], name="Other")
    await create_lesson(db, group)
    await create_lesson(db, other_group)

    response = await client.post(
        "/api/Lesson/by-schedule", json=_lessons_request(date.today()), headers=await auth_headers(client, alice)
    )

    items = response.json()["items"]
    assert [i["group"]["name"] for i in items] == ["Group A"]
    assert [s["fullName"] for s in items[0]["students"]] == ["Student 0"]


async def test_teacher_marks_attendance_and_remarking_updates(client, db):
    _, teacher, (alice, bob), group = await _setup(db)
    lesson = await create_lesson(db, group)
    h = await auth_headers(client, teacher)
    url = "/api/Attendance/mark-bulk"

    first = await client.post(
        url,
        json={
            "lessonId": str(lesson.id),
            "attendances": [
                {"studentId": str(alice.id), "status": 1, "grade": 90},
                {"studentId": str(bob.id), "status": 2},
            ],
        },
        headers=h,
    )
    assert first.status_code == 200, first.text

    again = await client.post(
        url,
        json={
            "lessonId": str(lesson.id),
            "attendances": [
                {"studentId": str(bob.id), "status": 3, "comment": "traffic"},
            ],
        },
        headers=h,
    )
    assert again.status_code == 200

    assert await db.scalar(select(func.count()).select_from(Attendance)) == 2  # upsert, not a new row
    detail = (await client.get(f"/api/Lesson/GetLessonById/{lesson.id}", headers=h)).json()
    marks = {s["fullName"]: (s["attendanceStatus"], s["grade"], s["comment"]) for s in detail["students"]}
    assert marks == {"Student 0": (1, 90, None), "Student 1": (3, None, "traffic")}
    assert detail["lessonStatus"] == "Completed"


async def test_only_teacher_of_the_group_can_mark(client, db):
    org, _, (alice, _bob), group = await _setup(db)
    lesson = await create_lesson(db, group)
    other_teacher = await create_user(db, org, Role.TEACHER)
    payload = {"lessonId": str(lesson.id), "attendances": [{"studentId": str(alice.id), "status": 1}]}

    as_other = await client.post(
        "/api/Attendance/mark-bulk", json=payload, headers=await auth_headers(client, other_teacher)
    )
    as_student = await client.post("/api/Attendance/mark-bulk", json=payload, headers=await auth_headers(client, alice))

    assert as_other.status_code == 403
    assert as_student.status_code == 403


async def test_substitute_teacher_of_the_lesson_can_mark(client, db):
    org, _, (alice, _bob), group = await _setup(db)
    substitute = await create_user(db, org, Role.TEACHER)
    lesson = await create_lesson(db, group, teacher=substitute)
    payload = {"lessonId": str(lesson.id), "attendances": [{"studentId": str(alice.id), "status": 1}]}

    response = await client.post(
        "/api/Attendance/mark-bulk", json=payload, headers=await auth_headers(client, substitute)
    )

    assert response.status_code == 200


async def test_cannot_mark_student_outside_the_group(client, db):
    org, teacher, _, group = await _setup(db)
    stranger = await create_user(db, org, Role.STUDENT)
    lesson = await create_lesson(db, group)
    payload = {"lessonId": str(lesson.id), "attendances": [{"studentId": str(stranger.id), "status": 1}]}

    response = await client.post("/api/Attendance/mark-bulk", json=payload, headers=await auth_headers(client, teacher))

    assert response.status_code == 400


async def test_cancelled_lesson_cannot_be_marked(client, db):
    _, teacher, (alice, _), group = await _setup(db)
    lesson = await create_lesson(db, group)
    h = await auth_headers(client, teacher)

    cancel = await client.post(f"/api/Lesson/{lesson.id}/cancel", json={"reason": "Holiday"}, headers=h)
    assert cancel.json()["lessonStatus"] == "Cancelled"

    payload = {"lessonId": str(lesson.id), "attendances": [{"studentId": str(alice.id), "status": 1}]}
    assert (await client.post("/api/Attendance/mark-bulk", json=payload, headers=h)).status_code == 400


async def test_journal_student_sees_only_own_records(client, db):
    _, teacher, (alice, bob), group = await _setup(db)
    lesson = await create_lesson(db, group)
    await client.post(
        "/api/Attendance/mark-bulk",
        json={
            "lessonId": str(lesson.id),
            "attendances": [
                {"studentId": str(alice.id), "status": 1},
                {"studentId": str(bob.id), "status": 2},
            ],
        },
        headers=await auth_headers(client, teacher),
    )

    as_alice = await client.post(
        "/api/Attendance/get-all-attendances", json={}, headers=await auth_headers(client, alice)
    )
    as_teacher = await client.post(
        "/api/Attendance/get-all-attendances", json={"status": 2}, headers=await auth_headers(client, teacher)
    )

    assert [r["studentName"] for r in as_alice.json()["items"]] == ["Student 0"]
    record = as_teacher.json()["items"][0]
    assert record["studentName"] == "Student 1" and record["statusName"] == "Отсутствовал"
    assert record["groupName"] == "Group A" and record["teacherName"] == "Teacher"


async def test_group_stats_and_details(client, db):
    _, teacher, (alice, bob), group = await _setup(db)
    h = await auth_headers(client, teacher)
    for days_ago, statuses in ((1, (1, 2)), (2, (3, 1))):
        lesson = await create_lesson(db, group, day=date.today() - timedelta(days=days_ago))
        await client.post(
            "/api/Attendance/mark-bulk",
            json={
                "lessonId": str(lesson.id),
                "attendances": [
                    {"studentId": str(alice.id), "status": statuses[0]},
                    {"studentId": str(bob.id), "status": statuses[1]},
                ],
            },
            headers=h,
        )

    stats = (await client.post("/api/Attendance/stats/groups", json={}, headers=h)).json()["items"][0]
    assert (stats["totalStudents"], stats["totalLessons"]) == (2, 2)
    assert (stats["attendedCount"], stats["missedCount"], stats["attendanceRate"]) == (3, 1, 75.0)

    details = (await client.get(f"/api/Attendance/stats/groups/{group.id}/details", headers=h)).json()
    assert details["groupnId"] == str(group.id)
    by_name = {s["studentName"]: s for s in details["students"]}
    assert (by_name["Student 0"]["lateLessons"], by_name["Student 0"]["attendanceRate"]) == (1, 100.0)
    assert by_name["Student 1"]["missedLessons"] == 1


async def test_lesson_of_another_organization_is_not_found(client, db):
    _, _, _, group = await _setup(db)
    lesson = await create_lesson(db, group)
    other_org = await create_org(db, "Other")
    other_admin = await create_user(db, other_org, Role.ADMINISTRATOR)

    response = await client.get(
        f"/api/Lesson/GetLessonById/{lesson.id}", headers=await auth_headers(client, other_admin)
    )

    assert response.status_code == 404


async def test_lessons_list_has_no_n_plus_one(client, db, app):
    """The number of SQL queries must not depend on how many lessons are on the page."""
    _, teacher, students, group = await _setup(db, students_count=3)
    h = await auth_headers(client, teacher)
    statements: list[str] = []

    def count(*args):
        statements.append(args[2])

    async def queries_for_page() -> int:
        statements.clear()
        event.listen(app.state.db.engine.sync_engine, "before_cursor_execute", count)
        try:
            response = await client.post("/api/Lesson/by-schedule", json=_lessons_request(date.today()), headers=h)
        finally:
            event.remove(app.state.db.engine.sync_engine, "before_cursor_execute", count)
        assert response.status_code == 200
        return len(statements)

    await create_lesson(db, group)
    with_one = await queries_for_page()
    for hour in range(11, 19):
        await create_lesson(db, group, start=time(hour, 0))
    with_nine = await queries_for_page()

    assert with_nine == with_one
