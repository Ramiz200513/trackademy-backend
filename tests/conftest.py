"""Test app on a throwaway database.

SQLite by default (fast, no services needed). Set TEST_DATABASE_URL to a Postgres URL to run the same
suite against Postgres; tests marked `postgres` (row locks, real concurrency) only run there.
"""

import os

os.environ.setdefault("BCRYPT_ROUNDS", "4")  # must be set before app.core.security is imported

from collections.abc import AsyncIterator  # noqa: E402

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app import models  # noqa: F401
from app.core.config import Settings
from app.db.base import Base
from app.main import create_app

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
IS_POSTGRES = bool(TEST_DATABASE_URL and TEST_DATABASE_URL.startswith("postgresql"))


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "postgres: needs a real PostgreSQL (row locks, concurrency)")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if IS_POSTGRES:
        return
    skip = pytest.mark.skip(reason="set TEST_DATABASE_URL=postgresql+asyncpg://... to run")
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        app_env="test",
        database_url=TEST_DATABASE_URL or "sqlite+aiosqlite:///:memory:",
        redis_url=None,
        jwt_secret="test-secret-test-secret-test-secret-0000",
        storage_dir=tmp_path / "storage",
        max_upload_mb=1,
        login_rate_limit=5,
    )


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        async with application.state.db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


@pytest.fixture
async def db(app: FastAPI) -> AsyncIterator[AsyncSession]:
    async with app.state.db.sessionmaker() as session:
        yield session
