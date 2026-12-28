"""Python's mutation worker: the adapter's own parts, served over the mutation wire.

Run as ``python -m plumb.adapters.python.mutationworker ROOT...`` with the project's production roots (the ``ProductionSurface``
the launcher builds), it answers the core in :mod:`plumb.mutationserve` and brings only what is Python's: the sites a module
holds (:mod:`plumb.adapters.python.mutants`), the file a mutant is written into and put back
(:class:`~plumb.adapters.python.mutation.FileMutant`), and the interpreter that runs the citing tests against it
(:class:`~plumb.adapters.python.mutation.PytestTrial`).

A mutant that does not compile is one the project could not build: the worker says so, and no test is run against it
(``dev07-2-3-sr06``). Before this, such a mutant failed to import, every citing test failed with it, and it was counted
*killed*, which is the opposite of what it was.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from plumb import mutationserve
from plumb.adapters.python import mutants as rules
from plumb.adapters.python.mutation import RESCUE, TIMEOUT_SECONDS, FileMutant, PytestTrial, relative, source_text
from plumb.adapters.python.surface import ProductionSurface
from plumb.core.mutate import Mutation, Results, Site

#: What Python can render. ``never_match`` is not among them: Python has no guard whose binding negation takes out of scope.
INSTRUCTIONS = ("replace_relation", "negate_condition", "negate_value", "next_value", "no_value", "some_value")


class PythonWorker:
    name = "plumb-python"
    language = "python"
    instructions = INSTRUCTIONS

    def __init__(self, surface: ProductionSurface):
        self._surface = surface
        self._root: Path | None = None

    def open(self, root: Path) -> None:
        self._root = root.resolve()

    def sites(self, scope: tuple) -> list[Site]:
        located: dict = {}
        for member in scope:
            path = self._surface.locate(member)
            if path is not None:
                module, _, qualname = member.partition(":")
                located.setdefault(path, (module, set()))[1].add(qualname)
        found: list[Site] = []
        for path, (module, qualnames) in sorted(located.items()):
            found += rules.sites(source_text(path), module=module, scope=tuple(sorted(qualnames)),
                                 file=relative(path, self._root))
        return found

    def prepare(self, mutation: Mutation) -> FileMutant | None:
        path = self._root / mutation.site.file
        try:
            text = rules.render(source_text(path), module=mutation.site.member.partition(":")[0], mutation=mutation)
        except (rules.StaleSite, ValueError) as unfit:
            raise mutationserve.Refused(str(unfit)) from None
        try:
            compile(text, str(path), "exec")
        except SyntaxError:
            return None                                    # a mutant the project cannot build
        return FileMutant(mutation, path, text, self._root / RESCUE)

    def trial(self, mutant, tests: tuple, groups: tuple, bound_ms: int | None, stop: threading.Event) -> Results:
        bound = TIMEOUT_SECONDS if bound_ms is None else bound_ms / 1000
        return PytestTrial(self._root, bound, stop).run(mutant, tests, groups)


def main(argv: list) -> int:
    return mutationserve.serve_stdio(PythonWorker(ProductionSurface.of(*argv[1:])))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
