"""What differs between machines, in one place: Windows keeps a venv's programs elsewhere, has two
different programs called bash, and locks files its own way."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import TypeVar

WINDOWS = os.name == "nt"
T = TypeVar("T")


def test_server_file(account_home: str | None = None) -> Path:
    """Where this machine names its test server (it may not exist). An agent's shell can have a HOME of its own;
    looking only there, a machine with a test server passes for one without, and the tests run on it."""
    if named := os.environ.get("FACTORY_TEST_SERVER"):
        return Path(named)
    homes = [Path.home()]
    if account_home is None and not WINDOWS:
        import pwd
        with contextlib.suppress(KeyError):  # a container's user may have no entry
            account_home = pwd.getpwuid(os.getuid()).pw_dir
    if account_home:
        homes.append(Path(account_home))
    files = [h / ".config/factory/test-server.json" for h in homes]
    return next((f for f in files if f.is_file()), files[0])


def venv_bin(project: Path) -> Path:
    return project / ".venv" / ("Scripts" if WINDOWS else "bin")


def git_bash() -> str:
    """Git's own bash. A plain `bash` on Windows may be WSL's, which is another machine with other files."""
    out = subprocess.run(["git", "--exec-path"], capture_output=True, text=True).stdout.strip()
    for folder in Path(out).parents:
        if (folder / "bin" / "bash.exe").is_file():
            return str(folder / "bin" / "bash.exe")
    raise FileNotFoundError("Git's bash was not found; install Git for Windows (https://git-scm.com)")


def patiently(act: Callable[[], T], windows: bool = WINDOWS) -> T:
    """Read or replace a file two programs share. Windows refuses while the other one has it open: a moment, not a fault."""
    for _ in range(200 if windows else 0):
        try:
            return act()
        except PermissionError:
            time.sleep(0.02)
    return act()


def runnable(command: list[str], folder: Path) -> list[str]:
    """A project writes its verification command once, the macOS and Linux way; this makes it run here, in `folder`."""
    if not WINDOWS:
        return command
    command = windows_paths(command)
    if command[0] == "bash":
        return [git_bash(), *command[1:]]
    program = command[0]
    if "/" in program:  # Windows looks for `.venv/Scripts/python` from here, not from the folder it will run in
        program = str(folder / program)
    return [shutil.which(program) or program, *command[1:]]


def windows_paths(command: list[str]) -> list[str]:
    return [part.replace(".venv/bin/", ".venv/Scripts/") for part in command]


def posix_path(path: Path | PureWindowsPath) -> str:
    """The path a Linux test server uses for a local one: C:\\work\\shop is /c/work/shop there."""
    return "/" + path.drive.rstrip(":").lower() + path.as_posix()[len(path.drive):] if path.drive else path.as_posix()


def local_path(text: str, windows: bool = WINDOWS) -> str:
    """The path a command names, as this machine's programs know it: Git's shell writes C:\\work as /c/work."""
    return re.sub(r"^/([A-Za-z])(?=/|$)", lambda m: m[1].upper() + ":", text) if windows else text


def memory_gb() -> float:
    """All the memory this machine has."""
    if not WINDOWS:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    import ctypes
    status = (ctypes.c_ulonglong * 8)(64)  # MEMORYSTATUSEX: its own length first, then the total, …
    ctypes.windll.kernel32.GlobalMemoryStatusEx(status)
    return status[1] / 2**30


def lock(fd: int, *, wait: bool) -> bool:
    """An exclusive lock the system drops when this process dies. False: someone else has it."""
    if not WINDOWS:
        import fcntl
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            return False
        return True
    import msvcrt
    while True:
        os.lseek(fd, 1 << 20, os.SEEK_SET)  # far past the holder's name: Windows forbids reading a locked byte
        try:
            msvcrt.locking(fd, msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
        except OSError:
            if not wait:
                return False
            continue  # LK_LOCK gives up after ten seconds; a test run is longer
        return True
