"""bash-guard.py — refuses the commands that reached into other sessions' work, passes the rest."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "bash-guard.py"


def run(command: str, cwd: Path, tool: str = "Bash") -> subprocess.CompletedProcess:
    payload = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd)}
    return subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(payload),
                          capture_output=True, text=True)


@pytest.mark.parametrize("command", [
    "docker volume prune -f",
    "docker system prune -a",
    "docker container prune",
    "docker rm -f $(docker ps -aq --filter name=realdb-)",
    "docker ps -q --filter name=realdb- | xargs docker rm -f",
    "docker compose -f docker-compose.dev.yml down -v",
    "docker-compose down --volumes",
    "pkill -f uvicorn",
    "sleep 1; killall python3",
    "ruff format .",
    "ruff format app",
    ".venv/bin/ruff format",
    "git commit --no-verify -m x",
])
def test_refused(command, tmp_path):
    (tmp_path / ".factory").write_text("x\n")
    (tmp_path / "app").mkdir()
    r = run(command, tmp_path)
    assert r.returncode == 2, (command, r.stderr)
    assert "refused" in r.stderr


@pytest.mark.parametrize("command", [
    "docker rm -f -v realdb-1a2b3c4d5e",
    "docker ps --filter name=realdb-",
    "docker compose -f docker-compose.dev.yml down",
    "kill 4242",
    "ruff format app/web/pages.py tests/test_pages.py",
    ".venv/bin/ruff format --check .",
    'git commit -m "Phase 42: first sign-in"',
    "git log --grep Co-Authored-By",
    "echo pkillers are not a command",
])
def test_passed(command, tmp_path):
    (tmp_path / ".factory").write_text("x\n")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "web").mkdir()
    (tmp_path / "app" / "web" / "pages.py").write_text("")
    r = run(command, tmp_path)
    assert r.returncode == 0, (command, r.stderr)


def with_local_rules(tmp_path: Path, rules: dict | None) -> Path:
    """The guard as a workspace would hold it: its own guard-local.json beside the script, or none."""
    copy = tmp_path / "factory" / "scripts" / "bash-guard.py"
    copy.parent.mkdir(parents=True)
    for f in (SCRIPT, SCRIPT.with_name("_here.py")):
        (copy.parent / f.name).write_text(f.read_text("utf-8"), "utf-8")
    if rules is not None:
        (copy.parent / "guard-local.json").write_text(json.dumps(rules), "utf-8")
    return copy


def run_copy(script: Path, command: str, cwd: Path) -> int:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}
    return subprocess.run([sys.executable, str(script)], input=json.dumps(payload),
                          capture_output=True, text=True).returncode


def test_a_project_the_factory_did_not_build_is_left_alone_unless_the_workspace_says_everywhere(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert run_copy(with_local_rules(tmp_path / "a", None), "pkill -f uvicorn", plain) == 0
    assert run_copy(with_local_rules(tmp_path / "b", {"everywhere": True}), "pkill -f uvicorn", plain) == 2


def test_the_trailer_rule_is_the_workspace_s_own_choice(tmp_path):
    (tmp_path / ".factory").write_text("x\n")
    commit = 'git commit -m "Phase 39\n\nCo-Authored-By: Someone <x@example.com>"'
    assert run_copy(with_local_rules(tmp_path / "a", None), commit, tmp_path) == 0
    assert run_copy(with_local_rules(tmp_path / "b", {"no_coauthor": "house rule."}), commit, tmp_path) == 2


@pytest.mark.parametrize("command, refused", [
    ("cd {app} && .venv/bin/python -m pytest -q", True),
    ("/x/scripts/verified.py {app} -- sh -c 'pytest -q'", False),
    ("ssh root@192.0.2.1 'cd {app} && pytest'", False),
    ("pip install pytest", False),
    ("cd {app} && python tests/verify_ledger.py", True),
    ("cd {app} && .venv/bin/python /x/scripts/split-tests.py", True),
    ("/x/scripts/verified.py {app} -- .venv/bin/python /x/scripts/split-tests.py", False),
    ("git diff scripts/split-tests.py", False),
    ("cd {other} && pytest", False),
])
def test_pytest_by_hand_is_refused_in_a_factory_project_when_a_test_server_is_set(command, refused, tmp_path, monkeypatch):
    app, other = tmp_path / "app", tmp_path / "other"
    app.mkdir(), other.mkdir()
    (app / ".factory").write_text("x\n")
    config = tmp_path / "test-server.json"
    config.write_text("{}")
    monkeypatch.setenv("FACTORY_TEST_SERVER", str(config))
    r = run(command.format(app=app, other=other), tmp_path)
    assert (r.returncode == 2) is refused, r.stderr


def test_a_command_given_to_powershell_is_read_too(tmp_path):
    (tmp_path / ".factory").write_text("x\n")
    assert run("docker system prune -a", tmp_path, "PowerShell").returncode == 2


@pytest.mark.skipif(os.name != "nt", reason="the way Git's shell writes a Windows path")
def test_a_path_as_git_s_shell_writes_it_is_found(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    (app / ".factory").write_text("x\n")
    (tmp_path / "test-server.json").write_text("{}")
    monkeypatch.setenv("FACTORY_TEST_SERVER", str(tmp_path / "test-server.json"))
    assert run(f"cd /{app.drive[0].lower()}{app.as_posix()[2:]} && pytest", tmp_path).returncode == 2


def test_pytest_is_free_where_no_test_server_is_set(tmp_path, monkeypatch):
    (tmp_path / ".factory").write_text("x\n")
    monkeypatch.setenv("FACTORY_TEST_SERVER", str(tmp_path / "none.json"))
    assert run("pytest tests/x.py", tmp_path).returncode == 0
