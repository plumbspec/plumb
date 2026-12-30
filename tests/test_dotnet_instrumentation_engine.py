"""A prototype that is a test (rule 4): plumb's .NET weave as an instrumentation method inside the
CLR Instrumentation Engine (`dev07-1-3-sr11`, `sr12`).

The runtime gives its code-rewriting hook to one profiler alone, and Microsoft's code coverage takes
it — measured: `--collect "Code Coverage"` sets the profiler to the Instrumentation Engine and loads
its own instrumenter into it, and a profiler of plumb's own would be silently replaced. The engine
exists to share that hook, and every VSTest project restores it, because `Microsoft.NET.Test.Sdk`
depends on `Microsoft.CodeCoverage`. So plumb joins it as one more instrumenter, beside coverage
rather than instead of it, and the build's output runs where the build wrote it.

What this prototype holds, in order:

1. the engine, found in the project's own restore, loads plumb's instrumenter into VSTest's testhost
   at the floor runtime;
2. with Microsoft's coverage collected as well, both still run;

3. the whole weave, carried out as the runtime compiles, gives every test of the reference suite the
   fact its shape produces — every shape of `grounded`, `ungrounded`, `untouched` and
   `dispatched` — on .NET 6 and .NET 10, under two versions of the engine, and still does with
   coverage instrumenting the same methods.

What to weave is a plan the adapter makes from the build's output (`PlumbSpec.Adapter plan`); the
instrumenter carries it out and decides nothing (`dev07-1-3-sr03`).
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from plumb.launchers import dotnet as dotnet_launcher

REPO = Path(__file__).resolve().parent.parent
COLLECTOR = REPO / "adapters" / "dotnet" / "build" / "PlumbSpec.Adapter.dll"
INSTRUMENTER = REPO / "adapters" / "dotnet" / "instrumenter"
SAMPLE = REPO / "adapters" / "dotnet" / "sample" / "Tests"

#: The engine's own class id, as Microsoft's coverage names it in the profiler variables.
ENGINE_CLASS = "{324F817A-7420-4E6D-B3C1-143FBED6D855}"

def _where():
    """This machine as the engine is shipped for it, or nothing where it is not (`dev07-1-3-sr15`)."""
    from plumb import launch
    from plumb.launch import LaunchFailed

    try:
        return dotnet_launcher._engine_platform()
    except LaunchFailed:
        return None


WHERE = _where()
#: Published per platform, into the folder the launcher reads it from.
BUILT = REPO / "adapters" / "dotnet" / "build" / "instrumenter" / (WHERE.rid if WHERE else "unsupported")

needs_engine_platform = pytest.mark.skipif(
    shutil.which("dotnet") is None or WHERE is None,
    reason="the engine is not shipped for this platform, or there is no dotnet on PATH — a skip, "
           "and never a pass")


def _environment() -> dict:
    env = {**os.environ, "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"}
    if not env.get("DOTNET_ROOT") and shutil.which("dotnet"):
        env["DOTNET_ROOT"] = str(Path(shutil.which("dotnet")).resolve().parent)
    return env


def _engine(project: Path) -> Path:
    """The engine the test project restored — never one plumb brings (`dev00-1-1-ur08`).

    Searched for rather than spelled: the package moved it between versions — measured, 17.8 keeps
    it under `InstrumentationEngine/ubuntu/x64`, 17.14.1 under `ubuntu/x64`.
    """
    assets = json.loads((project / "obj" / "project.assets.json").read_text())
    root = Path(assets["project"]["restore"]["packagesPath"])
    version = next(name.split("/")[1] for name in assets["libraries"]
                   if name.lower().startswith("microsoft.codecoverage/"))
    found = sorted(p for p in (root / "microsoft.codecoverage" / version).rglob(Path(WHERE.engine).name)
                   if p.as_posix().endswith(WHERE.engine))
    assert found, f"the project restored Microsoft.CodeCoverage {version} with no engine"
    return found[0]


@pytest.fixture(scope="module")
def instrumenter() -> Path:
    """The instrumenter, published native, with the config that names it beside it."""
    published = subprocess.run(
        ["dotnet", "publish", str(INSTRUMENTER), "-r", WHERE.rid, "-c", "Release", "-o", str(BUILT)],
        cwd=INSTRUMENTER, capture_output=True, encoding="utf-8", errors="replace", timeout=900, env=_environment())
    assert published.returncode == 0, published.stdout[-3000:]
    built = subprocess.run(["dotnet", "build", str(SAMPLE)], cwd=SAMPLE, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=600, env=_environment())
    assert built.returncode == 0, built.stdout[-3000:]
    return BUILT / "PlumbInstrumenter.config"


#: The reference project's declaration, as the launcher resolves it into a run file.
ENTRY_POINTS = ("Sample.App.HandleRequest", "Sample.App.Shapes", "Sample.App.Echo",
                "Sample.App.Record", "Sample.App.FailingRequest", "Sample.App.HandleAsync")


def _expected() -> dict:
    """Every test's fact by its shape — one table, held by the board's own test, so this run is held
    to the same answers and never to a second copy of them."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_the_dotnet_adapter import EXPECTED
    return EXPECTED


def _ran(done: subprocess.CompletedProcess) -> None:
    """A `dotnet test` that reports no totals ran no tests, and what it said on stderr is the only
    account of why. Without this a testhost that never started reads as every fact missing."""
    assert re.search(r"Total:\s+\d+", done.stdout), (
        f"dotnet test ran no tests (exit {done.returncode}):\n{done.stdout[-1500:]}\n"
        f"stderr:\n{done.stderr[-3000:]}")


def _run(config: Path, work: Path, *extra: str, project: Path = SAMPLE
         ) -> tuple[subprocess.CompletedProcess, list[str], dict[str, str]]:
    """A suite under the engine, with plumb's instrumenter configured into it and plumb's collector
    reading the run: what the suite said, what the instrumenter said, and each test's fact."""
    log = work / "plumb.log"
    settings = work / "engine.runsettings"
    run_file = work / "run.tsv"
    run_file.write_text("".join(f"entrypoint\t{e}\n" for e in ENTRY_POINTS)
                        + "production\tApp\nversion\tprototype\n")
    output = next((project / "bin" / "Debug").iterdir())
    planned = subprocess.run(["dotnet", str(COLLECTOR), "plan", str(output), "Tests.dll", str(run_file),
                              str(work / "plan.tsv")], capture_output=True, encoding="utf-8", errors="replace", timeout=300,
                             env=_environment())
    assert planned.returncode == 0, planned.stderr
    variables = {
        "CORECLR_ENABLE_PROFILING": "1",
        "CORECLR_PROFILER": ENGINE_CLASS,
        "CORECLR_PROFILER_PATH_64": str(_engine(project)),
        "MicrosoftInstrumentationEngine_ConfigPath64_Plumb": str(config),
        # The engine checks an instrumenter's signature on Windows; Microsoft's coverage turns that
        # off for itself, and plumb's is unsigned (`dev07-1-3-sr12`).
        "MicrosoftInstrumentationEngine_DisableCodeSignatureValidation": "1",
        "PLUMB_INSTRUMENTER_LOG": str(log),
        "PLUMB_PLAN": str(work / "plan.tsv"),
    }
    # What a board's run hands the testhost, by the launcher's own code (`dev07-1-3-sr17`): on a
    # machine without the engine's libxml2 the runtime skips the engine silently, and every
    # assertion below would read as the instrumenter's failure rather than the machine's.
    from plumb import launch
    told: list[str] = []
    supplied = dotnet_launcher._engine_libraries(_engine(project), config.parent / "lib", told.append)
    assert supplied is not None, told
    variables.update(supplied)
    # And what lets a process the suite starts find the probe the weave calls (`dev07-1-4-sr7`).
    variables["DOTNET_STARTUP_HOOKS"] = dotnet_launcher._hooks(str(COLLECTOR))
    settings.write_text(
        "<RunSettings><RunConfiguration><EnvironmentVariables>"
        + "".join(f"<{k}>{v}</{k}>" for k, v in variables.items())
        + "</EnvironmentVariables></RunConfiguration>"
        "<InProcDataCollectionRunSettings><InProcDataCollectors>"
        '<InProcDataCollector friendlyName="plumb" uri="InProcDataCollector://plumbspec/1" '
        'assemblyQualifiedName="PlumbSpec.Collector, PlumbSpec.Adapter, Version=1.0.0.0, '
        f'Culture=neutral, PublicKeyToken=null" enabled="True" codebase="{COLLECTOR}">'
        f"<Configuration><Manifest>{work / 'manifest.json'}</Manifest><RunFile>{run_file}</RunFile>"
        f"<InstrumenterLog>{log}</InstrumenterLog></Configuration></InProcDataCollector>"
        "</InProcDataCollectors></InProcDataCollectionRunSettings></RunSettings>")
    done = subprocess.run(
        ["dotnet", "test", "--no-build", "--settings", str(settings),
         "--results-directory", str(work / "results"), *extra],
        cwd=project, capture_output=True, encoding="utf-8", errors="replace", timeout=600, env=_environment())
    _ran(done)
    report = work / "report.txt"
    facts = {}
    for line in (report.read_text().splitlines() if report.is_file() else []):
        if line.startswith("   "):
            fact, test = line.split(None, 1)
            facts[test.strip()] = fact
    return done, (log.read_text().splitlines() if log.is_file() else []), facts


@needs_engine_platform
def test_the_engine_loads_plumbs_instrumenter_into_the_testhost(instrumenter, tmp_path):
    """Point 1: loaded, initialised, and told of every module — inside the floor's testhost.

    The instrumenter's own runtime is NativeAOT's, inside a process running .NET 6; the suite's
    results must be the suite's, so the two runtimes sharing the process cost the tests nothing.
    """
    done, said, _ = _run(instrumenter, tmp_path)
    plain = subprocess.run(["dotnet", "test", "--no-build"], cwd=SAMPLE, capture_output=True,
                           encoding="utf-8", errors="replace", timeout=600, env=_environment())
    _ran(plain)
    def summary(out: str):
        counts = re.search(r"Failed:\s+\d+, Passed:\s+\d+, Skipped:\s+\d+, Total:\s+\d+", out)
        return counts.group(0) if counts else None
    assert summary(done.stdout) and summary(done.stdout) == summary(plain.stdout), (
        f"the suite under the engine must report what it reports without it: "
        f"{summary(done.stdout)!r} against {summary(plain.stdout)!r}")
    assert said[:2] == ["factory", "initialize"], f"the engine did not load and initialise it: {said}"
    shutdown = next((line for line in said if line.startswith("shutdown")), "")
    assert shutdown and int(shutdown.split("modules=")[1]) > 0, (
        f"it was never told of a module, so it could not instrument one: {said}")


@needs_engine_platform
def test_plumbs_instrumenter_and_microsofts_coverage_both_run(instrumenter, tmp_path):
    """Point 2, the one this route was chosen for: neither displaces the other (`sr12`).

    Coverage replaces the profiler variables with its own — the same engine — and loads its own
    instrumenter; plumb's is named by a variable of its own, which must survive that.
    """
    done, said, facts = _run(instrumenter, tmp_path, "--collect", "Code Coverage")
    assert "initialize" in said, (
        f"with coverage collected, plumb's instrumenter was not loaded: {said}")
    produced = list((tmp_path / "results").rglob("*.coverage"))
    assert produced and produced[0].stat().st_size > 0, (
        f"with plumb's instrumenter loaded, Microsoft's coverage produced nothing: {done.stdout[-2000:]}")
    # Both instrument the same methods; plumb's probes must still report through coverage's, and the
    # suite must still report what it reports unwoven. Measured: coverage rewrites the build's output
    # on disk for the length of its run, and a weave planned from the file before then pointed its
    # tokens at other members — eight tests failed that pass, and facts moved between tests.
    _assert_parity(facts, "with coverage")
    plain = subprocess.run(["dotnet", "test", "--no-build"], cwd=SAMPLE, capture_output=True,
                           encoding="utf-8", errors="replace", timeout=600, env=_environment())
    _ran(plain)
    counts = re.compile(r"Failed:\s+\d+, Passed:\s+\d+, Skipped:\s+\d+, Total:\s+\d+")
    assert counts.search(done.stdout).group(0) == counts.search(plain.stdout).group(0), (
        f"with coverage, the woven suite reports {counts.search(done.stdout).group(0)!r} where it "
        f"reports {counts.search(plain.stdout).group(0)!r} unwoven")


@pytest.fixture(scope="module")
def net10_sample(tmp_path_factory) -> Path:
    """The sample's suite at .NET 10 with a current test SDK — and so a newer engine — in a copy,
    because retargeting it in place would rewrite the floor sample's own restore."""
    root = tmp_path_factory.mktemp("net10")
    for part in ("sample/App", "sample/Child", "sample/Tests", "annotations"):
        shutil.copytree(REPO / "adapters" / "dotnet" / part, root / part,
                        ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(REPO / "adapters" / "dotnet" / "global.json", root / "global.json")
    project = root / "sample" / "Tests" / "Tests.csproj"
    project.write_text(project.read_text().replace("net6.0", "net10.0")
                       .replace('"17.8.0"', '"17.14.1"').replace('"2.8.2"', '"3.1.4"'))
    built = subprocess.run(["dotnet", "build", str(project.parent)], cwd=root, capture_output=True,
                           encoding="utf-8", errors="replace", timeout=600, env=_environment())
    assert built.returncode == 0, built.stdout[-3000:]
    return project.parent


def _assert_parity(facts: dict, where: str) -> None:
    expected = _expected()
    differ = {t: (expected.get(t), facts.get(t)) for t in set(expected) | set(facts)
              if expected.get(t) != facts.get(t)}
    assert not differ, f"{where}: facts differ from each test's shape:\n" + "\n".join(
        f"  {t}: expected {e!r}, said {g!r}" for t, (e, g) in sorted(differ.items()))


@needs_engine_platform
@pytest.mark.parametrize("runtime", ["net6.0", "net10.0"])
def test_the_whole_weave_as_the_runtime_compiles_gives_every_test_its_fact(
        instrumenter, net10_sample, tmp_path, runtime):
    """Point 3: every test of the reference suite reads the fact its shape produces, and the suite
    reports what it reports unwoven. Nothing is copied: what runs is what the build wrote."""
    project = SAMPLE if runtime == "net6.0" else net10_sample
    done, said, facts = _run(instrumenter, tmp_path, project=project)
    assert not [line for line in said if line.startswith(("left", "failed"))], said
    _assert_parity(facts, runtime)
    plain = subprocess.run(["dotnet", "test", "--no-build"], cwd=project, capture_output=True,
                           encoding="utf-8", errors="replace", timeout=600, env=_environment())
    _ran(plain)
    counts = re.compile(r"Failed:\s+\d+, Passed:\s+\d+, Skipped:\s+\d+, Total:\s+\d+")
    assert counts.search(done.stdout) and counts.search(done.stdout).group(0) == \
        counts.search(plain.stdout).group(0), "woven, the suite must report what it reports unwoven"
    runtimes = {c["observer"]["runtime"] for s in json.loads((tmp_path / "manifest.json").read_text())
                ["stories"].values() for c in s["citations"]}
    major = ".NET 6." if runtime == "net6.0" else ".NET 10."
    assert len(runtimes) == 1 and runtimes.pop().startswith(major), (
        f"{runtime}: the suite ran on another runtime than the one it targets")


@pytest.mark.skipif(shutil.which("dotnet") is None, reason="needs the .NET SDK")
@pytest.mark.parametrize("rid,library", [("linux-x64", "PlumbInstrumenter.so"),
                                         ("linux-musl-x64", "PlumbInstrumenter.so"),
                                         ("osx-x64", "PlumbInstrumenter.dylib"),
                                         ("win-x64", "PlumbInstrumenter.dll")])
def test_the_published_config_names_the_library_its_platform_builds(tmp_path, rid, library):
    """The engine loads the instrumenter by the module its config names, so a config naming a Linux
    library beside a Windows one loads nothing. Only the step that writes the config runs — nothing
    is compiled, and a platform's config can be checked from any other."""
    out = tmp_path / "publish"
    subprocess.run(
        ["dotnet", "msbuild", str(INSTRUMENTER / "PlumbInstrumenter.csproj"), "-nologo", "-v:q",
         "-t:PlumbInstrumenterConfig", f"-p:RuntimeIdentifier={rid}", f"-p:PublishDir={out}/"],
        check=True, env=_environment(), capture_output=True)
    written = (out / "PlumbInstrumenter.config").read_text()
    assert re.findall(r"<Module>(.*?)</Module>", written) == [library]
    assert "{6C1E2B0A-6F5D-4E4B-9C1D-5B1A7E3F2A10}" in written, "the rest of the config is the template's"


def test_every_builder_uses_one_sdk():
    """Every platform's instrumenter is published by its own builder, and the adapter is one release:
    the SDK is pinned exactly, never rolled forward to whatever a builder happens to have."""
    pinned = json.loads((REPO / "adapters" / "dotnet" / "global.json").read_text())["sdk"]
    assert pinned == {"version": "10.0.403", "rollForward": "disable"}
