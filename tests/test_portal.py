import asyncio
import uuid
from datetime import UTC, datetime, time, timedelta

import pytest

from app.models import CoinTransaction
from app.models.enums import CoinReason, Role
from tests.factories import DEFAULT_PASSWORD, auth_headers, create_group, create_lesson, create_org, create_user, login

PDF = b"%PDF-1.7\n" + b"0" * 100


async def give_coins(db, student, amount: int) -> None:
    db.add(
        CoinTransaction(
            organization_id=student.organization_id,
            student_id=student.id,
            amount=amount,
            reason=CoinReason.MANUAL,
            reference=f"test:{uuid.uuid4()}",
        )
    )
    await db.commit()


async def _school(db):
    org = await create_org(db)
    admin = await create_user(db, org, Role.ADMINISTRATOR)
    teacher = await create_user(db, org, Role.TEACHER, full_name="Teacher")
    alice = await create_user(db, org, Role.STUDENT, full_name="Alice")
    bob = await create_user(db, org, Role.STUDENT, full_name="Bob")
    group_a = await create_group(db, org, teacher, [alice], name="A")
    group_b = await create_group(db, org, teacher, [bob], name="B")
    return org, admin, teacher, alice, bob, group_a, group_b


async def _upload(client, teacher, title, group=None, private=False):
    data = {"title": title, "isPrivate": str(private).lower()}
    if group:
        data["groupId"] = str(group.id)
    response = await client.post(
        "/api/Material", data=data, files={"file": (f"{title}.pdf", PDF)}, headers=await auth_headers(client, teacher)
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- materials -------------------------------------------------------------------------------------------


async def test_material_visibility(client, db):
    org, _, teacher, alice, bob, group_a, _ = await _school(db)
    await _upload(client, teacher, "for-a", group=group_a)
    await _upload(client, teacher, "everyone")
    await _upload(client, teacher, "draft", private=True)

    async def titles(user):
        response = await client.get(
            "/api/Material",
            params={"OrganizationId": str(org.id), "PageNumber": 1, "PageSize": 10},
            headers=await auth_headers(client, user),
        )
        return sorted(m["title"] for m in response.json()["items"])

    assert await titles(alice) == ["everyone", "for-a"]
    assert await titles(bob) == ["everyone"]
    assert await titles(teacher) == ["draft", "everyone", "for-a"]


async def test_material_download_preview_and_search(client, db):
    org, _, teacher, alice, bob, group_a, _ = await _school(db)
    material = await _upload(client, teacher, "Algebra notes", group=group_a)
    h = await auth_headers(client, alice)

    found = await client.get("/api/Material", params={"SearchTitle": "algebra"}, headers=h)
    assert found.json()["items"][0]["uploadedByName"] == "Teacher"
    assert found.json()["items"][0]["groupName"] == "A"

    download = await client.get(f"/api/Material/{material['id']}/download", headers=h)
    preview = await client.get(f"/api/Material/{material['id']}/preview", headers=h)
    assert download.content == PDF and download.headers["content-disposition"].startswith("attachment")
    assert preview.headers["content-disposition"].startswith("inline")

    hidden = await client.get(f"/api/Material/{material['id']}/download", headers=await auth_headers(client, bob))
    assert hidden.status_code == 404


# --- dashboards ------------------------------------------------------------------------------------------


async def test_teacher_dashboard(client, db, settings):
    _, _, teacher, alice, _, group_a, _ = await _school(db)
    today = settings.local_now().date()
    lesson = await create_lesson(db, group_a, day=today, start=time(0, 0))
    await create_lesson(db, group_a, day=today - timedelta(days=1))
    h = await auth_headers(client, teacher)
    await client.post(
        "/api/Attendance/mark-bulk",
        json={"lessonId": str(lesson.id), "attendances": [{"studentId": str(alice.id), "status": 1}]},
        headers=h,
    )

    body = (await client.get("/api/Dashboard/teacher", headers=h)).json()

    assert (body["totalGroups"], body["lessonsToday"], body["ungradedSubmissions"]) == (2, 1, 0)
    first = body["todaySchedule"][0]
    assert (first["startTime"], first["attendanceRate"], first["presentCount"], first["totalStudents"]) == (
        "00:00:00",
        100,
        1,
        1,
    )


async def test_student_dashboard_lists_active_assignments_in_client_format(client, db):
    _, _, teacher, alice, _, group_a, _ = await _school(db)
    due = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%d")
    await client.post(
        "/api/Assignment/create-with-file",
        data={"groupId": str(group_a.id), "description": "Essay", "dueDate": due},
        headers=await auth_headers(client, teacher),
    )

    body = (await client.get("/api/Dashboard/student", headers=await auth_headers(client, alice))).json()

    assert body["activeAssignments"] == 1
    assert body["activeAssignmentsList"][0]["status"] == "К выполнению"
    assert body["activeAssignmentsList"][0]["subjectName"] == "Math"


# --- market ----------------------------------------------------------------------------------------------


async def _item(client, admin, price=30, stock=2, max_per_student=1):
    response = await client.post(
        "/api/MarketItem",
        json={"name": "Hoodie", "price": price, "stockQuantity": stock, "maxPerStudent": max_per_student},
        headers=await auth_headers(client, admin),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_purchase_flow_limits_and_refund(client, db):
    org, admin, _, alice, _, _, _ = await _school(db)
    item = await _item(client, admin)
    h = await auth_headers(client, alice)
    buy_url = f"/api/Purchase/organization/{org.id}"
    body = {"MarketItemId": item["id"], "studentId": str(alice.id), "organizationId": str(org.id)}
    balance_url = f"/api/Coin/{alice.id}/organization/{org.id}"

    assert (await client.post(buy_url, json=body, headers=h)).status_code == 400  # no coins yet

    await give_coins(db, alice, 100)
    bought = await client.post(buy_url, json=body, headers=h)
    assert bought.status_code == 201, bought.text
    assert bought.json()["itemName"] == "Hoodie" and bought.json()["statusName"] == "В обработке"
    assert (await client.get(balance_url, headers=h)).json()["balance"] == 70

    assert (await client.post(buy_url, json=body, headers=h)).status_code == 409  # maxPerStudent = 1

    items = (await client.get(f"/api/MarketItem/organization/{org.id}", headers=h)).json()
    assert items[0]["stockQuantity"] == 1

    cancelled = await client.post(
        f"/api/Purchase/{bought.json()['id']}/cancel", headers=await auth_headers(client, admin)
    )
    assert cancelled.json()["status"] == 3
    assert (await client.get(balance_url, headers=h)).json()["balance"] == 100
    history = (await client.get(f"/api/Purchase/student/{alice.id}/organization/{org.id}", headers=h)).json()
    assert [p["statusName"] for p in history] == ["Отменено"]


async def test_market_respects_tenant_and_ownership(client, db):
    org, _, teacher, alice, bob, _, _ = await _school(db)
    other_org = await create_org(db, "Other")
    h = await auth_headers(client, alice)

    assert (await client.get(f"/api/MarketItem/organization/{other_org.id}", headers=h)).status_code == 404
    assert (await client.get(f"/api/Coin/{bob.id}/organization/{org.id}", headers=h)).status_code == 403
    as_teacher = await client.get(
        f"/api/Coin/{bob.id}/organization/{org.id}", headers=await auth_headers(client, teacher)
    )
    assert as_teacher.json() == {"studentId": str(bob.id), "organizationId": str(org.id), "balance": 0}


# --- profile ---------------------------------------------------------------------------------------------


async def test_update_password_logs_out_other_sessions(client, db):
    org = await create_org(db)
    user = await create_user(db, org)
    tokens = await login(client, user)
    h = {"Authorization": f"Bearer {tokens['token']}"}

    wrong = await client.put(
        "/api/User/update-password", json={"currentPassword": "nope", "newPassword": "NewPassword1"}, headers=h
    )
    assert wrong.status_code == 400

    ok = await client.put(
        "/api/User/update-password",
        json={"currentPassword": DEFAULT_PASSWORD, "newPassword": "NewPassword1"},
        headers=h,
    )
    assert ok.json() == {"message": "Password updated"}
    assert (await client.post("/api/Auth/refresh", json={"refreshToken": tokens["refreshToken"]})).status_code == 401
    assert (await login(client, user, password="NewPassword1"))["token"]


# --- concurrency (PostgreSQL) ----------------------------------------------------------------------------


@pytest.mark.postgres
async def test_concurrent_purchases_never_oversell_stock(client, db):
    """10 students hit "buy" at once for an item with 3 left: exactly 3 purchases, stock 0, no negative."""
    org = await create_org(db)
    admin = await create_user(db, org, Role.ADMINISTRATOR)
    students = [await create_user(db, org, Role.STUDENT) for _ in range(10)]
    for s in students:
        await give_coins(db, s, 100)
    item = await _item(client, admin, price=10, stock=3)
    headers = [await auth_headers(client, s) for s in students]

    responses = await asyncio.gather(
        *(
            client.post(f"/api/Purchase/organization/{org.id}", json={"MarketItemId": item["id"]}, headers=h)
            for h in headers
        )
    )

    assert sorted(r.status_code for r in responses) == [201] * 3 + [409] * 7
    items = (await client.get(f"/api/MarketItem/organization/{org.id}", headers=headers[0])).json()
    assert items[0]["stockQuantity"] == 0


@pytest.mark.postgres
async def test_concurrent_purchases_never_overspend_coins(client, db):
    """One student, 20 coins, 10 parallel purchases at 10 coins: two succeed, balance ends at exactly 0."""
    org = await create_org(db)
    admin = await create_user(db, org, Role.ADMINISTRATOR)
    alice = await create_user(db, org, Role.STUDENT)
    await give_coins(db, alice, 20)
    item = await _item(client, admin, price=10, stock=100, max_per_student=100)
    h = await auth_headers(client, alice)

    responses = await asyncio.gather(
        *(
            client.post(f"/api/Purchase/organization/{org.id}", json={"MarketItemId": item["id"]}, headers=h)
            for _ in range(10)
        )
    )

    assert sorted(r.status_code for r in responses) == [201] * 2 + [400] * 8
    balance = await client.get(f"/api/Coin/{alice.id}/organization/{org.id}", headers=h)
    assert balance.json()["balance"] == 0
