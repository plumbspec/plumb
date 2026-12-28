"""A build nobody rebuilt since another version ran over it (`dev07-5-2-ur16`).

On a pilot, the first board after a version bump and a mutation run, without a clean build, read
`dispatched` on all 42 stories and proved none; after `mvn clean` the same tree proved 42. The tool
could not tell: the build output was in a state it had not made and could not see into. What it can
know is whether that output has changed since something else ran over it, and say so before the run.
"""

import os
import time

import pytest

import plumb
from plumb import launch, runs
from plumb.launchers import java as java_launcher
from plumb.config import Config


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "target" / "classes").mkdir(parents=True)
    (root / "plumb.toml").write_text("")
    (root / "target" / "classes" / "A.class").write_bytes(b"\xca\xfe\xba\xbe-a")
    (root / "target" / "classes" / "B.class").write_bytes(b"\xca\xfe\xba\xbe-b")
    return root


def _note(project):
    said = []
    java_launcher._build_note(Config.find(project), [project / "target" / "classes"], said.append)
    return said


def _tree(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


@pytest.mark.proves("dev07-5-2", depth="unit")
def test_the_fingerprint_moves_when_the_build_is_rebuilt_and_only_then(project):
    classes = project / "target" / "classes"
    before = runs.fingerprint([classes])

    assert runs.fingerprint([classes]) == before, "the same build read twice is two fingerprints"
    (classes / "notes.txt").write_text("not a class")
    assert runs.fingerprint([classes]) == before, "what is not compiled output is not the build"

    later = time.time() + 5
    os.utime(classes / "A.class", (later, later))
    assert runs.fingerprint([classes]) != before, "a rebuilt class is a rebuilt build"
    again = runs.fingerprint([classes])
    (classes / "C.class").write_bytes(b"\xca\xfe\xba\xbe-c")
    assert runs.fingerprint([classes]) != again, "a new class is a rebuilt build"


@pytest.mark.proves("dev07-5-2", depth="component")
def test_a_first_run_and_a_repeat_under_the_same_version_say_nothing(project):
    assert _note(project) == [], "nothing has run over this build before"
    assert _note(project) == [], "the same version over the same build is an ordinary repeat"


@pytest.mark.proves("dev07-5-2", depth="component")
def test_another_version_over_a_build_nobody_rebuilt_is_said_once(project, monkeypatch):
    monkeypatch.setattr(plumb, "__version__", "0.5.3")
    _note(project)
    monkeypatch.setattr(plumb, "__version__", "0.6.0")

    said = _note(project)

    assert len(said) == 1, said
    assert "0.5.3" in said[0], "it has to name what ran over the build before"
    assert "clean build" in said[0], "and what to do about it"
    assert _note(project) == [], "said once: the next run has been over this build under 0.6.0"


@pytest.mark.proves("dev07-5-2", depth="component")
def test_another_version_over_a_rebuilt_build_says_nothing(project, monkeypatch):
    monkeypatch.setattr(plumb, "__version__", "0.5.3")
    _note(project)
    monkeypatch.setattr(plumb, "__version__", "0.6.0")
    later = time.time() + 5
    os.utime(project / "target" / "classes" / "B.class", (later, later))

    assert _note(project) == [], "a build rebuilt since is not the stale one"


@pytest.mark.proves("dev07-5-2", depth="component")
def test_the_record_is_kept_outside_the_project_and_a_missing_build_is_no_crash(project, tmp_path):
    before = _tree(project)

    _note(project)
    _note(project)
    said = []
    java_launcher._build_note(Config.find(project), [tmp_path / "does-not-exist"], said.append)

    assert _tree(project) == before, "the tool wrote into the adopter's tree (`dev00-1-2`)"
    assert said == [], "a build that is not there has nothing to be stale"
