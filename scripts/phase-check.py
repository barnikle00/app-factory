#!/usr/bin/env python3
"""The factory's mechanical rules on a phase's whole change, in one run, for any agent.

    phase-check.py <project or a phase's copy>

Claude Code runs these after every edit (hooks/hooks.json). Another agent has no such hooks, and one that
must remember them forgets. This runs the same programs on every file changed since the last commit: style
(lint-touched), file size, the recorded decisions (adr-check), the design system (ds-lint); then the
stand-ins and the code budget. Exit 1 names what must change. A project without `.factory` has none of
these rules: it says so and passes.
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git import git, toplevel  # noqa: E402
from _project import is_factory_project  # noqa: E402

HERE = Path(__file__).resolve().parent
EACH = ("lint-touched.py", "size-guard.py", "adr-check.py", "ds-lint.py")
WHOLE = ("standin-check.py", "budget-check.py")


def changed(repo: Path) -> list[Path]:
    out = git(repo, "status", "--porcelain", "-uall", "-z").stdout.split("\0")
    names = {line[3:] for line in out if len(line) > 3 and line[2] == " "}
    return [repo / n for n in sorted(names) if (repo / n).is_file()]


def on_file(job: tuple[str, Path, Path]) -> str:
    script, repo, f = job
    r = subprocess.run([sys.executable, str(HERE / script)], cwd=repo, capture_output=True, text=True,
                       input=json.dumps({"tool_name": "Edit", "cwd": str(repo), "tool_input": {"file_path": str(f)}}))
    return f"{f.relative_to(repo)} — {script}:\n{(r.stderr or r.stdout).strip()}" if r.returncode else ""


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1].startswith("-"):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    repo = Path(argv[1]).expanduser().resolve()
    if toplevel(repo) != repo:
        print(f"{repo} is not the root of a git repository", file=sys.stderr)
        return 2
    if not is_factory_project(repo):
        print("No .factory file: this project keeps its own rules, so there is nothing to check here.")
        return 0
    files = changed(repo)
    with ThreadPoolExecutor(6) as pool:
        # The linter also repairs what it can, so it runs before the programs that only read.
        found = [x for x in pool.map(on_file, [(EACH[0], repo, f) for f in files]) if x]
        found += [x for x in pool.map(on_file, [(s, repo, f) for s in EACH[1:] for f in files]) if x]
    for script in WHOLE:
        r = subprocess.run([sys.executable, str(HERE / script), str(repo)], cwd=repo, capture_output=True, text=True)
        if r.returncode:
            found.append(f"{script}:\n{(r.stdout + r.stderr).strip()}")
    print("\n\n".join(found) if found else f"{len(files)} changed files, nothing against the rules.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
