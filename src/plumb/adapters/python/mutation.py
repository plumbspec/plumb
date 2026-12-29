"""Chapter 4's check: does the story's tests actually *check* the code? (``dev07-2-3``)

Grounding proves the code was **used** (chapter 3). This is the narrower guard on what grounding
cannot see — a test that runs the production code and asserts nothing about it, the
assertion-meaningfulness residue chapter 1 names and declines to claim (``dev07-4-2``). Break the
code; a test citing the story must notice.

**It finds real defects.** Applied to this project it has caught tests that could not fail and
code no test reached, on work that a full green suite had already signed off. So the question is
never whether to run it — it is **when**, and that is a question about cost:

* A mutant costs one **test run**, and a story's mutants are run against **only the tests citing
  that story** — not the suite (``dev07-2-1``). That is the whole reason this is affordable at all.
* Even so, the multiplier is large. Measured on Plumb itself — a small project whose tests run in
  fractions of a second — the suite takes ~11s and one full pass takes **45 minutes, 177x that**.
  Where the tests are slower, so is every one of the thousands of runs. Nothing here makes that
  cheaper; what it does is let a caller **see the price before paying it** (:func:`plan`), so the
  decision is made with a number rather than a guess.
* Which is why the honest place for it is a story or two at a desk, or a nightly pass — and why
  it is opt-in (``dev07-2-2``). Not because it is optional: because it is not a thing you leave on by
  accident.

The result is a **score**, not a verdict (``dev07-2-4``). A story's tests routinely run far more code
than they check, so "did any mutant survive?" is *yes* for almost every honest test and carries
almost no information; ``12/40`` and ``39/40`` do not mean the same thing and must not read the
same. It stays advisory whatever the numbers say (``dev07-2-4``) — an equivalent mutant is
indistinguishable from a real survivor (``dev07-2-4``).

What is not done here is limiting the pass to what *changed* since last time. That needs a
definite diff and the mechanism is open (``dev07-2-1``); it is also the single biggest lever on the
cost above, which is why it is worth naming rather than quietly omitting.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tempfile
import threading
import tokenize
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from plumb import mutationwire
from plumb.adapters.python import mutants as rules
from plumb.adapters.python import outcomes as outcomes_module
from plumb.core import mutate
from plumb.adapters.python.surface import ProductionSurface
from plumb.core.manifest import Manifest, Mutation, Survivor

#: A mutant can make a loop never terminate — negating a ``while`` condition is one of three
#: operators — so every run is bounded. A timeout counts as **killed**: the tests did not complete
#: against the broken code, which is the opposite of passing over it unmoved.
TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class OptIn:
    """``dev07-2-2`` — mutation runs when a project asks for it, and not before.

    Named rather than passed as a bare boolean so the default lives in one place and reads as the
    decision it is. Config for the same reason grounding takes its surface from config
    (``dev07-1-3``): the artifact under test never imports the thing judging it.
    """

    enabled: bool = False

    @classmethod
    def from_config(cls, config) -> "OptIn":
        """Absent means off, which is the whole of ``dev07-2-2``."""
        return cls(enabled=config.mutation)


@dataclass(frozen=True)
class Target:
    """One production file, and the functions in it the story's tests drove."""

    path: Path
    module: str
    qualnames: tuple[str, ...]


@dataclass(frozen=True)
class Plan:
    """What one story's mutation pass would run — **before** any of it runs.

    Separate from doing it because the cost is the decision. A caller that cannot ask "how much"
    without paying it can only find out by starting, and a run that takes hours is exactly the
    one nobody should start blind.

    It holds what the adapter knows — the tests and the code they drove — and **no count**: how many mutants that code makes is
    the core's, read off the sites the worker serves, so the price means the same thing on every adapter (``dev07-2-2-sr1``).
    """

    story: str
    tests: tuple[str, ...]
    targets: tuple[Target, ...]
    #: The production roots the targets were located under: what a worker needs to find the same members again.
    roots: tuple[Path, ...] = ()

    @property
    def runnable(self) -> bool:
        """Whether there is anything to ask: tests to run and code they drove. Whether that code holds a site to mutate is
        the worker's to say, once the pass is started."""
        return bool(self.targets and self.tests)


def scope(wired: tuple[str, ...], surface: ProductionSurface) -> tuple[Target, ...]:
    """``dev07-2-1`` — the grounded code, grouped by the file that holds it.

    The input is the trace's ``executed_under_entry``: production frames that ran with a declared
    entry point above them. Scoping to the *whole* call tree instead was measurably wrong — it
    pulls in every helper a test brushed past, so almost every story reported a survivor and the
    fact stopped distinguishing anything.

    A project that declares no entry points therefore gets no mutants and no fact, which is the
    same answer grounding gives it (``dev07-1-4``): the question needs a wired system to be asked
    about, and saying nothing is honest where inventing an answer is not.

    It reuses the trace rather than adding a second observation, so no story-to-code map is
    written down — that is the artifact ``dev07-1-4`` refuses to keep, and mutation is not the place
    to smuggle one back in.
    """
    plan: dict[Path, tuple[str, set[str]]] = {}
    for name in wired:
        path = surface.locate(name)
        if path is None:
            continue
        module, _, qualname = name.partition(":")
        plan.setdefault(path, (module, set()))[1].add(qualname)
    return tuple(
        Target(path=path, module=module, qualnames=tuple(sorted(qualnames)))
        for path, (module, qualnames) in sorted(plan.items())
    )


def plan(story: str, tests: tuple[str, ...], wired_by_test: dict[str, tuple[str, ...]],
         surface: ProductionSurface) -> Plan:
    """Cost this story's pass without running any of it.

    The scope is the **union** across every citing test, and every mutant is then run against
    **all** of them. A mutant only one of three citing tests would catch is still caught, and
    ``survived`` comes to mean "no test of this story noticed" rather than "the test I happened
    to pick did not" — which is what the reader assumes it means anyway.
    """
    targets = scope(tuple(sorted({n for t in tests for n in wired_by_test.get(t, ())})), surface)
    return Plan(story=story, tests=tests, targets=targets, roots=surface.roots)


def run(one: Plan, root: Path | str | None = None) -> Mutation | None:
    """Run every mutant in the plan against every citing test, and score it (``dev07-2-3``): one story's pass, which is a
    session of one.

    ``None`` is *not reported* rather than a pass (``dev07-3-3``): a story whose tests drove nothing
    wired, or drove code with no mutable site in it, was never asked the question. A score of
    ``0/0`` would read like an answer.

    Every mutant runs — there is no stopping at the first survivor. Stopping is what a boolean
    could afford, and it is why a boolean was cheap: the run ended early precisely when it had
    learned the least.
    """
    if not one.runnable:
        return None
    with _session({one.story: one}, Path(root) if root is not None else Path.cwd()) as (session, stories):
        done = session.run(stories)
        return done[one.story].mutation if one.story in done else None


@contextmanager
def _session(plans: dict, at: Path):
    """One session over every story worth asking, held open for as long as the caller runs it: ``(session, stories)``.

    Worth asking is the core's reading of the worker's sites: a story whose code holds nothing to mutate is priced at none, is
    not among the ``stories`` and so is neither run nor scored — *not reported*, which is not a pass (``dev07-3-3``).

    The rules, the order, the tally and the putting back are the core's (:mod:`plumb.core.mutate`); what this adapter
    brings is a **worker** in a process of its own (:mod:`plumb.adapters.python.mutationworker`), which the core speaks to
    over the mutation wire: it reports the sites of the union of what the stories scope, writes a mutant to the file it is a
    mutant of, and runs the tests against it in an interpreter of its own. A survivor is named for the reader's next move
    (``dev07-2-4-ur3``), and ``reached`` stays unreported: this pass does not probe whether the mutated expression was
    evaluated, and saying nothing is not a claim it was.

    The worker is started when there is something to run and ended when the caller is done with it, however it is: a
    ``Ctrl-C`` is passed to it as a cancel, and the worker puts the project back before it goes.
    """
    runnable = [(sid, one) for sid, one in sorted(plans.items()) if one.runnable]
    stories = [mutate.Story(sid, one.tests, frozenset(f"{t.module}:{q}" for t in one.targets for q in t.qualnames))
               for sid, one in runnable]
    if not stories:
        yield mutate.Session((), None, None), []
        return
    roots = tuple(dict.fromkeys(root for _, one in runnable for root in one.roots))
    command = (sys.executable, "-m", "plumb.adapters.python.mutationworker", *map(str, roots))
    with mutationwire.connect(command, at) as remote:
        members = sorted(dict.fromkeys(member for story in stories for member in story.scope))
        session = mutate.Session(remote.sites(members), remote.realiser(),
                                 remote.trial(bound_ms=int(TIMEOUT_SECONDS * 1000)), can=remote.can)
        yield session, [story for story in stories if session.plan(story).runnable]


def relative(path: Path, root: Path) -> str:
    """The source file as the board names it: relative to the project where it can be."""
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return str(path)


def fill(manifest: Manifest, wired_by_test: dict[str, tuple[str, ...]],
         surface: ProductionSurface, opt_in: OptIn, root: Path | str | None = None,
         report: Callable[[str], None] | None = None) -> Manifest:
    """Populate every story's mutation slot — only when the opt-in is on (``dev07-2-2``, ``dev07-2-4``).

    Only **passing** citations are run. A failing test kills every mutant it is handed for the
    reason it was already failing, so the score would credit a test for not working — the one
    place mutation could manufacture confidence rather than check it.
    """
    if not opt_in.enabled:
        return manifest
    plans = {sid: plan(sid, tuple(sorted({c.test for c in story.citations if c.ran_and_passed})),
                       wired_by_test, surface)
             for sid, story in manifest.stories.items()}
    at = Path(root) if root is not None else Path.cwd()
    with _session(plans, at) as (session, stories):
        return _filled(manifest, plans, at, report, session, stories)


def _filled(manifest: Manifest, plans: dict, at: Path, report, session, stories) -> Manifest:
    _announce([plans[story.id] for story in stories], at, report, session.distinct(stories))

    # Stories overlap: a helper is driven by the tests of thirty of them, and at one test run per mutant, building
    # its mutants thirty times is the difference between a pass somebody starts and one they abandon. A mutant several
    # stories scope is run once, over every test that could notice it, and each story is read back from its own
    # tests alone (``dev07-2-3-sr11``) — so a story scores what it would were it the only one in the run.
    started, counted = time.perf_counter(), [0]
    # Counted over the stories that will be mutated, not every story cited: one whose tests drove
    # nothing wired is never run, and a counter that stops short of its denominator reads as a run
    # that died part-way.

    def told(sid: str, done) -> None:
        counted[0] += 1
        if report and done.mutation:
            report(f"  [{counted[0]}/{len(stories)}] {sid}: {done.mutation.killed}/{done.mutation.total} killed "
                   f"({time.perf_counter() - started:.0f}s elapsed)")

    scored = session.run(stories, finished=told)
    return replace(manifest, stories={
        sid: replace(story, mutation=scored[sid].mutation if sid in scored else None)
        for sid, story in manifest.stories.items()
    })


def _announce(runnable: list[Plan], root: Path | str | None,
              report: Callable[[str], None] | None, distinct: int) -> None:
    """Say what this will cost before it is spent, in units measured on this machine.

    A floor rather than a forecast, and labelled as one: it is the count times the cost of
    starting a test process here, which every mutant pays before running a single assertion. The
    real figure is higher by however long the citing tests take. Understating is the safe
    direction for a floor — nobody is talked into a run by a number that turns out to be low.
    """
    if report is None:
        return
    # Each mutant once, however many stories scope it (``dev07-2-2-sr3``), as the core counts them.
    total = distinct
    if not total:
        report("mutation: nothing to mutate — no story drove code under a declared entry point")
        return
    floor = _process_floor(runnable[0].tests, Path(root) if root is not None else Path.cwd())
    report(f"mutation: {total} mutants over {len(runnable)} stories — at least "
           f"{_duration(total * floor)} ({floor:.2f}s process floor, measured here), plus however "
           "long the citing tests take")
    report(WORKING_TREE_NOTICE)


#: What the run does to the adopter's tree, said where they can still stop (`dev07-2-2`). The same
#: sentence from every adapter, so what a person learns on one is true on the other.
WORKING_TREE_NOTICE = ("mutation: your source is rewritten in place while this runs — don't commit, "
                       "check out or edit it until it finishes; Ctrl-C puts it back")


def _duration(seconds: float) -> str:
    """Whichever unit a reader can act on. "0 min" is the number that stops being a warning."""
    if seconds < 90:
        return f"{seconds:.0f}s"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} hours"


def _process_floor(tests: tuple[str, ...], root: Path) -> float:
    """Start a test process and collect one story's tests, without running them.

    Measured against a real citing-test set rather than an empty run, because collection is where
    a project's own conftest, plugins and imports get paid, and on a large project that is most of
    the fixed cost. Timing an empty collection would understate by exactly the amount that grows
    with the project — the direction that turns a warning into a surprise.
    """
    started = time.perf_counter()
    _pytest((*tests, "--collect-only", "--no-header"), root)
    return time.perf_counter() - started


#: Where the original is parked while a mutant stands in for it. Named and left in the project
#: root on purpose: if it is still there, something went wrong and the tree needs putting back.
RESCUE = ".plumb-mutation-rescue"


def source_text(path: Path) -> str:
    """A module's text, read as the file says it is encoded: a byte-order mark is not source, and a file that declares
    another encoding is not the platform's default (``dev07-2-3-sr10``). A mutant is written back as UTF-8, which is
    what a rendering with no declaration is."""
    with tokenize.open(path) as handle:
        return handle.read()


class FileRealiser:
    """Writes a mutant to the file it is a mutant of, and puts the file back.

    The original is restored in a ``finally`` by the run, which covers every failure Python can raise — but
    not the process being killed, and mutation runs are long enough that being killed is a normal
    way for one to end. So the original is also written to disk (:data:`RESCUE`) *before* the
    mutant goes down, and only removed once the file is whole again. A run that dies mid-mutant
    leaves that file behind, and the next run refuses to start until it is dealt with.

    This is not hypothetical: an interrupted run on a working copy silently produced a
    *measurement* that was wrong by an order of magnitude, and nothing about it looked wrong.
    In-place mutation buys the thing that matters — the tests run against the project exactly as
    it is, with its own imports, plugins and configuration — and this is its price, paid openly.
    """

    def __init__(self, targets: dict, root: Path):
        self._targets, self._root = targets, root

    def realise(self, mutation: mutate.Mutation) -> "FileMutant":
        target = self._targets[mutation.site.file]
        text = rules.render(source_text(target.path), module=target.module, mutation=mutation)
        return FileMutant(mutation, target.path, text, self._root / RESCUE)


class FileMutant:
    def __init__(self, mutation: mutate.Mutation, path: Path, text: str, rescue: Path):
        self.mutation, self._path, self._text, self._rescue = mutation, path, text, rescue
        self._original: bytes | None = None

    def apply(self) -> None:
        self._original = self._path.read_bytes()
        self._rescue.write_bytes(str(self._path).encode() + b"\n" + self._original)
        self._path.write_text(self._text, encoding="utf-8")

    def revert(self) -> None:
        """The file's own bytes, whatever its encoding and its line endings (``dev07-2-3-sr10``)."""
        if self._original is None:
            return
        self._path.write_bytes(self._original)
        self._rescue.unlink(missing_ok=True)


def _pytest(args: tuple, root: Path, *, outcomes: Path | None = None, groups: tuple = (),
            bound: float = TIMEOUT_SECONDS, stop: threading.Event | None = None) -> int | None:
    """Run pytest in a fresh interpreter, and say how it ended: its exit status, or ``None`` where it reached the bound.

    A subprocess because a mutant has to be *imported*, and this process already holds the original module object. The
    recorder plugin is loaded only when there is somewhere to write what it sees. ``stop`` ends the run early, for a client
    that has asked it to; what comes back from a stopped run is nobody's to read.
    """
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}   # a cached .pyc keyed to the original would be a mutant that never ran
    command = [sys.executable, "-m", "pytest", *args, "-q", "-p", "no:cacheprovider"]
    if outcomes is not None:
        # After the project's own path, so its modules are never shadowed by the tool's.
        here = str(Path(__file__).resolve().parents[3])
        env["PYTHONPATH"] = os.pathsep.join(p for p in (env.get("PYTHONPATH"), here) if p)
        env[outcomes_module.OUTCOMES] = str(outcomes)
        env[outcomes_module.GROUPS] = json.dumps([list(group) for group in groups])
        command += ["-p", "plumb.adapters.python.outcomes"]
    process = subprocess.Popen(command, cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    finished = threading.Event()

    def watch() -> None:
        while not finished.is_set():
            if stop.wait(0.05):
                process.kill()
                return

    if stop is not None:
        threading.Thread(target=watch, daemon=True).start()
    try:
        return process.wait(timeout=bound)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        return None
    finally:
        finished.set()


class PytestTrial:
    """Runs the citing tests against a mutant, and reports what each of them did.

    A test is *noticed* when it failed, *unfinished* when the run reached its bound while it was running, *unstarted*
    when the run ended before it began — because the bound was reached, or because every story already had its kill —
    and otherwise it passed. A test id that names several (a parametrized test, a class, a file) is judged by all of
    them: failed if any failed, finished only when every one did.
    """

    def __init__(self, root: Path, bound: float = TIMEOUT_SECONDS, stop: threading.Event | None = None):
        self._root, self._bound, self._stop = root, bound, stop

    def run(self, mutant, tests: tuple, groups: tuple = ()) -> mutate.Results:
        if not tests:
            return mutate.Results()          # pytest given nothing to run runs everything it can find, which is not nothing
        with tempfile.TemporaryDirectory() as scratch:
            record = Path(scratch) / "outcomes.tsv"
            record.touch()
            status = _pytest(tests, self._root, outcomes=record, groups=groups, bound=self._bound, stop=self._stop)
            seen = _read(record)
        return _results(tests, seen, status)


def _read(record: Path) -> tuple[list, set, dict]:
    collected, started, done = [], set(), {}
    for line in record.read_text(encoding="utf-8", errors="replace").splitlines():
        fields = line.split("\t")
        if fields[0] == "collected" and len(fields) == 2:
            collected.append(fields[1])
        elif fields[0] == "start" and len(fields) == 2:
            started.add(fields[1])
        elif fields[0] == "done" and len(fields) == 3:
            done[fields[1]] = fields[2] == "failed"
    return collected, started, done


def _results(tests: tuple, seen: tuple, status: int | None) -> mutate.Results:
    collected, started, done = seen
    noticed, unfinished, unstarted = set(), set(), set()
    for test in tests:
        ids = [i for i in collected if outcomes_module.covers(test, i)]
        if any(done.get(i) for i in ids):
            noticed.add(test)
        elif ids and all(i in done for i in ids):
            continue                                        # every one of them ran, and none failed
        elif status is None:                                # the run reached its bound
            (unfinished if any(i in started for i in ids) else unstarted).add(test)
        elif ids and status in (0, 1):                      # a run that stopped early: nothing more was needed of it
            unstarted.add(test)
        else:                                               # collected nothing, or the process itself broke
            noticed.add(test)
    return mutate.Results(noticed=frozenset(noticed), unfinished=frozenset(unfinished), unstarted=frozenset(unstarted))


class InterruptedRun(RuntimeError):
    """A previous mutation run died with a mutant still on disk."""


#: What a caller says when it puts a file back, so the two things a reader needs — that a run
#: died, and which file it was — arrive together and in the same words wherever it happens.
RECOVERED = "mutation: put back {path} — a previous run was interrupted mid-mutant"


def restore(root: Path | str | None = None) -> Path | None:
    """Put back whatever an interrupted run left mutated, and say which file it was.

    Called **before the tests run**, not before the next mutation pass — which is the ordering the
    obvious placement gets wrong. A leftover mutant corrupts the *test run* first of all, and by
    the time a mutation pass wants the file, every fact in the manifest was already measured
    against broken code. Recovering then puts the tree right and leaves the answer wrong.

    Automatic rather than an instruction, because the failure this guards against is silent: a
    mutated source still imports, still runs, and answers every question slightly wrong.
    """
    at = Path(root) if root is not None else Path.cwd()
    rescue = at / RESCUE
    if not rescue.is_file():
        return None
    target, _, original = rescue.read_bytes().partition(b"\n")
    path = Path(target.decode())
    path.write_bytes(original)
    rescue.unlink()
    return path
