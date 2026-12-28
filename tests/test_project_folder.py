"""A project folder that is not there is refused by name, before anything runs (`dev07-1-sr4`).

`--project` names the folder a command works in. Naming one that does not exist reached `subprocess` with it as the
working directory, and what the person saw was a `FileNotFoundError` traceback from inside the standard library:
no folder named, no hint that the folder was the trouble, and on `board` a crash where every other launch failure is a
refusal with an exit status.

One check in `main`, ahead of every command that takes the option, so the commands do not each carry it.
"""

import pytest

from plumb import cli


@pytest.fixture
def missing(tmp_path):
    return tmp_path / "no" / "such" / "place"


COMMANDS = (
    ("board",),
    ("init",),
    ("session", "start"),
    ("session", "wrap-up", "--next", "x", "--ref", "y", "--context", "z"),
)


def _ask(argv, project):
    """The command, with `--project` put where its own grammar has it: after `session`, after the verb otherwise."""
    if argv[0] == "session":
        return ["session", "--project", str(project), *argv[1:]]
    return [argv[0], "--project", str(project), *argv[1:]]


@pytest.mark.proves("dev07-1", depth="wiring")
@pytest.mark.parametrize("argv", COMMANDS, ids=lambda a: " ".join(a))
def test_a_folder_that_is_not_there_is_refused_by_name_and_nothing_runs(argv, missing, capsys):
    code = cli.main(_ask(argv, missing))
    out, err = capsys.readouterr()
    assert code == 2
    assert out == "", "nothing was reported before the refusal"
    assert str(missing) in err and "is not a folder" in err
    assert "Traceback" not in err and "Error" not in err


@pytest.mark.proves("dev07-1", depth="wiring")
@pytest.mark.parametrize("argv", COMMANDS, ids=lambda a: " ".join(a))
def test_a_file_where_a_folder_is_named_is_refused_the_same_way(argv, tmp_path, capsys):
    a_file = tmp_path / "plumb.toml"
    a_file.write_text("")
    code = cli.main(_ask(argv, a_file))
    _, err = capsys.readouterr()
    assert code == 2 and str(a_file) in err and "is not a folder" in err


def test_the_refusal_says_what_the_option_is_for(missing, capsys):
    cli.main(_ask(("board",), missing))
    assert "--project names the project's folder" in capsys.readouterr().err


def test_a_folder_that_is_there_is_not_refused(tmp_path, capsys):
    code = cli.main(["init", "--project", str(tmp_path)])
    _, err = capsys.readouterr()
    assert "is not a folder" not in err and code == 0


def test_a_command_given_no_project_is_not_refused_for_it(capsys):
    """`board` with no `--project` works in the folder it is run from; that is not a missing option."""
    assert cli._no_project_folder(cli.build_parser().parse_args(["board"])) is None
