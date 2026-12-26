"""How a run says where it has got to, which every adapter says the one way (`dev07-1-5`)."""

import pytest

from plumb.launch import _position


@pytest.mark.proves("dev07-1-5", depth="unit")
def test_a_finished_suite_reads_as_finished_and_not_as_a_countdown(tmp_path):
    """The Python adapter goes on to mutation in the same process, so the heartbeat keeps reading a
    suite that is done. `~0s left at 40 tests/s` beside a phase still running reads as a stall."""
    progress = tmp_path / "progress.txt"
    progress.write_text("120 120 1787961001203")

    said = _position(progress, elapsed=90.0, unit="tests")

    assert "120/120 tests (100%)" in said and "finished" in said
    assert "left" not in said


@pytest.mark.proves("dev07-1-5", depth="unit")
def test_a_total_that_could_not_be_found_still_says_how_many_are_done(tmp_path):
    """Discovery can fail where a run succeeds. A count without a denominator is less than an
    estimate and more than silence — and is never a fraction nobody measured."""
    progress = tmp_path / "progress.txt"
    progress.write_text("37 0 1787961001203")

    said = _position(progress, elapsed=12.0, unit="tests")

    assert "37 tests done" in said
    assert "%" not in said and "/" not in said


@pytest.mark.proves("dev07-1-5", depth="unit")
def test_nothing_done_and_no_total_says_nothing_yet(tmp_path):
    progress = tmp_path / "progress.txt"
    progress.write_text("0 0 1787961001203")
    assert _position(progress, elapsed=3.0, unit="tests") == ""
