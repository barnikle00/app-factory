#!/usr/bin/env python3
"""Refuse the few shell commands that broke someone else's work.

A PreToolUse hook on Bash. Several sessions build at once on one machine (a phase run in one, a
design in another, a fix in a third), so a command that reaches past your own work hits theirs.
Each rule here is a thing that happened:

  1. Mass container or volume removal (`docker … prune`, `docker rm $(docker ps …)`, `xargs docker
     rm`, `compose down -v`). A builder removed every `realdb-*` container, other sessions' test
     databases among them; a prune or `down -v` would also take named data volumes (one
     held a live app's receipts). Remove only what you started, by its name.
  2. `pkill` / `killall`. A builder stopped every process of a name, other sessions' servers too.
     Stop the process you started: `kill <its pid>`.
  3. `ruff format` on a folder. A phase reformatted a whole folder of files it never touched and
     buried its real change in noise. The edit hook already formats each file you write.
  4. A `Co-Authored-By` trailer in a commit message, where the workspace forbids it (below).
  5. `git commit --no-verify`, which would skip the git-level commit lock (githooks/pre-commit).
  6. `pytest` run by hand inside a factory project on a machine that has a test server configured:
     that machine is not a test location; tests go through `verified.py` (`--try` for one test).

WHERE IT APPLIES. Only when the command is run in, or names a path in, a factory project (a `.factory`
file above it). A workspace can widen that with `guard-local.json` beside this file:

    {"everywhere": true,            rules 1-5 in every session, factory project or not
     "paths": "/work/(?:old-app)\\b",  a pattern of paths that count as projects for rule 6
     "no_coauthor": "why"}          turns rule 4 on, and is the reason shown

Exit 2 refuses and hands the reason back to the agent; anything else passes silently.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _here import local_path  # noqa: E402

MODE_EXIT = 2

PRUNE = re.compile(r"\bdocker\s+(?:(?:system|container|volume|image|network|builder)\s+)?prune\b")
MASS_RM = re.compile(r"\bdocker\s+(?:container\s+)?(?:rm|kill|stop)\b[^;&|\n]*\$\(|"
                     r"\bxargs\b[^;&|\n]*\bdocker\s+(?:container\s+)?(?:rm|kill|stop)\b")
DOWN_VOLUMES = re.compile(r"\b(?:docker[\s-]compose|docker\s+compose)\b[^;&|\n]*\bdown\b[^;&|\n]*"
                          r"(?:\s-v\b|\s--volumes\b)")
KILL_BY_NAME = re.compile(r"(?:^|[\s;&|(])(?:sudo\s+)?(?:pkill|killall)\b")
RUFF_FORMAT = re.compile(r"\bruff\s+format\b([^;&|\n]*)")
GIT_COMMIT = re.compile(r"\bgit\b[^;&|\n]*\bcommit\b")
PYTEST = re.compile(r"(?:^\s*|[;&|(]\s*|\bpython3?(?:\.\d+)?\s+-m\s+|\S/)pytest\b(?!\.ini)")
VERIFY_SUITE = re.compile(r"(?:^\s*|[;&|(]\s*|\bpython3?\s+)\.?/?tests/(?:verify_|browser_|gate_)\w*\.py\b"
                          r"|(?:^\s*|[;&|(]\s*|\bpython3?\s+)\S*split-tests\.py\b")
TEST_SERVER = Path(os.environ.get("FACTORY_TEST_SERVER", Path.home() / ".config/factory/test-server.json"))
TRAILER = re.compile(r"co-authored-by\s*:", re.IGNORECASE)
ABSOLUTE = re.compile(r"(?<![\w.])(?:[A-Za-z]:[\\/]|/)[^\s'\";&|()<>]+")  # /work/shop, C:\work\shop
LOCAL = Path(__file__).resolve().parent / "guard-local.json"
VERIFIED = (Path(__file__).resolve().parent / "verified.py").as_posix()  # shown to the agent; its shell eats a backslash


def local_rules() -> dict:
    return json.loads(LOCAL.read_text("utf-8")) if LOCAL.is_file() else {}


def in_factory_project(command: str, cwd: Path, paths: str = "") -> bool:
    named = [cwd, *(Path(local_path(p)) for p in ABSOLUTE.findall(command))]
    if any((d / ".factory").is_file() for p in named for d in (p, *p.parents)):
        return True
    return bool(paths) and bool(re.search(paths, command) or re.search(paths, f"{cwd}/"))


def ruff_formats_a_folder(args: str, cwd: Path) -> bool:
    try:
        words = shlex.split(args)
    except ValueError:
        words = args.split()
    if "--check" in words or "--diff" in words:
        return False
    paths = [w for w in words if not w.startswith("-")]
    if not paths:
        return True  # no path = the current folder
    return any(w in (".", "./") or (cwd / w).is_dir() for w in paths)


def problems(command: str, cwd: Path) -> list[str]:
    local = local_rules()
    here = in_factory_project(command, cwd, local.get("paths", ""))
    found = reaches_past_your_work(command, cwd, local) if here or local.get("everywhere") else []
    if here and TEST_SERVER.is_file() and (PYTEST.search(command) or VERIFY_SUITE.search(command)) \
            and "verified.py" not in command and not re.match(r"\s*(?:ssh|scp)\b", command):
        found.append(
            "This machine is not a test location: it has a test server. Run tests there: "
            f"`{VERIFIED} <project> -- <command>` for the full run that unlocks a commit, or "
            f"`{VERIFIED} --try <project> -- pytest tests/test_x.py` to try one test "
            "(nothing recorded).")
    return found


def reaches_past_your_work(command: str, cwd: Path, local: dict) -> list[str]:
    found: list[str] = []
    if PRUNE.search(command) or MASS_RM.search(command) or DOWN_VOLUMES.search(command):
        found.append(
            "This removes containers or volumes that are not only yours. Other sessions run their own "
            "test databases here, and named volumes hold real data. Remove only what you started, by "
            "its exact name: `docker rm -f -v <name>`.")
    if KILL_BY_NAME.search(command):
        found.append(
            "pkill/killall stops every process of that name — other sessions' servers too. Stop the "
            "process you started with `kill <its pid>` (keep the pid when you start it: `cmd & echo $!`).")
    for m in RUFF_FORMAT.finditer(command):
        if ruff_formats_a_folder(m.group(1), cwd):
            found.append(
                "`ruff format` on a folder rewrites files this change never touched. The edit hook "
                "already formats every file you write; to format by hand, name the files you changed.")
            break
    if GIT_COMMIT.search(command):
        if local.get("no_coauthor") and TRAILER.search(command):
            found.append(f"No `Co-Authored-By` trailer — {local['no_coauthor']} "
                         "Write the commit message without it.")
        if re.search(r"(?:^|\s)--no-verify\b", command):
            found.append("`--no-verify` skips the commit lock. Make the lock pass instead.")
    return found


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    if payload.get("tool_name") not in (None, "Bash", "PowerShell"):
        return 0
    command = (payload.get("tool_input") or {}).get("command") or ""
    found = problems(command, Path(payload.get("cwd") or "."))
    if not found:
        return 0
    print("Command refused — it reaches past your own work:\n\n- " + "\n\n- ".join(found),
          file=sys.stderr)
    return MODE_EXIT


if __name__ == "__main__":
    sys.exit(main())
