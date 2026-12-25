"""verified.py — where the tests run: the test server, or here only when no server is configured.

The server is played by a fake `ssh` that runs the remote half on this machine under a throwaway
root, with a stand-in `flock` (macOS has none). What is checked is what matters:
the run leaves the laptop when a server is set, secrets never travel, a pass and a failure come
back as they are, a change made during the run is not recorded, and with the server gone the run
is REFUSED — the laptop is never a fallback.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import importlib  # noqa: E402

verified = importlib.import_module("verified")

FAKE_SSH = """#!/bin/bash
while [ "$1" = "-o" ]; do shift 2; done
shift
exec bash -c "$*"
"""
FAKE_FLOCK = """#!/bin/bash
while [[ "$1" == -* ]]; do case "$1" in -E) shift 2;; *) shift;; esac; done
shift
exec "$@"
"""


def sh(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "laptop" / "app-one"
    (r / "app").mkdir(parents=True)
    sh(tmp_path, "init", "-q", str(r))
    sh(r, "config", "user.email", "test@example.com")
    sh(r, "config", "user.name", "Test")
    (r / ".gitignore").write_text(".env\n")
    (r / "app" / "main.py").write_text("VALUE = 1\n")
    (r / "app" / "gone.py").write_text("X = 1\n")
    sh(r, "add", "-A")
    sh(r, "commit", "-q", "-m", "start")
    (r / "app" / "gone.py").unlink()  # deleted here, still in the index: must not be sent
    (r / "app" / "new.py").write_text("Y = 1\n")  # untracked, not ignored: part of the tree
    (r / ".env").write_text("SECRET=1\n")  # ignored
    (r / ".env.local").write_text("SECRET=2\n")  # not ignored, still a secret
    (r / ".env.example").write_text("SECRET=\n")  # a template, fine to send
    (r / "bot.session").write_text("x")
    return r


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A config naming a «server» whose root is a folder here."""
    if os.name == "nt":
        pytest.skip("the stand-in server is this machine, and the server's half is written for Linux")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("ssh", FAKE_SSH), ("flock", FAKE_FLOCK)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    root = tmp_path / "server-root"
    root.mkdir()
    cfg = tmp_path / "test-server.json"
    cfg.write_text(json.dumps({"host": "tester@fake", "slots": 2, "root": str(root)}))
    monkeypatch.setenv("FACTORY_TEST_SERVER", str(cfg))
    monkeypatch.setenv("FACTORY_SSH", str(bin_dir / "ssh"))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return root


def run(repo: Path, *command: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / "verified.py"), str(repo), "--", *command],
                          capture_output=True, text=True)


def stamp(repo: Path) -> dict | None:
    p = repo / ".git" / "factory-verified"
    return json.loads(p.read_text()) if p.exists() else None


def test_no_config_runs_here_as_before(repo: Path) -> None:
    p = run(repo, sys.executable, "-c", "pass")
    assert p.returncode == 0, p.stderr
    assert stamp(repo)["where"] == "here"


def test_a_pass_on_the_server_is_recorded_and_secrets_stay_here(repo: Path, server: Path) -> None:
    p = run(repo, "sh", "-c", "test -f app/main.py && test -f app/new.py")
    assert p.returncode == 0, p.stdout + p.stderr
    s = stamp(repo)
    assert s["where"] == "server tester@fake"
    there = Path(str(server) + str(repo))
    assert (there / "app" / "main.py").read_text() == "VALUE = 1\n"
    assert (there / ".env.example").exists()
    for secret in (".env", ".env.local", "bot.session"):
        assert not (there / secret).exists(), secret
    assert not (there / "app" / "gone.py").exists()


def test_the_server_copy_follows_deletions(repo: Path, server: Path) -> None:
    assert run(repo, "true").returncode == 0
    (repo / "app" / "new.py").unlink()
    assert run(repo, "true").returncode == 0
    assert not (Path(str(server) + str(repo)) / "app" / "new.py").exists()


def test_a_failure_on_the_server_comes_back_and_nothing_is_recorded(repo: Path, server: Path) -> None:
    p = run(repo, "sh", "-c", "echo failing-test; exit 3")
    assert p.returncode == 3
    assert "failing-test" in p.stdout
    assert stamp(repo) is None


def test_a_change_here_during_the_server_run_is_not_recorded(repo: Path, server: Path) -> None:
    # The «server» is this machine, so the command can reach the laptop copy and change it mid-run.
    p = run(repo, "sh", "-c", f"echo 'VALUE = 9' > {repo}/app/main.py")
    assert p.returncode == 1
    assert "changed while the server was testing" in p.stderr
    assert stamp(repo) is None


def test_server_unreachable_is_refused_and_nothing_runs_here(repo: Path, server: Path, tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACTORY_SSH", "/usr/bin/false")
    marker = tmp_path / "ran-here"
    p = run(repo, sys.executable, "-c", f"open({str(marker)!r}, 'w')")
    assert p.returncode == 3
    assert "NOT RUN" in p.stderr and "not run on this laptop" in p.stderr
    assert not marker.exists()
    assert stamp(repo) is None


def test_a_trial_run_goes_to_the_server_and_records_nothing(repo: Path, server: Path) -> None:
    p = subprocess.run([sys.executable, str(SCRIPTS / "verified.py"), "--try", str(repo), "--", "true"],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "trial run on server" in p.stdout
    assert stamp(repo) is None
    assert Path(str(server) + str(repo)).exists()


def test_the_old_force_local_switch_does_nothing(repo: Path, server: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACTORY_TESTS_LOCAL", "1")
    assert run(repo, "true").returncode == 0
    assert stamp(repo)["where"].startswith("server")
    assert Path(str(server) + str(repo)).exists()


def test_a_local_server_with_root_slash_is_refused(repo: Path, server: Path, tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "danger.json"
    cfg.write_text(json.dumps({"host": "me@localhost"}))
    monkeypatch.setenv("FACTORY_TEST_SERVER", str(cfg))
    p = run(repo, "true")
    assert p.returncode == 2
    assert (repo / "app" / "main.py").exists()


@pytest.mark.parametrize(("path", "secret"), [
    (".env", True), ("deploy/.env.prod", True), ("deploy/config.env", True), ("prod.env", True),
    ("alembic/env.py", False), ("tools/devcheck/env.sh", False), (".env.example", False), ("x/bot.session", True),
    ("certs/site.pem", True), ("app/key.py", False), ("app/keys.py", False), ("id_ed25519", True),
    (".claude/settings.local.json", True), ("app/main.py", False),
])
def test_what_counts_as_a_secret(path: str, secret: bool) -> None:
    assert bool(verified.SECRET.search(path)) is secret
