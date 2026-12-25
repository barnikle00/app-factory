---
name: handover
description: >
  The last stage of every app — from "deployed" to "the user did their real work with it". Lists
  everything between the live app and its job (data coming in, switches, keys, settings, real
  tests), writes a go-live booklet in their language ordered safe-first, gives every outside write a
  preview so they see what it would do before it does it, then runs an acceptance session with them
  on the live app and turns things on one at a time on their word. Never deploys or switches on by
  itself. Invoke on "handover X", "make X usable", "go live with X", or when an app is live and unused.
---

# handover

**Before anything else, read the operating rules in the skill `factory-guide` (section *The operating rules*)** — they win over anything here.

## Why this exists

Every factory stage ended at "built and green"; none ended at "it was used". Two apps went live and
weeks later neither did its job: one's reading of its source was off with no key entered and its real
tests waiting; the other's writing was off on every account and no new data had arrived for days.
Each next step was a switch only the owner could turn, each switch was irreversible (real people,
real money), its explanation sat in a different technical report, and nothing let them see what a
switch would do before turning it. So nothing was turned on, and about thirty phases of polish were
built on apps nobody used.

**Done means: the user did each of their real tasks with the app, on live data, and every switch is
either on or left off by their own choice.** Not before.

## The rules

- **No new design or polish phase on a live app before its handover is done**, unless the user
  overrides it in words.
- **Never deploy, push, migrate production or switch anything on without the user's go**, one item at a
  time. Preview is not "on": it writes nothing outside.
- **You never type a password.** The user signs in; you guide.
- **Everything they read is in their language, verdict first, in the app's words** — what a switch *does*,
  never what it is called in the code.
- Claim the project first (`${CLAUDE_PLUGIN_ROOT}/scripts/busy.py claim <project> "handover"`); if the
  session brief says another session is in it, tell the user and wait.

## 1. The inventory — read-only

From the code, the design, the list of real tests, the deploy plan and the live app's `/health/ready` (read-only), list everything between the live app and its job:

| Kind | Ask |
|---|---|
| **Inputs** | Every source the app reads. Is data arriving now? When did the last row come? A quiet source makes the whole app idle — it comes first. |
| **Outside writes** | Every target the guard knows. Its switch now. Does it have preview? |
| **Keys and accounts** | Every key, token, login or account it needs. Entered? Who enters it? Costs? |
| **Settings only the user can set** | Times, limits, pages, people. |
| **Real tests** | Every one not yet run, what it proves, what it costs. |
| **People** | Who else must use it, and do they have a login? |

Check each state live, never from a report. Nothing here changes anything.

## 2. The go-live booklet

One private page in the user's language (an Artifact; no Artifact tool: see `factory-guide` →
*Showing things*), regenerated after every step, in this order — safe
first, irreversible last:

1. What is wrong *now* that stops the app from doing its job (a quiet source, a missing key).
2. The ladder: each item one row — **what it does** (one sentence, their words), **cost**, **what
   could go wrong**, **how it is undone**, **who does it**, **state now** (on / off / preview /
   waiting for the user). Preview always sits one rung below its write switch.
3. The acceptance tasks (section 4) with a tick column.

Put to the user in chat: the verdict in one sentence, then the first item only.

## 3. Preview for every outside write

The user must see what a write would do before it does it.

- **Kit apps** (scaffolded with a `/preview` page) already have it: `preview:<target>` makes the app do
  the work on real data and record each write on `/preview` instead (`app/core/outside.py`). Check
  that every caller passes a `summary` a person can check («Ada -> the Hot leads folder»); a caller
  without one is a one-line fix phase.
- **Older apps** get it as **one phase**, through the normal `run-phases` loop: the same compute path
  as writing; the planned writes recorded with a person-readable summary instead of sent; a page
  that lists them newest first; the same guard counting, so a loop opens the breaker in preview; a
  test that nothing leaves while preview is on. Its deploy needs the user's go, like any deploy.
- Switching preview on needs a go too (it is a production change), but it is the safe rung: say so.

## 4. Acceptance tasks

From the user's own words (REVIEW.md, the design's story of use, the reports), write 5–10 tasks they
really do — weekly, not once — each as: what they do, what they should see. For example: "make a new
folder for today's leads and see who lands in it". Show them the list; they add, remove and order it
before the session.

## 5. The session

With the user, on the live app, real data: they sign in, you guide one task at a time, one plain
step at a time. Each task ends as **done** or **stuck — where, and what they expected**. Every stuck line becomes one line of one fix
phase (criteria = what they expected), built through `run-phases`; the session resumes after it.

## 6. The ladder, one rung at a time

When preview has shown a target right for as long as *the user* wants, put that write switch to them:
what changes, for whom, how it is undone. On their go, switch it, watch `/health/ready` and the
guard for 24 hours, and say what happened. Then the next rung.

## 7. Close

Handover is done when every task is **done** by the user and every rung is on or left off by their
choice. Write `handover done YYYY-MM-DD` in `PROGRESS.md`, release the busy claim, and write one
report in `<project>/reports/` (what is on, what was left off and why, the tasks done). From then on the app's next
phases may be polish again.
