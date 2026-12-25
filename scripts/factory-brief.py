#!/usr/bin/env python3
"""Tell every session which projects are under the factory, and what that means.

A SessionStart hook. Five hooks in this workspace are deterministic — they run whether or not a
session remembers them. Every other check runs only because a skill says so, and a skill is
guidance: the model reads its description and decides. This closes the gap a little, at a cost of
about a dozen lines per session: it states, before any work begins, which projects carry the
factory's guarantees and what must be green in them.

Silent when no project under the current directory is a factory project — the ad-hoc and course
lanes must never be made heavier by this.
"""

from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git import git, toplevel  # noqa: E402
from busy import busy_under  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TEST_SERVER = Path(os.environ.get("FACTORY_TEST_SERVER", Path.home() / ".config/factory/test-server.json"))

BRIEF = """Factory projects here: {projects}. In those projects only:
- Commits are locked: the verification command must have passed on exactly the tree being
  committed, recorded by `{root}/scripts/verified.py <repo> -- <command>`; lint must be clean;
  one migration may not both add and drop; no `STAND-IN(phase NN)` may outlive phase NN.
- Edits are checked, and refused, as they are written: format and lint, a file crossing 500 lines, the project's
  own ADRs, the design linter.
- A new app starts from `{root}/foundation/skeleton`. Before a spec: `trace-check.py --stage
  architecture` and `architecture-check.py` green; outside writes go through app/core/outside.py.
{where}- Data tests use a real throwaway PostgreSQL (`realdb_url`). After each phase `budget-check.py`;
  over budget, or the phase marked "real run" done, stops the run for the user.
- Before a deploy: `final-check` — trace, suites, every button pressed (`press-check.py`, local
  only), budgets, health, and the verdict page the user reads. The rules and the build loop: skill `factory-guide`.
Nothing above applies to any other project in the workspace. The scripts live in `{root}/scripts`."""

ON_SERVER = "- Tests run ONLY on the test server, never by hand on this machine: `verified.py [--try] <repo> -- <command>`.\n"

# A project owns its copy of these after step 0, so a factory fix does not reach it by itself. The
# brief names the stale copies until a session in that project copies them over (realdb.py: the
# 2026-10-24 fix that stops every test run leaving a Docker volume behind). Compared as code: a copy
# that differs only in comments or docstrings is not out of date.
SYNCED = {"tests/realdb.py": ROOT / "foundation" / "tooling" / "realdb.py"}

GITHOOKS = ROOT / "githooks"


def code_of(path: Path) -> str:
    """The file as code alone: no comments, no formatting, no docstrings."""
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return text
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            del body[0]
    return ast.dump(tree)


def stale_copies(root: Path, projects: list[str]) -> list[str]:
    out = []
    for name in projects:
        base = root if (root / ".factory").is_file() and root.name == name else root / name
        for rel, source in SYNCED.items():
            copy = base / rel
            if copy.is_file() and source.is_file() and code_of(copy) != code_of(source):
                out.append(f"{name}/{rel}")
    return out


# Vendored copies of verified.py live at different paths and differ in style, so they are judged by
# whether they carry the test-server rule, not byte for byte.
VERIFIED_COPIES = ("factory/scripts/verified.py", ".claude/factory/scripts/verified.py")


def stale_verified(root: Path, projects: list[str]) -> list[str]:
    out = []
    for name in projects:
        base = root if (root / ".factory").is_file() and root.name == name else root / name
        for rel in VERIFIED_COPIES:
            copy = base / rel
            if copy.is_file() and "NOT A TEST LOCATION" not in copy.read_text(encoding="utf-8", errors="ignore"):
                out.append(f"{name}/{rel}")
    return out


def unlocked(root: Path, projects: list[str]) -> list[str]:
    """Projects whose git runs no commit lock of its own (`core.hooksPath` -> githooks/). Only
    `build-spec` sets it, from 2026-10-24: an app built four days earlier never had it, and two of its
    phases were committed with no lock running. A folder replaced by a plugin update counts too: git
    says nothing when its hooks path is gone. A project that is not its own git repo is skipped."""
    out = []
    for name in projects:
        base = root if (root / ".factory").is_file() and root.name == name else root / name
        if toplevel(base) != base.resolve():
            continue
        hooks = git(base, "config", "--get", "core.hooksPath").stdout.strip()
        if not hooks or not (base / Path(hooks).expanduser() / "pre-commit").is_file():
            out.append(name)
    return out


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    root = Path(payload.get("cwd") or ".").expanduser()
    if not root.is_dir():
        return 0
    found = sorted({p.parent.name for p in root.glob("*/.factory")} | {p.parent.name for p in root.glob(".factory")})
    if not found:
        return 0
    context = BRIEF.format(projects=", ".join(found), root=ROOT.as_posix(), where=ON_SERVER if TEST_SERVER.is_file() else "")
    busy = busy_under(root)
    if busy:
        context += ("\nBusy in another session right now: " + "; ".join(busy) + ". Do not edit, test-run or "
                    f"commit there without telling the user first (`{ROOT.as_posix()}/scripts/busy.py`).")
    stale = stale_copies(root, found) + stale_verified(root, found)
    if stale:
        context += ("\nOut of date with the factory: " + ", ".join(stale) + " — when you next work in that "
                    f"project, copy the factory's file over it (`{ROOT.as_posix()}/foundation/tooling/`) and commit it.")
    loose = unlocked(root, found)
    if loose:
        context += ("\nNo git-level commit lock in " + ", ".join(loose) + ". A commit there is checked only when "
                    "Claude Code's own hook happens to load. Wire it: `git -C <project> config core.hooksPath "
                    f"{GITHOOKS}`.")
    state_file = root / "_state.md"
    if state_file.is_file():
        state_lines = len(state_file.read_text(encoding="utf-8", errors="ignore").splitlines())
        if state_lines > 150:
            context += (f"\nWARNING: `_state.md` has {state_lines} lines (> 150). Compact it to one short block per project.")
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart",
        "additionalContext": context,
    }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
