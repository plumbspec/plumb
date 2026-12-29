"""Every shape of code a .NET mutation changes, over a debug build and a release build of the same source.

The compiler writes the same C# as different instructions in the two, and a mutation is made *of the instructions*, so each
shape is shown to become exactly the change asked of it: a witness test passes only against its own mutant, and the test of
the code as written fails against it. A method the runtime could not compile fails every test that calls it, and would fail
the witness too; that is what tells a mutant that is the change asked for from one that merely broke the method.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from wire_conformance import Wire, initialize
from wire_workers import _dotnet, _dotnet_built

#: What the engine asks of a comparison: the relation that is the opposite of the one the site reports. (A site reports what the
#: instructions say, so a compiler that wrote ``n > 1`` as a negated test and a branch reports ``<=``; the opposite is the same
#: change either way.)
OPPOSITE = {"==": "!=", "!=": "==", "<": ">=", ">=": "<", ">": "<=", "<=": ">"}

#: member, the kind of site, the instruction asked (``None``: the opposite of the site's own relation), the test of the code as written, and the one that holds only for the mutant.
SHAPES = (
    ("Twice", "return", {"type": "next_value"}, "ShapesTests.Twice", "Witnesses.TwiceNext"),
    ("Wide", "return", {"type": "next_value"}, "ShapesTests.Wide", "Witnesses.WideNext"),
    ("Half", "return", {"type": "next_value"}, "ShapesTests.Half", "Witnesses.HalfNext"),
    ("Name", "return", {"type": "no_value"}, "ShapesTests.Name", "Witnesses.NameNone"),
    ("Same", "comparison", None, "ShapesTests.Same", "Witnesses.SameFlipped"),
    ("Differs", "comparison", None, "ShapesTests.Differs", "Witnesses.DiffersFlipped"),
    ("AtLeast", "comparison", None, "ShapesTests.AtLeast", "Witnesses.AtLeastFlipped"),
    ("Count", "comparison", None, "ShapesTests.Count", "Witnesses.CountFlipped"),
    ("NonZero", "comparison", None, "ShapesTests.NonZero", "Witnesses.NonZeroFlipped"),
    ("NotNull", "comparison", None, "ShapesTests.NotNull", "Witnesses.NotNullFlipped"),
    ("Pick", "comparison", None, "ShapesTests.Pick", "Witnesses.PickFlipped"),
    # What an async method returns leaves by `SetResult` and not by `ret`: each kind of value, in a `Task` and in a `ValueTask`.
    ("LaterTwice", "return", {"type": "next_value"}, "ShapesTests.LaterTwice", "Witnesses.LaterTwiceNext"),
    ("LaterSame", "return", {"type": "negate_value"}, "ShapesTests.LaterSame", "Witnesses.LaterSameNegated"),
    ("LaterName", "return", {"type": "no_value"}, "ShapesTests.LaterName", "Witnesses.LaterNameNone"),
    ("LaterValue", "return", {"type": "next_value"}, "ShapesTests.LaterValue", "Witnesses.LaterValueNext"),
)


@pytest.fixture(params=("Debug", "Release"))
def wire(request, tmp_path, monkeypatch):
    # Every method is compiled once, in full, with what a hot method gets: a release build then inlines a small method into its
    # caller, and a mutant that is not kept out of that is one the test never sees.
    monkeypatch.setenv("DOTNET_TieredCompilation", "0")
    root, command = _dotnet_built(request.param)
    wire = Wire(command, tmp_path / "elsewhere", tmp_path / "stderr.log")
    wire.call("initialize", {"protocol": 1, "root": str(root), "client": {"name": "plumb-shapes"}})
    yield wire
    wire.close()


@pytest.mark.proves("dev07-2-3", depth="component")
@pytest.mark.parametrize("member,kind,instruction,as_written,witness", SHAPES, ids=[shape[0] for shape in SHAPES])
def test_each_shape_becomes_exactly_the_change_asked_of_it(wire, member, kind, instruction, as_written, witness):
    sites = wire.call("sites", {"scope": [f"Shop.Shapes.{member}"]})["sites"]
    site = next(site for site in sites if site["kind"] == kind)
    instruction = instruction or {"type": "replace_relation", "to": OPPOSITE[site["relation"]]}
    handle = wire.call("mutant.prepare", {"mutation": {"id": f"{kind}:{member}", "operator": "shape", "site": site,
                                                       "instruction": instruction}})
    assert handle.get("built") is True, handle
    wire.call("mutant.apply", {"mutant": handle["mutant"]})
    try:
        tests = [f"ShopTests.{as_written}", f"ShopTests.{witness}"]
        result = wire.call("mutant.trial", {"mutant": handle["mutant"], "tests": tests, "bound_ms": 60000})
    finally:
        wire.call("mutant.revert", {"mutant": handle["mutant"]})
    assert result["noticed"] == [f"ShopTests.{as_written}"], result
    assert result["unfinished"] == [] and result["unstarted"] == []
