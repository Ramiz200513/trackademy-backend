"""Helpers that put data straight into the database and log users in through the real API."""

import uuid
from datetime import date, time

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, hash_token
from app.models import ActivationKey, Group, Lesson, Organization, Subject, User
from app.models.enums import Role

DEFAULT_PASSWORD = "Password123"


async def create_org(db: AsyncSession, name: str = "Center") -> Organization:
    org = Organization(name=name)
    db.add(org)
    await db.commit()
    return org


async def create_user(
    db: AsyncSession,
    org: Organization,
    role: Role = Role.STUDENT,
    login: str | None = None,
    full_name: str = "Test User",
    password: str = DEFAULT_PASSWORD,
) -> User:
    user = User(
        organization_id=org.id,
        login=login or f"user-{uuid.uuid4().hex[:8]}",
        password_hash=await hash_password(password),
        full_name=full_name,
        role=role,
    )
    db.add(user)
    await db.commit()
    return user


async def create_activation_key(db: AsyncSession, org: Organization, raw_key: str = "KEY-1234-5678") -> str:
    db.add(ActivationKey(organization_id=org.id, key_hash=hash_token(raw_key)))
    await db.commit()
    return raw_key


async def login(client: AsyncClient, user: User, password: str = DEFAULT_PASSWORD) -> dict:
    response = await client.post(
        "/api/Auth/login",
        json={"login": user.login, "password": password, "organizationId": str(user.organization_id)},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def auth_headers(client: AsyncClient, user: User) -> dict[str, str]:
    tokens = await login(client, user)
    return {"Authorization": f"Bearer {tokens['token']}"}


async def create_group(
    db: AsyncSession, org: Organization, teacher: User, students: list[User] = (), name: str = "Group A"
) -> Group:
    subject = Subject(organization_id=org.id, name="Math")
    db.add(subject)
    await db.flush()
    group = Group(organization_id=org.id, name=name, code="G-1", subject_id=subject.id, teacher_id=teacher.id)
    group.students = list(students)
    db.add(group)
    await db.commit()
    return group


async def create_lesson(
    db: AsyncSession, group: Group, day: date | None = None, start: time = time(10, 0), teacher: User | None = None
) -> Lesson:
    lesson = Lesson(
        organization_id=group.organization_id,
        group_id=group.id,
        subject_id=group.subject_id,
        teacher_id=(teacher.id if teacher else group.teacher_id),
        date=day or date.today(),
        start_time=start,
        end_time=time(start.hour + 1, start.minute),
    )
    db.add(lesson)
    await db.commit()
    return lesson
