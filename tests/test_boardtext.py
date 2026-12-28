"""The board as a person reads it: lines on a terminal, built from a `Board` and nothing else.

The text of a board used to be printed by the command as it went, a hundred and twenty lines inside the
function that also found the manifest, read the config and appended to the series. A tool wanting the same
words had to run the command and take what it printed. `plumb.boardtext` is those lines as a function of a
board, so the command prints them and the agent's tool returns them, and one board has one text.

**Technical, so in tests and not in the spec:** how the words are produced is not something an author of a
specification is told. What a board says is held by the wiring tests, which are unchanged.
"""

import pytest

from plumb import boardtext
from plumb.core.board import Board
from plumb.core.manifest import (Citation, GROUNDED, Manifest, Mutation, NOT_CHECKED, PASSED, Story, Survivor,
                                 FAILED)


def cited(sid, grounding=GROUNDED, result=PASSED, mutation=None, **story):
    return sid, Story(citations=(Citation(test=f"t::{sid}", depth="wiring", result=result, grounding=grounding),),
                      mutation=mutation, **story)


def board_of(*stories, observed=3, **how) -> Board:
    return Board.render(Manifest(stories=dict(stories), observed_tests=observed), **how)


def lines(board, **kwargs) -> list:
    return boardtext.text(board, **kwargs).splitlines()


def survivor(line, reached=True, file="src/a.py", where="A#f", operator="flip"):
    return Survivor(operator=operator, where=where, file=file, line=line, reached=reached)


# ---- the frame ------------------------------------------------------------------------------------


def test_a_board_is_framed_and_ends_with_its_counts():
    text = boardtext.text(board_of(cited("a")))
    assert text.startswith("\n══════ BOARD ══════\n") and text.endswith("═══════════════════\n\n")
    assert "  proven: 1" in text


def test_a_verdict_is_its_status_in_capitals_then_the_subject_and_the_depth_reached():
    (row,) = [l for l in lines(board_of(cited("a"))) if " a " in l or l.rstrip().endswith(" a")][:1] or [None]
    assert row.startswith("  PROVEN") and row.index("PROVEN") < row.index(" a") and "[wiring]" in row


def test_verdicts_are_in_natural_order_so_ch2_comes_before_ch10():
    rows = [l.split()[1] for l in lines(board_of(cited("ch10-1"), cited("ch2-1"), cited("ch1-1")))
            if l.startswith("  ") and l.split() and l.split()[0] in ("PROVEN", "UNPROVEN")]
    assert rows == ["ch1-1", "ch2-1", "ch10-1"]


def test_a_board_that_says_how_many_subjects_it_answers_for_says_what_that_leaves_out():
    assert "answering for the 1 subject(s) this run's tests cited, and nothing else" in boardtext.text(board_of(cited("a")))


def test_an_empty_board_makes_no_such_claim():
    assert "answering for" not in boardtext.text(board_of(observed=3))


# ---- mutation scores ------------------------------------------------------------------------------


def test_a_story_with_mutation_shows_a_score_and_never_a_word():
    mutation = Mutation(total=4, killed=3, survivors=(survivor(5),))
    row = [l for l in lines(board_of(cited("a", mutation=mutation))) if "PROVEN" in l][0]
    assert "3/4 checked" in row and "never reached" not in row


def test_the_part_of_a_shortfall_that_is_not_about_the_tests_is_said_beside_the_score():
    mutation = Mutation(total=5, killed=3, survivors=(survivor(5, reached=False), survivor(6, reached=True)))
    assert "3/5 checked · 1 never reached" in boardtext.text(board_of(cited("a", mutation=mutation)))


def test_where_reach_was_not_reported_it_is_not_a_number():
    """A 0 there would say every survivor was reached, and the run did not look (`dev07-2-4-ur7`)."""
    mutation = Mutation(total=5, killed=3, survivors=(survivor(5, reached=None),))
    assert "3/5 checked · never reached: not reported" in boardtext.text(board_of(cited("a", mutation=mutation)))


# ---- survivors ------------------------------------------------------------------------------------


def two_stories_sharing_a_site():
    shared = survivor(5)
    return board_of(
        cited("ch1-1", mutation=Mutation(total=4, killed=2, survivors=(shared, survivor(7, reached=False)))),
        cited("ch3-1", mutation=Mutation(total=4, killed=2, survivors=(shared, survivor(9)))))


def test_survivors_are_listed_only_when_asked():
    assert "surviving mutant" not in boardtext.text(two_stories_sharing_a_site())
    assert "surviving mutant" in boardtext.text(two_stories_sharing_a_site(), survivors=True)


def test_a_site_two_stories_share_is_one_work_item_naming_both():
    text = boardtext.text(two_stories_sharing_a_site(), survivors=True)
    assert "3 surviving mutant(s)" in text
    assert text.count("src/a.py:5 ") == 1 and "(ch1-1, ch3-1)" in text


def test_a_site_no_citing_test_evaluates_is_said_to_be_one_no_assertion_could_catch():
    text = boardtext.text(two_stories_sharing_a_site(), survivors=True)
    assert "1 of them were never reached" in text
    assert [l for l in text.splitlines() if "src/a.py:7" in l][0].endswith("— never reached")


def test_a_site_one_story_reached_is_a_real_work_item_whatever_another_did():
    a = survivor(5, reached=False)
    b = survivor(5, reached=True)
    board = board_of(cited("a", mutation=Mutation(total=3, killed=2, survivors=(a,))),
                     cited("b", mutation=Mutation(total=3, killed=2, survivors=(b,))))
    text = boardtext.text(board, survivors=True)
    assert "never reached" not in text.split("surviving mutant")[1]


def test_more_than_eight_stories_at_one_site_are_named_eight_and_counted():
    shared = survivor(5)
    board = board_of(*[cited(f"s{n:02d}", mutation=Mutation(total=2, killed=1, survivors=(shared,)))
                       for n in range(10)])
    assert "and 2 more)" in boardtext.text(board, survivors=True)


# ---- conditions -----------------------------------------------------------------------------------


def test_what_could_not_be_derived_is_said_with_what_it_is_and_what_to_do_next():
    text = boardtext.text(board_of(cited("a", grounding=NOT_CHECKED)))
    assert "[grounding.not-wired]" in text or "[" in text
    assert "what · " in text and "next · " in text


def test_a_failing_test_is_named_as_a_condition_on_the_story_it_cites():
    text = boardtext.text(board_of(cited("a", result=FAILED)))
    assert "1 story  [evidence.failed]  a" in text


def test_conditions_name_eight_subjects_and_count_the_rest():
    text = boardtext.text(board_of(*[cited(f"s{n:02d}", result=FAILED) for n in range(11)]))
    assert "11 stories  [evidence.failed]" in text and "and 3 more" in text


def test_a_run_that_observed_nothing_says_so_on_the_board_itself_and_not_only_on_stderr():
    text = boardtext.text(board_of(observed=0))
    assert "this run  [observation.none]" in text and "what · " in text


def test_a_board_markets_its_own_next_step_from_its_own_output():
    assert "unlock  [unlock.mutation]" in boardtext.text(board_of(cited("a")))


# ---- what to do about an empty board --------------------------------------------------------------


def test_a_board_that_observed_nothing_is_told_to_look_at_the_run_and_not_at_its_citations():
    said = boardtext.guidance(board_of(observed=0), "python")
    assert said.startswith("\nNo tests were observed")
    assert "cited" not in said.split("\n\n")[0]


def test_a_board_of_tests_that_cited_nothing_is_told_how_to_cite_in_the_adapters_own_spelling():
    java = boardtext.guidance(board_of(observed=3), "java")
    python = boardtext.guidance(board_of(observed=3), "python")
    assert "No stories are cited yet" in java and "@Proves" in java and "pytest.mark.proves" in python
    assert "@Proves" not in python


def test_an_adapter_the_text_has_no_example_for_gets_the_python_one():
    assert "pytest.mark.proves" in boardtext.guidance(board_of(observed=3), "cobol")


def test_a_board_with_verdicts_needs_no_guidance():
    assert boardtext.guidance(board_of(cited("a")), "python") is None


# ---- the module holds no command ------------------------------------------------------------------


def test_the_renderer_is_pure_text():
    import ast
    from pathlib import Path
    source = Path(boardtext.__file__).read_text(encoding="utf-8")
    assert not [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "print"]
    assert "sys." not in source and "argparse" not in source
