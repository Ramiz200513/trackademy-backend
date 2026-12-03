import math
import uuid
from datetime import UTC, date, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict
from pydantic.alias_generators import to_camel

MAX_PAGE_SIZE = 1000


def _date_part(value: object) -> object:
    # The client sends either "2025-03-01" or "2025-03-01T00:00:00": only the date matters.
    return value[:10] if isinstance(value, str) else value


LooseDate = Annotated[date, BeforeValidator(_date_part)]


def _end_of_day(value: object) -> object:
    # "2025-03-01" as a deadline means the whole day, not midnight at its start.
    return f"{value}T23:59:59" if isinstance(value, str) and len(value.strip()) == 10 else value


def _assume_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


DueDate = Annotated[datetime, BeforeValidator(_end_of_day), AfterValidator(_assume_utc)]


class CamelModel(BaseModel):
    """Base schema: snake_case in Python, camelCase in JSON (the mobile client contract).

    populate_by_name lets tests and services build models with Python names,
    from_attributes lets a schema be created directly from an ORM object.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class PageRequest(CamelModel):
    page_number: int = 1
    page_size: int = 20

    def normalized(self) -> tuple[int, int]:
        """The client sends 0/0 for "give me everything": treat it as one big page."""
        size = self.page_size if self.page_size > 0 else MAX_PAGE_SIZE
        size = min(size, MAX_PAGE_SIZE)
        number = max(self.page_number, 1)
        return number, size


class Paged[T](CamelModel):
    items: list[T]
    total_count: int
    page_number: int
    page_size: int
    total_pages: int
    has_next_page: bool
    has_previous_page: bool

    @classmethod
    def build(cls, items: list[T], total: int, page_number: int, page_size: int) -> "Paged[T]":
        pages = math.ceil(total / page_size) if page_size else 0
        return cls(
            items=items,
            total_count=total,
            page_number=page_number,
            page_size=page_size,
            total_pages=pages,
            has_next_page=page_number < pages,
            has_previous_page=page_number > 1,
        )


class Ref(CamelModel):
    """{id, name}: how the client references groups, rooms, subjects and schedules."""

    id: uuid.UUID
    name: str


class MessageResponse(CamelModel):
    message: str
