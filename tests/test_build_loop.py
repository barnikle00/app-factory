"""build-loop.py — with a stand-in agent, because what is tested is the loop: what it starts, when it waits,
what it leaves alone, and that it ends."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from _here import patiently  # noqa: E402

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "build-loop.py"

# What the agent does for a phase is in plan.json: a list of moves, one per round.
AGENT = '''
import json, os, pathlib, re, subprocess, sys, time
prompt = sys.stdin.read(); here = pathlib.Path(__file__).parent; project = here / "app"
def git(*a): subprocess.run(["git", "-C", str(project), *a], check=True, capture_output=True)
assert os.environ["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"] == "0"  # or a real agent loses its builders after ten minutes
assert os.environ["BASH_DEFAULT_TIMEOUT_MS"] == "600000"  # or one command that hangs holds the whole round
with (here / "prompts.txt").open("a") as f: f.write(prompt + "\\n=====\\n")
if prompt.startswith("The unattended loop"): (here / "final").write_text(prompt); sys.exit(0)
n = re.search(r"Build phase (\\d+)", prompt)[1]
moves = json.loads((here / "plan.json").read_text())
move = (moves.get(n) or ["build"]).pop(0) if moves.get(n) else "build"
(here / "plan.json").write_text(json.dumps(moves))
if move == "limit":
    (project / f"half{n}.py").write_text("half\\n")
    print(json.dumps({"is_error": True, "result": "You've hit your 5-hour limit \\u00b7 resets 1:30pm (UTC) \\u00b7 out of usage credits"})); sys.exit(1)
if move == "crash": print("not signed in"); sys.exit(1)
if move == "offline": print("API Error: Connection error."); sys.exit(1)
if move == "polite": print("You've hit your weekly limit \u00b7 resets Oct 1 at 1:30am (UTC)"); sys.exit(0)
if move == "nothing": print("All good."); sys.exit(0)
if move == "half":
    with (project / f"half{n}.py").open("a") as f: f.write("half\\n")
    sys.exit(0)
if move == "sleep": time.sleep(60)
if move == "ask":
    pathlib.Path(re.search(r"write the question to (\\S+)", prompt)[1]).write_text("Red or blue?"); sys.exit(0)
(project / f"p{n}.py").write_text("x = 1\\n")
r = project / "PROGRESS.md"; r.write_text(r.read_text().replace(f"- [ ] {n}", f"- [x] {n}"))
git("add", "-A"); git("commit", "-qm", f"phase {n}")
print(json.dumps({"is_error": False, "result": "built; the usage limit page is done"}))
'''


def plan(needs: str) -> str:
    return f"<plan>\ndepends on: {needs}\nchanges: app/{needs.replace(', ', '')}x\nmigration: no\n</plan>\n"


@pytest.fixture
def world(tmp_path: Path):
    """An app of four phases: 02 needs 01, 03 needs nothing, 04 needs 02."""
    app = tmp_path / "app"
    (app / "_prompts").mkdir(parents=True)
    (app / "PROGRESS.md").write_text("- [ ] 01 a\n- [ ] 02 b\n- [ ] 03 c\n- [ ] 04 d\n")
    for n, needs in (("01", "none"), ("02", "01"), ("03", "none"), ("04", "02")):
        (app / f"_prompts/{n}-x.md").write_text(plan(needs))
    (tmp_path / "agent.py").write_text(AGENT)
    (tmp_path / "plan.json").write_text("{}")
    for a in (["init", "-q"], ["config", "user.name", "t"], ["config", "user.email", "t@example.com"], ["add", "-A"], ["commit", "-qm", "start"]):
        subprocess.run(["git", "-C", str(app), *a], check=True)
    yield tmp_path
    loop(tmp_path, "stop", "--now")
    finish(tmp_path)


def loop(world: Path, what: str, *more: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), what, str(world / "app"), *more], capture_output=True, text=True)


def start(world: Path, *more: str) -> subprocess.CompletedProcess:
    return loop(world, "start", "--every", "0.002", "--tick", "0.05", "--agent", f"{sys.executable} {world}/agent.py", *more)


def state(world: Path) -> dict:
    f = world / "app/.git/factory-loop/state.json"
    return json.loads(patiently(f.read_text)) if f.is_file() else {}


def finish(world: Path, seconds: float = 180) -> dict:
    end = time.monotonic() + seconds
    while state(world).get("pid") and time.monotonic() < end:
        time.sleep(0.05)
    return state(world)


def moves(world: Path, **m: list[str]) -> None:
    (world / "plan.json").write_text(json.dumps({k.strip("p"): v for k, v in m.items()}))


def test_it_builds_every_phase_writes_one_report_and_ends(world):
    assert start(world).returncode == 0
    s = finish(world)
    assert s["built"] == [1, 2, 3, 4] and s["ended"] == "every phase is built"
    assert "waits for the person: nothing" in (world / "final").read_text()
    assert "OFF — every phase is built" in loop(world, "status").stdout
    assert not (world / "app/.git/factory-busy").exists()


def test_a_usage_limit_is_waited_out_and_is_not_a_failed_try(world):
    moves(world, p01=["limit", "limit", "limit"])
    start(world)
    assert finish(world)["built"] == [1, 2, 3, 4]
    rounds = (world / "prompts.txt").read_text().split("=====")
    assert "already begun" not in rounds[0] and "already begun" in rounds[1]
    assert (world / "app/.git/factory-loop/log.txt").read_text().count("usage limit was reached") == 1


def test_a_limit_with_exit_code_zero_and_an_agent_that_did_nothing_are_not_tries(world):
    moves(world, p01=["polite", "nothing", "polite", "nothing", "nothing"])
    start(world)
    s = finish(world)
    assert s["built"] == [1, 2, 3, 4] and s["aside"] == []


def test_a_lost_connection_is_waited_out_however_long_and_counts_as_nothing(world):
    moves(world, p01=["crash"] * 5 + ["offline"] * 9)  # one more failure would end the loop
    start(world)
    s = finish(world)
    assert s["built"] == [1, 2, 3, 4] and s["aside"] == [] and s["offline"] is None
    log = (world / "app/.git/factory-loop/log.txt").read_text()
    assert log.count("no connection; trying again") == 1 and "usage limit" not in log and "API Error" in log


def test_a_question_waits_and_independent_phases_go_on(world):
    moves(world, p01=["ask"])
    start(world)
    s = finish(world)
    assert s["built"] == [3] and s["ended"] == "what is left waits for the person"
    assert "QUESTION, phase 01:\nRed or blue?" in loop(world, "status").stdout
    # The answer does not switch the loop on again; the person does.
    assert "The loop is off" in loop(world, "answer", "01", "Blue").stdout
    assert not finish(world).get("pid")
    start(world)
    assert finish(world)["built"] == [1, 2, 4]
    assert "The person's decision about this phase is in" in (world / "prompts.txt").read_text()


def test_two_failed_tries_set_a_phase_aside_and_keep_its_work(world):
    moves(world, p01=["half", "half"])
    start(world)
    s = finish(world)
    assert s["built"] == [3] and s["aside"] == [1]
    stash = subprocess.run(["git", "-C", str(world / "app"), "stash", "list"], capture_output=True, text=True).stdout
    assert "phase 01, unfinished" in stash


def test_phases_held_at_the_start_are_not_touched_nor_what_needs_them(world):
    start(world, "--held", "01")
    assert finish(world)["built"] == [3]


def test_a_real_run_is_never_made_and_what_needs_it_waits(world):
    r = world / "app/PROGRESS.md"
    r.write_text(r.read_text().replace("01 a", "01 a — real run: read-only"))
    subprocess.run(["git", "-C", str(world / "app"), "commit", "-qam", "mark"], check=True)
    start(world)
    s = finish(world)
    assert s["built"] == [1, 3] and "real run possible" in loop(world, "status").stdout


def test_stop_ends_after_the_phase_and_stop_now_ends_the_agent_too(world):
    moves(world, p01=["sleep"])
    start(world)
    end = time.monotonic() + 30
    while state(world).get("begun") != 1 and time.monotonic() < end:  # a slow machine needs more than a moment to begin
        time.sleep(0.05)
    (world / "app/half.py").write_text("half made\n")
    began = time.monotonic()
    loop(world, "stop", "--now")
    s = finish(world)
    assert s["ended"] == "stopped by the person" and s["built"] == [] and time.monotonic() - began < 30
    assert not (world / "final").exists()
    # started again, it knows the unfinished work is its own
    assert "is phase 01, left half made" in start(world).stdout
    assert finish(world)["built"] == [1, 2, 3, 4] and "already begun" in (world / "prompts.txt").read_text()


def test_a_second_loop_a_dirty_tree_and_a_dead_agent(world, monkeypatch):
    moves(world, p01=["crash"] * 9)
    (world / "app/mine.txt").write_text("the person's own work\n")
    assert start(world).returncode == 1  # uncommitted work: not started, not touched
    (world / "app/mine.txt").unlink()
    assert start(world).returncode == 0
    assert finish(world)["ended"] == "the agent failed again and again"
    moves(world, p01=["sleep"])
    start(world)
    monkeypatch.setenv("COLUMNS", "40")  # Linux's ps cuts its answer to this; a long path hides the loop's name
    assert "already running" in start(world).stderr


def test_a_plan_that_goes_in_a_circle_is_refused_at_the_start(world):
    (world / "app/_prompts/01-x.md").write_text(plan("04"))
    subprocess.run(["git", "-C", str(world / "app"), "commit", "-qam", "circle"], check=True)
    assert start(world).returncode == 1
