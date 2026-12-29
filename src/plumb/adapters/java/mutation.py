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

from pathlib import Path
from typing import Callable

from plumb import mutationpass
from plumb.core.manifest import Manifest

#: What a trial is allowed before the tests still running are given up on, as a Java mutation pass always allowed.
TIMEOUT_SECONDS = mutationpass.TIMEOUT_SECONDS


def stories(work: Path) -> list:
    """Each story with a passing citation and something wired, as the session wants it: its tests and the members they drove."""
    passing: dict = {}
    citations = work / "citations.tsv"
    if citations.is_file():
        for line in citations.read_text(encoding="utf-8").splitlines():
            story, _, rest = line.partition("\t")
            test, _, outcome = rest.rpartition("\t")
            if story and test and outcome == "passed":
                passing.setdefault(story, {})[test] = None
    return mutationpass.story_list(passing, mutationpass.wired_members(work / "wired.txt"))


def fill(manifest: Manifest, work: Path, command: tuple, root: Path,
         report: Callable[[str], None] | None = None, probe: tuple | None = None) -> Manifest:
    """Populate every story's mutation slot from a pass over the worker ``command`` starts.

    ``probe`` is a command that starts the JVM the tests run in and runs none, and is timed for the price's floor.
    """
    return mutationpass.fill(manifest, stories(work), command, root, report, probe=probe, floor_label="JVM floor, measured here",
                             floor_tail=", plus compiling each and the tests themselves", notice=WORKING_TREE_NOTICE,
                             unbuilt="would not compile")


#: What the run does to the adopter's tree, said where they can still stop (``dev07-2-2``): nothing, here.
WORKING_TREE_NOTICE = ("mutation: your source is not touched — each mutant is compiled in memory into a folder "
                       "of its own, so editing or checking out while this runs is safe")
