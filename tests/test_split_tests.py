"""split-tests.py — a suite in parts unlocks commits, so it must be exactly as strict as one run."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "split-tests.py"


def split(project: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "FACTORY_TIMES_DIR": str(project.parent / "times")}
    return subprocess.run([sys.executable, str(SCRIPT), "--parts", "3", *args], cwd=project, env=env,
                          capture_output=True, text=True)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    tests = tmp_path / "app" / "tests"
    tests.mkdir(parents=True)
    for i in range(5):
        (tests / f"test_{i}.py").write_text(f"def test_a(): assert True\ndef test_b(): assert {i} >= 0\n")
    return tmp_path / "app"


def test_every_test_runs_once_and_the_count_is_said(project: Path):
    r = split(project)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "10 passed" in r.stdout and "10 of the 10 tests pytest lists, in 3 parts" in r.stdout


def test_one_failing_test_in_one_part_fails_the_run_and_is_shown(project: Path):
    (project / "tests/test_3.py").write_text("def test_a(): assert 'this' == 'that'\n")
    r = split(project)
    assert r.returncode == 1 and "1 failed, 8 passed" in r.stdout and "'this' == 'that'" in r.stdout


def test_a_part_that_dies_quietly_with_exit_0_fails_the_run(project: Path):
    (project / "tests/test_2.py").write_text("import os\ndef test_a(): os._exit(0)\ndef test_b(): pass\n")
    r = split(project)
    assert r.returncode == 1 and "NEVER RAN" in r.stdout and "test_2.py::test_b" in r.stdout


def test_a_test_that_vanishes_from_its_part_fails_the_run(project: Path):
    (project / "conftest.py").write_text(
        "def pytest_collection_modifyitems(config, items):\n"
        "    if not config.option.collectonly:\n"
        "        items[:] = [i for i in items if 'test_4.py::test_b' not in i.nodeid]\n")
    r = split(project)
    assert r.returncode == 1 and "NEVER RAN: 1: tests/test_4.py::test_b" in r.stdout


def test_a_file_that_cannot_be_imported_stops_the_run(project: Path):
    (project / "tests/test_1.py").write_text("import no_such_module\n")
    r = split(project)
    assert r.returncode != 0 and "no_such_module" in r.stdout


def test_a_project_with_no_tests_is_not_a_pass(tmp_path: Path):
    (tmp_path / "app").mkdir()
    assert split(tmp_path / "app").returncode != 0


def test_files_the_project_names_its_own_way_are_found(project: Path):
    """The hand-made splits looked for test_*.py; pytest's own list also has what the project configured."""
    (project / "pytest.ini").write_text("[pytest]\npython_files = test_*.py check_*.py\n")
    (project / "tests/check_more.py").write_text("def test_c(): pass\n")
    assert "11 passed" in split(project).stdout


def test_skipped_tests_are_counted_and_an_error_in_setup_fails(project: Path):
    (project / "tests/test_0.py").write_text("import pytest\n@pytest.mark.skip\ndef test_a(): pass\n")
    r = split(project)
    assert r.returncode == 0 and "8 passed, 1 skipped" in r.stdout
    (project / "tests/test_0.py").write_text(
        "import pytest\n@pytest.fixture\ndef broken(): raise RuntimeError('no database')\ndef test_a(broken): pass\n")
    r = split(project)
    assert r.returncode == 1 and "no database" in r.stdout


def test_each_part_has_a_temp_folder_of_its_own(project: Path):
    body = "import tempfile, pathlib\ndef test_a():\n    p = pathlib.Path(tempfile.gettempdir()) / 'fixed-name'\n    p.mkdir()\n"
    for f in (project / "tests").glob("test_*.py"):
        f.unlink()
    for i in range(3):
        (project / f"tests/test_{i}.py").write_text(body)
    assert "3 passed" in split(project).stdout


def test_options_after_the_dashes_reach_the_listing_and_the_parts(project: Path):
    r = split(project, "--", "-k", "test_a")
    assert r.returncode == 0 and "5 of the 5 tests" in r.stdout


def test_in_limits_the_run_to_a_folder(project: Path):
    (project / "other").mkdir()
    (project / "other/test_z.py").write_text("def test_z(): assert False\n")
    r = split(project, "--in", "tests")
    assert r.returncode == 0 and "10 of the 10 tests" in r.stdout


def test_the_times_of_a_good_run_are_kept_and_the_next_deal_uses_them(project: Path):
    split(project)
    [kept] = (project.parent / "times").glob("*.json")
    assert set(json.loads(kept.read_text())["times"]) == {f"tests/test_{i}.py" for i in range(5)}
    spec = importlib.util.spec_from_file_location("split_tests", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    files = Counter({"slow": 1, "a": 1, "b": 1, "c": 1, "new": 50})
    hands = mod.deal(files, {"slow": 9.0, "a": 3.0, "b": 3.0, "c": 3.0}, 3)
    assert sorted(f for h in hands for f in h) == sorted(files)  # nothing lost in the deal
    assert mod.deal(files, {}, 3)[0] == ["new"]  # never timed: the number of tests stands in
    assert ["slow"] in mod.deal(Counter({"slow": 1, "a": 1, "b": 1, "c": 1}), {"slow": 9.0, "a": 3.0, "b": 3.0, "c": 3.0}, 2)


def test_the_times_of_a_red_run_are_kept_too_when_every_test_ran(project: Path):
    (project / "tests/test_3.py").write_text("def test_a(): assert False\n")
    assert split(project).returncode == 1
    [kept] = (project.parent / "times").glob("*.json")
    kept = json.loads(kept.read_text())
    assert set(kept["times"]) == {f"tests/test_{i}.py" for i in range(5)}
    assert kept["hands"] == []  # a red deal is not one to repeat


def test_the_deal_of_the_last_green_run_is_used_again_until_it_no_longer_fits(project: Path):
    split(project)
    [kept] = (project.parent / "times").glob("*.json")
    first = json.loads(kept.read_text())
    assert sorted(f for h in first["hands"] for f in h) == [f"tests/test_{i}.py" for i in range(5)]
    first["times"] = {f: t for t, f in enumerate(sorted(first["times"]), 1)}  # other times: a fresh deal would differ
    first["hands"] = [["tests/test_1.py", "tests/test_2.py"], ["tests/test_0.py", "tests/test_3.py"], ["tests/test_4.py"]]
    kept.write_text(json.dumps(first))
    assert split(project).returncode == 0
    assert json.loads(kept.read_text())["hands"] == first["hands"]

    spec = importlib.util.spec_from_file_location("split_tests", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    old, times = [["a", "gone"], ["b"]], {"a": 4.0, "b": 5.0}
    assert mod.again(old, Counter({"a": 4, "b": 5, "new": 1}), times, 2) == [["a", "new"], ["b"]]
    slow = Counter({"a": 1, "b": 1, "c": 1, "d": 1})
    assert mod.again([["a", "b", "c"], ["d"]], slow, dict.fromkeys("abcd", 3.0), 2) == mod.deal(slow, dict.fromkeys("abcd", 3.0), 2)
    assert mod.again(old, Counter({"b": 1, "c": 1}), {"b": 5.0}, 2) == [["c"], ["b"]]
    assert len(mod.again(old, Counter({"a": 1, "b": 1, "c": 1}), {}, 3)) == 3  # another number of parts


NOTE = "import pathlib, time\ndef test_a():\n    with open({log!r}, 'a') as f: f.write({name!r} + ' ')\n"


def test_inside_a_part_files_keep_the_order_of_one_long_run(project: Path):
    log = project.parent / "log"
    for i, wait in enumerate((0, 0.3, 0.1, 0.4, 0.2)):  # a deal by weight would start with the slowest
        (project / f"tests/test_{i}.py").write_text(NOTE.format(log=str(log), name=str(i)) + f"    time.sleep({wait})\n")
    for _ in range(2):  # the second run knows the times
        log.unlink(missing_ok=True)
        assert split(project, "--parts", "1").returncode == 0
        assert log.read_text().split() == list("01234")


def test_a_file_that_measures_time_runs_after_the_others_with_nothing_beside_it(project: Path):
    log = project.parent / "log"
    for i in range(5):
        (project / f"tests/test_{i}.py").write_text(NOTE.format(log=str(log), name=str(i)) + "    time.sleep(0.2)\n")
    first = project / "tests/test_0.py"
    first.write_text("# RUN-ALONE: a click under 800 ms\n" + first.read_text())
    r = split(project)
    assert r.returncode == 0 and "in 4 parts" in r.stdout and "the last part ran alone: 1 files" in r.stdout, r.stdout
    assert log.read_text().split()[-1] == "0"
    first.write_text(first.read_text() + "    assert False\n")
    assert split(project).returncode == 1  # alone is not excused


@pytest.mark.skipif(os.name == "nt", reason="no shared test server runs Windows")
def test_a_second_suite_on_the_machine_waits_for_the_first(project: Path):
    import fcntl
    env = {k: v for k, v in os.environ.items() if k != "FACTORY_SPLIT_OUT"} | {"FACTORY_TIMES_DIR": str(project.parent / "times")}
    with (project.parent / "split-tests.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        second = subprocess.Popen([sys.executable, str(SCRIPT)], cwd=project, env=env, stdout=subprocess.PIPE, text=True)
        assert "waiting for it" in second.stdout.readline()
        with pytest.raises(subprocess.TimeoutExpired):
            second.wait(1)
    out, _ = second.communicate(timeout=60)
    assert second.returncode == 0 and "10 passed" in out


def test_a_test_that_holds_the_run_up_is_named(project: Path):
    (project / "conftest.py").write_text(
        "import pytest\n"
        "@pytest.hookimpl(tryfirst=True)\n"
        "def pytest_runtest_logreport(report):\n"
        "    if 'test_2.py::test_a' in report.nodeid and report.when == 'call': report.duration = 90.0\n")
    r = split(project)
    assert r.returncode == 0 and "HEAVY: tests/test_2.py::test_a: 90s, 100% of all the work" in r.stdout, r.stdout
    assert r.stdout.count("HEAVY") == 1


@pytest.mark.parametrize(("cores", "memory", "all_of_it", "parts"), [
    (8, 8, False, 2), (8, 16, False, 4), (4, 16, False, 2), (2, 4, False, 1), (1, 1, False, 1), (16, 64, False, 4),
    (4, 7.6, True, 4), (2, 64, True, 2),
])
def test_a_person_s_own_computer_keeps_room_for_their_work(cores, memory, all_of_it, parts):
    spec = importlib.util.spec_from_file_location("split_tests", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.room(cores, memory, all_of_it) == parts


def test_the_memory_of_this_machine_is_known():
    spec = importlib.util.spec_from_file_location("split_tests", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert 0.5 < mod.memory_gb() < 100_000
