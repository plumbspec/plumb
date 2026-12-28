"""One set of mutation rules, applied by one engine, realised by whichever adapter holds the code (`dev07-2-3`).

The operators — what a comparison, a branch and a return become — were written twice, once over Python's tree and once
over Java's, and the two had drifted: a returned number became `None` in one and itself plus one in the other. They are
rules here, held once in the core, and the core knows no language. An adapter reports the **sites** its code has, in a
small neutral vocabulary, and realises the **instruction** a rule asks of one site; it decides nothing about what to
mutate. The same program in two languages is then mutated in the same places in the same ways by construction, and what
is left to differ is only how each renders an instruction, which `tests/test_mutation_equivalence.py` holds to a shared
fixture.

**Technical, so in tests and not in the spec.** The spec says what a mutation must be (`dev07-2-1` to `dev07-2-4`); where
the rules are kept is not something a reader of the spec is told.

Every test here uses stand-ins for the adapter's two parts — the realiser that writes a mutant and the trial that
runs the citing tests against it — so the rules and the run are tried with no language, no file and no test run.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

import pytest

from plumb.core import mutate
from plumb.core.manifest import Mutation, Survivor
from plumb.core.mutate import (Factory, Kind, Outcome, Relation, Returned, Run, Site, Verdict,
                               FLIP_COMPARISON, NEGATE_BRANCH, SWAP_RETURN)

SRC = Path(mutate.__file__).parent

#: The rules and the run are what `dev07-2-3` asks of every mutant; the plan, the score and the scope are the other three.
pytestmark = pytest.mark.proves("dev07-2-3", depth="unit")


# ---- the stand-ins ---------------------------------------------------------------------------------


def comparison(relation=Relation.LT, *, line=1, position=0, member="m"):
    return Site(Kind.COMPARISON, member=member, file="f", line=line, position=position, relation=relation)


def branch(*, binds=False, line=1, position=0, member="m"):
    return Site(Kind.BRANCH, member=member, file="f", line=line, position=position, binds=binds)


def returning(returned, *, line=1, position=0, member="m"):
    return Site(Kind.RETURN, member=member, file="f", line=line, position=position, returned=returned)


class Log:
    """Everything the engine asked of the adapter, in order."""

    def __init__(self):
        self.events = []

    def kinds(self):
        return [e[0] for e in self.events]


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
    """A trial that answers by operator, or by what a test says; records what it was asked."""

    def __init__(self, log, answers=None, default=Outcome.KILLED, raises=None):
        self.log, self.answers, self.default, self.raises = log, answers or {}, default, raises
        self.asked = []

    def run(self, mutant, tests):
        self.log.events.append(("run", mutant.mutation.id))
        self.asked.append((mutant.mutation.id, tests))
        if self.raises:
            raise self.raises
        answer = self.answers.get(mutant.mutation.operator, self.default)
        return answer if isinstance(answer, Verdict) else Verdict(answer)


def run_of(sites, *, tests=("t1",), answers=None, default=Outcome.KILLED, raises=None, can=None):
    log = Log()
    trial = Trial(log, answers, default, raises)
    run = Run(sites, Realiser(log), trial, can=can) if can else Run(sites, Realiser(log), trial)
    return run, log, trial, tests


# ---- a relation owns its negation ---------------------------------------------------------------------------


@pytest.mark.parametrize("relation, negation", [
    (Relation.EQ, Relation.NE), (Relation.NE, Relation.EQ),
    (Relation.LT, Relation.GE), (Relation.GE, Relation.LT),
    (Relation.GT, Relation.LE), (Relation.LE, Relation.GT),
    (Relation.IN, Relation.NOT_IN), (Relation.NOT_IN, Relation.IN),
    (Relation.IS, Relation.IS_NOT), (Relation.IS_NOT, Relation.IS),
])
def test_a_relation_is_flipped_to_its_negation(relation, negation):
    assert relation.negation is negation


@pytest.mark.parametrize("relation", list(Relation))
def test_negating_twice_comes_back_and_nothing_is_its_own_negation(relation):
    assert relation.negation.negation is relation and relation.negation is not relation


@pytest.mark.parametrize("relation, neighbour", [(Relation.LT, Relation.LE), (Relation.LT, Relation.GT), (Relation.GE, Relation.GT),
                                                 (Relation.GT, Relation.GE), (Relation.LE, Relation.LT)])
def test_a_neighbour_is_never_the_negation(relation, neighbour):
    """`<` becomes `>=` and not `>`: a neighbour behaves identically on the boundary a test is most likely to use (`dev07-2-4`)."""
    assert relation.negation is not neighbour


# ---- the rules say what each kind of site becomes -------------------------------------------------------------------


def test_a_comparison_becomes_the_negation_of_its_relation():
    (one,) = Factory().mutations([comparison(Relation.LT)])
    assert (one.operator, one.instruction) == (FLIP_COMPARISON, mutate.ReplaceRelation(Relation.GE))


def test_a_branch_loses_its_condition():
    (one,) = Factory().mutations([branch()])
    assert (one.operator, one.instruction) == (NEGATE_BRANCH, mutate.NegateCondition())


def test_a_branch_that_binds_is_made_never_to_match_and_not_negated():
    """Negating the guard takes the binding out of scope and the mutant cannot be built (`dev07-2-3-sr09`)."""
    (one,) = Factory().mutations([branch(binds=True)])
    assert one.instruction == mutate.NeverMatch()


@pytest.mark.parametrize("returned, instruction", [
    (Returned.BOOLEAN, mutate.NegateValue()),
    (Returned.NUMERIC, mutate.NextValue()),
    (Returned.OTHER, mutate.NoValue()),
    (Returned.NOTHING, mutate.SomeValue()),
])
def test_a_return_becomes_a_different_value_of_the_kind_it_returns(returned, instruction):
    """A different value, never the same one (`dev07-2-3-sr02`). Python had `5` become `None` and Java `5` become `6`; this is the one rule."""
    (one,) = Factory().mutations([returning(returned)])
    assert (one.operator, one.instruction) == (SWAP_RETURN, instruction)


def test_every_kind_of_site_has_exactly_one_rule():
    sites = [comparison(), branch(), returning(Returned.OTHER)]
    assert [m.operator for m in Factory().mutations(sites)] == [FLIP_COMPARISON, NEGATE_BRANCH, SWAP_RETURN]


def test_the_operator_set_is_three_and_named_as_the_manifest_names_them():
    assert mutate.OPERATORS == ("flip-comparison", "negate-branch", "swap-return")


# ---- the factory: one mutation per site, in a stable order ----------------------------------------------------------------


def test_one_site_is_one_mutation_and_no_mutation_changes_two():
    sites = [comparison(position=0), comparison(position=1), branch(position=2)]
    made = Factory().mutations(sites)
    assert len(made) == 3 and [m.site for m in made] == sites


def test_the_order_is_the_order_the_sites_were_reported_in():
    sites = [returning(Returned.OTHER, line=9), comparison(line=2), branch(line=5)]
    assert [m.site.line for m in Factory().mutations(sites)] == [9, 2, 5]


def test_two_mutations_on_one_line_are_told_apart():
    made = Factory().mutations([comparison(line=4, position=0), comparison(line=4, position=1)])
    assert len({m.id for m in made}) == 2


def test_the_same_sites_make_the_same_mutations_every_time():
    sites = [comparison(position=0), branch(position=1), returning(Returned.NUMERIC, position=2)]
    assert Factory().mutations(sites) == Factory().mutations(sites)


def test_an_adapter_that_cannot_realise_an_instruction_is_asked_first_and_no_mutation_is_made_for_it():
    """What a language cannot express is a fact about the language, said before the plan and not found by a build that fails."""
    sites = [returning(Returned.NOTHING), returning(Returned.NUMERIC, position=1)]
    made = Factory().mutations(sites, can=lambda site, instruction: instruction != mutate.SomeValue())
    assert [m.instruction for m in made] == [mutate.NextValue()]


def test_a_comparison_the_adapter_could_not_classify_is_no_mutation():
    """A site with no relation has nothing to negate; it is left out and does not break the pass."""
    unclassified = Site(Kind.COMPARISON, member="m", file="f", line=1, position=0)
    assert Factory().mutations([unclassified]) == ()


def test_no_sites_make_no_mutations():
    assert Factory().mutations([]) == ()


# ---- the plan costs the pass before any of it runs --------------------------------------------------------------------------


@pytest.mark.proves("dev07-2-2", depth="unit")
def test_the_plan_counts_the_mutants_from_the_sites_alone():
    run, log, _, tests = run_of([comparison(), branch(position=1), returning(Returned.OTHER, position=2)])
    plan = run.plan(tests)
    assert (plan.mutants, plan.tests) == (3, 1) and plan.runnable
    assert log.events == [], "counting is one parse, never the generation of a mutant (`dev07-2-2-sr1`)"


@pytest.mark.proves("dev07-2-1", depth="unit")
@pytest.mark.parametrize("sites, tests", [([], ("t",)), ([comparison()], ())])
def test_a_plan_without_tests_or_without_mutants_is_not_runnable(sites, tests):
    run, *_ = run_of(sites)
    assert not run.plan(tests).runnable


# ---- the run: every mutant is applied alone, tried by the citing tests, and put back ---------------------------------------


def test_each_mutant_is_realised_applied_tried_and_reverted_before_the_next_begins():
    run, log, trial, tests = run_of([comparison(position=0), branch(position=1)])
    run.run(tests)
    assert log.kinds() == ["realise", "apply", "run", "revert", "realise", "apply", "run", "revert"]


def test_every_citing_test_is_handed_to_each_trial():
    run, _, trial, _ = run_of([comparison(), branch(position=1)])
    run.run(("a", "b", "c"))
    assert [t for _, t in trial.asked] == [("a", "b", "c"), ("a", "b", "c")]


@pytest.mark.proves("dev07-2-4", depth="unit")
def test_a_mutant_no_test_noticed_is_a_survivor_and_is_named_where_it_was():
    run, *_ , tests = run_of([comparison(line=7, member="Cart#total")], default=Outcome.SURVIVED)
    done = run.run(tests)
    assert done.mutation == Mutation(1, 0, (Survivor("flip-comparison", "Cart#total", "f", 7, None),))


def test_a_mutant_a_test_noticed_is_killed_and_named_nowhere():
    run, *_ , tests = run_of([comparison()], default=Outcome.KILLED)
    assert run.run(tests).mutation == Mutation(1, 1, ())


def test_a_run_that_does_not_finish_inside_its_bound_counts_as_killed():
    """Tests that never complete against broken code are the opposite of passing over it unmoved (`dev07-2-3-ur2`)."""
    run, *_ , tests = run_of([comparison()], default=Outcome.TIMEOUT)
    assert run.run(tests).mutation == Mutation(1, 1, ())


def test_a_mutant_the_project_cannot_build_is_neither_killed_nor_survived_and_is_in_no_total():
    """No test ran, so none could notice it (`dev07-2-3-sr06`)."""
    run, *_ , tests = run_of([comparison(position=0), branch(position=1), returning(Returned.OTHER, position=2)],
                             answers={NEGATE_BRANCH: Outcome.INVALID, SWAP_RETURN: Outcome.SURVIVED})
    done = run.run(tests)
    assert done.mutation.total == 2 and done.mutation.killed == 1 and len(done.mutation.survivors) == 1
    assert done.left_out == 1, "and the run says how many it left out"


@pytest.mark.proves("dev07-2-4", depth="unit")
def test_a_story_whose_every_mutant_cannot_be_built_reports_nothing_and_never_a_zero():
    """`dev07-2-4-ur8`."""
    run, *_ , tests = run_of([comparison(), branch(position=1)], default=Outcome.INVALID)
    done = run.run(tests)
    assert done.mutation is None and done.left_out == 2


@pytest.mark.proves("dev07-2-4", depth="unit")
def test_a_story_with_nothing_wired_reports_nothing_at_all_and_runs_nothing():
    """A score out of zero reads like an answer (`dev07-2-1-ur5`)."""
    run, log, *_ , tests = run_of([])
    done = run.run(tests)
    assert done.mutation is None and done.left_out == 0 and log.events == []


def test_a_story_with_no_passing_citing_tests_runs_nothing():
    run, log, *_ = run_of([comparison()])
    assert run.run(()).mutation is None and log.events == []


# ---- reach: a survivor nobody reached is said apart from one nobody noticed ---------------------------------------------------


@pytest.mark.proves("dev07-2-4", depth="unit")
def test_what_the_trial_saw_of_a_survivors_reach_is_carried_onto_it():
    run, *_ , tests = run_of([comparison(position=0), comparison(position=1, line=2)],
                             default=Verdict(Outcome.SURVIVED, reached=False))
    survivors = run.run(tests).mutation.survivors
    assert [s.reached for s in survivors] == [False, False]


@pytest.mark.proves("dev07-2-4", depth="unit")
def test_a_reach_nobody_measured_is_not_reported_and_the_unreached_count_says_so():
    """A zero there would claim every survivor was reached (`dev07-2-4-ur7`)."""
    run, *_ , tests = run_of([comparison()], default=Verdict(Outcome.SURVIVED))
    done = run.run(tests).mutation
    assert done.survivors[0].reached is None and done.unreached is None


@pytest.mark.proves("dev07-2-4", depth="unit")
def test_survivors_that_were_all_measured_give_the_count_of_those_no_test_reached():
    answers = iter([Verdict(Outcome.SURVIVED, reached=True), Verdict(Outcome.SURVIVED, reached=False)])
    log = Log()

    class Alternating(Trial):
        def run(self, mutant, tests):
            super().run(mutant, tests)
            return next(answers)

    run = Run([comparison(position=0), comparison(position=1)], Realiser(log), Alternating(log))
    assert run.run(("t",)).mutation.unreached == 1


# ---- the working tree is always put back --------------------------------------------------------------------------------------


@pytest.mark.parametrize("failure", [RuntimeError("the runner died"), KeyboardInterrupt()])
def test_a_mutant_is_reverted_however_its_trial_ended_and_nothing_after_it_runs(failure):
    """An interrupt stops the process that is mutating and puts the original back (`dev07-2-3-ur4`)."""
    run, log, *_ , tests = run_of([comparison(position=0), branch(position=1)], raises=failure)
    with pytest.raises(type(failure)):
        run.run(tests)
    assert log.kinds() == ["realise", "apply", "run", "revert"]


def test_a_mutant_that_could_not_be_applied_is_not_reverted_as_if_it_had_been():
    log = Log()

    class Broken(Mutant):
        def apply(self):
            self.log.events.append(("apply", self.mutation.id))
            raise OSError("the file is read-only")

        def revert(self):
            self.log.events.append(("revert", self.mutation.id))

    class BrokenRealiser(Realiser):
        def realise(self, mutation):
            return Broken(self.log, mutation)

    with pytest.raises(OSError):
        Run([comparison()], BrokenRealiser(log), Trial(log)).run(("t",))
    assert log.kinds() == ["apply", "revert"], "a half-applied write is put back too"


def test_a_mutant_is_never_applied_while_another_is_applied():
    run, log, *_ , tests = run_of([comparison(position=i) for i in range(5)], default=Outcome.SURVIVED)
    run.run(tests)
    depth = 0
    for kind in log.kinds():
        depth += {"apply": 1, "revert": -1}.get(kind, 0)
        assert depth in (0, 1)


# ---- where the rules are and are not ------------------------------------------------------------------------------------------


def test_the_engine_knows_no_language_and_imports_nothing_but_the_core():
    tree = ast.parse((SRC / "mutate.py").read_text(encoding="utf-8"))
    imported = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)] + \
               [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert not [m for m in imported if m.startswith("plumb") and not m.startswith("plumb.core")], imported
    assert not [m for m in imported if m.split(".")[0] in {"ast", "libcst", "tokenize", "subprocess"}], imported


@pytest.mark.parametrize("word", ["ast.", "com.sun", "Roslyn", "pytest", "javac", "dotnet"])
def test_no_language_or_toolchain_is_named_in_the_rules(word):
    source = (SRC / "mutate.py").read_text(encoding="utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith(("#", '"""')))
    assert word not in code
