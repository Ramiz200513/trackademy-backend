"""Authentication: login, refresh token rotation, registration by activation key or invite code."""

import uuid
from datetime import timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import Cache
from app.core.config import Settings
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError, TooManyRequestsError, UnauthorizedError
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.db.base import as_utc, utcnow
from app.models import ActivationKey, Organization, RefreshToken, User
from app.models.enums import Role
from app.schemas.auth import (
    JoinByInviteRequest,
    LoginRequest,
    LoginResponse,
    LoginUser,
    RegisterAdminRequest,
)


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings, cache: Cache) -> None:
        self.session = session
        self.settings = settings
        self.cache = cache

    # --- login -------------------------------------------------------------------------------------

    async def _rate_limit(self, key: str, limit: int, window_seconds: int) -> None:
        """Fixed-window counter in Redis: INCR + EXPIRE, shared by all API instances."""
        if await self.cache.incr(key, ttl_seconds=window_seconds) > limit:
            raise TooManyRequestsError("Too many attempts, try again later")

    async def login(self, data: LoginRequest, client_ip: str) -> LoginResponse:
        limit_key = f"login:{data.organization_id}:{data.login}:{client_ip}"
        await self._rate_limit(limit_key, self.settings.login_rate_limit, self.settings.login_rate_window_seconds)

        user = await self._active_user(User.organization_id == data.organization_id, User.login == data.login)
        # Always run bcrypt, even for an unknown login: equal timing does not reveal which logins exist.
        password_ok = await verify_password(data.password, user.password_hash if user else DUMMY_PASSWORD_HASH)
        if user is None or not password_ok:
            raise UnauthorizedError("Invalid login or password")

        await self.cache.delete(limit_key)
        return await self._issue_tokens(user, family_id=uuid.uuid4())

    # --- refresh token rotation ----------------------------------------------------------------------

    async def refresh(self, refresh_token: str) -> LoginResponse:
        stored = await self.session.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_token)).with_for_update()
        )
        now = utcnow()
        if stored is None or stored.revoked_at is not None or as_utc(stored.expires_at) <= now:
            raise UnauthorizedError("Invalid refresh token")

        if stored.used_at is not None:
            # A rotated token came back: someone else holds a copy. Kill the whole session family.
            await self._revoke_family(stored.family_id)
            await self.session.commit()
            raise UnauthorizedError("Refresh token reuse detected")

        stored.used_at = now
        user = await self._active_user(User.id == stored.user_id)
        if user is None:
            await self.session.commit()
            raise UnauthorizedError("User is not active")
        return await self._issue_tokens(user, family_id=stored.family_id)

    async def logout(self, refresh_token: str) -> None:
        stored = await self.session.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_token))
        )
        if stored is not None:
            await self._revoke_family(stored.family_id)
            await self.session.commit()

    async def change_password(self, user: User, current_password: str, new_password: str) -> None:
        if not await verify_password(current_password, user.password_hash):
            raise BadRequestError("Current password is incorrect")
        if current_password == new_password:
            raise BadRequestError("New password must differ from the current one")
        user.password_hash = await hash_password(new_password)
        # Log out every device: refresh tokens issued with the old password stop working.
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        await self.session.commit()

    # --- registration --------------------------------------------------------------------------------

    async def register_admin(self, data: RegisterAdminRequest, client_ip: str) -> LoginResponse:
        await self._registration_limit(client_ip)
        organization = await self._active_organization(Organization.id == data.organization_id)
        # FOR UPDATE: two concurrent requests with the same key cannot both create an administrator.
        key = await self.session.scalar(
            select(ActivationKey)
            .where(
                ActivationKey.key_hash == hash_token(data.activation_key.strip()),
                ActivationKey.organization_id == organization.id,
                ActivationKey.used_at.is_(None),
                or_(ActivationKey.expires_at.is_(None), ActivationKey.expires_at > utcnow()),
            )
            .with_for_update()
        )
        if key is None:
            raise BadRequestError("Invalid or already used activation key")

        user = await self._create_user(
            organization,
            data.login,
            data.password,
            data.full_name,
            Role.ADMINISTRATOR,
            phone=data.phone,
            birthday=data.birthday,
        )
        key.used_at = utcnow()
        key.used_by_id = user.id
        return await self._issue_tokens(user, family_id=uuid.uuid4())

    async def join_by_invite(self, data: JoinByInviteRequest, client_ip: str) -> LoginResponse:
        await self._registration_limit(client_ip)
        organization = await self._active_organization(
            Organization.invite_code == data.invite_code.strip().upper(), message="Invalid invite code"
        )
        user = await self._create_user(
            organization,
            data.login,
            data.password,
            data.full_name,
            Role.STUDENT,
            phone=data.phone,
            birthday=data.birthday,
        )
        return await self._issue_tokens(user, family_id=uuid.uuid4())

    async def _registration_limit(self, client_ip: str) -> None:
        # Counted for every attempt, successful or not: a key or invite code cannot be guessed by brute force.
        s = self.settings
        await self._rate_limit(f"register:{client_ip}", s.registration_rate_limit, s.registration_rate_window_seconds)

    # --- helpers -----------------------------------------------------------------------------------------

    async def _active_user(self, *criteria) -> User | None:
        return await self.session.scalar(
            select(User)
            .join(User.organization)
            .where(*criteria, User.is_deleted.is_(False), Organization.is_active.is_(True))
        )

    async def _active_organization(self, criterion, message: str = "Organization not found") -> Organization:
        organization = await self.session.scalar(
            select(Organization).where(criterion, Organization.is_active.is_(True))
        )
        if organization is None:
            raise NotFoundError(message)
        return organization

    async def _create_user(
        self, organization: Organization, login: str, password: str, full_name: str, role: Role, **extra
    ) -> User:
        exists = await self.session.scalar(
            select(User.id).where(User.organization_id == organization.id, User.login == login)
        )
        if exists is not None:
            raise ConflictError("Login is already taken")
        user = User(
            organization_id=organization.id,
            organization=organization,
            login=login,
            password_hash=await hash_password(password),
            full_name=full_name.strip(),
            role=role,
            **extra,
        )
        self.session.add(user)
        try:
            await self.session.flush()
        except IntegrityError as exc:  # a parallel registration took the login between check and insert
            raise ConflictError("Login is already taken") from exc
        return user

    async def _revoke_family(self, family_id: uuid.UUID) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )

    async def _issue_tokens(self, user: User, family_id: uuid.UUID) -> LoginResponse:
        refresh_token = generate_opaque_token()
        self.session.add(
            RefreshToken(
                user_id=user.id,
                family_id=family_id,
                token_hash=hash_token(refresh_token),
                expires_at=utcnow() + timedelta(days=self.settings.refresh_token_ttl_days),
            )
        )
        await self.session.commit()
        return LoginResponse(
            token=create_access_token(user.id, user.organization_id, Role(user.role), self.settings),
            refresh_token=refresh_token,
            user=LoginUser(
                id=user.id,
                login=user.login,
                full_name=user.full_name,
                role=Role(user.role).api_name,
                organization_id=user.organization_id,
            ),
        )
