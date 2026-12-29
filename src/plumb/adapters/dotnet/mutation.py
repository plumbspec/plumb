"""The .NET mutation pass: the core's session, run over .NET's worker (``dev07-2-3``).

The rules, the order, the tally and the putting back are the core's (:mod:`plumb.core.mutate`), and what every adapter's pass
shares is :mod:`plumb.mutationpass`; what this brings is a **worker** (``PlumbSpec.Adapter mutation-worker``) which the core
speaks to over the mutation wire (:mod:`plumb.mutationwire`). The worker reports the sites of the compiled production code,
and runs the citing tests against a mutant that is a few instructions changed as the runtime compiles one method.

**Nothing is built and nothing of the project is written to.** A mutant is a line in a file the instrumenter, loaded into the
test host the way it is for the board's own run, reads when the host starts. The tests run on the assemblies the build already
wrote, so a killed run leaves nothing a later board would measure.

What the run before it left is two things, and they are all this reads: the manifest the board is made from, for which tests
passed, and ``wired.txt`` beside it (test, the members it drove under a declared entry point).
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from plumb import mutationpass
from plumb.core.manifest import Manifest


def stories(manifest: Manifest, work: Path) -> list:
    """Each story with a passing citation and something wired, as the session wants it: its tests and the members they drove."""
    passing = {sid: {citation.test: None for citation in story.citations if citation.ran_and_passed}
               for sid, story in manifest.stories.items()}
    return mutationpass.story_list({sid: tests for sid, tests in passing.items() if tests},
                                   mutationpass.wired_members(work / "wired.txt"))


def fill(manifest: Manifest, work: Path, command: tuple, root: Path, report: Callable[[str], None] | None = None,
         probe: tuple | None = None) -> Manifest:
    """Populate every story's mutation slot from a pass over the worker ``command`` starts.

    ``probe`` is a command that starts the test host and runs no test, and is timed for the price's floor.
    """
    return mutationpass.fill(manifest, stories(manifest, work), command, root, report, probe=probe,
                             floor_label="test host floor, measured here", floor_tail=", plus the tests themselves",
                             notice=WORKING_TREE_NOTICE, unbuilt="could not be made")


#: What the run does to the adopter's tree, said where they can still stop (``dev07-2-2``): nothing, here.
WORKING_TREE_NOTICE = ("mutation: your source is not touched and nothing is built — each mutant changes a few instructions "
                       "of the assemblies your tests already run, as the runtime compiles them, so rebuilding while this "
                       "runs would change what is mutated")
