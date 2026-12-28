"""The launcher: a project's declaration in, a manifest out, whichever language the artifact is.

``plumb`` is not a Python tool that grew a Java mode. It is a **launcher over a language-neutral
core** (``dev07-3-3``): it reads the one config, runs the adapter that config names, and hands the
resulting manifest to the gate. A third language is a new module in :mod:`plumb.launchers` and a line
in its registry, and nothing else — the gate, the board and the manifest do not change, and none of them
learns a language.

Everything an adapter needs arrives **resolved**. The Python adapter is called in-process with a
:class:`ProductionSurface`; the Java adapter is handed a run file of already-decided facts and
parses no configuration format at all. That is what keeps one config file honest across two
languages: there is one reader, and it is here.

What is here is what every language needs — running a process and ending the tree it started, saying that
a long run is alive, keeping a run's scratch — and the orchestration that asks each declared adapter's
launcher the same two questions. What is one language's is in its launcher.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

from plumb import runs
from plumb.adapters.python.mutation import RECOVERED, restore
from plumb.config import Config
from plumb.core.manifest import GROUNDING, Manifest, merge

#: The resolved facts handed to a non-Python adapter. One `kind<TAB>value…` per line, because an
#: adapter reading its own configuration is an adapter that has to agree with every other one
#: about a format — and the Java side hand-writes its JSON precisely to avoid taking on parsers.
RUN_FILE = "plumb-run.tsv"


class LaunchFailed(RuntimeError):
    """The adapter could not be run. Distinct from a manifest saying a story failed: this is the
    tool being unable to ask, and it must never read as an answer."""


class ProjectHeld(LaunchFailed):
    """Another run of this project is in progress and this one may not start beside it
    (`dev07-2-3-sr07`). A run that did not happen — never a finding about the other one."""


def produce(config: Config, *, pytest_args: list[str] | None = None,
            mutation: bool = False,
            report: Callable[[str], None] | None = None,
            tests: bool = False
            ) -> tuple[Manifest, tuple[str, ...], tuple[str, ...]]:
    """Run every adapter the project declares: one manifest, what did not run, and what ran blind.

    A second language is a second *manifest* and nothing else (`dev07-3-3`, `dev07-3-3`), so this loops
    and merges rather than branching: the core learns no language here either.

    **A failing adapter does not take the board with it, and does not hide either** (`dev07-3-3`).
    With one adapter its failure is the run's failure and is raised. With several, the others
    still have something true to say, so the board is produced from what ran and names what did
    not — a board missing a language is part of an answer, and saying so is what stops it reading
    as the whole one (`dev07-5-1`).
    """
    declared = config.adapters()
    produced, absent, blind = [], [], []
    for one in declared:
        try:
            manifest, unobserved = _run_adapter(one, pytest_args or [], mutation, report,
                                                tests=tests)
        except ProjectHeld:
            raise           # not this adapter failing: the project is somebody else's right now
        except LaunchFailed as failed:
            if len(declared) == 1:
                raise
            absent.append(one.adapter)
            if report:
                report(f"{one.adapter}: did not run — {failed}")
            continue
        finally:
            _end_runs()
        produced.append(manifest)
        # Ran and produced a manifest, with the instrument that answers the wiring question dead.
        # Distinct from `absent` for the reason `dev07-1-3` gives: an adapter that did not run has said
        # nothing, and one that ran blind has said everything except one thing.
        if unobserved:
            blind.append(one.adapter)
    if not produced:
        raise LaunchFailed(
            f"no adapter produced a manifest ({', '.join(absent)}) — there is nothing to board")
    return _scope(config, merge(*produced), report), tuple(absent), tuple(blind)


def cited(config: Config, *, pytest_args: list[str] | None = None,
          report: Callable[[str], None] | None = None) -> list[str]:
    """The subjects the project's tests cite, read by each declared adapter and run by none
    (`dev07-3-1-ur16`).

    One list for the project, whatever it is written in. **An adapter that cannot read raises**
    (`dev07-3-1-sr5`): a list assembled from the adapters that could would read as the whole of
    what is cited, so the caller is told it has no answer instead of being handed part of one.
    """
    from plumb import launchers

    found: set[str] = set()
    for one in config.adapters():
        try:
            found.update(launchers.for_adapter(one.adapter).cited(
                one, pytest_args=pytest_args or [], report=report))
        finally:
            _end_runs()
    return sorted(found)


def _read_cited(path: Path, who: str, work: Path) -> list[str]:
    """An adapter's `cited.txt`, which exists only if it finished reading."""
    if not path.is_file():
        raise LaunchFailed(f"the {who} adapter could not read what the tests cite — nothing "
                           f"was written at {path}; see {work}")
    return [line for line in path.read_text().splitlines() if line]


def _run_adapter(config: Config, pytest_args: list, mutation: bool,
                 report: Callable[[str], None] | None,
                 *, tests: bool = False) -> tuple[Manifest, bool]:
    """One adapter's manifest, and whether its observation failed while producing it (`dev07-1-3`).

    Asked of the launcher for the adapter, which is the same question for every language; a mutation the
    project declares is asked for whatever the flag says, and a language that has none ignores it."""
    from plumb import launchers

    return launchers.for_adapter(config.adapter).produce(
        config, pytest_args=pytest_args, mutation=mutation or config.mutation, report=report, tests=tests)


def _scope(config: Config, manifest: Manifest, report: Callable[[str], None] | None) -> Manifest:
    """Say what this board answers for, and apply the facts a run cannot observe (``dev07-3-2``).

    **Nothing is added to the manifest here.** A board covers the subjects the run's citations
    named, and there is no second set to union it with: a list handed over is a copy of a list the
    project owns, it desynchronises the moment theirs moves, and nothing here could detect that it
    had. What used to happen at this seam — constructing a subject out of an entry nothing cited —
    was the enumeration, and it is gone.

    What remains is a lookup: an *archetype* is a fact about how to judge a subject and no run can
    observe it, so a project whose spec its runner cannot execute declares it in ``plumb.toml``
    keyed by id (``dev07-4-2``, ``dev07-3-2``). Silence means behavioral, which is right for almost every
    subject, and an entry for an id nothing cites is inert rather than a phantom row on a board.
    """
    # What a board covers is stated on the board itself rather than here (`dev07-3-2`). It was said in
    # this run's chatter, which `dev07-5-2`'s argument already rejects for run-level facts: what a
    # reader keeps, pastes into a ticket or scrolls back to is the board, and a fact that lives only
    # in the progress output is one the board still fails to state. Saying it in both places is
    # worse than either — one claim with two homes is what drifts.
    tables = (("archetype", config.archetypes), ("aspects", config.aspects),
              ("reduce", config.reduce), ("lexicon", config.lexicon))
    if not any(table for _, table in tables):
        return manifest

    stories = dict(manifest.stories)
    for field_name, table in tables:
        for sid, value in table.items():
            # Only for an id this run actually saw. An entry for anything else is inert, which is
            # the whole reason a property table may live here where a list may not.
            if sid not in stories or getattr(stories[sid], field_name) == value:
                continue
            # Loud, never silent (`dev07-5-1`). The manifest carries the default whether a spec said so
            # or nothing did, and those are different claims we cannot tell apart — so an override
            # is reported rather than quietly applied.
            if report:
                report(f"stories: {sid} declares {field_name}={value!r} in plumb.toml, overriding "
                       f"{getattr(stories[sid], field_name)!r} from the run")
            stories[sid] = replace(stories[sid], **{field_name: value})
    return replace(manifest, stories=dict(sorted(stories.items())))


#: The run directories this process has begun and not yet ended. A run is one adapter's pass, so a
#: board over two languages begins and ends two, one after the other.
_OPEN: list[Path] = []


def _runs_dir(config: Config) -> Path:
    """Where every run of this project lives, and the stable files beside them
    (`board-manifest.json`). Keyed by the project's resolved path, so one tool serves many checkouts
    without any of them answering for whichever ran last."""
    return runs.project_dir(config.root)


def _scratch(config: Config, mutating: bool = False) -> Path:
    """This run's directory: its run file and manifest, outside the project — always.

    They are one run's input and output: rebuilt every time, meaningless between runs, and worth
    nothing to keep. Written into the project they made `plumb board` dirty somebody's repository,
    which `plumb session wrap-up` then refused (`dev10-1`) — the tool tripping its own gate on its
    own output — and `dev00-1-2` refuses writing into an adopter's tree to begin with.

    **One directory per run, never one per project** (`dev07-3-2-sr3`). Sharing one meant a second
    board began over the first's facts, and one begun during a mutation run restored the parked
    original from under it. A run that mutates says so, so a project is never measured over a
    mutant (`dev07-2-3-sr07`); that is refused here, where every run begins, and `ProjectHeld` says
    who holds it and since when.

    Ended by :func:`_end_runs`, which every entry point calls on the way out.
    """
    try:
        one = runs.begin(config.root, mutating=mutating)
    except runs.Held as held:
        raise ProjectHeld(str(held)) from None
    _OPEN.append(one)
    return one


def _end_runs() -> None:
    """Mark every run this process began as finished. Safe to call with none open."""
    while _OPEN:
        runs.end(_OPEN.pop())


def _name_the_exact_patterns(config: Config, say: Callable[[str], None], *, adapter: str,
                             noun: str) -> None:
    """Say which declared patterns match one name exactly, when a run instrumented nothing
    (`dev07-1-4-ur8`).

    A surface pattern matches by name unless it ends in `*`, on the JVM and on .NET alike, and the
    one worked example an adopter has is a name, which reads as a prefix. `production = ["cryptmesh"]`
    wove nothing across 475 files, and the run named a different cause — the production classes
    sitting under a test root — and sent the reader through their build layout for a missing
    character. The runner cannot be the one to say it, because the declared patterns are the
    launcher's: so this speaks after the runner has, and only about the patterns that could be that
    cause.
    """
    for pattern in config.production:
        if isinstance(pattern, str) and not pattern.endswith("*"):
            say(f"{adapter}: `{pattern}` matches the one {noun} named {pattern} exactly. To take "
                f"everything under it, end the pattern with `.*` (`{pattern}.*`); to take every "
                f"name that starts with it, end it with `*` (`{pattern}*`)")


def _latest(config: Config) -> Path | None:
    """The last run to end — what a reader of "the last board's files" is handed."""
    return runs.latest(config.root)


#: Printed by the runner when a declared surface or entry point was never reached by the agent
#: (``PlumbRunner.NOTHING_INSTRUMENTED``). `dev07-1-3`'s fact with the cause it has now: the instrument
#: did not attach to the project, which is a different `not-checked` from nobody having declared
#: anything, and the reader's next move differs. Matched as a prefix, so the sentence beside it can
#: be reworded without breaking the read.
NOTHING_INSTRUMENTED = "plumb: nothing was instrumented"

#: What the runner prints about each test, and the count above it. Matched rather than streamed,
#: because the runner shares its stdout with the suite and a project's own logging is most of it.
#: Built from the manifest's own vocabulary rather than typed out. It was spelled by hand here for
#: the FOURTH time, and `untouched` was in none of them — so an adapter that had learned to tell
#: *read it and ran none of it* from *touched it in no way at all* had the second answer dropped
#: on the floor by the reader, silently, in the core rather than in either adapter.
_FACTS = "|".join(re.escape(word) for word in sorted(GROUNDING))
GROUNDING_LINE = re.compile(rf"^(grounded \d+ test\(s\)|   (?:{_FACTS})\s)")

#: One test's grounding, with the word captured so the run can be counted by it rather than
#: recited. The count is what a mature suite wants; `--tests` recovers the recital.
PER_TEST = re.compile(rf"^   ({_FACTS})\s")

#: How long a Java suite may run before the launcher stops waiting. The runner ends its own process
#: when the manifest is written (`dev07-1-3`), so reaching this means the suite itself did not finish.
SUITE_TIMEOUT = 3600


def _clear_stale(manifest: Path) -> None:
    """Remove any manifest before the run, so one found afterwards was produced BY the run.

    `is_file()` was the only evidence a run produced anything, and a manifest left by an earlier
    run satisfies it. A board derived from that reports the previous run's stories as proven now,
    which is `dev05`'s "derived from something that ran" quietly reading a different something.

    It is also how a failure that reproduced on every clean checkout stayed invisible on every
    developer machine: the observer died, the manifest from the last working run answered in its
    place, and the board came back green — on the one tree where the evidence was already there.
    CI was the first environment with nothing left over, so CI was where it finally showed.
    """
    manifest.unlink(missing_ok=True)


#: How long an observed run goes quiet before it starts saying so, and how often after that.
#: Observation costs wall time in proportion to what a test *calls* rather than what it claims, so a
#: suite touching a driver or a migration engine can take minutes where it took seconds. That is a
#: cost, and a cost said out loud is a different thing from a hang: measured: a board
#: that had been running for ten minutes and printed nothing was read as broken and abandoned twice.
HEARTBEAT_SECONDS = 20


def _heartbeat(what: str, say, progress: Path | None = None, unit: str = "tests",
               label: str = "java") -> "tuple":
    """Say where a long run has got to, so an operator can decide whether to wait.

    **A heartbeat that only repeats itself explains why a run is slow and never where it is.**
    Measured: 9h46m in which position could only be had by grepping the raw output,
    remaining time was unestimable at every point, and the run was killed at a scheduling cap —
    possibly minutes from the evidence it was about to produce. An operator who cannot estimate
    completion will kill correct runs, and the method loses its answer at the moment it had one.

    So the contract is *done / discovered*, plus a rate and an estimate once there is enough to
    compute one. The estimate is deliberately arithmetic and unqualified — tests are not uniform
    and it will be wrong — because a wrong estimate that moves is decidable and no estimate is not.
    """
    import threading
    import time

    started, stop = time.monotonic(), threading.Event()

    def position() -> str:
        return _position(progress, time.monotonic() - started, unit)

    def tick():
        while not stop.wait(HEARTBEAT_SECONDS):
            waited = int(time.monotonic() - started)
            where = position()
            if where:
                say(f"{label}: {what} running, {waited}s{where}")
            elif progress is not None:
                # A position was expected and has not arrived. The run is still starting up —
                # discovering tests, or building the plan — and saying so is better than a fraction
                # nobody measured.
                say(f"{label}: {what} running, {waited}s — starting up")
            else:
                # NO POSITION IS EXPECTED AT ALL, which is not the same as one not having arrived.
                # This said "discovering tests" for both, so a phase that discovers nothing —
                # mutation, which is compiling and running mutants — reported an activity it was
                # not performing, in the phase that runs longest and is least able to afford it.
                say(f"{label}: {what} running, {waited}s")

    watcher = threading.Thread(target=tick, daemon=True)
    watcher.start()
    return stop, watcher


def _position(progress: Path | None, elapsed: float, unit: str) -> str:
    """How far a phase has got, or nothing when it has not said yet.

    A free function so it can be checked without waiting out a heartbeat interval: the formatting
    is the part that is easy to get wrong — a phase counting mutants and saying *tests*, or a rate
    rounding to `0.1` where the useful fact is `~4.3s each` — and a test that has to sleep twenty
    seconds to see it is a test that gets skipped instead of run.
    """
    if progress is None:
        return ""
    try:
        done, discovered, _ = progress.read_text().split()
    except (OSError, ValueError):
        # Not written yet, or caught mid-write. Either way this tick has no position to add.
        return ""
    done, discovered = int(done), int(discovered)
    if discovered < 1:
        # No total was found (a discovery that failed where the run itself did not): the count is
        # still true and still decides whether anything is moving, so it is said without a fraction.
        return f" — {done} {unit} done" if done >= 1 else ""
    share = f"{done}/{discovered} {unit} ({done * 100 // discovered}%)"
    if done >= discovered:
        # Nothing is left to estimate, and a countdown to zero beside a phase that goes on (a
        # mutation pass after the suite, in the one process) would read as a run that has stalled.
        return f" — {share}, finished"
    if done < 1 or elapsed < 1:
        return f" — {share}"
    left = (discovered - done) * elapsed / done
    # RATE OR PACE, whichever reads. A suite runs tests at tens per second and a rate is the
    # natural form; a mutation phase spends seconds on each one, and `0.1 mutants/s` is a rounding
    # of a number nobody wanted — `~4.3s each` is the same fact, legible.
    rate = done / elapsed
    pace = f"{rate:.1f} {unit}/s" if rate >= 1 else f"~{elapsed / done:.1f}s each"
    return f" — {share}, ~{_duration(left)} left at {pace}"


def _duration(seconds: float) -> str:
    """Coarse on purpose: `~2h` is what a decision to wait or not is made on, and `~1h58m12s`
    invites a precision this estimate does not have."""
    seconds = int(seconds)
    if seconds < 90:
        return f"{seconds}s"
    if seconds < 5400:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"


def _process_tree(root: int) -> list[int]:
    """Every process under ``root`` right now, deepest last. Empty where the table cannot be read."""
    try:
        table = subprocess.run(["ps", "-eo", "pid=,ppid="], capture_output=True, encoding="utf-8",
                               errors="replace", timeout=10).stdout.splitlines()
    except (OSError, subprocess.SubprocessError, KeyboardInterrupt):
        # A second Ctrl-C while the tree is being read must not abandon the stop: the runner alone
        # is still better than nothing, and the caller signals the one it was given regardless.
        return []
    parents: dict[int, list[int]] = {}
    for line in table:
        pair = line.split()
        if len(pair) == 2 and pair[0].isdigit() and pair[1].isdigit():
            parents.setdefault(int(pair[1]), []).append(int(pair[0]))
    found, pending = [], [root]
    while pending:
        for pid in parents.get(pending.pop(), []):
            if pid not in found:
                found.append(pid)
                pending.append(pid)
    return found


def _spawn(*args, **kwargs) -> subprocess.Popen:
    """`subprocess.Popen`, except that what the child goes on to start is kept track of.

    A process's link to its parent does not outlast the parent, and an interrupt takes the parent
    first: Ctrl-C reaches every process of the terminal's foreground group, so `dotnet test` can
    already be leaving when the launcher reads the tree to stop it, and the test host it started is
    then nobody's child and is not found. What survives that is a container the family is put in at
    the start, which the launcher can then end whole (`_stop_tree`).

    Elsewhere than Windows that is a process group of its own, which the child leads and everything
    it starts stays in whoever its parent has since become — and which, being no longer the
    terminal's, is not sent the keyboard's interrupt: the launcher is, and stops the family itself,
    once, instead of the family and the launcher racing each other to it. On Windows it is a job
    object, set to end with this process, so a launcher that is killed leaves nothing behind either.
    """
    if os.name != "nt":
        kwargs.setdefault("start_new_session", True)
    child = subprocess.Popen(*args, **kwargs)
    if os.name == "nt":
        child._plumb_job = _job_holding(child.pid)
    elif kwargs.get("start_new_session"):
        child._plumb_group = child.pid
    return child


def _job_holding(pid: int):
    """A job object, set to end its processes when closed, with `pid` in it; None if it cannot be had.

    Not having one is not a reason to refuse a run — a launcher already inside a job that does not
    nest (Windows 7) is the one case — so `_stop_tree` goes on to the tree read it always did.
    """
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Counters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Counters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    kill_on_close, extended_limits = 0x2000, 9
    set_quota, terminate = 0x0100, 0x0001            # PROCESS_SET_QUOTA, PROCESS_TERMINATE
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        return None
    info = Extended()
    info.BasicLimitInformation.LimitFlags = kill_on_close
    process = kernel.OpenProcess(set_quota | terminate, False, pid)
    if (not process or not kernel.SetInformationJobObject(job, extended_limits, ctypes.byref(info),
                                                          ctypes.sizeof(info))
            or not kernel.AssignProcessToJobObject(job, process)):
        if process:
            kernel.CloseHandle(process)
        kernel.CloseHandle(job)
        return None
    kernel.CloseHandle(process)
    return job


def _end_job(child: subprocess.Popen) -> None:
    """End every process in the child's job, however far from it they have since been re-parented."""
    job = getattr(child, "_plumb_job", None)
    if job:
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateJobObject(job, 1)


def _stop_tree(child: subprocess.Popen) -> None:
    """Stop ``child`` and everything it started (`dev07-1-3-ur12`).

    `subprocess.run` kills the one process it started on the way out, and `dotnet test` starts the
    VSTest console, which starts the test host: killing the first re-parents the other two to init,
    where they go on running tests against a build the next board reads. The tree is read *before*
    anything is signalled, because once the parent is gone the link to its children is gone with it.
    Asked first and told after a short wait, since a test host in the middle of a test is not always
    listening, and one that is stopped cannot hear a request at all.
    """
    import signal
    import time

    if os.name == "nt":
        _end_job(child)
        # Still asked of `taskkill`, for a child that is in no job (`_job_holding` said so) and for a
        # family that has not been through `_spawn`.
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(child.pid)], capture_output=True)
        return
    group = getattr(child, "_plumb_group", None)
    # Both: the group is whoever is still in it, and the tree is whoever left it (a test that made a
    # session of its own) but is still somebody's descendant.
    family = [child.pid, *_process_tree(child.pid)]
    for sig, grace in ((signal.SIGTERM, 5.0), (signal.SIGKILL, 5.0)):
        if group is not None:
            try:
                os.killpg(group, sig)
            except OSError:
                pass
        for pid in family:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        deadline = time.time() + grace
        while time.time() < deadline:
            child.poll()
            if not any(_alive(pid) for pid in family) and not _group_alive(group):
                return
            time.sleep(0.05)


def _group_alive(group: int | None) -> bool:
    """Whether any process is still in the group, a zombie not counting (nobody is left to wait on it)."""
    if group is None:
        return False
    try:
        members = [name for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        try:
            os.killpg(group, 0)                  # no /proc to read: the group answers for itself
            return True
        except OSError:
            return False
    for name in members:
        try:
            with open(f"/proc/{name}/stat") as stat:
                state, _parent, pgrp = stat.read().rsplit(")", 1)[1].split()[:3]
        except (OSError, ValueError):
            continue                             # it went between the listing and the read
        if int(pgrp) == group and state != "Z":
            return True
    return False


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # A process that has exited and not yet been waited on still answers; a zombie is gone.
    try:
        with open(f"/proc/{pid}/stat") as stat:
            return stat.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


def _stop_and_restore(child, work: Path, say: Callable[[str], None]) -> None:
    """Take a child down with everything it started, then put back whatever it had parked a
    mutant over. The child is the JVM, or the Python adapter.

    The JVM is stopped *first*: a process still running can write the mutant again after the
    original is back. It is asked, then told, because a suite holding a non-daemon executor does not
    always leave when asked. Recovery is the one the next board performs (`restore`), run now so
    the interrupted user is not left to find a rewritten source with `git status`.
    """
    if child is not None and child.poll() is None:
        # The whole tree (`dev07-1-3-ur12`): a test that started a process of its own, and the pytest
        # that judges each mutant, are the child's children, and stopping only the child hands them
        # to init to run on against the source about to be put back.
        _stop_tree(child)
        child.wait()
    recovered = restore(work)
    if recovered is not None:
        say(RECOVERED.format(path=recovered))
