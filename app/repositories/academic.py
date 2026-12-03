from app.models import (
    Assignment,
    Attendance,
    Group,
    Lesson,
    MarketItem,
    Material,
    Purchase,
    Room,
    Schedule,
    StoredFile,
    Subject,
    Submission,
    User,
)
from app.repositories.base import TenantRepository


class UserRepository(TenantRepository[User]):
    model = User
    entity_name = "User"


class SubjectRepository(TenantRepository[Subject]):
    model = Subject
    entity_name = "Subject"


class RoomRepository(TenantRepository[Room]):
    model = Room
    entity_name = "Room"


class GroupRepository(TenantRepository[Group]):
    model = Group
    entity_name = "Group"


class ScheduleRepository(TenantRepository[Schedule]):
    model = Schedule
    entity_name = "Schedule"


class LessonRepository(TenantRepository[Lesson]):
    model = Lesson
    entity_name = "Lesson"


class AttendanceRepository(TenantRepository[Attendance]):
    model = Attendance
    entity_name = "Attendance"


class AssignmentRepository(TenantRepository[Assignment]):
    model = Assignment
    entity_name = "Assignment"


class SubmissionRepository(TenantRepository[Submission]):
    model = Submission
    entity_name = "Submission"


class FileRepository(TenantRepository[StoredFile]):
    model = StoredFile
    entity_name = "File"


class MaterialRepository(TenantRepository[Material]):
    model = Material
    entity_name = "Material"


class MarketItemRepository(TenantRepository[MarketItem]):
    model = MarketItem
    entity_name = "Market item"


class PurchaseRepository(TenantRepository[Purchase]):
    model = Purchase
    entity_name = "Purchase"
