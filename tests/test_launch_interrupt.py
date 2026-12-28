"""A run its user interrupts leaves their source as it found it (`dev07-2-3`).

Mutation rewrites the adopter's source in place and parks the original in the work directory. A
JVM that is killed does not run its `finally`, so Ctrl-C during a Java run left a mutant in the
working tree, and the next board began on it without a word. Found by an adopter whose `git status`
went red mid-run, then again after the interrupt.
"""

import os
import subprocess
import sys
import time

import pytest

from plumb import launch
from plumb.launchers import java as java_launcher
from plumb.launchers import dotnet as dotnet_launcher
from plumb.adapters.python.mutation import RESCUE


def _park(work, source, mutated="class A { /* PlumbFlag.hit */ }\n"):
    """What a mutation run leaves behind: the file mutated, and the original parked beside it."""
    original = source.read_text()
    work.mkdir(parents=True, exist_ok=True)
    (work / RESCUE).write_text(f"{source}\n{original}")
    source.write_text(mutated)
    return original


@pytest.mark.proves("dev07-2-3", depth="component")
def test_an_interrupted_mutation_phase_puts_the_source_back(tmp_path, monkeypatch):
    """Ctrl-C reaches the launcher as `KeyboardInterrupt` while it waits on the JVM, and the JVM that
    is stopped runs no `finally`, so the source has to be put back by the launcher.

    A real child stands in for the JVM (`sleep`), and the interrupt is raised at the one place the
    launcher waits for it.
    """
    source = tmp_path / "A.java"
    source.write_text("class A { }\n")
    work = tmp_path / "work"
    original = _park(work, source)
    said = []

    children = []
    real_popen = launch.subprocess.Popen

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    def watching(command, *args, **kwargs):
        child = real_popen(command, *args, **kwargs)
        if command[0] == "sleep":                  # only the stand-in JVM, not the `ps` that reads the tree
            child.communicate = interrupted
            children.append(child)
        return child

    monkeypatch.setattr(launch.subprocess, "Popen", watching)
    with pytest.raises(KeyboardInterrupt):
        java_launcher._run("sleep", ["30"], cwd=tmp_path, say=said.append, what="mutation",
                    stream=True, restore_in=work)

    assert children and children[0].poll() is not None, "the child was left running"

    assert source.read_text() == original, (
        "the interrupt left the mutant in the adopter's source, which the next commit, checkout or "
        "board takes for theirs")
    assert not (work / RESCUE).exists(), "the parked copy is consumed once it has been put back"
    assert any(str(source) in line for line in said), "and the run says which file it put back"


@pytest.mark.proves("dev07-2-3", depth="component")
def test_an_interrupted_suite_phase_stops_the_jvm_and_puts_the_source_back(tmp_path):
    """The suite phase waits on a child of its own, and an orphaned JVM keeps writing."""
    source = tmp_path / "A.java"
    source.write_text("class A { }\n")
    work = tmp_path / "work"
    original = _park(work, source)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    said = []
    try:
        launch._stop_and_restore(child, work, said.append)
        assert child.poll() is not None, "the JVM was left running after the user stopped the run"
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()

    assert source.read_text() == original
    assert not (work / RESCUE).exists()
    assert any(str(source) in line for line in said)


@pytest.mark.proves("dev07-2-3", depth="unit")
def test_stopping_with_nothing_parked_says_nothing_and_changes_nothing(tmp_path):
    """An interrupt before any mutant went down has nothing to put back, and must not invent it."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    said = []
    started = time.monotonic()
    try:
        launch._stop_and_restore(child, tmp_path / "work", said.append)
    finally:
        child.kill()
        child.wait()
    assert said == []
    assert time.monotonic() - started < 15, "stopping a child that exits on request is not a wait"


CORE = """def entry(n):
    total = double(n)
    if total > 3:
        return total
    return 0


def double(n):
    return n * 2
"""


def _python_mutation_project(tmp_path):
    """A one-module Python project whose suite is slow enough to be caught mid-mutation."""
    root = tmp_path / "proj"
    (root / "src" / "mypkg").mkdir(parents=True)
    (root / "src" / "mypkg" / "__init__.py").write_text("")
    core = root / "src" / "mypkg" / "core.py"
    core.write_text(CORE)
    (root / "test_core.py").write_text(
        "import sys, time\nsys.path.insert(0, 'src')\nimport pytest\nfrom mypkg.core import entry\n\n\n"
        "@pytest.mark.proves('X-1', depth='component')\ndef test_entry():\n    time.sleep(0.6)\n"
        "    assert entry(2) == 4\n")
    (root / "plumb.toml").write_text(
        'adapter = "python"\nproduction = ["src/mypkg"]\nentry_points = ["mypkg.core:entry"]\n')
    return root, core, tmp_path / "cache"


def _board_in_own_session(root, cache, cwd, *flags):
    import os
    return subprocess.Popen(
        [sys.executable, "-m", "plumb.cli", "board", *flags, "--project", str(root)],
        cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True,
        env={**os.environ, "XDG_CACHE_HOME": str(cache), "PYTHONPATH": os.pathsep.join(sys.path)})


def _until_mutated(core, run):
    deadline = time.time() + 90
    while core.read_text() == CORE and time.time() < deadline and run.poll() is None:
        time.sleep(0.05)
    assert core.read_text() != CORE, "the premise: a mutant was on disk"


@pytest.mark.proves("dev07-2-3", depth="component")
def test_an_interrupted_python_mutation_run_stops_the_adapter_and_puts_the_source_back(tmp_path):
    """The same promise on the Python path, found by running it: SIGINT to the launcher alone left
    the adapter mutating in the background, a mutant in the working tree and the rescue file behind.

    The launcher is signalled and not the process group because that is what a wrapper, a CI step
    that cancels, or a host that stops its child does. A terminal's Ctrl-C reaches the adapter too
    and it unwinds its own `finally`, which is why only the launcher's own handling can be tested
    by leaving the adapter out of it. Run for real: what is asserted is a process that is not left
    running, and a file that is not left rewritten.
    """
    import os
    import signal
    import threading

    root, core, cache = _python_mutation_project(tmp_path)
    run = _board_in_own_session(root, cache, tmp_path, "--mutation")
    said: list[str] = []
    threading.Thread(target=lambda: said.extend(run.stderr), daemon=True).start()
    try:
        _until_mutated(core, run)

        os.kill(run.pid, signal.SIGINT)
        run.wait(timeout=30)
        time.sleep(0.5)
        still = subprocess.run(["pgrep", "-f", str(cache)], capture_output=True, text=True).stdout

        assert core.read_text() == CORE, "the interrupted run left the adopter's source mutated"
        assert not (root / RESCUE).exists(), "and the parked original behind it"
        assert not still.split(), f"the adapter is still running after the launcher left: {still}"
        assert any("put back" in line and "core.py" in line for line in said), (
            "it has to name the file it put back, or the user finds it with `git status`:\n"
            + "".join(said[-8:]))
    finally:
        if run.poll() is None:
            run.kill()
        subprocess.run(["pkill", "-f", str(cache)], capture_output=True)


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_board_started_while_python_mutation_holds_the_source_is_refused(tmp_path):
    """The hold is the launcher's and not one adapter's (`dev07-2-3-sr07`), so a Python mutation run
    holds the project the way a Java one does: anything measured meanwhile is measured over a
    mutant, and the second run's start-up recovery must never put the source back from under it.
    """
    import threading

    root, core, cache = _python_mutation_project(tmp_path)
    first = _board_in_own_session(root, cache, tmp_path, "--mutation")
    threading.Thread(target=lambda: list(first.stderr), daemon=True).start()
    try:
        _until_mutated(core, first)
        mutant = core.read_text()

        second = _board_in_own_session(root, cache, tmp_path)
        said = second.communicate(timeout=60)[1]

        assert second.returncode == 2, "a run that did not happen exits as one that derived no board"
        assert "holds this project" in said and str(first.pid) in said, said[-600:]
        assert core.read_text() == mutant, "the refused run touched the source the first one holds"
    finally:
        first.wait(timeout=180)
        subprocess.run(["pkill", "-f", str(cache)], capture_output=True)
    assert core.read_text() == CORE, "and the run that held it put it back when it finished"


@pytest.mark.skipif(sys.platform == "win32", reason="reads the process table")
@pytest.mark.proves("dev07-1-3", depth="component")
def test_a_run_that_outlives_its_limit_stops_what_it_started_not_just_the_runner(tmp_path):
    """The limit used to kill the one process the launcher started, and a test host two levels down
    kept running after the board reported that the suite never finished (`dev07-1-3-ur12`).

    A shell stands in for `dotnet test`: it starts a grandchild and waits for it, which is the shape
    that left orphans, without needing a runtime to be installed.
    """
    import os

    pidfile = tmp_path / "grandchild.pid"
    command = ["sh", "-c", f"sleep 120 & echo $! > {pidfile}; wait"]

    with pytest.raises(subprocess.TimeoutExpired):
        dotnet_launcher._run_tree(command, cwd=tmp_path, stdout=subprocess.DEVNULL, timeout=1.5)

    grandchild = int(pidfile.read_text())
    try:
        time.sleep(0.3)
        assert not launch._alive(grandchild), "the grandchild outlived the run that started it"
    finally:
        try:
            os.kill(grandchild, 9)
        except OSError:
            pass


def _tree_under(root_pid):
    """Every process under `root_pid` right now, by pid, with its command line."""
    table = {}
    for line in subprocess.run(["ps", "-eo", "pid=,ppid=,args="], capture_output=True,
                               text=True).stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3:
            table[int(parts[0])] = (int(parts[1]), parts[2])
    found, pending = {}, [root_pid]
    while pending:
        parent = pending.pop()
        for pid, (ppid, args) in table.items():
            if ppid == parent and pid not in found:
                found[pid] = args
                pending.append(pid)
    return found


def _interrupt_and_list_survivors(run, started):
    import os
    import signal

    os.kill(run.pid, signal.SIGINT)
    run.wait(timeout=40)
    time.sleep(2)
    still = _tree_under(1)
    survivors = {pid: args for pid, args in still.items() if pid in started}
    for pid in started:
        try:
            os.kill(pid, signal.SIGKILL)               # only what this run started
        except OSError:
            pass
    return survivors


@pytest.mark.skipif(sys.platform == "win32", reason="reads the process table")
@pytest.mark.proves("dev07-1-3", depth="component")
def test_an_interrupted_python_suite_does_not_orphan_what_its_tests_started(tmp_path):
    """A test that starts a process of its own — a server, a worker, a `sleep` — left it running to
    its own end after the board had gone (`dev07-1-3-ur12`): the adapter was stopped and what the
    adapter's tests had started was handed to init.
    """
    import os
    import threading

    root, core, cache = _python_mutation_project(tmp_path)
    (root / "test_core.py").write_text(
        "import subprocess, sys, time\nsys.path.insert(0, 'src')\nimport pytest\n"
        "from mypkg.core import entry\n\n\n"
        "@pytest.mark.proves('X-1', depth='component')\ndef test_entry():\n"
        "    subprocess.Popen(['sleep', '117'])\n    time.sleep(60)\n    assert entry(2) == 4\n")
    run = _board_in_own_session(root, cache, tmp_path)
    threading.Thread(target=lambda: list(run.stderr), daemon=True).start()
    started = {}
    try:
        deadline = time.time() + 90
        while time.time() < deadline and run.poll() is None:
            now = _tree_under(run.pid)
            if any("sleep 117" in args for args in now.values()):
                started = now
                break
            time.sleep(0.02)
        assert len(started) >= 2, "the premise: the test had started its own process"

        survivors = _interrupt_and_list_survivors(run, started)

        assert not survivors, ("the board was interrupted and these were left running: "
                               + "; ".join(f"{p} {a[:60]}" for p, a in survivors.items()))
    finally:
        if run.poll() is None:
            run.kill()


@pytest.mark.skipif(sys.platform == "win32", reason="reads the process table")
@pytest.mark.proves("dev07-1-3", depth="component")
def test_an_interrupted_mutation_pass_does_not_orphan_the_pytest_it_was_running(tmp_path):
    """Each mutant is judged by a pytest of its own, a grandchild of the launcher, and stopping the
    adapter left a running one to init. Frozen here so it cannot end by itself before it is looked
    for: the suite is fast and a finished process proves nothing about being stopped.
    """
    import os
    import signal
    import threading

    root, core, cache = _python_mutation_project(tmp_path)
    run = _board_in_own_session(root, cache, tmp_path, "--mutation")
    threading.Thread(target=lambda: list(run.stderr), daemon=True).start()
    started = {}
    try:
        deadline = time.time() + 90
        while time.time() < deadline and run.poll() is None:
            now = _tree_under(run.pid)
            host = [pid for pid, args in now.items() if "-m pytest" in args]
            if host and core.read_text() != CORE:
                started = now
                os.kill(host[0], signal.SIGSTOP)
                break
            time.sleep(0.01)
        assert len(started) >= 2, "the premise: a mutant's own pytest was running"
        time.sleep(0.3)

        survivors = _interrupt_and_list_survivors(run, started)

        assert not survivors, ("the board was interrupted and these were left running: "
                               + "; ".join(f"{p} {a[:60]}" for p, a in survivors.items()))
        assert core.read_text() == CORE, "and the source has to be back as well"
    finally:
        if run.poll() is None:
            run.kill()


@pytest.mark.skipif(os.name != "nt", reason="the job object is how Windows follows a family; elsewhere the tree is read")
@pytest.mark.proves("dev07-1-3", depth="component")
def test_a_process_whose_parent_has_already_gone_is_still_stopped_with_the_run(tmp_path):
    """An interrupt reaches every process on the console, so `dotnet test` can be gone before the
    launcher reads the tree to stop it, and the test host it started is then nobody's child: the run
    that was interrupted left it running, on one run in several.

    The runner here starts a process and leaves at once, which is that order made certain.
    """
    pid_file = tmp_path / "grandchild.pid"
    code = ("import subprocess, sys\n"
            "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            f"open({str(pid_file)!r}, 'w').write(str(g.pid))\n")
    runner = launch._spawn([sys.executable, "-c", code])
    runner.wait(timeout=60)
    deadline = time.time() + 30
    while time.time() < deadline and not (pid_file.is_file() and pid_file.read_text()):
        time.sleep(0.1)
    grandchild = int(pid_file.read_text())

    def running() -> bool:
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {grandchild}", "/NH"], capture_output=True,
                                encoding="utf-8", errors="replace").stdout
        return str(grandchild) in listed

    try:
        assert running(), "the premise: the process outlived the one that started it"
        launch._stop_tree(runner)
        deadline = time.time() + 10
        while time.time() < deadline and running():
            time.sleep(0.2)
        assert not running(), "the process started by the runner was left running"
    finally:
        subprocess.run(["taskkill", "/F", "/PID", str(grandchild)], capture_output=True)


@pytest.mark.proves("dev07-1-3", depth="unit")
def test_a_spawned_child_is_an_ordinary_child_off_windows(tmp_path):
    """`_spawn` is `subprocess.Popen` wherever there is no job object to add, so the paths that were
    already stopping the tree by reading it are untouched."""
    child = launch._spawn([sys.executable, "-c", "pass"])
    child.wait(timeout=30)
    assert child.returncode == 0
    assert (os.name == "nt") == hasattr(child, "_plumb_job")


@pytest.mark.skipif(os.name == "nt", reason="Windows follows a family by job, and has its own test")
@pytest.mark.proves("dev07-1-3", depth="component")
def test_a_process_whose_parent_has_already_gone_is_still_stopped_with_the_run_here(tmp_path):
    """The same order as on Windows, made certain the same way: the runner starts a process and
    leaves at once, so by the time the launcher stops the run the process is nobody's child and a
    tree read from the runner's pid does not find it. It is in the runner's group, which does."""
    pid_file = tmp_path / "grandchild.pid"
    code = ("import subprocess, sys\n"
            "g = subprocess.Popen(['sleep', '120'])\n"
            f"open({str(pid_file)!r}, 'w').write(str(g.pid))\n")
    runner = launch._spawn([sys.executable, "-c", code])
    runner.wait(timeout=60)
    deadline = time.time() + 30
    while time.time() < deadline and not (pid_file.is_file() and pid_file.read_text()):
        time.sleep(0.05)
    grandchild = int(pid_file.read_text())
    try:
        assert launch._alive(grandchild), "the premise: the process outlived the one that started it"
        launch._stop_tree(runner)
        deadline = time.time() + 10
        while time.time() < deadline and launch._alive(grandchild):
            time.sleep(0.05)
        assert not launch._alive(grandchild), "the process started by the runner was left running"
    finally:
        try:
            os.kill(grandchild, 9)
        except OSError:
            pass


@pytest.mark.skipif(os.name == "nt", reason="a process group is not how Windows is stopped")
@pytest.mark.proves("dev07-1-3", depth="unit")
def test_a_spawned_child_leads_a_group_of_its_own_and_a_keyboard_interrupt_does_not_reach_it():
    """The child is in a group of its own, so the terminal's Ctrl-C does not reach it: the launcher is
    the one that stops it, once, and a caller who gives its own `start_new_session` is left alone."""
    child = launch._spawn(["sleep", "30"])
    try:
        assert os.getpgid(child.pid) == child.pid != os.getpgrp()
        assert child._plumb_group == child.pid
    finally:
        launch._stop_tree(child)
        child.wait(timeout=10)
    assert not launch._group_alive(child.pid)
    assert launch._group_alive(None) is False
