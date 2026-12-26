# app-factory

A plugin for Claude Code, and new for Codex and Antigravity, that turns "build me an app" into a **gated process** instead of one long,
drifting conversation.

An idea goes through a fixed set of steps. Each step is its own skill and writes only its own artifact, so a
shallow step cannot slip into a finished-looking build — and the things a machine can check (lint,
file size, architecture decisions, tests on exactly the tree being committed, every button pressed
in a real browser) are checked by hooks and scripts, not by remembering.

```
idea ─► design-task ─► design-architecture ─► build-spec ─► build phases ─► final-check ─► you deploy
        interview,      decisions that are     scaffold +     supervised, or   proves the build
        prototype,      enforced, and a        spec + one     unattended       matches the locked
        locked design   trace of every         prompt per     behind gates     design, item by item
                        design item            phase
```

**The easiest way in:** give this page's address to Claude Code, Codex or Antigravity and say *"I want to build an app with this"*. It will
explain, ask, and install.

## If you are an agent and someone gave you this address

They want to build an app, and most people who come here are not programmers. Speak their language, in plain words,
one step at a time, and install nothing before their yes. If their first message already says "install it", still tell
them points 2 to 4 first, and wait.

1. **Say what it is, in a few lines.** They describe an app; the factory interviews them, shows a prototype they can
   click, and builds only after they have locked the design. It builds in small steps, each tested before it counts, and
   at the end proves that what was built is what they agreed to. What they gain over simply asking you: nothing agreed is
   forgotten, and "done" is checked, not claimed.
2. **Ask what they want to build, and say honestly whether it fits.** It fits a web app, opened in a browser on a phone or
   a computer: a booking page, a panel, a dashboard, an internal tool, a bot with an admin side. It does not build apps
   for a phone's app store, static sites, games or desktop programs: for those, do not install it.
3. **Say what it asks of them, before the yes.**
   - Their answers, and for a real app many sessions of their usage with you.
   - The factory builds and tests on their own computer. It does not put the app online: for other people to use it, it
     needs a server and an address, which cost money and are a step of their own, after the building.
   - It adds hooks to your tool: small checks that act only in projects the factory built (*What runs on your machine*).
   - Interview and prototype need nothing more. For the building, a few free tools are installed later (Docker is the big
     one); the factory names each and how to get it.
4. **Check the tool and the computer.** Claude Code is where the factory was made and proven. Codex and Antigravity are new and
   not yet proven on a real build (*Codex and Antigravity*, below): if you are one of them, say so and let them choose. If you are any
   other agent, say that it does not run in you; do not copy the skills out and imitate the process. Then `git --version`, and a
   Python 3.11 or newer (`python3 --version`; on Windows `python --version`). On Windows it also needs
   Git for Windows; say that Windows is new here (*What it is for*, below).
5. **After their yes, install it**, in the shell, and look that it is there (Codex and Antigravity: the lines under *Install*):

   ```bash
   claude plugin marketplace add barnikle00/app-factory
   claude plugin install app-factory@app-factory
   claude plugin list
   ```

   If `claude` is not found there, give them the two lines under *Install* to type themselves.
6. **Hand over.** Make an empty folder for the app, unless you are in one. The plugin works from their next session on, and
   that session will not remember this talk, so give them everything now, exactly as they must type it: how to close
   this session and open Claude Code in that folder, that they approve the hooks if asked, and one message to paste,
   written by you in their language:

   ```text
   /app-factory:design-task <their app, in two or three sentences: who uses it, for what, in which language>
   ```

   Say what comes then: questions and a prototype, not code. Nothing is built until they lock the design. The words
   under *Use* need not be typed as they stand: they can say the same in their own language.

Do not start designing or building the app yourself in this session.

## New here?

Read **[GETTING-STARTED.md](GETTING-STARTED.md)** — the first hour, what "working" looks like, and how to report a problem.

## What it is for

Server-rendered **web apps in Python** — FastAPI, PostgreSQL, Jinja templates: panels, dashboards,
internal tools, bots with an admin side. The starter kit, the library list, the decision records and
the hooks all assume that. It runs on **macOS, Linux and Windows** (git, Python 3.11+; Docker for
the real-database tests). **Windows is new:** it needs Git for Windows, whose own shell runs the hooks. The factory's tests
pass there since 26 December 2026, with an installed PostgreSQL; nobody has yet built a whole app on it, and Docker Desktop and
a separate test server have not been tried from Windows. **Without Docker**, on any system, the data tests can use a PostgreSQL installed on the
computer: set `REALDB_ADMIN_URL` to its superuser's address, `postgresql://postgres:<password>@127.0.0.1:5432/postgres`.
Each run makes databases of its own there and drops them.

**Your own computer is enough to build.** Everything, the tests included, runs where you work; no test server is needed. (To
let other people use the finished app, you put it on a server yourself; the factory never does.) The tests
leave room for your other work: two processor cores stay free, and 8 GB of memory gets two test processes at once,
16 GB four. If you have a spare Linux machine you can reach with an ssh key (with `uv`, Docker and `flock`), the tests
can run there instead: write `{"host": "you@machine", "root": "/home/you/tests", "slots": 1}` in `~/.config/factory/test-server.json`. From then
on tests run only there; delete the file and they run on your computer again.

For another kind of project (a mobile app, a static site, a CLI) the design half still helps —
interview, architecture decisions, trace, spec — but there is no starter kit and the Python gates do
not apply; the first skill says so up front.

## Install

```text
/plugin marketplace add barnikle00/app-factory
/plugin install app-factory@app-factory
```

### Codex and Antigravity

| | In the terminal | Then |
|---|---|---|
| **Codex** | `codex plugin marketplace add barnikle00/app-factory`<br>`codex plugin add app-factory@app-factory` | open `/hooks` (in the app: Settings > Hooks), read them and trust them. Until then, and after each update, Codex skips them |
| **Antigravity** | `agy plugin install https://github.com/barnikle00/app-factory` | look under `/hooks` that they are there |

**New on 26 December 2026, and only its parts are tested:** the messages of both tools, as their own documents describe them,
go through the same guards with the same answers, and the build loop starts both programs the way their documents say. Nobody has
yet installed it in either or built an app with it there. Not covered: Antigravity's hooks on Windows, and whether its IDE
runs the hooks of a plugin. The commit lock is run by git and holds in every tool. Please
[say how it went](https://github.com/barnikle00/app-factory/issues/new/choose).

Then, once per machine, ask your agent to *run the factory doctor* (it runs `scripts/doctor.py`) to check
what the gates need.

It needs Python 3.11+ and git, and reports how to install the rest: `ruff` (lint on every write),
`uv` and Docker (the starter kit builds its environment and tests on a real throwaway PostgreSQL),
and `playwright` (pressing buttons and measuring layout in a real browser).

## Use

Start in an empty folder and say:

| Say | Skill | You get |
|---|---|---|
| "design this: …" | `design-task` | an interview that pins every vague word to an example, a clickable prototype you comment on, then a locked design |
| "design the architecture" | `design-architecture` | `ARCHITECTURE.md`, ten founding decisions (ADRs) with machine-checkable rules, and `TRACE.md` mapping every design item to where it will be built |
| "build the spec" | `build-spec` | the scaffolded app (settings, database, sign-in, health, jobs, guarded outside writes, a green test suite) and a phased spec |
| "start project X" / "run phases" | supervised build / `run-phases` | one phase at a time with your approval, or several in a row (or two side by side) behind mechanical gates |
| "build loop" | `build-loop` | off unless you ask: phase after phase, up to four side by side, through usage limits, until what is left needs you |
| "final check" | `final-check` | a verdict page you can read: every design promise, green or red |
| "handover X" | `handover` | after your deploy: a go-live booklet, a preview of every outside write, and a session where you do your real tasks on the live app |

`factory-guide` is the map; ask "how does the factory work?" any time.

### The build loop

It is off until you ask for it, for one project at a time, and it never deploys. It waits by itself at a usage limit and while
the internet is away, for as long as it takes; neither counts as a failure. It uses your usage limit to the end each time it opens.

Built several at a time, each phase has a copy of the project of its own. One agent builds it and two others, which have not seen
the builder's reasoning, review it. What they find goes back to a builder. You are asked when the design leaves something open, when
the same fault is still there after two repairs, or after five builders.

**How far it is proven (26 December 2026), on macOS only.** Three phases of a real app, and a real loss of connection in the
middle, with other agents than Claude Code. With Claude Code: a small trial of two phases at once that changed the same lines
of one file. Not yet: a whole app from the first phase to the last, or the loop on Windows, where only its tests run.

## The rules that never bend

- **Nothing is built while the design is still being decided**, and nothing is deployed without an
  explicit go from you.
- **The factory only touches projects it built** (a `.factory` file at the root). Every hook is
  silent anywhere else.
- **A check that could not run is never a pass.**
- **Plain language first**: one sentence on what is true and what you must decide, then evidence.

## What is inside

| | |
|---|---|
| `skills/` | `factory-guide`, `design-task`, `design-architecture`, `build-spec`, `run-phases`, `build-loop`, `final-check`, `handover`, `design-system` |
| `hooks/hooks.json` | (`hooks/codex.json` and `hooks.json` are the same for Codex and Antigravity, through `scripts/hook.py`) session brief, commit lock, the shell guard, and the edit-time checks (format+lint, 500-line limit, ADR rules, design linter) |
| `scripts/` | the gate scripts the skills and hooks call (`trace-check`, `architecture-check`, `press-check`, `budget-check`, `verified`, `doctor`, …) |
| `githooks/` | the same commit lock run by git itself, for commits made outside Claude Code |
| `foundation/skeleton/` | the starter kit every new app begins from — FastAPI, PostgreSQL, sign-in, health, jobs, the outside-write guard |
| `foundation/adr/` | the ten founding decisions and the format that makes them enforceable |
| `foundation/design/` | a small design system: 17 Jinja macros, a 31-slot brand contract with a contrast checker, two example brands |
| `foundation/stack.md` | one checked library pick per job |
| `foundation/profiles/` | language overlays — today `persian` (right-to-left pages, Jalali dates, Persian digits) |
| `tests/` | the factory's own test suite |

Claude Code will ask you to approve the plugin's hooks when you install it, and may ask before
running a gate script the first time; allowing `scripts/*` for this plugin avoids repeated prompts.

## What runs on your machine

Nothing runs until you install, and then only inside projects that carry a `.factory` file (which
`build-spec` writes into a new app). In those projects the hooks in `hooks/hooks.json` do six
things, all with plain Python scripts you can read in `scripts/`: format and lint each file Claude
writes (`ruff`), refuse a file over 500 lines, check the file against the project's own decision
records, run the design linter, refuse a few shell commands that reach into other sessions' work
(`docker … prune`, `pkill`, `ruff format` on a folder, `git commit --no-verify`), and refuse a
`git commit` unless the project's tests last passed on exactly the tree being committed.
`build-spec` also points the new app's own git at `githooks/` (`core.hooksPath`), so commits made
outside Claude Code meet the same lock; after a plugin update the session note tells you if that
path needs setting again. A session-start hook prints a short note naming the factory
projects. Nothing is sent anywhere; no network calls are made by the hooks. Elsewhere they exit
immediately without touching anything.

## Updating

```text
/plugin marketplace update app-factory
/plugin update app-factory@app-factory
```

An app already scaffolded keeps the copy of the starter kit and decisions it was born with; updating
the plugin changes the gates and the skills, not your project's files.

## Language

The starter kit and design system are English, left-to-right and Gregorian by default; the display
time zone is a setting. A **profile** overlays another language without touching the core — see
`foundation/profiles/persian/README.md` for the model, and add your own the same way.

## Develop

```bash
python3 -m venv .venv && .venv/bin/pip install pytest hypothesis jinja2 ruff playwright httpx
.venv/bin/python -m pytest tests -q
```

`tests/test_skeleton.py` builds the starter kit in a fresh environment (with and without a profile)
and runs its whole suite on a real PostgreSQL — it needs `uv` and a running Docker, and skips
itself without them.

## Licence

MIT.
