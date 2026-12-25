#!/usr/bin/env python3
"""Who is working in which project right now — so a second session does not walk into a running one.

    busy.py claim <project> "<what>"     e.g. busy.py claim shop "run-phases 42-43"
    busy.py release <project>
    busy.py status <folder>              the busy projects under a folder (factory-brief prints it)

WHY. Several sessions build on one machine at once. On 2026-10-24 one session was building a phase,
a second had another project's PROGRESS.md open and a third held a design left unfinished three days
earlier; a fix from a fourth nearly copied a file into two of them, and a phase builder had already
removed other sessions' test databases. Nothing said who was where.

A claim is a small file inside the project's .git folder (never committed, never in a diff). It is a
notice, not a lock: the brief at session start names busy projects, and a session that must touch
one says so to the user first. A claim older than STALE_HOURS is ignored, so a session that died
without releasing does not block anything for long.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

NAME = "factory-busy"
STALE_HOURS = 8


def claim_file(project: Path) -> Path | None:
    git = project / ".git"
    if git.is_file():  # a worktree: a phase built beside another one belongs to its project
        folder = Path(git.read_text("utf-8").removeprefix("gitdir:").strip())
        git = folder.parent.parent if folder.parent.name == "worktrees" else folder
    return git / NAME if git.is_dir() else None


def read(project: Path, now: float | None = None) -> dict | None:
    f = claim_file(project)
    if f is None or not f.is_file():
        return None
    try:
        data = json.loads(f.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if (now or time.time()) - float(data.get("since", 0)) > STALE_HOURS * 3600:
        return None
    return data


def busy_under(root: Path) -> list[str]:
    """One line per busy project: «name — what, since HH:MM»."""
    out = []
    for project in sorted([root, *[p for p in root.iterdir() if p.is_dir()]]):
        data = read(project)
        if data:
            since = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(data["since"])))
            out.append(f"{project.name} — {data.get('what') or 'a session'}, since {since}")
    return out


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[1] in ("claim", "release"):
        project = Path(argv[2]).expanduser().resolve()
        f = claim_file(project)
        if f is None:
            print(f"busy: {project} is not a git repository", file=sys.stderr)
            return 2
        if argv[1] == "release":
            f.unlink(missing_ok=True)
            return 0
        f.write_text(json.dumps({"what": " ".join(argv[3:]), "since": time.time()}), "utf-8")
        return 0
    if len(argv) == 3 and argv[1] == "status":
        for line in busy_under(Path(argv[2]).expanduser().resolve()):
            print(line)
        return 0
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
