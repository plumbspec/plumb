"""Two runs of one project at once (`dev07-3-2-sr3`, `dev07-2-3-sr07`, `dev07-2-3-sr08`, `dev07-5-3-ur8`).

The run directory was keyed by the project's path alone, so a second board began over the first's
run file and manifest, and a board begun during a mutation run restored the parked original from
under it. Each run now has a directory of its own, and a run in progress is told apart from a dead
one by the process being alive, never by the file it left.
"""

import os
import subprocess
import sys
import time

import pytest

from plumb import launch, runs
from plumb.launchers import java as java_launcher
from plumb.adapters.python.mutation import RESCUE
from plumb.config import Config

SRC = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "plumb.toml").write_text("")
    return root


def _sleeper():
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])


def _gone_pid():
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    return done.pid


def _plant(root, *, pid, mutating=False, ended=False, start=None):
    """A run directory somebody else began, as a previous process would have left it."""
    one = runs.project_dir(root) / f"{time.time_ns():020x}-{pid}"
    one.mkdir(parents=True)
    runs.write_owner(one, runs.stamp(pid=pid, mutating=mutating))
    if ended:
        runs.end(one)
    return one


@pytest.mark.proves("dev07-3-2", depth="unit")
def test_two_runs_of_one_project_each_get_a_directory_of_their_own(project):
    """Written into one, nothing appears in the other: that is what `sr3` is."""
    first = runs.begin(project)
    second = runs.begin(project)

    assert first != second
    assert first.parent == second.parent == runs.project_dir(project)
    (first / "manifest.json").write_text("one")
    (second / "manifest.json").write_text("two")
    assert (first / "manifest.json").read_text() == "one", (
        "the second run began over the first's manifest and a board answered for the wrong run")


@pytest.mark.proves("dev07-3-2", depth="unit")
def test_the_latest_run_is_the_last_to_end_and_not_one_in_progress(project):
    done = runs.begin(project)
    (done / "manifest.json").write_text("{}")
    runs.end(done)
    running = runs.begin(project)

    assert runs.latest(project) == done, (
        "a reader of the last run was handed a run that has not finished")
    runs.end(running)
    assert runs.latest(project) == running


@pytest.mark.proves("dev07-3-2", depth="unit")
def test_finished_runs_are_pruned_and_a_live_one_never_is(project):
    held = _sleeper()
    try:
        live = _plant(project, pid=held.pid)
        for _ in range(runs.KEEP + 4):
            runs.end(runs.begin(project))
        runs.begin(project)

        names = [d.name for d in runs.project_dir(project).iterdir() if d.is_dir()]
        assert live.name in names, "a run in progress was pruned out from under itself"
        assert len(names) <= runs.KEEP + 3, f"finished runs pile up without end: {len(names)}"
    finally:
        held.kill()
        held.wait()


@pytest.mark.proves("dev07-2-3", depth="unit")
def test_a_mutation_run_is_refused_while_another_run_is_in_progress(project):
    held = _sleeper()
    try:
        _plant(project, pid=held.pid, mutating=False)
        before = sorted(p.name for p in runs.project_dir(project).iterdir())

        with pytest.raises(runs.Held) as refused:
            runs.begin(project, mutating=True)

        said = str(refused.value)
        assert str(held.pid) in said, "it has to name the run that holds the project"
        assert "since" in said, "and since when"
        assert sorted(p.name for p in runs.project_dir(project).iterdir()) == before, (
            "the refused run left a directory behind")
    finally:
        held.kill()
        held.wait()


@pytest.mark.proves("dev07-2-3", depth="unit")
def test_any_run_is_refused_while_a_mutation_run_holds_the_source(project):
    held = _sleeper()
    try:
        _plant(project, pid=held.pid, mutating=True)
        with pytest.raises(runs.Held) as refused:
            runs.begin(project)
        assert str(held.pid) in str(refused.value)
        assert "mutat" in str(refused.value), "a reader has to know why a plain board waits"
    finally:
        held.kill()
        held.wait()


@pytest.mark.proves("dev07-2-3", depth="unit")
def test_plain_boards_do_not_hold_each_other(project):
    """`dev07-2-3-u3` leaves this open, and refusing it would be a rule nobody wrote."""
    held = _sleeper()
    try:
        _plant(project, pid=held.pid, mutating=False)
        assert runs.begin(project).is_dir()
    finally:
        held.kill()
        held.wait()


@pytest.mark.proves("dev07-2-3", depth="unit")
def test_a_run_that_has_gone_holds_nothing(project):
    """A crashed run cannot wedge the project it died in (`sr8`) — and neither can one that ended."""
    _plant(project, pid=_gone_pid(), mutating=True)
    _plant(project, pid=os.getpid(), mutating=True, ended=True)

    assert runs.begin(project, mutating=True).is_dir()


@pytest.mark.proves("dev07-2-3", depth="unit")
def test_a_pid_that_now_belongs_to_another_process_is_not_the_run(project):
    """The pid alone lies: it is reused. The process's start is what says it is the same one."""
    held = _sleeper()
    try:
        one = _plant(project, pid=held.pid, mutating=True)
        stamp = runs.read_owner(one)
        stamp["ticks"] = (stamp.get("ticks") or 0) + 12345
        runs.write_owner(one, stamp)
        if stamp.get("ticks") is None:
            pytest.skip("this platform does not report a process's start")

        assert runs.begin(project, mutating=True).is_dir(), (
            "a recycled pid held the project for ever")
    finally:
        held.kill()
        held.wait()


def _parked(where, source):
    original = source.read_text()
    (where / RESCUE).write_text(f"{source}\n{original}")
    source.write_text("class A { /* mutant */ }\n")
    return original


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_parked_original_is_restored_only_once_its_run_has_gone(project):
    """The recovery every ordinary board performs, which put the source back under a live run."""
    source = project / "A.java"
    source.write_text("class A { }\n")
    config = Config.find(project)
    held = _sleeper()
    try:
        live = _plant(project, pid=held.pid, mutating=True)
        _parked(live, source)
        mutated = source.read_text()
        said = []

        java_launcher._recover_dead(config, said.append)

        assert source.read_text() == mutated, (
            "a run in progress was recovered from under itself, and its mutant was lost mid-run")
        assert (live / RESCUE).is_file()
        assert said == []
    finally:
        held.kill()
        held.wait()

    gone = _plant(project, pid=_gone_pid(), mutating=True)
    (gone / RESCUE).write_text(f"{source}\nclass A {{ }}\n")
    said = []

    java_launcher._recover_dead(config, said.append)

    assert source.read_text() == "class A { }\n", "the dead run's mutant was left in the source"
    assert not (gone / RESCUE).exists()
    assert any(str(source) in line for line in said), "and the run says which file it put back"


@pytest.mark.proves("dev07-2-3", depth="unit")
def test_a_directory_holding_a_parked_original_is_never_pruned(project):
    gone = _plant(project, pid=_gone_pid(), mutating=True, ended=True)
    (gone / RESCUE).write_text(f"{project / 'A.java'}\nclass A {{ }}\n")
    for _ in range(runs.KEEP + 4):
        runs.end(runs.begin(project))

    assert (gone / RESCUE).is_file(), "pruning deleted the only copy of somebody's source"


@pytest.mark.proves("dev07-3-2", depth="component")
def test_the_launcher_hands_each_adapter_run_a_directory_of_its_own(project):
    config = Config.find(project)
    first = launch._scratch(config)
    second = launch._scratch(config)
    launch._end_runs()

    assert first != second and first.is_dir() and second.is_dir()
    assert runs.latest(project) in (first, second)


@pytest.mark.proves("dev07-5-3", depth="smoke")
def test_a_board_refused_by_a_mutation_run_names_it_and_exits_2(project, tmp_path):
    """The whole path: a second process, the real command, and what a pipeline sees."""
    (project / "test_x.py").write_text("def test_x():\n    assert True\n")
    env = {**os.environ, "PYTHONPATH": SRC, "XDG_CACHE_HOME": str(tmp_path / "cache")}
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import sys, time; from plumb import runs; from pathlib import Path\n"
         "runs.begin(Path(sys.argv[1]), mutating=True); print('held', flush=True); time.sleep(120)",
         str(project)],
        env=env, stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        done = subprocess.run([sys.executable, "-m", "plumb.cli", "board", "--project", str(project)],
                              capture_output=True, text=True, env=env, cwd=project, timeout=300)
    finally:
        holder.kill()
        holder.wait()

    assert done.returncode == 2, "a board that did not happen exits as one that could not board"
    assert str(holder.pid) in done.stderr, done.stderr[-1500:]
    assert "since" in done.stderr


# ---- the board the MCP server keeps for `story` (`dev00-1-6-sr8`) -------------------------

@pytest.mark.proves("dev00-1-6", depth="unit")
def test_each_kept_board_is_its_own_file_and_the_last_to_finish_is_the_one_read(project):
    first, second = runs.kept_new(project), runs.kept_new(project)
    assert first != second, "two boards began over one file"
    first.write_text("one")
    second.write_text("two")

    runs.keep(project, second)
    runs.keep(project, first)

    assert runs.kept(project) == first, "story reads the last to finish, not the last to start"
    assert second.read_text() == "two", "publishing one board overwrote another's"


@pytest.mark.proves("dev00-1-6", depth="unit")
def test_a_board_that_cannot_run_leaves_no_older_board_to_be_read_as_the_last(project):
    old = runs.kept_new(project)
    old.write_text("old")
    runs.keep(project, old)

    began = runs.kept_name(project)             # a board begins, and then cannot run
    runs.unkeep_if_unchanged(project, began)

    assert runs.kept(project) is None, "story answered from a board older than the one that failed"


@pytest.mark.proves("dev00-1-6", depth="unit")
def test_a_failure_does_not_unpublish_a_board_another_run_finished_meanwhile(project):
    old = runs.kept_new(project)
    old.write_text("old")
    runs.keep(project, old)
    began = runs.kept_name(project)             # the failing board begins here

    newer = runs.kept_new(project)              # and another finishes while it runs
    newer.write_text("newer")
    runs.keep(project, newer)
    runs.unkeep_if_unchanged(project, began)

    assert runs.kept(project) == newer, "a failed board erased the one that had succeeded"


@pytest.mark.proves("dev00-1-6", depth="unit")
def test_old_kept_boards_are_pruned(project):
    for _ in range(runs.KEEP + 4):
        one = runs.kept_new(project)
        one.write_text("{}")
        runs.keep(project, one)

    files = [f for f in (runs.project_dir(project) / "boards").iterdir() if f.suffix == ".json"]
    assert len(files) <= runs.KEEP + 1
    assert runs.kept(project) is not None
