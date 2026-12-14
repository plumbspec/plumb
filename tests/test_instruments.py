"""Two Python instruments, one trace (``dev07-1-3-sr18``).

Where the runtime offers `sys.monitoring` (3.12 and up) the adapter observes with it, because it can
switch a code object's events off once and never pay for it again, where `sys.settrace` pays on every
call. Every runtime still carries `sys.settrace`, and a fact must never say which one observed it —
so each workload here is traced by both and the two traces have to be the same, field for field.
"""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from plumb.adapters.python import trace as tracer
from plumb.adapters.python.surface import ProductionSurface

SAMPLE = Path(__file__).parent / "sample_instruments"

needs_monitoring = pytest.mark.skipif(
    not hasattr(sys, "monitoring"), reason="sys.monitoring is 3.12 and up")


@pytest.fixture
def shapes():
    sys.path.insert(0, str(SAMPLE.parent))
    import sample_instruments
    return sample_instruments


def _surface():
    return ProductionSurface.of(SAMPLE, entry_points=(
        "sample_instruments:door", "sample_instruments:inner_door",
        "sample_instruments:failing_door", "sample_instruments:door_yielding",
        "sample_instruments:drains"))


def _both(monkeypatch, work):
    seen = {}
    for name in ("settrace", "monitoring"):
        monkeypatch.setattr(tracer, "INSTRUMENT", name)
        seen[name] = tracer.trace_call(_surface(), work)
    return seen["settrace"], seen["monitoring"]


def _swallow(fn, *args):
    try:
        fn(*args)
    except ValueError:
        pass


def _thrown_into(steps):
    next(steps)
    try:
        steps.throw(KeyError("stop"))   # the throw is a `call`, the unwind out of it a `return`
    except KeyError:
        pass


WORKLOADS = {
    "doors, generators and recursion": lambda s: (s.door(3), s.recurse(4)),
    "a door left by raising": lambda s: _swallow(s.failing_door, 2),
    "a door that suspends and resumes": lambda s: (list(s.door_yielding(3)), s.outside(1)),
    "a generator made outside a door and drained inside": lambda s: s.drains(s._steps(3)),
    "a suspended door thrown into": lambda s: _thrown_into(s.door_yielding(3)),
    "production code no door reaches": lambda s: s.outside(2),
    "a thread the work starts": lambda s: s.starts_a_thread(2),
    "the artifact read as data": lambda s: (SAMPLE / "__init__.py").read_text(),
}


@needs_monitoring
@pytest.mark.proves("dev07-1-3", depth="component")
@pytest.mark.parametrize("workload", WORKLOADS, ids=list(WORKLOADS))
def test_both_instruments_record_the_same_trace(monkeypatch, shapes, workload):
    settrace, monitoring = _both(monkeypatch, lambda: WORKLOADS[workload](shapes))

    assert settrace.executed or settrace.reads, "the workload has to touch the artifact"
    assert monitoring == settrace


@needs_monitoring
@pytest.mark.proves("dev07-1-3", depth="component")
def test_both_instruments_follow_a_task_queued_to_a_pool_that_was_already_running(
        monkeypatch, shapes):
    pool = ThreadPoolExecutor(1)
    try:
        pool.submit(lambda: None).result()
        settrace, monitoring = _both(monkeypatch, lambda: shapes.queues_a_task(pool, 2))
    finally:
        pool.shutdown()

    assert "sample_instruments:door" in settrace.entered_through
    assert monitoring == settrace


@needs_monitoring
@pytest.mark.proves("dev07-1-3", depth="component")
def test_a_window_inside_a_window_leaves_the_outer_one_seeing_what_it_saw(monkeypatch, shapes):
    """Code switched off for the inner surface is not production to it, and still is to the outer —
    so switching events off cannot outlive the surface that decided it."""
    other = ProductionSurface.of(Path(__file__).parent / "sample_project")
    seen = {}
    for name in ("settrace", "monitoring"):
        monkeypatch.setattr(tracer, "INSTRUMENT", name)
        with tracer.tracing(_surface()) as outer:
            shapes.outside(1)
            tracer.trace_call(other, lambda: shapes.outside(1))
            shapes.outside(2)
        seen[name] = outer.sealed()

    assert seen["settrace"].executed.count("sample_instruments:outside") == 2
    assert seen["monitoring"] == seen["settrace"]


@needs_monitoring
@pytest.mark.proves("dev07-1-3", depth="component")
def test_a_thread_started_in_a_window_inside_a_window_is_still_followed(monkeypatch, shapes):
    """With one window open, `threading`'s bootstrap is switched off before anything asks whose
    thread it is. With two it is not, and asking there decided the new thread belonged to nobody."""
    monkeypatch.setattr(tracer, "INSTRUMENT", "monitoring")
    with tracer.tracing(ProductionSurface.of(Path(__file__).parent / "sample_project")):
        settrace, monitoring = _both(monkeypatch, lambda: shapes.starts_a_thread(2))

    assert "sample_instruments:door" in settrace.executed
    assert monitoring == settrace


@needs_monitoring
@pytest.mark.proves("dev07-1-3", depth="component")
def test_the_cheaper_instrument_is_the_one_a_capable_runtime_gets():
    assert tracer.INSTRUMENT == "monitoring"


@needs_monitoring
@pytest.mark.proves("dev07-1-3", depth="component")
def test_both_instruments_agree_on_cases_filed_over_http_until_a_bound_refuses(monkeypatch):
    """The receiver that made the adapter 80x slower: every request served on a thread the server
    starts, through one declared door, until the bound refuses (`sample_receiver`)."""
    sys.path.insert(0, str(SAMPLE.parent))
    import sample_receiver

    surface = ProductionSurface.of(SAMPLE.parent / "sample_receiver",
                                   entry_points=("sample_receiver:Handler._dispatch",))
    seen, codes = {}, {}
    for name in ("settrace", "monitoring"):
        monkeypatch.setattr(tracer, "INSTRUMENT", name)
        with tracer.tracing(surface) as recorder:
            codes[name] = sample_receiver.drive(sample_receiver.BOUND + 5)
        seen[name] = recorder.sealed()

    assert codes["settrace"][-1] == 429, "the workload has to reach the bound"
    assert seen["settrace"].entered_through == ("sample_receiver:Handler._dispatch",)
    assert seen["monitoring"] == seen["settrace"]
