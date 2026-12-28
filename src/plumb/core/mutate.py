"""The mutation rules, held once, and the run that applies them (``dev07-2-1`` to ``dev07-2-4``).

What a comparison, a branch and a return *become* was written twice, once over one language's syntax tree and once
over another's, and the two drifted. It is one set of rules here, and this module knows no language: an adapter
reports the **sites** its code has, in the small vocabulary below, and realises the **instruction** a rule asks of
one site. It decides nothing about what to mutate, so the same program in two languages is mutated in the same places
in the same ways by construction; what can still differ is how each renders an instruction, and that is the adapter's
to prove against a fixture the two share.

The parts, each a value or a small object composed with the others:

* :class:`Relation` owns its own negation, so *never a neighbour* is stated once.
* a **rule** reads a :class:`Site` and answers with an **instruction**, or with nothing;
* :class:`Factory` makes a :class:`Mutation` of each (site, rule) pair, in the order the sites were reported;
* :class:`Session` takes the adapter's two parts — a *realiser*, which writes a mutant, and a *trial*, which runs the
  citing tests against it — and the stories to judge, and tallies what happened into each story's own
  :class:`~plumb.core.manifest.Mutation`. A mutant several stories scope is run **once**, and each story is read back
  from the results of its own tests alone (``dev07-2-3-sr11``).

Nothing here parses, builds or runs anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Iterable, Protocol

from plumb.core.manifest import Mutation as Score
from plumb.core.manifest import Survivor

FLIP_COMPARISON = "flip-comparison"
NEGATE_BRANCH = "negate-branch"
SWAP_RETURN = "swap-return"


# ---- the vocabulary an adapter reports its sites in --------------------------------------------------------------------


class Relation(Enum):
    """How a comparison relates its operands, and what flips it.

    A relation flips to its **negation** and never to a neighbour: ``<`` becomes ``>=`` and not ``>``, because a
    neighbour behaves identically on the boundary a test is most likely to use, which is an equivalent mutant on the
    one input it matters for (``dev07-2-4``).
    """

    EQ = "=="
    NE = "!="
    LT = "<"
    GE = ">="
    GT = ">"
    LE = "<="
    IN = "in"
    NOT_IN = "not in"
    IS = "is"
    IS_NOT = "is not"

    @property
    def negation(self) -> "Relation":
        return _NEGATION[self]


_NEGATION = {
    Relation.EQ: Relation.NE, Relation.NE: Relation.EQ,
    Relation.LT: Relation.GE, Relation.GE: Relation.LT,
    Relation.GT: Relation.LE, Relation.LE: Relation.GT,
    Relation.IN: Relation.NOT_IN, Relation.NOT_IN: Relation.IN,
    Relation.IS: Relation.IS_NOT, Relation.IS_NOT: Relation.IS,
}


class Kind(Enum):
    COMPARISON = "comparison"
    BRANCH = "branch"
    RETURN = "return"


class Returned(Enum):
    """What a return hands back, as the adapter classifies it: the one thing a rule needs to choose a *different* value."""

    BOOLEAN = "boolean"
    NUMERIC = "numeric"
    OTHER = "other"
    #: A literal absence of a value, where a value was expected.
    NOTHING = "nothing"


@dataclass(frozen=True)
class Site:
    """One place in the code a mutant may change, as its adapter found it.

    ``position`` orders sites within a file and is the only thing that ties a site found in one parse to the same site
    in the next, so an adapter assigns it the same way each time (``dev07-2-3-sr01``). ``member`` is spelled as the
    adapter's scope spells it.
    """

    kind: Kind
    member: str
    file: str
    line: int
    position: int
    relation: Relation | None = None
    returned: Returned | None = None
    #: A branch whose guard declares a binding its body uses (``dev07-2-3-sr09``).
    binds: bool = False


# ---- what a rule asks of a site -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ReplaceRelation:
    to: Relation


@dataclass(frozen=True)
class NegateCondition:
    """The branch is taken when it was not, and the other way."""


@dataclass(frozen=True)
class NeverMatch:
    """The guard never matches, in a form that keeps what it binds in scope: negating it would take the binding out
    of scope and the mutant could not be built (``dev07-2-3-sr09``)."""


@dataclass(frozen=True)
class NegateValue:
    """A boolean becomes its opposite."""


@dataclass(frozen=True)
class NextValue:
    """A number becomes the next one, of the same type."""


@dataclass(frozen=True)
class NoValue:
    """Whatever was returned becomes nothing."""


@dataclass(frozen=True)
class SomeValue:
    """Nothing becomes something."""


Instruction = (ReplaceRelation | NegateCondition | NeverMatch | NegateValue | NextValue | NoValue | SomeValue)


class Rule(Protocol):
    operator: str

    def instruct(self, site: Site) -> Instruction | None: ...


@dataclass(frozen=True)
class FlipComparison:
    operator: str = FLIP_COMPARISON

    def instruct(self, site: Site) -> Instruction | None:
        if site.kind is Kind.COMPARISON and site.relation is not None:
            return ReplaceRelation(site.relation.negation)
        return None


@dataclass(frozen=True)
class NegateBranch:
    operator: str = NEGATE_BRANCH

    def instruct(self, site: Site) -> Instruction | None:
        if site.kind is not Kind.BRANCH:
            return None
        return NeverMatch() if site.binds else NegateCondition()


@dataclass(frozen=True)
class SwapReturn:
    """A return swaps for a different value, never the same one (``dev07-2-3-sr02``)."""

    operator: str = SWAP_RETURN

    def instruct(self, site: Site) -> Instruction | None:
        if site.kind is not Kind.RETURN or site.returned is None:
            return None
        return _DIFFERENT[site.returned]


_DIFFERENT = {
    Returned.BOOLEAN: NegateValue(),
    Returned.NUMERIC: NextValue(),
    Returned.OTHER: NoValue(),
    Returned.NOTHING: SomeValue(),
}

RULES: tuple = (FlipComparison(), NegateBranch(), SwapReturn())

#: The operator set, in the names the manifest records. Where it should stop is a cost and catch tradeoff and is not
#: fixed (``dev07-2-3-u1``): adding or dropping a rule changes this list and no adapter.
OPERATORS = tuple(rule.operator for rule in RULES)


# ---- a mutation is a value --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Mutation:
    """One change to one site: which rule asked, where, and what it asked for. A value, so it can be counted, ordered,
    and sent to an adapter in another process."""

    operator: str
    site: Site
    instruction: Instruction

    @property
    def id(self) -> str:
        return f"{self.operator}:{self.site.file}:{self.site.line}:{self.site.position}"


class Factory:
    """Makes the mutations of a set of sites: one per (site, rule) pair a rule has an instruction for."""

    def __init__(self, rules: tuple = RULES):
        self._rules = rules

    def mutations(self, sites: Iterable[Site],
                  can: Callable[[Site, Instruction], bool] | None = None) -> tuple[Mutation, ...]:
        """In the order the sites were reported, then the rules'. ``can`` is the adapter saying which instructions its
        language can express, asked here so what a language cannot do is said before the plan and not found by a build
        that fails."""
        made = []
        for site in sites:
            for rule in self._rules:
                instruction = rule.instruct(site)
                if instruction is not None and (can is None or can(site, instruction)):
                    made.append(Mutation(rule.operator, site, instruction))
        return tuple(made)


# ---- the adapter's two parts, and what the run makes of them ---------------------------------------------------------------


@dataclass(frozen=True)
class Results:
    """What one trial saw, **test by test** — never one answer for the lot.

    A mutant several stories scope is run once over every test citing any of them, and each story is then judged by its
    own tests (``dev07-2-3-ur5``). One answer cannot be taken apart again, so a trial names the tests:

    * ``noticed`` — the tests that failed against the mutant;
    * ``unfinished`` — the tests still running when the run's bound was reached; they count as killed
      (``dev07-2-3-ur2``) because tests that never complete against broken code did not pass over it unmoved;
    * ``unstarted`` — the tests it never began, because the bound was reached or because it stopped once every group
      had its kill; the session runs again those a story with no kill still needs, without the ones that hung
      (``dev07-2-3-sr12``);
    * ``reached`` — the tests that evaluated the mutated expression; ``None`` is not reported, never a claim that no test
      reached it (``dev07-2-4-ur7``);
    * ``built`` — false where the project could not build the mutant: no test ran, so none could notice it
      (``dev07-2-3-sr06``).

    A test named in none of these passed.
    """

    noticed: frozenset = frozenset()
    unfinished: frozenset = frozenset()
    unstarted: frozenset = frozenset()
    reached: frozenset | None = None
    built: bool = True


class Mutant(Protocol):
    mutation: Mutation

    def apply(self) -> None: ...

    def revert(self) -> None: ...


class Realiser(Protocol):
    def realise(self, mutation: Mutation) -> Mutant: ...


class Trial(Protocol):
    def run(self, mutant: Mutant, tests: tuple, groups: tuple = ()) -> Results:
        """Run ``tests`` against the applied mutant. ``groups`` is each story's own tests: the trial *may* stop once
        every group holds a test that noticed, reporting the rest ``unstarted``; one that cannot simply runs them all."""
        ...


@dataclass(frozen=True)
class Story:
    """What a pass needs to know of a story: the tests citing it, and the members its tests drove."""

    id: str
    tests: tuple
    scope: frozenset


@dataclass(frozen=True)
class Plan:
    """What a story's pass would cost alone, counted before any of it runs (``dev07-2-2``)."""

    mutants: int
    tests: int

    @property
    def runnable(self) -> bool:
        return bool(self.mutants and self.tests)


@dataclass(frozen=True)
class Done:
    """What a pass found for one story. ``mutation`` is ``None`` where it has nothing to report, never a score out of
    zero (``dev07-2-4-ur2``); ``left_out`` is how many mutants the project could not build."""

    mutation: Score | None
    left_out: int = 0


@dataclass
class _Tally:
    killed: int = 0
    survivors: list = field(default_factory=list)
    left_out: int = 0
    owed: int = 0

    def done(self) -> Done:
        total = self.killed + len(self.survivors)
        return Done(Score(total, self.killed, tuple(self.survivors)) if total else None, self.left_out)


@dataclass(frozen=True)
class _Verdict:
    """What deciding one mutant came to, per story that owns it: killed or not, and whether its tests reached it."""

    built: bool
    killed: frozenset = frozenset()
    reached: frozenset | None = None


class Session:
    """Every story's pass over one set of sites: each mutation applied alone, tried by every test that could notice it,
    and put back; each story read back from its own tests.

    A mutant that more than one story scopes is realised, applied, tried and reverted **once**, against the tests citing
    any of them (``dev07-2-3-sr11``); doing it per story would build the same bytes thirty times to learn the same
    thing. What keeps that honest is one invariant: a story's :class:`Done` is what it would be were it the only story
    in the session (``dev07-2-3-ur5``), whatever another story's tests pass, fail or hang on.
    """

    def __init__(self, sites: Iterable[Site], realiser: Realiser, trial: Trial,
                 can: Callable[[Site, Instruction], bool] | None = None, rules: tuple = RULES):
        self._mutations = Factory(rules).mutations(sites, can)
        self._realiser = realiser
        self._trial = trial

    # ---- the price, from the sites alone: counting is never the generation of a mutant (``dev07-2-2-sr1``) ---------------

    def plan(self, story: Story) -> Plan:
        """What this story costs alone: each story's own price is still what it would cost without the others."""
        return Plan(sum(1 for m in self._mutations if self._scopes(story, m)), len(story.tests))

    def distinct(self, stories: Iterable[Story]) -> int:
        """The mutants a run of these stories runs: one that several scope is counted once, because it is run once
        (``dev07-2-2-sr3``)."""
        stories = list(stories)
        return sum(1 for m in self._mutations if self._owners(stories, m))

    # ---- the run -----------------------------------------------------------------------------------------------------

    def run(self, stories: Iterable[Story], finished: Callable[[str, Done], None] | None = None) -> dict:
        """Every story's :class:`Done`, by id. ``finished`` is told of a story as its last mutant is decided — the
        stories with nothing to run are in the result and are not told of."""
        stories = list(stories)
        tallies = {story.id: _Tally() for story in stories}
        owned = [(m, self._owners(stories, m)) for m in self._mutations]
        for _, owners in owned:
            for story in owners:
                tallies[story.id].owed += 1
        for mutation, owners in owned:
            if not owners:
                continue
            verdict = self._decide(mutation, owners)
            for story in owners:
                self._read_back(tallies[story.id], mutation, story, verdict)
                tallies[story.id].owed -= 1
                if finished and tallies[story.id].owed == 0:
                    finished(story.id, tallies[story.id].done())
        return {sid: tally.done() for sid, tally in tallies.items()}

    @staticmethod
    def _scopes(story: Story, mutation: Mutation) -> bool:
        return bool(story.tests) and mutation.site.member in story.scope

    def _owners(self, stories: list, mutation: Mutation) -> list:
        return [story for story in stories if self._scopes(story, mutation)]

    @staticmethod
    def _read_back(tally: _Tally, mutation: Mutation, story: Story, verdict: _Verdict) -> None:
        if not verdict.built:
            tally.left_out += 1
        elif verdict.killed & set(story.tests):
            tally.killed += 1
        else:
            site = mutation.site
            reached = None if verdict.reached is None else bool(verdict.reached & set(story.tests))
            tally.survivors.append(Survivor(mutation.operator, site.member, site.file, site.line, reached))

    def _decide(self, mutation: Mutation, owners: list) -> _Verdict:
        mutant = self._realiser.realise(mutation)
        try:
            mutant.apply()
            return self._tries(mutant, owners)
        finally:
            mutant.revert()

    def _tries(self, mutant: Mutant, owners: list) -> _Verdict:
        """Try the union of the owners' tests, and run again what a hang or an early stop left a story still needing.

        A test that finished keeps its own result; one that did not finish is killed; one that never began is run again
        *without* the ones that hung — and only if a story that owns it has no kill yet (``dev07-2-3-sr12``). Each
        round decides at least one test, or the rest are called killed, so a trial that reports everything unstarted
        cannot hold the pass forever.
        """
        pending = tuple(dict.fromkeys(test for story in owners for test in story.tests))
        killed: set = set()
        reached: set | None = None
        while pending:
            alive = [story for story in owners if not killed & set(story.tests)]
            results = self._trial.run(mutant, pending, tuple(story.tests for story in alive))
            if not results.built:
                return _Verdict(False)
            if results.reached is not None:
                reached = (reached or set()) | set(results.reached)
            asked = set(pending)
            killed |= set(results.noticed) | set(results.unfinished)
            undecided = set(results.unstarted) & asked
            progressed = bool(asked - undecided)
            needed = {test for story in owners if not killed & set(story.tests) for test in story.tests} & undecided
            if needed and not progressed:
                killed |= needed
                break
            pending = tuple(test for test in pending if test in needed)
        return _Verdict(True, frozenset(killed), None if reached is None else frozenset(reached))
