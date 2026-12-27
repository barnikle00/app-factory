"""build-loop.py --side: phases at once, each in a copy, reviewed by another agent, landing one at a time.
The agents are stand-ins; what is tested is who is asked what, in which folder, and that nothing unreviewed lands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from itertools import pairwise
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
from _here import patiently  # noqa: E402

SCRIPT = SCRIPTS / "build-loop.py"

# One stand-in plays builder, reviewer and finisher. moves.json: {"build-01": [...], "design-01": [...], "finish-01": [...]}
AGENT = r'''
import json, os, pathlib, re, subprocess, sys, time
prompt = sys.stdin.read(); here = pathlib.Path(__file__).parent; app = here / "app"; who = sys.argv[1]
name = os.environ["FACTORY_ROUND"].split("/")[1]
def git(where, *a): return subprocess.run(["git", "-C", str(where), *a], check=True, capture_output=True, text=True).stdout
def move(key):
    f = here / "moves" / key
    left = f.read_text().split() if f.is_file() else []
    if left: f.write_text(" ".join(left[1:]))
    return left[0] if left else "good"
def said(line):
    with (here / "said.txt").open("a") as f: f.write(line + "\n")
if prompt.startswith("The unattended loop"): (here / "final").write_text(prompt); sys.exit(0)
n = re.search(r"[Pp]hase (\d+) of", prompt)[1]
copy = here / f"app-phase-{n}"
if prompt.startswith("Build phase"):
    kind = "build"; what = move(f"build-{n}"); said(f"{time.time()} start {name} {who} {'again' if 'already holds' in prompt else 'new'}")
    if what == "limit": (copy / f"p{n}.py").write_text("half\n"); print("You've hit your usage limit"); sys.exit(1)
    if what == "crash": print("not signed in"); sys.exit(1)
    if what == "offline": (copy / f"p{n}.py").write_text("half\n"); print("There was a network issue connecting to the server"); sys.exit(1)
    if what == "ask": pathlib.Path(re.search(r"write the question to (\S+)", prompt)[1]).write_text("Red or blue?"); sys.exit(0)
    if what == "sleep": time.sleep(60)
    late = time.monotonic() + 60
    while what == "together" and "start 02-build-1" not in (here / "said.txt").read_text() and time.monotonic() < late: time.sleep(0.05)
    time.sleep(0.3)
    notes = pathlib.Path(re.search(r"belongs there to (\S+?\.md):", prompt)[1])
    found = re.search(r"must be repaired is in (\S+?\.md):", prompt)
    if found: said("FOUND " + n + " " + pathlib.Path(found[1]).read_text().replace("\n", " | "))
    before = re.search(r"other phases of this app is in (\S+?\.md),", prompt)
    if before: said(f"EARLIER {name} " + pathlib.Path(before[1]).read_text().replace("\n", " | "))
    if what == "partial": (copy / f"p{n}.py").write_text("half\n"); notes.write_text("STATUS: partial\n"); sys.exit(0)
    shared = copy / "shared.txt"
    if what == "shared": shared.write_text(f"phase {n}\n")
    if found: (copy / "again.txt").open("a").write("repaired\n")
    (copy / f"p{n}.py").write_text(f"x = {n.lstrip('0')}\n"); notes.write_text("STATUS: complete\nregister row done\n")
    said(f"{time.time()} end {name}")
elif prompt.startswith("Only review"):
    kind = "design" if "3b and 3c" in prompt else "code"
    what = move(f"{kind}-{n}"); said(f"{time.time()} {kind} {name} {who} files={re.findall(r'^p.*py$', prompt, re.M)}")
    told = re.search(r"decision about this phase is in (\S+?\.md):", prompt)
    said(f"READ {name} " + ("first" if "Nobody has checked it" in prompt else "later"))
    since = re.search(r"diff (\w+) (\w+)`", prompt)
    if since: said(f"SINCE {name} {git(copy, 'diff', '--name-only', *since.groups()).split()}")
    if told: said(f"DECIDED {name} " + pathlib.Path(told[1]).read_text().strip())
    if what == "touch": (copy / "mess.py").write_text("y = 1\n")
    if what == "silent": print("Looks fine to me."); sys.exit(0)
    if what == "still": print("1. wrong colour\n**STILL THERE: wrong colour**\nVERDICT: fail"); sys.exit(0)
    if what == "must": print("### Must fix\n\n1. **A hidden name leaks** — [x.py](file:///a/x.py#L3) shows it.\n   - Case: one\n\n### Should fix\n\n1. a long name\n\nSTILL THERE: none\nVERDICT: fail"); sys.exit(0)
    if "LEFT OPEN" in prompt: said(f"LAST {name}")
    if what == "open": print("1. sign-up has no limit\n**LEFT OPEN: sign-up has no limit**\nVERDICT: pass"); sys.exit(0)
    print("1. wrong colour\nSTILL THERE: none\nVERDICT: fail" if what == "fail" else "MISMATCHES: none\n**VERDICT: pass**")
else:
    what = move(f"finish-{n}"); said(f"{time.time()} start {name} {who} {'cut' if 'was cut off' in prompt else 'new'}")
    if what == "red": pathlib.Path(re.search(r"their output to (\S+?),", prompt)[1]).write_text("test_x failed: 1 != 2"); sys.exit(0)
    if what == "sleep": time.sleep(60)
    time.sleep(0.2)
    r = app / "PROGRESS.md"; r.write_text(r.read_text().replace(f"- [ ] {n}", f"- [x] {n}"))
    git(app, "add", "-A"); git(app, "commit", "-qm", f"phase {n}"); said(f"{time.time()} end {name}")
'''


def plan(needs: str = "none", changes: str = "app/x") -> str:
    return f"<plan>\ndepends on: {needs}\nchanges: {changes}\nmigration: no\n</plan>\n"


@pytest.fixture
def world(tmp_path: Path):
    """01, 02 and 03 touch nothing of each other; 04 needs 01."""
    app = tmp_path / "app"
    (app / "_prompts").mkdir(parents=True)
    (tmp_path / "moves").mkdir()
    (app / "PROGRESS.md").write_text("- [ ] 01 a\n- [ ] 02 b\n- [ ] 03 c\n- [ ] 04 d\n")
    (app / "shared.txt").write_text("nobody\n")
    for n, text in (("01", plan(changes="p01.py")), ("02", plan(changes="p02.py")), ("03", plan(changes="p03.py")),
                    ("04", plan("01", "p04.py"))):
        (app / f"_prompts/{n}-x.md").write_text(text)
    (tmp_path / "agent.py").write_text(AGENT)
    git(app, "init", "-q")
    git(app, "config", "user.name", "t")
    git(app, "config", "user.email", "t@example.com")
    commit(app)
    yield tmp_path
    loop(tmp_path, "stop", "--now")
    finish(tmp_path)


def git(repo: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout


def commit(app: Path) -> None:
    git(app, "add", "-A")
    git(app, "commit", "-qm", "work")


def loop(world: Path, what: str, *more: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), what, str(world / "app"), *more], capture_output=True, text=True)


def start(world: Path, side: int = 3, *more: str) -> None:
    r = loop(world, "start", "--every", "0.002", "--tick", "0.05", "--at-once", "0", "--side", str(side),
             "--agent", f"{sys.executable} {world}/agent.py builder", "--reviewer", f"{sys.executable} {world}/agent.py reviewer", *more)
    assert r.returncode == 0, r.stderr


def state(world: Path) -> dict:
    f = world / "app/.git/factory-loop/state.json"
    return json.loads(patiently(f.read_text)) if f.is_file() else {}


def finish(world: Path, seconds: float = 180) -> dict:
    end = time.monotonic() + seconds
    while state(world).get("pid") and time.monotonic() < end:
        time.sleep(0.05)
    return state(world)


def until(world: Path, text: str, seconds: float = 90) -> None:
    end = time.monotonic() + seconds
    while text not in said(world):
        assert time.monotonic() < end, said(world)
        time.sleep(0.05)


def move(world: Path, key: str, *moves: str) -> None:
    (world / "moves" / key).write_text(" ".join(moves))


def said(world: Path) -> str:
    f = world / "said.txt"
    return f.read_text() if f.is_file() else ""


def span(world: Path, name: str) -> tuple[float, float]:
    t = {w[1]: float(w[0]) for w in map(str.split, said(world).splitlines()) if len(w) > 2 and w[2] == name}
    return t["start"], t["end"]


def log(world: Path) -> str:
    return (world / "app/.git/factory-loop/log.txt").read_text()


def test_independent_phases_are_built_at_once_and_land_one_at_a_time(world):
    move(world, "build-01", "together")  # 01 ends only after 02 began: a slow machine opens the second copy later than a stand-in builds
    start(world)
    s = finish(world)
    assert sorted(s["built"]) == [1, 2, 3, 4] and s["ended"] == "every phase is built", log(world)
    one, two, four = (span(world, f"0{n}-build-1") for n in (1, 2, 4))
    assert one[0] < two[1] and two[0] < one[1]          # side by side
    assert four[0] > span(world, "01-finish-1")[1]      # what needs 01 waited until 01 was committed
    lands = sorted(span(world, f"0{n}-finish-1") for n in (1, 2, 3, 4))
    assert all(a[1] <= b[0] for a, b in pairwise(lands))
    # Each phase was read twice, by the reviewer's command, with its changed files named; and no copy is left.
    assert said(world).count(" design ") == said(world).count(" code ") == 4 and "design 01-review-design-1 reviewer files=['p01.py']" in said(world)
    assert not list(world.glob("app-phase-*")) and not git(world / "app", "status", "--porcelain")
    assert (world / "final").exists()


def test_a_finding_goes_back_to_a_builder_and_is_reviewed_again(world):
    move(world, "code-01", "fail")
    start(world, 1)
    assert sorted(finish(world)["built"]) == [1, 2, 3, 4]
    assert "FOUND 01 1. wrong colour" in said(world) and "01-review-code-2" in said(world) and "01-review-design-2" in said(world)


def test_a_builder_hears_what_the_reviews_of_other_phases_found(world):
    move(world, "code-01", "must")
    start(world, 1, "--held", "02,03")
    assert sorted(finish(world)["built"]) == [1, 4]
    # only what had to be fixed, one line a point, with its phase; never its own phase's points, which it gets whole
    assert "EARLIER 04-build-1 - phase 01: **A hidden name leaks** — [x.py] shows it. | \n" in said(world) and "EARLIER 01-" not in said(world)
    assert "a long name" not in said(world).split("EARLIER 04-build-1")[1].splitlines()[0]


def test_the_first_review_is_told_to_be_complete_and_the_next_one_what_changed(world):
    move(world, "code-01", "fail")
    start(world, 1, "--held", "02,03,04")
    assert finish(world)["built"] == [1]
    assert "READ 01-review-code-1 first" in said(world) and "READ 01-review-code-2 later" in said(world)
    assert "SINCE 01-review-code-2 ['again.txt']" in said(world)  # new files too: both sides are whole trees


def test_new_faults_in_every_review_need_nobody_until_the_fifth_builder(world):
    move(world, "code-01", "fail", "fail", "fail", "fail")
    start(world, 1, "--held", "02,03,04")
    s = finish(world)
    assert s["built"] == [1] and s["aside"] == [] and "start 01-build-5" in said(world)


def test_a_fault_that_two_repairs_left_there_stops_the_phase(world):
    move(world, "code-01", "fail", "still", "fail", "still", "still")  # one repair that failed is not the end of it
    start(world, 1, "--held", "02,03,04")
    s = finish(world)
    assert s["aside"] == [1] and "after 2 repairs; 5 builders" in log(world)
    move(world, "code-02", "fail", "still", "still")
    start(world, 1, "--held", "01,03,04")
    s = finish(world)
    assert s["aside"] == [2] and "after 2 repairs; 3 builders" in log(world)


def test_five_builders_are_the_end_and_the_copy_is_kept(world):
    move(world, "design-01", *["fail"] * 5)
    start(world)
    s = finish(world)
    assert sorted(s["built"]) == [2, 3] and s["aside"] == [1]
    assert (world / "app-phase-01/p01.py").is_file() and "p01.py" not in git(world / "app", "ls-files")
    assert loop(world, "answer", "01", "try again").returncode == 0
    start(world)  # it goes on in the copy it has
    assert sorted(finish(world)["built"]) == [1, 4]


def test_a_review_without_a_verdict_or_that_changed_files_counts_for_nothing(world):
    move(world, "design-01", "silent", "touch")
    start(world, 1, "--held", "02,03,04")
    s = finish(world)
    assert s["built"] == [1] and "agent for review-design-1 failed" in log(world) and "a reviewer changed files" in log(world)


def test_a_red_suite_leaves_the_project_clean_and_goes_back(world):
    move(world, "finish-01", "red")
    start(world, 1, "--held", "02,03,04")
    assert finish(world)["built"] == [1]
    assert "FOUND 01 test_x failed" in said(world) and git(world / "app", "log", "--oneline").count("phase 01") == 1


def test_two_phases_that_clashed_after_all_are_joined_by_a_builder(world):
    move(world, "build-01", "shared")
    move(world, "build-02", "shared", "good")
    start(world, 2, "--held", "03,04")
    s = finish(world)
    assert sorted(s["built"]) == [1, 2], log(world)
    assert "both changed shared.txt" in said(world) and "<<<<<<<" in said(world)


def test_a_question_parks_one_phase_and_its_answer_reaches_the_builder(world):
    move(world, "build-01", "ask")
    start(world)
    s = finish(world)
    assert sorted(s["built"]) == [2, 3] and "QUESTION, phase 01" in loop(world, "status").stdout
    loop(world, "answer", "01", "Blue")
    start(world)
    assert sorted(finish(world)["built"]) == [1, 4]
    told = sorted(line for line in (world / "said.txt").read_text().splitlines() if line.startswith("DECIDED"))
    assert told == ["DECIDED 01-review-code-1 Blue", "DECIDED 01-review-design-1 Blue"]  # or they call his decision a guess


def test_a_limit_goes_on_under_the_same_name_and_a_dead_agent_ends_the_loop(world):
    move(world, "build-01", "limit", "limit")
    start(world, 1, "--held", "02,03,04")
    assert finish(world)["built"] == [1]
    assert said(world).count("start 01-build-1 builder") == 3 and "again" in said(world)
    move(world, "build-02", *["crash"] * 9)
    start(world, 1)
    assert finish(world)["ended"] == "the agent failed again and again"


def test_a_lost_connection_never_ends_the_loop_and_says_since_when(world):
    move(world, "build-01", *["offline"] * 9)
    start(world, 1, "--held", "02,03,04")
    end, seen = time.monotonic() + 180, None
    while state(world).get("pid") and time.monotonic() < end:
        now = state(world).get("offline")
        assert not (seen and now) or now["since"] == seen["since"]  # one outage, however many tries
        seen = now or seen
        time.sleep(0.02)
    s = state(world)
    assert s["built"] == [1] and s["offline"] is None and seen and seen["last"] >= seen["since"]
    assert "in a row" not in log(world) and log(world).count("no connection; trying again") == 1
    assert said(world).count("start 01-build-1 builder") == 10


def test_a_loop_that_died_while_landing_goes_on_there(world):
    move(world, "finish-01", "sleep")
    start(world, 1, "--held", "02,03,04")
    until(world, "start 01-finish-1")
    loop(world, "stop", "--now")
    assert finish(world)["built"] == [] and git(world / "app", "status", "--porcelain")
    start(world, 1, "--held", "02,03,04")
    assert finish(world)["built"] == [1] and "01-finish-1 builder cut" in said(world)
    assert said(world).count("start 01-build-1") == 1


def test_someone_elses_work_in_the_project_is_waited_for_and_not_touched(world):
    move(world, "finish-02", "good")
    start(world, 1, "--held", "02,03,04")
    until(world, "start 01-build-1")
    fix = world / "app/fix.py"
    fix.write_text("urgent = 1\n")
    end = time.monotonic() + 90
    while "someone else's work" not in log(world) and time.monotonic() < end:
        time.sleep(0.05)
    assert "start 01-finish-1" not in said(world) and "someone else's work" in log(world)
    commit(world / "app")
    assert finish(world)["built"] == [1] and fix.read_text() == "urgent = 1\n"


def test_the_number_at_once_can_change_while_it_runs(world):
    start(world, 0)
    time.sleep(0.6)
    assert not said(world)
    assert "up to 2" in loop(world, "side", "2").stdout
    assert sorted(finish(world)["built"]) == [1, 2, 3, 4]


def test_the_mechanical_check_stops_a_phase_of_a_factory_project(world):
    app = world / "app"
    (app / ".factory").write_text("test\n")
    (app / "ARCHITECTURE.md").write_text("## Budgets\n- **Code** — 100 lines: small\n")
    commit(app)
    r = subprocess.run([sys.executable, str(SCRIPTS / "phase-check.py"), str(app)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    (app / "big.py").write_text("\n".join(f"x{i} = {i}" for i in range(600)) + "\n")
    r = subprocess.run([sys.executable, str(SCRIPTS / "phase-check.py"), str(app)], capture_output=True, text=True)
    assert r.returncode == 1 and "size-guard.py" in r.stdout


def test_what_is_open_is_closed_once_before_a_real_run_and_the_rest_is_told(world):
    r = world / "app/PROGRESS.md"
    r.write_text(r.read_text().replace("01 a", "01 a — real run: read-only"))
    commit(world / "app")
    (world / "moves/code-01").write_text("open open")  # the second review still finds it: not a third time, the person hears it
    (world / "moves/code-02").write_text("open")  # not a real run: it goes into the report, as before
    start(world)
    assert set(finish(world)["built"]) == {1, 2, 3}
    lines = said(world)
    assert lines.count("start 01-build-") == 2 and lines.count("start 02-build-") == 1
    assert "LAST 01-review-code-1" in lines and "LAST 02" not in lines and "FOUND 01 The phase is right" in lines
    question = (world / "app/.git/factory-loop/questions/01.md").read_text()
    assert "real run possible" in question and "still open: sign-up has no limit" in question


def test_looking_at_a_project_never_locks_it_for_the_person(world):
    """`git status` rewrites the index when a file's time changed; the loop's looking may not, or a commit beside it is refused."""
    from _git import git as look
    index, f = world / "app/.git/index", world / "app/shared.txt"
    f.write_text(f.read_text())
    os.utime(f, (1, 1))
    before = index.read_bytes()
    assert look(world / "app", "status", "--porcelain").stdout == "" and index.read_bytes() == before
    git(world / "app", "status", "--porcelain")
    assert index.read_bytes() != before  # so the test would see it
