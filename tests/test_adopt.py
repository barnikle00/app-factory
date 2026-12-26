"""adopt.py — an older project takes the commit lock and nothing else of the factory."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def sh(repo: Path, *a: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)


def run(script: str, *a: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / script), *a], capture_output=True, text=True)


@pytest.fixture
def old(tmp_path: Path) -> Path:
    r = tmp_path / "old"
    r.mkdir()
    sh(tmp_path, "init", "-q", str(r))
    sh(r, "config", "user.email", "t@example.com")
    sh(r, "config", "user.name", "t")
    (r / "PROGRESS.md").write_text("- [x] 01 a\n- [ ] 02 b\n")
    (r / "main.py").write_text("import os\n")  # an unused import: the factory's own rules would object
    sh(r, "add", "-A")
    sh(r, "commit", "-qm", "start")
    return r


def test_untested_code_is_refused_and_its_style_is_its_own(old):
    assert run("adopt.py", str(old), "--check").returncode == 1
    r = run("adopt.py", str(old))
    assert r.returncode == 0 and "lock: on" in r.stdout and "open phases: 02" in r.stdout and not (old / ".factory").exists()
    (old / "main.py").write_text("import os, sys\n")
    sh(old, "add", "-A")
    refused = sh(old, "commit", "-m", "x")
    assert refused.returncode != 0 and "never been recorded" in refused.stderr and "ruff" not in refused.stderr
    assert run("verified.py", str(old), "--", sys.executable, "-c", "pass").returncode == 0
    assert sh(old, "commit", "-m", "x").returncode == 0
    assert run("phase-check.py", str(old)).returncode == 0
    assert run("adopt.py", str(old), "--check").returncode == 0


def test_a_project_with_hooks_of_its_own_is_left_alone(old):
    (old / ".git/hooks/pre-push").write_text("#!/bin/sh\n")
    r = run("adopt.py", str(old))
    assert r.returncode == 1 and "pre-push" in r.stderr and not (old / ".factory-lock").exists()


def test_a_copy_is_brought_up_to_date_and_a_clash_stays_visible(old):
    def tree(what: str) -> subprocess.CompletedProcess:
        return run("phase-tree.py", what, str(old), "02")
    assert tree("open").returncode == 0
    copy = old.with_name("old-phase-02")
    (copy / "new.py").write_text("a = 1\n")
    (old / "other.py").write_text("b = 1\n")
    sh(old, "add", "-A")
    sh(old, "commit", "-qm", "other")
    r = tree("update")
    assert r.returncode == 0 and (copy / "other.py").is_file() and (copy / "new.py").read_text() == "a = 1\n"
    (copy / "main.py").write_text("ours = 1\n")
    (old / "main.py").write_text("theirs = 1\n")
    sh(old, "commit", "-qam", "clash")
    r = tree("update")
    assert r.returncode == 1 and "main.py" in r.stderr and "<<<<<<<" in (copy / "main.py").read_text()
    assert (copy / "new.py").is_file() and sh(old, "for-each-ref", "refs/factory/").stdout.count("phase-02") == 2


def test_an_open_phase_that_a_commit_names_is_pointed_at(old):
    (old / "b.txt").write_text("b\n")
    sh(old, "add", "-A")
    sh(old, "commit", "-qm", "Phase 02: b")
    assert "phase 02 is open here, and a commit names it" in run("adopt.py", str(old)).stdout


def test_a_copy_is_never_tested_by_testing_the_original(old):
    assert run("phase-tree.py", "open", str(old), "02").returncode == 0
    copy = old.with_name("old-phase-02")
    wrong = run("verified.py", "--try", str(copy), "--", "sh", "-c", f"cd {old.as_posix()} && true")
    assert wrong.returncode == 2 and "names the original" in wrong.stderr
    assert run("verified.py", "--try", str(copy), "--", "sh", "-c", f"cd {copy.as_posix()} && test -f main.py").returncode == 0
    assert run("verified.py", "--try", str(old), "--", "sh", "-c", f"cd {old.as_posix()} && true").returncode == 0
