"""A mutant several stories scope is run once, and each story is judged by its own tests alone (`dev07-2-3`).

Stories overlap in practice: a helper is driven by the tests of thirty of them. Run per story, that helper's mutants are
built and tried thirty times to learn the same thing about the same bytes. Run once over every test that could notice
them, the answer has to be taken apart again — and taking it apart is where a story's score can quietly come to depend
on a neighbour. So the invariant these tests hold is one sentence (`dev07-2-3-ur5`): **a story scores what it would
score were it the only story in the run**, whatever the others' tests pass, fail or hang on.

Technical, so here and not in the spec: the spec states the invariant and that a shared mutant is run once
(`dev07-2-3-sr11`), and that a hang is a kill only for the tests that did not finish (`dev07-2-3-sr12`). How a trial
reports per test, and how the engine reruns what a hang left unstarted, is the engine's business.
"""

from __future__ import annotations

import pytest

from mutation_doubles import (Log, Realiser, Trial, comparison, failing, hanging_at, killed, story, survived,
                              unbuildable)
from plumb.core.manifest import Mutation, Survivor
from plumb.core.mutate import Results, Session

pytestmark = pytest.mark.proves("dev07-2-3", depth="unit")


def session_of(sites, answer=killed, raises=None):
    log = Log()
    trial = Trial(log, answer, raises)
    return Session(sites, Realiser(log), trial), log, trial


A = story("A", ("a1", "a2"), "shared", "only_a")
B = story("B", ("b1",), "shared", "only_b")
SITES = [comparison(member="only_a", position=0, line=1), comparison(member="shared", position=1, line=2),
         comparison(member="only_b", position=2, line=3)]


# ---- run once ----------------------------------------------------------------------------------------------------------


def test_a_mutant_two_stories_scope_is_realised_applied_tried_and_reverted_once():
    session, log, trial = session_of([comparison(member="shared")])
    session.run([A, B])
    assert log.kinds() == ["realise", "apply", "run", "revert"] and len(trial.asked) == 1


def test_a_mutant_only_one_story_scopes_is_run_against_that_storys_tests_and_no_others():
    session, _, trial = session_of([comparison(member="only_a", position=0), comparison(member="only_b", position=1)])
    session.run([A, B])
    assert [tests for _, tests, _ in trial.asked] == [("a1", "a2"), ("b1",)]


def test_a_shared_mutant_is_handed_the_tests_of_every_story_that_scopes_it_once_each():
    one, other = story("X", ("t1", "t2"), "m"), story("Y", ("t2", "t3"), "m")
    session, _, trial = session_of([comparison(member="m")])
    session.run([one, other])
    assert [tests for _, tests, _ in trial.asked] == [("t1", "t2", "t3")]


def test_a_mutant_no_story_scopes_is_never_realised():
    session, log, _ = session_of([comparison(member="orphan")])
    done = session.run([A, B])
    assert log.events == [] and done["A"].mutation is None and done["B"].mutation is None


def test_a_story_with_no_tests_owns_no_mutant():
    session, log, _ = session_of([comparison(member="only_x")])
    assert session.run([story("X", (), "only_x")])["X"].mutation is None and log.events == []


# ---- each story reads back its own tests -------------------------------------------------------------------------------


def test_each_story_is_judged_by_its_own_citing_tests_alone():
    session, *_ = session_of([comparison(member="shared", line=9)], answer=failing("a1"))
    done = session.run([A, B])
    assert done["A"].mutation == Mutation(1, 1, ())
    assert done["B"].mutation == Mutation(1, 0, (Survivor("flip-comparison", "shared", "f", 9, None),))


def test_a_survivors_reach_is_read_from_its_own_tests():
    session, *_ = session_of([comparison(member="shared")], answer=lambda m, tests: Results(reached=frozenset({"a2"})))
    done = session.run([A, B])
    assert done["A"].mutation.survivors[0].reached is True
    assert done["B"].mutation.survivors[0].reached is False


def test_a_reach_nobody_measured_stays_not_reported_for_every_story():
    session, *_ = session_of([comparison(member="shared")], answer=survived)
    done = session.run([A, B])
    assert done["A"].mutation.survivors[0].reached is None and done["B"].mutation.survivors[0].reached is None


def test_a_shared_mutant_the_project_cannot_build_is_left_out_of_every_story_that_scopes_it():
    session, *_ = session_of([comparison(member="shared")], answer=unbuildable)
    done = session.run([A, B])
    assert (done["A"].mutation, done["A"].left_out, done["B"].mutation, done["B"].left_out) == (None, 1, None, 1)


# ---- the invariant -----------------------------------------------------------------------------------------------------

#: Worlds: what the tests of a project do against every mutant. Each is a trial answer, so the same world is put to a
#: story alone and to the same story beside others.
WORLDS = {
    "every test notices": killed,
    "no test notices": survived,
    "only a1 notices": failing("a1"),
    "only b1 notices": failing("b1"),
    "a neighbour's test notices": failing("c1"),
    "a1 hangs": hanging_at("a1"),
    "a2 hangs": hanging_at("a2"),
    "b1 hangs": hanging_at("b1"),
    "c1 hangs": hanging_at("c1"),
    "nothing builds": unbuildable,
}
C = story("C", ("c1", "c2"), "shared", "only_c")
ALL_SITES = SITES + [comparison(member="only_c", position=3, line=4)]


@pytest.mark.parametrize("world", sorted(WORLDS))
@pytest.mark.parametrize("who", [A, B, C], ids=lambda s: s.id)
def test_a_story_scores_the_same_beside_others_as_it_would_alone(world, who):
    """`dev07-2-3-ur5`, whatever the others' tests pass, fail or hang on."""
    alone, *_ = session_of(ALL_SITES, WORLDS[world])
    together, *_ = session_of(ALL_SITES, WORLDS[world])
    assert together.run([A, B, C])[who.id] == alone.run([who])[who.id]


# ---- a hang is a kill only for the tests that did not finish --------------------------------------------------------------


def test_a_hang_in_one_storys_test_is_never_a_kill_handed_to_another_story():
    """`dev07-2-3-sr12`: B's test passes however A's hangs, so B survives."""
    session, _, trial = session_of([comparison(member="shared")], answer=hanging_at("a1"))
    done = session.run([A, B])
    assert done["A"].mutation == Mutation(1, 1, ())
    assert done["B"].mutation.killed == 0 and len(done["B"].mutation.survivors) == 1


def test_a_test_that_had_not_started_is_run_again_without_the_one_that_hung():
    session, _, trial = session_of([comparison(member="shared")], answer=hanging_at("a1"))
    session.run([A, B])
    assert [tests for _, tests, _ in trial.asked] == [("a1", "a2", "b1"), ("b1",)]


def test_a_test_run_again_that_hangs_too_is_killed_by_its_own_hang():
    def hangs_on_whatever_comes_first(mutation, tests):
        return Results(unfinished=frozenset(tests[:1]), unstarted=frozenset(tests[1:]))

    session, _, trial = session_of([comparison(member="shared")], answer=hangs_on_whatever_comes_first)
    done = session.run([A, B])
    assert done["A"].mutation == Mutation(1, 1, ()) and done["B"].mutation == Mutation(1, 1, ())
    assert len(trial.asked) == 2


def test_a_run_that_makes_no_progress_still_ends():
    """An adapter that reports everything unstarted, however often it is asked, must not hold the pass forever."""
    session, _, trial = session_of([comparison(member="shared")],
                                   answer=lambda m, tests: Results(unstarted=frozenset(tests)))
    done = session.run([A, B])
    assert len(trial.asked) <= 2
    assert done["A"].mutation == Mutation(1, 1, ()) and done["B"].mutation == Mutation(1, 1, ()), \
        "tests that never began and cannot be made to are called killed, as tests that never finish are"


def test_the_trial_a_hang_cut_short_is_asked_again_only_for_stories_that_are_not_yet_killed():
    session, _, trial = session_of([comparison(member="shared")], answer=hanging_at("a1"))
    session.run([A, B])
    assert [groups for _, _, groups in trial.asked] == [(("a1", "a2"), ("b1",)), (("b1",),)]


# ---- a trial may stop once every story has its kill ---------------------------------------------------------------------


def test_the_trial_is_told_which_groups_of_tests_each_need_one_kill():
    session, _, trial = session_of([comparison(member="shared")])
    session.run([A, B])
    assert trial.asked[0][2] == (("a1", "a2"), ("b1",))


def test_tests_left_unstarted_after_every_story_has_its_kill_are_not_run():
    stops_early = lambda mutation, tests: Results(noticed=frozenset({"a1", "b1"}), unstarted=frozenset({"a2"}))
    session, _, trial = session_of([comparison(member="shared")], answer=stops_early)
    done = session.run([A, B])
    assert len(trial.asked) == 1 and done["A"].mutation.killed == 1 and done["B"].mutation.killed == 1


def test_tests_left_unstarted_for_a_story_with_no_kill_yet_are_run():
    stops_after_a = lambda mutation, tests: (Results(noticed=frozenset({"a1"}), unstarted=frozenset({"a2", "b1"}))
                                             if "a1" in tests else Results())
    session, _, trial = session_of([comparison(member="shared")], answer=stops_after_a)
    done = session.run([A, B])
    assert [tests for _, tests, _ in trial.asked] == [("a1", "a2", "b1"), ("b1",)]
    assert done["A"].mutation.killed == 1 and done["B"].mutation.killed == 0


# ---- the price ---------------------------------------------------------------------------------------------------------


@pytest.mark.proves("dev07-2-2", depth="unit")
def test_a_shared_mutant_is_counted_once_so_a_runs_price_is_not_the_sum_of_its_stories():
    """`dev07-2-2-sr3`: a floor that exceeds the work talks a person out of a run they could afford."""
    session, log, _ = session_of([comparison(member="shared", position=0), comparison(member="shared", position=1),
                                  comparison(member="only_a", position=2), comparison(member="only_b", position=3)])
    assert (session.plan(A).mutants, session.plan(B).mutants) == (3, 3), "each story's own price is what it costs alone"
    assert session.distinct([A, B]) == 4 < session.plan(A).mutants + session.plan(B).mutants
    assert log.events == [], "counted from the sites, never by generating a mutant"


@pytest.mark.proves("dev07-2-2", depth="unit")
def test_a_story_with_no_tests_adds_nothing_to_the_price():
    session, *_ = session_of([comparison(member="only_x")])
    assert session.distinct([story("X", (), "only_x")]) == 0


# ---- being told as each story completes ----------------------------------------------------------------------------------------


def test_each_story_is_told_when_its_last_mutant_is_decided_and_those_with_nothing_to_run_are_not():
    session, *_ = session_of(SITES, answer=survived)
    told = []
    session.run([A, B, story("Z", ("z1",), "elsewhere")], finished=lambda sid, done: told.append((sid, done.mutation.total)))
    assert told == [("A", 2), ("B", 2)], "A is done after the shared mutant, B after its own"
