#!/usr/bin/env python3
"""Keep building a project's phases until nothing is left that can be built without a person.

    build-loop.py start  <project> [--held 07,09] [--every 10] [--agent "<command>"] [--side 2 [--reviewer "<command>"]]
    build-loop.py status <project>              what it is doing, and the questions waiting
    build-loop.py answer <project> <NN> "<text>"  a person decided: the phase may be built (or its real run is done)
    build-loop.py side   <project> <N>          how many phases at once from now on; 0 starts nothing new
    build-loop.py stop   <project> [--now]      after the phase being built; --now ends that one too

WHY. An unattended run ends with the session it lives in: at its phase cap, at a usage limit, at the first
question. This is a small process outside any chat. It starts ONE fresh agent for ONE phase, with the rules
of the `run-phases` skill, looks at what git says happened, and starts the next. It is off unless a person
turns it on, it works on one project, and once it ends it never starts itself again.

WHAT IT DOES WHEN
  usage limit     waits, tries again every few minutes, and continues the same phase. Not counted as a try.
  no connection   the same, every 3 minutes at most, for as long as it takes; state.json says since when.
  a question      the agent leaves it in writing; the phase and what depends on it wait, others go on.
  failed twice    the phase is set aside with its work kept in `git stash`; others go on.
  a real run      never done here. The phase that makes it possible is built, then counts as a question.
  nothing left    one last agent writes the run's single report, and the loop ends.

WITH --side the phases that do not touch each other are built at once, up to N, each in a copy of its own; the
mechanical checks are run by a program and the reviews by other agents (`--reviewer`, else the same command); they
land on the project one at a time. Without it: one phase at a time, whose agent has its reviews done itself.
The steps are in `_crew.py`. An agent is told which round it is in FACTORY_ROUND (`<project>/07-build-1`): the
same name again means «go on», after a limit or a lost connection.

It never deploys, never pushes and never answers a question itself. Everything it knows is in the project's
`.git/factory-loop/`: state.json, log.txt, stop, side, questions/, answers/, report.md, and each agent's own output.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _crew  # noqa: E402
import _phases  # noqa: E402
import busy  # noqa: E402
from _git import git, git_dir, toplevel, working_tree_id  # noqa: E402
from _here import WINDOWS, patiently  # noqa: E402

# A classifier reviews each action, and what would need a person's permission is refused, not waited for.
# The task arrives on the agent's standard input: no length limit, no quoting, the same on every system.
AGENT = "claude -p --output-format json --permission-mode auto --permission-prompts none"
LIMIT = re.compile(r"hit your [\w -]*limit|usage limit|rate[_ ]limit|out of (?:usage )?credits", re.I)
# The internet or the service was away. It says nothing about the agent, so it is waited for and never counted.
OFFLINE = re.compile(r"no connection\b|network (?:issue|error)|connection error|unable to connect|could ?n[o']t resolve host|fetch failed|"
                     r"getaddrinfo|ENOTFOUND|ENETUNREACH|ECONNRESET|ETIMEDOUT", re.I)
OFFLINE_EVERY = 3  # minutes at most between two tries: a connection comes back sooner than a limit
# Kept when the loop is started from inside a chat: how this person signs in, and where their settings are.
KEPT = re.compile(r"CLAUDE_(CONFIG_DIR|CODE_(OAUTH_TOKEN|USE_\w+|SKIP_\w+_AUTH|GIT_BASH_PATH))$")
CLAIM = "build-loop"
TRIES = 2
HOURS_PER_PHASE = 5  # a hung agent is ended after this
AT_ONCE = 90  # seconds: an agent that ends sooner and changed nothing did not try the phase
BROKEN_STARTS = 6  # an agent that cannot even start (signed out, not installed) ends the loop

BUILD = """Build phase {n:02d} of the project in {project}, and only that phase, with the skill `run-phases` and all its \
rules: its brief, its reviews, one full recorded suite, one commit. You are one round of an unattended loop; the person \
gave the go for this run and is not here, so its launch questions are already answered: this one phase, no other.
{again}{answer}Where run-phases says to stop and ask the person, do this instead: write the question to {question} \
(what must be decided, the options, your recommendation, in the person's language, plain words), commit nothing \
unfinished, and end. Do not choose for them and do not go on to another phase.
The project's busy mark «build-loop» is this loop's, so it is yours: neither claim nor release it.
Never deploy, push, touch production, or make the app's real run against live systems.
Write no run report. When the phase is committed, append its short block (what was built, the criteria met, the \
commit, assumptions, what is left) to {report}."""
AGAIN = """This phase was already begun in an earlier round and its unfinished work is in the working tree: the tree is dirty \
for that reason only, so the «clean tree» precondition does not apply. Look at it, keep what is right, and finish it.
"""
ANSWER = "The person's decision about this phase is in {answer}: read it first, and record it where the project keeps its decisions.\n"
CLOSE = """The unattended loop on {project} has ended. Write its one run report, as the skill `run-phases` says under \
«Reporting», from {report}, {log} and git log since {since}. Begin with what waits for the person: {waiting}. \
Build nothing, change no code."""


class Loop:
    def __init__(self, project: Path) -> None:
        self.project = project
        self.home = git_dir(project) / "factory-loop"
        self.file = self.home / "state.json"
        self.saving = threading.Lock()

    def path(self, kind: str, number: int) -> Path:
        return self.home / kind / f"{number:02d}.md"

    def state(self) -> dict:
        try:
            return json.loads(patiently(lambda: self.file.read_text("utf-8")))
        except (OSError, ValueError):
            return {}

    def save(self, **changes: object) -> dict:
        with self.saving:
            now = {**self.state(), **changes}
            fresh = self.file.with_suffix(f".{os.getpid()}")
            fresh.write_text(json.dumps(now, indent=1, ensure_ascii=False), "utf-8")
            patiently(lambda: fresh.replace(self.file))
        return now

    def log(self, text: str) -> None:
        with (self.home / "log.txt").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M')}  {text}\n")

    def told_to_stop(self) -> str | None:
        """A file of its own, so that no write of the state can lose it."""
        f = self.home / "stop"
        return f.read_text("utf-8").strip() if f.is_file() else None

    def waiting(self) -> set[int]:
        """Phases a person must decide about: held at the start, or asked since."""
        asked = {int(f.stem) for f in (self.home / "questions").glob("*.md")}
        return set(self.state().get("held", [])) | asked


def alive(pid: int | None) -> bool:
    if not pid:
        return False
    if WINDOWS:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # After a restart of the machine the number may be another program's. -ww: Linux cuts the line at 80 letters without it,
    # and a loop in a long path then passed for one that is off: it could not be stopped, and a second one could start.
    return "build-loop" in subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(pid)], capture_output=True, text=True).stdout


def end_tree(proc: subprocess.Popen) -> None:
    """End an agent this loop started, with everything it started."""
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def agent_command(line: str) -> list[str]:
    program, *rest = shlex.split(line, posix=not WINDOWS)
    return [shutil.which(program) or program, *rest]  # on Windows this also finds claude.cmd


def workspace(project: Path) -> Path:
    """Where the agent starts: the nearest folder that serves the skills, else the project itself."""
    for folder in (project, *project.parents):
        if (folder / ".claude/skills/run-phases/SKILL.md").is_file():
            return folder
    return project


def ask_agent(loop: Loop, prompt: str, name: str, reviewer: bool = False) -> tuple[str, str]:
    """Run one agent to its end: «limit», «offline», «broken» (it could not work at all), «stopped», «late» or «ended», and its words."""
    out = loop.home / "agents" / f"{time.strftime('%Y%m%d-%H%M%S')}-{name}.txt"
    began = time.monotonic()  # stands still while the machine sleeps
    # Started from a chat, the loop inherits marks that say «you are inside a Claude session»; its agents are not.
    env = {k: v for k, v in os.environ.items()
           if "CLAUDECODE" not in os.environ or not k.startswith("CLAUDE") or KEPT.match(k)}
    # Claude without a window ends its builders ten minutes after its own last word, and a command in the
    # background after thirty: a phase, and a suite that waits for the test server, take longer.
    env.setdefault("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS", "0")  # none: this loop has HOURS_PER_PHASE
    # After this a command is not ended: it goes on in the background and the agent has its hands free again. A long
    # suite is not lost, and a command that waits for ever (`cat` with nothing to read) no longer holds the whole round.
    env.setdefault("BASH_DEFAULT_TIMEOUT_MS", str(10 * 60 * 1000))
    env["FACTORY_ROUND"] = f"{loop.project.name}/{name}"
    state = loop.state()
    command = (reviewer and state.get("reviewer")) or state["agent"]
    own_group = {} if WINDOWS else {"start_new_session": True}
    with out.open("wb") as f:
        try:
            proc = subprocess.Popen(agent_command(command), cwd=workspace(loop.project),
                                    stdin=subprocess.PIPE, stdout=f, stderr=subprocess.STDOUT, env=env, **own_group)
        except OSError as e:
            loop.log(f"the agent could not be started: {e}")
            return "broken", ""
        with contextlib.suppress(OSError), proc.stdin:  # it may have died already; its exit code says so below
            proc.stdin.write(prompt.encode("utf-8"))
        while proc.poll() is None:
            time.sleep(loop.state().get("tick", 5))
            if loop.told_to_stop() == "now":
                end_tree(proc)
                return "stopped", ""
            if time.monotonic() - began > HOURS_PER_PHASE * 3600:
                end_tree(proc)
                return "late", ""
    said = out.read_text("utf-8", "replace")
    failed = proc.returncode != 0
    with contextlib.suppress(ValueError, AttributeError):  # Claude's JSON result; another agent has only its exit code
        result = json.loads(said.strip().splitlines()[-1]) if said.strip() else {}
        failed = failed or bool(result.get("is_error"))
        said = str(result.get("result", said))
    if failed:  # only a failed agent is asked why: a good one may well write about limits
        return "limit" if LIMIT.search(said[-3000:]) else "offline" if OFFLINE.search(said[-400:]) else "broken", said
    if LIMIT.search(said[-300:]) and len(said) < 600:  # a limit told politely: nothing but the notice, exit code 0
        return "limit", said
    return "ended", said


def wait_out(loop: Loop, n: int, how: str, said: str, before: str | None) -> str:
    """A limit, or no connection: say it once, wait, and let the same work go on. `before`: what it waited for last time."""
    state = loop.state()
    if how == "limit":
        if before != how:
            loop.log(f"phase {n:02d}: the usage limit was reached; trying again every {state['every']:g} minutes")
        nap(loop, state["every"])
        return how
    every, now = min(state["every"], OFFLINE_EVERY), time.time()
    since = (state.get("offline") or {}).get("since") or now  # until an agent has worked to its end again
    loop.save(offline={"since": since, "last": now})
    if before != how:
        why = ((said or "").strip().splitlines() or ["no reason given"])[-1][:160]
        loop.log(f"phase {n:02d}: no connection; trying again every {every:g} minutes, it does not count as a failure ({why})")
    nap(loop, every)
    return how


def clean(project: Path) -> bool:
    return not git(project, "status", "--porcelain").stdout.strip()


def ask_for_real_runs(loop: Loop, phases: dict[int, _phases.Phase]) -> None:
    built = loop.state()["built"]
    for n in [p.number for p in phases.values() if p.done and p.real_run and p.number in built
              and not loop.path("answers", p.number).is_file() and not loop.path("questions", p.number).is_file()]:
        left = loop.home / "findings" / f"{n:02d}-open.md"
        still_open = left.read_text("utf-8").strip() if left.is_file() else f"see «What is left» and «Should fix» in {loop.home / 'report.md'}"
        loop.path("questions", n).write_text(
            f"Phase {n:02d} is built and makes the real run possible: {phases[n].title}\n"
            "The run itself is the person's: what starts, where, what it reads, and that it writes nothing.\n"
            f"Tell them with the question, in one line, what is still open: {still_open}\n", "utf-8")


def build(loop: Loop) -> str:
    """Phase after phase. Returns why it ended."""
    project, broken, waited = loop.project, 0, None
    while True:
        state = loop.state()
        if loop.told_to_stop():
            return "stopped by the person"
        phases = _phases.read(project)
        wrong = _phases.problems(phases)
        if wrong:
            return "the plan cannot be followed: " + "; ".join(wrong)
        ask_for_real_runs(loop, phases)
        todo = _phases.ready(phases, loop.waiting() | set(state["aside"]))
        if not todo:
            if all(p.done for p in phases.values()) and not loop.waiting():
                return "every phase is built"
            return "what is left waits for the person"
        other = busy.read(project)
        if other and other.get("what") != CLAIM:
            loop.save(doing=f"waiting: another session is in the project ({other.get('what')})")
            time.sleep(state["every"] * 60)
            continue
        n = todo[0].number
        # Unfinished work in the tree is this phase's only if this loop left it there.
        begun = not clean(project)
        if begun and state.get("begun") != n:
            return "the project has uncommitted work that is not this phase's; it was not touched"
        busy.main(["busy", "claim", str(project), CLAIM])
        loop.save(doing=f"building phase {n:02d}", begun=n)
        if not waited:
            loop.log(f"phase {n:02d}: " + ("continuing" if begun else "building"))
        before, tree, answer = git(project, "rev-parse", "HEAD").stdout.strip(), working_tree_id(project), loop.path("answers", n)
        began = time.monotonic()
        how, said = ask_agent(loop, BUILD.format(
            n=n, project=project, question=loop.path("questions", n), report=loop.home / "report.md",
            again=AGAIN if begun else "", answer=ANSWER.format(answer=answer) if answer.is_file() else ""), f"{n:02d}")
        busy.main(["busy", "release", str(project)])

        state = loop.state()  # the person may have answered something while the agent worked
        built = _phases.read(project).get(n)
        moved = git(project, "rev-parse", "HEAD").stdout.strip() != before
        if moved and built and built.done and clean(project):  # what git says, not what the agent says
            broken, waited = 0, None
            loop.log(f"phase {n:02d}: built, {git(project, 'log', '-1', '--format=%h %s').stdout.strip()}")
            loop.save(built=[*state["built"], n], begun=None, offline=None)
            continue
        if how == "stopped":
            return "stopped by the person"
        if how in ("limit", "offline"):
            loop.save(doing=f"waiting for {'the usage limit' if how == 'limit' else 'a connection'}, then phase {n:02d}")
            waited = wait_out(loop, n, how, said, waited)
            continue
        waited = None
        asked = loop.path("questions", n).is_file()
        if how == "ended" and not asked and time.monotonic() - began < state["at_once"] and working_tree_id(project) == tree:
            how = "broken"
        if how == "broken":
            broken += 1
            loop.log(f"phase {n:02d}: the agent failed ({broken} in a row); its output is in {loop.home / 'agents'}")
            if broken >= BROKEN_STARTS:
                return "the agent failed again and again"
            nap(loop, state["every"])
            continue
        broken = 0
        loop.save(offline=None)
        if asked:
            loop.log(f"phase {n:02d}: has a question for the person")
            set_aside(loop, n)
            continue
        tried = state["tries"].get(str(n), 0) + 1
        loop.log(f"phase {n:02d}: not finished (try {tried} of {TRIES})")
        loop.save(tries={**state["tries"], str(n): tried})
        if tried >= TRIES:
            loop.save(aside=[*state["aside"], n])
            set_aside(loop, n)


def nap(loop: Loop, minutes: float) -> None:
    until = time.time() + minutes * 60
    while time.time() < until and not loop.told_to_stop():
        time.sleep(loop.state().get("tick", 5))


def set_aside(loop: Loop, n: int) -> None:
    """Free the tree for the next phase; unfinished work is kept, never dropped."""
    if not clean(loop.project):
        name = f"build-loop: phase {n:02d}, unfinished"
        git(loop.project, "stash", "push", "--include-untracked", "-m", name)
        loop.log(f"phase {n:02d}: its unfinished work is in `git stash`, named «{name}»")
    loop.save(begun=None)


def stay_awake() -> None:
    """An idle computer falls asleep and the build with it. Lasts as long as this process; a closed lid still wins."""
    with contextlib.suppress(Exception):  # a help, never a reason to fail
        if WINDOWS:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)  # continuous | system required
        elif sys.platform == "darwin":
            subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def run(loop: Loop) -> int:
    loop.save(pid=os.getpid())
    stay_awake()
    try:
        if (loop.home / "side").is_file():
            why = _crew.Crew(loop, ask_agent, nap, wait_out, CLAIM).run(lambda phases: ask_for_real_runs(loop, phases))
        else:
            why = build(loop)
    except Exception as e:  # say it where the person looks; a process nobody watches must not die in silence
        why = f"the loop itself failed: {type(e).__name__}: {e}"
    state = loop.state()
    loop.log(f"ended: {why}")
    if state["built"] and loop.told_to_stop() != "now":
        waiting = ", ".join(f"{n:02d}" for n in sorted(loop.waiting() | set(state["aside"]))) or "nothing"
        prompt = CLOSE.format(project=loop.project, report=loop.home / "report.md", log=loop.home / "log.txt",
                              since=state["since"], waiting=f"phases {waiting}" if waiting != "nothing" else waiting)
        loop.save(doing="writing the run's report")
        while ask_agent(loop, prompt, "report")[0] == "limit" and not loop.told_to_stop():
            nap(loop, state["every"])
    loop.save(pid=None, doing=None, ended=why)
    return 0


def start(loop: Loop, a: argparse.Namespace) -> int:
    if alive(loop.state().get("pid")):
        print("A loop is already running on this project.", file=sys.stderr)
        return 1
    landing = _crew.half_landed(loop.project)  # the change of a phase that was landing when a loop died
    left = landing or loop.state().get("begun")  # a loop that was stopped at once, or died with the machine, leaves its phase half made
    if clean(loop.project):
        left = None
    elif left is None:
        print("The project has uncommitted changes that are not the loop's. Commit them or finish them first.", file=sys.stderr)
        return 1
    else:
        print(f"The uncommitted work here is phase {left:02d}, left half made by the last loop; it is continued.")
    phases = _phases.read(loop.project)
    wrong = _phases.problems(phases) if phases else ["PROGRESS.md has no phase rows («- [ ] 01 …»)"]
    if wrong:
        print("\n".join(wrong), file=sys.stderr)
        return 1
    for d in ("questions", "answers", "agents"):
        (loop.home / d).mkdir(parents=True, exist_ok=True)
    (loop.home / "report.md").write_text("", "utf-8")
    (loop.home / "stop").unlink(missing_ok=True)
    if a.side is None and not landing:
        (loop.home / "side").unlink(missing_ok=True)
    elif a.side is not None:
        (loop.home / "side").write_text(str(a.side), "utf-8")
    held = sorted({int(n) for n in re.findall(r"\d+", a.held)})
    for n in held:
        loop.path("answers", n).unlink(missing_ok=True)
    loop.save(agent=a.agent, reviewer=a.reviewer, broken_starts=BROKEN_STARTS, every=a.every, held=held, built=[], aside=[], tries={}, begun=left, ended=None, offline=None, at_once=a.at_once,
              doing="starting", since=git(loop.project, "rev-parse", "--short", "HEAD").stdout.strip(), tick=a.tick)
    detached = ({"creationflags": 0x00000008 | 0x00000200} if WINDOWS  # DETACHED_PROCESS, NEW_PROCESS_GROUP
                else {"start_new_session": True})
    with (loop.home / "loop.out").open("ab") as out:
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "run", str(loop.project)],
                                stdin=subprocess.DEVNULL, stdout=out, stderr=out, **detached)
    loop.save(pid=proc.pid)
    loop.log("started")
    print(f"The loop is on for {loop.project.name}. It lives until it ends or the machine restarts.")
    return 0


def status(loop: Loop) -> int:
    state = loop.state()
    if not state:
        print("No loop has run on this project.")
        return 0
    on = alive(state.get("pid"))
    print(f"{'ON' if on else 'OFF'} — " + (state.get("doing") or state.get("ended") or "") if on or state.get("ended")
          else "OFF — it died without ending (the machine restarted?); start it again to go on")
    print("built: " + (", ".join(f"{n:02d}" for n in state["built"]) or "none yet"))
    if state["aside"]:
        print("set aside after its tries: " + ", ".join(f"{n:02d}" for n in state["aside"]))
    for f in sorted((loop.home / "questions").glob("*.md")):
        print(f"\nQUESTION, phase {f.stem}:\n{f.read_text('utf-8').strip()}")
    print("\nlast lines of the log:\n" + "\n".join((loop.home / "log.txt").read_text("utf-8").splitlines()[-6:]))
    return 0


def answer(loop: Loop, number: int, text: str) -> int:
    state = loop.state()
    if number not in loop.waiting() | set(state.get("aside", [])):
        print(f"Phase {number:02d} is not waiting for an answer.", file=sys.stderr)
        return 1
    loop.path("answers", number).write_text(text.strip() + "\n", "utf-8")
    loop.path("questions", number).unlink(missing_ok=True)
    tries = {k: v for k, v in state["tries"].items() if k != str(number)}
    loop.save(held=[n for n in state["held"] if n != number], aside=[n for n in state["aside"] if n != number], tries=tries)
    loop.log(f"phase {number:02d}: the person answered")
    print("Noted." + ("" if alive(state.get("pid")) else " The loop is off; it goes on only when it is started again."))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("what", choices=("start", "status", "answer", "side", "stop", "run"))
    ap.add_argument("project", type=Path)
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--held", default="", help="open phases that wait for a person from the start")
    ap.add_argument("--every", type=float, default=10, help="minutes between tries while a limit lasts")
    ap.add_argument("--agent", default=AGENT, help="the agent's command; it reads its task from standard input")
    ap.add_argument("--side", type=int, help=f"phases at once, each in a copy of its own, up to {_crew.MOST}")
    ap.add_argument("--reviewer", default="", help="with --side: the command of the agent that reviews")
    ap.add_argument("--now", action="store_true")
    ap.add_argument("--tick", type=float, default=5, help=argparse.SUPPRESS)
    ap.add_argument("--at-once", type=float, default=AT_ONCE, help=argparse.SUPPRESS)
    a = ap.parse_args()
    project = a.project.expanduser().resolve()
    if toplevel(project) != project:
        print(f"{project} is not the root of a git repository", file=sys.stderr)
        return 2
    loop = Loop(project)
    if a.what == "start":
        return start(loop, a)
    if a.what == "run":
        return run(loop)
    if a.what == "status":
        return status(loop)
    if a.what == "answer":
        if len(a.rest) != 2 or not a.rest[0].isdigit():
            ap.error('answer needs the phase and the text: answer <project> 07 "…"')
        return answer(loop, int(a.rest[0]), a.rest[1])
    if a.what == "side":
        if len(a.rest) != 1 or not a.rest[0].isdigit():
            ap.error("side needs a number: side <project> 2")
        if not (loop.home / "side").is_file():
            print("This loop was not started with --side; it builds one phase at a time.", file=sys.stderr)
            return 1
        (loop.home / "side").write_text(a.rest[0], "utf-8")
        print(f"From now on up to {min(int(a.rest[0]), _crew.MOST)} at once." if int(a.rest[0]) else "It starts nothing new; what is being built goes on.")
        return 0
    if not alive(loop.state().get("pid")):
        print("No loop is running on this project.")
        return 0
    (loop.home / "stop").write_text("now" if a.now else "after this phase", "utf-8")
    print("The loop ends now." if a.now else "The loop ends after the phase it is building.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
