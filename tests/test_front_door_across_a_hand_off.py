"""A front door entered on the far side of a thread or a process is the test's front door
(`dev07-1-4-ur9`).

The sample is a package written into a temporary folder and observed by the real tracer, so every
case is a real window over real threads and real child processes and nothing here is a fake trace.
Each case is about the *fact the window ends with* — which door it came in through and what that
makes of the grounding — because that is all a reader of the board is ever handed.
"""

import importlib
import itertools
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from plumb.adapters.python.grounding import fact
from plumb.adapters.python.surface import ProductionSurface
from plumb.adapters.python.trace import trace_call
from plumb.core.manifest import GROUNDED

pytestmark = pytest.mark.skipif(
    not hasattr(sys, "monitoring"),
    reason="a thread or a process the window did not start is watched through `sys.monitoring`, "
           "which this runtime does not have; there the fact stays what it was")

_names = itertools.count()

API = '''
def handle(n):
    return _double(n)


def outer(n):
    return handle(n)


def _double(n):
    return n * 2


if __name__ == "__main__":
    import sys
    handle(int(sys.argv[1]))
'''


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """A production package with two front doors and a helper, imported from a folder of its own."""
    name = f"shop{next(_names)}"
    package = tmp_path / name
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "api.py").write_text(API, encoding="utf-8")
    # Another definition of the same name that nobody declared: a door is where it is defined, not
    # whatever has its name.
    (package / "other.py").write_text("def handle(n):\n    return n\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    api = importlib.import_module(f"{name}.api")
    surface = ProductionSurface.of(
        package, entry_points=(f"{name}.api:handle", f"{name}.api:outer"))
    return type("Shop", (), {"name": name, "api": api, "surface": surface, "root": tmp_path})


def _server(api):
    """A thread started before any window opens, which enters a door for whoever asks — which is
    what a server's thread is, and why nothing in a window could have marked it."""
    jobs, answers = queue.Queue(), queue.Queue()

    def serve():
        while True:
            job = jobs.get()
            if job is None:
                return
            door, n = job
            answers.put(getattr(api, door)(n))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()

    def ask(door, n):
        jobs.put((door, n))
        return answers.get(timeout=30)

    return ask, lambda: jobs.put(None)


def _child(shop, code, *args, after=()):
    """A child that inherits whatever the window put in the environment, and can import the sample.

    The sample's folder goes **after** what was inherited, as a real project's own paths do: what a
    window lends is first, and the paths the child adds for itself are not allowed to displace it.
    """
    inherited = [os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []
    env = {**os.environ,
           "PYTHONPATH": os.pathsep.join([*inherited, *map(str, after), str(shop.root)])}
    return subprocess.run([sys.executable, *code, *args], env=env, check=True, timeout=120,
                          capture_output=True, text=True)


# ---- a thread the window did not start ---------------------------------------------------------

@pytest.mark.proves("dev07-1-4-ur9", depth="component")
@pytest.mark.proves("dev07-1-4-sr6", depth="component")
def test_a_door_entered_on_a_thread_the_window_did_not_start_grounds_the_test(shop):
    ask, stop = _server(shop.api)
    try:
        trace = trace_call(shop.surface, lambda: ask("handle", 2))
    finally:
        stop()

    assert trace.entered_through == (f"{shop.name}.api:handle",)
    assert fact(trace, shop.surface) == GROUNDED


@pytest.mark.proves("dev07-1-4-sr6", depth="component")
def test_a_thread_the_outer_window_watches_still_reaches_the_window_a_test_opens(shop):
    """The board opens a window around every test, so a server a test starts is *watched* by that
    one — and the window the test opens for itself is the one it is not."""
    from plumb.adapters.python.trace import tracing

    with tracing(shop.surface):
        ask, stop = _server(shop.api)
        try:
            trace = trace_call(shop.surface, lambda: ask("handle", 2))
        finally:
            stop()

    assert trace.entered_through == (f"{shop.name}.api:handle",)


@pytest.mark.proves("dev07-1-4-sr6", depth="component")
def test_a_door_a_window_took_on_its_own_thread_is_not_also_claimed_by_the_one_around_it(shop):
    """An inner window replaces the outer one on the thread it was opened on. Crediting the door to
    both would name it twice for one request, and make the outer fact depend on how many windows a
    test happened to open."""
    from plumb.adapters.python.trace import tracing

    with tracing(shop.surface) as outer:
        inner = trace_call(shop.surface, lambda: shop.api.handle(2))

    assert inner.entered_through == (f"{shop.name}.api:handle",)
    assert outer.sealed().entered_through == ()


@pytest.mark.proves("dev07-1-4-sr8", depth="component")
def test_only_the_entry_is_carried_across_a_thread_never_what_it_ran(shop):
    """The helper the far thread ran is not the test's: it would otherwise read as production the
    test reached outside every door, and the test did not run it."""
    ask, stop = _server(shop.api)
    try:
        trace = trace_call(shop.surface, lambda: ask("handle", 2))
    finally:
        stop()

    assert trace.executed == ()
    assert trace.ran_outside_entry_point is False


@pytest.mark.proves("dev07-1-4-ur3", depth="component")
def test_the_outermost_door_on_a_far_thread_is_the_one_named(shop):
    ask, stop = _server(shop.api)
    try:
        trace = trace_call(shop.surface, lambda: ask("outer", 2))
    finally:
        stop()

    assert trace.entered_through == (f"{shop.name}.api:outer",), (
        "`outer` calls `handle`, and a door reached along the way is not where the test arrived")


@pytest.mark.proves("dev07-1-4-sr6", depth="component")
def test_a_door_entered_while_no_window_is_open_is_credited_to_no_test(shop):
    ask, stop = _server(shop.api)
    try:
        ask("handle", 2)
        trace = trace_call(shop.surface, lambda: None)
    finally:
        stop()

    assert trace.entered_through == ()


@pytest.mark.proves("dev07-1-4-sr6", depth="component")
def test_a_helper_entered_on_a_far_thread_is_not_a_door(shop):
    ask, stop = _server(shop.api)
    try:
        trace = trace_call(shop.surface, lambda: ask("_double", 2))
    finally:
        stop()

    assert trace.entered_through == ()


# ---- a process the test started ----------------------------------------------------------------

@pytest.mark.proves("dev07-1-4-ur9", depth="component")
@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_door_entered_in_a_process_the_test_started_grounds_the_test(shop):
    trace = trace_call(shop.surface, lambda: _child(
        shop, ["-c", f"import {shop.name}.api as a; a.handle(2)"]))

    assert trace.entered_through == (f"{shop.name}.api:handle",)
    assert fact(trace, shop.surface) == GROUNDED


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_door_run_as_the_module_a_process_was_started_with_is_still_that_door(shop):
    """`python -m pkg.api` runs the file as `__main__`, and a door is named by where it is defined."""
    trace = trace_call(shop.surface, lambda: _child(shop, ["-m", f"{shop.name}.api", "2"]))

    assert trace.entered_through == (f"{shop.name}.api:handle",)


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_process_given_an_environment_of_its_own_is_still_credited(shop):
    """A test that builds the child's environment by hand — and sets `PYTHONPATH` to find its code,
    as one has to — has replaced what the window lent. The window lends again at the one place that
    sees the environment the child will actually get."""
    mine = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(shop.root)}
    code = f"import {shop.name}.api as a; a.handle(2)"

    trace = trace_call(shop.surface, lambda: subprocess.run(
        [sys.executable, "-c", code], env=mine, check=True, timeout=120))

    assert trace.entered_through == (f"{shop.name}.api:handle",)
    assert mine == {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(shop.root)}, (
        "the test's own dictionary is the test's, and is handed back as it was")


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_window_a_test_opens_inside_the_boards_hears_from_its_own_processes(shop):
    """The board's window is open around every test, and a test about processes opens its own: the
    processes it starts answer to that one, and the one around it must not take their word."""
    from plumb.adapters.python.trace import tracing

    mine = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(shop.root)}
    code = f"import {shop.name}.api as a; a.handle(2)"

    with tracing(shop.surface):
        trace = trace_call(shop.surface, lambda: subprocess.run(
            [sys.executable, "-c", code], env=mine, check=True, timeout=120))

    assert trace.entered_through == (f"{shop.name}.api:handle",)


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_the_way_a_window_reaches_a_child_is_given_back_when_it_closes(shop):
    original = subprocess.Popen.__init__

    trace_call(shop.surface, lambda: None)

    assert subprocess.Popen.__init__ is original


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_process_started_by_the_process_the_test_started_is_the_tests_too(shop):
    inner = f"import {shop.name}.api as a; a.handle(2)"
    outer = ("import subprocess, sys; "
             f"subprocess.run([sys.executable, '-c', {inner!r}], check=True)")
    trace = trace_call(shop.surface, lambda: _child(shop, ["-c", outer]))

    assert trace.entered_through == (f"{shop.name}.api:handle",)


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_process_is_credited_for_the_door_and_not_for_a_definition_of_the_same_name(shop):
    trace = trace_call(shop.surface, lambda: _child(
        shop, ["-c", f"import {shop.name}.other as o; o.handle(2)"]))

    assert trace.entered_through == ()


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_process_that_enters_no_door_credits_nothing(shop):
    trace = trace_call(shop.surface, lambda: _child(
        shop, ["-c", f"import {shop.name}.api as a; a._double(2)"]))

    assert trace.entered_through == ()


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_process_that_enters_its_door_after_the_window_closed_is_credited_to_nobody(
        shop, tmp_path):
    """The process was the first test's and it ends in the second's. Crediting it there would hand
    the second test a front door it never drove."""
    gate = tmp_path / "go"
    waits = (f"import os, time, {shop.name}.api as a\n"
             f"while not os.path.exists({str(gate)!r}): time.sleep(0.05)\n"
             "a.handle(2)\n")
    started = []

    def start():
        inherited = [os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([*inherited, str(shop.root)])}
        started.append(subprocess.Popen([sys.executable, "-c", waits], env=env))

    first = trace_call(shop.surface, start)
    gate.write_text("now", encoding="utf-8")
    assert started[0].wait(timeout=120) == 0
    second = trace_call(shop.surface, lambda: None)

    assert first.entered_through == ()
    assert second.entered_through == ()


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_project_that_has_its_own_sitecustomize_keeps_it(shop, tmp_path):
    """The shim is a `sitecustomize`, so it is the one thing a project could already own."""
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    marker = tmp_path / "theirs-ran"
    (theirs / "sitecustomize.py").write_text(
        f"open({str(marker)!r}, 'w').write('yes')\n", encoding="utf-8")

    trace = trace_call(shop.surface, lambda: _child(
        shop, ["-c", f"import {shop.name}.api as a; a.handle(2)"], after=[theirs]))

    assert marker.read_text() == "yes"
    assert trace.entered_through == (f"{shop.name}.api:handle",)


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_the_environment_a_window_lent_is_given_back(shop):
    before = dict(os.environ)

    trace_call(shop.surface, lambda: None)

    assert dict(os.environ) == before


@pytest.mark.proves("dev07-1-4-sr7", depth="component")
def test_a_process_the_window_did_not_lend_to_writes_nothing(shop, tmp_path):
    """Outside a window nothing says where to put what a door saw, so a process started then is
    left exactly as it would have been without plumb."""
    done = _child(shop, ["-c", f"import {shop.name}.api as a; print(a.handle(2))"])

    assert done.stdout.strip() == "4"
    assert not any(tmp_path.glob("**/*.doors"))


@pytest.mark.proves("dev07-1-4-sr8", depth="component")
def test_the_machinery_that_lends_to_a_process_is_not_something_the_test_ran(tmp_path, monkeypatch):
    """Where Plumb is its own subject, its code is production, and starting a process runs the
    wrapper that lends to it. A test that did nothing else must still read as having touched nothing —
    not as one that ran production code no door reaches."""
    import plumb
    from plumb.adapters.python.surface import ProductionSurface

    surface = ProductionSurface.of(Path(plumb.__file__).parent, entry_points=("plumb.cli:main",))

    trace = trace_call(surface, lambda: subprocess.run(
        [sys.executable, "-c", "pass"], env={"PATH": os.environ.get("PATH", "")}, check=True,
        timeout=120))

    assert trace.executed == ()
    assert trace.ran_outside_entry_point is False
