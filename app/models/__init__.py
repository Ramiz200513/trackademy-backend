"""Importing this package registers every table on Base.metadata (needed by Alembic)."""

from app.models.academic import Group, Room, Subject, group_students
from app.models.assignment import Assignment, StoredFile, Submission
from app.models.attendance import Attendance
from app.models.gamification import CoinTransaction, MarketItem, Purchase
from app.models.material import Material
from app.models.organization import ActivationKey, Organization
from app.models.schedule import Lesson, Schedule
from app.models.user import RefreshToken, User

__all__ = [
    "ActivationKey",
    "Assignment",
    "Attendance",
    "CoinTransaction",
    "Group",
    "Lesson",
    "MarketItem",
    "Material",
    "Organization",
    "Purchase",
    "RefreshToken",
    "Room",
    "Schedule",
    "StoredFile",
    "Subject",
    "Submission",
    "User",
    "group_students",
]
