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
* :class:`Run` takes the adapter's two parts — a *realiser*, which writes a mutant, and a *trial*, which runs the
  citing tests against it — and tallies what happened into the manifest's own :class:`~plumb.core.manifest.Mutation`.

Nothing here parses, builds or runs anything.
"""

from __future__ import annotations

from dataclasses import dataclass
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


class Outcome(Enum):
    KILLED = "killed"
    SURVIVED = "survived"
    #: A mutant the project cannot build: no test ran, so none could notice it (``dev07-2-3-sr06``).
    INVALID = "invalid"
    #: A run that did not finish inside its bound; it counts as killed (``dev07-2-3-ur2``).
    TIMEOUT = "timeout"


@dataclass(frozen=True)
class Verdict:
    """What a trial saw. ``reached`` is whether any citing test evaluated the mutated expression; ``None`` is not
    reported, never a claim that it was unreachable (``dev07-2-4-ur7``)."""

    outcome: Outcome
    reached: bool | None = None


class Mutant(Protocol):
    mutation: Mutation

    def apply(self) -> None: ...

    def revert(self) -> None: ...


class Realiser(Protocol):
    def realise(self, mutation: Mutation) -> Mutant: ...


class Trial(Protocol):
    def run(self, mutant: Mutant, tests: tuple) -> Verdict: ...


@dataclass(frozen=True)
class Plan:
    """What a pass would run, costed before any of it does (``dev07-2-2``)."""

    mutants: int
    tests: int

    @property
    def runnable(self) -> bool:
        return bool(self.mutants and self.tests)


@dataclass(frozen=True)
class Done:
    """What a pass found. ``mutation`` is ``None`` where it has nothing to report, never a score out of zero
    (``dev07-2-4-ur2``); ``left_out`` is how many mutants the project could not build."""

    mutation: Score | None
    left_out: int = 0


class Run:
    """One story's pass: every mutation applied alone, tried by every citing test, and put back."""

    def __init__(self, sites: Iterable[Site], realiser: Realiser, trial: Trial,
                 can: Callable[[Site, Instruction], bool] | None = None, rules: tuple = RULES):
        self._mutations = Factory(rules).mutations(sites, can)
        self._realiser = realiser
        self._trial = trial

    def plan(self, tests: tuple) -> Plan:
        """From the sites alone: counting is never the generation of a mutant (``dev07-2-2-sr1``)."""
        return Plan(len(self._mutations), len(tests))

    def run(self, tests: tuple) -> Done:
        if not self.plan(tests).runnable:
            return Done(None)
        killed, survivors, left_out = 0, [], 0
        for mutation in self._mutations:
            verdict = self._try(mutation, tests)
            if verdict.outcome is Outcome.INVALID:
                left_out += 1
            elif verdict.outcome is Outcome.SURVIVED:
                site = mutation.site
                survivors.append(Survivor(mutation.operator, site.member, site.file, site.line, verdict.reached))
            else:
                killed += 1
        total = killed + len(survivors)
        return Done(Score(total, killed, tuple(survivors)) if total else None, left_out)

    def _try(self, mutation: Mutation, tests: tuple) -> Verdict:
        mutant = self._realiser.realise(mutation)
        try:
            mutant.apply()
            return self._trial.run(mutant, tests)
        finally:
            mutant.revert()
