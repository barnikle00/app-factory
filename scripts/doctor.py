#!/usr/bin/env python3
"""Check this machine has what the factory's gates need, and say how to get what is missing.

    python3 scripts/doctor.py

Nothing here installs anything. A missing tool is reported with the command that fixes it, and a
check that cannot run is never reported as a pass.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _here import WINDOWS, git_bash  # noqa: E402
from _ruff import find_ruff  # noqa: E402


def has_bash() -> bool:
    if not WINDOWS:
        return shutil.which("bash") is not None
    try:
        return bool(git_bash())
    except OSError:
        return False


def database() -> bool:
    """Something the data tests can make a throwaway PostgreSQL on."""
    if os.environ.get("REALDB_ADMIN_URL"):
        return True
    if shutil.which("docker") is None:
        return False  # on Windows, Docker may be set to Windows containers, and PostgreSQL's is a Linux one
    return subprocess.run(["docker", "info", "--format", "{{.OSType}}"], capture_output=True, text=True).stdout.strip() == "linux"


# (name, ok, why it matters, how to fix, required for every project?)
CHECKS = [
    ("Python 3.11 or newer", sys.version_info >= (3, 11),
     "every gate script runs on it", "install Python 3.11+ (https://www.python.org/downloads/)", True),
    ("git", shutil.which("git") is not None,
     "the commit lock and the phase commits", "install git", True),
    ("ruff", find_ruff() is not None,
     "formats and lints every file a session writes in a factory project",
     "uv tool install ruff   (or: pipx install ruff)", True),
    ("bash", has_bash(), "the hooks and the verification commands run in it (on Windows: the one inside Git for Windows)",
     "Windows: install Git for Windows (https://git-scm.com); elsewhere install bash", True),
    ("uv", shutil.which("uv") is not None,
     "builds a new app's virtual environment from the starter kit",
     'powershell -c "irm https://astral.sh/uv/install.ps1 | iex"' if WINDOWS
     else "curl -LsSf https://astral.sh/uv/install.sh | sh", False),
    ("a PostgreSQL for tests (Docker running, or REALDB_ADMIN_URL)", database(),
     "a throwaway PostgreSQL for the tests that touch data (ADR: tested on the real thing)",
     "install and start Docker Desktop (with Linux containers) or the Docker engine; or, without Docker, set "
     "REALDB_ADMIN_URL to a PostgreSQL superuser's address: postgresql://postgres:<password>@127.0.0.1:5432/postgres", False),
    ("playwright", importlib.util.find_spec("playwright") is not None,
     "presses every button and measures contrast and phone layout in a real browser",
     "python3 -m pip install playwright && python3 -m playwright install chromium", False),
]


def ruff_note() -> str | None:
    exe = find_ruff()
    if not exe:
        return None
    out = subprocess.run([exe, "--version"], capture_output=True, text=True).stdout.strip()
    if out.startswith("ruff 0.16."):
        return None
    return (f"{out or 'ruff'} found; the factory's rules were written and tested against ruff 0.16.x. "
            "A much newer ruff may reject the config or flag more — if the hook complains about the config "
            "itself, install 0.16.x: uv tool install 'ruff==0.16.*'")


def main() -> int:
    missing_required = False
    for name, ok, why, fix, required in CHECKS:
        print(f"  {'OK     ' if ok else 'MISSING'}  {name}")
        if not ok:
            print(f"           needed for: {why}\n           fix: {fix}")
            missing_required |= required
    note = ruff_note()
    if note:
        print(f"  NOTE     {note}")
    print()
    if missing_required:
        print("Something every factory project needs is missing — see above.")
        return 1
    print("The always-on gates can run. Anything marked MISSING above only limits the checks that use it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
