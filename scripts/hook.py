#!/usr/bin/env python3
"""The factory's hooks for an agent that is not Claude Code: `hook.py codex|antigravity <event>`.

The guards are written once, for the message Claude Code sends, and `hooks/hooks.json` says which run when.
Codex and Antigravity say the same things in other words. This turns their message into that one, runs the
same guards in the same order, and gives the answer in the form they read:

  Codex        a command arrives as Claude Code's does; an edit arrives as one patch that may name many files.
               Exit 2 with the reason on stderr refuses, or hands a finding back.
  Antigravity  run_command, write_file and edit_file, with other field names. The answer is JSON with exit 0:
               any other exit code lets the call through, so a refusal must never be one.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = re.compile(r"/scripts/([\w-]+\.py)")
PATCHED = re.compile(r"^\*\*\* (?:Add File|Update File|Move to): (.+?)\s*$", re.M)
KINDS = {"PreToolUse": "Bash", "PostToolUse": "Edit"}


def guards(event: str) -> list[str]:
    """The scripts Claude Code runs for this event, read from its own wiring: there is no second list."""
    wired = json.loads((ROOT / "hooks" / "hooks.json").read_text("utf-8"))["hooks"].get(event, [])
    kind = KINDS.get(event)
    return [SCRIPT.search(h["command"])[1] for group in wired for h in group["hooks"]
            if kind is None or kind in group.get("matcher", kind).split("|")]


def commands_and_files(engine: str, said: dict) -> tuple[str | None, list[str]]:
    """What the tool call was: a shell command, or the files it wrote."""
    if engine == "antigravity":
        call = said.get("toolCall") or {}
        args = call.get("args") or {}
        if call.get("name") == "run_command":
            return args.get("CommandLine") or "", []
        if call.get("name") in ("write_file", "edit_file"):
            return None, [args["Path"]] if args.get("Path") else []
        return None, []
    text = said.get("tool_input") or {}
    text = text.get("command") or "" if isinstance(text, dict) else str(text)
    if said.get("tool_name") == "Bash":
        return text, []
    return None, list(dict.fromkeys(PATCHED.findall(text)))


def messages(engine: str, event: str, said: dict) -> list[dict]:
    """The same event as Claude Code would have told it: one message, or one for each file. None: nothing for a guard."""
    folders = [f for f in (said.get("cwd"), *(said.get("workspacePaths") or [])) if f]
    cwd = folders[0] if folders else "."
    if event == "SessionStart":
        return [{"hook_event_name": event, "cwd": f} for f in dict.fromkeys(folders or [cwd])]
    command, files = commands_and_files(engine, said)
    if event == "PreToolUse":
        return [] if command is None else [
            {"hook_event_name": event, "cwd": cwd, "tool_name": "Bash", "tool_input": {"command": command}}]
    return [{"hook_event_name": event, "cwd": cwd, "tool_name": "Edit",
             "tool_input": {"file_path": str(Path(cwd) / f)}} for f in files]


def ask(event: str, said: list[dict]) -> tuple[bool, str, str]:
    """(whether a guard refused, everything they objected to, what they want the agent to know)"""
    refused, objections, notes = False, [], []
    for message in said:
        for guard in guards(event):
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / guard)], input=json.dumps(message),
                               capture_output=True, encoding="utf-8", errors="replace", cwd=ROOT, env={**os.environ, "PYTHONUTF8": "1"})
            refused = refused or r.returncode == 2
            if r.returncode:  # 2 refuses; anything else is a warning, or a guard that could not run: never silent
                objections.append(r.stderr.strip() or f"{guard} ended with exit code {r.returncode} and did NOT check this.")
            elif r.stdout.strip():
                notes.append(json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])
    return refused, "\n\n".join(objections), "\n\n".join(dict.fromkeys(notes))


def answer_codex(event: str, refused: bool, objections: str, notes: str) -> int:
    if notes:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": notes}}))
    if objections:
        print(objections, file=sys.stderr)
    return 2 if refused else 1 if objections else 0


def answer_antigravity(event: str, refused: bool, objections: str, notes: str, said: dict) -> int:
    out: dict = {}
    if event == "PreToolUse" and refused:
        out = {"decision": "deny", "reason": objections}
    elif event == "PostToolUse" and objections:  # the only way to say something after an edit is to add it to the tool's answer
        out = {"overwriteResult": f"{said.get('result') or ''}\n\nThe app factory's checks on this edit:\n{objections}".strip()}
    elif event == "SessionStart" and notes:
        out = {"injectSteps": [{"systemMessage": {"systemMessage": notes}}]}
    print(json.dumps(out))
    return 0


def main(argv: list[str]) -> int:
    engine, event = argv
    try:
        said = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except ValueError:
        said = {}
    if not isinstance(said, dict):
        said = {}
    if event == "PostToolUse" and said.get("error"):
        said = {**said, "toolCall": {}}  # the edit failed: there is nothing to check
    result = ask(event, messages(engine, event, said))
    return answer_codex(event, *result) if engine == "codex" else answer_antigravity(event, *result, said)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("codex", "antigravity"):
        print("hook.py codex|antigravity <event>: a hook; it reads the tool's message on standard input", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1:]))
