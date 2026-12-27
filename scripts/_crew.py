"""Several phases at once: each in a copy of its own, each read by an agent that did not build it.

`build-loop.py start … --side N` hands the work to this module. For every phase, one step after another:

    open    a copy of the project (`phase-tree.py`), so the project itself stays free for an urgent fix
    build   one fresh agent builds in the copy, runs the quick check, and leaves its notes; it commits nothing
    check   the mechanical rules, by a program (`phase-check.py`): no agent has to remember them
    review  two other fresh agents read it: is it the design and finished, and is the code right
    finish  landing, one phase at a time: the change goes on the project, paperwork, full suite, one commit

A finding sends the phase back to `build` with the finding as its task. That needs nobody: the phase is set aside,
with its copy kept, only when the same fault is still there after STUCK repairs, or after ROUNDS builders.
A phase is committed only when the very tree the reviewers read is what landed.
Where a phase stands is in `.git/factory-loop/phases/NN.json`, so a loop that died goes on where it was.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import _phases
import busy
from _git import git, git_dir, working_tree_id

HERE = Path(__file__).resolve().parent
ROUNDS = 5  # builders one phase may use: the first, and four that repair what was found
STUCK = 2  # repairs in a row that left the same fault where it was: another one will not find it either
MOST = 4  # phases at once, whatever was asked: each is an agent, and later its reviewers
VERDICT = re.compile(r"^\W*VERDICT\W+(pass|fail)\b", re.I | re.M)
STILL = re.compile(r"^\W*STILL THERE\W+(?!none\b|no\b|nothing\b|n/a\b)\w", re.I | re.M)
OPEN = re.compile(r"^\W*LEFT OPEN\W+(?!none\b|nothing\b|n/a\b)(\w.*)$", re.I | re.M)
MUST = re.compile(r"^\W*Must fix\b[^\n]*$(.*?)(?=^\W*(?:Should fix|Nice to have|WENT THROUGH|STILL THERE|LEFT OPEN|VERDICT)\b|\Z)", re.I | re.M | re.S)
POINT = re.compile(r"^ ?(?:\d+[.)]|[-*])\s+(.+)$", re.M)
STATUS = re.compile(r"^\W*STATUS\W+(complete|partial|blocked)\b", re.I | re.M)

BUILD = """Build phase {n:02d} of the project {project}, and only that phase, with the skill `run-phases`. You are its builder \
(steps 2 and 3), and «Two phases side by side» applies: the phase has a copy of the project of its own, {copy}. Work only \
in that folder and give it to every command as the project. Another phase may be built beside you. The person gave the go \
for this unattended run and is not here.
{again}{answer}{findings}{earlier}- Do the quick check of step 3 in the copy. The full suite, the reviews (3b, 3c, 3d) and the commit are \
not yours: this loop has them done after you. Commit nothing and stage nothing.
- Write no line in PROGRESS.md, TRACE.md or ARCHITECTURE.md. Write what belongs there to {notes}: first the result block of \
`run-phases`, with `STATUS: complete` only when every criterion is met and the quick check is green, then the paperwork.
- Where run-phases says to stop and ask the person: write the question to {question} (what must be decided, the options, \
your recommendation, in the person's language, plain words) and end. Do not choose for them.
- Never deploy, push, touch production, or make the app's real run against live systems."""
AGAIN = "- The copy already holds unfinished work of this phase: look at it, keep what is right, and go on from it.\n"
ANSWER = "- The person's decision about this phase is in {answer}: read it first, and put it in your notes for the project's decisions.\n"
FINDINGS = """- It was built once and sent back. What must be repaired is in {findings}: each point is a criterion.
  A point names one place where a rule was broken, not every place. For each: say the rule in one line, look through the whole \
phase for every other place that can break the same rule (each function, route and message, not only the file named), and repair \
them together, where they meet if they can meet in one place, with a test for each way in. Write in your notes where you looked \
and what you found. Repair nothing of another kind.
"""
EARLIER = """- What the reviews found wrong in the other phases of this app is in {earlier}, one line each. Every line is a rule this app has \
broken once. Where your phase has a place that can break the same rule, that is a criterion of yours, with its test. What your phase does not \
touch does not concern you: repair nothing there.
"""

DESIGN = """Only review. Change no file, repair nothing, commit nothing. Someone else built phase {n:02d} of {project} in the copy \
{copy}. {seen}Do the reviews 3b and 3c of the skill `run-phases` on it: is this what the design says, and is it \
finished? Read the phase's prompt {prompt}, its trace rows with the design sections and prototype parts they name, and the \
changed files below. No TRACE.md: the prompt's criteria and 3c alone. Do not read the builder's notes.
{decided}Changed files:
{files}
Answer with the block 3b asks for, both sides quoted. Then one last line, exactly `VERDICT: pass` or `VERDICT: fail`. Any \
mismatch or unmarked stand-in is a fail; an UNSURE line is not."""
DECIDED = "The person's decision about this phase is in {answer}: it counts as the design, over the prompt.\n"
FIRST = """Nobody has checked it. This is the first review and has to be the complete one: what you leave out now costs a whole \
round later. Before you judge, list for yourself every way in that the change adds or alters (each function, route, form field \
and job that reads or writes data). Take them one by one: who may call it and with whose ids, what its answer or refusal tells \
somebody who may not see the thing, what two people at the same moment do to it, and what every other state of the record does to \
it. When you find a fault, look for the same kind in all the others and report them together. Do not stop at the first faults. \
Before the verdict, write one line `WENT THROUGH: ` with the names of the ways in you took. """
LATER = """It was reviewed before and repaired; what was found is in {findings}. First: is each point repaired, and in every \
place where the same rule can be broken, not only in the one named? Then read what changed since that review (`git -C {copy} \
diff {before} {tree}`) and what it touches. A real fault that the earlier review missed still counts, as always. If a point is \
still there after its repair, write before the verdict one line `STILL THERE: ` with the point. """
CODE = """Only review. Change no file, repair nothing, commit nothing. Someone else built phase {n:02d} of {project} in the copy \
{copy}. {seen}Do the review 3d of the skill `run-phases` on its uncommitted change (`git -C {copy} diff HEAD`, \
and the new files among those below): is the code right, safe and small? Do not read the builder's notes.
{decided}Changed files:
{files}
Answer with the numbered findings under Must fix / Should fix / Nice to have, each with a concrete case. Then one last line, \
exactly `VERDICT: pass` or `VERDICT: fail`. Any Must fix is a fail, nothing else is. Must fix: a \
case that can really happen in this app and breaks the design, a criterion, data, money or security, or a criterion without its \
test. What the design does not say is Should fix at most.{last}"""
LAST = """
The app's real run comes right after this phase, so what is open is closed now. Before the verdict write one line that begins \
`LEFT OPEN: ` and names, on that same line, every Should fix that is still true in the code: yours, and those of the earlier \
phases in {report} and {reviews}. Leave out what a later phase's prompt already holds, and what cannot be repaired without \
changing the design or what a user sees. Nothing left: `LEFT OPEN: none`. This line does not change the verdict."""
CLOSE = """The phase is right. Before the app's real run these technical findings are closed too, once, without asking the person:

{left}

Repair each in this copy, also one that an earlier phase left. If one turns out to need a change of the design or of what a user \
sees, leave it as it is and say so in your notes; that is not a question for the person now. The whole review:

{review}"""

FINISH = """Phase {n:02d} of the project {project} is built and passed its reviews, and its whole change is on the project now, \
staged. Do steps 4 and 5 of the skill `run-phases` for it, in {project}: the paperwork from {notes}, stage everything, the \
full suite once through the recorder, and one commit whose message names the phase.
{again}- Change no code and no test. What was reviewed is what is committed.
- The suite is red, or the commit lock refuses: write the failing tests with their output to {red}, commit nothing, and end. \
Never skip, loosen or repeat a test to get past it.
- The project's busy mark «build-loop» is this loop's: neither claim nor release it. Never push, never deploy.
- When it is committed, append the phase's short block to {report}: what was built, the criteria met, the commit, \
assumptions, what is left, and the UNSURE, Should fix and Lean lines of its reviews in {reviews}."""
AGAIN_FINISH = "- An agent began this and was cut off. Look at what is staged and written before you go on.\n"

Ask = Callable[..., tuple[str, str]]


class Crew:
    def __init__(self, loop, ask: Ask, nap: Callable, wait_out: Callable, claim: str) -> None:  # loop: build-loop.py's Loop
        self.loop, self.ask, self.nap, self.wait_out, self.claim = loop, ask, nap, wait_out, claim
        self.project: Path = loop.project
        self.landing = threading.Lock()  # one phase at a time on the project itself
        self.broken, self.dead = 0, threading.Event()
        for d in ("phases", "notes", "reviews", "findings"):
            (loop.home / d).mkdir(parents=True, exist_ok=True)

    # What is kept about a phase -------------------------------------------------------------------------------------
    def file(self, n: int) -> Path:
        return self.loop.home / "phases" / f"{n:02d}.json"

    def known(self, n: int) -> dict:
        try:
            return json.loads(self.file(n).read_text("utf-8"))
        except (OSError, ValueError):
            return {"step": "open", "round": 1}

    def keep(self, n: int, **changes: object) -> dict:
        now = {**self.known(n), **changes}
        fresh = self.file(n).with_suffix(".new")
        fresh.write_text(json.dumps(now, indent=1), "utf-8")
        fresh.replace(self.file(n))
        return now

    def copy(self, n: int) -> Path:
        return self.project.with_name(f"{self.project.name}-phase-{n:02d}")

    def tree(self, what: str, n: int) -> tuple[int, str]:
        r = subprocess.run([sys.executable, str(HERE / "phase-tree.py"), what, str(self.project), f"{n:02d}"],
                           capture_output=True, text=True)
        return r.returncode, (r.stdout + r.stderr).strip()

    def changed(self, n: int) -> list[str]:
        copy = self.copy(n)
        out = git(copy, "status", "--porcelain", "-uall", "-z").stdout.split("\0")
        return sorted({line[3:] for line in out if len(line) > 3 and line[2] == " "})

    # One agent, until it really worked ------------------------------------------------------------------------------
    def agent(self, n: int, prompt: Callable[[], str], name: str, worked: Callable[[str], bool], reviewer: bool = False) -> str | None:
        """What it said, or None when the loop is ending. A limit, no connection and an agent that could not start are waited out."""
        waited = None
        while not self.dead.is_set():
            began = time.monotonic()
            how, said = self.ask(self.loop, prompt(), f"{n:02d}-{name}", reviewer=reviewer)
            if how == "stopped" or self.loop.told_to_stop() == "now":
                return None
            state = self.loop.state()
            if how in ("limit", "offline"):
                waited = self.wait_out(self.loop, n, how, said, waited)
                continue
            waited = None
            if how == "broken" or (not worked(said) and (reviewer or time.monotonic() - began < state["at_once"])):
                self.broken += 1
                self.loop.log(f"phase {n:02d}: the agent for {name} failed ({self.broken} in a row): "
                              + ((said or "it said nothing").strip().splitlines() or [""])[-1][:200])
                if self.broken >= state["broken_starts"]:
                    self.dead.set()
                    return None
                self.nap(self.loop, state["every"])
                continue
            self.broken = 0
            if state.get("offline"):
                self.loop.save(offline=None)
            return said
        return None

    def back(self, n: int, why: str, found: str, still: bool = False) -> str | None:
        """Send the phase back to a builder with what was found, or say it is set aside."""
        known = self.known(n)
        stuck = known.get("stuck", 0) + 1 if still else 0
        (self.loop.home / "findings" / f"{n:02d}.md").write_text(found.strip() + "\n", "utf-8")
        if known["round"] >= ROUNDS or stuck >= STUCK:
            self.loop.log(f"phase {n:02d}: {why}; " + (f"the same fault is there after {stuck} repairs; " if stuck >= STUCK else "")
                          + f"{known['round']} builders did not finish it")
            self.keep(n, step="build", round=1, stuck=0, sent_back=True)  # as it stands for whoever answers
            return "aside"
        self.loop.log(f"phase {n:02d}: {why}; back to a builder")
        self.keep(n, step="build", round=known["round"] + 1, stuck=stuck, sent_back=True)
        return None

    # The steps ------------------------------------------------------------------------------------------------------
    def work(self, n: int) -> str:
        """One phase from where it stands to its end: built, question, aside, stopped."""
        while not self.dead.is_set():
            step = self.known(n)["step"]
            self.show()
            end = getattr(self, f"do_{step}")(n)
            if end:
                return end
            if self.loop.told_to_stop() == "now":
                return "stopped"
        return "stopped"

    def free(self) -> bool:
        """Wait until the project is clean and nobody else's. False when the loop is ending."""
        said = False
        while git(self.project, "status", "--porcelain").stdout.strip() or \
                (busy.read(self.project) or {"what": self.claim}).get("what") != self.claim:
            if not said:
                self.loop.log("the project has someone else's work in it; waiting for it")
                said = True
            if self.dead.is_set() or self.loop.told_to_stop() == "now":
                return False
            time.sleep(self.loop.state().get("tick", 5))
        return True

    def do_open(self, n: int) -> str | None:
        with self.landing:
            if not self.free():
                return "stopped"
            waits = self.loop.waiting() | set(self.loop.state()["aside"])
            if n not in {p.number for p in _phases.ready(_phases.read(self.project), waits)}:
                self.file(n).unlink(missing_ok=True)
                return "stopped"  # what it needs did not land after all; the register decides again
            if not self.copy(n).exists():
                code, said = self.tree("open", n)
                if code:
                    raise RuntimeError(said)
        for d in ("notes", "findings"):
            (self.loop.home / d / f"{n:02d}.md").unlink(missing_ok=True)
        self.keep(n, step="build", round=1, sent_back=False)
        self.loop.log(f"phase {n:02d}: building in {self.copy(n).name}")
        return None

    def earlier(self, n: int) -> str:
        """What the code reviews of the other phases sent back, a line for each point. In one app the reviews of phase 3 closed a way to see
        a hidden name, and phase 7 opened it again on a new page: its builder had never heard of it."""
        found = []
        for f in sorted((self.loop.home / "reviews").glob("*-code.md")):
            text, m = f.read_text("utf-8", "replace"), f.name.split("-")[0]
            if m == f"{n:02d}" or (VERDICT.findall(text) or ["pass"])[-1].lower() != "fail":
                continue
            must = MUST.search(text)
            for point in POINT.findall(must[1] if must else text):
                line = " ".join(re.sub(r"\]\([^)]*\)", "]", point).split())
                found.append(f"- phase {m}: {line[:300]}{'…' if len(line) > 300 else ''}")
        there = self.loop.home / "findings" / f"{n:02d}-earlier.md"
        there.unlink(missing_ok=True)
        if not found:
            return ""
        there.write_text("\n".join(found) + "\n", "utf-8")
        return EARLIER.format(earlier=there)

    def do_build(self, n: int) -> str | None:
        known, copy, home = self.known(n), self.copy(n), self.loop.home
        notes, question, answer = home / "notes" / f"{n:02d}.md", self.loop.path("questions", n), self.loop.path("answers", n)
        before, earlier = working_tree_id(copy), self.earlier(n)
        prompt = lambda: BUILD.format(  # noqa: E731 — asked again after a limit, when the copy holds half the work
            n=n, project=self.project, copy=copy, notes=notes, question=question,
            again=AGAIN if self.changed(n) else "", answer=ANSWER.format(answer=answer) if answer.is_file() else "",
            findings=FINDINGS.format(findings=home / "findings" / f"{n:02d}.md") if known.get("sent_back") else "", earlier=earlier)
        notes.unlink(missing_ok=True)
        said = self.agent(n, prompt, f"build-{known['round']}",
                          lambda _: notes.is_file() or question.is_file() or working_tree_id(copy) != before)
        if said is None:
            return "stopped"
        if question.is_file():
            self.loop.log(f"phase {n:02d}: has a question for the person")
            return "question"
        told = notes.read_text("utf-8", "replace") if notes.is_file() else ""
        status = STATUS.search(told)
        if not status or status[1].lower() != "complete":
            return self.back(n, "the builder did not finish it", "The builder before you did not finish. Its notes:\n\n" + (told or said)[-6000:])
        self.keep(n, step="check")
        return None

    def do_check(self, n: int) -> str | None:
        r = subprocess.run([sys.executable, str(HERE / "phase-check.py"), str(self.copy(n))], capture_output=True, text=True)
        if r.returncode:
            return self.back(n, "the mechanical check found something", (r.stdout + r.stderr)[-8000:])
        self.keep(n, step="review")
        return None

    def do_review(self, n: int) -> str | None:
        copy, known = self.copy(n), self.known(n)
        tree, files = working_tree_id(copy), self.changed(n)
        phase = _phases.read(self.project).get(n)
        answer = self.loop.path("answers", n)
        fields = {"n": n, "project": self.project, "copy": copy, "files": "\n".join(files),
                  "decided": DECIDED.format(answer=answer) if answer.is_file() else "",
                  "last": LAST.format(report=self.loop.home / "report.md", reviews=self.loop.home / "reviews") if phase and phase.real_run else "",
                  "prompt": phase.prompt if phase and phase.prompt else "(none: the register row is its text)"}
        before = known.get("read")  # the tree the last review read; none = nobody has read this phase yet
        fields["seen"] = LATER.format(findings=self.loop.home / "findings" / f"{n:02d}.md", copy=copy, before=before, tree=tree) \
            if before and known.get("sent_back") else FIRST
        asked = {"design": DESIGN.format(**fields), "code": CODE.format(**fields)}
        with ThreadPoolExecutor(2) as pool:
            jobs = {k: pool.submit(self.agent, n, lambda t=text: t, f"review-{k}-{known['round']}", lambda s: bool(VERDICT.search(s)), True)
                    for k, text in asked.items()}
            said = {k: j.result() for k, j in jobs.items()}
        if None in said.values():
            return "stopped"
        for k, text in said.items():
            (self.loop.home / "reviews" / f"{n:02d}-{known['round']}-{k}.md").write_text(str(text), "utf-8")
        if working_tree_id(copy) != tree:
            # Not what a builder made, and not what anybody reviewed: it goes round again like a finding.
            return self.back(n, "a reviewer changed files", "A reviewer changed files in this copy, which it may not do. Look at "
                             f"`git -C {copy} diff {tree}`, undo what is not part of the phase, and leave the phase complete.")
        self.keep(n, read=tree)
        failed = [text for text in said.values() if VERDICT.findall(str(text))[-1].lower() == "fail"]
        if failed:
            return self.back(n, "a review found something", "\n\n---\n\n".join(map(str, failed)),
                             still=any(STILL.search(str(text)) for text in failed))
        left = OPEN.search(str(said["code"])) if phase and phase.real_run else None
        still_open = self.loop.home / "findings" / f"{n:02d}-open.md"  # goes to the person with the question about the real run
        still_open.unlink(missing_ok=True)
        if left:
            if not known.get("closed") and known["round"] <= ROUNDS - 2:  # room for this builder, and for one that repairs it
                self.keep(n, closed=True)
                return self.back(n, "right; what is still open is closed before the real run", CLOSE.format(left=left[1], review=said["code"]))
            still_open.write_text(left[1].strip(" *`") + "\n", "utf-8")
        self.keep(n, step="land", reviewed=tree)
        return None

    def do_land(self, n: int) -> str | None:
        with self.landing:
            if working_tree_id(self.copy(n)) != self.known(n).get("reviewed"):
                self.keep(n, step="review")  # something touched the copy after its review
                return None
            if not self.free():
                return "stopped"
            busy.main(["busy", "claim", str(self.project), self.claim])
            self.keep(n, step="finish", cut=False)
            code, said = self.tree("land", n)
            if code:
                busy.main(["busy", "release", str(self.project)])
                _, now = self.tree("update", n)
                return self.back(n, "it does not fit what landed before it", f"{said}\n\nThe copy was brought up to date:\n{now}\n"
                                 "Resolve what is left so that both phases' work holds, then the quick check again.")
            return self.finish(n)

    def do_finish(self, n: int) -> str | None:
        """Only after a loop that died while this phase was landing: its change is on the project already."""
        with self.landing:
            if not git(self.project, "status", "--porcelain").stdout.strip():
                if self.committed(n):
                    return self.done(n)
                self.keep(n, step="land")
                return None
            busy.main(["busy", "claim", str(self.project), self.claim])
            self.keep(n, cut=True)
            return self.finish(n)

    def committed(self, n: int) -> bool:
        row = _phases.read(self.project).get(n)
        return bool(row and row.done) and not git(self.project, "status", "--porcelain").stdout.strip()

    def finish(self, n: int) -> str | None:
        home = self.loop.home
        red = home / "findings" / f"{n:02d}-red.md"
        red.unlink(missing_ok=True)
        try:
            staged = working_tree_id(self.project)
            said = self.agent(n, lambda: FINISH.format(
                n=n, project=self.project, notes=home / "notes" / f"{n:02d}.md", red=red, report=home / "report.md",
                reviews=home / "reviews", again=AGAIN_FINISH if self.known(n).get("cut") or working_tree_id(self.project) != staged else ""),
                f"finish-{self.known(n)['round']}", lambda _: red.is_file() or self.committed(n))
            if said is None:
                return "stopped"  # its change stays on the project; a new start goes on from here
            if self.committed(n):
                return self.done(n)
            found = red.read_text("utf-8", "replace") if red.is_file() else "It was not committed and nobody said why. The last words:\n" + said[-4000:]
            name = f"build-loop: phase {n:02d}, a landing that was not committed"
            git(self.project, "stash", "push", "--include-untracked", "-m", name)  # the copy holds the work; this keeps the paperwork
            _, now = self.tree("update", n)
            return self.back(n, "the full suite did not pass", f"{found}\n\nThe copy was brought up to date with the project:\n{now}")
        finally:
            busy.main(["busy", "release", str(self.project)])

    def done(self, n: int) -> str:
        code, said = self.tree("close", n)
        self.loop.log(f"phase {n:02d}: built, {git(self.project, 'log', '-1', '--format=%h %s').stdout.strip()}"
                      + (f" (its copy was kept: {said})" if code else ""))
        self.loop.path("questions", n).unlink(missing_ok=True)
        self.file(n).unlink(missing_ok=True)
        self.loop.save(built=[*self.loop.state()["built"], n])
        return "built"

    # The whole ------------------------------------------------------------------------------------------------------
    def show(self) -> None:
        words = {"open": "opening", "build": "building", "check": "checking", "review": "in review", "land": "waiting to land",
                 "finish": "full suite and commit"}
        now = [f"phase {n:02d} {words[self.known(n)['step']]}" for n in sorted(self.flying)]
        self.loop.save(doing="; ".join(now) or "looking for the next phase")

    def side(self) -> int:
        """How many at once. A file of its own: another program may change it while the loop runs. 0 = start nothing new."""
        try:
            return min(MOST, max(0, int((self.loop.home / "side").read_text("utf-8"))))
        except (OSError, ValueError):
            return 1

    def next(self, phases: dict[int, _phases.Phase]) -> _phases.Phase | None:
        """The next phase that may start beside those being built: one already begun first, then the lowest."""
        waits = self.loop.waiting() | set(self.loop.state()["aside"])
        able = [p for p in _phases.ready(phases, waits) if p.number not in self.flying]
        for p in sorted(able, key=lambda p: (not self.file(p.number).is_file(), p.number)):
            if all(_phases.clash(p, phases[f]) is None for f in self.flying):
                return p
        return None

    def run(self, real_runs: Callable[[dict], None]) -> str:
        self.flying: dict[int, Future] = {}
        with ThreadPoolExecutor(MOST) as pool:
            while True:
                for n in [n for n, f in self.flying.items() if f.done()]:
                    try:
                        end = self.flying.pop(n).result()
                    except Exception as e:  # one phase's trouble is not the others'
                        self.loop.log(f"phase {n:02d}: set aside, {type(e).__name__}: {e}")
                        end = "aside"
                    if end == "aside":
                        self.loop.save(aside=sorted({*self.loop.state()["aside"], n}))
                    self.show()
                phases = _phases.read(self.project)
                ending = self.loop.told_to_stop() or self.dead.is_set()
                if not ending:
                    wrong = _phases.problems(phases)
                    if wrong and not self.flying:
                        return "the plan cannot be followed: " + "; ".join(wrong)
                    real_runs(phases)
                    p = self.next(phases) if not wrong else None
                    if p and len(self.flying) < self.side():
                        self.flying[p.number] = pool.submit(self.work, p.number)
                        continue
                    if not p and not self.flying:
                        return "every phase is built" if all(q.done for q in phases.values()) and not self.loop.waiting() \
                            else "what is left waits for the person"
                elif not self.flying:
                    return "the agent failed again and again" if self.dead.is_set() else "stopped by the person"
                time.sleep(self.loop.state().get("tick", 5))


def half_landed(project: Path) -> int | None:
    """The phase whose change is on the project, not committed, because the loop died there."""
    for f in sorted((git_dir(project) / "factory-loop" / "phases").glob("*.json")):
        try:
            if json.loads(f.read_text("utf-8")).get("step") == "finish":
                return int(f.stem)
        except (OSError, ValueError):
            continue
    return None
