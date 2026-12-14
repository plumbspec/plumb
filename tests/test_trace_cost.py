"""What observation costs, held by counting rather than by timing (``dev07-1-3-nfr1``).

Each case here is a shape that once made the Python adapter many times slower than the suite it
observed, kept as corpus in `sample_receiver` and `sample_migrating`. A clock would make these
flaky; counting the work the recorder does is the same claim without the noise.
"""

import pathlib
import sys
from collections import Counter
from pathlib import Path

import pytest

from plumb.adapters.python import trace as tracer
from plumb.adapters.python.surface import ProductionSurface

TESTS = Path(__file__).parent

needs_monitoring = pytest.mark.skipif(
    not hasattr(sys, "monitoring"), reason="sys.monitoring is 3.12 and up")


@pytest.fixture
def corpus():
    sys.path.insert(0, str(TESTS))
    yield
    sys.path.remove(str(TESTS))


def _not_production(n):
    return n + 1


@needs_monitoring
@pytest.mark.proves("dev07-1-3", depth="component")
@pytest.mark.parametrize("nested", [False, True], ids=["alone", "inside another window"])
def test_code_outside_the_surface_is_asked_about_once_however_often_it_runs(monkeypatch, nested):
    """`sys.monitoring` lets a code object's events be switched off, so code that is not production
    is asked about on its first call and never again (``dev07-1-3-sr18``). `sys.settrace` asks on
    every call, which on plumb-ops' suite was 9 million questions. Inside another window — which is
    where every test runs when a board observes its own suite — code that neither window counts as
    production goes the same way."""
    sys.path.insert(0, str(TESTS))
    import sample_project

    asked = Counter()
    passes_by = tracer._Recorder._passes_by

    def counting(recorder, code):
        asked[code] += 1
        return passes_by(recorder, code)

    monkeypatch.setattr(tracer, "INSTRUMENT", "monitoring")
    monkeypatch.setattr(tracer._Recorder, "_passes_by", counting)

    def asked_over(calls):
        """How often the recorder is asked about `_not_production` while it runs `calls` times.
        A fresh surface each time, so nothing switched off by the last measurement carries over."""
        surface = ProductionSurface.of(TESTS / "sample_project",
                                       entry_points=("sample_project:handle_request",))
        asked.clear()

        def work():
            for n in range(calls):
                _not_production(n)
                sample_project.handle_request(n)

        if nested:
            with tracer.tracing(ProductionSurface.of(TESTS / "sample_shapes")):
                trace = tracer.trace_call(surface, work)
        else:
            trace = tracer.trace_call(surface, work)
        assert trace.entered_through == ("sample_project:handle_request",)
        return asked[_not_production.__code__]

    few, many = asked_over(5), asked_over(500)
    assert many == few, f"asked {few} times over 5 calls and {many} over 500"

@pytest.mark.proves("dev07-1-3", depth="component")
def test_a_fixture_applying_migrations_places_each_file_once_over_many_tests(corpus, monkeypatch):
    """Fifty single-file roots and a hundred migrations read before every test: the shape that cost
    plumb-ops ~0.8s per fixture when each window placed every file afresh."""
    import sample_migrating

    placed = Counter()
    resolve = pathlib.Path.resolve

    def counting(self, *args, **kwargs):
        placed[str(self)] += 1
        return resolve(self, *args, **kwargs)

    surface = ProductionSurface.of(*sample_migrating.ROOTS)
    monkeypatch.setattr(pathlib.Path, "resolve", counting)
    for _ in range(20):
        with tracer.watching_reads(surface) as fixture:
            sample_migrating.apply_migrations()
    monkeypatch.undo()

    assert len(sample_migrating.ROOTS) == 50 and len(sample_migrating.MIGRATIONS) == 114
    assert fixture.reads == [], "a migration is data the fixture read, not production code"
    assert max(placed[str(m)] for m in sample_migrating.MIGRATIONS) == 1
