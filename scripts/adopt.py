#!/usr/bin/env python3
"""Bring a project the factory did not build under its commit lock and its build loop, and nothing more.

    adopt.py <project> [--check]     --check only says what is missing

It writes one small file, `.factory-lock`, and points git's hooks at the factory's: from then on code is
committed only when the tests passed on exactly that code (verified.py). The project's look, style,
architecture and existing code stay as they are. It then says what the build loop still needs: a phase
register the factory can read, a written verification command, and one trial of it.

A project with a `.factory` file has all of this already. Undo: delete the file, `git config --unset core.hooksPath`.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _phases  # noqa: E402
from _git import git, git_dir, toplevel  # noqa: E402
from _project import LOCK_ONLY, is_factory_project  # noqa: E402

HOOKS = Path(__file__).resolve().parent.parent / "githooks"
TEXT = ("This project was not built by the app factory. It takes one thing from it: the commit lock.\n"
        "Code is committed only when the tests passed on exactly that code. Nothing else applies here.\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("project", type=Path)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    project = a.project.expanduser().resolve()
    if toplevel(project) != project:
        print(f"{project} is not the root of a git repository of its own: the lock and the loop need one.", file=sys.stderr)
        return 2
    todo: list[str] = []
    hooks = git(project, "config", "--local", "core.hooksPath").stdout.strip()
    own = [h.name for h in (git_dir(project) / "hooks").glob("*") if h.suffix != ".sample"]
    if hooks and Path(hooks).resolve() != HOOKS and (Path(hooks) / "pre-commit").is_file() \
            and "commit-gate.py" not in (Path(hooks) / "pre-commit").read_text("utf-8", "replace"):
        print(f"This project has git hooks of its own ({hooks}). They would stop running, so nothing was changed: "
              "join the two by hand.", file=sys.stderr)
        return 1
    if not hooks and own:
        print(f"This project has git hooks of its own ({', '.join(own)}). They would stop running, so nothing was changed: "
              "join the two by hand.", file=sys.stderr)
        return 1
    locked = hooks and (is_factory_project(project) or (project / LOCK_ONLY).is_file())
    if a.check:
        print("lock: " + ("on" if locked else "OFF"))
    elif not locked:
        if not is_factory_project(project):
            (project / LOCK_ONLY).write_text(TEXT, "utf-8")
        git(project, "config", "core.hooksPath", HOOKS.as_posix())
        print(f"lock: on. Commit {LOCK_ONLY} so that it stays.")
    phases = _phases.read(project)
    if not phases:
        todo.append("PROGRESS.md has no phase rows the factory reads («- [ ] 01 title», «- [x] 02 title»). New phases go in "
                    "such rows; a table is not read.")
    still = [p for p in phases.values() if not p.done]
    if still:
        print("open phases: " + ", ".join(f"{p.number:02d}" for p in still) + " — is each of them really not built? "
              "The loop builds whatever is open here.")
        named = git(project, "log", "--format=%s").stdout.lower()
        seen = [p.number for p in still if re.search(rf"\bphase 0*{p.number}\b", named)]
        if seen:
            todo.append(f"phase {', '.join(f'{n:02d}' for n in seen)} is open here, and a commit names it: tick it if it is built.")
        without = [f"{p.number:02d}" for p in still if not p.planned]
        if without:
            todo.append(f"no <plan> in the prompt of phase {', '.join(without)}: each is built alone (build-spec §2 says how to write it).")
    todo.append("the verification command must be written in the project's own instructions, and must run in the folder it is started "
                "in (`$PWD`), not in a fixed path: a phase built in a copy is tested in that copy.")
    print("Before the loop:\n- " + "\n- ".join(todo))
    return 1 if a.check and not locked else 0


if __name__ == "__main__":
    sys.exit(main())
