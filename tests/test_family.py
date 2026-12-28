"""A family of processes: start a child so that what it goes on to start can be found, and end them all.

`launch.py` branched on `os.name` in `_spawn` and `_stop_tree` and carried the Windows job-object calls inline,
so the Windows half could only be tried on Windows and the POSIX half only elsewhere. Each platform is now a
class with one contract, `start` and `stop`. POSIX is tried here with real processes. Windows takes the things it
touches (the job-object calls, `Popen`, `taskkill`) as arguments, so its decisions are tried here too, with
stand-ins that record what they were asked; that the real calls do what the stand-ins say is the Windows loop's.

**Technical, so in tests and not in the spec:** an author is told that a run's processes are all ended when it is
interrupted (`dev07-1-3-ur12`); which system call ends them is not something they are told.
"""

import ast
import inspect
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from plumb import family

SRC = Path(family.__file__).parent
POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="reads the process table and signals a group")
SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


def _gone(pid: int, seconds: float = 8.0) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not family.alive(pid):
            return True
        time.sleep(0.05)
    return False


# ---- which platform ---------------------------------------------------------------------------


def test_nt_is_windows_and_anything_else_is_posix():
    assert isinstance(family.for_os("nt"), family.Windows)
    assert isinstance(family.for_os("posix"), family.Posix)
    assert isinstance(family.for_os("java"), family.Posix)


def test_both_platforms_keep_one_contract():
    for name in ("start", "stop"):
        assert inspect.signature(getattr(family.Posix, name)).parameters.keys() == \
            inspect.signature(getattr(family.Windows, name)).parameters.keys(), name


def test_the_module_level_calls_ask_the_platform_this_runs_on(monkeypatch):
    seen = []

    class Fake:
        def start(self, *args, **kwargs):
            seen.append(("start", args, kwargs)); return "child"

        def stop(self, child):
            seen.append(("stop", child))

    monkeypatch.setattr(family, "for_os", lambda name: Fake())
    assert family.spawn(["x"], cwd="/") == "child"
    family.stop_tree("child")
    assert seen == [("start", (["x"],), {"cwd": "/"}), ("stop", "child")]


# ---- POSIX, with real processes ---------------------------------------------------------------


@POSIX_ONLY
def test_a_child_leads_a_session_and_a_group_of_its_own():
    child = family.Posix().start(SLEEP)
    try:
        assert child._plumb_group == child.pid
        assert os.getpgid(child.pid) == child.pid != os.getpgid(0)
    finally:
        family.Posix().stop(child)
        child.wait()


@POSIX_ONLY
def test_a_caller_that_says_no_session_gets_no_group_recorded():
    child = family.Posix().start(SLEEP, start_new_session=False)
    try:
        assert not hasattr(child, "_plumb_group")
        assert os.getpgid(child.pid) == os.getpgid(0)
    finally:
        family.Posix().stop(child)
        child.wait()


@POSIX_ONLY
def test_stopping_a_child_ends_what_it_started(tmp_path):
    marker = tmp_path / "grandchild"
    code = ("import subprocess, sys, time\n"
            f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            f"open({str(marker)!r}, 'w').write(str(p.pid))\n"
            "time.sleep(60)\n")
    child = family.Posix().start([sys.executable, "-c", code])
    try:
        deadline = time.time() + 10
        while not marker.exists() and time.time() < deadline:
            time.sleep(0.05)
        grandchild = int(marker.read_text())
        assert family.alive(grandchild), "the premise: the grandchild is running"
        family.Posix().stop(child)
        child.wait()
        assert _gone(grandchild), "what the child started was left running"
    finally:
        child.poll()


@POSIX_ONLY
def test_stopping_reaches_a_descendant_that_left_the_group(tmp_path):
    """A test that made a session of its own is out of the group and still somebody's descendant."""
    marker = tmp_path / "gone"
    code = ("import os, subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)\n"
            f"open({str(marker)!r}, 'w').write(str(p.pid))\n"
            "time.sleep(60)\n")
    child = family.Posix().start([sys.executable, "-c", code])
    try:
        deadline = time.time() + 10
        while not marker.exists() and time.time() < deadline:
            time.sleep(0.05)
        left = int(marker.read_text())
        assert os.getpgid(left) != child._plumb_group, "the premise: it is out of the group"
        family.Posix().stop(child)
        child.wait()
        assert _gone(left), "a descendant that left the group was not found by the tree"
    finally:
        child.poll()


@POSIX_ONLY
def test_stopping_a_child_that_has_already_gone_is_not_an_error():
    child = family.Posix().start([sys.executable, "-c", "pass"])
    child.wait()
    family.Posix().stop(child)


@POSIX_ONLY
def test_a_group_with_nobody_in_it_is_not_alive_and_no_group_is_not_alive():
    assert family.group_alive(None) is False
    child = family.Posix().start([sys.executable, "-c", "pass"])
    child.wait()
    assert family.group_alive(child.pid) is False


@POSIX_ONLY
def test_a_group_is_alive_while_any_process_is_in_it():
    child = family.Posix().start(SLEEP)
    try:
        assert family.group_alive(child.pid) is True
    finally:
        family.Posix().stop(child)
        child.wait()


@POSIX_ONLY
def test_a_zombie_is_not_alive():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            if Path(f"/proc/{child.pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                break
        except OSError:
            break
        time.sleep(0.02)
    try:
        assert family.alive(child.pid) is False
    finally:
        child.wait()


@POSIX_ONLY
def test_a_process_that_does_not_exist_is_not_alive():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert family.alive(child.pid) is False


@POSIX_ONLY
def test_the_tree_is_every_descendant_and_not_the_root(tmp_path):
    marker = tmp_path / "kid"
    code = ("import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            f"open({str(marker)!r}, 'w').write(str(p.pid))\n"
            "time.sleep(60)\n")
    child = subprocess.Popen([sys.executable, "-c", code])
    try:
        deadline = time.time() + 10
        while not marker.exists() and time.time() < deadline:
            time.sleep(0.05)
        kid = int(marker.read_text())
        tree = family.process_tree(child.pid)
        assert kid in tree and child.pid not in tree
    finally:
        family.Posix().stop(child)
        child.wait()


@pytest.mark.parametrize("failure", [OSError("no ps"), subprocess.TimeoutExpired("ps", 10), KeyboardInterrupt()])
def test_a_process_table_that_cannot_be_read_is_an_empty_tree(monkeypatch, failure):
    """A second Ctrl-C while the tree is read must not abandon the stop: the child alone is better than nothing."""
    def refuse(*args, **kwargs):
        raise failure
    monkeypatch.setattr(family.subprocess, "run", refuse)
    assert family.process_tree(1) == []


def test_a_line_in_the_process_table_that_is_not_a_pair_of_numbers_is_ignored(monkeypatch):
    table = "  10  1\n  junk\n  11 10\n  x  y\n  12 11\n"
    monkeypatch.setattr(family.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=table))
    assert family.process_tree(10) == [11, 12]
    assert family.process_tree(99) == []


# ---- Windows, with stand-ins ------------------------------------------------------------------


class Kernel:
    """What the job-object calls were asked, and the job they hand out."""

    def __init__(self, job="job-1"):
        self.job, self.held, self.ended = job, [], []

    def holding(self, pid):
        self.held.append(pid)
        return self.job

    def end(self, job):
        self.ended.append(job)


class Popped:
    def __init__(self, *args, **kwargs):
        self.args, self.kwargs, self.pid = args, kwargs, 4242


def _windows(kernel=None, runs=None):
    kernel = kernel or Kernel()
    runs = [] if runs is None else runs
    return family.Windows(jobs=kernel, popen=Popped, run=lambda *a, **k: runs.append((a, k))), kernel, runs


def test_a_child_is_put_in_a_job_and_is_not_given_a_session():
    one, kernel, _ = _windows()
    child = one.start(["x"], cwd="/")
    assert kernel.held == [4242] and child._plumb_job == "job-1"
    assert child.kwargs == {"cwd": "/"}, "start_new_session means nothing here and must not be passed"


def test_a_child_that_could_not_be_put_in_a_job_still_runs_and_is_marked_so():
    """Not having a job is no reason to refuse a run (a launcher already inside a job that does not nest)."""
    one, _, _ = _windows(Kernel(job=None))
    assert one.start(["x"])._plumb_job is None


def test_stopping_ends_the_job_and_then_asks_taskkill_for_the_tree():
    one, kernel, runs = _windows()
    child = one.start(["x"])
    one.stop(child)
    assert kernel.ended == ["job-1"]
    assert runs[0][0] == (["taskkill", "/F", "/T", "/PID", "4242"],)


def test_stopping_a_child_in_no_job_still_asks_taskkill_and_ends_no_job():
    one, kernel, runs = _windows(Kernel(job=None))
    child = one.start(["x"])
    one.stop(child)
    assert kernel.ended == []
    assert runs and runs[0][0][0][:2] == ["taskkill", "/F"]


def test_a_child_that_never_went_through_start_is_stopped_by_taskkill_alone():
    one, kernel, runs = _windows()
    one.stop(Popped())
    assert kernel.ended == [] and len(runs) == 1


def test_windows_never_signals_a_process_or_a_group(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a signal was sent on the Windows path")
    monkeypatch.setattr(os, "kill", refuse)
    if hasattr(os, "killpg"):
        monkeypatch.setattr(os, "killpg", refuse)
    one, _, _ = _windows()
    one.stop(one.start(["x"]))


# ---- the orchestration and the launchers hold no platform ------------------------------------


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def test_launch_does_not_ask_which_platform_it_is_on():
    source = (SRC / "launch.py").read_text(encoding="utf-8")
    assert "os.name" not in source and "ctypes" not in source and "taskkill" not in source
    assert "killpg" not in source and "SIGKILL" not in source


@pytest.mark.parametrize("name", ("python", "java", "dotnet"))
def test_a_launcher_does_not_signal_or_ask_the_platform(name):
    source = (SRC / "launchers" / f"{name}.py").read_text(encoding="utf-8")
    assert "os.name" not in source and "killpg" not in source and "taskkill" not in source


def test_the_platform_is_chosen_in_one_place():
    names = [n for n in ast.walk(_tree(SRC / "family.py"))
             if isinstance(n, ast.Attribute) and n.attr == "name" and isinstance(n.value, ast.Name) and n.value.id == "os"]
    assert len(names) == 1, "family.py asks os.name once, in the module-level functions that pick a platform"


def test_the_windows_class_holds_no_ctypes_and_the_jobs_wrapper_is_the_one_that_does():
    tree = _tree(SRC / "family.py")
    holders = {c.name for c in tree.body if isinstance(c, ast.ClassDef)
               for n in ast.walk(c) if isinstance(n, (ast.Import, ast.ImportFrom))
               and any((a.name or "").startswith("ctypes") for a in getattr(n, "names", [])) or
               (isinstance(n, ast.ImportFrom) and n.module == "ctypes")}
    assert holders == {"Jobs"}, holders

