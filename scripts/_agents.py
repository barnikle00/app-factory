"""The agents the build loop can start: what each is called with, and how its end is read. `build-loop.py` runs them."""

from __future__ import annotations

import contextlib
import json
import re
import shlex
import shutil
from pathlib import Path

from _here import WINDOWS

# A classifier reviews each action, and what would need a person's permission is refused, not waited for.
# The task arrives on the agent's standard input: no length limit, no quoting, the same on every system.
CLAUDE = "claude -p --output-format json --permission-mode auto --permission-prompts none"
# Ready names for `--agent` and `--reviewer`. In any command {task} stands for the task (else it arrives on standard input),
# {said} for a file the agent writes its last message to, and {copy} for the folder the phase is built in.
NAMED = {
    "claude": CLAUDE,
    # As above: what would leave the sandbox is judged by Codex's own reviewer, never by nobody.
    "codex": "codex exec --approve-for-me --add-dir {copy} -o {said} -",
    # Works on its own inside the folder; what would need a person's permission is refused.
    "antigravity": "agy -p {task} --mode auto --output-format json",
}
LIMIT = re.compile(r"hit your [\w -]*limit|usage limit|rate[_ ]limit|out of (?:usage )?credits|RESOURCE_EXHAUSTED|"
                   r"quota (?:has been |was |is )?(?:exceeded|reached|exhausted)|exhausted your [\w -]*(?:quota|capacity)", re.I)
# The internet or the service was away. It says nothing about the agent, so it is waited for and never counted.
OFFLINE = re.compile(r"no connection\b|network (?:issue|error)|connection error|unable to connect|could ?n[o']t resolve host|fetch failed|"
                     r"getaddrinfo|ENOTFOUND|ENETUNREACH|ECONNRESET|ETIMEDOUT", re.I)


def command(line: str, task: str, last: Path, copy: Path) -> tuple[list[str], bool]:
    """What to start, and whether the task still has to be written to its standard input."""
    program, *rest = shlex.split(NAMED.get(line, line), posix=not WINDOWS)
    fill = {"{task}": task, "{said}": str(last), "{copy}": str(copy)}
    return [shutil.which(program) or program, *(fill.get(part, part) for part in rest)], "{task}" not in rest  # which() also finds claude.cmd


def outcome(said: str, code: int, last: Path) -> tuple[str, str]:
    """How an agent that ended by itself ended: «limit», «offline», «broken» or «ended», and its words."""
    failed = code != 0
    with contextlib.suppress(ValueError, AttributeError, StopIteration):  # one line of JSON at the end; without it only the exit code speaks
        result = json.loads(next(line for line in reversed(said.strip().splitlines()[-5:]) if line.startswith("{")))
        failed = failed or bool(result.get("is_error")) or result.get("status") == "ERROR"
        said = str(result["result"] if "result" in result else result.get("error") or result.get("response") or said)
    if not failed and last.is_file():
        said = last.read_text("utf-8", "replace") or said  # without what it did on the way there
    if failed:  # only a failed agent is asked why: a good one may well write about limits
        return "limit" if LIMIT.search(said[-3000:]) else "offline" if OFFLINE.search(said[-400:]) else "broken", said
    if LIMIT.search(said[-300:]) and len(said) < 600:  # a limit told politely: nothing but the notice, exit code 0
        return "limit", said
    return "ended", said
