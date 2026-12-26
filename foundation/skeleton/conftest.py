"""A machine that has a test server is not a test location: pytest stops here, whoever starts it.

`verified.py <project> -- <command>` runs the tests on that server, `verified.py --try <project> -- pytest
tests/test_x.py` a single one. Where no test server is configured, and on the server itself, this does nothing.
"""

import contextlib
import os
from pathlib import Path

import pytest


def server_file() -> Path | None:
    """An agent's shell can have a HOME of its own, so the account's real home counts too."""
    if named := os.environ.get("FACTORY_TEST_SERVER"):
        return Path(named)
    homes = [Path.home()]
    if os.name != "nt":
        import pwd

        with contextlib.suppress(KeyError):  # a container's user may have no entry
            homes.append(Path(pwd.getpwuid(os.getuid()).pw_dir))
    return next((f for h in homes if (f := h / ".config/factory/test-server.json").is_file()), None)


def pytest_sessionstart(session: pytest.Session) -> None:
    server = server_file()
    if server is not None and server.is_file():
        pytest.exit(
            f"This machine is not a test location: {server} names a test server. Run the tests there: "
            "verified.py <project> -- <command>  (--try for a single test).",
            returncode=4,
        )
