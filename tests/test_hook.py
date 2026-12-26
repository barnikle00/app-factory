"""hook.py: Codex and Antigravity tell of a tool call in their own words; the same guards must answer, in the form each reads.
The messages are the ones their documents show (26 December 2026); neither program is started here."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import _here  # noqa: E402
import hook  # noqa: E402

CODEX = json.loads((ROOT / "hooks/codex.json").read_text("utf-8"))["hooks"]
ANTIGRAVITY = json.loads((ROOT / "hooks.json").read_text("utf-8"))["app-factory"]
BIG = "".join(f"x{i} = {i}\n" for i in range(600))


def wired(engine: str, event: str) -> str:
    [group] = (CODEX if engine == "codex" else ANTIGRAVITY)[event]
    return group["hooks"][0]["command"] if "hooks" in group else group["command"]


def told(engine: str, event: str, said: dict) -> subprocess.CompletedProcess:
    """Through the command the tool itself would run: Codex from anywhere, Antigravity from the plugin's folder."""
    shell = _here.git_bash() if _here.WINDOWS else "/bin/sh"
    return subprocess.run([shell, "-c", wired(engine, event)], input=json.dumps(said), capture_output=True, encoding="utf-8",
                          env={**os.environ, "PLUGIN_ROOT": str(ROOT)}, cwd=ROOT if engine == "antigravity" else Path(said["cwd"]))


def command(engine: str, text: str, cwd: Path) -> subprocess.CompletedProcess:
    said = {"tool_name": "Bash", "tool_input": {"command": text}} if engine == "codex" else \
        {"toolCall": {"id": "1", "name": "run_command", "args": {"CommandLine": text, "WaitMsBeforeAsync": 5000}}, "stepIdx": 1}
    return told(engine, "PreToolUse", {**said, "cwd": str(cwd)})


def refusal(engine: str, r: subprocess.CompletedProcess) -> str:
    """The reason, or nothing when the call goes through. In the form the tool reads: anything else would let it through."""
    if engine == "codex":
        assert r.returncode in (0, 2), r.stderr
        return r.stderr if r.returncode == 2 else ""
    assert r.returncode == 0, "Antigravity lets a call through when a hook fails"
    said = json.loads(r.stdout)
    return said["reason"] if said.get("decision") == "deny" else ""


@pytest.fixture
def app(tmp_path: Path) -> Path:
    repo = tmp_path / "app"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / ".factory").write_text("x\n")
    (repo / "app.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    return repo


@pytest.mark.parametrize("engine", ["codex", "antigravity"])
def test_the_commands_claude_code_refuses_are_refused_here_too(engine, app):
    assert "verified.py" in refusal(engine, command(engine, "git commit -m wip", app))
    assert "every process of that name" in refusal(engine, command(engine, "pkill node", app))
    assert "commit lock" in refusal(engine, command(engine, "git commit --dry-run --no-verify -m x", app))
    assert refusal(engine, command(engine, "ls -la", app)) == ""


@pytest.mark.parametrize("engine", ["codex", "antigravity"])
def test_a_commit_elsewhere_and_a_tool_that_is_not_a_command_pass(engine, app, tmp_path):
    (tmp_path / "plain").mkdir()
    subprocess.run(["git", "init", "-q"], cwd=tmp_path / "plain", check=True)
    assert refusal(engine, command(engine, "git commit -m wip", tmp_path / "plain")) == ""
    other = {"tool_name": "update_plan", "tool_input": {"plan": "git commit"}} if engine == "codex" else \
        {"toolCall": {"name": "search_web", "args": {"query": "pkill node"}}}
    assert refusal(engine, told(engine, "PreToolUse", {**other, "cwd": str(app)})) == ""


def test_codex_every_file_of_one_patch_is_checked(app):
    (app / "small.py").write_text("y = 1\n")
    (app / "big name.py").write_text(BIG)
    (app / "moved.py").write_text(BIG)
    patch = ("*** Begin Patch\n*** Update File: small.py\n@@\n-y = 0\n+y = 1\n*** Add File: big name.py\n+x0 = 0\n"
             "*** Update File: gone.py\n*** Move to: moved.py\n*** Delete File: old.py\n*** End Patch\n")
    r = told("codex", "PostToolUse", {"tool_name": "apply_patch", "tool_input": {"command": patch}, "cwd": str(app)})
    assert r.returncode == 2 and "big name.py" in r.stderr and "moved.py" in r.stderr and "small.py" not in r.stderr


def test_antigravity_hears_of_a_file_it_wrote_and_keeps_the_tools_own_answer(app):
    (app / "big.py").write_text(BIG)
    for path in ("big.py", str(app / "big.py")):
        said = {"toolCall": {"name": "write_file", "args": {"Path": path, "Content": "…"}}, "result": "Wrote it.", "cwd": str(app)}
        r = told("antigravity", "PostToolUse", said)
        assert r.returncode == 0 and re.match(r"Wrote it\.\n\n.*checks on this edit", json.loads(r.stdout)["overwriteResult"])
    assert json.loads(told("antigravity", "PostToolUse", {**said, "error": "no such folder"}).stdout) == {}
    said["toolCall"]["args"]["Path"] = "app.py"
    assert json.loads(told("antigravity", "PostToolUse", said).stdout) == {}


def test_the_note_at_the_start_reaches_both(app, tmp_path):
    codex = told("codex", "SessionStart", {"source": "startup", "cwd": str(app)})
    assert "app" in json.loads(codex.stdout)["hookSpecificOutput"]["additionalContext"]
    ag = told("antigravity", "SessionStart", {"cwd": "", "workspacePaths": [str(app)]})
    assert "app" in json.loads(ag.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
    (tmp_path / "empty").mkdir()
    assert told("codex", "SessionStart", {"cwd": str(tmp_path / "empty")}).stdout == ""
    assert json.loads(told("antigravity", "SessionStart", {"cwd": str(tmp_path / "empty")}).stdout) == {}


def test_a_guard_that_could_not_do_its_work_is_not_silent(monkeypatch, tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/mute.py").write_text("raise SystemExit(1)\n")
    monkeypatch.setattr(hook, "ROOT", tmp_path)
    monkeypatch.setattr(hook, "guards", lambda _event: ["mute.py"])
    refused, objections, _ = hook.ask("PreToolUse", [{"cwd": str(tmp_path)}])
    assert not refused and "mute.py ended with exit code 1 and did NOT check" in objections


def test_it_runs_what_claude_code_runs_and_the_manifests_carry_one_version():
    assert hook.guards("PreToolUse") == ["commit-gate.py", "bash-guard.py"] and hook.guards("SessionStart") == ["factory-brief.py"]
    assert hook.guards("PostToolUse") == ["lint-touched.py", "size-guard.py", "adr-check.py", "ds-lint.py"]
    read = lambda f: json.loads((ROOT / f).read_text("utf-8"))  # noqa: E731
    claude, codex, antigravity = (read(f".{e}-plugin/plugin.json") for e in ("claude", "codex", "antigravity"))
    assert claude["version"] == codex["version"] == antigravity["version"] and claude["name"] == codex["name"] == antigravity["name"]
    assert (ROOT / codex["hooks"]).is_file() and (ROOT / codex["skills"]).is_dir()
    [entry] = read(".agents/plugins/marketplace.json")["plugins"]
    assert entry["name"] == claude["name"] and (ROOT / entry["source"]["path"] / ".codex-plugin/plugin.json").is_file()
    assert set(CODEX) == set(ANTIGRAVITY) == set(json.loads((ROOT / "hooks/hooks.json").read_text("utf-8"))["hooks"])
