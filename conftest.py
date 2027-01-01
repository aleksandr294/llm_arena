import os
from collections.abc import AsyncIterator, Iterator
from typing import TYPE_CHECKING, cast

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Table, select, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from tests.helpers import TEST_JWT_SECRET, make_settings

if TYPE_CHECKING:
    # Type-only: the panel and admin helpers must not load at suite start
    # (fastadmin reads its environment at import time).
    from components.core.config import SettingsSchema
    from tests.access import Actors
    from tests.admin.helpers import World
    from tests.admin.panel_process import Panel

# Some modules read settings at import (collection) time, before fixtures.
os.environ.setdefault("JWT_SECRET_KEY", TEST_JWT_SECRET)


# A test that uses any of these needs PostgreSQL or the broker, so it is
# an integration test. ``pytest -m "not integration"`` needs no services.
INTEGRATION_FIXTURES = frozenset(
    {"engine", "session_factory", "api", "actors", "world", "scratch_url"}
)
# Modules that open their own engine on ``DATABASE_URL`` must go through
# this helper (docs/testing.md), so importing it marks the module's tests.
DATABASE_URL_HELPER = "checked_database_url"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark tests that need a database or broker as ``integration``."""
    for item in items:
        # ``fixturenames`` is the transitive closure, so fixtures built on
        # these (``emails``, ``panel``) are covered too.
        names = getattr(item, "fixturenames", ())
        module = getattr(item, "module", None)
        if INTEGRATION_FIXTURES.intersection(names) or hasattr(
            module, DATABASE_URL_HELPER
        ):
            item.add_marker(pytest.mark.integration)


@pytest.fixture(autouse=True)
def _jwt_secret_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """``JWT_SECRET_KEY`` is a required setting, so every test that builds
    settings from the environment needs one."""
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)


@pytest.fixture(scope="session", autouse=True)
async def _worker_schema() -> AsyncIterator[str | None]:
    """The schema of this pytest-xdist worker in the test database.

    Each worker is a test group with its own schema, so groups never see or
    drop each other's tables. A serial run, or a run without
    ``DATABASE_URL`` (unit tests only), uses no schema. A leftover schema of
    an aborted run is replaced.
    """
    from tests.helpers import (
        SchemaRouting,
        checked_database_url,
        database_of,
        worker_schema,
    )

    schema = worker_schema()
    if schema is None or "DATABASE_URL" not in os.environ:
        yield None
        return
    url = checked_database_url()  # the guard: only a test database
    from sqlalchemy import text

    from components.core.database import create_engine

    # Opened before the routing below is installed (and not pooled with it),
    # so the DDL names the schema itself.
    admin = create_engine(url)
    drop = text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')  # name validated
    try:
        async with admin.begin() as conn:
            await conn.execute(drop)
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        routing = SchemaRouting(schema, database_of(url))
        routing.install()
        try:
            yield schema
        finally:
            routing.remove()
            async with admin.begin() as conn:
                await conn.execute(drop)
    finally:
        await admin.dispose()


@pytest.fixture
def scratch_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """URL of a freshly created scratch database (dropped afterwards), also
    exported as ``DATABASE_URL`` so Alembic's ``env.py`` migrates it."""
    import uuid

    from sqlalchemy import make_url

    from components.core import config as app_config
    from tests.helpers import checked_database_url
    from tests.migrations.helpers import admin_sql

    name = f"mig_{uuid.uuid4().hex[:12]}"
    admin_sql(f'CREATE DATABASE "{name}"')
    url = (
        make_url(checked_database_url())
        .set(database=name)
        .render_as_string(hide_password=False)
    )
    monkeypatch.setenv("DATABASE_URL", url)
    app_config.get_settings.cache_clear()
    yield url
    app_config.get_settings.cache_clear()
    monkeypatch.undo()
    admin_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def app() -> FastAPI:
    from api.app import create_app

    # Explicit settings so unit tests need no DATABASE_URL in the environment;
    # the placeholders are never connected to.
    return create_app(make_settings())


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http_client:
        yield http_client


@pytest.fixture
def settings() -> "SettingsSchema":
    """Settings with placeholder URLs; nothing connects to them."""
    return make_settings()


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    """Engine on ``DATABASE_URL`` with the complete schema, fresh per test.

    Only the tables of the component models are created and dropped (never
    ``Base.metadata`` as a whole, which also holds tables that test modules
    register for themselves). The URL must name a test database (see
    ``tests.helpers``), so a developer database is never dropped.
    """
    import components.auth.models
    import components.compressors.models
    import components.datasets.models
    import components.evaluation.models
    import components.experiments.models
    import components.mcp_servers.models
    import components.organizations.models
    import components.users.models  # noqa: F401
    from components.core.database import Base, create_engine
    from tests.helpers import checked_database_url

    # Only mappers of ``components.*`` (all seven model modules are imported
    # above) get created. A test that registers its own table must create
    # and drop it itself (see ``tests/core/test_session_scope.py``).
    tables = [
        cast(Table, mapper.local_table)
        for mapper in Base.registry.mappers
        if mapper.class_.__module__.startswith("components.")
    ]
    engine = create_engine(checked_database_url())
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all, tables=tables)
        await conn.run_sync(Base.metadata.create_all, tables=tables)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all, tables=tables)
    await engine.dispose()


@pytest.fixture
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """One session on the fresh test schema; rolled back afterwards."""
    async with session_factory() as session:
        yield session
        await session.rollback()


@pytest.fixture
def api(
    app: FastAPI,
    session_factory: async_sessionmaker[AsyncSession],
    settings: "SettingsSchema",
) -> None:
    """Point the app at the test database and settings."""
    from api.v1.utils import get_settings_dependency
    from components.core.database import get_session, session_scope

    async def session_override() -> AsyncIterator[AsyncSession]:
        async with session_scope(session_factory) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_settings_dependency] = lambda: settings


@pytest.fixture
async def actors(
    app: FastAPI,
    session_factory: async_sessionmaker[AsyncSession],
    api: None,
) -> AsyncIterator["Actors"]:
    """Users of every role against the test database, with the app wired to
    it (through ``api``)."""
    from tests.access import seed_actors

    result = await seed_actors(session_factory, app)
    yield result
    await result.aclose()


@pytest.fixture
async def world(
    session_factory: async_sessionmaker[AsyncSession],
) -> "World":
    """The seeded two-organization world (admin tests)."""
    from tests.admin.helpers import seed_world

    return await seed_world(session_factory)


@pytest.fixture
async def emails(
    session_factory: async_sessionmaker[AsyncSession], world: "World"
) -> dict[str, str]:
    """Sign-in emails by principal name; every user gets ``PASSWORD``."""
    from components.auth.security import hash_password
    from components.core.database import session_scope
    from components.users.models import User
    from tests.access import PASSWORD

    # ``session_scope`` commits on exit (the only place allowed to).
    async with session_scope(session_factory) as session:
        await session.execute(
            update(User).values(password_hash=await hash_password(PASSWORD))
        )
    async with session_factory() as session:
        rows = (await session.execute(select(User.id, User.email))).all()
    by_id = {row.id: row.email for row in rows}
    return {
        name: by_id[principal.user_id]
        for name, principal in world.principals.items()
    }


@pytest.fixture
def panel(emails: dict[str, str]) -> Iterator["Panel"]:
    """The panel mounted in a child process on the test database."""
    from tests.admin.panel_process import Panel

    running = Panel()
    yield running
    running.close()
