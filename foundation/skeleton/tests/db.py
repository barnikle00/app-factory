"""Database work from a plain test, cheaply: a suite makes hundreds of these calls.

A new event loop, engine and connection for each call cost 50 ms on a busy test server, most of it the
handshake. So one loop and one engine serve the whole run, for one database at a time.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import DatabaseSettings
from app.db.session import create_engine, create_session_factory

T = TypeVar("T")
Factory = async_sessionmaker[AsyncSession]
_open: dict[str, Any] = {}


def with_db(dsn: str, work: Callable[[Factory], Awaitable[T]]) -> T:
    """Run `work(factory)` against the database at `dsn`."""
    if _open.get("dsn") != dsn:
        close()
        runner = asyncio.Runner()
        engine = create_engine(DatabaseSettings(dsn=dsn))
        _open.update(dsn=dsn, runner=runner, engine=engine, factory=create_session_factory(engine))

    async def go() -> T:
        return await work(_open["factory"])

    return _open["runner"].run(go())


def close() -> None:
    """Let go of the database, so it can be dropped or its server stopped. Safe to call twice."""
    if not _open:
        return
    engine: AsyncEngine = _open["engine"]
    runner: asyncio.Runner = _open["runner"]
    _open.clear()
    runner.run(engine.dispose())
    runner.close()
