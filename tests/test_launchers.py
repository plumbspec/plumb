"""A launcher: the one place a language's way of running tests and reading what they cite is written.

`launch.py` held three languages in 2,275 lines. Java's Maven and Gradle classpath handling, .NET's engine
platform and signature checks, and Python's interpreter and import roots shared one namespace, so a helper
for one could be called from another by accident and a feature one had and another lacked was a function
nobody had written, not a test that failed. A launcher is a module with two entry points, `produce` and
`cited`, the same for every language; `launch.py` asks `for_adapter` for one and calls it.

Adapter parity is standing: every adapter gets every feature. With one contract, "every" is a test, and a
fourth language is a module and a line, not an edit to a file of thousands.

**Technical, so in tests and not in the spec:** how a language's launcher is arranged is not something an
author of a specification is told. What a board says of a run is held by the wiring tests, which are
unchanged.
"""

import ast
import inspect
from pathlib import Path

import pytest

from plumb import launch, launchers
from plumb.config import ADAPTERS, Config

SRC = Path(launch.__file__).parent
LAUNCHER_MODULES = ("python", "java", "dotnet")


# ---- every adapter has a launcher, and every launcher an adapter ----------------------------------


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_every_adapter_the_config_accepts_has_a_launcher(adapter):
    assert launchers.for_adapter(adapter) is not None


def test_a_name_that_is_not_an_adapter_is_refused_in_a_sentence():
    with pytest.raises(launch.LaunchFailed, match="no adapter named 'cobol'"):
        launchers.for_adapter("cobol")


def test_there_is_a_launcher_for_the_adapters_and_for_nothing_else():
    assert set(launchers.NAMES) == set(ADAPTERS)


# ---- one contract ---------------------------------------------------------------------------------


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_a_launcher_can_produce_and_can_read_what_the_tests_cite(adapter):
    """Parity as a test: a language missing either is a failure here, not a function nobody wrote."""
    one = launchers.for_adapter(adapter)
    assert callable(getattr(one, "produce", None)) and callable(getattr(one, "cited", None))


def test_every_launcher_takes_the_same_arguments_whatever_it_does_with_them():
    shapes = {name: (inspect.signature(launchers.for_adapter(name).produce),
                     inspect.signature(launchers.for_adapter(name).cited)) for name in ADAPTERS}
    first = next(iter(shapes.values()))
    assert all(shape == first for shape in shapes.values()), shapes


def test_produce_takes_the_project_and_what_to_do_with_it_and_cited_takes_what_it_must():
    produce = inspect.signature(launchers.for_adapter("python").produce)
    cited = inspect.signature(launchers.for_adapter("python").cited)
    assert list(produce.parameters) == ["config", "pytest_args", "mutation", "report", "tests"]
    assert list(cited.parameters) == ["config", "pytest_args", "report"]
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for name, p in produce.parameters.items() if name != "config")


# ---- the orchestration asks, and does not know a language -----------------------------------------


class Fake:
    def __init__(self, manifest=None):
        self.calls, self.manifest = [], manifest

    def produce(self, config, *, pytest_args, mutation, report, tests):
        self.calls.append(("produce", config.adapter, tuple(pytest_args), mutation, tests))
        return self.manifest, False

    def cited(self, config, *, pytest_args, report):
        self.calls.append(("cited", config.adapter, tuple(pytest_args)))
        return ["a-1", "b-2"]


def test_what_is_cited_is_asked_of_the_launcher_for_each_declared_adapter(monkeypatch, tmp_path):
    fake = Fake()
    monkeypatch.setattr(launchers, "for_adapter", lambda name: fake)
    config = Config(root=tmp_path, adapter="java")
    assert launch.cited(config, pytest_args=["-k", "x"]) == ["a-1", "b-2"]
    assert fake.calls == [("cited", "java", ("-k", "x"))]


def test_an_adapter_the_launchers_do_not_know_is_refused_when_what_is_cited_is_asked(tmp_path):
    from dataclasses import replace
    config = replace(Config(root=tmp_path), adapter="cobol")
    with pytest.raises(launch.LaunchFailed, match="no adapter named 'cobol'"):
        launch.cited(config)


def test_a_mutation_the_project_declares_is_asked_for_whatever_the_flag_says(monkeypatch, tmp_path):
    from plumb.core.manifest import Manifest
    fake = Fake(Manifest())
    monkeypatch.setattr(launchers, "for_adapter", lambda name: fake)
    launch._run_adapter(Config(root=tmp_path, mutation=True), [], False, None)
    assert fake.calls[0][3] is True
    launch._run_adapter(Config(root=tmp_path, mutation=False), [], True, None)
    assert fake.calls[1][3] is True
    launch._run_adapter(Config(root=tmp_path, mutation=False), [], False, None)
    assert fake.calls[2][3] is False


# ---- a language is its own module and the orchestration holds none --------------------------------


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def test_the_orchestration_does_not_compare_an_adapter_to_a_language():
    """The three-way `if adapter == PYTHON / JAVA / DOTNET` is what a lookup is for."""
    source = (SRC / "launch.py").read_text(encoding="utf-8")
    assert "== JAVA" not in source and "== DOTNET" not in source and "== PYTHON" not in source
    tree = _tree(SRC / "launch.py")
    imported = {alias.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "plumb.config"
                for alias in n.names}
    assert not imported & {"JAVA", "DOTNET", "PYTHON"}, "launch.py still names a language"


@pytest.mark.parametrize("name", LAUNCHER_MODULES)
def test_a_launcher_does_not_import_another_launcher(name):
    others = set(LAUNCHER_MODULES) - {name}
    for node in ast.walk(_tree(SRC / "launchers" / f"{name}.py")):
        modules = []
        if isinstance(node, ast.ImportFrom):
            modules = [node.module or ""] + [f"{node.module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        for module in modules:
            assert not any(module.endswith(f"launchers.{other}") or module == other for other in others), (
                f"{name} imports {module}: a language's launcher knows nothing of another's")


@pytest.mark.parametrize("name", LAUNCHER_MODULES)
def test_a_launcher_is_importable_where_its_toolchain_is_not_installed(name):
    """Importing one must not need a JDK, a .NET SDK or an interpreter; running it does."""
    import importlib
    assert importlib.import_module(f"plumb.launchers.{name}").produce is not None


def test_what_belongs_to_one_language_is_not_left_in_the_shared_module():
    shared = {n.name for n in _tree(SRC / "launch.py").body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    language_only = {"_java", "_dotnet", "_python", "_classpath", "_classpath_parity", "_maven_fix",
                     "_fetched_dotnet", "_engine_platform", "_runtime_parity", "_interpreter",
                     "_subprocess_path", "_surface_agent"}
    assert shared & language_only == set(), sorted(shared & language_only)


def test_what_every_language_needs_stays_where_every_language_can_reach_it():
    names = {n.name for n in _tree(SRC / "launch.py").body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    assert {"_heartbeat", "_scratch", "produce", "cited", "LaunchFailed"} <= names
    assert not names & {"_spawn", "_stop_tree", "_alive", "_group_alive", "_process_tree", "_job_holding"}, "a platform's process control is in family.py"


@pytest.mark.parametrize("name", LAUNCHER_MODULES)
def test_a_launcher_finds_what_the_tool_ships_from_where_the_orchestration_sits(name):
    """A launcher is one directory below `launch.py`, so `Path(__file__).parents[n]` in it names a different
    folder than it did there. That broke the jar, the engine and the zipapp lookups once, and on a machine
    with no JDK or .NET SDK the tests that would notice are skipped, so this reads the source instead."""
    for node in ast.walk(_tree(SRC / "launchers" / f"{name}.py")):
        assert not (isinstance(node, ast.Name) and node.id == "__file__"), (
            f"launchers/{name}.py line {node.lineno} anchors on its own __file__; use launch.__file__")
