import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, Field

from app.schemas.common import CamelModel


def _normalize_login(value: str) -> str:
    return value.strip().lower()


def _parse_birthday(value: object) -> object:
    """The mobile form sends free text: accept ISO (2001-05-14), 14.05.2001 or an empty string."""
    if not isinstance(value, str):
        return value
    value = value.strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, "%d.%m.%Y").date()
    except ValueError:
        return value  # let pydantic try ISO and report a proper validation error


Login = Annotated[str, AfterValidator(_normalize_login), Field(min_length=3, max_length=100)]
NewPassword = Annotated[str, Field(min_length=8, max_length=72)]
Birthday = Annotated[date | None, BeforeValidator(_parse_birthday)]


class LoginRequest(CamelModel):
    login: Login
    password: str = Field(min_length=1, max_length=128)
    organization_id: uuid.UUID


class RefreshRequest(CamelModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class LoginUser(CamelModel):
    id: uuid.UUID
    login: str
    full_name: str
    role: str  # "Student" / "Administrator" / "Teacher": the client parses the name here
    organization_id: uuid.UUID


class LoginResponse(CamelModel):
    token: str
    refresh_token: str
    user: LoginUser


class UserProfile(CamelModel):
    id: uuid.UUID
    login: str
    full_name: str
    role: int  # numeric here: /me is mapped by a different DTO on the client
    organization_id: uuid.UUID
    organization_name: str
    has_accepted_terms: bool


class RegisterAdminRequest(CamelModel):
    full_name: str = Field(min_length=1, max_length=200)
    login: Login
    password: NewPassword
    phone: str | None = Field(default=None, max_length=32)
    birthday: Birthday = None
    organization_id: uuid.UUID
    activation_key: str = Field(min_length=1, max_length=128)


class JoinByInviteRequest(CamelModel):
    invite_code: str = Field(min_length=4, max_length=16)
    full_name: str = Field(min_length=1, max_length=200)
    login: Login
    password: NewPassword
    phone: str | None = Field(default=None, max_length=32)
    birthday: Birthday = None


class OrganizationShort(CamelModel):
    id: uuid.UUID
    name: str
