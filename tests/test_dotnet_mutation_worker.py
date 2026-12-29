"""What is the .NET worker's own, past what every worker is held to: the instructions of a mutant, said by name when they did not
go in, a theory's rows, a bound that leaves tests unstarted, the plumbing of a state machine that is not the person's code, and
the session around it."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from wire_conformance import Wire
from wire_workers import _DOTNET_FLIP, _dotnet_built


@pytest.fixture(params=("Debug", "Release"))
def built(request):
    return request.param, *_dotnet_built(request.param)


@pytest.fixture
def wire(built, tmp_path):
    configuration, root, command = built
    wire = Wire(command, tmp_path / "elsewhere", tmp_path / "stderr.log")
    wire.call("initialize", {"protocol": 1, "root": str(root), "client": {"name": "plumb-dotnet-worker"}})
    yield wire
    wire.close()


def _settings(command) -> dict:
    """What the launcher told the worker, by key: the worker's last argument is the file that says it."""
    found: dict = {}
    for line in Path(command[-1]).read_text().splitlines():
        key, _, value = line.partition("\t")
        found.setdefault(key, []).append(value)
    return found


def _applied(wire, mutation=None) -> str:
    handle = wire.call("mutant.prepare", {"mutation": mutation or _DOTNET_FLIP})["mutant"]
    wire.call("mutant.apply", {"mutant": handle})
    return handle


@pytest.mark.proves("dev07-2-3", depth="component")
def test_applying_a_mutant_leaves_one_file_and_reverting_leaves_none(wire, built):
    where = Path(_settings(built[2])["mutant"][0])
    handle = _applied(wire)
    assert sorted(path.name for path in where.parent.glob("mutant.tsv*")) == ["mutant.tsv"]
    wire.call("mutant.revert", {"mutant": handle})
    assert not list(where.parent.glob("mutant.tsv*"))


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_mutant_the_runtime_did_not_take_is_an_error_named_and_never_a_survivor(wire, built):
    where = Path(_settings(built[2])["mutant"][0])
    handle = _applied(wire)
    fields = where.read_text().rstrip("\n").split("\t")
    fields[3] = "ff"                                   # the instruction the mutant says it will find is not the one there
    where.write_text("\t".join(fields) + "\n")
    id = wire.ask("mutant.trial", {"mutant": handle, "tests": ["ShopTests.CalcTests.OverFive"], "bound_ms": 20000})
    answer = wire.answer(id, timeout=120)
    assert "error" in answer, f"a run on the code as it was is not a trial of the mutant: {answer}"
    assert "could not be put into the compiled code" in answer["error"]["message"]
    assert "at 0" not in answer["error"]["message"] or "expects" in answer["error"]["message"]
    wire.call("mutant.revert", {"mutant": handle})


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_trial_that_began_no_test_is_an_error_and_not_a_mutant_every_test_missed(wire):
    handle = _applied(wire)
    id = wire.ask("mutant.trial", {"mutant": handle, "tests": ["ShopTests.NoSuchClass.NoSuchTest"], "bound_ms": 20000})
    answer = wire.answer(id, timeout=120)
    assert "error" in answer and "began no test" in answer["error"]["message"], answer
    wire.call("mutant.revert", {"mutant": handle})


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_bound_leaves_unstarted_what_comes_after_the_test_it_stopped(wire):
    handle = _applied(wire)
    tests = ["ShopTests.CalcTests.OverFive", "ShopTests.SlowTests.Forever", "ShopTests.Witnesses.TwiceNext"]
    result = wire.call("mutant.trial", {"mutant": handle, "tests": tests, "bound_ms": 8000})
    assert result["noticed"] == ["ShopTests.CalcTests.OverFive"]
    assert result["unfinished"] == ["ShopTests.SlowTests.Forever"]
    assert result["unstarted"] == ["ShopTests.Witnesses.TwiceNext"]
    wire.call("mutant.revert", {"mutant": handle})


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_theory_is_asked_for_by_its_rows_and_every_row_runs(wire):
    site = next(site for site in wire.call("sites", {"scope": ["Shop.Shapes.Add"]})["sites"] if site["kind"] == "return")
    handle = wire.call("mutant.prepare", {"mutation": {"id": "add", "operator": "swap-return", "site": site,
                                                       "instruction": {"type": "next_value"}}})["mutant"]
    wire.call("mutant.apply", {"mutant": handle})
    row = "ShopTests.ShapesTests.Sum(a: 1, b: 2, expected: 3)"
    result = wire.call("mutant.trial", {"mutant": handle, "tests": [row], "bound_ms": 60000})
    assert result["noticed"] == [row], result
    wire.call("mutant.revert", {"mutant": handle})


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_state_machines_plumbing_is_not_a_site_and_what_is_the_persons_is(wire):
    source = (Path(_dotnet_built()[0]) / "Shop" / "Shapes.cs").read_text().splitlines()
    line = next(number for number, text in enumerate(source, 1) if "return n > 2 ? 1 : 0;" in text)
    sites = wire.call("sites", {"scope": ["Shop.Shapes.Later"]})["sites"]
    assert {"comparison", "return"} <= {site["kind"] for site in sites}, sites
    assert {site["line"] for site in sites} == {line}, sites


@pytest.mark.proves("dev07-2-3", depth="component")
@pytest.mark.parametrize("member", ("LaterNothing", "LaterNull"))
def test_an_async_method_with_no_value_to_change_has_no_return_site(wire, member):
    """No value leaves `Task`, and a `return null` made null again is the same program, so neither is a mutant."""
    sites = wire.call("sites", {"scope": [f"Shop.Shapes.{member}"]})["sites"]
    assert "return" not in {site["kind"] for site in sites}, sites


@pytest.mark.proves("dev07-2-3", depth="component")
@pytest.mark.parametrize("member,returned", (("LaterTwice", "numeric"), ("LaterSame", "boolean"),
                                             ("LaterName", "other"), ("LaterValue", "numeric")))
def test_an_async_return_says_what_kind_of_value_it_is(wire, member, returned):
    sites = wire.call("sites", {"scope": [f"Shop.Shapes.{member}"]})["sites"]
    assert [site["returned"] for site in sites if site["kind"] == "return"] == [returned], sites


@pytest.mark.proves("dev07-2-3", depth="component")
@pytest.mark.parametrize("member,relation", (("Same", "=="), ("Differs", "!="), ("AtLeast", ">="), ("NonZero", "!="),
                                             ("NotNull", "!=")))
def test_a_comparison_is_reported_as_the_person_wrote_it(wire, member, relation):
    sites = wire.call("sites", {"scope": [f"Shop.Shapes.{member}"]})["sites"]
    assert [site["relation"] for site in sites if site["kind"] == "comparison"] == [relation]


# ---- the session around the worker -----------------------------------------------------------------------------------------


def _manifest(**stories):
    return SimpleNamespace(stories={sid: SimpleNamespace(citations=[SimpleNamespace(test=name, ran_and_passed=passed)
                                                                    for name, passed in citations])
                                    for sid, citations in stories.items()})


@pytest.mark.proves("dev07-2-3", depth="unit")
def test_only_passing_citations_are_run_and_only_for_a_story_that_drove_something(tmp_path):
    from plumb.adapters.dotnet import mutation

    (tmp_path / "wired.txt").write_text("T.a\tShop.Calc.Over,Shop.Calc.Under\nT.b\tShop.Calc.Over\n")
    chosen = mutation.stories(_manifest(A=[("T.a", True), ("T.b", False)], B=[("T.b", False)], C=[("T.z", True)]), tmp_path)
    assert [(story.id, sorted(story.tests)) for story in chosen] == [("A", ["T.a"])]
    assert sorted(chosen[0].scope) == ["Shop.Calc.Over", "Shop.Calc.Under"]


@pytest.mark.proves("dev07-2-3", depth="unit")
def test_a_pass_says_what_a_dotnet_run_does_to_the_tree_and_how_it_names_what_it_could_not_make(monkeypatch, tmp_path):
    from plumb import mutationpass
    from plumb.adapters.dotnet import mutation

    asked: dict = {}
    monkeypatch.setattr(mutationpass, "fill", lambda *args, **kwargs: asked.update(kwargs) or "filled")
    monkeypatch.setattr(mutation, "stories", lambda manifest, work: [])
    assert mutation.fill(object(), tmp_path, ("worker",), tmp_path, None) == "filled"
    assert asked["unbuilt"] == "could not be made"
    assert "your source is not touched" in asked["notice"] and "nothing is built" in asked["notice"]
    assert "test host" in asked["floor_label"]
