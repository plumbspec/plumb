"""The workers the wire's suite holds, each with the small project it answers for.

Registering a worker here is all it takes to be held to every check in ``test_mutation_wire_conformance`` and to every
recorded exchange in ``test_mutation_wire_transcripts``. A worker that cannot be held to one of them is not finished: the
suite has no way to skip a check for a worker, and the facts a fixture must supply (see ``Fixture``) are the whole of
what a check may ask of one.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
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


# ---- Java's own worker, over a real project, compiled and run by a real JVM ----------------------------------------------------

JAVA = HERE.parent / "adapters" / "java"
_JAVA_ADAPTER = JAVA / "adapter" / "target" / "classes"
_JAVA_SOURCES = {
    "src/main/java/shop/Calc.java": ("package shop;\n\npublic class Calc {\n    public static boolean over(int n) {\n"
                                     "        if (n > 5) {\n            return true;\n        }\n        return false;\n    }\n}\n"),
    "src/main/java/shop/Rules.java": ("package shop;\n\npublic class Rules {\n    public static String allowed(String user) {\n"
                                      "        if (user.isEmpty()) {\n            return user;\n        }\n        return null;\n    }\n}\n"),
    "src/test/java/shop/CalcTest.java": ("package shop;\n\nimport static org.junit.jupiter.api.Assertions.*;\n"
                                         "import org.junit.jupiter.api.Test;\n\nclass CalcTest {\n"
                                         "    @Test void overFive() { assertFalse(Calc.over(5)); }\n"
                                         "    @Test void overSix() { assertTrue(Calc.over(6)); }\n"
                                         "    @Test void name() { assertEquals(\"shop.Calc\", Calc.class.getName()); }\n}\n"),
    "src/test/java/shop/RulesTest.java": ("package shop;\n\nimport static org.junit.jupiter.api.Assertions.*;\n"
                                          "import org.junit.jupiter.api.Test;\n\nclass RulesTest {\n"
                                          "    @Test void allowed() { assertEquals(\"\", Rules.allowed(\"\")); }\n}\n"),
    "src/test/java/shop/SlowTest.java": ("package shop;\n\nimport org.junit.jupiter.api.Test;\n\nclass SlowTest {\n"
                                         "    @Test void forever() throws Exception { Thread.sleep(60000); }\n}\n"),
}


def _junit(cls: str, method: str) -> str:
    return f"[engine:junit-jupiter]/[class:shop.{cls}]/[method:{method}()]"


_JAVA_SITES = (
    {"kind": "branch", "member": "shop.Calc#over", "file": "src/main/java/shop/Calc.java", "line": 5, "position": 0},
    {"kind": "comparison", "member": "shop.Calc#over", "file": "src/main/java/shop/Calc.java", "line": 5, "position": 1,
     "relation": ">"},
    {"kind": "return", "member": "shop.Calc#over", "file": "src/main/java/shop/Calc.java", "line": 6, "position": 2,
     "returned": "boolean"},
    {"kind": "return", "member": "shop.Calc#over", "file": "src/main/java/shop/Calc.java", "line": 8, "position": 3,
     "returned": "boolean"},
    {"kind": "branch", "member": "shop.Rules#allowed", "file": "src/main/java/shop/Rules.java", "line": 5, "position": 0},
    {"kind": "return", "member": "shop.Rules#allowed", "file": "src/main/java/shop/Rules.java", "line": 6, "position": 1,
     "returned": "other"},
)
_JAVA_FLIP = {"id": "flip-comparison:src/main/java/shop/Calc.java:5:1", "operator": "flip-comparison", "site": _JAVA_SITES[1],
              "instruction": {"type": "replace_relation", "to": "<="}}
#: ``!`` on a ``String``: a mutant the compiler refuses.
_JAVA_UNBUILDABLE = {"id": "swap-return:src/main/java/shop/Rules.java:6:1", "operator": "swap-return", "site": _JAVA_SITES[5],
                     "instruction": {"type": "negate_value"}}


def _third_party() -> list:
    listed = JAVA / "build" / "third-party-classpath.txt"
    return listed.read_text().strip().split(os.pathsep) if listed.is_file() else []


def _java(folder: Path) -> Fixture:
    import pytest

    javac = shutil.which("javac")
    if javac is None or not _JAVA_ADAPTER.is_dir() or not _third_party():
        pytest.skip("the Java worker needs a JDK and `mvn -f adapters/java/pom.xml package` to have run")
    root = folder / "project"
    for name, text in _JAVA_SOURCES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    libraries = os.pathsep.join(_third_party())
    for sources, out, ahead in (("main", "classes", ""), ("test", "test-classes", str(root / "target" / "classes"))):
        files = sorted((root / "src" / sources).rglob("*.java"))
        built = subprocess.run([javac, "-nowarn", "-d", str(root / "target" / out), "-cp", os.pathsep.join(filter(None, [ahead, libraries])),
                                *map(str, files)], capture_output=True, text=True)
        assert built.returncode == 0, built.stderr
    return Fixture(root=root, watch=("src/main/java/shop/Calc.java", "src/main/java/shop/Rules.java"),
                   scope=("shop.Calc#over", "shop.Rules#allowed"), sites=_JAVA_SITES, mutation=_JAVA_FLIP,
                   unbuildable=_JAVA_UNBUILDABLE, notices=(_junit("CalcTest", "overFive"), _junit("CalcTest", "overSix")),
                   passes=(_junit("CalcTest", "name"), _junit("RulesTest", "allowed")), slow=_junit("SlowTest", "forever"),
                   bound_ms=15000)


def _java_command(folder: Path) -> tuple:
    root = folder / "project"
    classpath = os.pathsep.join([str(root / "target" / "test-classes"), str(root / "target" / "classes"), *_third_party()])
    return (shutil.which("java") or "java", "-cp", os.pathsep.join([str(_JAVA_ADAPTER), *_third_party()]),
            "org.plumbspec.MutationWorker", str(root / "src" / "main" / "java"), classpath)


WORKERS = (Worker("fake", _command, _fake), Worker("python", _python_command, _python), Worker("java", _java_command, _java))
