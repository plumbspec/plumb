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
                   mutation=_FLIP, unbuildable=_NEGATE, notices=_NOTICES, passes=_PASSES, slow=_SLOW)


def _command(folder: Path) -> tuple:
    return (sys.executable, str(HERE / "wire_worker_fake.py"), str(folder / "scenario.json"))


WORKERS = (Worker("fake", _command, _fake),)
