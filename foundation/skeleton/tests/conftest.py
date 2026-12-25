"""Fixtures every suite builds on. Pages and rules need no database; data code gets a real one.

`realdb_url` is a throwaway PostgreSQL per test run (tests/realdb.py — needs Docker, and fails
rather than skips without it). `migrated_url` is that database with every migration applied, shared by
the whole run. `fresh_url` is one of the test's own, empty, copied ready-made in a moment: take it when
a test needs to be alone with its data, and never run the migrations again for that.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import asyncpg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import (
    AuthSettings,
    DatabaseSettings,
    DisplaySettings,
    ObservabilitySettings,
    OutsideSettings,
    Settings,
    TimingSettings,
    WebSettings,
)
from app.web.app import create_app
from tests import db
from tests.realdb import realdb_url

ROOT = Path(__file__).resolve().parent.parent


def make_settings(dsn: str | None = None) -> Settings:
    return Settings(
        database=DatabaseSettings(**({"dsn": dsn} if dsn else {})),
        web=WebSettings(readiness_check_timeout_seconds=2.0),
        # Signs nothing outside a test run; the real key is an environment variable on the server.
        auth=AuthSettings(
            session_signing_key="tests-only-key-signing-nothing-real",
            session_cookie_secure=False,
            password_hash_memory_cost_kib=8_192,
            password_hash_time_cost_count=1,
        ),
        observability=ObservabilitySettings(log_as_json=False),
        outside=OutsideSettings(),
        display=DisplaySettings(),
        timing=TimingSettings(),
    )


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def panel(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(panel: FastAPI) -> Iterator[TestClient]:
    with TestClient(panel, follow_redirects=False) as opened:
        yield opened


def migrate(url: str) -> str:
    """`alembic upgrade head` on the database at `url`; its address as the app writes it."""
    dsn = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    done = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env={**os.environ, "DB_DSN": dsn},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    return dsn


@pytest.fixture(scope="session")
def migrated_url(realdb_url: str) -> Iterator[str]:
    """The real database with every migration applied, as the app's async address."""
    yield migrate(realdb_url)
    db.close()


def on_server(url: str, sql: str) -> None:
    async def go() -> None:
        conn = await asyncpg.connect(url)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    asyncio.run(go())


@pytest.fixture(scope="session")
def template_name(realdb_url: str) -> Iterator[str]:
    """A migrated database nobody works in: PostgreSQL copies it for every `fresh_url`."""
    name = f"template_{uuid.uuid4().hex}"  # its own: on a PostgreSQL that stays, another run may be beside this one
    on_server(realdb_url, f'CREATE DATABASE "{name}"')
    migrate(realdb_url.rsplit("/", 1)[0] + f"/{name}")
    yield name
    on_server(realdb_url, f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def fresh_url(realdb_url: str, template_name: str) -> Iterator[str]:
    name = f"fresh_{uuid.uuid4().hex}"
    on_server(realdb_url, f'CREATE DATABASE "{name}" TEMPLATE "{template_name}"')
    server = realdb_url.replace("postgresql://", "postgresql+asyncpg://", 1).rsplit("/", 1)[0]
    yield f"{server}/{name}"
    db.close()
    on_server(realdb_url, f'DROP DATABASE "{name}" WITH (FORCE)')
