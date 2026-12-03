from app.models.enums import Role
from tests.factories import (
    DEFAULT_PASSWORD,
    auth_headers,
    create_activation_key,
    create_org,
    create_user,
    login,
)


async def test_login_returns_tokens_and_role_name(client, db):
    org = await create_org(db)
    teacher = await create_user(db, org, Role.TEACHER, login="teacher", full_name="Иван Иванов")

    body = await login(client, teacher)

    assert body["token"] and body["refreshToken"]
    assert body["user"] == {
        "id": str(teacher.id),
        "login": "teacher",
        "fullName": "Иван Иванов",
        "role": "Teacher",
        "organizationId": str(org.id),
    }


async def test_login_is_case_insensitive_for_login(client, db):
    org = await create_org(db)
    await create_user(db, org, login="ivan")

    response = await client.post(
        "/api/Auth/login", json={"login": "  IVAN ", "password": DEFAULT_PASSWORD, "organizationId": str(org.id)}
    )

    assert response.status_code == 200


async def test_me_returns_profile_with_numeric_role(client, db):
    org = await create_org(db, "Alpha")
    admin = await create_user(db, org, Role.ADMINISTRATOR)

    response = await client.get("/api/Auth/me", headers=await auth_headers(client, admin))

    assert response.status_code == 200
    assert response.json()["role"] == 2
    assert response.json()["organizationName"] == "Alpha"


async def test_wrong_password_and_unknown_login_look_the_same(client, db):
    org = await create_org(db)
    user = await create_user(db, org)

    wrong = await client.post(
        "/api/Auth/login", json={"login": user.login, "password": "nope", "organizationId": str(org.id)}
    )
    unknown = await client.post(
        "/api/Auth/login", json={"login": "ghost", "password": "nope", "organizationId": str(org.id)}
    )

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_user_cannot_log_in_through_another_organization(client, db):
    org_a, org_b = await create_org(db, "A"), await create_org(db, "B")
    user = await create_user(db, org_a)

    response = await client.post(
        "/api/Auth/login", json={"login": user.login, "password": DEFAULT_PASSWORD, "organizationId": str(org_b.id)}
    )

    assert response.status_code == 401


async def test_login_rate_limit(client, db, settings):
    org = await create_org(db)
    user = await create_user(db, org)
    payload = {"login": user.login, "password": "wrong", "organizationId": str(org.id)}

    attempts = settings.login_rate_limit + 1
    codes = [(await client.post("/api/Auth/login", json=payload)).status_code for _ in range(attempts)]

    assert codes[:-1] == [401] * settings.login_rate_limit
    assert codes[-1] == 429


async def test_missing_or_garbage_token_is_rejected(client):
    assert (await client.get("/api/Auth/me")).status_code == 401
    response = await client.get("/api/Auth/me", headers={"Authorization": "Bearer garbage"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_deleted_user_token_stops_working(client, db):
    org = await create_org(db)
    user = await create_user(db, org)
    headers = await auth_headers(client, user)

    user.is_deleted = True
    await db.commit()

    assert (await client.get("/api/Auth/me", headers=headers)).status_code == 401


async def test_refresh_rotates_token_and_detects_reuse(client, db):
    org = await create_org(db)
    user = await create_user(db, org)
    first = await login(client, user)

    rotated = await client.post("/api/Auth/refresh", json={"refreshToken": first["refreshToken"]})
    assert rotated.status_code == 200
    second = rotated.json()
    assert second["refreshToken"] != first["refreshToken"]

    # The old token is replayed (e.g. stolen): rejected, and the whole family is revoked.
    replay = await client.post("/api/Auth/refresh", json={"refreshToken": first["refreshToken"]})
    assert replay.status_code == 401
    after_replay = await client.post("/api/Auth/refresh", json={"refreshToken": second["refreshToken"]})
    assert after_replay.status_code == 401


async def test_logout_revokes_refresh_token(client, db):
    org = await create_org(db)
    user = await create_user(db, org)
    tokens = await login(client, user)

    assert (await client.post("/api/Auth/logout", json={"refreshToken": tokens["refreshToken"]})).status_code == 204
    assert (await client.post("/api/Auth/refresh", json={"refreshToken": tokens["refreshToken"]})).status_code == 401


def _register_payload(org_id, key, login="owner"):
    return {
        "fullName": "Owner",
        "login": login,
        "password": "Password123",
        "phone": "+77000000000",
        "birthday": "14.05.1990",
        "organizationId": str(org_id),
        "activationKey": key,
    }


async def test_register_admin_with_one_time_activation_key(client, db):
    org = await create_org(db)
    key = await create_activation_key(db, org)

    first = await client.post("/api/auth/register-admin", json=_register_payload(org.id, key))
    assert first.status_code == 201
    assert first.json()["user"]["role"] == "Administrator"

    reused = await client.post("/api/auth/register-admin", json=_register_payload(org.id, key, login="other"))
    assert reused.status_code == 400


async def test_activation_key_of_another_organization_is_rejected(client, db):
    org_a, org_b = await create_org(db, "A"), await create_org(db, "B")
    key_of_a = await create_activation_key(db, org_a)

    response = await client.post("/api/auth/register-admin", json=_register_payload(org_b.id, key_of_a))

    assert response.status_code == 400


async def test_register_validates_birthday(client, db):
    org = await create_org(db)
    key = await create_activation_key(db, org)
    payload = _register_payload(org.id, key) | {"birthday": "not a date"}

    response = await client.post("/api/auth/register-admin", json=payload)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "birthday"


async def test_student_joins_with_invite_code_and_login_must_be_unique(client, db):
    org = await create_org(db)
    payload = {"inviteCode": org.invite_code.lower(), "fullName": "Student", "login": "stud", "password": "Password123"}

    joined = await client.post("/api/auth/join", json=payload)
    assert joined.status_code == 201
    assert joined.json()["user"]["role"] == "Student"
    assert joined.json()["user"]["organizationId"] == str(org.id)

    duplicate = await client.post("/api/auth/join", json=payload)
    assert duplicate.status_code == 409


async def test_organizations_list_is_public(client, db):
    await create_org(db, "Beta")
    await create_org(db, "Alpha")

    response = await client.get("/api/Organization")

    assert [o["name"] for o in response.json()] == ["Alpha", "Beta"]


async def test_expired_activation_key_is_rejected(client, db):
    from datetime import timedelta

    from sqlalchemy import update

    from app.db.base import utcnow
    from app.models import ActivationKey

    org = await create_org(db)
    key = await create_activation_key(db, org)
    await db.execute(update(ActivationKey).values(expires_at=utcnow() - timedelta(minutes=1)))
    await db.commit()

    response = await client.post("/api/auth/register-admin", json=_register_payload(org.id, key))

    assert response.status_code == 400


async def test_registration_is_rate_limited_against_code_guessing(client, db, settings):
    org = await create_org(db)
    payload = {"inviteCode": "WRONG123", "fullName": "X", "login": "guess", "password": "Password123"}

    codes = [
        (await client.post("/api/auth/join", json=payload)).status_code
        for _ in range(settings.registration_rate_limit + 1)
    ]

    assert codes[:-1] == [404] * settings.registration_rate_limit
    assert codes[-1] == 429
    # The limit is per IP and shared by both registration endpoints.
    key = await create_activation_key(db, org)
    assert (await client.post("/api/auth/register-admin", json=_register_payload(org.id, key))).status_code == 429
