---
name: build-loop
description: >
  Keeps building a project's phases by itself, one fresh agent per phase, until nothing is left that can be
  built without the user — through usage limits, without a new prompt or approval. Off unless the user
  turns it on, for one project at a time; run-phases, with its cap, stays the normal way to build. A phase
  that needs a decision waits with its question while independent phases go on. Never deploys, never makes a
  real run. Invoke on "build loop", "keep building until it is done", "loop on X", "stop the loop",
  "how is the loop doing", or when the user answers a question the loop left.
---

# build-loop

**Before anything else, read the operating rules in the skill `factory-guide` (section *The operating rules*)** — they win over anything here.

The loop is a small process outside the chat, `${CLAUDE_PLUGIN_ROOT}/scripts/build-loop.py`. This skill turns
it on, reports on it, carries the user's answers to it and turns it off. It does **not** build: each phase
is built by a fresh agent under the skill `run-phases`, with every gate of that skill. There is no second
copy of the rules here, and none may be added.

## Turning it on — only when the user asks for the loop itself

"Build the next phases" is `run-phases`. Never start the loop because it would be convenient, and never
start it again after it ended: that is the user's word each time.

1. **The project is ready.** The preconditions of `run-phases` hold, the tree is clean, `busy.py status`
   names nobody else in it.
2. **Every open phase says what it needs.** `${CLAUDE_PLUGIN_ROOT}/scripts/phase-plan.py <project> --check`.
   Red → write the missing `<plan>` blocks into the prompts of the open phases, from the prompts and the code
   (`build-spec` §2 says how), and commit them. Without them the first question stops everything after it.
3. **Which open phases are the user's.** Read the open rows. Some wait for a person by nature: a go-live, a trial
   week, a content decision, a test on a real account. Hold those.
4. **Say it back, and get the go**, in the user's language, a few lines:
   - the phases it will build, and the ones it holds and why;
   - it uses the usage limit to the end, each time it opens: their own work and other agents may meet the limit;
   - it keeps this computer from falling asleep on its own (macOS, Windows), but a closed lid or an empty battery
     stops it until the computer wakes: leave it open and on power. It ends if the computer restarts;
   - with the internet away it waits and tries again every few minutes, however long, and goes on by itself;
   - a decision of theirs waits; a deploy or a real run is never made.
5. `${CLAUDE_PLUGIN_ROOT}/scripts/build-loop.py start <project> [--held 07,09]`, then `status`, and tell them
   it is on and how to end it. Which agent builds: Claude Code unless you say another, so **outside Claude Code name your own
   tool**: `--agent codex` or `--agent antigravity` (its command-line program, `codex` or `agy`, must be installed and signed
   in). Any other: `--agent "<command>"`; it reads its task from standard input, or where the command says `{task}`. It must be
   able to work without asking, and the git-level commit lock must be on (`git config core.hooksPath`).
   - From inside Codex, start the loop outside its sandbox (ask for that permission, or give the user the line for their own
     terminal): a loop started inside keeps the sandbox, and has no network and may not commit.
   - Antigravity refuses, without asking, what would need a permission. With `--side` it writes in the copies beside the
     project, so the user first allows that and the test commands under `permissions.allow` in its settings.

### Several phases at once: `--side 2` (up to 4)

Offer it when `phase-plan.py` shows phases that go together; one at a time stays the default, and the number is the
user's: more at once finishes sooner and empties the usage limit faster. Then every phase is built in a copy of its own,
beside the project:

- one agent builds; a program runs the factory's mechanical rules (`phase-check.py`); two other agents review it, the
  design and the code, and neither has seen the builder's reasoning; what they find goes back to a builder,
  who repairs every place of the same kind, and is reviewed again. Nobody is asked for that. The phase is set aside, with
  its copy kept, only when the same fault is still there after two repairs, or after five builders;
- each builder is given, one line each, what the code reviews of the app's other phases had to have fixed, so that a rule broken
  once is not broken again on the next page;
- the phases land one at a time: full suite, one commit. Only the very files that were reviewed can land;
- `--reviewer` gives the reviews to another agent or model, named as for `--agent`: Codex builds and Claude Code reviews,
  `--agent codex --reviewer claude`. Without it the same one is used, fresh;
- `build-loop.py side <project> <N>` changes the number while it runs; 0 starts nothing new;
- the project itself stays free: something urgent is fixed and committed there, and the next landing waits for it. So
  here «Do not work in the project» below is about the copies, `<project>-phase-NN`.

### A project the factory did not build

`${CLAUDE_PLUGIN_ROOT}/scripts/adopt.py <project>`, on the user's word. It adds the commit lock and nothing else
(`.factory-lock`, never `.factory`): untested code is not committed, and the project's look, style and architecture stay
as they are. It names what the loop still needs: phase rows it can read, and a check that the open ones are truly open.

## While it is on

- **"How is it doing?"** → `build-loop.py status <project>`: what was built, what it is doing, the questions.
  Give the questions first, as picks with your recommendation (rule 11 in `factory-guide`).
- **An answer** → `build-loop.py answer <project> <NN> "<the decision, with their words>"`. Never answer for them.
  A question about a real run carries what the reviews left open: say it with the question, in one line.
  For a real run: make it with them as `run-phases` condition 8 says; its defects become one fix phase that
  the later phases depend on; then answer with what was run and what was found.
- **Do not work in the project** while the loop is on. Something urgent → `stop`, wait until `status` says OFF, work.
- **Do not poll it.** It needs nobody. Look when the user asks.

## Turning it off

`build-loop.py stop <project>` ends it after the phase being built; `--now` ends that one too and leaves its
unfinished work in the tree. It also ends by itself: every phase built, or everything left waits for the user.
Its last agent writes the one run report.

After it ends, check before you speak: `git log`, the register, `status`. Tell the user what was built, then what waits
for them. A phase set aside has its work in `git stash`, or with `--side` in its copy: name it, and never drop it.
