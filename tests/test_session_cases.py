"""The two session commands as values: what a start finds, what a close refuses or records, and the words for each.

`cmd_session` was 170 lines of one function that read a config and a cursor, asked whether the ground was clean,
took a reading, differenced it against the opening one, appended to a history, wrote a cursor, and printed all of
it as it went, so the only way to try a refusal was to run a board in a git repository. `plumb.sessions` is what the
commands do, and returns values; `plumb.sessiontext` is what they say, and takes values. The reading and the
ground check are handed in, so neither a suite run nor `git` is needed to try the gate. The end-to-end passes in
`test_sessions.py` still drive the whole of it, unchanged.

**Technical, so in tests and not in the spec:** a developer is told that a close is refused until the work is
committed and a cursor is set, and that nothing is spent or written when it is (`dev10-1`). How that is divided
between a use case and its wording is not something they are told.
"""

import ast
from pathlib import Path

import pytest

from plumb import session, sessions, sessiontext
from plumb.config import Config, InvalidConfig
from plumb.core.gate import PROVEN, UNPROVEN
from plumb.launch import LaunchFailed

SRC = Path(sessions.__file__).parent
FIELDS = {"NEXT_TASK": "do it", "REF": "ch2-2", "CONTEXT": "why"}


def _reading(proven=("a",), unproven=("b",), when="2026-01-01T00:00:00+00:00", seq=-1):
    statuses = {**{sid: PROVEN for sid in proven}, **{sid: UNPROVEN for sid in unproven}}
    return session.Reading(statuses, when, "0.0.0", seq)


class Taken:
    """A reading handed in, remembering whether it was asked for."""

    def __init__(self, reading=None, fails=None):
        self.reading, self.fails, self.asked = reading or _reading(), fails, 0

    def __call__(self, config, project):
        self.asked += 1
        if self.fails:
            raise self.fails
        from plumb.core.manifest import Manifest

        return self.reading, Manifest()


class Ground:
    """A ground check handed in, remembering what it was told to ignore."""

    def __init__(self, unclean=()):
        self.unclean, self.calls = list(unclean), []

    def __call__(self, project, repos, ignoring=()):
        self.calls.append((tuple(repos), tuple(ignoring)))
        return list(self.unclean)


def _project(tmp_path, cursor=None, toml=""):
    (tmp_path / "plumb.toml").write_text('production = ["src/x"]\n' + toml)
    if cursor is not None:
        target = tmp_path / ".plumb" / "next-session.txt"
        target.parent.mkdir(parents=True, exist_ok=True)
        session.write_cursor(target, cursor)
    return sessions.look(tmp_path)


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    """The opening reading lives in the state directory; every test gets its own."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


# ---- look: what a session stands in --------------------------------------------------------------


def test_a_project_with_no_cursor_has_none_and_says_where_one_would_be(tmp_path):
    place = _project(tmp_path)
    assert place.cursor is None
    assert place.cursor_path == tmp_path / ".plumb/next-session.txt"
    assert place.reading_path == session.reading_path(tmp_path)


def test_a_cursor_that_is_there_is_read(tmp_path):
    assert _project(tmp_path, FIELDS).cursor.fields == FIELDS


def test_a_config_that_cannot_be_read_is_a_refusal_to_start_in_its_own_words(tmp_path):
    (tmp_path / "plumb.toml").write_text("this is = not [valid\n")
    with pytest.raises(sessions.CannotSession) as caught:
        sessions.look(tmp_path)
    assert "plumb.toml" in str(caught.value)


# ---- start ---------------------------------------------------------------------------------------


def test_a_start_reports_the_ground_the_reading_and_keeps_the_reading_for_the_close(tmp_path):
    place, taken = _project(tmp_path), Taken(_reading(proven=("a", "c"), unproven=("b",)))
    opened = sessions.start(place, read=taken, ground=Ground(["."]))
    assert opened.unclean == (".",) and opened.reading is taken.reading
    assert place.reading_path.read_text() == taken.reading.to_json(), "the close differences against this"


def test_a_start_that_cannot_take_a_reading_says_so_and_writes_nothing(tmp_path):
    place = _project(tmp_path)
    for failure in (LaunchFailed("no jvm"), InvalidConfig("bad key")):
        with pytest.raises(sessions.CannotSession, match="^plumb: cannot take a reading — ") as caught:
            sessions.start(place, read=Taken(fails=failure), ground=Ground())
        assert str(failure) in str(caught.value)
    assert not place.reading_path.exists()


def test_a_start_asks_about_every_tree_the_project_declares(tmp_path):
    ground = Ground()
    sessions.start(_project(tmp_path, toml='repos = [".", "../sibling"]\n'), read=Taken(), ground=ground)
    assert ground.calls == [((".", "../sibling"), ())]


def test_the_stories_a_cursor_points_at_are_the_targets_with_what_each_is(tmp_path):
    place = _project(tmp_path, {**FIELDS, "REF": "ch2-2 and ch1-1"})
    reading = _reading(proven=("ch2-2",), unproven=("ch1-1", "other"))      # not in the order the targets are said in
    opened = sessions.start(place, read=Taken(reading), ground=Ground())
    assert [(t.sid, t.status, t.proven) for t in opened.targets] == [("ch1-1", UNPROVEN, False), ("ch2-2", PROVEN, True)]


def test_a_ref_that_begins_with_a_story_id_names_it(tmp_path):
    opened = sessions.start(_project(tmp_path, {**FIELDS, "REF": "ch2-2-sr4"}),
                            read=Taken(_reading(proven=(), unproven=("ch2-2",))), ground=Ground())
    assert [t.sid for t in opened.targets] == ["ch2-2"]


def test_no_cursor_or_no_ref_names_no_target(tmp_path):
    assert sessions.start(_project(tmp_path), read=Taken(), ground=Ground()).targets == ()
    assert sessions.start(_project(tmp_path, {"NEXT_TASK": "n", "REF": "", "CONTEXT": "c"}),
                          read=Taken(), ground=Ground()).targets == ()


def _history(tmp_path, runs):
    """A history holding one subject that changed on each of `runs` runs."""
    from plumb.core import series
    from plumb.core.manifest import Citation, Manifest, Story

    store = tmp_path / "history.jsonl"
    for n in range(runs):
        result = "passed" if n % 2 == 0 else "failed"
        series.append(store, Manifest(stories={"S-1": Story(citations=(
            Citation(test="t::a", depth="unit", result=result, grounding="inert", when=f"2026-08-0{n + 1}T09:00:00Z"),))}))
    return store


def test_a_project_that_keeps_no_history_reports_none(tmp_path):
    assert sessions.start(_project(tmp_path), read=Taken(), ground=Ground()).history is None


def test_a_project_that_keeps_a_history_reports_how_far_it_goes_and_what_moved_most(tmp_path):
    _history(tmp_path, 3)
    opened = sessions.start(_project(tmp_path, toml='series = "history.jsonl"\n'), read=Taken(), ground=Ground())
    assert opened.history.series == "history.jsonl" and opened.history.transitions == 3
    assert [(r.subject, r.changes) for r in opened.history.moved] == [("S-1", 3)]


def test_a_history_that_does_not_exist_yet_is_empty_and_not_an_error(tmp_path):
    opened = sessions.start(_project(tmp_path, toml='series = "history.jsonl"\n'), read=Taken(), ground=Ground())
    assert opened.history.transitions == 0 and opened.history.moved == ()


# ---- wrap-up: the gate, held before anything is spent or written --------------------------------


def _close(place, *, read=None, ground=None, **given):
    return sessions.wrap_up(place, next_task=given.get("next_task"), ref=given.get("ref"),
                            context=given.get("context"), read=read or Taken(), ground=ground or Ground())


def test_a_close_with_no_cursor_and_nothing_given_is_refused_and_says_how_to_set_one(tmp_path):
    taken = Taken()
    refused = _close(_project(tmp_path), read=taken)
    assert refused.reasons == ("no cursor at .plumb/next-session.txt — set one with --next/--ref/--context",)
    assert taken.asked == 0, "the refusal is free and the reading is not, so the free half goes first"


def test_a_cursor_with_a_field_empty_names_each_one(tmp_path):
    refused = _close(_project(tmp_path), next_task="n")
    assert refused.reasons == ("cursor field REF is empty", "cursor field CONTEXT is empty")


def test_a_field_given_fills_what_the_cursor_on_disk_lacked(tmp_path):
    place = _project(tmp_path, {"NEXT_TASK": "n", "REF": "", "CONTEXT": "c"})
    assert isinstance(_close(place, ref="ch1-1"), sessions.Closed)


def test_uncommitted_work_is_a_reason_and_names_the_trees(tmp_path):
    refused = _close(_project(tmp_path, FIELDS), ground=Ground([".", "../sibling"]))
    assert refused.reasons == ("uncommitted work in ., ../sibling — the reasoning lives in the commit message",)


def test_every_reason_is_given_at_once_in_the_order_the_gate_checks_them(tmp_path):
    refused = _close(_project(tmp_path), ground=Ground(["."]))
    assert [r.split(" —")[0] for r in refused.reasons] == ["no cursor at .plumb/next-session.txt", "uncommitted work in ."]


def test_a_refused_close_took_no_reading_wrote_no_cursor_and_appended_nothing(tmp_path):
    taken = Taken()
    place = _project(tmp_path, toml='series = "history.jsonl"\n')
    _close(place, read=taken, ground=Ground(["."]), next_task="n", ref="r", context="c")
    assert taken.asked == 0 and not place.cursor_path.exists() and not (tmp_path / "history.jsonl").exists()


def test_what_the_close_will_write_is_not_held_against_the_tree(tmp_path):
    """A command cannot both write a file and require it to have been committed already (`dev10-1`)."""
    ground = Ground()
    _close(_project(tmp_path, toml='series = "history.jsonl"\n'), ground=ground, next_task="n", ref="r", context="c")
    assert ground.calls == [((".",), (".plumb/next-session.txt", "history.jsonl"))]


def test_a_cursor_not_given_afresh_is_not_exempted_since_it_will_not_be_written(tmp_path):
    ground = Ground()
    _close(_project(tmp_path, FIELDS), ground=ground)
    assert ground.calls[0][1] == ()


def test_giving_the_same_values_again_still_writes_and_so_still_exempts(tmp_path):
    ground = Ground()
    _close(_project(tmp_path, FIELDS), ground=ground, **{"next_task": "do it", "ref": "ch2-2", "context": "why"})
    assert ground.calls[0][1] == (".plumb/next-session.txt",)


def test_a_close_that_passes_writes_the_cursor_with_what_was_given_over_what_was_there(tmp_path):
    place = _project(tmp_path, FIELDS)
    closed = _close(place, ref="ch9-9")
    assert session.read_cursor(place.cursor_path).fields == {**FIELDS, "REF": "ch9-9"}
    assert closed.cursor.get("REF") == "ch9-9" and closed.wrote == (".plumb/next-session.txt",)


def test_a_close_given_nothing_new_writes_nothing_and_reports_the_cursor_it_has(tmp_path):
    place = _project(tmp_path, FIELDS)
    before = place.cursor_path.read_text()
    closed = _close(place)
    assert closed.wrote == () and place.cursor_path.read_text() == before and closed.cursor.get("REF") == "ch2-2"


def test_a_close_that_cannot_take_its_reading_says_so_and_has_written_nothing(tmp_path):
    place = _project(tmp_path, toml='series = "history.jsonl"\n')
    with pytest.raises(sessions.CannotSession, match="^plumb: cannot take a reading — "):
        _close(place, read=Taken(fails=LaunchFailed("no jvm")), next_task="n", ref="r", context="c")
    assert not place.cursor_path.exists() and not (tmp_path / "history.jsonl").exists()


def test_with_no_opening_reading_there_is_no_delta_to_claim(tmp_path):
    closed = _close(_project(tmp_path, FIELDS))
    assert closed.before is None and closed.delta is None


def test_with_an_opening_reading_the_delta_is_what_became_proven_and_what_was_lost(tmp_path):
    place = _project(tmp_path, FIELDS)
    place.reading_path.parent.mkdir(parents=True)
    place.reading_path.write_text(_reading(proven=("a", "gone"), unproven=("b",), when="then").to_json())
    closed = _close(place, read=Taken(_reading(proven=("a", "b"), unproven=("gone",))))
    assert closed.before.when == "then" and closed.delta.became == ("b",) and closed.delta.lost == ("gone",)


def test_an_opening_reading_that_cannot_be_read_is_none_and_not_an_error(tmp_path):
    place = _project(tmp_path, FIELDS)
    place.reading_path.parent.mkdir(parents=True)
    place.reading_path.write_text("{not json")
    assert _close(place).before is None


def test_the_history_is_appended_and_counted_from_the_opening_marks_or_not_counted_without_one(tmp_path):
    from plumb.core import series
    from plumb.core.manifest import Manifest

    place = _project(tmp_path, FIELDS, toml='series = "history.jsonl"\n')
    closed = _close(place, read=Taken())
    assert closed.recorded.series == "history.jsonl" and closed.recorded.count is None, "no opening reading, so none counted"
    assert closed.wrote == ("history.jsonl",) and (tmp_path / "history.jsonl").exists()
    assert series.read(tmp_path / "history.jsonl") is not None
    place.reading_path.parent.mkdir(parents=True, exist_ok=True)
    place.reading_path.write_text(_reading(seq=-1).to_json())
    again = _close(place, read=Taken())
    assert isinstance(again.recorded.count, int)


def test_a_project_with_no_history_records_none(tmp_path):
    assert _close(_project(tmp_path, FIELDS)).recorded is None


def test_the_history_is_written_before_the_cursor_and_both_are_named_in_that_order(tmp_path):
    closed = _close(_project(tmp_path, FIELDS, toml='series = "history.jsonl"\n'), ref="ch1-1")
    assert closed.wrote == ("history.jsonl", ".plumb/next-session.txt")


# ---- the words ------------------------------------------------------------------------------------


def test_no_cursor_is_said_with_both_reasons_there_might_be_none(tmp_path):
    assert sessiontext.cursor(_project(tmp_path)) == (
        "  cursor    .plumb/next-session.txt\n"
        "            none — either this is the first session, or the last one did not wrap.\n"
        "            Not reconstructed from the log: which of the two it is is not something\n"
        "            the repository can be read to find out.\n")


def test_a_cursor_is_said_with_its_context_wrapped_to_the_page(tmp_path):
    place = _project(tmp_path, {**FIELDS, "CONTEXT": "word " * 30})
    text = sessiontext.cursor(place).splitlines()
    assert text[:3] == ["  cursor    .plumb/next-session.txt", "  next      do it", "  ref       ch2-2"]
    assert all(line.startswith("            ") and len(line) <= 88 for line in text[3:]) and len(text) > 4


def test_an_unset_cursor_field_is_said_as_unset(tmp_path):
    text = sessiontext.cursor(_project(tmp_path, {"NEXT_TASK": "", "REF": "", "CONTEXT": "c"}))
    assert "  next      (unset)\n  ref       (unset)\n" in text


def _opened(tmp_path, **over):
    place = _project(tmp_path)
    base = dict(place=place, unclean=(), reading=_reading(proven=("a",), unproven=("b", "c")), history=None, targets=())
    return sessions.Opened(**{**base, **over})


def test_a_clean_start_says_the_ground_the_board_and_how_to_finish(tmp_path):
    assert sessiontext.started(_opened(tmp_path)) == (
        "  ground    clean\n"
        "  board     2 unproven of 3\n"
        "\n"
        "When you are done:  plumb session wrap-up --next '…' --ref … --context '…'\n")


def test_an_unclean_start_says_which_trees_and_why_that_matters(tmp_path):
    text = sessiontext.started(_opened(tmp_path, unclean=(".", "../s")))
    assert text.splitlines()[:2] == ["  ground    UNCOMMITTED in ., ../s",
                                     "            the last session did not wrap, so the cursor may not describe what is here"]


def test_a_history_is_said_with_what_has_moved_and_that_today_was_not_its_first(tmp_path):
    from types import SimpleNamespace as Row

    history = sessions.History("h.jsonl", 7, (Row(subject="S-1", changes=4),))
    lines = sessiontext.started(_opened(tmp_path, history=history)).splitlines()
    assert lines[2:4] == ["  history   h.jsonl · 7 transition(s) recorded",
                          "            S-1 has moved in 4 runs — today's move is not its first"]


def test_a_target_is_said_and_one_already_proven_says_the_cursor_may_be_stale(tmp_path):
    targets = (sessions.Target("ch1-1", PROVEN), sessions.Target("ch2-2", UNPROVEN))
    lines = sessiontext.started(_opened(tmp_path, targets=targets)).splitlines()
    assert lines[2:4] == ["  target    ch1-1 is proven — already proven; check the cursor is current",
                          "  target    ch2-2 is unproven"]


def test_a_refusal_lists_every_reason_and_says_nothing_was_written_so_nobody_looks_for_what_to_undo():
    assert sessiontext.refused(("a", "b")) == (
        "plumb: not wrapped —\n  · a\n  · b\n"
        "\n  nothing was written and no reading was taken — fix the above and run the same command again.\n")


def _closed(tmp_path, **over):
    base = dict(place=_project(tmp_path), reading=_reading(proven=("a",), unproven=("b",)), before=None, delta=None,
                recorded=None, wrote=(), cursor=session.Cursor(FIELDS))
    return sessions.Closed(**{**base, **over})


def test_a_close_with_no_opening_reading_says_it_cannot_claim_a_delta(tmp_path):
    assert sessiontext.closed(_closed(tmp_path)) == (
        "  board     1 unproven of 2\n"
        "            no opening reading — this session's delta cannot be computed.\n"
        "            Differencing against something older would report a number this run does not support.\n"
        "  cursor    set → ch2-2\n"
        "\n"
        "OK — the next session runs: plumb session start\n")


def test_a_gain_is_signed_and_each_story_that_became_proven_is_listed(tmp_path):
    before = _reading(when="T0")
    closed = _closed(tmp_path, before=before, delta=session.Delta(("x", "y"), (), 1, 3))
    assert "  session   +2 proven since T0\n            + x\n            + y\n" in sessiontext.closed(closed)


def test_a_loss_is_said_as_readily_as_a_gain(tmp_path):
    """A proof that later fails un-proves its story, and a loop that made the honest end of a hard day
    expensive is one people route around (`dev07-4-3`, `dev10-2`)."""
    closed = _closed(tmp_path, before=_reading(when="T0"), delta=session.Delta((), ("x",), 2, 1))
    assert "  session   -1 proven since T0\n            - x is no longer proven\n" in sessiontext.closed(closed)


def test_nothing_moved_is_a_plus_zero(tmp_path):
    closed = _closed(tmp_path, before=_reading(when="T0"), delta=session.Delta((), (), 1, 1))
    assert "  session   +0 proven since T0\n" in sessiontext.closed(closed)


def test_a_history_recorded_says_how_many_were_this_sessions_or_that_they_were_not_counted(tmp_path):
    counted = _closed(tmp_path, recorded=sessions.Recorded("h.jsonl", 3), wrote=("h.jsonl",))
    assert "  history   3 transition(s) recorded this session → h.jsonl\n" in sessiontext.closed(counted)
    uncounted = _closed(tmp_path, recorded=sessions.Recorded("h.jsonl", None), wrote=("h.jsonl",))
    assert ("  history   appended → h.jsonl (no opening reading, so this session's transitions are not counted)\n"
            in sessiontext.closed(uncounted))


def test_what_the_close_wrote_is_named_as_the_last_step_so_the_next_close_does_not_refuse_on_it(tmp_path):
    closed = _closed(tmp_path, wrote=("h.jsonl", ".plumb/next-session.txt"))
    assert sessiontext.closed(closed).endswith(
        "\nOK — commit h.jsonl, .plumb/next-session.txt; the next session runs: plumb session start\n")


# ---- where the work and the words are, and where they are not ------------------------------------


def _tree(name):
    return ast.parse((SRC / name).read_text(encoding="utf-8"))


def _calls(tree, *names):
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in names]


def test_the_use_case_prints_nothing_and_reads_no_arguments():
    tree = _tree("sessions.py")
    assert not _calls(tree, "print", "input"), "it returns values; the command prints"
    source = (SRC / "sessions.py").read_text(encoding="utf-8")
    assert "argparse" not in source and "sys.stderr" not in source and "sys.stdout" not in source


def test_the_words_do_no_work_and_take_no_input():
    source = (SRC / "sessiontext.py").read_text(encoding="utf-8")
    for fragment in ("subprocess", "open(", "write_text", "take_reading", "statefile", "print("):
        assert fragment not in source, fragment


def test_the_command_asks_the_use_case_and_does_none_of_its_work():
    source = (SRC / "cli.py").read_text(encoding="utf-8")
    body = source[source.index("def cmd_session"):source.index("def cmd_footprint")]
    for fragment in ("take_reading", "session.dirty", "session.difference", "series.append", "write_cursor", "read_cursor"):
        assert fragment not in body, f"{fragment} is the use case's work"
    assert len(body.splitlines()) < 60
