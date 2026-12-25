#!/usr/bin/env python3
"""Run a project's whole pytest suite in parts side by side, and prove that nothing was left out.

    cd <project> && .venv/bin/python <factory>/scripts/split-tests.py [--parts N] [--in <folder>] [-- <pytest options>]

Use the project's own Python: it is the one that runs pytest. The result means what `pytest -q` means:
exit 0 only when every test pytest finds was run and none failed.

WHY (2026-12-25). A suite of 1,500 tests in one process took 18 to 25 minutes on a four-core server,
with three cores idle, and a build runs it at least once per phase.

HOW IT STAYS AS STRICT AS ONE RUN. This command unlocks commits, so it does not trust its own split:

  1. pytest itself lists the tests first; a file it cannot collect stops the run.
  2. Whole files are dealt out, longest first, by how long each took last time (or by its number of tests).
     A file is never cut, so its module fixtures and the order inside it stay as they were. The deal of the
     last green run is used again while it is still even: a new deal each time would make a test that
     depends on its neighbours go red now and then, for no reason anyone can see.
  3. Each part is a pytest process of its own: its own `realdb_url` database, its own temp folder.
  4. At the end the tests that reported a result must be exactly the tests listed in 1. One missing, one
     too many, an empty part or a part that died is a failure, whatever the parts said about themselves.

  5. A file with a line `# RUN-ALONE: <why>` is run after the parts, with nothing beside it: for tests that
     measure time (a page under half a second), which mean nothing on a busy machine.

ONE AT A TIME ON A MACHINE. The parts of one suite already fill the processor. Two suites in parts together finish
no sooner, take twice the memory, and make a press that takes 0.3 s look like 0.9 s; so the second one waits.

Any other test that passes in one long run and fails here depends on what another file left behind, or on a
fixed port, name or folder. That is a fault of the test; it would also fail when run alone.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _here import memory_gb  # noqa: E402

HEAVY = 20  # seconds in one test: the parts cannot share it, so it holds the whole run up
ALONE = re.compile(r"^# RUN-ALONE: \S", re.M)
MAX_PARTS = 4  # each part holds a PostgreSQL and maybe a browser in memory
TEST_MACHINE = "FACTORY_TEST_MACHINE"  # set where a machine is there for the tests: verified.py on a test server, a CI run
TIMES = Path(os.environ.get("FACTORY_TIMES_DIR", Path.home() / ".cache" / "factory" / "test-times"))

# Loaded into every pytest process: what was found, and what each test did.
PLUGIN = '''
import json, os

OUT = os.environ["FACTORY_SPLIT_OUT"]
seen = {}


def pytest_collection_finish(session):
    with open(OUT + ".found", "w", encoding="utf-8") as f:
        json.dump([i.nodeid for i in session.items], f)


def pytest_runtest_logreport(report):
    said, spent = seen.get(report.nodeid, ("passed", 0.0))
    if report.failed or (report.skipped and said != "failed"):
        said = report.outcome
    seen[report.nodeid] = (said, spent + report.duration)


def pytest_sessionfinish(session):
    with open(OUT + ".ran", "w", encoding="utf-8") as f:
        json.dump(seen, f)
'''


def file_of(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


def start(work: Path, name: str, args: list[str]) -> tuple[subprocess.Popen, Path]:
    """One pytest process, its output in a file, with a temp folder nobody else uses."""
    tmp = work / f"tmp-{name}"
    tmp.mkdir()
    env = {**os.environ, "FACTORY_SPLIT_OUT": str(work / name), "TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp),
           "PYTHONPATH": os.pathsep.join(p for p in (str(work / "plugin"), os.environ.get("PYTHONPATH")) if p)}
    log = work / f"{name}.log"
    with log.open("wb") as out:
        proc = subprocess.Popen([sys.executable, "-m", "pytest", "-q", "-p", "factory_split", "-p", "no:cacheprovider", *args],
                                stdout=out, stderr=subprocess.STDOUT, env=env)
    return proc, log


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def deal(files: Counter, times: dict[str, float], parts: int) -> list[list[str]]:
    """Longest file first, always to the part with the least work so far."""
    known = [times[f] / n for f, n in files.items() if f in times]
    each = sum(known) / len(known) if known else 1.0  # a file never timed: its number of tests x the usual test
    weight = {f: times.get(f, n * each) for f, n in files.items()}
    hands: list[list[str]] = [[] for _ in range(min(parts, len(files)))]
    load = [0.0] * len(hands)
    for f in sorted(files, key=lambda f: (-weight[f], f)):
        i = load.index(min(load))
        hands[i].append(f)
        load[i] += weight[f]
    order = {f: i for i, f in enumerate(files)}  # inside a part, files run in the order one long run has them
    return [sorted(hand, key=order.__getitem__) for hand in hands]


@contextlib.contextmanager
def alone_here():
    """Hold the machine for one suite in parts. The system drops the lock when this process dies."""
    if "FACTORY_SPLIT_OUT" in os.environ:  # inside a part of another one: a suite that tests this file
        yield
        return
    try:
        import fcntl
    except ImportError:  # Windows: a person's own machine, not a shared test server
        yield
        return
    TIMES.parent.mkdir(parents=True, exist_ok=True)
    with (TIMES.parent / "split-tests.lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another suite is being tested in parts on this machine; waiting for it ...", flush=True)
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def again(hands: list[list[str]], files: Counter, times: dict[str, float], parts: int) -> list[list[str]]:
    """The deal of the last green run with today's files in it; a fresh deal when it no longer fits."""
    fresh = deal(files, times, parts)
    if len(hands) != len(fresh):
        return fresh
    each = sum(times.get(f, 0) for f in files) / max(1, sum(n for f, n in files.items() if f in times))
    weight = {f: times.get(f, n * (each or 1.0)) for f, n in files.items()}
    hands = [[f for f in hand if f in files] for hand in hands]
    load = [sum(weight[f] for f in hand) for hand in hands]
    known = {f for hand in hands for f in hand}
    for f in files:
        if f not in known:
            i = load.index(min(load))
            hands[i].append(f)
            load[i] += weight[f]
    if not all(hands) or max(load) > 1.25 * max(sum(weight[f] for f in hand) for hand in fresh):
        return fresh
    order = {f: i for i, f in enumerate(files)}
    return [sorted(hand, key=order.__getitem__) for hand in hands]


def room(cores: int, memory: float, all_of_it: bool) -> int:
    """How many parts at once. Most people test on the computer they work on: it keeps two cores, and a part
    counts for 4 GB, so 8 GB of memory gets two parts and 16 GB gets four."""
    return max(1, min(MAX_PARTS, cores if all_of_it else min(cores - 2, round(memory / 4))))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--parts", type=int, default=room(os.cpu_count() or 1, memory_gb(), TEST_MACHINE in os.environ),
                    help="how many at once; by itself, what this machine can carry")
    ap.add_argument("--in", dest="where", action="append", default=[], help="only the tests under this folder or file")
    ap.add_argument("--report", type=Path, help="write every test, what it did and its seconds here, as JSON")
    ap.add_argument("options", nargs="*", help="pytest options, after -- (never a path: that is --in)")
    a = ap.parse_args()
    with alone_here():
        return run(a)


def run(a: argparse.Namespace) -> int:
    began = time.monotonic()
    memory = TIMES / (hashlib.sha256(str(Path.cwd()).encode()).hexdigest()[:16] + ".json")
    with tempfile.TemporaryDirectory(prefix="split-", ignore_cleanup_errors=True) as d:
        work = Path(d)
        (work / "plugin").mkdir()
        (work / "plugin" / "factory_split.py").write_text(PLUGIN, encoding="utf-8")

        proc, log = start(work, "list", ["--collect-only", *a.options, *a.where])
        code, found = proc.wait(), read(work / "list.found")
        if code or not found:
            print(log.read_text("utf-8", "replace")[-6000:])
            print(f"SPLIT FAILED: pytest could not list the tests (exit {code}).")
            return code or 1
        listed = time.monotonic() - began

        files = Counter(map(file_of, found))
        alone = [f for f in files if ALONE.search(Path(f).read_text("utf-8", "replace"))]
        together = Counter({f: n for f, n in files.items() if f not in alone})
        last = read(memory) or {}
        hands = again(last.get("hands", []), together, last.get("times", {}), max(1, a.parts)) if together else []
        dealt = list(hands)
        running = [start(work, f"part{i}", [*a.options, *files]) for i, files in enumerate(hands, 1)]
        try:
            codes = [proc.wait() for proc, _ in running]
            if alone:
                hands.append(alone)
                running.append(start(work, f"part{len(hands)}", [*a.options, *alone]))
                codes.append(running[-1][0].wait())
        finally:
            for proc, _ in running:  # interrupted: leave no part behind, and let each remove its database
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait()

        ran: dict[str, list] = {}
        twice: list[str] = []
        spent = []
        for i in range(1, len(hands) + 1):
            part = read(work / f"part{i}.ran") or {}
            twice += [t for t in part if t in ran]
            ran.update(part)
            spent.append(sum(s for _, s in part.values()))
        for (_, log), code in zip(running, codes, strict=True):
            text = log.read_text("utf-8", "replace")
            if code:
                print(text[-20000:])
        if a.report:
            a.report.write_text(json.dumps(ran), encoding="utf-8")
        missing = sorted(set(found) - set(ran))
        extra = sorted(set(ran) - set(found)) + twice
        said = Counter(o for o, _ in ran.values())
        bad = any(codes) or missing or extra or said["failed"]

    print(", ".join(f"{said[k]} {k}" for k in ("failed", "passed", "skipped") if said[k])
          + f" in {time.monotonic() - began:.0f}s — {len(ran)} of the {len(found)} tests pytest lists, in {len(hands)} parts"
          + f" ({' / '.join(f'{s:.0f}s' for s in spent)}; listing {listed:.0f}s"
          + (f"; the last part ran alone: {len(alone)} files)" if alone else ")"))
    heavy = sorted(((s, t) for t, (_, s) in ran.items() if s >= HEAVY), reverse=True)
    whole = sum(s for _, s in ran.values())
    for s, t in heavy[:5]:
        print(f"HEAVY: {t}: {s:.0f}s, {s / whole:.0%} of all the work in one test")
    if len(heavy) > 5:
        print(f"HEAVY: and {len(heavy) - 5} more tests of {HEAVY}s or longer")
    for word, tests in (("NEVER RAN", missing), ("NOT LISTED, OR RUN TWICE", extra)):
        if tests:
            print(f"SPLIT FAILED: {word}: {len(tests)}: " + ", ".join(tests[:10]))
    if not missing and not extra:  # every test ran, so the times are whole, red or green
        per: dict[str, float] = defaultdict(float)
        for t, (_, s) in ran.items():
            per[file_of(t)] += s
        try:  # only a hint for the next deal: never a reason to fail
            memory.parent.mkdir(parents=True, exist_ok=True)
            fresh = memory.with_suffix(f".{os.getpid()}")
            green = last.get("hands", []) if bad else dealt
            fresh.write_text(json.dumps({"times": per, "hands": green}), encoding="utf-8")
            fresh.replace(memory)
        except OSError:
            pass
    if bad:
        print("part exit codes: " + " ".join(map(str, codes)))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
