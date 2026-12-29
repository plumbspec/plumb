"""A suite spread over several processes is observed as it is run (`dev07-1-ur1`, `dev07-1-sr5`).

The board traces the process it runs in, so a project that runs its suite under `pytest-xdist` used to get a board of
the one process that watched — which ran none of the tests. What is held here is the equivalence that matters to a reader:
the same project, boarded in one process and in two, says the same thing of every test.
"""

import json

import pytest

pytest.importorskip("xdist")

from plumb import cli  # noqa: E402

CORE = '''
def entry(n):
    return double(n)

def double(n):
    return n * 2

def front(n):
    return entry(n) + 1

def orphan(n):
    return n + 1
'''

#: Three files, so that two processes each get some, and one test of every kind of fact a board is made of: grounded at the door,
#: grounded through a door inside a door, run outside any door, failed, skipped, and not cited at all.
TESTS = {
    "test_one.py": '''
import pytest
from {pkg}.core import entry, orphan

@pytest.mark.proves("APP-1", depth="unit")
def test_drives_the_door():
    assert entry(2) == 4

@pytest.mark.proves("APP-2", depth="unit")
def test_runs_past_every_door():
    assert orphan(2) == 3
''',
    "test_two.py": '''
import pytest
from {pkg}.core import front

@pytest.mark.proves("APP-3", depth="unit")
def test_drives_a_door_inside_a_door():
    assert front(2) == 5

@pytest.mark.proves("APP-4", depth="unit")
def test_fails():
    assert front(2) == 0
''',
    "test_three.py": '''
import pytest
from {pkg}.core import entry

@pytest.mark.skip
@pytest.mark.proves("APP-5", depth="unit")
def test_is_skipped():
    assert entry(2) == 4

@pytest.mark.proves("APP-6", depth="unit", case="valid-two")
@pytest.mark.parametrize("n", [1, 2])
def test_each_row_is_a_test(n):
    assert entry(n) == n * 2

def test_cites_nothing():
    assert entry(1) == 2
''',
}


def _project(tmp_path) -> str:
    unique = "".join(c if c.isalnum() else "_" for c in tmp_path.name)[:40]
    pkg = f"app_{unique}"
    root = tmp_path / "proj"
    (root / "src" / pkg).mkdir(parents=True)
    (root / "src" / pkg / "__init__.py").write_text("")
    (root / "src" / pkg / "core.py").write_text(CORE)
    for name, body in TESTS.items():
        (root / name).write_text(f"import sys\nsys.path.insert(0, {str(root / 'src')!r})\n" + body.format(pkg=pkg))
    (root / "plumb.toml").write_text(
        f'production = ["src/{pkg}"]\nentry_points = ["{pkg}.core:entry", "{pkg}.core:front"]\n')
    return str(root)


def _board(monkeypatch, capsys, root: str, *pytest_args: str) -> dict:
    monkeypatch.syspath_prepend(root + "/src")
    monkeypatch.chdir(root)
    assert cli.main(["board", "--json", "--project", root, "--", *pytest_args]) == 0
    return json.loads(capsys.readouterr().out)


def _says(board: dict) -> dict:
    """What the board says of each story and each test: everything but the clock."""
    return {sid: {"status": story["status"],
                  "conditions": sorted(c["code"] for c in story["conditions"]),
                  "evidence": sorted(({k: v for k, v in one.items() if k != "when"} for one in story["evidence"]),
                                     key=lambda one: one["test"])}
            for sid, story in board["stories"].items()}


@pytest.mark.proves("dev07-1-sr5", depth="wiring")
@pytest.mark.proves("dev07-1-ur1", depth="component")
def test_a_suite_spread_over_two_processes_boards_as_it_does_in_one(monkeypatch, capsys, tmp_path):
    root = _project(tmp_path)
    alone = _says(_board(monkeypatch, capsys, root, "-n", "0"))
    spread = _says(_board(monkeypatch, capsys, root, "-n", "2", "--dist", "loadfile"))
    assert set(alone) == {f"APP-{n}" for n in range(1, 7)}, alone
    assert spread == alone
    # Not vacuous: the facts are there, and they differ from one test to the next.
    facts = {one["test"].split("::")[-1]: (one["grounding"], one["entered_through"], one["result"])
             for story in alone.values() for one in story["evidence"]}
    assert facts["test_drives_the_door"][0] == "grounded" and facts["test_drives_the_door"][2] == "passed"
    assert facts["test_runs_past_every_door"][0] == "ungrounded"
    assert facts["test_fails"][2] == "failed" and facts["test_is_skipped"][2] == "skipped"


def _seen():
    """An adapter that has watched a few tests, built by hand: what one process holds when it is done."""
    from plumb.adapters.python.adapter import PlumbAdapter

    seen = PlumbAdapter()
    seen.claims = {"a.py::one": [("S-1", "unit", None, None, None)], "a.py::two": [("S-2", "unit", "KEY", "aspect", "valid")]}
    seen.outcomes = {"a.py::one": "passed", "a.py::two": "failed"}
    seen.grounding = {"a.py::one": "grounded"}
    seen.reached_outside = {"a.py::one": False}
    seen.entered_through = {"a.py::one": ("pkg.core:entry",)}
    seen.wired = {"a.py::one": ("pkg.core:entry", "pkg.core:double")}
    seen.edges = {("pkg.core:entry", "pkg.core:double")}
    seen.observed, seen.foreign = 2, {"slow"}
    return seen


@pytest.mark.proves("dev07-1-sr5", depth="unit")
def test_what_a_process_saw_is_plain_data_and_joins_back_to_the_same():
    import json

    from plumb.adapters.python.adapter import PlumbAdapter

    sent = json.loads(json.dumps(_seen().share()))      # it crosses a process boundary as text
    joined = PlumbAdapter()
    joined.merge(sent)
    assert joined.share() == _seen().share()
    assert joined.entered_through["a.py::one"] == ("pkg.core:entry",)    # a tuple again, which is what the board reads
    assert joined.claims["a.py::two"] == [("S-2", "unit", "KEY", "aspect", "valid")]


@pytest.mark.proves("dev07-1-sr5", depth="unit")
def test_two_processes_that_ran_different_tests_join_into_the_tests_of_both():
    from plumb.adapters.python.adapter import PlumbAdapter

    first, second = _seen(), _seen()
    second.claims = {"b.py::three": [("S-3", "unit", None, None, None)]}
    second.outcomes, second.grounding = {"b.py::three": "passed"}, {"b.py::three": "ungrounded"}
    second.reached_outside, second.entered_through, second.wired = {}, {}, {}
    second.edges = {("pkg.core:front", "pkg.core:entry")}
    joined = PlumbAdapter()
    joined.merge(first.share())
    joined.merge(second.share())
    assert set(joined.claims) == {"a.py::one", "a.py::two", "b.py::three"}
    assert joined.outcomes["b.py::three"] == "passed" and joined.outcomes["a.py::two"] == "failed"
    assert joined.edges == {("pkg.core:entry", "pkg.core:double"), ("pkg.core:front", "pkg.core:entry")}


@pytest.mark.proves("dev07-1-sr5", depth="unit")
def test_a_process_that_never_collected_does_not_say_how_many_tests_there_are():
    from plumb.adapters.python.adapter import PlumbAdapter

    silent = _seen()
    silent.observed = None
    joined = PlumbAdapter()
    joined.observed = 7
    joined.merge(silent.share())
    assert joined.observed == 7


@pytest.mark.proves("dev07-1-sr5", depth="component")
def test_a_worker_that_ends_without_saying_what_it_saw_is_named_and_fails_the_observation(tmp_path):
    from types import SimpleNamespace

    from plumb.adapters.python.adapter import PlumbAdapter, SuiteAborted, collect
    from plumb.adapters.python.spread import Controller

    adapter = PlumbAdapter()
    gone = SimpleNamespace(workeroutput={}, gateway=SimpleNamespace(id="gw1"))
    Controller(adapter).pytest_testnodedown(gone, error=None)
    assert adapter.lost == ["gw1"]
    said = SimpleNamespace(workeroutput={"plumb": _seen().share()}, gateway=SimpleNamespace(id="gw0"))
    Controller(adapter).pytest_testnodedown(said, error=None)
    assert adapter.lost == ["gw1"] and "a.py::one" in adapter.claims

    # And a run that has one raises rather than returning the board of the rest.
    root = tmp_path / "p"
    root.mkdir()
    (root / "test_x.py").write_text("def test_x():\n    pass\n")

    import plumb.adapters.python.adapter as module
    real = module.PlumbAdapter
    module.PlumbAdapter = lambda **kw: _with_lost(real(**kw))
    try:
        with pytest.raises(SuiteAborted, match="gw9"):
            collect([str(root), "-p", "no:cacheprovider", "-n", "0"])
    finally:
        module.PlumbAdapter = real


def _with_lost(adapter):
    adapter.lost.append("gw9")
    return adapter


@pytest.mark.proves("dev07-1-sr5", depth="unit")
def test_a_worker_is_started_where_it_can_find_plumb_and_the_path_is_put_back(monkeypatch):
    import os
    from pathlib import Path

    import plumb
    from plumb.adapters.python.spread import workers_can_import_plumb

    here = str(Path(plumb.__file__).resolve().parent.parent)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    with workers_can_import_plumb():
        assert os.environ["PYTHONPATH"] == here
    assert "PYTHONPATH" not in os.environ
    monkeypatch.setenv("PYTHONPATH", "/elsewhere")
    with workers_can_import_plumb():
        assert os.environ["PYTHONPATH"].split(os.pathsep) == [here, "/elsewhere"]
    assert os.environ["PYTHONPATH"] == "/elsewhere"
