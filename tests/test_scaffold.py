"""build-spec step 0 — `scripts/scaffold.py` — run on a clean copy of the plugin.

Nobody runs it except a new project, so it can rot unseen — and did, when it was a block of shell in the
skill: the "generic design system" branch overwrote the kit's base template and never installed itself, and
no real app had taken that branch yet. This runs it for each way a project can start; its last step is the
project's own suite, lint and type check.

Slow (a virtualenv and a PostgreSQL container), so the full runs need uv and a running Docker.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_skeleton import needs_tools

ROOT = Path(__file__).resolve().parent.parent


def run(plugin: Path, project: Path, *more: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(plugin / "scripts" / "scaffold.py"), str(project), *more],
                          capture_output=True, text=True, timeout=900)


def scaffold(tmp_path: Path, *, profile: str, prototype: bool) -> Path:
    plugin = tmp_path / "plugin"        # a clean copy, as a stranger's machine would hold it
    shutil.copytree(ROOT, plugin, ignore=shutil.ignore_patterns(
        "__pycache__", ".pytest_cache", ".cache", ".venv", ".git"))
    project = tmp_path / "newapp"
    project.mkdir()
    if prototype:                        # a design that names its own prototype skips step 3
        (project / "DESIGN-V1.md").write_text("Reference implementation: `prototype/v1.html`\n")
    r = run(plugin, project, *(["--profile", profile] if profile else []))
    print(r.stdout[-6000:], r.stderr[-3000:])  # shown whole when this fails; inside the assert pytest cuts it short
    assert r.returncode == 0
    return project


@needs_tools
@pytest.mark.parametrize("profile,prototype", [
    ("", False), ("persian", False), ("", True), ("persian", True)],
    ids=["neutral+design-system", "persian+design-system", "neutral+own-prototype", "persian+own-prototype"])
def test_step_zero_lays_down_an_app_whose_own_verification_passes(tmp_path, profile, prototype):
    project = scaffold(tmp_path, profile=profile, prototype=prototype)
    assert (project / ".factory").is_file() and (project / "adr" / "0001-schema-changes-are-expand-contract.md").is_file()
    assert (project / "app" / "ds.py").is_file() is (not prototype)
    assert "factory-app" not in "".join(
        p.read_text(encoding="utf-8") for p in project.rglob("*.py") if ".venv" not in p.parts)
    # its last step ran pytest, ruff and pyrefly, and it fails when one of them does


def test_the_marker_the_lock_and_the_name_arrive(tmp_path):
    project = tmp_path / "shop"
    assert run(ROOT, project, "--no-check", "--name", "corner-shop").returncode == 0
    hooks = subprocess.run(["git", "-C", str(project), "config", "core.hooksPath"], capture_output=True, text=True).stdout.strip()
    assert Path(hooks) == ROOT / "githooks" and "corner-shop" in (project / "docker-compose.yml").read_text(encoding="utf-8")
    assert not (project / "README.md").exists() and (project / ".gitattributes").is_file()


def test_a_new_app_runs_no_test_where_a_test_server_is_configured(tmp_path, monkeypatch):
    project = tmp_path / "shop"
    assert run(ROOT, project, "--no-check").returncode == 0
    (project / "probe").mkdir()
    (project / "probe" / "test_probe.py").write_text("def test_it():\n    pass\n")
    def pytest_there() -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "pytest", "-q", "probe"], cwd=project, capture_output=True, text=True)

    assert pytest_there().returncode == 0  # no test server: free, as everywhere else
    server = tmp_path / "test-server.json"
    server.write_text("{}")
    monkeypatch.setenv("FACTORY_TEST_SERVER", str(server))
    r = pytest_there()
    assert r.returncode == 4 and "not a test location" in r.stdout + r.stderr


def test_step_zero_sends_its_proof_to_the_test_server(tmp_path, monkeypatch):
    server = tmp_path / "test-server.json"
    server.write_text('{"host": "nobody@192.0.2.1"}')
    monkeypatch.setenv("FACTORY_TEST_SERVER", str(server))
    monkeypatch.setenv("FACTORY_SSH", "false")  # it cannot be reached: nothing may run here instead
    r = run(ROOT, tmp_path / "shop")
    assert r.returncode == 3 and "NOT RUN" in r.stderr and not (tmp_path / "shop" / ".venv").exists()


def test_an_existing_app_is_refused_and_not_touched(tmp_path):
    (tmp_path / "requirements.txt").write_text("django\n")
    r = run(ROOT, tmp_path, "--no-check")
    assert r.returncode == 1 and [p.name for p in tmp_path.iterdir()] == ["requirements.txt"]
