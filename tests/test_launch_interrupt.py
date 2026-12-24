"""A run its user interrupts leaves their source as it found it (`dev07-2-3`).

Mutation rewrites the adopter's source in place and parks the original in the work directory. A
JVM that is killed does not run its `finally`, so Ctrl-C during a Java run left a mutant in the
working tree, and the next board began on it without a word. Found by an adopter whose `git status`
went red mid-run, then again after the interrupt.
"""

import subprocess
import sys
import time

import pytest

from plumb import launch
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
    """Ctrl-C reaches the launcher as `KeyboardInterrupt`, and `subprocess.run` kills the JVM."""
    source = tmp_path / "A.java"
    source.write_text("class A { }\n")
    work = tmp_path / "work"
    original = _park(work, source)
    said = []

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(launch.subprocess, "run", interrupted)
    with pytest.raises(KeyboardInterrupt):
        launch._run("java", ["-version"], cwd=tmp_path, say=said.append, what="mutation",
                    stream=True, restore_in=work)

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
