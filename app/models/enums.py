"""Enum values are part of the API contract: the mobile client relies on these numbers."""

from enum import IntEnum, StrEnum


class Role(IntEnum):
    STUDENT = 1
    ADMINISTRATOR = 2
    TEACHER = 3

    @property
    def api_name(self) -> str:
        return {Role.STUDENT: "Student", Role.ADMINISTRATOR: "Administrator", Role.TEACHER: "Teacher"}[self]


class LessonStatus(StrEnum):
    PLANNED = "Planned"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class AttendanceStatus(IntEnum):
    ATTENDED = 1
    MISSED = 2
    LATE = 3
    EXCUSED = 4

    @property
    def title(self) -> str:
        return {
            AttendanceStatus.ATTENDED: "Присутствовал",
            AttendanceStatus.MISSED: "Отсутствовал",
            AttendanceStatus.LATE: "Опоздал",
            AttendanceStatus.EXCUSED: "Уважительная причина",
        }[self]


class SubmissionStatus(IntEnum):
    DRAFT = 0
    SUBMITTED = 1
    GRADED = 2
    RETURNED = 3

    @property
    def title(self) -> str:
        return {
            SubmissionStatus.DRAFT: "Черновик",
            SubmissionStatus.SUBMITTED: "На проверке",
            SubmissionStatus.GRADED: "Проверено",
            SubmissionStatus.RETURNED: "Возвращено на доработку",
        }[self]


class StudentAssignmentStatus(IntEnum):
    """Status of an assignment from the student's point of view (my-assignments)."""

    PENDING = 0
    SUBMITTED = 1
    GRADED = 2
    OVERDUE = 3


class PurchaseStatus(IntEnum):
    PENDING = 1
    COMPLETED = 2
    CANCELLED = 3

    @property
    def title(self) -> str:
        return {
            PurchaseStatus.PENDING: "В обработке",
            PurchaseStatus.COMPLETED: "Выдано",
            PurchaseStatus.CANCELLED: "Отменено",
        }[self]


class MarketItemType(IntEnum):
    PHYSICAL = 1
    DIGITAL = 2
    PRIVILEGE = 3


class CoinReason(StrEnum):
    ATTENDANCE = "attendance"
    ASSIGNMENT = "assignment"
    GRADE = "grade"
    MANUAL = "manual"
    PURCHASE = "purchase"
    REFUND = "refund"
