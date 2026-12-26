"""_agents.py: how each agent is called, and how its end is read. No agent is started here."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import _agents  # noqa: E402

TASK = 'Build phase 07.\nTwo lines, "quotes" and {said}.'
NONE = Path("no-such-file")


def test_codex_gets_the_task_on_its_input_the_copy_and_a_place_for_its_last_word():
    line, by_stdin = _agents.command("codex", TASK, Path("a b.last"), Path("shop-phase-07"))
    assert line[1:] == ["exec", "--approve-for-me", "--add-dir", "shop-phase-07", "-o", "a b.last", "-"] and by_stdin


def test_antigravity_gets_the_task_as_one_argument():
    line, by_stdin = _agents.command("antigravity", TASK, NONE, NONE)
    assert line[line.index("-p") + 1] == TASK and not by_stdin


def test_claude_and_a_command_of_ones_own_read_their_input():
    assert _agents.command("claude", TASK, NONE, NONE)[0][1] == "-p" and _agents.command("claude", TASK, NONE, NONE)[1]
    assert _agents.command("no-such-agent --quiet", TASK, NONE, NONE) == (["no-such-agent", "--quiet"], True)


def test_no_ready_name_switches_every_question_off():
    for line in _agents.NAMED.values():
        assert "dangerously" not in line and "danger-full-access" not in line and "bypass" not in line


@pytest.mark.parametrize(("said", "code", "how"), [
    ("ERROR: You've hit your usage limit. Try again at 8 PM.", 1, "limit"),
    (json.dumps({"status": "ERROR", "error": "RESOURCE_EXHAUSTED: quota exceeded", "response": ""}), 1, "limit"),
    (json.dumps({"status": "ERROR", "error": "individual quota reached, resets in 3h"}), 0, "limit"),
    (json.dumps({"status": "ERROR", "error": "getaddrinfo ENOTFOUND"}), 1, "offline"),
    (json.dumps({"status": "ERROR", "error": "invalid model selection"}), 1, "broken"),
    ("not signed in", 1, "broken"),
    (json.dumps({"is_error": True, "result": "You've hit your session limit"}), 0, "limit"),
])
def test_how_it_ended(said, code, how):
    assert _agents.outcome(said, code, NONE)[0] == how


def test_what_it_said(tmp_path):
    ok = json.dumps({"status": "SUCCESS", "response": "VERDICT: pass"})
    assert _agents.outcome(ok + "\nnotice: one tool was refused\n", 0, NONE) == ("ended", "VERDICT: pass")
    assert _agents.outcome(json.dumps({"result": "done"}), 0, NONE) == ("ended", "done")
    last = tmp_path / "last"
    last.write_text("VERDICT: fail", "utf-8")
    assert _agents.outcome("the task said: VERDICT: pass\nand a long way there", 0, last) == ("ended", "VERDICT: fail")
