"""_here.py — what is different on Windows. These run anywhere; a real Windows machine runs the rest."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import _here  # noqa: E402


def test_a_home_of_its_own_does_not_hide_the_test_server(tmp_path, monkeypatch):
    """A bot's shell had one: no lock saw the test server, and its tests would have run on the laptop."""
    monkeypatch.delenv("FACTORY_TEST_SERVER")
    own, real = tmp_path / "bot", tmp_path / "me"
    monkeypatch.setattr(Path, "home", lambda: own)
    assert _here.test_server_file(str(real)) == own / ".config/factory/test-server.json"  # none anywhere
    named = real / ".config/factory/test-server.json"
    named.parent.mkdir(parents=True)
    named.write_text("{}")
    assert _here.test_server_file(str(real)) == named


@pytest.mark.parametrize("script", ["bash-guard.py", "commit-gate.py", "verified.py", "factory-brief.py", "scaffold.py"])
def test_every_lock_asks_the_same_place(script):
    text = (SCRIPTS / script).read_text(encoding="utf-8")
    assert "test_server_file()" in text and "Path.home()" not in text


def test_a_windows_path_has_one_place_on_a_linux_server():
    assert _here.posix_path(PureWindowsPath(r"C:\work\shop")) == "/c/work/shop"
    assert _here.posix_path(PurePosixPath("/home/me/shop")) == "/home/me/shop"


def test_a_path_from_git_s_shell_is_read_as_a_windows_path():
    assert _here.local_path("/c/work/shop", windows=True) == "C:/work/shop"
    assert _here.local_path(r"C:\work\shop", windows=True) == r"C:\work\shop"
    assert _here.local_path("/c/work/shop", windows=False) == "/c/work/shop"


def test_a_verification_command_is_written_once():
    cmd = ["bash", "-c", ".venv/bin/python -m pytest && .venv/bin/ruff check ."]
    assert _here.windows_paths(cmd)[2] == ".venv/Scripts/python -m pytest && .venv/Scripts/ruff check ."
    if not _here.WINDOWS:
        assert _here.runnable(cmd, Path("/work")) == cmd


def test_a_file_another_program_has_open_is_waited_for():
    """Asking the loop how it is doing, at the moment it wrote its state, ended it on Windows (2026-12-26)."""
    tries = []

    def replace():
        tries.append(1)
        if len(tries) < 4:
            raise PermissionError("the other program has it open")
        return "done"

    assert _here.patiently(replace, windows=True) == "done"
    with pytest.raises(PermissionError):  # elsewhere it means what it says
        tries.clear()
        _here.patiently(replace, windows=False)


def test_the_lock_is_held_by_one_process_and_dropped_when_it_dies(tmp_path):
    code = (f"import os,sys,time; sys.path.insert(0, {str(SCRIPTS)!r}); import _here\n"
            f"fd = os.open({str(tmp_path / 'l')!r}, os.O_RDWR | os.O_CREAT); print(_here.lock(fd, wait=False), flush=True); time.sleep(60)")
    first = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert first.stdout.readline().strip() == "True"
    second = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert second.stdout.readline().strip() == "False"
    for p in (first, second):
        p.kill()
        p.wait()
    third = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert third.stdout.readline().strip() == "True"
    third.kill()
    third.wait()


def test_no_script_assumes_one_kind_of_machine():
    """What broke Windows once: a module that exists only on Unix, imported at the top of a script."""
    for f in SCRIPTS.glob("*.py"):
        for line in f.read_text(encoding="utf-8").splitlines():
            assert not line.startswith(("import fcntl", "import pwd", "import grp", "import resource", "import msvcrt")), f.name
