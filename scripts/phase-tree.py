#!/usr/bin/env python3
"""A phase built beside another one works in a copy of its own, and lands on the project as one change.

    phase-tree.py open  <project> <NN>     make the copy next to the project; prints its path
    phase-tree.py land  <project> <NN>     put the copy's whole change on the project, staged, not committed
    phase-tree.py update <project> <NN>    bring the copy up to date with the project; names the files that clash
    phase-tree.py close <project> <NN>     remove the copy — only after its change was landed and committed

The copy is a git worktree called `<project>-phase-NN`, beside the project so that relative paths and the
test server keep working. Nothing is committed in it: the project's own commit, after the full suite on
the landed result, is the only one, so the commit lock guards parallel phases like any other.

`land` merges by content (three-way). When the same lines were changed on both sides it changes nothing,
names the files, and exits 1. `update` puts the copy's change on the project's newest commit the same way,
but there the clash is left in the files for its builder; the copy as it was stays under `refs/factory/`.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git import git, git_dir, toplevel, working_tree_id  # noqa: E402


def die(text: str) -> int:
    print(text, file=sys.stderr)
    return 1


def hide_from_parent(project: Path) -> None:
    """The project may sit in a folder that is a repository too: keep the copies out of its `git add -A`."""
    parent = toplevel(project.parent)
    if parent is None:
        return
    exclude = git_dir(parent) / "info" / "exclude"
    line = f"/{(project.parent / project.name).relative_to(parent).as_posix()}-phase-*/"
    text = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    if line not in text.splitlines():
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(text + ("" if not text or text.endswith("\n") else "\n") + line + "\n", encoding="utf-8")


def update(project: Path, copy: Path, number: int) -> int:
    head, tree = git(project, "rev-parse", "HEAD").stdout.strip(), working_tree_id(copy)
    base = git(copy, "rev-parse", "HEAD").stdout.strip()
    if base == head:
        print("the copy is on the project's newest commit already")
        return 0
    before = git(copy, "commit-tree", tree, "-p", base, "-m", f"phase {number:02d} before an update").stdout.strip()
    if not before or git(copy, "update-ref", f"refs/factory/phase-{number:02d}-{before[:8]}", before).returncode:
        return die("the copy could not be kept, so it was not touched")
    patch = git_dir(project) / f"factory-phase-{number:02d}.patch"
    with patch.open("wb") as out:
        subprocess.run(["git", "-C", str(copy), "diff", "--binary", "--full-index", base, tree], stdout=out, check=True)
    git(copy, "reset", "--hard", "-q", head)
    git(copy, "clean", "-fdq")  # new files of the phase: they are in the patch, and under refs/factory
    r = git(copy, "apply", "--3way", "--index", str(patch)) if patch.stat().st_size else None
    patch.unlink()
    if r is not None and r.returncode:
        both = git(copy, "diff", "--name-only", "--diff-filter=U").stdout.split()
        if not both:  # refused as a whole: put the copy back as it was
            git(copy, "reset", "--hard", "-q", base)
            git(copy, "read-tree", "-u", "--reset", tree)
            git(copy, "reset", "-q", base)
            return die(f"the copy could not be brought up to date and is as it was:\n{r.stderr.strip()[-1500:]}")
        git(copy, "reset", "-q")
        return die("up to date, but these files hold both versions between <<<<<<< and >>>>>>> marks: " + ", ".join(both))
    git(copy, "reset", "-q")
    print("the copy is up to date with the project, nothing clashed")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[1] not in ("open", "land", "update", "close") or not argv[3].isdigit():
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    what, number = argv[1], int(argv[3])
    project = Path(argv[2]).expanduser().resolve()
    if toplevel(project) != project:
        return die(f"{project} is not the root of a git repository")
    copy = project.with_name(f"{project.name}-phase-{number:02d}")
    landed = git_dir(project) / f"factory-landed-{number:02d}"

    if what == "open":
        if copy.exists():
            return die(f"{copy} is already there: a phase in progress, or one never closed. Look at it first.")
        if git(project, "status", "--porcelain").stdout.strip():
            return die("the project has uncommitted changes; a copy would not have them. Commit them first.")
        hide_from_parent(project)
        r = git(project, "worktree", "add", "--detach", str(copy))
        if r.returncode:
            return die(r.stderr.strip())
        landed.unlink(missing_ok=True)
        print(copy)
        return 0

    if toplevel(copy) != copy:
        return die(f"there is no copy {copy}")
    if what == "update":
        return update(project, copy, number)
    if what == "land":
        if git(project, "status", "--porcelain").stdout.strip():
            return die("the project has uncommitted changes: commit the phase landed before this one first")
        tree, base = working_tree_id(copy), git(copy, "rev-parse", "HEAD").stdout.strip()
        # The copy shares the project's object store, so git can merge its tree without a commit in it.
        patch = git_dir(project) / f"factory-phase-{number:02d}.patch"
        with patch.open("wb") as out:
            subprocess.run(["git", "-C", str(project), "diff", "--binary", "--full-index", base, tree], stdout=out, check=True)
        if not patch.stat().st_size:
            patch.unlink()
            return die(f"phase {number:02d} changed nothing in {copy}")
        r = git(project, "apply", "--3way", "--index", str(patch))
        patch.unlink()
        if r.returncode:
            both = git(project, "diff", "--name-only", "--diff-filter=U").stdout.split()
            git(project, "reset", "--hard", "-q")  # the project was clean above: this undoes only the half-made merge
            return die(f"phase {number:02d} does not fit what landed before it"
                       + (": both changed " + ", ".join(both) if both else f":\n{r.stderr.strip()[-1500:]}")
                       + "\nNothing was changed in the project. Bring the copy up to date, then land it again.")
        landed.write_text(tree, encoding="utf-8")
        print(f"phase {number:02d} is on the project, staged. Now: paperwork, the full suite, commit; then close.")
        return 0

    if not landed.is_file() or landed.read_text(encoding="utf-8") != working_tree_id(copy):
        return die(f"{copy} holds work that is not on the project; it is not removed. Land it, or ask the user.")
    if git(project, "status", "--porcelain").stdout.strip():
        return die("the landed phase is not committed yet; its copy is kept until it is")
    r = git(project, "worktree", "remove", "--force", str(copy))
    if r.returncode:
        return die(r.stderr.strip())
    landed.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
