"""What is the Java worker's own, over the wire (``dev07-2-3``): the wire's suite holds what every worker owes, and these hold what
only a worker that compiles a mutant from memory into a folder of its own can get wrong. The folder is a thing on disk that a run
must leave as it found it, and the project's source is never opened for writing."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from wire_conformance import Wire, initialize, snapshot
from wire_workers import WORKERS

JAVA = next(worker for worker in WORKERS if worker.name == "java")


@pytest.fixture
def started(tmp_path):
    """A Java worker whose temporary folder is one this test can look in, initialised over the fixture project."""
    fixture = JAVA.fixture(tmp_path / "worker")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    command = JAVA.command(tmp_path / "worker")
    wire = Wire((command[0], f"-Djava.io.tmpdir={scratch}", *command[1:]), tmp_path / "elsewhere", tmp_path / "stderr.log")
    initialize(wire, fixture)
    yield wire, fixture, scratch
    wire.close()


def _folders(scratch: Path) -> list:
    return sorted(path.name for path in scratch.iterdir() if path.name.startswith("plumb-mutant-"))


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_mutant_is_a_folder_of_the_workers_own_and_reverting_it_removes_it(started):
    wire, fixture, scratch = started
    before = snapshot(fixture)
    handle = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    assert len(_folders(scratch)) == 1, "a mutant that built is compiled into a folder of its own"
    wire.call("mutant.apply", {"mutant": handle})
    assert snapshot(fixture) == before, "applying it writes nothing to the project"
    wire.call("mutant.revert", {"mutant": handle})
    assert _folders(scratch) == [], "and reverting it takes the folder away"


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_mutant_that_was_never_applied_is_still_taken_away_when_it_is_dropped(started):
    wire, fixture, scratch = started
    handle = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    assert len(_folders(scratch)) == 1
    wire.call("mutant.revert", {"mutant": handle})
    assert _folders(scratch) == []


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_mutant_that_does_not_build_leaves_no_folder_behind(started):
    wire, fixture, scratch = started
    assert wire.call("mutant.prepare", {"mutation": fixture.unbuildable})["built"] is False
    assert _folders(scratch) == []


@pytest.mark.proves("dev07-2-3", depth="component")
def test_every_mutant_still_held_is_taken_away_when_the_worker_is_told_to_go(started):
    wire, fixture, scratch = started
    for _ in range(3):
        wire.call("mutant.prepare", {"mutation": fixture.mutation})
    assert len(_folders(scratch)) == 3
    assert wire.call("shutdown") == {}
    assert wire.finish() == 0
    assert _folders(scratch) == []


@pytest.mark.proves("dev07-2-3", depth="component")
def test_every_mutant_still_held_is_taken_away_when_the_lease_runs_out(started):
    wire, fixture, scratch = started
    handle = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    wire.call("mutant.prepare", {"mutation": fixture.mutation})
    wire.call("mutant.apply", {"mutant": handle})
    assert wire.finish() == 0
    assert _folders(scratch) == []
