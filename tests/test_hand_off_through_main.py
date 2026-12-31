"""The four rules of a hand-off, driven the way an adopter drives them: a project, `plumb board`, and what the board says.

`test_front_door_across_a_hand_off.py` holds each rule on the window alone. These hold the same rules through `main`
and a real run of a generated project, so that a rule the window keeps and the board loses is found. Each story below
is cited by a test that never calls the door itself, so what grounds it is only what the far side did.
"""

from __future__ import annotations

import sys

import pytest

from plumb.core.gate import PROVEN, UNPROVEN
from test_end_to_end import board_from, project

pytestmark = pytest.mark.skipif(
    not hasattr(sys, "monitoring"),
    reason="the far side is watched through `sys.monitoring`, which this runtime does not have")

ONE_DOOR = 'production = ["src/{pkg}"]\nentry_points = ["{pkg}.core:entry"]\n'
TWO_DOORS = 'production = ["src/{pkg}"]\nentry_points = ["{pkg}.core:entry", "{pkg}.core:double"]\n'

#: A server's thread, started before any window opens, that takes a request through the door and then runs
#: something no door guards.
SERVES = '''
import queue, threading
import pytest

jobs, answers = queue.Queue(), queue.Queue()


def _serve():
    from {pkg}.core import entry, orphan
    while True:
        n = jobs.get()
        answers.put((entry(n), orphan(n)))


threading.Thread(target=_serve, daemon=True).start()


@pytest.mark.proves("APP-1", depth="wiring")
def test_the_server_takes_the_request():
    jobs.put(2)
    assert answers.get(timeout=30) == (4, 3)
'''


@pytest.mark.proves("dev07-1-4-sr6", depth="wiring")
def test_a_door_is_credited_by_the_window_it_fell_in_and_not_by_the_thread_that_entered_it(
        monkeypatch, capsys, tmp_path):
    """One test's window sees the server thread's entry; a door entered while no window is open sees nobody's."""
    early = SERVES.replace("@pytest.mark.proves", '''@pytest.mark.proves("APP-2", depth="unit")
def test_around_the_door():
    from {pkg}.core import orphan
    assert orphan(2) == 3


@pytest.mark.proves''', 1)
    # Entered at import, which is before any window: it must be credited to no test, so APP-2 stays unproven.
    early = early.replace("threading.Thread(target=_serve, daemon=True).start()",
                          "threading.Thread(target=_serve, daemon=True).start()\njobs.put(1)\n_first = answers.get(timeout=30)")
    stories = board_from(monkeypatch, capsys, project(tmp_path, early, config=ONE_DOOR))["stories"]

    assert stories["APP-1"]["status"] == PROVEN, stories["APP-1"]
    assert [d.split(":")[1] for d in stories["APP-1"]["evidence"][0]["entered_through"]] == ["entry"]
    assert stories["APP-2"]["status"] == UNPROVEN, "an entry made while no window was open grounded a test"
    assert stories["APP-2"]["evidence"][0]["entered_through"] == []


@pytest.mark.proves("dev07-1-4-sr8", depth="wiring")
def test_only_the_entry_crosses_and_what_the_far_thread_ran_beyond_it_adds_nothing(
        monkeypatch, capsys, tmp_path):
    """The server runs `orphan`, which no door reaches, after taking the request. That is not the test's."""
    story = board_from(monkeypatch, capsys, project(tmp_path, SERVES, config=ONE_DOOR))["stories"]["APP-1"]

    assert story["status"] == PROVEN, story
    assert story["evidence"][0]["reached_outside_entry"] is False, "what ran beyond the door was read as the test's"
    assert [d.split(":")[1] for d in story["evidence"][0]["entered_through"]] == ["entry"], \
        "what the far thread ran beyond the door was carried across as though it were a door"


@pytest.mark.proves("dev07-1-4-ur3", depth="wiring")
def test_the_outermost_door_is_the_one_named_when_a_second_one_is_declared(monkeypatch, capsys, tmp_path):
    """`entry` calls `double`, and both are declared: the fact for a test that did not change stays `entry`."""
    story = board_from(monkeypatch, capsys, project(tmp_path, SERVES, config=TWO_DOORS))["stories"]["APP-1"]

    assert [d.split(":")[1] for d in story["evidence"][0]["entered_through"]] == ["entry"]


LATE = '''
import subprocess, sys
import pytest

CODE = "import time; time.sleep(%s); from {pkg}.core import entry; entry(3)"


def _start(delay):
    import os
    return subprocess.Popen(
        [sys.executable, "-c", CODE % delay], start_new_session=True,
        env={{**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [os.environ.get("PYTHONPATH"), sys.path[0]]))}})


@pytest.mark.proves("APP-1", depth="wiring")
def test_a_process_that_enters_the_door_while_the_window_is_open():
    assert _start(0).wait(timeout=120) == 0


@pytest.mark.proves("APP-2", depth="unit")
def test_a_process_that_enters_it_after_the_window_has_closed():
    from {pkg}.core import orphan
    _start(4)
    assert orphan(2) == 3
'''


@pytest.mark.proves("dev07-1-4-sr7", depth="wiring")
def test_a_process_is_credited_for_what_it_entered_before_the_window_closed_and_not_after(
        monkeypatch, capsys, tmp_path):
    stories = board_from(monkeypatch, capsys, project(tmp_path, LATE, config=ONE_DOOR))["stories"]

    assert stories["APP-1"]["status"] == PROVEN, stories["APP-1"]
    assert [d.split(":")[1] for d in stories["APP-1"]["evidence"][0]["entered_through"]] == ["entry"]
    assert stories["APP-2"]["status"] == UNPROVEN, "a process that entered its door after the window closed grounded the test"
    assert stories["APP-2"]["evidence"][0]["entered_through"] == []
