"""busy.py — a notice of which project another session is working in, named at session start."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def busy(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / "busy.py"), *args], capture_output=True, text=True)


def brief(cwd: Path) -> str:
    p = subprocess.run([sys.executable, str(SCRIPTS / "factory-brief.py")], input=json.dumps({"cwd": str(cwd)}),
                       capture_output=True, text=True)
    return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""


def project(root: Path, name: str) -> Path:
    p = root / name
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    (p / ".factory").write_text("x\n")
    return p


def test_a_claim_is_named_at_session_start_until_it_is_released(tmp_path):
    app = project(tmp_path, "shop")
    project(tmp_path, "blog")
    assert busy("claim", str(app), "run-phases", "42-43").returncode == 0
    context = brief(tmp_path)
    assert "Busy in another session right now: shop — run-phases 42-43, since" in context
    assert "blog —" not in context
    status = subprocess.run(["git", "-C", str(app), "status", "--porcelain"], capture_output=True, text=True)
    assert "factory-busy" not in status.stdout  # lives in .git: never in a diff or a commit
    busy("release", str(app))
    assert "Busy in another session" not in brief(tmp_path)


def test_a_claim_left_by_a_dead_session_stops_counting(tmp_path):
    app = project(tmp_path, "shop")
    (app / ".git" / "factory-busy").write_text(json.dumps({"what": "old run", "since": time.time() - 9 * 3600}))
    assert "Busy in another session" not in brief(tmp_path)


def test_a_phase_built_in_a_copy_marks_its_project(tmp_path):
    p = project(tmp_path, "shop")
    git = ["git", "-C", str(p), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "start"], check=True)
    subprocess.run([*git, "worktree", "add", "-q", "--detach", str(tmp_path / "shop-phase-07")], check=True)
    assert busy("claim", str(tmp_path / "shop-phase-07"), "phase 07").returncode == 0
    assert "phase 07" in busy("status", str(p)).stdout
