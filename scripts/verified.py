#!/usr/bin/env python3
"""Run a factory project's verification command, and remember exactly what it passed on.

    scripts/verified.py <project> -- <verification command ...>

The commit lock (commit-gate.py) refuses a commit in a factory project unless what is being
committed is exactly what the tests last passed on. This is what records that: the command runs in
the project, and only when it exits 0 is the id of the working tree — everything `git add -A` would
stage, test artefacts included — written to .git/factory-verified. Change one line afterwards and
the id no longer matches.

Commit everything you tested. To commit only part of it, stash the rest before running the tests.

WHERE THE TESTS RUN (2026-11-28). Several sessions testing at once filled an 8 GB laptop
until it could not be used. With a test server named in
~/.config/factory/test-server.json the run goes there instead:

    {"host": "root@<ip>", "slots": 2, "send_also": ["/path/to/the/factory"]}

  1. The files the tree id covers (tracked and untracked, not ignored — what `git add -A` stages)
     are streamed over ssh as one tar to the same absolute path on the server. Anything that looks
     like a secret is never sent (.env, sessions, keys). `send_also` adds other folders the tests
     read by absolute path (the factory's own Playwright venv); their .venv is built on the server.
  2. The server rebuilds the project's .venv only when its requirements change.
  3. The command runs in one of the server's test slots; when all are taken it waits for one.
  4. The tree sent is recorded — only if nothing changed here while the server was testing.
  5. `verified.py --try <project> -- <command>` is a trial run (one test file, one test): it runs in the
     same place and records NOTHING, so a partial run can never unlock a commit.

THIS LAPTOP IS NOT A TEST LOCATION (2026-11-28). With a test server configured, a run that cannot
reach it is REFUSED — nothing runs here and nothing is recorded; wait for the connection and run it again.
There is no local fallback and no queue. Only a machine with NO config file (a cloud session, the factory's
own tests with a fake server) runs the command where it stands. The commit lock (commit-gate.py) refuses a
stamp made "here" on a machine that has the config.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git import git, git_dir, toplevel, working_tree_id  # noqa: E402
from _here import lock, posix_path, runnable, test_server_file  # noqa: E402

STAMP = "factory-verified"
CONFIG = test_server_file()
SSH = os.environ.get("FACTORY_SSH", "ssh")
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=4", "-o", "StrictHostKeyChecking=accept-new"]
# Never leaves the laptop, whatever .gitignore says.
SECRET = re.compile(r"(^|/)(\.env(\.(?!example$)[^/]*)?|[^/]*\.env|[^/]*\.session|[^/]*\.pem|[^/]*\.key|id_(rsa|ed25519|ecdsa)"
                    r"|credentials[^/]*\.json|\.claude/settings\.local\.json)$")
SKIP = re.compile(r"(^|/)(\.venv|node_modules|__pycache__|\.pytest_cache|\.ruff_cache)(/|$)")

# Runs on the server: $1 repo dir, $2 the command's folder, $3 slots, then the command.
REMOTE = r"""
set -e
R=$1; P=$2; SLOTS=$3; shift 3
export FACTORY_TEST_MACHINE=1  # this machine is there for the tests: split-tests.py may use all of it
# Playwright has no build for Ubuntu 26.04 yet; its 24.04 build runs there.
[ "$(. /etc/os-release 2>/dev/null; echo "$ID$VERSION_ID")" = ubuntu26.04 ] && export PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64
mkdir -p "$P"
find "$P" -mindepth 1 -maxdepth 1 ! -name .venv -exec rm -rf {} +
tar -xzf - -C / --no-same-owner
cd "$P"
if [ -n "$(ls requirements*.txt pyproject.toml 2>/dev/null)" ]; then
  PYV=3.11; [ -f .python-version ] && PYV=$(head -1 .python-version)
  H=$(cat requirements*.txt pyproject.toml uv.lock .python-version 2>/dev/null | sha256sum | cut -c1-16)
  if [ "$(cat .venv/.factory-req 2>/dev/null)" != "$H" ]; then
    echo "server: building this project's environment (its requirements changed) ..." >&2
    rm -rf .venv
    uv venv -q --python "$PYV" .venv
    if [ -f requirements-dev.txt ]; then uv pip install -q --python .venv/bin/python -r requirements-dev.txt
    elif [ -f requirements.txt ]; then uv pip install -q --python .venv/bin/python -r requirements.txt
    else uv pip install -q --python .venv/bin/python -e .; fi
    if .venv/bin/python -c "import playwright" 2>/dev/null; then .venv/bin/python -m playwright install chromium >&2; fi
    echo "$H" > .venv/.factory-req
  fi
fi
set +e
said=
while :; do
  for i in $(seq 1 "$SLOTS"); do
    flock -n -o -E 200 "/tmp/factory-slot-$i" "$@"; rc=$?
    [ "$rc" -ne 200 ] && exit "$rc"
  done
  [ -z "$said" ] && echo "server: all $SLOTS test slots are busy - waiting for one ..." >&2; said=1
  sleep 3
done
"""


def load_config() -> dict | None:
    if not CONFIG.is_file():
        return None
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    return cfg if cfg.get("host") else None


def files_to_send(folder: Path) -> list[Path]:
    """What the tree id covers under `folder`, minus secrets and build leftovers."""
    repo = toplevel(folder)
    if repo is None:
        return []
    rel = Path(os.path.relpath(folder, repo)).as_posix()
    spec = [] if rel == "." else ["--", rel]
    listed = git(repo, "ls-files", "-z", "-co", "--exclude-standard", *spec).stdout.split("\0")
    deleted = set(git(repo, "ls-files", "-z", "-d", *spec).stdout.split("\0"))
    return [repo / f for f in listed if f and f not in deleted and not SECRET.search(f) and not SKIP.search(f)]


def remote_path(root: str, local: Path) -> str:
    return root.rstrip("/") + posix_path(local)


def remote_command(cfg: dict, repo: Path, project: Path, command: list[str]) -> list[str]:
    root = cfg.get("root", "/")
    args = ["bash", "-c", REMOTE, "_", remote_path(root, repo), remote_path(root, project),
            str(int(cfg.get("slots", 2))), "bash", "-c", shlex.join(command)]
    # ssh joins its arguments with spaces for the remote shell: quote each one exactly once.
    return [SSH, *SSH_OPTS, cfg["host"], " ".join(shlex.quote(a) for a in args)]


def reachable(cfg: dict) -> bool:
    try:
        return subprocess.run([SSH, *SSH_OPTS, cfg["host"], "true"], capture_output=True,
                              timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@contextlib.contextmanager
def held(path: Path, name: str, waiting: str) -> Iterator[None]:
    """An exclusive lock on `path`; the OS releases it if this process dies, so it never sticks."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o666)
    try:
        if not lock(fd, wait=False):
            os.lseek(fd, 0, os.SEEK_SET)
            holder = os.read(fd, 300).decode(errors="replace").strip() or "another session"
            print(f"{waiting} — {holder} is testing now. This run starts when it ends; if your tool call "
                  f"has a time limit, run this command in the background.", flush=True)
            lock(fd, wait=True)
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, f"{name} (since {_dt.datetime.now():%H:%M})".encode())
        yield
    finally:
        os.close(fd)


def run_on_server(cfg: dict, repo: Path, project: Path, command: list[str]) -> int:
    root = cfg.get("root", "/")
    if root.rstrip("/") == "" and re.search(r"(^|@)(localhost|127\.0\.0\.1|::1)$", cfg["host"]):
        print("refusing: a test server on this laptop with root '/' would overwrite the project itself",
              file=sys.stderr)
        return 2
    files = files_to_send(project)  # the project's folder; a project inside a bigger repo sends only itself
    for extra in cfg.get("send_also", []):
        if Path(extra).is_dir():
            files += files_to_send(Path(extra))
    proc = subprocess.Popen(remote_command(cfg, repo, project, command), stdin=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        with tarfile.open(fileobj=proc.stdin, mode="w|gz") as tar:
            for f in files:
                with contextlib.suppress(FileNotFoundError):
                    tar.add(f, arcname=remote_path(root, f).lstrip("/"), recursive=False)
    except BrokenPipeError:
        pass
    finally:
        with contextlib.suppress(BrokenPipeError):
            proc.stdin.close()
    code = proc.wait()
    if code == 255:
        print("\nThe connection to the test server broke during the run.", file=sys.stderr)
    return code


def names_the_original(repo: Path, command: list[str]) -> Path | None:
    """The project this copy was made from (phase-tree.py), when the command would test that instead of the copy."""
    main = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip() or repo / ".git").parent
    if main == repo:
        return None
    said = " ".join(command).replace("\\", "/")  # on Windows a path is written C:\work, C:/work or /c/work
    names = "|".join(re.escape(p) for p in {posix_path(main), main.as_posix()})
    return main if re.search(rf"(?:{names})(?![\w-])", said) else None


def main(argv: list[str]) -> int:
    trying = len(argv) > 1 and argv[1] == "--try"  # a trial run: same place, nothing recorded
    if trying:
        argv = argv[:1] + argv[2:]
    if "--" not in argv or argv.index("--") != 2 or len(argv) < 4:
        print("usage: verified.py [--try] <project> -- <command ...>", file=sys.stderr)
        return 2
    project = Path(argv[1]).expanduser().resolve()
    command = argv[3:]
    repo = toplevel(project)
    if repo is None:
        print(f"{project} is not inside a git repository", file=sys.stderr)
        return 2
    if original := names_the_original(repo, command):
        print(f"NOT RUN — {repo.name} is a copy, and this command names the original, {original}: it would test the wrong "
              f"files. The command runs in the project's folder already; drop the `cd` or write this copy's path.", file=sys.stderr)
        return 2
    cfg = load_config()
    if cfg is None:
        where, sent = "here", None  # no test server configured on this machine
        print(f"verifying {repo.name}: {' '.join(command)}", flush=True)
        returncode = subprocess.run(runnable(command, project), cwd=project).returncode
    else:
        if not reachable(cfg):
            print(f"\nNOT RUN — the test server {cfg['host']} cannot be reached. Tests do not run on this "
                  f"laptop; wait for the connection (internet or VPN) and run it again. Nothing recorded.",
                  file=sys.stderr)
            return 3
        where = f"server {cfg['host']}"
        print(f"verifying {repo.name} on the test server {cfg['host']}: {' '.join(command)}", flush=True)
        with held(git_dir(repo) / "factory-run.lock", repo.name, "another run of this same folder is on the server"):
            sent = working_tree_id(repo)
            returncode = run_on_server(cfg, repo, project, command)
    if trying:
        print(f"\n(trial run on {where}: exit {returncode}; nothing recorded — only a full run without --try "
              f"unlocks a commit)")
        return returncode
    if returncode != 0:
        print(f"\nNOT VERIFIED — the command exited {returncode}. Nothing recorded; a commit of "
              f"this work will be refused until it passes.", file=sys.stderr)
        return returncode
    tree = working_tree_id(repo)
    if sent is not None and tree != sent:
        print("\nNOT VERIFIED — files here changed while the server was testing. Nothing recorded; "
              "run it again.", file=sys.stderr)
        return 1
    (git_dir(repo) / STAMP).write_text(json.dumps({
        "tree": tree, "command": command, "where": where,
        "at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
    }), encoding="utf-8")
    print(f"\nVERIFIED — tree {tree[:12]} recorded ({where}). Commit it as it is; any further change needs "
          f"another run.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
