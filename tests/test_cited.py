"""What the tests cite, read without running them (`dev07-3-1-ur16`, `dev07-3-1-sr5`).

`plumb board --cited` is how another tool learns which subjects a project's tests cite without
owning a second reader of citations. It is the board's own flag family: `--json` gives the machine
form, and the list is derived by each language's adapter, the one place that already reads a
citation.

**Cites nothing and could not read are different answers** (`dev07-3-1-sr5`): the first is an empty
list, the second is no list and a refusal, because a caller that took the second for the first
would tell an adopter their tests cite nothing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from plumb import cli

REPO = Path(__file__).resolve().parent.parent
JAVA = REPO / "adapters" / "java"
DOTNET = REPO / "adapters" / "dotnet"


def _project(tmp_path: Path, body: str) -> str:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "plumb.toml").write_text('adapter = "python"\n')
    (root / "test_cites.py").write_text(body)
    return str(root)


def _cited(project: str, capsys, *extra: str) -> tuple[int, str, str]:
    code = cli.main(["board", "--cited", "--project", project, *extra])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.mark.proves("dev07-3-1", depth="component")
def test_a_python_project_lists_what_its_tests_cite_as_json(tmp_path, capsys):
    project = _project(tmp_path, (
        "import pytest\n"
        "@pytest.mark.proves('ORD-2')\n"
        "@pytest.mark.proves('ORD-1', depth='wiring')\n"
        "def test_a(): pass\n"
        "@pytest.mark.informs('ORD-D1')\n"
        "@pytest.mark.proves('ORD-1')\n"
        "def test_b(): pass\n"
        "def test_uncited(): pass\n"))

    code, out, _ = _cited(project, capsys, "--json")

    assert code == 0
    assert json.loads(out) == {"cited": ["ORD-1", "ORD-2", "ORD-D1"]}


@pytest.mark.proves("dev07-3-1", depth="component")
def test_the_text_form_is_one_id_per_line(tmp_path, capsys):
    project = _project(tmp_path, (
        "import pytest\n"
        "@pytest.mark.proves('ORD-2')\n"
        "@pytest.mark.proves('ORD-1')\n"
        "def test_a(): pass\n"))

    code, out, _ = _cited(project, capsys)

    assert (code, out.split()) == (0, ["ORD-1", "ORD-2"])


@pytest.mark.proves("dev07-3-1", depth="component")
def test_reading_what_is_cited_runs_no_test(tmp_path, capsys):
    sentinel = tmp_path / "ran"
    project = _project(tmp_path, (
        "import pytest\n"
        "@pytest.mark.proves('ORD-1')\n"
        f"def test_a(): open({str(sentinel)!r}, 'w').write('x')\n"))

    code, out, _ = _cited(project, capsys, "--json")

    assert code == 0 and json.loads(out) == {"cited": ["ORD-1"]}
    assert not sentinel.exists(), "a test body ran while only reading what is cited"


@pytest.mark.proves("dev07-3-1", depth="component")
def test_a_project_that_cites_nothing_answers_an_empty_list(tmp_path, capsys):
    project = _project(tmp_path, "def test_a(): pass\n")

    code, out, _ = _cited(project, capsys, "--json")

    assert code == 0
    assert json.loads(out) == {"cited": []}


@pytest.mark.proves("dev07-3-1", depth="component")
def test_a_suite_that_cannot_be_read_gives_no_list_rather_than_an_empty_one(tmp_path, capsys):
    project = _project(tmp_path, "import pytest\n@pytest.mark.proves('ORD-1')\ndef test_a(:\n")

    code, out, err = _cited(project, capsys, "--json")

    assert code == cli.EXIT_CANNOT_BOARD
    assert out == "", "an empty answer would read as: this project cites nothing"
    assert err.strip()


@pytest.mark.proves("dev07-3-1", depth="component")
def test_the_flag_is_one_more_option_of_the_board_and_not_a_verb():
    with pytest.raises(SystemExit):
        cli.main(["cited"])


# --- the other adapters answer the same question, from the same flag ---------------------------

def _plumb(project: Path, *args: str, timeout: int = 900) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(REPO / "src"),
           "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"}
    if not env.get("DOTNET_ROOT") and shutil.which("dotnet"):
        env["DOTNET_ROOT"] = str(Path(shutil.which("dotnet")).resolve().parent)
    return subprocess.run([sys.executable, "-m", "plumb.cli", "board", *args,
                           "--project", str(project)],
                          capture_output=True, text=True, cwd=REPO, timeout=timeout, env=env)


def _agrees_with_the_board(project: Path) -> None:
    """What `--cited` lists is what a run of the same suite put on its board — read without one."""
    listed = _plumb(project, "--cited", "--json")
    assert listed.returncode == 0, listed.stderr[-3000:]
    cited = json.loads(listed.stdout)["cited"]
    assert cited, "the sample cites nothing, which is how a broken reader looks like a quiet one"

    boarded = _plumb(project, "--json")
    assert boarded.returncode in (0, 3), boarded.stderr[-3000:]
    assert cited == sorted(json.loads(boarded.stdout)["stories"])


needs_jvm = pytest.mark.skipif(
    not (JAVA / "adapter" / "target" / "classes" / "org" / "plumbspec" / "PlumbRunner.class").is_file()
    or not (JAVA / "sample" / "target" / "test-classes").is_dir(),
    reason="needs `mvn -f adapters/java/pom.xml package` to have run")

needs_dotnet = pytest.mark.skipif(
    shutil.which("dotnet") is None
    or not (DOTNET / "build" / "PlumbSpec.Adapter.dll").is_file()
    or not (DOTNET / "sample" / "Tests" / "bin" / "Debug" / "net6.0" / "Tests.dll").is_file(),
    reason="no dotnet on PATH, or the .NET adapter and its sample are not built")


@needs_jvm
@pytest.mark.proves("dev07-3-1", depth="wiring")
def test_the_jvm_adapter_lists_what_its_sample_cites():
    _agrees_with_the_board(JAVA)


@needs_dotnet
@pytest.mark.proves("dev07-3-1", depth="wiring")
def test_the_dotnet_adapter_lists_what_its_sample_cites():
    _agrees_with_the_board(DOTNET)
