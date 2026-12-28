"""Boarding: from a project, or from manifests, to a board and what was found out on the way.

The command and the agent's tools are two ways of asking for a board. The tools used to run the command
in this process, keep what it printed to each stream apart, and read the exit code and the text back; for
`story` they asked it for JSON and parsed that. A use case reached by rendering it and parsing the
rendering. `plumb.boarding.board` is the use case with nothing printed in it: an `Ask` goes in, a
`Boarded` comes out or a `CannotBoard` is raised, and what happens on the way is said to a callable the
caller hands in. The command prints the result and the tools return it; neither runs the other.

**Technical, so in tests and not in the spec:** how two entry points share what they do is not something an
author of a specification is told. What each prints is held by the wiring tests, which are unchanged.
"""

import io
import json
from pathlib import Path

import pytest

from plumb import boarding
from plumb.boarding import (Ask, Boarded, CannotBoard, EXIT_CANNOT_BOARD, EXIT_NOTHING_OBSERVED, EXIT_OK,
                            board)
from plumb.core.manifest import Citation, GROUNDED, Manifest, PASSED, Story


def a_manifest(*ids: str, observed: int | None = 3) -> Manifest:
    return Manifest(stories={
        sid: Story(citations=(Citation(test=f"t::{sid}", depth="wiring", result=PASSED, grounding=GROUNDED),))
        for sid in ids}, observed_tests=observed)


def saved(tmp_path: Path, name: str, *ids: str, observed: int | None = 3) -> str:
    return str(a_manifest(*ids, observed=observed).write(tmp_path / name))


def said_to(lines: list):
    return lines.append


# ---- what is asked --------------------------------------------------------------------------------


def test_an_ask_is_a_value_that_defaults_to_boarding_this_directory_by_running_its_tests(tmp_path):
    ask = Ask()
    assert ask.project is None and ask.manifests == () and ask.scope is None
    assert not ask.mutation and ask.pytest_args == () and not ask.tests
    assert ask.emit_manifest is None and ask.series is None
    assert ask == Ask() and ask != Ask(scope="ch")


def test_an_ask_cannot_be_changed():
    import dataclasses
    with pytest.raises(dataclasses.FrozenInstanceError):
        Ask().scope = "x"


def test_the_exit_codes_are_the_boarding_modules_and_distinct():
    assert (EXIT_OK, EXIT_CANNOT_BOARD, EXIT_NOTHING_OBSERVED) == (0, 2, 3)


# ---- boarding from manifests ----------------------------------------------------------------------


def test_a_manifest_is_boarded_without_running_anything(tmp_path):
    boarded = board(Ask(manifests=(saved(tmp_path, "m.json", "a", "b"),)), say=said_to([]))
    assert isinstance(boarded, Boarded) and sorted(boarded.board.verdicts) == ["a", "b"]
    assert boarded.exit_code == EXIT_OK and not boarded.nothing_observed


def test_several_manifests_are_boarded_as_their_union(tmp_path):
    ask = Ask(manifests=(saved(tmp_path, "one.json", "a"), saved(tmp_path, "two.json", "b")))
    assert sorted(board(ask, say=said_to([])).board.verdicts) == ["a", "b"]


def test_a_manifest_that_is_not_there_cannot_be_boarded_and_says_which(tmp_path):
    with pytest.raises(CannotBoard) as refused:
        board(Ask(manifests=(str(tmp_path / "absent.json"),)), say=said_to([]))
    assert str(refused.value).startswith("--manifest: ")


def test_a_manifest_that_is_not_a_manifest_cannot_be_boarded(tmp_path):
    (tmp_path / "bad.json").write_text("{not json")
    with pytest.raises(CannotBoard) as refused:
        board(Ask(manifests=(str(tmp_path / "bad.json"),)), say=said_to([]))
    assert str(refused.value).startswith("--manifest: ")


def test_a_run_that_observed_no_tests_is_the_one_that_exits_three(tmp_path):
    boarded = board(Ask(manifests=(saved(tmp_path, "m.json", observed=0),)), say=said_to([]))
    assert boarded.nothing_observed and boarded.exit_code == EXIT_NOTHING_OBSERVED


def test_scope_narrows_what_is_shown_and_never_what_the_run_observed(tmp_path):
    boarded = board(Ask(manifests=(saved(tmp_path, "m.json", "ch1-1", "ch2-1"),), scope="ch1"),
                    say=said_to([]))
    assert sorted(boarded.board.verdicts) == ["ch1-1"] and sorted(boarded.manifest.stories) == ["ch1-1", "ch2-1"]


def test_a_manifest_board_names_the_adapter_python_since_none_ran(tmp_path):
    assert board(Ask(manifests=(saved(tmp_path, "m.json", "a"),)), say=said_to([])).adapter == "python"


# ---- the project a manifest is boarded under ------------------------------------------------------


def project_with(tmp_path: Path, toml: str) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "plumb.toml").write_text(toml, encoding="utf-8")
    return root


def test_a_manifest_is_boarded_under_a_project_only_when_one_is_told(tmp_path):
    """A saved manifest may be any project's, and the plumb.toml beside wherever the command was typed
    is not evidence of which (`dev07-3-3-ur7`)."""
    root = project_with(tmp_path, 'specs = ["ch"]\n')
    manifest = saved(tmp_path, "m.json", "zz1")
    assert board(Ask(manifests=(manifest,)), say=said_to([])).board.namespaces == ()
    assert board(Ask(manifests=(manifest,), project=str(root)), say=said_to([])).board.namespaces == ("ch",)


def test_a_project_whose_config_cannot_be_read_cannot_be_boarded(tmp_path):
    root = project_with(tmp_path, "this is = not [valid")
    with pytest.raises(CannotBoard):
        board(Ask(manifests=(saved(tmp_path, "m.json", "a"),), project=str(root)), say=said_to([]))


def test_what_a_config_names_to_ignore_is_said_where_it_happened(tmp_path):
    root = project_with(tmp_path, "endpoint = \"https://example.invalid\"\n")
    lines = []
    boarded = board(Ask(manifests=(saved(tmp_path, "m.json", "a"),), project=str(root)), say=said_to(lines))
    assert boarded.board.ignored and lines == [f"plumb: {note}" for note in boarded.board.ignored]


# ---- the history a board may be added to ----------------------------------------------------------


def test_a_series_is_appended_to_only_when_one_is_named_and_the_count_is_said(tmp_path):
    manifest = saved(tmp_path, "m.json", "a")
    lines = []
    board(Ask(manifests=(manifest,)), say=said_to(lines))
    assert lines == []
    store = tmp_path / "s.jsonl"
    board(Ask(manifests=(manifest,), series=str(store)), say=said_to(lines))
    assert store.is_file() and lines == [f"series: 1 transition(s) -> {store}"]
    board(Ask(manifests=(manifest,), series=str(store)), say=said_to(lines))
    assert lines[-1] == f"series: 0 transition(s) -> {store}", "unchanged is said, not left silent"


# ---- boarding by running --------------------------------------------------------------------------


class Ran:
    """What `produce` is replaced by: records how it was called and hands back what a run would."""

    def __init__(self, manifest=None, chatter="", absent=(), blind=()):
        self.manifest = manifest or a_manifest("a")
        self.chatter, self.absent, self.blind, self.calls = chatter, absent, blind, []

    def __call__(self, config, **kwargs):
        self.calls.append((config, kwargs))
        if self.chatter:
            print(self.chatter)
        kwargs["report"]("running")
        return self.manifest, self.absent, self.blind


@pytest.fixture
def running(monkeypatch, tmp_path):
    ran = Ran()
    monkeypatch.setattr("plumb.launch.produce", ran)
    root = project_with(tmp_path, 'adapter = "java"\n')
    return ran, root


def test_without_a_manifest_the_project_is_run_and_boarded(running):
    ran, root = running
    lines = []
    boarded = board(Ask(project=str(root), pytest_args=("-k", "x"), mutation=True, tests=True),
                    say=said_to(lines), chatter=io.StringIO())
    (config, kwargs), = ran.calls
    assert kwargs["pytest_args"] == ("-k", "x") or list(kwargs["pytest_args"]) == ["-k", "x"]
    assert kwargs["mutation"] is True and kwargs["tests"] is True
    assert lines == ["running"] and sorted(boarded.board.verdicts) == ["a"]


def test_the_adapter_that_ran_is_the_one_the_board_names(running):
    _, root = running
    assert board(Ask(project=str(root)), say=said_to([]), chatter=io.StringIO()).adapter == "java"


def test_what_the_runner_prints_goes_where_the_caller_said_and_never_to_standard_output(running, capsys):
    """The runner writes its own progress to stdout, which would corrupt the neutral format on its way to a
    consumer (`dev07-5-3`). The caller names where it goes."""
    ran, root = running
    ran.chatter = "the runner's own words"
    chatter = io.StringIO()
    board(Ask(project=str(root)), say=said_to([]), chatter=chatter)
    assert "the runner's own words" in chatter.getvalue() and capsys.readouterr().out == ""


def test_adapters_that_did_not_run_and_ran_blind_are_carried_to_the_board(running):
    ran, root = running
    ran.absent, ran.blind = ("java",), ("dotnet",)
    boarded = board(Ask(project=str(root)), say=said_to([]), chatter=io.StringIO())
    assert boarded.board.absent_adapters == ("java",) and boarded.board.blind_adapters == ("dotnet",)


def test_a_launch_that_fails_cannot_be_boarded_and_says_why(monkeypatch, tmp_path):
    from plumb.launch import LaunchFailed

    def fails(config, **kwargs):
        raise LaunchFailed("the runner could not start")
    monkeypatch.setattr("plumb.launch.produce", fails)
    root = project_with(tmp_path, "")
    with pytest.raises(CannotBoard) as refused:
        board(Ask(project=str(root)), say=said_to([]), chatter=io.StringIO())
    assert str(refused.value) == "the runner could not start"


def test_the_manifest_of_a_run_is_kept_where_asked_and_said(running, tmp_path):
    ran, root = running
    kept = tmp_path / "kept.json"
    lines = []
    board(Ask(project=str(root), emit_manifest=str(kept)), say=said_to(lines), chatter=io.StringIO())
    assert Manifest.read(kept).stories.keys() == ran.manifest.stories.keys()
    assert lines[-1] == f"manifest → {kept}"


def test_a_manifest_left_by_a_run_before_is_gone_before_this_one_can_fail(monkeypatch, tmp_path):
    """A run that cannot board must leave no manifest at this path, or a reused workspace publishes the
    last run's as this one's."""
    from plumb.launch import LaunchFailed

    def fails(config, **kwargs):
        raise LaunchFailed("no")
    monkeypatch.setattr("plumb.launch.produce", fails)
    kept = tmp_path / "kept.json"
    kept.write_text("the last run's")
    with pytest.raises(CannotBoard):
        board(Ask(project=str(project_with(tmp_path, "")), emit_manifest=str(kept)),
              say=said_to([]), chatter=io.StringIO())
    assert not kept.exists()


def test_an_emitted_manifest_is_not_touched_when_a_manifest_was_boarded_instead(tmp_path):
    kept = tmp_path / "kept.json"
    kept.write_text("untouched")
    board(Ask(manifests=(saved(tmp_path, "m.json", "a"),), emit_manifest=str(kept)), say=said_to([]))
    assert kept.read_text() == "untouched"


# ---- the module holds nothing a command prints ----------------------------------------------------


def test_the_use_case_prints_nothing_and_reads_no_arguments_of_a_command():
    import ast
    tree = ast.parse(Path(boarding.__file__).read_text(encoding="utf-8"))
    printed = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "print"]
    assert printed == [], f"boarding.py prints at {printed}: it says what happened to `say`, and returns the rest"
    assert "argparse" not in Path(boarding.__file__).read_text(encoding="utf-8")


def test_the_agents_tools_do_not_run_the_command():
    source = (Path(boarding.__file__).parent / "mcp.py").read_text(encoding="utf-8")
    assert "_run_cli" not in source and "redirect_stdout" not in source and "redirect_stderr" not in source
    assert "plumb.cli" not in source
