import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import CoinTransaction
from app.models.enums import Role
from tests.factories import auth_headers, create_group, create_org, create_user

PDF = b"%PDF-1.7\n" + b"0" * 200
JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF" + b"1" * 200
EXE = b"MZ\x90\x00" + b"\x00" * 200


async def _setup(db):
    org = await create_org(db)
    teacher = await create_user(db, org, Role.TEACHER, full_name="Teacher")
    alice = await create_user(db, org, Role.STUDENT, full_name="Alice")
    bob = await create_user(db, org, Role.STUDENT, full_name="Bob")
    group = await create_group(db, org, teacher, [alice, bob])
    return org, teacher, alice, bob, group


def _due(days: int) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


async def _create_assignment(client, teacher, group, days=3, file=None) -> str:
    files = {"file": file} if file else None
    response = await client.post(
        "/api/Assignment/create-with-file",
        data={"groupId": str(group.id), "description": "Solve 1-10", "dueDate": _due(days)},
        files=files,
        headers=await auth_headers(client, teacher),
    )
    assert response.status_code == 201, response.text
    return response.text


def _stored_files(settings) -> list:
    return [p for p in settings.storage_dir.rglob("*") if p.is_file()]


async def _coins(db, student) -> int:
    return await db.scalar(
        select(func.coalesce(func.sum(CoinTransaction.amount), 0)).where(CoinTransaction.student_id == student.id)
    )


async def _draft_and_submit(client, headers, assignment_id, text="My answer"):
    draft = await client.post(
        f"/api/Submission/assignment/{assignment_id}",
        data={"textContent": text},
        files={"files": ("photo.jpg", JPEG, "image/jpeg")},
        headers=headers,
    )
    assert draft.status_code == 200, draft.text
    return draft.json(), await client.post(f"/api/Submission/{draft.json()['id']}/submit", headers=headers)


async def test_teacher_creates_assignment_with_attachment(client, db):
    _, teacher, alice, _, group = await _setup(db)

    assignment_id = await _create_assignment(client, teacher, group, file=("Задание 1.pdf", PDF))
    assert '"' not in assignment_id  # plain text body, not a JSON string

    h = await auth_headers(client, alice)
    detail = (await client.get(f"/api/Assignment/{assignment_id}", headers=h)).json()
    assert detail["hasAttachment"] and detail["attachmentName"] == "Задание 1.pdf"
    assert detail["attachmentSize"] == len(PDF) and detail["subjectName"] == "Math"

    download = await client.get(f"/api/Assignment/{assignment_id}/download", headers=h)
    assert download.content == PDF
    assert download.headers["content-type"] == "application/pdf"
    assert "filename*=UTF-8''" in download.headers["content-disposition"]


async def test_file_type_is_checked_by_content_not_by_name(client, db, settings):
    _, teacher, _, _, group = await _setup(db)

    response = await client.post(
        "/api/Assignment/create-with-file",
        data={"groupId": str(group.id), "description": "x", "dueDate": _due(1)},
        files={"file": ("homework.pdf", EXE, "application/pdf")},
        headers=await auth_headers(client, teacher),
    )

    assert response.status_code == 415
    assert _stored_files(settings) == []


async def test_upload_size_limit_leaves_no_files(client, db, settings):
    _, teacher, _, _, group = await _setup(db)
    too_big = b"%PDF-" + b"0" * (settings.max_upload_bytes + 1)

    response = await client.post(
        "/api/Assignment/create-with-file",
        data={"groupId": str(group.id), "description": "x", "dueDate": _due(1)},
        files={"file": ("big.pdf", too_big)},
        headers=await auth_headers(client, teacher),
    )

    assert response.status_code == 400
    assert _stored_files(settings) == []


async def test_only_teacher_of_the_group_creates_assignments(client, db):
    org, _, alice, _, group = await _setup(db)
    other_teacher = await create_user(db, org, Role.TEACHER)
    payload = {"groupId": str(group.id), "description": "x", "dueDate": _due(1)}

    as_other = await client.post(
        "/api/Assignment/create-with-file", data=payload, headers=await auth_headers(client, other_teacher)
    )
    as_student = await client.post(
        "/api/Assignment/create-with-file", data=payload, headers=await auth_headers(client, alice)
    )

    assert as_other.status_code == 403
    assert as_student.status_code == 403


async def test_submit_on_time_awards_coins_once(client, db, settings):
    _, teacher, alice, _, group = await _setup(db)
    assignment_id = await _create_assignment(client, teacher, group, days=3)
    h_alice, h_teacher = await auth_headers(client, alice), await auth_headers(client, teacher)

    draft, submitted = await _draft_and_submit(client, h_alice, assignment_id)
    assert draft["status"] == 0 and draft["files"][0]["isImage"]
    assert draft["files"][0]["downloadUrl"] == f"api/Submission/file/{draft['files'][0]['id']}"
    assert submitted.status_code == 200
    assert submitted.json()["status"] == 1 and submitted.json()["coinsAwarded"] == settings.coins_for_on_time_submission

    # Double tap on "Submit": rejected, no second award.
    assert (await client.post(f"/api/Submission/{draft['id']}/submit", headers=h_alice)).status_code == 409

    # Returned for rework and submitted again: still on time, but this submission was already paid.
    returned = await client.post(
        f"/api/Submission/{draft['id']}/return", json={"comment": "Add steps"}, headers=h_teacher
    )
    assert returned.json()["status"] == 3
    _, resubmitted = await _draft_and_submit(client, h_alice, assignment_id, text="With steps")
    assert resubmitted.json()["coinsAwarded"] == 0
    assert await _coins(db, alice) == settings.coins_for_on_time_submission

    graded = await client.post(
        f"/api/Submission/{draft['id']}/grade", json={"score": 95, "comment": "Great"}, headers=h_teacher
    )
    assert graded.json()["score"] == 95 and graded.json()["statusName"] == "Проверено"

    mine = (await client.post("/api/Assignment/my-assignments", json={"organizationId": "x"}, headers=h_alice)).json()
    assert [(i["status"], i["score"]) for i in mine["graded"]] == [(2, 95)]


async def test_late_submission_gets_no_coins_and_is_overdue(client, db):
    _, teacher, alice, _, group = await _setup(db)
    assignment_id = await _create_assignment(client, teacher, group, days=-1)
    h = await auth_headers(client, alice)

    mine = (await client.post("/api/Assignment/my-assignments", json={}, headers=h)).json()
    assert [i["assignmentId"] for i in mine["overdue"]] == [assignment_id]

    _, submitted = await _draft_and_submit(client, h, assignment_id)
    assert submitted.json()["coinsAwarded"] == 0
    assert await _coins(db, alice) == 0


async def test_teacher_sees_submissions_but_not_drafts_and_student_sees_only_own(client, db):
    _, teacher, alice, bob, group = await _setup(db)
    assignment_id = await _create_assignment(client, teacher, group)
    await _draft_and_submit(client, await auth_headers(client, alice), assignment_id)
    await client.post(  # Bob only saved a draft
        f"/api/Submission/assignment/{assignment_id}",
        data={"textContent": "wip"},
        headers=await auth_headers(client, bob),
    )

    as_teacher = (
        await client.post("/api/Assignment/get-assignments", json={}, headers=await auth_headers(client, teacher))
    ).json()
    rows = {r["studentName"]: r["submission"] for r in as_teacher["items"][0]["studentSubmissions"]}
    assert rows["Alice"]["status"] == 1 and rows["Bob"] is None

    as_bob = (await client.get(f"/api/Assignment/{assignment_id}", headers=await auth_headers(client, bob))).json()
    assert [r["studentName"] for r in as_bob["studentSubmissions"]] == ["Bob"]
    assert as_bob["studentSubmissions"][0]["submission"]["status"] == 0


async def test_submission_files_are_private(client, db):
    org, teacher, alice, bob, group = await _setup(db)
    other_teacher = await create_user(db, org, Role.TEACHER)
    assignment_id = await _create_assignment(client, teacher, group)
    draft, _ = await _draft_and_submit(client, await auth_headers(client, alice), assignment_id)
    file_url = f"/api/Submission/file/{draft['files'][0]['id']}"

    assert (await client.get(file_url, headers=await auth_headers(client, alice))).content == JPEG
    assert (await client.get(file_url, headers=await auth_headers(client, teacher))).status_code == 200
    assert (await client.get(file_url, headers=await auth_headers(client, bob))).status_code == 404
    assert (await client.get(file_url, headers=await auth_headers(client, other_teacher))).status_code == 404

    direct = (await client.get(f"{file_url}/url", headers=await auth_headers(client, teacher))).json()
    assert direct == {"url": file_url.removeprefix("/"), "expiresIn": None}  # local storage: API path


async def test_student_outside_group_cannot_submit(client, db):
    org, teacher, _, _, group = await _setup(db)
    stranger = await create_user(db, org, Role.STUDENT)
    assignment_id = await _create_assignment(client, teacher, group)

    response = await client.post(
        f"/api/Submission/assignment/{assignment_id}",
        data={"textContent": "hi"},
        headers=await auth_headers(client, stranger),
    )

    assert response.status_code == 403


async def test_deleting_assignment_removes_its_files(client, db, settings):
    _, teacher, alice, _, group = await _setup(db)
    assignment_id = await _create_assignment(client, teacher, group, file=("task.pdf", PDF))
    await _draft_and_submit(client, await auth_headers(client, alice), assignment_id)
    assert len(_stored_files(settings)) == 2

    response = await client.delete(f"/api/Assignment/{assignment_id}", headers=await auth_headers(client, teacher))

    assert response.status_code == 204
    assert _stored_files(settings) == []


@pytest.mark.postgres
async def test_concurrent_submit_awards_coins_exactly_once(client, db, settings):
    """10 parallel "Submit" requests: one wins, the rest see the locked, already submitted row."""
    _, teacher, alice, _, group = await _setup(db)
    assignment_id = await _create_assignment(client, teacher, group)
    h = await auth_headers(client, alice)
    draft = (
        await client.post(f"/api/Submission/assignment/{assignment_id}", data={"textContent": "x"}, headers=h)
    ).json()

    responses = await asyncio.gather(
        *(client.post(f"/api/Submission/{draft['id']}/submit", headers=h) for _ in range(10))
    )

    assert sorted(r.status_code for r in responses) == [200] + [409] * 9
    assert await db.scalar(select(func.count()).select_from(CoinTransaction)) == 1
    assert await _coins(db, alice) == settings.coins_for_on_time_submission
