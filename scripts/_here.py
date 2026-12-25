"""What differs between machines, in one place: Windows keeps a venv's programs elsewhere, has two
different programs called bash, and locks files its own way."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path, PureWindowsPath

WINDOWS = os.name == "nt"


def venv_bin(project: Path) -> Path:
    return project / ".venv" / ("Scripts" if WINDOWS else "bin")


def git_bash() -> str:
    """Git's own bash. A plain `bash` on Windows may be WSL's, which is another machine with other files."""
    out = subprocess.run(["git", "--exec-path"], capture_output=True, text=True).stdout.strip()
    for folder in Path(out).parents:
        if (folder / "bin" / "bash.exe").is_file():
            return str(folder / "bin" / "bash.exe")
    raise FileNotFoundError("Git's bash was not found; install Git for Windows (https://git-scm.com)")


def runnable(command: list[str]) -> list[str]:
    """A project writes its verification command once, the macOS and Linux way; this makes it run here."""
    if not WINDOWS:
        return command
    command = windows_paths(command)
    if command[0] == "bash":
        return [git_bash(), *command[1:]]
    return [shutil.which(command[0]) or command[0], *command[1:]]


def windows_paths(command: list[str]) -> list[str]:
    return [part.replace(".venv/bin/", ".venv/Scripts/") for part in command]


def posix_path(path: Path | PureWindowsPath) -> str:
    """The path a Linux test server uses for a local one: C:\\work\\shop is /c/work/shop there."""
    return "/" + path.drive.rstrip(":").lower() + path.as_posix()[len(path.drive):] if path.drive else path.as_posix()


def local_path(text: str, windows: bool = WINDOWS) -> str:
    """The path a command names, as this machine's programs know it: Git's shell writes C:\\work as /c/work."""
    return re.sub(r"^/([A-Za-z])(?=/|$)", lambda m: m[1].upper() + ":", text) if windows else text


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
