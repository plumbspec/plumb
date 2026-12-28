"""Python's mutation pass over stories that overlap, in real pytest runs (`dev07-2-3`, `dev07-2-2`).

The engine's rules are tried against stand-ins in `test_mutate_across_stories.py`; this is the same invariant against a
real project and a real interpreter: two stories whose tests drive the same code are scored as each would be alone, and
a mutant they share is launched once.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from plumb.adapters.python import mutation
from plumb.adapters.python.mutation import OptIn, fill, plan
from plumb.adapters.python.surface import ProductionSurface
from plumb.core.manifest import GROUNDED, PASSED, Citation, Manifest, Story

pytestmark = pytest.mark.proves("dev07-2-3", depth="component")

SOURCE = '''
def entry(n):
    total = 0
    if n > 0:
        total = double(n)
    return total


def double(n):
    return n * 2
'''

#: `test_checks` asserts what `entry` returns, so it notices every mutant; `test_runs` only calls it, so it notices none —
#: both drive the same two functions, which is what makes their mutants shared.
TESTS = '''
import sys
sys.path.insert(0, {src!r})
from {pkg}.core import entry


def test_checks():
    assert entry(2) == 4 and entry(0) == 0


def test_runs():
    entry(2)
'''

CHECKS, RUNS = "test_over.py::test_checks", "test_over.py::test_runs"


def project(tmp_path: Path):
    pkg = "over_" + "".join(c if c.isalnum() else "_" for c in tmp_path.name)[:40]
    root = tmp_path / "proj"
    (root / "src" / pkg).mkdir(parents=True)
    (root / "src" / pkg / "__init__.py").write_text("")
    (root / "src" / pkg / "core.py").write_text(SOURCE)
    (root / "test_over.py").write_text(TESTS.format(src=str(root / "src"), pkg=pkg))
    surface = ProductionSurface.of(root / "src" / pkg, entry_points=(f"{pkg}.core:entry",))
    return root, surface, (f"{pkg}.core:entry", f"{pkg}.core:double")


def plans_for(surface, wired, **stories):
    return {sid: plan(sid, tests, {t: wired for t in tests}, surface) for sid, tests in stories.items()}


def launches(monkeypatch):
    """Every pytest process the pass starts."""
    started = []
    real = mutation._pytest

    def counting(args, root, **kwargs):
        started.append(tuple(args))
        return real(args, root, **kwargs)

    monkeypatch.setattr(mutation, "_pytest", counting)
    return started


def test_a_story_scores_the_same_beside_an_overlapping_story_as_it_does_alone(tmp_path):
    """`dev07-2-3-ur5`: the story whose test checks kills what it kills, and the one that only runs survives what it
    survives, whichever of them is in the run."""
    root, surface, wired = project(tmp_path)
    plans = plans_for(surface, wired, X=(CHECKS,), Y=(RUNS,))
    alone = {sid: mutation.run(one, root) for sid, one in plans.items()}
    session, stories = mutation._session(plans, root)
    together = {sid: done.mutation for sid, done in session.run(stories).items()}
    assert together == alone
    assert alone["X"].killed == alone["X"].total > 0 and alone["Y"].killed == 0 and alone["Y"].survivors


def test_stories_that_scope_different_functions_of_one_file_are_each_scored_as_they_would_be_alone(tmp_path):
    """The union of what they scope is found once, and each story reads back only the functions it drove."""
    root, surface, wired = project(tmp_path)
    plans = {"X": plan("X", (CHECKS,), {CHECKS: wired}, surface),
             "Z": plan("Z", (RUNS,), {RUNS: wired[1:]}, surface)}        # only `double`
    assert 0 < plans["Z"].mutants < plans["X"].mutants
    alone = {sid: mutation.run(one, root) for sid, one in plans.items()}
    session, stories = mutation._session(plans, root)
    assert {sid: done.mutation for sid, done in session.run(stories).items()} == alone
    assert session.distinct(stories) == plans["X"].mutants, "Z's mutants are among X's, so the run costs X's"


def test_a_mutant_two_stories_share_is_launched_once_and_not_once_per_story(tmp_path, monkeypatch):
    """`dev07-2-3-sr11`. Two stories over the same code, each with its own test, are two test processes per mutant if
    run apart and one if run together — and the one carries both stories' tests."""
    root, surface, wired = project(tmp_path)
    plans = plans_for(surface, wired, X=(CHECKS,), Y=(RUNS,))
    session, stories = mutation._session(plans, root)
    distinct = session.distinct(stories)
    started = launches(monkeypatch)
    session.run(stories)
    runs = [args for args in started if "--collect-only" not in args]
    assert distinct > 0 and len(runs) >= distinct
    shared = [args for args in runs if set(args) == {CHECKS, RUNS}]
    assert len(shared) == distinct, "every mutant is faced by both stories' tests in one launch, and none is launched twice"


@pytest.mark.proves("dev07-2-2", depth="component")
def test_the_price_a_run_announces_counts_a_shared_mutant_once(tmp_path):
    """`dev07-2-2-sr3`: the floor never exceeds the work."""
    root, surface, wired = project(tmp_path)
    manifest = Manifest(stories={sid: Story(citations=(Citation(test=test, depth="wiring", result=PASSED,
                                                                grounding=GROUNDED),))
                                 for sid, test in (("X", CHECKS), ("Y", RUNS))})
    said = []
    fill(manifest, {CHECKS: wired, RUNS: wired}, surface, OptIn(enabled=True), root=root, report=said.append)
    alone = plan("X", (CHECKS,), {CHECKS: wired}, surface).mutants
    price = next(line for line in said if " mutants over " in line)
    assert f"mutation: {alone} mutants over 2 stories" in price, price
    assert f"{alone * 2} mutants" not in price


def test_each_story_is_told_as_it_finishes_in_the_form_the_launcher_reads(tmp_path):
    root, surface, wired = project(tmp_path)
    manifest = Manifest(stories={sid: Story(citations=(Citation(test=test, depth="wiring", result=PASSED,
                                                                grounding=GROUNDED),))
                                 for sid, test in (("X", CHECKS), ("Y", RUNS))})
    said = []
    filled = fill(manifest, {CHECKS: wired, RUNS: wired}, surface, OptIn(enabled=True), root=root, report=said.append)
    told = [line for line in said if line.lstrip().startswith("[")]
    assert [line.split("]")[0].strip() + "]" for line in told] == ["[1/2]", "[2/2]"], said
    assert filled.stories["X"].mutation.killed == filled.stories["X"].mutation.total
    assert filled.stories["Y"].mutation.killed == 0
