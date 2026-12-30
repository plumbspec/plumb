"""The .NET launcher: run a project's tests under the .NET adapter, or read what they cite.

The adapter is a collector the SDK's test host loads, and an instrumentation engine that is a native
library: which one is needed depends on the platform, it is fetched and its signature checked, and the
runtime it will load into must be the one the tests were built for.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

from plumb import family, launch, release, runfile
from plumb.adapters.dotnet import mutation as dotnet_mutation
from plumb.config import Config, InvalidConfig
from plumb.core.manifest import Manifest
from plumb.launch import GROUNDING_LINE, LaunchFailed, NOTHING_INSTRUMENTED, PER_TEST, RUN_FILE, SUITE_TIMEOUT


def _cited_dotnet(config: Config, report: Callable[[str], None] | None) -> list[str]:
    built = _dotnet_tests(config)
    work = launch._scratch(config)
    work.mkdir(parents=True, exist_ok=True)
    (work / "cited.txt").unlink(missing_ok=True)
    collector, _ = _dotnet_adapter(_engine_platform().rid, lambda line: print(line, file=sys.stderr))
    done = subprocess.run(
        [shutil.which("dotnet") or "dotnet", collector, "cited", str(built),
         str(work / "cited.txt")],
        cwd=config.root, capture_output=True, encoding="utf-8", errors="replace", timeout=SUITE_TIMEOUT)
    if done.returncode != 0:
        print((done.stdout + done.stderr)[-3000:], file=sys.stderr)
        raise LaunchFailed(
            f"the .NET adapter could not read what the tests cite (exit {done.returncode})")
    return launch._read_cited(work / "cited.txt", ".NET", work)


def _run_tree(command: list[str], *, cwd: Path, stdout, timeout: float) -> int:
    """`subprocess.run`, except that what it stops on an interrupt or a timeout is the whole tree."""
    child = family.spawn(command, cwd=cwd, stdout=stdout, stderr=subprocess.STDOUT)
    try:
        return child.wait(timeout=timeout)
    except BaseException:
        family.stop_tree(child)
        child.wait()
        raise



# ---- .NET ---------------------------------------------------------------------------------

#: The collector VSTest loads into the testhost, by the name its own assembly declares. A string,
#: because VSTest matches it whole — a short name finds nothing and initialises nothing, silently.
DOTNET_COLLECTOR = "PlumbSpec.Collector, PlumbSpec.Adapter, Version=1.0.0.0, Culture=neutral, " \
                   "PublicKeyToken=null"


def _dotnet(config: Config, *, report: Callable[[str], None] | None,
            tests: bool = False, mutation: bool = False) -> tuple[Manifest, bool]:
    """The build's output, run by VSTest where the build wrote it, woven as the runtime compiles.

    **Woven in place, through the host the project already carries** (`dev07-1-3-sr11`, `sr12`).
    The runtime gives its code-rewriting hook to one profiler alone, and Microsoft's code coverage
    takes it through the CLR Instrumentation Engine, which every VSTest project restores. Plumb's
    instrumenter is loaded into that engine beside whatever else it hosts, so nothing the project
    runs is displaced and nothing is copied or written: the files that run are the files the build
    wrote, and a path a test takes from them reaches what it always reaches (`sr14`).

    **What to weave is declared, never tokens** (`sr03`, `sr16`). The adapter names the tests, the
    production assemblies, the entry points and the hand-off shims; the instrumenter reads each
    module's tokens as the runtime loads it, because another tool may rewrite the file first.

    **VSTest, not a framework.** The collector hears every test start and end from VSTest itself, so
    xUnit, NUnit and MSTest are one road, and the test SDK the project already references is all a
    run needs (`dev00-1-1-ur08`).
    """
    say = report or (lambda line: None)
    built = _dotnet_tests(config)
    if mutation and not config.entry_points:
        # REFUSED WHERE THE SCOPE CANNOT BE COLLECTED, rather than run over a scope of nothing (`dev07-2-1`): with no entry
        # point declared there is no window, every story reports `nothing to mutate`, and that reads as a finding about
        # the project when it is this tool having had nothing to look through.
        raise LaunchFailed(
            "mutation needs at least one declared entry point, and this project declares none.\n\n"
            "Chapter 4 mutates only the code your tests drove *through* an entry point — never the whole call tree, "
            "which pulls in every helper a test brushed past. Without one there is no scope to mutate, and a run "
            "would report every story clean without having looked.\n\n"
            "  Declare where the wired system begins:\n\n"
            "    entry_points = [\"MyApp.Service.Handle\"]")
    # Before anything is launched: a divergence found afterwards arrives as a test the build passes
    # failing inside the testhost, and reads as the project's defect (`dev07-1-1`).
    _runtime_parity(config, built, say)
    work = launch._scratch(config)
    manifest_path = work / "manifest.json"
    launch._clear_stale(manifest_path)
    for stale in ("report.txt", "instrumenter.log", "plan.tsv"):
        (work / stale).unlink(missing_ok=True)

    collector, variables, run_file, dotnet, log = _watched(config, built, work, say)
    if mutation and not variables:
        raise LaunchFailed(
            "mutation needs the CLR Instrumentation Engine, and this run could not load it, so nothing could be "
            "changed as the runtime compiles it and nothing could say which code a test drove. The lines above name "
            "why; a board without mutation runs on this machine and says what it could not observe.")
    settings = work / "plumb.runsettings"
    settings.write_text(_runsettings(collector, manifest_path, run_file, work / "results", log,
                                     variables))

    say(f"dotnet: {built.name}, where the build wrote it")
    # The collector is told how many tests there are, because the runner never tells it, and keeps
    # the run's position current beside the manifest (`dev07-1-5`). Cleared first, so a position
    # said here was produced by THIS run.
    progress = work / "progress.txt"
    progress.unlink(missing_ok=True)
    with run_file.open("a") as facts:
        facts.write(f"discovered\t{_discovered_dotnet(dotnet, built, config.root, work / 'listing.txt')}\n")
    stop, watcher = launch._heartbeat("suite", say, progress, label="dotnet")
    with (work / "run.out").open("w") as out:
        try:
            _run_tree([dotnet, "test", str(built), "--settings", str(settings)],
                      cwd=config.root, stdout=out, timeout=SUITE_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise LaunchFailed(f"the .NET suite did not finish in {SUITE_TIMEOUT}s — see "
                               f"{work / 'run.out'}") from None
        finally:
            stop.set()
            watcher.join(timeout=1)

    if not manifest_path.is_file():
        raise LaunchFailed(
            f"the .NET adapter produced no manifest at {manifest_path} — see {work / 'run.out'}")

    said = (work / "report.txt").read_text() if (work / "report.txt").is_file() else ""
    tally: dict[str, int] = {}
    for line in said.splitlines():
        grounding = PER_TEST.match(line)
        if grounding:
            tally[grounding.group(1)] = tally.get(grounding.group(1), 0) + 1
            if tests:
                say(f"dotnet: {line}")
        elif GROUNDING_LINE.match(line) or line.startswith("plumb: "):
            say(f"dotnet: {line}")
    if tally and not tests:
        say("dotnet: " + " · ".join(f"{count} {word}" for word, count in sorted(tally.items()))
            + "   (--tests names them)")

    reached = _instrumenter_said(log, say)
    mutating = _mutation_worker(config, built, work, collector, variables, run_file, dotnet) if mutation else None
    # Declared and not watched is a run that went blind, which is a different `not-checked` from
    # nobody having declared anything, and the reader's next move differs (`dev07-1-4-ur5`).
    blind = bool(config.entry_points or config.production) and not reached
    if blind:
        say(f"{NOTHING_INSTRUMENTED} — production or entry points are declared and the "
            "instrumenter met no production assembly, so no grounding was observed. Check that "
            "`production` names the production assemblies, by assembly name")
        launch._name_the_exact_patterns(config, say, adapter="dotnet", noun="assembly")
    manifest = Manifest.read(manifest_path)
    if mutating:
        # THE LONG PHASE, and so the one that most needs to say it is alive (`dev07-1-3`): a mutant is a test run, and one
        # that takes a minute is indistinguishable from a worker that has stopped.
        stop, watcher = launch._heartbeat("mutation", say, None, "mutants", label="dotnet")
        try:
            manifest = dotnet_mutation.fill(manifest, work, mutating[0], config.root, say, probe=mutating[1])
        finally:
            stop.set()
            watcher.join(timeout=1)
    return manifest, blind


def _mutation_worker(config: Config, built: Path, work: Path, collector: str, variables: dict[str, str], run_file: Path,
                     dotnet: str) -> tuple[tuple, tuple]:
    """The worker mutation's trials go through, and the command that times what a trial pays before a test runs (`dev07-2-3`).

    A trial is one run of the same suite, woven the same way, in a folder of its own so it never overwrites what the
    board is made from, with one more variable: where the instrumenter finds the mutant to apply as the runtime compiles
    a method. The worker is told where those files are and how to run the tests, and adds the filter that picks the tests
    it was asked for.
    """
    trial = work / "trial"
    shutil.rmtree(trial, ignore_errors=True)
    trial.mkdir(parents=True)
    mutant, progress, log = trial / "mutant.tsv", trial / "progress.tsv", trial / "instrumenter.log"
    settings = trial / "plumb.runsettings"
    settings.write_text(_runsettings(collector, trial / "manifest.json", run_file, trial / "results", log,
                                     {**variables, "PLUMB_MUTANT": str(mutant), "PLUMB_INSTRUMENTER_LOG": str(log)},
                                     progress=progress))
    run = [dotnet, "test", str(built), "--settings", str(settings)]
    facts = [("output", built.parent), ("mutant", mutant), ("progress", progress), ("log", trial / "run.out"),
             ("instrumenter", log), ("cwd", config.root.resolve()), *(("production", pattern) for pattern in config.production),
             *(("run", argument) for argument in run)]
    (trial / "worker.tsv").write_text("".join(f"{key}\t{value}\n" for key, value in facts), encoding="utf-8")
    return ((dotnet, collector, "mutation-worker", str(trial / "worker.tsv")),
            (*run, "--filter", "FullyQualifiedName=plumb.none.such.test"))


def _watched(config: Config, built: Path, work: Path, say: Callable[[str], None]) -> tuple[str, dict[str, str], Path, str, Path]:
    """What a run of the tests needs to be watched: the collector, the variables that load the engine with plumb's
    instrumenter in it (none, where it cannot be loaded here and the suite runs unobserved), the run file, `dotnet`, and the
    instrumenter's log."""
    where = _engine_platform()
    # Said whatever the caller listens to: which verification ran is never silent, and a session
    # that hears nothing else still hears this (`dev00-1-1-nfr1`).
    collector, instrumenter = _dotnet_adapter(where.rid, lambda line: print(line, file=sys.stderr))
    engine = _engine(built, where)

    run_file = runfile.write(config, work / RUN_FILE)
    dotnet = shutil.which("dotnet") or "dotnet"
    log = work / "instrumenter.log"
    variables = _profiler_variables(engine, instrumenter, where, work / "plan.tsv", log, say)
    if variables:
        variables["DOTNET_STARTUP_HOOKS"] = _hooks(collector)
    if variables:
        planned = subprocess.run(
            [dotnet, collector, "plan", str(built.parent), built.name, str(run_file),
             str(work / "plan.tsv")], capture_output=True, encoding="utf-8", errors="replace",
            timeout=SUITE_TIMEOUT)
        if planned.returncode != 0 or not (work / "plan.tsv").is_file():
            # An instrument failure costs the wiring fact and never the run (`dev07-1-3-nfr2`).
            say(f"dotnet: the weave could not be declared, and the suite runs unobserved: "
                f"{(planned.stderr or planned.stdout).strip()[-500:]}")
            variables = {}
    return collector, variables, run_file, dotnet, log


def _discovered_dotnet(dotnet: str, built: Path, cwd: Path, listing: Path) -> int:
    """How many tests the runner will find in a built test assembly, or none where it cannot say.

    Asked of the runner itself (`--list-tests`) because the count a position is read against is
    the runner's, theory rows included — and without the weave, which is not needed to count and
    would be paid for twice. A discovery that fails costs the denominator and never the run: the
    position is then said as a count with no total.
    """
    try:
        # Stopped as a tree, like the run it precedes: an interrupt that lands here must not leave
        # a testhost behind, and the discovery is a `dotnet test` that starts one.
        with listing.open("w") as out:
            code = _run_tree([dotnet, "test", str(built), "--list-tests"], cwd=cwd, stdout=out,
                             timeout=SUITE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return 0
    if code != 0:
        return 0
    lines = listing.read_text(errors="replace").splitlines()
    for number, line in enumerate(lines):
        if "The following Tests are available" in line:
            return sum(1 for one in lines[number + 1:] if one.startswith("    ") and one.strip())
    return 0


#: The CLR Instrumentation Engine's class id, as the profiler variables name it.
ENGINE_CLASS = "{324F817A-7420-4E6D-B3C1-143FBED6D855}"


class _Platform:
    """Where the engine is in its package, and which instrumenter this platform loads."""

    def __init__(self, rid: str, engine: str, bits: str):
        self.rid, self.engine, self.bits = rid, engine, bits


def _engine_platform() -> "_Platform":
    """This machine, as the engine is shipped for it — or refused by name (`dev07-1-3-sr15`).

    The engine ships with `Microsoft.CodeCoverage` for Windows x86, x64 and arm64, Linux x64 (glibc
    and musl) and macOS x64, and for nothing else — measured in 17.8 and 17.14.1. A platform it is
    not shipped for cannot be woven at all, and a run there would report a project as untested
    when it was never looked at, so it is refused before anything is launched, as machinery the
    tool cannot supply is (`dev00-1-1-ur07`).
    """
    import platform

    system = platform.system()
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64",
            "i386": "x86", "i686": "x86", "x86": "x86"}.get(platform.machine().lower(),
                                                              platform.machine().lower())
    if system == "Linux" and arch == "x64":
        musl = any(Path("/lib").glob("ld-musl-*"))
        return _Platform("linux-musl-x64" if musl else "linux-x64",
                         f"{'alpine' if musl else 'ubuntu'}/x64/libInstrumentationEngine.so", "64")
    if system == "Darwin" and arch == "x64":
        return _Platform("osx-x64", "macos/x64/libInstrumentationEngine.dylib", "64")
    if system == "Windows" and arch in ("x64", "x86", "arm64"):
        return _Platform(f"win-{arch}", f"{arch}/MicrosoftInstrumentationEngine_{arch}.dll",
                         "32" if arch == "x86" else "64")
    named = {"Linux": "linux", "Darwin": "osx", "Windows": "win"}.get(system, system.lower())
    raise LaunchFailed(
        f"the .NET adapter observes a run through Microsoft's CLR Instrumentation Engine, which "
        f"your test SDK carries, and Microsoft ships no build of it for {named}-{arch} — so there "
        "is nothing on this machine to weave through, and a board here would report your "
        "tests as unobserved when they were never looked at.\n\n"
        "  Board the project on an x64 machine or runner; the engine ships for Windows, Linux and "
        "macOS on x64, and for Windows on arm64.")


def _engine(built: Path, where: "_Platform") -> Path:
    """The engine the test project restored with its test SDK — never one this tool brings
    (`dev00-1-1-ur08`). Searched for, because the package moved it between versions."""
    import json

    project = _test_project(built)
    assets_file = project / "obj" / "project.assets.json" if project else None
    if assets_file is None or not assets_file.is_file():
        raise LaunchFailed(
            f"the test project's restore is not where its output says it is ({built}), so the "
            "CLR Instrumentation Engine it restored cannot be found. Rebuild the test project.")
    assets = json.loads(assets_file.read_text())
    root = Path(assets.get("project", {}).get("restore", {}).get("packagesPath", ""))
    versions = [name.split("/")[1] for name in assets.get("libraries", {})
                if name.lower().startswith("microsoft.codecoverage/")]
    found = sorted(p for v in versions
                   for p in (root / "microsoft.codecoverage" / v).rglob(where.engine.split("/")[-1])
                   if p.as_posix().endswith(where.engine))
    if not found:
        raise LaunchFailed(
            "the test project did not restore Microsoft.CodeCoverage, which carries the CLR "
            "Instrumentation Engine the .NET adapter weaves through. Microsoft.NET.Test.Sdk brings "
            "it; reference that, or Microsoft.CodeCoverage, and restore.")
    return found[0]


def _profiler_variables(engine: Path, instrumenter: Path, where: "_Platform", plan: Path,
                        log: Path, say: Callable[[str], None]) -> dict[str, str]:
    """What the testhost is given to load the engine with plumb's instrumenter in it.

    **A profiler already set in this environment is never displaced** (`dev07-1-3-sr12`). If it is
    the engine, it is joined; if it is anything else, the suite runs as it would have, unobserved,
    and says why — the wiring fact is lost and the run is not (`dev07-1-3-nfr2`).
    """
    for prefix in ("CORECLR", "DOTNET"):
        enabled = os.environ.get(f"{prefix}_ENABLE_PROFILING") == "1"
        current = os.environ.get(f"{prefix}_PROFILER", "")
        if enabled and current and current.upper() != ENGINE_CLASS:
            say(f"dotnet: a profiler is already configured in this environment ({prefix}_PROFILER="
                f"{current}), and it is not displaced — grounding is not observed this run")
            return {}
    supplied = _engine_libraries(engine, instrumenter.parent / "lib", say)
    if supplied is None:
        return {}
    return {
        **supplied,
        "CORECLR_ENABLE_PROFILING": "1",
        "CORECLR_PROFILER": ENGINE_CLASS,
        "CORECLR_PROFILER_PATH": str(engine),
        f"MicrosoftInstrumentationEngine_ConfigPath{where.bits}_Plumb":
            str(instrumenter.with_name("PlumbInstrumenter.config")),
        # The engine checks an instrumenter's signature on Windows; Microsoft's coverage turns that
        # off for its own, and plumb's is not signed.
        "MicrosoftInstrumentationEngine_DisableCodeSignatureValidation": "1",
        "PLUMB_PLAN": str(plan),
        "PLUMB_INSTRUMENTER_LOG": str(log),
    }


def _engine_libraries(engine: Path, carried: Path,
                      say: Callable[[str], None]) -> dict[str, str] | None:
    """What the testhost needs to load the engine on this machine, or ``None`` when it cannot be
    loaded here at all (`dev07-1-3-sr17`).

    The runtime skips a profiler it cannot load without a word to anybody, so a library the engine
    needs and this machine lacks would otherwise cost the whole observation silently. Microsoft's
    engine links ``libxml2.so.2`` in every Microsoft.CodeCoverage through 18.11.1, and Ubuntu 26.04
    ships only ``libxml2.so.16``. What the engine needs is read from the engine, so a release that
    needs something else is met the same way. A library the adapter carries is handed to the test
    run alone, ahead of the run's own library path; anything else is named, and the suite runs
    unobserved rather than not at all (`nfr2`).
    """
    missing = [name for name in _needed(engine) if not _loadable(name)]
    if not missing:
        return {}
    lacking = [name for name in missing if not (carried / name).is_file()]
    if lacking:
        say(f"dotnet: the CLR Instrumentation Engine your test SDK restored needs "
            f"{', '.join(lacking)}, which this machine cannot load and the adapter does not carry "
            f"— the suite runs unobserved. Install it, or move Microsoft.NET.Test.Sdk to a release "
            f"whose engine does not need it")
        return None
    say(f"dotnet: this machine cannot load {', '.join(missing)}, which the CLR Instrumentation "
        f"Engine needs — the copy the adapter carries is given to the test run")
    path = os.environ.get("LD_LIBRARY_PATH", "")
    return {"LD_LIBRARY_PATH": os.pathsep.join(filter(None, (str(carried), path)))}


def _needed(library: Path) -> list[str]:
    """The shared libraries an ELF file names as needed, in its own order — nothing for a file that
    is not one, so the check never stands between a run and its suite."""
    import struct

    try:
        data = library.read_bytes()
    except OSError:
        return []
    if data[:4] != b"\x7fELF" or len(data) < 64 or data[4] != 2 or data[5] != 1:
        return []  # only 64-bit little-endian: every platform the engine ships an ELF for
    try:
        shoff, = struct.unpack_from("<Q", data, 0x28)
        shentsize, shnum = struct.unpack_from("<HH", data, 0x3A)
        sections = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize)
                    for i in range(shnum)]
        dynamic = next((s for s in sections if s[1] == 6), None)  # SHT_DYNAMIC
        if dynamic is None:
            return []
        strings = sections[dynamic[6]]  # sh_link: the string table its names are in
        names = []
        for at in range(dynamic[4], dynamic[4] + dynamic[5], 16):
            tag, value = struct.unpack_from("<qQ", data, at)
            if tag == 0:
                break
            if tag == 1:  # DT_NEEDED
                start = strings[4] + value
                names.append(data[start:data.index(b"\0", start)].decode())
        return names
    except (struct.error, ValueError, IndexError):
        return []


def _loadable(name: str) -> bool:
    """Whether this machine's loader finds and loads a library by the name the engine asks for."""
    import ctypes

    try:
        ctypes.CDLL(name)
        return True
    except OSError:
        return False


def _instrumenter_said(log: Path, say: Callable[[str], None]) -> bool:
    """What the instrumenter reported, relayed, and whether it met a production assembly.

    A method left as compiled is named, never hidden (`dev07-1-3-nfr3`)."""
    if not log.is_file():
        return False
    reached = False
    for line in log.read_text().splitlines():
        kind, *fields = line.split("\t")
        if kind == "planned" and len(fields) >= 2:
            reached = reached or fields[1] == "production"
            say(f"dotnet: woven {Path(fields[0]).name} as the runtime loaded it ({fields[1]})")
        elif kind == "left" and fields:
            say(f"dotnet: left as compiled — {': '.join(fields)}")
        elif kind in ("unread", "failed") and fields:
            say(f"dotnet: the instrumenter could not weave — {': '.join(fields)}")
    return reached


def _dotnet_tests(config: Config) -> Path:
    """The built test assembly `[dotnet] tests` names, refused by name when it is not there."""
    tests = config.options.get("tests")
    if not isinstance(tests, str) or not tests:
        raise InvalidConfig("plumb.toml: [dotnet] needs `tests` — the test project's built "
                            "assembly, as `dotnet build` leaves it, e.g. "
                            '"tests/bin/Debug/net8.0/MyApp.Tests.dll"')
    built = (config.root / tests).resolve()
    if not built.is_file():
        raise InvalidConfig(f"plumb.toml: [dotnet] `tests` names {built}, which does not exist — "
                            "the project has not been built yet, or the path is wrong")
    return built


def _runtime_parity(config: Config, built: Path, say: Callable[[str], None]) -> None:
    """Refuse to observe a run the build would not perform (``dev07-1-1``).

    The runtime is borrowed rather than reconstructed (`dev07-1-1-sr1`): the SDK writes the test
    project's runtime into its output as ``<tests>.deps.json``, the host loads exactly what that
    file declares, and the run uses it where the build wrote it. So the two questions left are the
    ones the build's own declaration can answer:

    **Is everything it declares there?** An assembly ``deps.json`` names that is in neither the
    output nor a probing path the build declared fails the run inside the testhost (`ur2`).

    **Is each project it references the latest build of itself?** `dotnet test` builds first, so it
    runs what the compiler last wrote. Plumb builds nothing, so a referenced project rebuilt after
    the test project — `dotnet build` of one project, or an IDE building only what changed — leaves
    the test output holding an older build of it, and the board would report code that is no
    longer the project's. That is the Maven case `_classpath_parity` describes, in .NET's form,
    and it is said as what answered instead (`sr4`).

    Order is not asked (`sr2`): the host's assembly list is keyed by name, not position. Nothing
    can be wider than the build's run (`ur3`), because the host loads what ``deps.json`` declares
    and nothing else.
    """
    import json

    if not config.options.get("check_runtime", True):
        say("dotnet: runtime parity not checked — [dotnet] check_runtime = false")
        return
    declared = built.with_name(built.stem + ".deps.json")
    if not declared.is_file():
        return  # no runtime declared by the build; nothing to hold this to (`sr5`)
    deps = json.loads(declared.read_text())
    probing = _probing_paths(built)
    target = deps.get("targets", {}).get(deps.get("runtimeTarget", {}).get("name", ""), {})
    missing = []
    for library, assets in sorted(target.items()):
        described = deps.get("libraries", {}).get(library, {})
        for asset in assets.get("runtime", {}):
            if (built.parent / Path(asset).name).is_file():
                continue
            if described.get("type") == "package" and any(
                    (root / described.get("path", "") / asset).is_file() for root in probing):
                continue
            missing.append(f"{Path(asset).name} ({library.replace('/', ' ')})")

    project, stale = _test_project(built), []
    if project is not None:
        for name, compiled, copied in _references(project, built):
            if copied.read_bytes() != compiled.read_bytes() and \
                    compiled.stat().st_mtime > copied.stat().st_mtime:
                stale.append(f"{copied.name} — answered by an older build of {name} than "
                             f"{name}'s own, at {compiled}")

    if not missing and not stale:
        say("dotnet: runtime parity ok — every assembly this build's runtime declares is in its "
            "output, and each project it references is its latest build")
        return
    rebuild = (f"dotnet build {project}" if project is not None
               else "dotnet build <the test project>")
    raise LaunchFailed(
        "the runtime Plumb would observe is not the one your build runs on, and observing it "
        "would charge your project with failures your build does not have.\n\n"
        + ("  This build's runtime declares these, and they are not in its output:\n    "
           + "\n    ".join(missing) + "\n\n" if missing else "")
        + ("  These are not the latest build of the project they come from:\n    "
           + "\n    ".join(stale) + "\n\n" if stale else "")
        + "  Rebuild the test project, and its output is the build's whole runtime again:\n\n"
        f"    {rebuild}\n\n"
        "  If this is wrong for your project, turn it off with `check_runtime = false` under "
        "[dotnet] — and read the board knowing the run behind it is not the run your build "
        "performs.")


def _probing_paths(built: Path) -> list[Path]:
    """Where the host also looks for a package's assemblies: the build's own
    ``runtimeconfig.dev.json``, which an SDK writes when it leaves packages in the NuGet cache."""
    import json

    dev = built.with_name(built.stem + ".runtimeconfig.dev.json")
    if not dev.is_file():
        return []
    paths = json.loads(dev.read_text()).get("runtimeOptions", {}).get("additionalProbingPaths", [])
    return [Path(p.replace("|arch|", "x64").replace("|tfm|", "")) for p in paths]


def _test_project(built: Path) -> Path | None:
    """The test project's directory: the nearest above its output holding its restore."""
    for parent in built.parents:
        if (parent / "obj" / "project.assets.json").is_file():
            return parent
    return None


def _references(project: Path, built: Path):
    """Each project the tests reference, as ``(name, compiled, copied)``: what its compiler last
    wrote, and the copy of it in the test output. A reference whose compiler output cannot be
    found is not asked about — absent, never reported as current."""
    import json

    assets = json.loads((project / "obj" / "project.assets.json").read_text())
    for library, described in sorted(assets.get("libraries", {}).items()):
        if described.get("type") != "project" or "path" not in described:
            continue
        name = library.split("/")[0]
        referenced = (project / described["path"]).resolve().parent
        copied = built.parent / f"{name}.dll"
        compiled = [c for pattern in (f"*/*/{name}.dll", f"*/*/*/{name}.dll")
                    for c in (referenced / "obj").glob(pattern)
                    if c.parent.name not in ("ref", "refint")]
        if copied.is_file() and compiled:
            yield name, max(compiled, key=lambda c: c.stat().st_mtime), copied


def _hooks(collector: str) -> str:
    """The startup hooks a process the run starts is given: the adopter's own first, then the adapter.

    Woven code calls into the adapter, and a process that is not the testhost has no other way to find it. The program a
    test starts as a scheduler or a shell would died on a missing assembly at the first entry point it reached
    (`dev07-1-4-sr7`). A startup hook is the runtime's own channel for loading an assembly into a process before its code
    runs, taken from an environment variable every process inherits.
    """
    held = [one for one in os.environ.get("DOTNET_STARTUP_HOOKS", "").split(os.pathsep) if one]
    return os.pathsep.join([*held, collector] if collector not in held else held)


def _runsettings(collector: str, manifest: Path, run_file: Path, results: Path, log: Path,
                 variables: dict[str, str], progress: Path | None = None) -> str:
    """The run settings: the collector and where the run's files are, and the testhost's variables
    that load the engine. ``progress`` is where a mutation trial is watched from: each test's start and end."""
    from xml.sax.saxutils import quoteattr, escape

    environment = "".join(f"<{name}>{escape(value)}</{name}>" for name, value in variables.items())
    return (
        "<RunSettings>\n"
        f"  <RunConfiguration><ResultsDirectory>{escape(str(results))}</ResultsDirectory>"
        f"<EnvironmentVariables>{environment}</EnvironmentVariables></RunConfiguration>\n"
        "  <InProcDataCollectionRunSettings><InProcDataCollectors>\n"
        '    <InProcDataCollector friendlyName="plumb" uri="InProcDataCollector://plumbspec/1" '
        f"assemblyQualifiedName={quoteattr(DOTNET_COLLECTOR)} enabled=\"True\" "
        f"codebase={quoteattr(collector)}>\n"
        f"      <Configuration><Manifest>{escape(str(manifest))}</Manifest>"
        f"<RunFile>{escape(str(run_file))}</RunFile>"
        f"<InstrumenterLog>{escape(str(log))}</InstrumenterLog>"
        + (f"<TrialProgress>{escape(str(progress))}</TrialProgress>" if progress else "")
        + "</Configuration>\n"
        "    </InProcDataCollector>\n"
        "  </InProcDataCollectors></InProcDataCollectionRunSettings>\n"
        "</RunSettings>\n")


def _archive() -> Path | None:
    """The artifact this tool is running from, or nothing in a checkout."""
    return next((parent for parent in Path(launch.__file__).resolve().parents if parent.is_file()), None)


#: What the .NET adapter's managed half ships as: the collector, probe and planner in one assembly,
#: and the runtime config `dotnet` needs to run its planner.
DOTNET_ADAPTER = ("PlumbSpec.Adapter.dll", "PlumbSpec.Adapter.runtimeconfig.json")

#: The primary key releases are signed by — the one `docs/installing.md` publishes and the installer
#: pins. The primary and not a signing subkey, because subkeys are meant to rotate.
RELEASE_KEY = "208BC1279656FEEA7C2F9A1D830604D51CA7D4FB"


#: What each platform's zip carries for the engine to load where the machine has none
#: (`dev07-1-3-sr17`): libxml2 2.13, the last release with the soname the engine links, built
#: against glibc 2.17, with the notice its licence asks to travel with it.
ENGINE_LIBRARIES = {"linux-x64": ("libxml2.so.2", "libxml2.Copyright")}


def _instrumenter_files(rid: str) -> tuple[str, str]:
    """The instrumenter's native library for a platform, and the config the engine finds it by."""
    library = {"linux": ".so", "osx": ".dylib", "win": ".dll"}[rid.split("-")[0]]
    return f"PlumbInstrumenter{library}", "PlumbInstrumenter.config"


def _dotnet_adapter(rid: str, say: Callable[[str], None]) -> tuple[str, Path]:
    """The .NET collector and this platform's instrumenter, each beside what it is read with.

    A checkout keeps them where `dotnet build` and `dotnet publish` leave them. An install fetches
    them on first use: the release publishes them beside the artifact, one zip per platform
    (`dev00-1-1-sr5`).
    """
    library, config = _instrumenter_files(rid)
    if _archive() is not None:
        folder = _fetched_dotnet(rid, say)
        return str(folder / DOTNET_ADAPTER[0]), folder / "instrumenter" / rid / library
    build = Path(launch.__file__).resolve().parents[2] / "adapters" / "dotnet" / "build"
    # The tool's own install is the fault, so it is named as that (`dev00-1-1-ur07`).
    if not (build / DOTNET_ADAPTER[0]).is_file():
        raise LaunchFailed(
            "the .NET adapter's collector is not built in this checkout. "
            "Build it with `dotnet build adapters/dotnet/adapter`")
    instrumenter = build / "instrumenter" / rid
    if not ((instrumenter / library).is_file() and (instrumenter / config).is_file()):
        raise LaunchFailed(
            f"the .NET adapter's instrumenter for {rid} is not built in this checkout. Publish it "
            f"with `dotnet publish adapters/dotnet/instrumenter -r {rid} -c Release -o "
            f"adapters/dotnet/build/instrumenter/{rid}`")
    return str(build / DOTNET_ADAPTER[0]), instrumenter / library


def _fetched_dotnet(rid: str, say: Callable[[str], None]) -> Path:
    """This platform's .NET adapter, unpacked to a cache keyed by version — fetched from beside the
    artifact the first time, and verified as the installer verifies the artifact (`dev00-1-1-sr5`).

    Keyed by version, as the jars are, because an upgrade that keeps running the previous adapter
    gives a wrong answer rather than a stale one. Every file arrives whole by a rename, so a file in
    the cache is a file that was verified; one missing is fetched again, because half a pair is as
    broken as none — the runtime loads the collector beside its runtime config, and the engine
    loads the instrumenter by the path its config names relative to itself.

    What is fetched, checked and unpacked is :mod:`plumb.release`'s; what is said when it cannot be is this
    adapter's, because a person is told which adapter and how to put it where it is looked for.
    """
    from plumb import __version__

    library, config = _instrumenter_files(rid)
    members = (*DOTNET_ADAPTER, f"instrumenter/{rid}/{library}", f"instrumenter/{rid}/{config}",
               *(f"instrumenter/{rid}/lib/{name}" for name in ENGINE_LIBRARIES.get(rid, ())))
    cached = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "plumb" / __version__ / "dotnet"
    if all((cached / member).is_file() for member in members):
        return cached

    base = f"{os.environ.get('PLUMB_BASE_URL', 'https://plumb.plumbspec.org').rstrip('/')}/{__version__}"
    name = f"plumb-dotnet-{rid}.zip"
    try:
        fetched = release.Release(release.Source(base), release.Gpg(RELEASE_KEY)).fetch(name)
        release.unpack(fetched.data, members, cached)
    except release.Unreachable as unreachable:
        raise LaunchFailed(
            f"the .NET adapter is not unpacked for this installation yet, and {unreachable}. "
            f"Download {base}/{name}, check it against {base}/SHA256SUMS, and unpack it into {cached}") from None
    except release.NotPublished as unbuilt:
        built = sorted(n[len("plumb-dotnet-"):-len(".zip")] for n in unbuilt.published
                       if n.startswith("plumb-dotnet-") and n.endswith(".zip"))
        raise LaunchFailed(
            f"plumb {__version__}'s .NET adapter is not built for {rid} yet — it is built for "
            f"{', '.join(built) or 'no platform'} (`dev00-1-1-sr6`)") from None
    except release.Lacking as lacking:
        raise LaunchFailed(f"{base}/{name} {lacking}") from None
    except release.Refused as refused:
        raise LaunchFailed(str(refused)) from None
    say(f"plumb: fetched {name} for {__version__} — checksum ok, {fetched.signature}")
    return cached


# ---- the contract every launcher keeps (`plumb.launchers`) ---------------------------------------------


def produce(config: Config, *, pytest_args, mutation: bool, report, tests: bool) -> tuple[Manifest, bool]:
    """This project's manifest from running its tests, and whether its observation failed doing so
    (`dev07-1-3`). ``pytest_args`` is Python's."""
    return _dotnet(config, report=report, tests=tests, mutation=mutation)


def cited(config: Config, *, pytest_args, report) -> list[str]:
    """The subjects this project's tests cite, read and not run (`dev07-3-1-ur16`)."""
    return _cited_dotnet(config, report)
