"""Passwords, JWT access tokens and opaque refresh tokens."""

import hashlib
import os
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from anyio import to_thread

from app.core.config import Settings
from app.core.exceptions import BadRequestError, UnauthorizedError
from app.models.enums import Role

# bcrypt silently ignores everything after 72 bytes: reject such passwords instead.
BCRYPT_MAX_BYTES = 72
ACCESS_TOKEN_TYPE = "access"
# Cost factor 12 (~0.2s per hash) in production; the test suite lowers it via the environment.
BCRYPT_ROUNDS = int(os.getenv("BCRYPT_ROUNDS", "12"))


def _hash_sync(password: str) -> str:
    raw = password.encode()
    if len(raw) > BCRYPT_MAX_BYTES:
        raise BadRequestError("Password is too long")
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode()


def _verify_sync(password: str, password_hash: str) -> bool:
    raw = password.encode()
    if len(raw) > BCRYPT_MAX_BYTES:
        return False
    try:
        return bcrypt.checkpw(raw, password_hash.encode())
    except ValueError:  # malformed hash in the DB
        return False


# bcrypt takes ~0.2s of CPU on purpose; run it in a worker thread so the event loop keeps serving requests.
async def hash_password(password: str) -> str:
    return await to_thread.run_sync(_hash_sync, password)


async def verify_password(password: str, password_hash: str) -> bool:
    return await to_thread.run_sync(_verify_sync, password, password_hash)


# A real hash to compare against when the login does not exist, so response time does not reveal valid logins.
DUMMY_PASSWORD_HASH = _hash_sync("timing-attack-dummy")


@dataclass(frozen=True, slots=True)
class AccessClaims:
    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: Role


def create_access_token(user_id: uuid.UUID, organization_id: uuid.UUID, role: Role, settings: Settings) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "org": str(organization_id),
        "role": int(role),
        "type": ACCESS_TOKEN_TYPE,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_ttl_minutes),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> AccessClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],  # pinned: never trust the "alg" header
            options={"require": ["sub", "org", "exp", "type"]},
        )
        if payload["type"] != ACCESS_TOKEN_TYPE:
            raise UnauthorizedError("Invalid token type")
        return AccessClaims(
            user_id=uuid.UUID(payload["sub"]),
            organization_id=uuid.UUID(payload["org"]),
            role=Role(payload["role"]),
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Token expired") from exc
    except (jwt.InvalidTokenError, ValueError, KeyError) as exc:
        raise UnauthorizedError("Invalid token") from exc


def generate_opaque_token() -> str:
    """Random token for refresh tokens and activation keys (~384 bits of entropy)."""
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    """SHA-256 is enough here: the token is random, so there is nothing to brute-force."""
    return hashlib.sha256(token.encode()).hexdigest()
