"""The plan of the phases: what may be built now, what side by side, and how a copy lands."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import _phases  # noqa: E402


def project(tmp_path: Path, register: str, **prompts: str) -> Path:
    (tmp_path / "_prompts").mkdir(parents=True, exist_ok=True)
    (tmp_path / "PROGRESS.md").write_text(register)
    for n, text in prompts.items():
        (tmp_path / "_prompts" / f"{n[1:]}-x.md").write_text(text)
    return tmp_path


def plan(needs="none", changes="app/x.py", adds="none", migration="no") -> str:
    return f"# Phase\n<plan>\ndepends on: {needs}\nchanges: {changes}\nadds to: {adds}\nmigration: {migration}\n</plan>\n"


REG = "- [x] 01 a\n- [ ] 02 b\n- [ ] 03 c\n- [ ] 04 d — real run: read-only\n"


def wave(p: Path, **k) -> list[int]:
    return [x.number for x in _phases.wave(_phases.read(p), **k)]


@pytest.mark.parametrize("two, three, together", [
    (plan("01", "app/a.py"), plan("01", "app/b.py"), True),
    (plan("01", "app/a.py"), plan("02", "app/b.py"), False),          # one needs the other
    (plan("01", "app/a.py"), plan("01", "app/a.py"), False),          # the same file
    (plan("01", "app/web/"), plan("01", "app/web/sale.html"), False),  # a folder and a file in it
    (plan("01", "app/web"), plan("01", "app/website.py"), True),      # a name that only begins alike
    (plan("01", "app/a.py", "app/core/config.py"), plan("01", "app/b.py", "app/core/config.py"), True),
    (plan("01", "app/a.py", "app/core/config.py"), plan("01", "app/core/config.py"), False),
    (plan("01", "app/a.py", migration="yes"), plan("01", "app/b.py", migration="yes"), False),
    (plan("01", "app/a.py"), "# Phase 3, written before there were plans\n", False),
    (plan("01", "app/a.py"), "<plan>\ndepends on: 01\nchanges: app/b.py\n</plan>\n", False),  # half a plan is none
])
def test_which_two_phases_go_together(tmp_path, two, three, together):
    p = project(tmp_path, REG, p02=two, p03=three, p04=plan("03"))
    assert wave(p) == ([2, 3] if together else [2])


def test_a_real_run_is_built_alone_and_the_wave_has_a_size(tmp_path):
    p = project(tmp_path, REG, p02=plan("01", "a"), p03=plan("01", "b"), p04=plan("01", "c"))
    assert wave(p, at_most=9) == [2, 3]
    assert wave(p, at_most=1) == [2]
    assert wave(p, held={2, 3}) == [4]


def test_without_plans_phases_go_one_after_the_other(tmp_path):
    p = project(tmp_path, REG)
    assert wave(p) == [2]
    assert wave(p, held={2}) == []  # what comes after may rest on it
    r = subprocess.run([sys.executable, str(SCRIPTS / "phase-plan.py"), str(p), "--check"], capture_output=True, text=True)
    assert r.returncode == 1 and "phase 2 has no usable <plan>" in r.stderr


def git(repo: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True).stdout


def tree(repo: Path, what: str, n: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / "phase-tree.py"), what, str(repo), n], capture_output=True, text=True)


@pytest.fixture
def app(tmp_path: Path) -> Path:
    outer = tmp_path / "work"
    repo = outer / "app"
    repo.mkdir(parents=True)
    git(outer, "init", "-q")
    git(repo, "init", "-q")
    for r in (repo,):
        git(r, "config", "user.name", "t"), git(r, "config", "user.email", "t@example.com")
    (repo / "routes.py").write_text("one\ntwo\nthree\nfour\nfive\nsix\nseven\n")
    git(repo, "add", "-A"), git(repo, "commit", "-qm", "start")
    return repo


def test_two_copies_land_one_after_the_other_and_nothing_is_lost(app):
    a, b = (Path(tree(app, "open", n).stdout.strip()) for n in ("07", "08"))
    assert a.name == "app-phase-07" and "app-phase" not in git(app.parent, "status", "--porcelain", "-uall")
    (a / "routes.py").write_text((a / "routes.py").read_text().replace("one\n", "one\nseven's line\n"))
    (a / "new7.py").write_text("7\n")
    (b / "routes.py").write_text((b / "routes.py").read_text().replace("seven\n", "seven\neight's line\n"))
    (b / "pic.bin").write_bytes(bytes(range(256)))

    assert tree(app, "close", "07").returncode == 1  # not landed: its work would be lost
    assert tree(app, "land", "07").returncode == 0
    assert tree(app, "land", "08").returncode == 1  # 07 is not committed yet
    assert tree(app, "close", "07").returncode == 1
    git(app, "commit", "-qm", "phase 07")
    assert tree(app, "close", "07").returncode == 0 and not a.exists()

    assert tree(app, "land", "08").returncode == 0
    text = (app / "routes.py").read_text()
    assert "seven's line" in text and "eight's line" in text and (app / "new7.py").exists()
    assert (app / "pic.bin").read_bytes() == bytes(range(256))


def test_the_same_line_changed_twice_is_named_and_the_project_is_left_as_it_was(app):
    a, b = (Path(tree(app, "open", n).stdout.strip()) for n in ("07", "08"))
    (a / "routes.py").write_text("one\nA\nthree\nfour\nfive\nsix\nseven\n")
    (b / "routes.py").write_text("one\nB\nthree\nfour\nfive\nsix\nseven\n")
    (b / "extra.py").write_text("b\n")
    tree(app, "land", "07"), git(app, "commit", "-qm", "phase 07")
    r = tree(app, "land", "08")
    assert r.returncode == 1 and "routes.py" in r.stderr
    assert git(app, "status", "--porcelain") == "" and "A" in (app / "routes.py").read_text() and not (app / "extra.py").exists()
    assert (b / "extra.py").exists()


def test_a_copy_is_not_made_from_a_project_with_uncommitted_work(app):
    (app / "routes.py").write_text("changed\n")
    assert tree(app, "open", "07").returncode == 1
