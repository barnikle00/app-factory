"""Which phases are open, which can be built now, and which can be built side by side.

The register (`PROGRESS.md`) says what is done. Each phase prompt (`_prompts/NN-*.md`) says what the
phase needs and touches, in a block `build-spec` writes near its top:

    <plan>
    depends on: 03, 05
    changes: app/services/sale.py, app/web/templates/sale/, tests/test_sale.py
    adds to: app/web/app.py, app/core/config.py
    migration: no
    </plan>

- `depends on` — phases whose code this one builds on, or `none`.
- `changes`    — files and folders this phase writes or rewrites. Two phases that share one never run together.
- `adds to`    — shared files it only adds a line to (a router, a setting). Two phases may share these.
- `migration`  — `yes` or `no`. Migrations are one chain, so at most one phase of a wave has one.

A phase without the block, or with a half-written one, is taken to need every phase before it and to touch
everything: an old project is built one phase at a time, exactly as before.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from _standins import ANY, DONE

ROW = re.compile(r"^\s*-\s*\[([ xX])\]\s*0*(\d+)\b(.*)$", re.M)
BLOCK = re.compile(r"<plan>(.*?)</plan>", re.S | re.I)
REAL_RUN = re.compile(r"real[ -]run|اجرای واقعی", re.I)


@dataclass
class Phase:
    number: int
    title: str
    done: bool
    real_run: bool
    prompt: Path | None = None
    planned: bool = False  # its prompt carries a complete <plan>
    needs: set[int] = field(default_factory=set)
    changes: list[str] = field(default_factory=list)
    adds: list[str] = field(default_factory=list)
    migration: bool = True


def _paths(text: str) -> list[str]:
    out = [p.strip().strip("`").removeprefix("./") for p in text.split(",")]
    return [p for p in out if p and p.lower() != "none"]


def read(project: Path) -> dict[int, Phase]:
    register = project / "PROGRESS.md"
    text = register.read_text(encoding="utf-8") if register.is_file() else ""
    done, known = {int(n) for n in DONE.findall(text)}, {int(n) for n in ANY.findall(text)}
    phases = {int(n): Phase(int(n), rest.strip(" —-:"), int(n) in done, bool(REAL_RUN.search(rest)))
              for _, n, rest in ROW.findall(text)}
    for f in sorted((project / "_prompts").glob("*.md")) if (project / "_prompts").is_dir() else []:
        m = re.match(r"0*(\d+)\b", f.name)
        p = phases.get(int(m[1])) if m else None
        if p is None or p.prompt is not None:
            continue
        p.prompt = f
        block = BLOCK.search(f.read_text(encoding="utf-8", errors="replace"))
        said = dict(re.findall(r"^\s*(depends on|changes|adds to|migration)\s*:\s*(.*?)\s*$", block[1], re.M | re.I)) if block else {}
        said = {k.lower(): v for k, v in said.items()}
        needs = said.get("depends on", "")
        if re.fullmatch(r"none|\d+(\s*,\s*\d+)*", needs, re.I) and _paths(said.get("changes", "")) \
                and said.get("migration", "").lower() in ("yes", "no"):
            p.planned = True
            p.needs = {int(n) for n in re.findall(r"\d+", needs)}
            p.changes, p.adds = _paths(said["changes"]), _paths(said.get("adds to", ""))
            p.migration = said["migration"].lower() == "yes"
    for p in phases.values():
        if not p.planned:
            p.needs = {n for n in known if n < p.number}
    return phases


def problems(phases: dict[int, Phase]) -> list[str]:
    """A plan that cannot be followed: a phase nobody has, itself, or a circle."""
    out = []
    for p in phases.values():
        for n in sorted(p.needs):
            if n == p.number or (p.planned and n > p.number):
                out.append(f"phase {p.number} says it depends on phase {n}, which comes later or is itself")
            # A done phase may have left the register for the history file, so only an open number is an error.
            elif p.planned and not p.done and n not in phases and n > min(phases):
                out.append(f"phase {p.number} depends on phase {n}, which PROGRESS.md does not have")
    return out


def ready(phases: dict[int, Phase], held: set[int] = frozenset()) -> list[Phase]:
    """Open phases whose needs are all built. `held` phases wait for a person: they are not built, and
    what depends on them waits too — also when the held phase itself is done (a real run nobody made yet)."""
    built = {p.number for p in phases.values() if p.done} | {n for p in phases.values() for n in p.needs if n not in phases}
    built -= set(held)
    return [p for _, p in sorted(phases.items()) if not p.done and p.number not in held and p.needs <= built]


def clash(a: Phase, b: Phase) -> str | None:
    """Why two ready phases may not be built side by side, or None."""
    if not (a.planned and b.planned):
        return "a phase without a <plan> is built alone"
    if a.real_run or b.real_run:
        return "a real-run phase is built alone"
    if a.migration and b.migration:
        return "both add a migration"
    for x in a.changes:
        for y in b.changes + b.adds:
            if _overlap(x, y):
                return f"both touch {y if len(y) > len(x) else x}"
    for x in a.adds:
        for y in b.changes:
            if _overlap(x, y):
                return f"both touch {y if len(y) > len(x) else x}"
    return None


def _overlap(x: str, y: str) -> bool:
    x, y = x.rstrip("/*"), y.rstrip("/*")
    return x == y or x.startswith(y + "/") or y.startswith(x + "/") or "*" in x + y


def wave(phases: dict[int, Phase], held: set[int] = frozenset(), at_most: int = 2) -> list[Phase]:
    """The next phases to build together: the lowest ready one, and those that clash with none chosen."""
    chosen: list[Phase] = []
    for p in ready(phases, held):
        if len(chosen) < at_most and all(clash(p, c) is None for c in chosen):
            chosen.append(p)
    return chosen
