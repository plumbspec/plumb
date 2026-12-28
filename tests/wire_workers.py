"""The workers the wire's suite holds, each with the small project it answers for.

Registering a worker here is all it takes to be held to every check in ``test_mutation_wire_conformance`` and to every
recorded exchange in ``test_mutation_wire_transcripts``. A worker that cannot be held to one of them is not finished: the
suite has no way to skip a check for a worker, and the facts a fixture must supply (see ``Fixture``) are the whole of
what a check may ask of one.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from wire_conformance import Fixture, Worker

HERE = Path(__file__).parent

_SOURCES = {
    "calc.py": "def over(n):\n    if n > 5:\n        return True\n    return False\n",
    "rules.py": "def allowed(user):\n    if user:\n        return user\n",
}

_SITES = (
    {"kind": "comparison", "member": "calc:over", "file": "calc.py", "line": 2, "position": 0, "relation": ">"},
    {"kind": "return", "member": "calc:over", "file": "calc.py", "line": 3, "position": 1, "returned": "boolean"},
    {"kind": "branch", "member": "rules:allowed", "file": "rules.py", "line": 2, "position": 0},
)

_FLIP = {"id": "flip-comparison:calc.py:2:0", "operator": "flip-comparison", "site": _SITES[0],
         "instruction": {"type": "replace_relation", "to": "<="}}
_NEGATE = {"id": "negate-branch:rules.py:2:0", "operator": "negate-branch", "site": _SITES[2],
           "instruction": {"type": "negate_condition"}}

_NOTICES = ("tests/test_calc.py::test_over_five", "tests/test_calc.py::test_over_six")
_PASSES = ("tests/test_calc.py::test_name", "tests/test_rules.py::test_allowed")
_SLOW = "tests/test_slow.py::test_forever"


def _fake(folder: Path) -> Fixture:
    root = folder / "project"
    root.mkdir(parents=True)
    for name, text in _SOURCES.items():
        (root / name).write_text(text)
    scenario = {
        "sites": list(_SITES),
        "unbuildable": [_NEGATE["id"]],
        "tests": {
            _NOTICES[0]: {"fails_under": [_FLIP["id"]], "reaches": [_FLIP["id"]]},
            _NOTICES[1]: {"fails_under": [_FLIP["id"]], "reaches": [_FLIP["id"]]},
            _PASSES[0]: {"reaches": []},
            _PASSES[1]: {"reaches": []},
            _SLOW: {"slow": True},
        },
    }
    (folder / "scenario.json").write_text(json.dumps(scenario))
    return Fixture(root=root, watch=tuple(_SOURCES), scope=("calc:over", "rules:allowed"), sites=_SITES,
                   mutation=_FLIP, unbuildable=_NEGATE, notices=_NOTICES, passes=_PASSES, slow=_SLOW, bound_ms=400)


def _command(folder: Path) -> tuple:
    return (sys.executable, str(HERE / "wire_worker_fake.py"), str(folder / "scenario.json"))


# ---- Python's own worker, over a real project and real tests ------------------------------------------------------------------

_PY_SOURCES = {
    "shop/__init__.py": "",
    "shop/calc.py": "def over(n):\n    if n > 5:\n        return True\n    return False\n",
    "shop/rules.py": "def allowed(user):\n    if user:\n        return user\n",
    "shop/stream.py": "async def numbers():\n    yield 1\n    return\n",
    "tests/test_calc.py": ("from shop import calc\n\n\ndef test_over_five():\n    assert calc.over(5) is False\n\n\n"
                           "def test_over_six():\n    assert calc.over(6) is True\n\n\n"
                           "def test_name():\n    assert calc.over.__name__ == 'over'\n"),
    "tests/test_rules.py": "from shop import rules\n\n\ndef test_allowed():\n    assert rules.allowed('x') == 'x'\n",
    "tests/test_slow.py": "import time\n\n\ndef test_forever():\n    time.sleep(60)\n",
}

_PY_SITES = (
    {"kind": "branch", "member": "shop.calc:over", "file": "shop/calc.py", "line": 2, "position": 0},
    {"kind": "comparison", "member": "shop.calc:over", "file": "shop/calc.py", "line": 2, "position": 1, "relation": ">"},
    {"kind": "return", "member": "shop.calc:over", "file": "shop/calc.py", "line": 3, "position": 2, "returned": "boolean"},
    {"kind": "return", "member": "shop.calc:over", "file": "shop/calc.py", "line": 4, "position": 3, "returned": "boolean"},
    {"kind": "branch", "member": "shop.rules:allowed", "file": "shop/rules.py", "line": 2, "position": 0},
    {"kind": "return", "member": "shop.rules:allowed", "file": "shop/rules.py", "line": 3, "position": 1, "returned": "other"},
    {"kind": "return", "member": "shop.stream:numbers", "file": "shop/stream.py", "line": 3, "position": 0,
     "returned": "nothing"},
)
_PY_FLIP = {"id": "flip-comparison:shop/calc.py:2:1", "operator": "flip-comparison", "site": _PY_SITES[1],
            "instruction": {"type": "replace_relation", "to": "<="}}
#: A bare ``return`` in an async generator, made to return a value: a mutant Python cannot compile.
_PY_UNBUILDABLE = {"id": "swap-return:shop/stream.py:3:0", "operator": "swap-return", "site": _PY_SITES[6],
                   "instruction": {"type": "some_value"}}


def _python(folder: Path) -> Fixture:
    root = folder / "project"
    for name, text in _PY_SOURCES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return Fixture(root=root, watch=tuple(name for name in _PY_SOURCES if name.startswith("shop/")),
                   scope=("shop.calc:over", "shop.rules:allowed", "shop.stream:numbers"), sites=_PY_SITES,
                   mutation=_PY_FLIP, unbuildable=_PY_UNBUILDABLE,
                   notices=("tests/test_calc.py::test_over_five", "tests/test_calc.py::test_over_six"),
                   passes=("tests/test_calc.py::test_name", "tests/test_rules.py::test_allowed"),
                   slow="tests/test_slow.py::test_forever", bound_ms=5000)


def _python_command(folder: Path) -> tuple:
    return (sys.executable, "-m", "plumb.adapters.python.mutationworker", str(folder / "project" / "shop"))


WORKERS = (Worker("fake", _command, _fake), Worker("python", _python_command, _python))
