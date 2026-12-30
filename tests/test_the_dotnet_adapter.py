"""The third runtime, exercised — .NET at its floor, through VSTest (`dev07-3-3`, `dev07-1-3`).

**A prototype that is a test.** What runs is the whole road an adopter takes: their build has already
happened, and `plumb board` runs VSTest over the test project's output where the build wrote it, with
plumb's instrumenter loaded into the CLR Instrumentation Engine the project restored and plumb's
in-process collector writing the manifest. One collector serves xUnit, NUnit and MSTest, because it
hears each test start and end from VSTest rather than from any one framework.

**The weave** (`dev07-1-3-sr11`, `sr12`, `sr13`), carried out as the runtime compiles, puts a probe
at the top of every production method,
wraps each declared entry point so its window closes on every way out, and opens each test's window
in the test's own code — VSTest reports a test from another thread than the one running it, and
xUnit runs test classes at once. Hand-offs are retargeted to shims that carry the window, and each
async step says whose flow it resumes, so a door entered by work sent elsewhere is the test's all
the same (`dev07-1-4-ur9`), and work awaited stays the test's own. A read of the artifact is seen where the test makes it, from a fixed list of ways to read a
file or a type's members (`dev07-1-3-sr19`), so a test that reads it and runs none of it reads `inert`, and one that reads
it where the adapter is not looking reads `untouched` (`dev07-1-3-u12`).

The sample targets `net6.0`, so its testhost runs on the floor runtime (`dev07-1-1-ur1`) whatever
SDK built it — the floor is held by running there, not by reading a version.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from plumb.launchers import dotnet as dotnet_launcher

REPO = Path(__file__).resolve().parent.parent
DOTNET = REPO / "adapters" / "dotnet"
COLLECTOR = DOTNET / "build" / "PlumbSpec.Adapter.dll"
SAMPLE_OUTPUT = DOTNET / "sample" / "Tests" / "bin" / "Debug" / "net6.0"


def _here():
    """This machine as the engine is shipped for it, or nothing where it is not (`dev07-1-3-sr15`).

    The instrumenter is native and published once per platform, so which one these tests look for
    is the running platform's and is asked of the launcher that picks it at run time — a second
    spelling here is how a Windows host came to look for a Linux library and skip every test.
    """
    from plumb import launch
    from plumb.launch import LaunchFailed

    try:
        return dotnet_launcher._engine_platform().rid, dotnet_launcher._instrumenter_files(dotnet_launcher._engine_platform().rid)[0]
    except LaunchFailed:
        return None, None


RID, LIBRARY = _here()
INSTRUMENTER = DOTNET / "build" / "instrumenter" / (RID or "unsupported") / (LIBRARY or "none")

#: A skip is not a pass, and says what is missing and how to supply it for *this* platform. It is
#: never silent about a platform the engine is not shipped for, and never reads as having run.
needs_dotnet = pytest.mark.skipif(
    shutil.which("dotnet") is None or RID is None or not COLLECTOR.is_file()
    or not INSTRUMENTER.is_file(),
    reason="no dotnet on PATH, or the .NET adapter is not built for "
           f"{RID or 'this platform (the engine is not shipped for it)'}: "
           "`dotnet build adapters/dotnet/adapter` and `dotnet publish adapters/dotnet/instrumenter "
           f"-r {RID or '<rid>'} -c Release -o adapters/dotnet/build/instrumenter/{RID or '<rid>'}`")


def _environment() -> dict:
    """The run's environment, with the SDK's root named.

    An apphost — and VSTest's testhost is one — finds the runtime through `DOTNET_ROOT` when the SDK
    is not installed system-wide, and a shell that never sourced the workspace's profile has it
    unset. Derived from the `dotnet` on PATH rather than typed here.
    """
    env = {**os.environ, "PYTHONPATH": str(REPO / "src"),
           "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"}
    if not env.get("DOTNET_ROOT") and shutil.which("dotnet"):
        env["DOTNET_ROOT"] = str(Path(shutil.which("dotnet")).resolve().parent)
    return env


def _tree_digest(root: Path) -> str:
    """Every file under `root`, by path, size and content — what "never written to" is held to."""
    digest = hashlib.blake2b(digest_size=16)
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _board(project: Path, build: Path) -> dict:
    """One board over a .NET project, after its own build.

    The project is built here because building is the adopter's step and never plumb's: the board
    reads what `dotnet build` left, as it would in their repository.
    """
    # From the project, so its `global.json` picks the SDK: a build under one SDK and a `dotnet
    # test` under another is a run VSTest cannot start.
    built = subprocess.run(["dotnet", "build", str(build)], cwd=project,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=600, env=_environment())
    assert built.returncode == 0, built.stdout[-3000:]

    sys.path.insert(0, str(REPO / "src"))
    from plumb.config import Config
    from plumb.launch import _latest

    # A subprocess with a timeout: a testhost that never exits is a hang, and a test calling the
    # launcher in-process would hang with it and report nothing.
    done = subprocess.run(
        [sys.executable, "-m", "plumb.cli", "board", "--json", "--tests", "--project", str(project)],
        capture_output=True, encoding="utf-8", errors="replace", cwd=REPO, timeout=900, env=_environment())
    # Each run has a directory of its own, so there is no stale manifest to clear beforehand, and
    # the one that matters is the last run's (`dev07-3-2-sr3`).
    ran = _latest(Config.find(project))
    return {"done": done, "manifest": (ran or Path("/nonexistent")) / "manifest.json"}


@pytest.fixture(scope="module")
def board():
    """One board over the reference .NET project, shared by the tests below, with its build
    output's digest taken either side of it."""
    subprocess.run(["dotnet", "build", str(DOTNET / "sample" / "Tests")], cwd=DOTNET,
                   capture_output=True, timeout=600, env=_environment())
    before = _tree_digest(DOTNET / "sample")
    ran = _board(DOTNET, DOTNET / "sample" / "Tests")
    return {**ran, "before": before, "after": _tree_digest(DOTNET / "sample")}


def _written(board) -> dict:
    assert board["done"].returncode == 0, board["done"].stderr[-3000:]
    assert board["manifest"].is_file(), (
        f"the run wrote no manifest at all: {board['done'].stderr[-3000:]}")
    return json.loads(board["manifest"].read_text())


@needs_dotnet
@pytest.mark.proves("dev07-1-3", depth="smoke")
def test_the_dotnet_adapter_runs_a_suite_and_reports_what_the_runner_said(board):
    """The general corrective, as the JVM's: a test that fails when .NET is broken.

    Asserting a manifest exists is what a broken adapter can pass — the JVM one once wrote an empty
    one while hanging. What is asserted is what only a collector that heard every test can know.
    """
    written = _written(board)
    stories = written["stories"]
    results = {sid: [c["result"] for c in s["citations"]] for sid, s in stories.items()}

    assert results.get("CM-101") == ["passed"], results
    # `Skip` is xUnit's "specified, not built" — pytest's skip and JUnit's abort in another spelling.
    assert results.get("CM-104") == ["skipped"], results
    assert results.get("CM-105") == ["failed"], (
        f"a claimed-done story that broke must read as broken, not vanish: {results}")
    # One test citing two stories is two citations, each at its own depth.
    assert results.get("CM-102") == ["passed"] and results.get("CM-103") == ["passed"], results
    depths = {sid: s["citations"][0]["depth"] for sid, s in stories.items()}
    assert depths["CM-102"] == "unit" and depths["CM-103"] == "component", depths
    assert stories["CM-101"]["citations"][0]["ref"] == "JIRA-4412", (
        "the consumer's own key is carried through untouched (`dev07-3-1`)")

    # Woven code answers as built: every shape of entry point, and the one that throws.
    assert results.get("APP-6") == ["passed"] and results.get("APP-7") == ["passed"], (
        f"a woven entry point no longer answers as it was built — the weave changed the program: "
        f"{results}")

    # Work handed off through a shim does what it did unwoven: each of those tests checks its answer.
    handed = {"APP-2", "APP-8", "DIS-1", "DIS-2", "DIS-3", "DIS-4", "DIS-5", "DIS-6", "DIS-7", "OWN-1"}
    assert {sid: results.get(sid) for sid in handed} == {sid: ["passed"] for sid in handed}, (
        "a test whose work was handed off through the weave's shims no longer passes — the shim "
        f"changed what the hand-off did: {results}")

    # A path taken relative to the output or the working directory reaches what it reaches under
    # `dotnet test`, though the run is a copy outside the tree (`dev07-1-3-sr14`).
    assert results.get("REL-1") == ["passed"] and results.get("REL-2") == ["passed"], (
        f"a test reading its project's files by a relative path fails only under plumb: {results}")

    # A citation on the class is a citation on every test in it, as `@Proves` on a type is.
    assert len(stories.get("CM-106", {}).get("citations", ())) == 2, stories.get("CM-106")


@needs_dotnet
@pytest.mark.proves("dev07-1-3", depth="unit")
def test_each_row_of_a_theory_is_its_own_citation(board):
    """A theory runs once per row, and VSTest names every row by the same method.

    Keyed by the method alone, two rows collapse into one test with whichever result arrived last —
    a failing row hidden behind a passing one is exactly the false PROVEN this tool exists to stop.
    Named apart, as pytest names a parametrized test's ids apart.
    """
    cited = _written(board)["stories"]["CM-107"]["citations"]
    names = [c["test"] for c in cited]
    assert len(names) == 2 and len(set(names)) == 2, (
        f"each row of the theory must be a citation of its own, named apart: {names}")
    assert sorted(c["result"] for c in cited) == ["failed", "passed"], (
        f"the row that failed must stay failed beside the row that passed: {cited}")


@needs_dotnet
@pytest.mark.proves("dev07-3-1", depth="unit")
def test_each_row_names_the_case_it_ran(board):
    """`dev07-3-1-sr4` — VSTest hands the collector a row's name and never its arguments, so a row
    of a theory names its case through that name; a test that is no row names none."""
    written = _written(board)
    assert written["schema_version"] == "9.1"
    assert sorted(c["case"] for c in written["stories"]["CM-108"]["citations"]) == [
        "invalid-negative", "valid-two"]
    assert all(c["case"] is None for sid, s in written["stories"].items() if sid != "CM-108"
               for c in s["citations"]), "a test that is not a row of a theory ran no case"


@needs_dotnet
@pytest.mark.proves("dev07-3-1", depth="unit")
def test_the_facts_name_the_runtime_and_the_instrument_that_made_them(board):
    """Provenance on every citation (`dev07-3-1`). The runtime is the floor's, because the sample
    targets `net6.0`, and the mechanism names the probes, because they made the facts."""
    written = _written(board)
    observers = {json.dumps(c["observer"], sort_keys=True)
                 for s in written["stories"].values() for c in s["citations"]}
    assert len(observers) == 1, f"one run, one instrument: {observers}"
    observer = json.loads(observers.pop())
    assert observer["adapter"] == "plumb-dotnet", observer
    assert observer["runtime"].startswith(".NET 6.0."), (
        f"the sample targets the floor, so its tests must have run on it: {observer}")
    assert "probes" in observer["mechanism"], observer
    assert "observation.failed" not in board["done"].stdout, (
        "the weave ran and the probes reported, so the run did not go blind")


#: Every test in the sample and the fact its shape produces (`dev07-1-4-ur1`).
EXPECTED = {
    "Sample.Tests.GroundingTests.DrivesTheEntryPointDirectly": "grounded",
    "Sample.Tests.GroundingTests.ExercisesCodeNoEntryPointReaches": "ungrounded",
    # A read of the artifact, seen where the test calls it (`dev07-1-3-sr19`): `inert`, and never from an absence alone.
    "Sample.Tests.GroundingTests.TheEntryPointTypeIsWhereWeSayItIs": "inert",
    "Sample.Tests.ReadTests.ReadsTheSourceOfTheArtifact": "inert",
    "Sample.Tests.ReadTests.ReadsTheMembersOfTheArtifact": "inert",
    "Sample.Tests.ReadTests.ReadsTheArtifactAsAStream": "inert",
    "Sample.Tests.ReadTests.ReadsTheAttributesOfTheArtifact": "inert",
    # Running it makes the read a part of a wired test, and what is not production, or is read where nothing sees it, claims nothing.
    "Sample.Tests.ReadTests.ReadsTheArtifactAndThenDrivesIt": "grounded",
    "Sample.Tests.ReadTests.ReadsTheArtifactAndThenRunsItOutsideEveryEntryPoint": "ungrounded",
    "Sample.Tests.ReadTests.ReadsTheMembersOfATestType": "untouched",
    "Sample.Tests.ReadTests.ReadsTheArtifactWhereNothingSeesIt": "untouched",
    "Sample.Tests.GroundingTests.AnEntryPointOfEveryShapeStillAnswersAsBuilt": "grounded",
    "Sample.Tests.GroundingTests.AnEntryPointThatThrowsStillGrounds": "grounded",
    "Sample.Tests.DrivingAlongside.DrivesTheEntryPointWhileAnotherTestWaits": "grounded",
    "Sample.Tests.WaitingAlongside.TouchesNothingWhileAnotherTestDrives": "untouched",
    # Work leaving the test (`dev07-1-4-ur9`): an entry point entered by work the test handed to
    # another thread, while its window was open, grounds it as a call would. Work only seen leaving
    # and reaching nothing is `dispatched`; work the test awaits is its own.
    "Sample.Tests.HandOffTests.HandsTheEntryPointToThePool": "grounded",
    "Sample.Tests.HandOffTests.StartsAThreadThatDrivesTheEntryPoint": "grounded",
    "Sample.Tests.HandOffTests.QueuesTheEntryPointToThePool": "grounded",
    "Sample.Tests.HandOffTests.HandsOffWorkThatReachesNothing": "dispatched",
    "Sample.Tests.HandOffTests.HandsOffAsyncWorkThatDrivesTheEntryPointAfterAnAwait": "grounded",
    "Sample.Tests.HandOffTests.StartsWorkFromTheFactory": "grounded",
    "Sample.Tests.HandOffTests.ATimerTheWeaveCannotSeeDrivesTheEntryPoint": "grounded",
    "Sample.Tests.HandOffTests.CallsProductionThatHandsTheEntryPointOff": "grounded",
    # A process the test started takes the door in a runtime of its own (`ur9`, `sr7`).
    "Sample.Tests.HandOffTests.StartsAProcessThatTakesTheEntryPoint": "grounded",
    "Sample.Tests.HandOffTests.AwaitsThenDrivesTheEntryPoint": "grounded",
    "Sample.Tests.WindowTests.AwaitsAnAsyncEntryPoint": "grounded",
    "Sample.Tests.WindowTests.WaitsOnAnAsyncEntryPoint": "grounded",
    "Sample.Tests.WindowTests.RunsProductionAfterAnEntryPointThrew": "grounded",
    "Sample.Tests.WindowTests.AwaitsAndTouchesNothing": "untouched",
    "Sample.Tests.RelativeTests.ReadsAFileUpFromTheOutputDirectory": "untouched",
    "Sample.Tests.RelativeTests.ReadsAFileUpFromTheWorkingDirectory": "untouched",
    "Sample.Tests.SampleSpecTests.RoutesAnOrderToAQueue": "grounded",
    "Sample.Tests.SampleSpecTests.OneTestCitingTwoStories": "untouched",
    # Skipped: its body never ran, so its window never opened and nothing could be asked.
    "Sample.Tests.SampleSpecTests.NotBuiltYet": "not-checked",
    "Sample.Tests.SampleSpecTests.Regressed": "untouched",
    "Sample.Tests.SampleSpecTests.DoublesEveryRow(n: 2, doubled: 4)": "ungrounded",
    "Sample.Tests.SampleSpecTests.DoublesEveryRow(n: 3, doubled: 7)": "ungrounded",
    # A case per row (`dev07-3-1-sr4`), calling the work directly rather than through the door.
    'Sample.Tests.SampleSpecTests.EachCase(kase: "invalid-negative")': "ungrounded",
    'Sample.Tests.SampleSpecTests.EachCase(kase: "valid-two")': "ungrounded",
    "Sample.Tests.ClassCitedTests.First": "untouched",
    "Sample.Tests.ClassCitedTests.Second": "untouched",
    "Sample.Tests.UncitedTests.CitesNothingAndTouchesNothing": "untouched",
}


@needs_dotnet
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_every_test_reads_the_fact_its_shape_produces(board):
    """Each test's own window, read per test — under xUnit, which runs these classes at once.

    `DrivingAlongside` and `WaitingAlongside` meet at a barrier, so one is inside an entry point
    while the other waits touching nothing. A window kept per process would hand the waiting test
    the driving one's grounding; a window opened by the test's own code keeps them apart
    (`dev07-1-3-sr13`).
    """
    _written(board)
    # The per-test lines are indented under the count; the row arguments carry spaces, so the name
    # is read to the end of the line.
    said = {test: fact for fact, test in re.findall(
        r"^dotnet: {4}(grounded|ungrounded|inert|untouched|dispatched|not-checked)\s+(.+)$",
        board["done"].stderr, re.M)}
    assert said == EXPECTED, (
        "per-test grounding differs from each test's shape:\n" + "\n".join(
            f"  {t}: expected {EXPECTED.get(t)!r}, said {said.get(t)!r}"
            for t in sorted(set(said) | set(EXPECTED)) if said.get(t) != EXPECTED.get(t)))


@needs_dotnet
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_the_window_lasts_as_long_as_the_entry_points_own_work(board):
    """The doors a test came in through, outermost (`dev07-1-4-ur3`), and whether it also ran
    production no entry point reached (`ur4`) — both read from the window.

    `HandleAsync` yields before it runs `Work` and the inner entry point `HandleRequest`, so both run
    after the method has returned to its caller, on whichever thread resumes it. A window kept per
    thread closes at that first await: `Work` would read as reached outside every entry point, and
    `HandleRequest` as a second outermost door. Kept per logical flow (`dev07-1-3-sr05`), neither.
    """
    window = {sid: (c["grounding"], c["entered_through"], c["reached_outside_entry"])
              for sid, s in _written(board)["stories"].items() for c in s["citations"]}
    expected = {
        "APP-1": ("grounded", ["Sample.App.HandleRequest"], False),
        "APP-3": ("ungrounded", [], True),
        "ASY-1": ("grounded", ["Sample.App.HandleAsync"], False),
        "ASY-2": ("grounded", ["Sample.App.HandleAsync"], False),
        # The window closed on the throw, so what ran after it is outside every entry point.
        "WIN-1": ("grounded", ["Sample.App.FailingRequest"], True),
        # Skipped: nothing ran, so nothing is reported — absent, never `none entered`.
        "CM-104": ("not-checked", None, None),
    }
    assert {sid: window.get(sid) for sid in expected} == expected


@needs_dotnet
@pytest.mark.proves("dev07-3-2", depth="unit")
def test_every_test_the_run_saw_is_counted_cited_or_not(board):
    """`observed_tests` counts what ran, cited or not — the uncited test included (`dev07-3-2`).

    Counted per test case VSTest ran, so each row of a theory is one.
    """
    written = _written(board)
    assert written["observed_tests"] == len(EXPECTED), (
        f"the sample runs {len(EXPECTED)} test cases and the run reported "
        f"{written['observed_tests']}")


@needs_dotnet
@pytest.mark.proves("dev07-1-3", depth="unit")
def test_the_build_output_is_never_written_to(board):
    """`dev07-1-3-sr11`: the build's output runs where the build wrote it, unchanged — woven in
    memory as the runtime compiles, so nothing in the project's tree is written, before or after."""
    _written(board)
    assert board["before"] == board["after"], (
        "the board changed the project's tree — the run must happen in a copy of it")


def _process_table() -> dict[int, tuple[int, str]]:
    """Every process right now, by pid, as `(parent pid, command line)`.

    `ps` where there is one. Windows has none, and `wmic` is gone from current releases, so it is
    asked of the same management data through PowerShell — slower to start, which is why the polling
    below is slower there.
    """
    if os.name != "nt":
        lines = subprocess.run(["ps", "-eo", "pid=,ppid=,args="], capture_output=True,
                               encoding="utf-8", errors="replace").stdout.splitlines()
        table = {}
        for line in lines:
            parts = line.split(None, 2)
            if len(parts) == 3:
                table[int(parts[0])] = (int(parts[1]), parts[2])
        return table
    listed = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,CommandLine "
         "| ConvertTo-Json -Compress"],
        capture_output=True, encoding="utf-8", errors="replace", timeout=60).stdout
    rows = json.loads(listed) if listed.strip() else []
    rows = [rows] if isinstance(rows, dict) else rows
    return {int(row["ProcessId"]): (int(row["ParentProcessId"]), row["CommandLine"] or "")
            for row in rows}


def _runner_family(launcher_pid: int) -> dict[int, str]:
    """The `dotnet test` the launcher started and everything under it, by pid with command line; empty
    until it is there.

    The claim a run makes is about its own processes: the runner, and what the runner started. A
    toolchain helper that an earlier step left under the launcher and that outlives its step by design
    (the linker's telemetry process, a compiler server) is not the suite's, so it is not asked of.
    """
    table = _process_table()
    below, pending = {}, [launcher_pid]
    while pending:
        parent = pending.pop()
        for pid, (ppid, args) in table.items():
            if ppid == parent and pid not in below:
                below[pid] = (ppid, args)
                pending.append(pid)
    runners = [pid for pid, (ppid, args) in below.items()
               if " test " in args and not (ppid in below and " test " in below[ppid][1])]
    if not runners:
        return {}
    family, pending = {runners[0]: below[runners[0]][1]}, [runners[0]]
    while pending:
        parent = pending.pop()
        for pid, (ppid, args) in below.items():
            if ppid == parent and pid not in family:
                family[pid] = args
                pending.append(pid)
    return family


def _freeze(pid: int) -> None:
    """Stop a process where it stands, so a run that would finish by itself does not."""
    if os.name != "nt":
        import signal
        os.kill(pid, signal.SIGSTOP)
        return
    import ctypes
    suspend_resume = 0x0800                       # PROCESS_SUSPEND_RESUME
    handle = ctypes.windll.kernel32.OpenProcess(suspend_resume, False, pid)
    assert handle, f"could not open process {pid} to suspend it"
    try:
        ctypes.windll.ntdll.NtSuspendProcess(handle)
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


#: The launcher, started so that the interrupt reaches it as the keyboard's does. A Windows console
#: delivers Ctrl-C to every process on it, which would hide the thing under test, so the launcher is
#: given a group of its own and is signalled alone with Ctrl-Break — which Python does not turn
#: into a `KeyboardInterrupt` unless it is told to, and this tells it to.
_LAUNCHER = ("import signal, sys; signal.signal(signal.SIGBREAK, signal.default_int_handler); "
             "from plumb.cli import main; sys.exit(main(sys.argv[1:]))")


def _is_the_test_host(args: str) -> bool:
    """The process VSTest starts to run the tests, which is the one frozen."""
    if os.name == "nt":
        return "testhost" in args.lower()
    return "--runtimeconfig" in args


@needs_dotnet
@pytest.mark.usefixtures("the_sample_is_built")        # defined further down; named, so it is found
@pytest.mark.proves("dev07-1-3", depth="component")
def test_an_interrupted_run_leaves_no_process_of_its_own_running(tmp_path):
    """`dotnet test` starts the VSTest console, which starts the test host, and an interrupt killed
    only the first: with a suite still running the other two were left to init, running tests
    against a build the next board would be reading.

    The suite is made long by freezing its test host, because a real long suite cannot be
    waited on and a short one finishes by itself and proves nothing about being stopped. The
    launcher alone is signalled: a terminal's Ctrl-C reaches the whole process group and hides this.
    """
    import signal
    import threading

    tests_dll = DOTNET / "sample" / "Tests" / "bin" / "Debug" / "net6.0" / "Tests.dll"
    assert tests_dll.is_file(), "the sample is built by the `the_sample_is_built` fixture"
    (tmp_path / "plumb.toml").write_text(
        'adapter = "dotnet"\nproduction = ["App"]\n[dotnet]\n'
        f"tests = '{tests_dll.as_posix()}'\n")
    shutil.copy(DOTNET / "global.json", tmp_path / "global.json")

    windows = os.name == "nt"
    command = ([sys.executable, "-c", _LAUNCHER, "board", "--project", str(tmp_path)] if windows
               else [sys.executable, "-m", "plumb.cli", "board", "--project", str(tmp_path)])
    own_group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if windows
                 else {"start_new_session": True})
    run = subprocess.Popen(
        command, cwd=REPO, encoding="utf-8", errors="replace", stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, **own_group,
        env={**_environment(), "XDG_CACHE_HOME": str(tmp_path / "cache"),
             "PYTHONPATH": os.pathsep.join([str(REPO / "src"), os.environ.get("PYTHONPATH", "")])})
    threading.Thread(target=lambda: list(run.stderr), daemon=True).start()
    started: dict[int, str] = {}
    try:
        deadline = time.time() + 120
        while time.time() < deadline and run.poll() is None:
            now = _runner_family(run.pid)
            host = [pid for pid, args in now.items() if _is_the_test_host(args)]
            if host:
                started = now
                _freeze(host[0])
                break
            # Asking the process table costs a PowerShell start on Windows, so it is asked less.
            time.sleep(0.5 if windows else 0.01)
        assert len(started) >= 2, "the premise: the suite was running under the launcher"

        time.sleep(0.3)
        os.kill(run.pid, signal.CTRL_BREAK_EVENT if windows else signal.SIGINT)
        run.wait(timeout=60)
        time.sleep(2)
        table = _process_table()
        alive = {pid: table[pid][1] for pid in started if pid in table}

        assert not alive, ("the run was interrupted and these were left running: "
                           + "; ".join(f"{pid} (parent {table[pid][0]}) {args[:70]}"
                                       for pid, args in alive.items()))
    finally:
        for pid in started:
            try:
                os.kill(pid, signal.SIGTERM if windows else signal.SIGKILL)  # only what this run started
            except OSError:
                pass
        if run.poll() is None:
            run.kill()


@needs_dotnet
@pytest.mark.proves("dev07-1-4", depth="component")
def test_an_assembly_pattern_that_names_one_assembly_and_matched_none_says_what_a_name_matches(
        tmp_path):
    """The Java adapter's finding, on the same rule: a pattern with no `*` is a name, not a prefix.

    `production = ["Acme"]` meant for every assembly that starts there is an assembly named `Acme`
    and nothing else, so the instrumenter meets none, and the run went blind with one cause named —
    "check that `production` names the production assemblies" — which is what the reader already
    believes they did.
    """
    tests_dll = DOTNET / "sample" / "Tests" / "bin" / "Debug" / "net6.0" / "Tests.dll"
    assert tests_dll.is_file(), "the sample is built by the `board` fixture's own build"
    (tmp_path / "plumb.toml").write_text(
        'adapter = "dotnet"\nproduction = ["Ap", "Zz*"]\n'
        f"[dotnet]\ntests = '{tests_dll.as_posix()}'\n")
    shutil.copy(DOTNET / "global.json", tmp_path / "global.json")

    done = subprocess.run([sys.executable, "-m", "plumb.cli", "board", "--project", str(tmp_path)],
                          capture_output=True, encoding="utf-8", errors="replace", cwd=REPO, timeout=900,
                          env={**_environment(), "XDG_CACHE_HOME": str(tmp_path / "cache")})

    assert done.returncode == 0, done.stderr[-2000:]
    assert "nothing was instrumented" in done.stderr, "the premise: this run went blind"
    assert "`Ap` matches the one assembly named Ap exactly" in done.stderr, (
        "the run went blind and named one cause, leaving the pattern with no star unnamed:\n"
        + done.stderr[-1500:])
    assert "`Zz*` matches" not in done.stderr, "a pattern that ends in a star was blamed"


@needs_dotnet
@pytest.mark.proves("dev07-1-3", depth="unit")
@pytest.mark.parametrize("framework", ["NUnitTests", "MSTestTests"])
def test_every_framework_vstest_runs_reads_the_same(framework):
    """One collector for every framework, so each framework's own spellings must land alike.

    Each sample cites one test per spelling. An ignore and an inconclusive are both "nothing
    observed either way" — measured: MSTest's inconclusive reaches VSTest as `Skipped` and NUnit's
    as `None`, and reading `None` as failed put a broken story on the board that no test had broken.
    NUnit names a row by its arguments and MSTest only displays them; both must stay apart.
    """
    project = DOTNET / "sample" / framework
    written = _written(_board(project, project))
    results = {sid: sorted(c["result"] for c in s["citations"])
               for sid, s in written["stories"].items()}
    assert results == {"FW-1": ["passed"], "FW-2": ["skipped"], "FW-3": ["skipped"],
                       "FW-4": ["failed", "passed"], "FW-5": ["failed"], "FW-6": ["passed"]}, results
    rows = [c["test"] for c in written["stories"]["FW-4"]["citations"]]
    assert len(set(rows)) == 2, f"{framework}: each row must be named apart: {rows}"
    assert written["observed_tests"] == 7, written["observed_tests"]
    # NUnit runs a test's body on another thread than the one VSTest reports it from; MSTest on the
    # same one. The window opens in the test's own code, so both ground alike (`dev07-1-3-sr13`).
    groundings = {sid: [c["grounding"] for c in s["citations"]]
                  for sid, s in written["stories"].items()}
    assert groundings["FW-6"] == ["grounded"] and groundings["FW-1"] == ["untouched"], groundings


def _built_sample(root: Path) -> Path:
    """The sample's projects, as `dotnet build` left them, at the same relative places — the test
    project's restore records its references by relative path, so they have to stay where it put
    them."""
    for part in ("sample/App", "sample/Tests", "annotations"):
        shutil.copytree(DOTNET / part, root / part, symlinks=True)
    shutil.copy(DOTNET / "global.json", root / "global.json")
    (root / "plumb.toml").write_text(
        'adapter = "dotnet"\n[dotnet]\ntests = "sample/Tests/bin/Debug/net6.0/Tests.dll"\n')
    return root


def _parity(root: Path):
    sys.path.insert(0, str(REPO / "src"))
    from plumb.config import Config
    from plumb.launchers.dotnet import _runtime_parity

    config = Config.find(root)
    said: list[str] = []
    _runtime_parity(config, (root / config.options["tests"]).resolve(), said.append)
    return said


@pytest.fixture(scope="module")
def the_sample_is_built():
    """The sample, built here if it is not already — as the `board` fixture builds it, and for the
    same reason: building is the adopter's step and the suite plays the adopter. This was a skip
    decided at collection, which on a tree nobody had built always fired, and a suite that skips
    what it could have built has shown nothing about the machine it ran on."""
    if shutil.which("dotnet") is None:
        pytest.skip("no dotnet on PATH")
    if not (SAMPLE_OUTPUT / "Tests.deps.json").is_file():
        built = subprocess.run(["dotnet", "build", str(DOTNET / "sample" / "Tests")], cwd=DOTNET,
                               capture_output=True, encoding="utf-8", errors="replace", timeout=600, env=_environment())
        assert built.returncode == 0, built.stdout[-3000:]


needs_built_sample = pytest.mark.usefixtures("the_sample_is_built")


@needs_built_sample
@pytest.mark.proves("dev07-1-1", depth="component")
def test_a_runtime_missing_an_assembly_its_build_declares_is_refused_by_name(tmp_path):
    """`deps.json` is the build's own word for the test runtime, and the host loads exactly it
    (`dev07-1-1-sr1`). An assembly it declares that is not there fails a run partway, inside the
    testhost, as a test the build passes — so it is refused before anything is launched (`ur2`),
    naming the missing assembly alone (`sr3`), with how to go on anyway (`nfr1`)."""
    sys.path.insert(0, str(REPO / "src"))
    from plumb.launch import LaunchFailed

    root = _built_sample(tmp_path)
    (root / "sample/Tests/bin/Debug/net6.0/xunit.assert.dll").unlink()
    with pytest.raises(LaunchFailed) as refused:
        _parity(root)
    said = str(refused.value)
    diagnosis = said.split("dotnet build")[0]
    assert "xunit.assert.dll" in diagnosis, "it names the assembly the run would not have"
    assert "xunit.core.dll" not in diagnosis, "and not one that is there"
    assert f"dotnet build {root / 'sample/Tests'}" in said, (
        "the remedy is the build's whole runtime, ready to use: rebuild the test project")
    assert "check_runtime = false" in said, "and how to proceed anyway, knowing what it costs"


@needs_built_sample
@pytest.mark.proves("dev07-1-1", depth="component")
def test_a_referenced_project_rebuilt_after_the_tests_is_refused_as_an_older_build(tmp_path):
    """The .NET form of the failure `dev07-1-1` was written for: a project the tests reference was
    rebuilt and the test project was not, so the test output still holds the last build of it.
    `dotnet test` would build first and run the new one; plumb builds nothing, so it would observe
    code that is no longer the project's. Said as what answered instead (`sr4`)."""
    sys.path.insert(0, str(REPO / "src"))
    from plumb.launch import LaunchFailed

    root = _built_sample(tmp_path)
    compiled = root / "sample/App/obj/Debug/net6.0/App.dll"
    compiled.write_bytes(compiled.read_bytes() + b"\0")  # a later build of App, not yet copied over
    later = compiled.stat().st_mtime + 60
    os.utime(compiled, (later, later))
    with pytest.raises(LaunchFailed) as refused:
        _parity(root)
    said = str(refused.value)
    assert "App.dll" in said and "older build" in said, said
    assert "PlumbSpec.Annotations" not in said.split("dotnet build")[0], (
        "only the reference that is stale is named")


@needs_built_sample
@pytest.mark.proves("dev07-1-1", depth="component")
def test_a_runtime_that_is_the_builds_passes_and_says_so(tmp_path):
    said = _parity(_built_sample(tmp_path))
    assert any("runtime parity ok" in line for line in said), said


@needs_built_sample
@pytest.mark.proves("dev07-1-1", depth="component")
def test_the_runtime_check_can_be_turned_off_and_says_it_was(tmp_path):
    root = _built_sample(tmp_path)
    (root / "sample/Tests/bin/Debug/net6.0/xunit.assert.dll").unlink()
    (root / "plumb.toml").write_text(
        'adapter = "dotnet"\n[dotnet]\ntests = "sample/Tests/bin/Debug/net6.0/Tests.dll"\n'
        "check_runtime = false\n")
    said = _parity(root)
    assert any("not checked" in line and "check_runtime = false" in line for line in said), said


@needs_dotnet
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_a_run_whose_instrument_met_no_production_withdraws_what_it_read_from_absence(tmp_path):
    """Whether the instrument met the project is read from what the instrumenter reported, after
    the run — never from what was declared before it. A `production` that names no assembly weaves
    nothing: `untouched` and `ungrounded` were read from an absence and become `not-checked`, and
    the board says the run went blind rather than that the tests touched nothing."""
    root = _built_sample(tmp_path)
    (root / "plumb.toml").write_text(
        'adapter = "dotnet"\nentry_points = ["Sample.App.HandleRequest"]\nproduction = ["NoSuchAssembly"]\n'
        '[dotnet]\ntests = "sample/Tests/bin/Debug/net6.0/Tests.dll"\n')
    written = _written(_board(root, root / "sample" / "Tests"))
    groundings = {c["grounding"] for s in written["stories"].values() for c in s["citations"]}
    assert groundings <= {"not-checked", "grounded", "dispatched"} and "not-checked" in groundings, groundings
    observers = {c["observer"]["mechanism"] for s in written["stories"].values() for c in s["citations"]}
    assert all(m.startswith("none") for m in observers), observers


@pytest.mark.proves("dev07-1-3", depth="unit")
@pytest.mark.parametrize("system, machine", [("Linux", "aarch64"), ("Darwin", "arm64")])
def test_a_platform_the_engine_is_not_shipped_for_is_refused_by_name(monkeypatch, system, machine):
    """`dev07-1-3-sr15`: no engine, nothing to weave through — refused before the suite is launched,
    rather than a board that reports every test unobserved when none was looked at."""
    import platform

    sys.path.insert(0, str(REPO / "src"))
    from plumb.launch import LaunchFailed
    from plumb.launchers.dotnet import _engine_platform

    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    with pytest.raises(LaunchFailed) as refused:
        _engine_platform()
    named = {"Linux": "linux", "Darwin": "osx"}[system]
    assert f"{named}-arm64" in str(refused.value) and "Instrumentation Engine" in str(refused.value)


@needs_built_sample
@pytest.mark.proves("dev07-1-3", depth="unit")
def test_a_restore_without_the_engine_is_refused_by_name(tmp_path):
    """The engine comes with the test SDK the project restores (`dev00-1-1-ur08`); a restore that
    lacks it is named, with what brings it, rather than found missing inside the testhost."""
    sys.path.insert(0, str(REPO / "src"))
    from plumb.launch import LaunchFailed
    from plumb.launchers.dotnet import _engine, _engine_platform

    root = _built_sample(tmp_path)
    assets = root / "sample" / "Tests" / "obj" / "project.assets.json"
    restored = json.loads(assets.read_text())
    restored["libraries"] = {k: v for k, v in restored["libraries"].items()
                             if not k.lower().startswith("microsoft.codecoverage/")}
    assets.write_text(json.dumps(restored))
    with pytest.raises(LaunchFailed) as refused:
        _engine(root / "sample/Tests/bin/Debug/net6.0/Tests.dll", _engine_platform())
    assert "Microsoft.CodeCoverage" in str(refused.value) and "Microsoft.NET.Test.Sdk" in str(refused.value)


@pytest.mark.proves("dev07-1-3", depth="unit")
def test_a_profiler_already_configured_is_never_displaced(monkeypatch, tmp_path):
    """`dev07-1-3-sr12`: an engine already configured is joined; any other profiler is left as it
    is, and the run goes unobserved and says so (`nfr2`), rather than plumb taking its place."""
    sys.path.insert(0, str(REPO / "src"))
    from plumb.launchers.dotnet import ENGINE_CLASS, _Platform, _profiler_variables

    where = _Platform("linux-x64", "ubuntu/x64/libInstrumentationEngine.so", "64")
    args = (tmp_path / "engine.so", tmp_path / "PlumbInstrumenter.so", where, tmp_path / "plan",
            tmp_path / "log")
    monkeypatch.setenv("CORECLR_ENABLE_PROFILING", "1")
    monkeypatch.setenv("CORECLR_PROFILER", "{11111111-2222-3333-4444-555555555555}")
    said: list[str] = []
    assert _profiler_variables(*args, said.append) == {}, "another profiler would be displaced"
    assert any("is not displaced" in line for line in said), said

    monkeypatch.setenv("CORECLR_PROFILER", ENGINE_CLASS.lower())
    joined = _profiler_variables(*args, said.append)
    assert joined["CORECLR_PROFILER"] == ENGINE_CLASS and "MicrosoftInstrumentationEngine_ConfigPath64_Plumb" in joined, (
        "the engine already configured is joined, with plumb's instrumenter added to it")


def _engine_needing(monkeypatch, tmp_path, missing):
    """The profiler variables for an engine that needs libxml2, on a machine that cannot load
    `missing` — the two things only a machine can say, stood in for, and everything after them
    real."""
    sys.path.insert(0, str(REPO / "src"))
    from plumb import launch

    monkeypatch.setattr(dotnet_launcher, "_needed", lambda engine: ["libc.so.6", "libxml2.so.2"])
    monkeypatch.setattr(dotnet_launcher, "_loadable", lambda name: name not in missing)
    monkeypatch.delenv("CORECLR_ENABLE_PROFILING", raising=False)
    where = dotnet_launcher._Platform("linux-x64", "ubuntu/x64/libInstrumentationEngine.so", "64")
    instrumenter = tmp_path / "instrumenter" / "linux-x64" / "PlumbInstrumenter.so"
    instrumenter.parent.mkdir(parents=True)
    said: list[str] = []
    return launch, (tmp_path / "engine.so", instrumenter, where, tmp_path / "plan", tmp_path / "log",
                    said.append), said


@pytest.mark.proves("dev07-1-3", depth="unit")
def test_a_library_the_engine_needs_and_the_machine_lacks_is_supplied_to_the_run(monkeypatch, tmp_path):
    """`dev07-1-3-sr17`: Microsoft's engine links libxml2.so.2 through Microsoft.CodeCoverage
    18.11.1, and Ubuntu 26.04 ships only libxml2.so.16 — the runtime skips an engine it cannot load
    without a word. The adapter carries the library, and gives it to the test run alone, ahead of
    whatever the run's library path already names, which is kept."""
    launch, args, said = _engine_needing(monkeypatch, tmp_path, {"libxml2.so.2"})
    carried = args[1].parent / "lib"
    carried.mkdir()
    (carried / "libxml2.so.2").write_bytes(b"\x7fELF")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/theirs")

    variables = dotnet_launcher._profiler_variables(*args)
    assert variables["LD_LIBRARY_PATH"] == f"{carried}{os.pathsep}/opt/theirs", variables
    assert variables["CORECLR_PROFILER"] == dotnet_launcher.ENGINE_CLASS, "the run is still observed"
    assert any("libxml2.so.2" in line and "carries" in line for line in said), said
    assert os.environ["LD_LIBRARY_PATH"] == "/opt/theirs", "plumb's own process is left as it was"


@pytest.mark.proves("dev07-1-3", depth="unit")
def test_a_library_the_engine_needs_and_the_adapter_does_not_carry_is_named(monkeypatch, tmp_path):
    """`dev07-1-3-sr17`: named before the suite is launched, and the suite runs unobserved
    (`nfr2`) — rather than an engine that never loaded and a board that cannot say why."""
    launch, args, said = _engine_needing(monkeypatch, tmp_path, {"libxml2.so.2"})
    assert dotnet_launcher._profiler_variables(*args) == {}, "an engine that cannot load is not configured"
    told = "\n".join(said)
    assert "libxml2.so.2" in told and "unobserved" in told, said


@pytest.mark.proves("dev07-1-3", depth="unit")
def test_a_machine_that_can_load_what_the_engine_needs_is_given_nothing_more(monkeypatch, tmp_path):
    launch, args, said = _engine_needing(monkeypatch, tmp_path, set())
    (args[1].parent / "lib").mkdir()
    (args[1].parent / "lib" / "libxml2.so.2").write_bytes(b"\x7fELF")
    variables = dotnet_launcher._profiler_variables(*args)
    assert "LD_LIBRARY_PATH" not in variables and variables["CORECLR_PROFILER"] == dotnet_launcher.ENGINE_CLASS
    assert not any("libxml2" in line for line in said), said


@needs_built_sample
@pytest.mark.skipif(sys.platform != "linux", reason="libxml2 is what the Linux engine links and "
                    "some Linux machines lack (`dev07-1-3-sr17`); Windows has no equivalent")
@pytest.mark.proves("dev07-1-3", depth="unit")
def test_what_the_engine_needs_is_read_from_the_engine_itself(tmp_path):
    """Read from the engine the project restored, not from a table of versions: a later release
    that needs something else is read the same way."""
    sys.path.insert(0, str(REPO / "src"))
    from plumb.launchers.dotnet import _engine, _engine_platform, _needed

    root = _built_sample(tmp_path)
    engine = _engine(root / "sample/Tests/bin/Debug/net6.0/Tests.dll", _engine_platform())
    assert "libxml2.so.2" in _needed(engine), _needed(engine)


@pytest.mark.proves("dev07-1-3", depth="unit")
def test_what_is_not_a_library_reads_as_needing_nothing(tmp_path):
    """So the check never stands between a run and its suite — on any platform, and for the engine
    itself where nothing of it is needed from the system."""
    sys.path.insert(0, str(REPO / "src"))
    from plumb.launchers.dotnet import _needed

    (tmp_path / "not-elf").write_text("plain text")
    assert _needed(tmp_path / "not-elf") == [] and _needed(tmp_path / "absent") == []


def test_the_citation_the_collector_reads_is_the_one_the_vocabulary_declares():
    """The collector reads a citation by its type's NAME, never by reference.

    It has to: the collector is loaded into somebody else's testhost beside whatever copy of the
    vocabulary their project compiled against, and a reference would bind it to one version. So the
    name is a string, a rename is invisible to the compiler on both sides, and the failure is
    silence — every test cites nothing. Read from the sources, which are where the name is a fact.
    """
    vocabulary = {
        f"{ns}.{name}"
        for path in (DOTNET / "annotations").glob("*.cs")
        for ns in re.findall(r"^namespace ([\w.]+)", path.read_text(), re.M)
        for name in re.findall(r"public sealed class (\w+Attribute)\b", path.read_text())}
    assert {"PlumbSpec.ProvesAttribute", "PlumbSpec.InformsAttribute"} <= vocabulary, vocabulary

    read = set(re.findall(r'"(PlumbSpec\.\w+Attribute)"',
                          "".join(p.read_text() for p in (DOTNET / "adapter").glob("*.cs"))))
    assert read, "the collector names no citation type, which cannot be true"
    assert read <= vocabulary, (
        f"the collector reads {sorted(read - vocabulary)}, which the vocabulary does not declare")


@pytest.mark.proves("dev07-1-3", depth="unit")
@pytest.mark.parametrize("rid, library", [("linux-x64", "PlumbInstrumenter.so"),
                                          ("win-x64", "PlumbInstrumenter.dll"),
                                          ("osx-x64", "PlumbInstrumenter.dylib")])
def test_the_suite_looks_for_the_instrumenter_of_the_platform_it_is_on(monkeypatch, rid, library):
    """A Windows host once looked for a Linux library and skipped every test in this file — a skip
    is not a pass, and nothing said the suite had not run. The platform is the launcher's answer,
    so what these tests look for is what a board there would load."""
    from plumb import launch

    monkeypatch.setattr(dotnet_launcher, "_engine_platform", lambda: dotnet_launcher._Platform(rid, "engine", "64"))
    assert _here() == (rid, library)


@pytest.mark.proves("dev07-1-3", depth="unit")
def test_a_platform_the_engine_is_not_shipped_for_is_skipped_by_name_and_never_run(monkeypatch):
    from plumb import launch
    from plumb.launch import LaunchFailed

    def refused():
        raise LaunchFailed("not shipped for this platform")

    monkeypatch.setattr(dotnet_launcher, "_engine_platform", refused)
    assert _here() == (None, None), "no library is guessed, so the mark skips and says why"


@needs_dotnet
@pytest.mark.proves("dev07-1-5", depth="component")
def test_a_dotnet_run_keeps_its_position_current(board):
    """`dev07-1-5-ur2` for this adapter, as the Java and Python ones keep it: a file beside the
    manifest, rewritten on every test, `done discovered when` — so the position can be read at any
    moment without following the run's own output."""
    progress = board["manifest"].parent / "progress.txt"
    assert progress.is_file(), "the run reported no position at all"
    finished, discovered, when = progress.read_text().split()
    assert int(discovered) > 0, "the denominator is what makes a count an estimate"
    assert int(finished) == int(discovered), (
        f"the suite ended at {finished} of {discovered}, which reads as a stalled run")
    assert int(when) > 0, "and when it was last true, so a stalled file is visible as stalled"


@needs_dotnet
@pytest.mark.proves("dev07-1-5", depth="wiring")
def test_a_dotnet_run_is_watched_while_it_runs(monkeypatch, capsys):
    """`dev07-1-5-ur1`: through `plumb board`, in this process so the heartbeat can be made quick,
    the board's own log speaks while the suite runs and says whose run it is. The reference suite
    ends within a second or two, so what this can see is the heartbeat; the position it reads is
    held by the file test above and the formatting by `test_progress`."""
    import re

    from plumb import cli, launch

    for name, value in _environment().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(launch, "HEARTBEAT_SECONDS", 0.3)

    cli.main(["board", "--json", "--project", str(DOTNET)])
    said = capsys.readouterr().err

    assert re.search(r"dotnet: suite running, \d+s", said), \
        f"the run was silent while it ran:\n{said[-1200:]}"
