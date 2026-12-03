"""Who can see and change what inside one organization (the tenant filter is applied by repositories).

- Administrator: everything in the organization.
- Teacher: groups they teach and lessons they give (including substitutions).
- Student: groups they belong to.
"""

import uuid

from sqlalchemy import Select, and_, or_, select

from app.core.exceptions import ForbiddenError
from app.models import Assignment, Group, Lesson, Material, User, group_students
from app.models.enums import Role


def student_group_ids(student_id: uuid.UUID) -> Select:
    return select(group_students.c.group_id).where(group_students.c.student_id == student_id)


def teacher_group_ids(teacher_id: uuid.UUID) -> Select:
    return select(Group.id).where(Group.teacher_id == teacher_id)


def visible_groups(stmt: Select, user: User) -> Select:
    if user.role == Role.ADMINISTRATOR:
        return stmt
    if user.role == Role.TEACHER:
        return stmt.where(Group.teacher_id == user.id)
    return stmt.where(Group.id.in_(student_group_ids(user.id)))


def visible_lessons(stmt: Select, user: User) -> Select:
    if user.role == Role.ADMINISTRATOR:
        return stmt
    if user.role == Role.TEACHER:
        return stmt.where(or_(Lesson.teacher_id == user.id, Lesson.group_id.in_(teacher_group_ids(user.id))))
    return stmt.where(Lesson.group_id.in_(student_group_ids(user.id)))


def visible_assignments(stmt: Select, user: User) -> Select:
    if user.role == Role.ADMINISTRATOR:
        return stmt
    if user.role == Role.TEACHER:
        return stmt.where(Assignment.group_id.in_(teacher_group_ids(user.id)))
    return stmt.where(Assignment.group_id.in_(student_group_ids(user.id)))


def visible_materials(stmt: Select, user: User) -> Select:
    """Group materials go to the group; materials without a group go to everyone unless private.
    A private material without a group is a personal draft of its uploader."""
    if user.role == Role.ADMINISTRATOR:
        return stmt
    organization_wide = and_(Material.group_id.is_(None), Material.is_private.is_(False))
    if user.role == Role.TEACHER:
        return stmt.where(
            or_(
                Material.uploaded_by_id == user.id,
                Material.group_id.in_(teacher_group_ids(user.id)),
                organization_wide,
            )
        )
    return stmt.where(or_(Material.group_id.in_(student_group_ids(user.id)), organization_wide))


def ensure_teaches(user: User, *teacher_ids: uuid.UUID | None) -> None:
    """Only the group's teacher (or the substitute of this lesson) and administrators may grade/mark."""
    if user.role == Role.ADMINISTRATOR:
        return
    if user.role == Role.TEACHER and user.id in teacher_ids:
        return
    raise ForbiddenError("Only the teacher of this group can do this")
