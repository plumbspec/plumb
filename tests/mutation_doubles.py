"""Stand-ins for the two halves of an adapter, so the engine's rules are tried with no language, no file and no test run.

The **realiser** writes a mutant and the **trial** runs the citing tests against it; here each records what it was
asked, in order, and the trial answers from a function of what it was handed. A trial answers *test by test*: which
failed, which were still running when the bound was reached, which it never began, which evaluated the mutated
expression, and whether the project could build the mutant at all.
"""

from __future__ import annotations

from plumb.core.mutate import Kind, Relation, Results, Site, Story


def comparison(relation=Relation.LT, *, line=1, position=0, member="m"):
    return Site(Kind.COMPARISON, member=member, file="f", line=line, position=position, relation=relation)


def branch(*, binds=False, line=1, position=0, member="m"):
    return Site(Kind.BRANCH, member=member, file="f", line=line, position=position, binds=binds)


def returning(returned, *, line=1, position=0, member="m"):
    return Site(Kind.RETURN, member=member, file="f", line=line, position=position, returned=returned)


def story(name, tests, *members):
    """A story, the tests citing it, and the functions its tests drove."""
    return Story(name, tuple(tests), frozenset(members))


class Log:
    """Everything the engine asked of the adapter, in order."""

    def __init__(self):
        self.events = []

    def kinds(self):
        return [e[0] for e in self.events]

    def ids(self, kind):
        return [e[1] for e in self.events if e[0] == kind]


class Mutant:
    def __init__(self, log, mutation):
        self.log, self.mutation = log, mutation

    def apply(self):
        self.log.events.append(("apply", self.mutation.id))

    def revert(self):
        self.log.events.append(("revert", self.mutation.id))


class Realiser:
    def __init__(self, log):
        self.log = log

    def realise(self, mutation):
        self.log.events.append(("realise", mutation.id))
        return Mutant(self.log, mutation)


class Trial:
    """Answers each trial from ``answer(mutation, tests)``; records what it was asked, groups included."""

    def __init__(self, log, answer=None, raises=None):
        self.log, self.answer, self.raises = log, answer or killed, raises
        self.asked = []

    def run(self, mutant, tests, groups=()):
        self.log.events.append(("run", mutant.mutation.id))
        self.asked.append((mutant.mutation.id, tuple(tests), tuple(groups)))
        if self.raises:
            raise self.raises
        return self.answer(mutant.mutation, tuple(tests))


# ---- the answers a trial can give ------------------------------------------------------------------------------


def killed(mutation, tests):
    """Every test noticed it."""
    return Results(noticed=frozenset(tests))


def survived(mutation, tests):
    """No test noticed it, and nothing is said about whether one reached it."""
    return Results()


def unbuildable(mutation, tests):
    """The project could not build it: nothing ran."""
    return Results(built=False)


def failing(*names):
    """Only the named tests notice it."""
    return lambda mutation, tests: Results(noticed=frozenset(names) & frozenset(tests))


def hanging_at(name, *, also=frozenset()):
    """The run reaches its bound while ``name`` is running: the tests before it passed, those after it never began."""
    def answer(mutation, tests):
        if name not in tests:
            return Results()
        at = tests.index(name)
        return Results(unfinished=frozenset({name}) | (frozenset(also) & frozenset(tests)),
                       unstarted=frozenset(tests[at + 1:]) - frozenset(also))
    return answer


def by_operator(mapping, default=killed):
    return lambda mutation, tests: mapping.get(mutation.operator, default)(mutation, tests)
