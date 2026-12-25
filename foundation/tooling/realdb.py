"""A real, throwaway PostgreSQL for every test that touches data.

Copied into a new factory project as `tests/realdb.py` by build-spec step 0, and registered in
`tests/conftest.py` with one line:

    from tests.realdb import realdb_url  # noqa: F401 — a pytest fixture

A test that takes `realdb_url` gets the address of an empty PostgreSQL started for this test run
and removed after it. The project's own fixture builds on it — run the migrations, open the
engine — so the data code is tested against the database it will run on.

WHY. the first factory app tested all of its data code against fake connections, and shipped two bugs no
fake can have. A table listing asked about a name without its schema: PostgreSQL resolved it
against the search path, the query died on the real database, and a working
connection was reported as «unreachable». And two processes creating the same person at once lost
a race: the loser rolled back everything its unit of work had written, twice in the first two
hours, silently. A fake has no search path and cannot race. A real database has both.

It needs Docker — or, on a machine without Docker (a cloud build session), a PostgreSQL already
running there: set `REALDB_ADMIN_URL` to a superuser address on it and each run creates its own
empty database and drops it afterwards. With neither it
FAILS — it never skips — because a data suite that quietly did not run is the exact thing this file
exists to end.

THE DISK (2026-10-24). The postgres image declares its data folder a volume, so every run used to
leave an unnamed Docker volume behind: `docker rm -f` removes the container, not its volume. By
2026-10-22 there were 312 of them, about 50 GB; a laptop's disk filled and a build attempt was lost.
The data folder is now memory (`--tmpfs`), so no volume is ever made, and the container is removed
with `-v` as well. A run killed before its cleanup leaves a running container; the next run removes
ours that are older than STALE_HOURS — by our label only, never anyone else's container.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import Iterator

import pytest

IMAGE = os.environ.get("REALDB_IMAGE", "postgres:17-alpine")
# A suite opens hundreds of connections, and proving a password 4,096 times over for each one is half their
# cost (50 ms → 26 ms, 2026-12-25). One round still refuses a wrong password. PostgreSQL 16 and newer.
CHEAP_PASSWORDS = (
    [] if "REALDB_IMAGE" in os.environ else ["-e", "POSTGRES_INITDB_ARGS=-c scram_iterations=1"]
)
READY_SECONDS = 60
LABEL = "factory.realdb"
STALE_HOURS = 6
DATA_DIR = "/var/lib/postgresql/data"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _remove_stale() -> None:
    """Our own containers from runs that were killed before their cleanup."""
    listed = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            f"label={LABEL}",
            "--format",
            f'{{{{.Names}}}} {{{{.Label "{LABEL}.started"}}}}',
        ],
        capture_output=True,
        text=True,
    )
    cutoff = time.time() - STALE_HOURS * 3600
    for line in listed.stdout.splitlines():
        name, _, started = line.partition(" ")
        if started.isdigit() and int(started) < cutoff:
            subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True)


def _from_running_server(admin_url: str) -> Iterator[str]:
    """A throwaway database on an already-running PostgreSQL (no Docker)."""
    import asyncio

    import asyncpg

    name = f"realdb_{uuid.uuid4().hex[:10]}"
    base, _, _ = admin_url.rpartition("/")

    async def run(sql: str) -> None:
        conn = await asyncpg.connect(admin_url, timeout=10)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    try:
        asyncio.run(run(f'CREATE DATABASE "{name}"'))
    except Exception as e:  # any failure here means the data tests cannot run
        pytest.fail(f"realdb: could not create a database through REALDB_ADMIN_URL: {e}")
    try:
        yield f"{base}/{name}"
    finally:
        asyncio.run(run(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


@pytest.fixture(scope="session")
def realdb_url() -> Iterator[str]:
    admin_url = os.environ.get("REALDB_ADMIN_URL")
    if admin_url:
        yield from _from_running_server(admin_url)
        return
    if shutil.which("docker") is None:
        pytest.fail(
            "realdb: Docker is not installed or not on PATH, and REALDB_ADMIN_URL is not set. "
            "The data tests did not run — this is a failure, not a skip."
        )
    _remove_stale()
    name, port = f"realdb-{uuid.uuid4().hex[:10]}", _free_port()
    # A throwaway container's password: it guards an empty database on 127.0.0.1 for one test run.
    started = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            name,
            "--label",
            LABEL,
            "--label",
            f"{LABEL}.started={int(time.time())}",
            "--label",
            f"{LABEL}.run={os.environ.get('REALDB_RUN_ID', '')}",
            "--tmpfs",
            DATA_DIR,
            "-e",
            "POSTGRES_PASSWORD=realdb",
            "-e",
            "POSTGRES_DB=app",
            *CHEAP_PASSWORDS,
            "-p",
            f"127.0.0.1:{port}:5432",
            IMAGE,
        ],
        capture_output=True,
        text=True,
    )
    if started.returncode != 0:
        pytest.fail(f"realdb: could not start {IMAGE}: {started.stderr.strip()[:300]}")
    try:
        # Ask over TCP, not the socket: during first start PostgreSQL runs a temporary server on the
        # socket only, answers «ready», and then shuts down — a socket check passes too early.
        deadline = time.monotonic() + READY_SECONDS
        while (
            subprocess.run(
                [
                    "docker",
                    "exec",
                    name,
                    "pg_isready",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "postgres",
                    "-d",
                    "app",
                ],
                capture_output=True,
            ).returncode
            != 0
        ):
            if time.monotonic() > deadline:
                pytest.fail(f"realdb: PostgreSQL was not ready after {READY_SECONDS} s")
            time.sleep(0.3)
        yield f"postgresql://postgres:realdb@127.0.0.1:{port}/app"
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True)
