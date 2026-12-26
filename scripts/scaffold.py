#!/usr/bin/env python3
"""Lay a new app down from the starter kit, and prove it arrived: `build-spec` step 0.

    scaffold.py <project> [--name shop] [--profile persian] [--no-check]

<project> is an empty folder, or one that holds only the design. The same command on macOS, Linux and
Windows. A folder that is already an app is refused: nothing from the kit is ever put on existing code.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _here import test_server_file, venv_bin  # noqa: E402

FOUNDATION = ROOT / "foundation"
KIT = FOUNDATION / "skeleton"
LEFTOVERS = shutil.ignore_patterns("README.md", ".venv", "__pycache__", ".*_cache")
PROFILES = sorted(p.name for p in (FOUNDATION / "profiles").iterdir() if p.is_dir())


def lay_down(project: Path, name: str, profile: str | None) -> None:
    project.mkdir(parents=True, exist_ok=True)
    # The marker first: every hook checks for it, so the gates are on for every file that follows.
    (project / ".factory").write_text(f"factory project — scaffolded {dt.date.today()} from the app-factory plugin\n", "utf-8")

    # The kit: settings, database, sign-in, health, jobs, the outside-write guard, the container, green tests.
    shutil.copytree(KIT, project, dirs_exist_ok=True, ignore=LEFTOVERS)
    for f in project.rglob("*"):
        if f.suffix in (".toml", ".yml", ".py") and f.is_file():
            text = f.read_text("utf-8")
            if "factory-app" in text:
                f.write_text(text.replace("factory-app", name), "utf-8", newline="\n")
    shutil.copy(FOUNDATION / "tooling" / "realdb.py", project / "tests" / "realdb.py")

    # The commit lock run by git itself, so a commit made outside Claude Code is checked too. A project also
    # built in cloud sessions keeps its own copy (factory/githooks) and sets the path in its cloud setup.
    subprocess.run(["git", "-C", str(project), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(project), "config", "core.hooksPath", (ROOT / "githooks").as_posix()], check=True)

    # A language profile replaces the pages, the text helpers and the sample tests, and adds its own libraries.
    if profile:
        overlay = FOUNDATION / "profiles" / profile
        shutil.copytree(overlay, project, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("README.md", "requirements.add.txt", "adr", "__pycache__"))
        extra = overlay / "requirements.add.txt"
        if extra.is_file():
            with (project / "requirements.txt").open("a", encoding="utf-8", newline="\n") as f:
                f.write(extra.read_text("utf-8"))

    # The founding decisions. The project numbers its own from 0100.
    (project / "adr").mkdir(exist_ok=True)
    for f in [*(FOUNDATION / "adr").glob("0*.md"), FOUNDATION / "adr" / "TEMPLATE.md"]:
        shutil.copy(f, project / "adr")

    # The generic design system, only when the design names no prototype of its own: an app with one carries
    # that look into its own design layer (ARCHITECTURE.md → Frontend source).
    design = project / "DESIGN-V1.md"
    if not (design.is_file() and "prototype/" in design.read_text("utf-8")):
        source, static = FOUNDATION / "design", project / "app/web/static/ds"
        static.mkdir(parents=True, exist_ok=True)
        for f in [source / "core.css", *source.glob("brand-*.css"), source / "ds.js", source / "fonts.css"]:
            shutil.copy(f, static)
        for f in (source / "ds.py", source / "ds_dev.py"):
            shutil.copy(f, project / "app")
        for f in (source / "templates").glob("*.html"):
            shutil.copy(f, project / "app/web/templates")


def prove(project: Path) -> int:
    """The kit's own suite, on a real database, before a line of the app is written."""
    where = venv_bin(project)
    here = [["uv", "venv", "-q", "-p", "3.11", ".venv"],
            ["uv", "pip", "install", "-q", "-p", ".venv", "-r", "requirements-dev.txt"],  # the folder: uv on Windows does not find `python` without .exe
            [str(where / "python"), "-m", "pytest", "-q"],
            [str(where / "ruff"), "check", "."],
            [str(where / "pyrefly"), "check"]]
    on_server = [[sys.executable, str(ROOT / "scripts" / "verified.py"), "--try", str(project), "--", "sh", "-c",
                  ".venv/bin/python -m pytest -q && .venv/bin/ruff check . && .venv/bin/pyrefly check"]]
    for cmd in on_server if test_server_file().is_file() else here:  # a machine with a test server runs no tests itself
        code = subprocess.run(cmd, cwd=project).returncode
        if code:
            print(f"\nNOT PROVEN: `{' '.join(cmd)}` failed. The kit is laid down but not green; fix this first.", file=sys.stderr)
            return code
    print("\nThe starter kit is in place and its own suite is green.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("project", type=Path)
    ap.add_argument("--name", help="the app's name in its settings (default: the folder's name)")
    ap.add_argument("--profile", choices=PROFILES, help="the language of the pages (default: English, left to right)")
    ap.add_argument("--no-check", action="store_true", help="only lay it down; the proof is yours to run")
    a = ap.parse_args()
    project = a.project.expanduser().resolve()
    if any((project / f).exists() for f in (".factory", "app", "pyproject.toml", "requirements.txt", "package.json")):
        print(f"{project} is already an app; the starter kit is for a new one. Nothing was touched.", file=sys.stderr)
        return 1
    lay_down(project, a.name or project.name, a.profile)
    return 0 if a.no_check else prove(project)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    sys.exit(main())
