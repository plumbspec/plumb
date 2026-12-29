"""Java's mutation pass: the core's session, run over Java's worker (``dev07-2-3``).

The rules, the order, the tally and the putting back are the core's (:mod:`plumb.core.mutate`), the same ones every language
is held to; what this brings is a **worker** in a JVM of its own (``org.plumbspec.MutationWorker``), which the core speaks to
over the mutation wire (:mod:`plumb.mutationwire`). The worker reports the sites of the union of what the stories scope,
compiles a mutant from memory into a folder of its own, and runs the citing tests against it in a JVM of its own.

**The project's source is never written to.** The pass that used to be here rewrote the adopter's file in place and parked the
original beside it, and so had a rescue file, a notice to say so, and a rule that nothing else touch the tree. None of that
is needed when the mutant never takes the file's place: a killed run leaves nothing a later board would measure, and a
``Ctrl-C`` puts back nothing because nothing was taken.

What the JVM wrote of the run is two files in the work folder, and they are all this reads: ``citations.tsv`` (story, test,
outcome) and ``wired.txt`` (test, the members it drove under a declared entry point).
"""

from __future__ import annotations

import subprocess
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

from plumb import mutationwire
from plumb.core import mutate
from plumb.core.manifest import Manifest

#: What a trial is allowed before the tests still running are given up on, as a Java mutation pass always allowed.
TIMEOUT_SECONDS = 120


def stories(work: Path) -> list:
    """Each story with a passing citation and something wired, as the session wants it: its tests and the members they drove.

    Only **passing** citations are run. A failing test kills every mutant it is handed for the reason it was already failing,
    so the score would credit a test for not working — the one place mutation could manufacture confidence rather than check it.
    """
    passing: dict = {}
    citations = work / "citations.tsv"
    if citations.is_file():
        for line in citations.read_text(encoding="utf-8").splitlines():
            story, _, rest = line.partition("\t")
            test, _, outcome = rest.rpartition("\t")
            if story and test and outcome == "passed":
                passing.setdefault(story, {})[test] = None
    wired: dict = {}
    scope = work / "wired.txt"
    if scope.is_file():
        for line in scope.read_text(encoding="utf-8").splitlines():
            test, _, members = line.partition("\t")
            if test and members:
                wired[test] = tuple(member for member in members.split(",") if member)
    found = []
    for story, tests in sorted(passing.items()):
        members = frozenset(member for test in tests for member in wired.get(test, ()))
        if members:
            found.append(mutate.Story(story, tuple(tests), members))
    return found


def floor(command: tuple, root: Path) -> float:
    """What every mutant pays before a single assertion runs: a JVM started, a launcher made, and nothing to run.

    Measured here, on this machine, because that is the number a person can act on. A floor rather than a forecast, and
    labelled as one: the real figure is higher by however long a mutant takes to compile and its tests take to run, and
    understating is the safe direction for a floor.
    """
    started = time.perf_counter()
    subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL, capture_output=True)
    return time.perf_counter() - started


class _Counting:
    """A realiser that remembers which mutants the project could not build: each is counted once, however many stories scope it."""

    def __init__(self, realiser):
        self._realiser = realiser
        self.unbuilt: list = []

    def realise(self, mutation: mutate.Mutation):
        mutant = self._realiser.realise(mutation)
        if not mutant.built:
            self.unbuilt.append(mutation)
        return mutant


def fill(manifest: Manifest, work: Path, command: tuple, root: Path,
         report: Callable[[str], None] | None = None, probe: tuple | None = None) -> Manifest:
    """Populate every story's mutation slot from a pass over the worker ``command`` starts.

    ``probe`` is a command that starts the JVM the tests run in and runs none, and is timed for the price's floor.
    """
    say = report or (lambda line: None)
    chosen = stories(work)
    if not chosen:
        say("mutation: nothing to mutate — no story drove code under a declared entry point")
        return manifest
    members = sorted(dict.fromkeys(member for story in chosen for member in story.scope))
    with mutationwire.connect(command, root) as remote:
        realiser = _Counting(remote.realiser())
        session = mutate.Session(remote.sites(members), realiser,
                                 remote.trial(bound_ms=TIMEOUT_SECONDS * 1000), can=remote.can)
        distinct = session.distinct(chosen)
        if not distinct:
            say("mutation: nothing to mutate — no story drove code under a declared entry point")
            return manifest
        if probe:
            from plumb import launch
            each = floor(probe, root)
            say(f"mutation: {distinct} mutants over {len(chosen)} stories — at least {launch._duration(distinct * each)} "
                f"({each:.1f}s JVM floor, measured here), plus compiling each and the tests themselves")
        else:
            say(f"mutation: {distinct} mutants over {len(chosen)} stories")
        say(WORKING_TREE_NOTICE)
        started, counted = time.perf_counter(), [0]

        def told(sid: str, done) -> None:
            counted[0] += 1
            if done.mutation:
                say(f"  [{counted[0]}/{len(chosen)}] {sid}: {done.mutation.killed}/{done.mutation.total} killed "
                    f"({time.perf_counter() - started:.0f}s elapsed)")

        scored = session.run(chosen, finished=told)
    for each in realiser.unbuilt:
        say(f"    skipped (would not compile): {each.operator} @ {each.site.member}:{each.site.line}")
    if realiser.unbuilt:
        count = len(realiser.unbuilt)
        say(f"  {count} mutant{'s' if count != 1 else ''} would not compile and "
            f"{'is' if count == 1 else 'are'} not counted in any story's total")
    return replace(manifest, stories={
        sid: replace(story, mutation=scored[sid].mutation if sid in scored else None)
        for sid, story in manifest.stories.items()})


#: What the run does to the adopter's tree, said where they can still stop (``dev07-2-2``): nothing, here.
WORKING_TREE_NOTICE = ("mutation: your source is not touched — each mutant is compiled in memory into a folder "
                       "of its own, so editing or checking out while this runs is safe")
