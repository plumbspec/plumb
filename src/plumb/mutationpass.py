"""The mutation pass every adapter shares: the core's session, run over the worker an adapter has started (``dev07-2-3``).

What a language brings is a **worker** (:mod:`plumb.mutationwire`) and the two facts a pass needs from the run that came
before it — which of each story's tests passed, and which members of the project each one drove under a declared entry
point. Everything after that is the same for every language, so it is written once and an adapter's own module is only
what it reads those facts from and what it says to the person: the session (:class:`plumb.core.mutate.Session`), the
worker's lifetime, the count of mutants the project could not build, the price, and the line each story is given as it
finishes.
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

#: What a trial is allowed before the tests still running are given up on.
TIMEOUT_SECONDS = 120


def story_list(passing: dict, wired: dict) -> list:
    """Each story with a passing citation and something wired, as the session wants it: its tests and the members they drove.

    ``passing`` is each story's tests that passed, and ``wired`` each test's members. Only **passing** citations are run: a
    failing test kills every mutant it is handed for the reason it was already failing, so the score would credit a test for
    not working — the one place mutation could manufacture confidence rather than check it.
    """
    found = []
    for story, tests in sorted(passing.items()):
        members = frozenset(member for test in tests for member in wired.get(test, ()))
        if members:
            found.append(mutate.Story(story, tuple(tests), members))
    return found


def wired_members(path: Path) -> dict:
    """The file an adapter's run wrote of what each test drove: one line a test, the test and its members, tab and commas."""
    wired: dict = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            test, _, members = line.partition("\t")
            if test and members:
                wired[test] = tuple(member for member in members.split(",") if member)
    return wired


def floor(command: tuple, root: Path) -> float:
    """What every mutant pays before a single assertion runs: a process started, a runner made, and nothing to run.

    Measured here, on this machine, because that is the number a person can act on. A floor rather than a forecast, and
    labelled as one: the real figure is higher by however long the tests take, and understating is the safe direction for a
    floor.
    """
    started = time.perf_counter()
    subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL, capture_output=True)
    return time.perf_counter() - started


class Counting:
    """A realiser that remembers which mutants the project could not build: each is counted once, however many stories scope it."""

    def __init__(self, realiser):
        self._realiser = realiser
        self.unbuilt: list = []

    def realise(self, mutation: mutate.Mutation):
        mutant = self._realiser.realise(mutation)
        if not mutant.built:
            self.unbuilt.append(mutation)
        return mutant


def fill(manifest: Manifest, chosen: list, command: tuple, root: Path, report: Callable[[str], None] | None = None, *,
         probe: tuple | None = None, floor_label: str, floor_tail: str, notice: str, unbuilt: str) -> Manifest:
    """Populate every story's mutation slot from a pass over the worker ``command`` starts.

    ``probe`` is a command that starts what the tests run in and runs none, and is timed for the price's floor, named by
    ``floor_label`` and followed by ``floor_tail``. ``notice`` is what the pass does to the adopter's tree, said where they can
    still stop (``dev07-2-2``), and ``unbuilt`` is how a mutant the project could not build is described.
    """
    say = report or (lambda line: None)
    if not chosen:
        say("mutation: nothing to mutate — no story drove code under a declared entry point")
        return manifest
    members = sorted(dict.fromkeys(member for story in chosen for member in story.scope))
    with mutationwire.connect(command, root) as remote:
        realiser = Counting(remote.realiser())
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
                f"({each:.1f}s {floor_label}){floor_tail}")
        else:
            say(f"mutation: {distinct} mutants over {len(chosen)} stories")
        say(notice)
        started, counted = time.perf_counter(), [0]

        def told(sid: str, done) -> None:
            counted[0] += 1
            if done.mutation:
                say(f"  [{counted[0]}/{len(chosen)}] {sid}: {done.mutation.killed}/{done.mutation.total} killed "
                    f"({time.perf_counter() - started:.0f}s elapsed)")

        scored = session.run(chosen, finished=told)
    for each in realiser.unbuilt:
        say(f"    skipped ({unbuilt}): {each.operator} @ {each.site.member}:{each.site.line}")
    if realiser.unbuilt:
        count = len(realiser.unbuilt)
        say(f"  {count} mutant{'s' if count != 1 else ''} {unbuilt} and "
            f"{'is' if count == 1 else 'are'} not counted in any story's total")
    return replace(manifest, stories={
        sid: replace(story, mutation=scored[sid].mutation if sid in scored else None)
        for sid, story in manifest.stories.items()})
