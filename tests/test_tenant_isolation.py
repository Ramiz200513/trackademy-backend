"""Two learning centers on one database: nothing of center B is reachable with a token of center A.

The attacker is the administrator of A (the most privileged role) who knows every id of B.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.models.enums import Role
from tests.factories import auth_headers, create_group, create_lesson, create_org, create_user

PDF = b"%PDF-1.7\n" + b"0" * 100
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


async def _center(client, db, name: str) -> dict:
    org = await create_org(db, name)
    admin = await create_user(db, org, Role.ADMINISTRATOR)
    teacher = await create_user(db, org, Role.TEACHER, full_name=f"{name} teacher")
    student = await create_user(db, org, Role.STUDENT, full_name=f"{name} student")
    group = await create_group(db, org, teacher, [student], name=f"{name} group")
    lesson = await create_lesson(db, group)
    h_admin, h_teacher, h_student = [await auth_headers(client, u) for u in (admin, teacher, student)]

    await client.post(
        "/api/Attendance/mark-bulk",
        json={"lessonId": str(lesson.id), "attendances": [{"studentId": str(student.id), "status": 1}]},
        headers=h_teacher,
    )
    due = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    assignment_id = (
        await client.post(
            "/api/Assignment/create-with-file",
            data={"groupId": str(group.id), "description": f"{name} homework", "dueDate": due},
            files={"file": ("task.pdf", PDF)},
            headers=h_teacher,
        )
    ).text
    draft = (
        await client.post(
            f"/api/Submission/assignment/{assignment_id}",
            data={"textContent": "answer"},
            files={"files": ("photo.jpg", JPEG)},
            headers=h_student,
        )
    ).json()
    await client.post(f"/api/Submission/{draft['id']}/submit", headers=h_student)
    material = (
        await client.post(
            "/api/Material",
            data={"title": f"{name} material"},
            files={"file": ("notes.pdf", PDF)},
            headers=h_teacher,
        )
    ).json()
    item = (
        await client.post(
            "/api/MarketItem", json={"name": f"{name} hoodie", "price": 1, "stockQuantity": 5}, headers=h_admin
        )
    ).json()
    return {
        "org": org.id,
        "teacher": teacher.id,
        "student": student.id,
        "group": group.id,
        "lesson": lesson.id,
        "assignment": assignment_id,
        "submission": draft["id"],
        "submission_file": draft["files"][0]["id"],
        "material": material["id"],
        "item": item["id"],
        "h_admin": h_admin,
    }


@pytest.fixture
async def centers(client, db):
    return await _center(client, db, "A"), await _center(client, db, "B")


def _names(response, key="name") -> set[str]:
    body = response.json()
    items = body["items"] if isinstance(body, dict) else body
    return {i[key] for i in items}


async def test_lists_contain_only_own_center(client, centers):
    a, _ = centers
    h = a["h_admin"]
    today = datetime.now(UTC).date().isoformat()

    assert _names(await client.post("/api/Group/get-groups", json={}, headers=h)) == {"A group"}
    lessons = await client.post(
        "/api/Lesson/by-schedule", json={"fromDate": "2000-01-01", "toDate": "2100-01-01"}, headers=h
    )
    assert {i["group"]["name"] for i in lessons.json()["items"]} == {"A group"}
    journal = await client.post("/api/Attendance/get-all-attendances", json={"dateTo": today}, headers=h)
    assert _names(journal, "studentName") == {"A student"}
    assert _names(await client.post("/api/Attendance/stats/groups", json={}, headers=h), "groupName") == {"A group"}
    assert _names(await client.post("/api/Assignment/get-assignments", json={}, headers=h), "description") == {
        "A homework"
    }
    assert _names(await client.get("/api/Material", headers=h), "title") == {"A material"}
    assert _names(await client.get(f"/api/MarketItem/organization/{a['org']}", headers=h)) == {"A hoodie"}


async def test_reading_other_center_by_id_is_not_found(client, centers):
    a, b = centers
    h = a["h_admin"]
    urls = [
        f"/api/Lesson/GetLessonById/{b['lesson']}",
        f"/api/Attendance/stats/groups/{b['group']}/details",
        f"/api/Assignment/{b['assignment']}",
        f"/api/Assignment/{b['assignment']}/download",
        f"/api/Submission/{b['submission']}",
        f"/api/Submission/file/{b['submission_file']}",
        f"/api/Submission/file/{b['submission_file']}/url",
        f"/api/Material/{b['material']}/download",
        f"/api/Material/{b['material']}/preview",
        f"/api/MarketItem/organization/{b['org']}",
        f"/api/Coin/{b['student']}/organization/{a['org']}",
        f"/api/Coin/{b['student']}/organization/{b['org']}",
        f"/api/Purchase/student/{b['student']}/organization/{a['org']}",
    ]
    for url in urls:
        response = await client.get(url, headers=h)
        assert response.status_code == 404, f"{url} -> {response.status_code}"


async def test_changing_other_center_is_not_found_and_changes_nothing(client, centers):
    a, b = centers
    h = a["h_admin"]
    requests = [
        (
            "POST",
            "/api/Attendance/mark-bulk",
            {"lessonId": str(b["lesson"]), "attendances": [{"studentId": str(b["student"]), "status": 2}]},
        ),
        ("POST", f"/api/Lesson/{b['lesson']}/cancel", {"reason": "x"}),
        ("PUT", f"/api/Assignment/{b['assignment']}", {"description": "hacked", "dueDate": "2030-01-01"}),
        ("DELETE", f"/api/Assignment/{b['assignment']}", None),
        ("POST", f"/api/Submission/{b['submission']}/grade", {"score": 0}),
        ("POST", f"/api/Submission/{b['submission']}/return", {"comment": "x"}),
        ("DELETE", f"/api/Material/{b['material']}", None),
        ("PUT", f"/api/Group/{b['group']}/students", {"studentIds": []}),
        ("POST", "/api/Group", {"name": "x", "subjectId": str(b["group"]), "teacherId": str(b["teacher"])}),
        ("POST", f"/api/Purchase/organization/{a['org']}", {"MarketItemId": b["item"], "studentId": str(b["student"])}),
        ("POST", f"/api/Purchase/organization/{b['org']}", {"MarketItemId": b["item"]}),
    ]
    for method, url, body in requests:
        response = await client.request(method, url, json=body, headers=h)
        assert response.status_code == 404, f"{method} {url} -> {response.status_code} {response.text}"

    # Center B sees its data untouched.
    hb = b["h_admin"]
    assignment = (await client.get(f"/api/Assignment/{b['assignment']}", headers=hb)).json()
    assert assignment["description"] == "B homework"
    assert assignment["studentSubmissions"][0]["submission"]["status"] == 1
    lesson = (await client.get(f"/api/Lesson/GetLessonById/{b['lesson']}", headers=hb)).json()
    assert lesson["students"][0]["attendanceStatus"] == 1
    assert (await client.get(f"/api/Material/{b['material']}/download", headers=hb)).status_code == 200
