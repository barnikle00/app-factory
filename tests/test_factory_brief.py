"""factory-brief.py — said at session start, or not said at all.

The factory must not make other work heavier. This brief appears only when a project under the
session's directory actually carries the marker, and it names those projects so a session cannot
apply the rules to the wrong one.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "factory-brief.py"


def run(cwd: Path) -> tuple[int, str]:
    p = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps({"cwd": str(cwd)}),
                       capture_output=True, text=True)
    return p.returncode, p.stdout


def test_it_says_nothing_when_no_project_is_under_the_factory(tmp_path):
    (tmp_path / "some-bot").mkdir()
    code, out = run(tmp_path)
    assert code == 0 and out.strip() == ""


def test_it_names_the_factory_projects_and_the_gates(tmp_path):
    (tmp_path / "new-app").mkdir()
    (tmp_path / "new-app" / ".factory").write_text("x\n")
    (tmp_path / "old-bot").mkdir()
    code, out = run(tmp_path)
    assert code == 0
    context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert "new-app" in context and "old-bot" not in context
    assert "verified.py" in context and "final-check" in context
    assert len(context.splitlines()) <= 14, "a session-start brief must stay small"


def test_it_works_from_inside_the_project_too(tmp_path):
    (tmp_path / ".factory").write_text("x\n")
    code, out = run(tmp_path)
    assert code == 0 and tmp_path.name in json.loads(out)["hookSpecificOutput"]["additionalContext"]


def test_it_names_a_project_whose_realdb_copy_is_older_than_the_factory_s(tmp_path):
    """A project owns its copy after step 0; the 2026-10-24 disk fix reaches it only when a session
    copies it, so the brief keeps naming the stale copy until then — and only that one."""
    source = SCRIPT.parent.parent / "foundation" / "tooling" / "realdb.py"
    for name, text in (("old-app", "# the leaking version\n"), ("new-app", "# a comment of its own\n" + source.read_text("utf-8"))):
        (tmp_path / name / "tests").mkdir(parents=True)
        (tmp_path / name / ".factory").write_text("x\n")
        (tmp_path / name / "tests" / "realdb.py").write_text(text, "utf-8")
    context = json.loads(run(tmp_path)[1])["hookSpecificOutput"]["additionalContext"]
    assert "Out of date with the factory: old-app/tests/realdb.py —" in context
    assert "new-app/tests/realdb.py" not in context


def test_it_names_a_project_whose_git_runs_no_commit_lock(tmp_path):
    """Only build-spec wires core.hooksPath, from 2026-10-24; an app built before it had
    none and two of its phases were committed with no lock. The brief names such a project until it is wired."""
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    (hooks / "pre-commit").write_text("#!/bin/sh\n")
    for name in ("loose-app", "locked-app"):
        (tmp_path / name).mkdir()
        (tmp_path / name / ".factory").write_text("x\n")
        subprocess.run(["git", "init", "-q", str(tmp_path / name)], check=True)
    subprocess.run(["git", "-C", str(tmp_path / "locked-app"), "config", "core.hooksPath", str(hooks)], check=True)
    context = json.loads(run(tmp_path)[1])["hookSpecificOutput"]["additionalContext"]
    assert "No git-level commit lock in loose-app. A commit" in context
    assert "locked-app" not in context.split("No git-level commit lock in")[1]
