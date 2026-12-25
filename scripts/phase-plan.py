#!/usr/bin/env python3
"""What can be built next, and what can be built side by side.

    phase-plan.py <project> [--at-most 2] [--held 07,09]    the next wave, and why the others wait
    phase-plan.py <project> --check                         exit 1 when an open phase has no usable <plan>

The rules are in `_phases.py`. Nothing is written.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _phases  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("project", type=Path)
    ap.add_argument("--at-most", type=int, default=2)
    ap.add_argument("--held", default="", help="phases waiting for a person")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    phases = _phases.read(a.project)
    if not phases:
        print(f"{a.project}/PROGRESS.md has no phase rows («- [ ] 01 …»)", file=sys.stderr)
        return 2
    wrong = _phases.problems(phases)
    if a.check:
        wrong += [f"phase {p.number} has no usable <plan> in its prompt (depends on, changes, migration)"
                  for p in phases.values() if not p.done and not p.planned]
    if wrong:
        print("\n".join(wrong), file=sys.stderr)
        return 1
    if a.check:
        print("OK: every open phase says what it depends on and touches")
        return 0
    held = {int(n) for n in re.findall(r"\d+", a.held)}
    ready, now = _phases.ready(phases, held), _phases.wave(phases, held, a.at_most)
    print("next wave: " + (", ".join(f"{p.number:02d}" for p in now) or "nothing can be built now"))
    for p in ready:
        if p not in now:
            why = next((w for c in now if (w := _phases.clash(p, c))), "the wave is full")
            print(f"  {p.number:02d} is ready but waits: {why}")
    built = {p.number for p in phases.values() if p.done} - held
    for p in phases.values():
        if not p.done and p not in ready:
            left = sorted(n for n in p.needs if n in phases and n not in built)
            print(f"  {p.number:02d} waits for " + ("a person" if p.number in held else "phase " + ", ".join(f"{n:02d}" for n in left)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
