"""Chapter 3's mechanism: a language-native per-test trace (``dev07-1-3``).

The runtime's own tracing around a single test — never a third-party coverage tool. Plumb
needs one narrow answer, so it owns a tiny trace and nothing more.

The trace records **two** kinds of contact with the production artifact, because the call
tree alone cannot tell a structural rule from a test that did nothing:

* **executed** frames — production code the test ran, and whether any of it ran under a
  declared entry point;
* **reads** — production files the test opened as *data*, which is what a rule over
  dependency direction, containment or format actually does.

It also records **edges** — production-to-production ``(caller, callee)`` pairs — which chapter 3
does not use and must not start using. Grounding asks whether an entry point was above a frame, and
that question is answered by the two observations above. Edges are here because the executed set
says *which* parts of the system a test touched and cannot say *how they are joined*, and nothing
else in the tool observes the joins. What consumes them is `dev07-1-3`.

Deriving the grounding fact from this (``dev07-1-4``) is deliberately *not* here. A probe showed
the current four-value vocabulary is unstable for import-touching tests, so the trace exposes
the observations and the vocabulary settles separately. Nothing here presumes the answer.
"""

from __future__ import annotations

import sys
import threading
import weakref
from contextlib import contextmanager
from pathlib import Path
from dataclasses import dataclass, field
from types import FrameType
from typing import Iterator

from plumb.adapters.python import doors
from plumb.adapters.python.doors import lend
from plumb.adapters.python.surface import ProductionSurface, qualname_of

# The tracer's own frames, which must never appear in what it observes. Reading a file fires the
# audit hook, and the hook plus the context manager live *here* — inside any project whose
# production root contains Plumb. So a test that purely reads an artifact as data, which is the
# definition of `inert` (`dev07-1-4`), recorded `plumb.adapters.python.trace:tracing` as executed and read as
# UNGROUNDED. That broke structural stories specifically, and only when Plumb traced itself.
# An observer that shows up in its own observation is measuring the wrong thing.
#
# The module that lends what a child needs is part of the same machinery: its wrapper around
# `subprocess.Popen` runs inside any test that starts a process.
_SELF = frozenset({__file__, str(Path(__file__).resolve()),
                   doors.__file__, str(Path(doors.__file__).resolve())})

#: How far up the stack ``_note_edge`` looks for the calling production frame. Four covers a
#: decorator, a comprehension or a generator between two production frames; beyond that the caller
#: is far enough away that the edge says more about the intervening machinery than about the system.
CALLER_SEARCH_DEPTH = 4

#: Which hook a window observes with (`dev07-1-3-sr18`). `sys.monitoring` (3.12 and up) lets a code
#: object's events be switched off once, so code that is not production costs a run one event in
#: total; `sys.settrace`, which every supported runtime carries, pays for every call to it. Both
#: record the same trace — `tests/test_instruments.py` holds them to it — so the choice is cost
#: alone and no fact depends on it.
INSTRUMENT = "monitoring" if hasattr(sys, "monitoring") else "settrace"

# An audit hook cannot be removed once installed, so exactly one is added at import and it
# consults whichever recorder is active. Installing per-test would leak a hook per test.
_active: "_Recorder | None" = None
_hook_installed = False


def _audit(event: str, args: tuple) -> None:
    if _active is None or event != "open" or not args:
        return
    target = args[0]
    if isinstance(target, bytes):
        target = target.decode("utf-8", "replace")
    if isinstance(target, str):
        _active.note_read(target)


def _install_audit_hook() -> None:
    global _hook_installed
    if not _hook_installed:
        sys.addaudithook(_audit)
        _hook_installed = True


@dataclass(frozen=True)
class Trace:
    """What one test did to the production artifact — observations, not a verdict."""

    executed: tuple[str, ...]
    reads: tuple[str, ...]
    ran_under_entry_point: bool
    #: The subset of ``executed`` that ran with a declared entry point above it. Grounding needs
    #: only the *whether* above; this is the *which*, and it is what mutation is scoped to
    #: (``dev07-2-1``). The distinction is the difference between mutating the wired system a test
    #: drove and mutating every helper it happened to touch on the way past.
    executed_under_entry: tuple[str, ...] = ()
    #: Did any production frame run with *no* entry point above it? Grounding is a property of
    #: the whole test (``dev07-1-4``), so a test that drives an entry point and also exercises
    #: unreachable code still grounds — this is what makes that visible (``dev07-1-4``).
    ran_outside_entry_point: bool = False
    #: Which declared entry points this test came in through, **outermost** (``dev07-1-4``) — a door is
    #: recorded when it is entered from outside any open window, so entering one already inside
    #: another adds nothing. ``ran_under_entry_point`` above says *whether*; this says *which*, which
    #: is the question a flat project-wide ``entry_points`` set cannot otherwise answer.
    entered_through: tuple[str, ...] = ()
    #: Could this observation account for every thread? ``sys.settrace`` is per-thread, so with
    #: other threads live an empty call tree means "nothing ran *here*", which is not the same
    #: claim as "nothing ran" (``dev07-1-4``).
    accounted_for_all_threads: bool = True
    #: Production-to-production ``(caller, callee)`` pairs. Grounding needs none of this — it asks
    #: only *whether* an entry point was above the frame — so nothing here reads it. It exists
    #: because the set of executed frames says which parts of the system a test touched and cannot
    #: say how they are joined, and joins are what a seam is drawn between.
    #:
    #: **A set, and the weight is given up deliberately** (``dev07-1-3``). Repeats would say how often
    #: an edge was taken, and the Java instrument cannot count them without paying per call where it
    #: currently pays per site. Rather than let the two adapters disagree, neither counts. The loss
    #: is small: measured across this repository, how many calls arrive at a module correlates with
    #: how often that module is tested at r = 0.78, so a raw count is largely a reading of test
    #: effort. In first-observation order, which a set cannot promise and a reader diffing two runs
    #: needs.
    edges: tuple[tuple[str, str], ...] = ()

    @property
    def touched_nothing(self) -> bool:
        """Neither ran nor read production code. `assert True` lands here — and today's
        spec would call it `inert` and let it prove a structural story."""
        return not self.executed and not self.reads


@dataclass
class _Recorder:
    """Collects frames via ``sys.settrace`` and reads via the audit hook."""

    surface: ProductionSurface
    executed: list[str] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    under_entry: list[str] = field(default_factory=list)
    #: Doors entered from outside any open window, in the order they were first used (`dev07-1-4`).
    #: A list rather than a set so a test driving two entrances reads in the order it drove them.
    entered_through: list[str] = field(default_factory=list)
    #: A dict used as an ordered set: membership is the whole of what `dev07-1-3` asks for, and
    #: insertion order is kept because a run whose output reorders for no reason cannot be diffed.
    edges: dict[tuple[str, str], None] = field(default_factory=dict)
    #: **Per thread, and a mutable box inside a `threading.local`** (`dev07-1-3`). Entry depth is
    #: walked up on entering a declared entry point and down on leaving it, which is meaningful for
    #: one call stack and meaningless shared across several: two threads interleaving inside a
    #: window leave it at a value neither produced, and `ran_under_entry_point` is read from it.
    #: The Java probe holds the same thing as a `ThreadLocal<int[]>`, for the same reason.
    _depth: "threading.local" = field(default_factory=threading.local)
    #: Threads this window is entitled to watch: the one it opened on, plus any started from a
    #: watched thread. Weak, so a finished thread is not held alive by having been observed.
    _watching: "weakref.WeakSet" = field(default_factory=weakref.WeakSet)
    _under_entry: bool = False
    _outside_entry: bool = False
    #: The threads doing their own bookkeeping right now, by ident. **Per thread** (`dev07-1-3-sr05`):
    #: a single flag set while one thread noted a read blinded the window on every other thread,
    #: and a pool worker's whole task went unrecorded. A set, so the ordinary case — nobody busy —
    #: costs one truth test on every event. Kept so the recorder never observes itself.
    _busy: set = field(default_factory=set)
    #: Set when the window closes. `sys.settrace` cannot be cleared on somebody else's thread from
    #: here, so a watched thread detaches itself on its next event instead. Without it a pooled
    #: worker stays bound to a sealed recorder and reports the next submitter's work into it.
    _closed: bool = False
    _other_threads: bool = False
    #: qualnames belonging to the machinery that *starts* the trace. A caller that brackets a
    #: test from inside its own frame — a pytest hookwrapper does exactly this — is resumed
    #: while tracing is live, so its frame lands in the very call tree it is collecting.
    _ignore: frozenset[str] = frozenset()
    #: Observed through `sys.monitoring` rather than `sys.settrace` (`dev07-1-3-sr18`).
    _monitored: bool = False
    #: A door was entered by something this window did not start — a thread that was already
    #: running, or a process a test started (`dev07-1-4-ur9`). Credited by the window the entry fell
    #: in, not by who made it, so it carries nothing but the entry (`dev07-1-4-sr8`).
    _credited: bool = False

    def note_read(self, filename: str) -> None:
        """Record a read, without the recording itself becoming something to record.

        Python suppresses tracing *inside* the trace function, so frames it creates are safe.
        The **audit hook is a separate mechanism and gets no such protection**, so the ownership
        check this makes — which lives in :mod:`plumb.adapters.python.surface` — was being traced as production
        code the test ran. Excluding this module alone was not enough for that reason.
        """
        me = threading.get_ident()
        self._busy.add(me)
        try:
            if self._owns(filename):
                self.reads.append(filename)
        finally:
            self._busy.discard(me)

    def _stepped_aside(self) -> bool:
        """Is this thread in the recorder's own bookkeeping?"""
        return bool(self._busy) and threading.get_ident() in self._busy

    def _owns(self, filename: str) -> bool:
        # The surface remembers the answer for the whole run (`dev07-1-3-nfr1`).
        return self.surface.owns(filename)

    def watch(self, thread) -> None:
        """Take responsibility for a thread, from the side that knows (`dev07-1-3`).

        Called on the **starting** thread, before the new one runs anything — which is the only
        side that can answer whether a window was open, exactly as the Java probe marks the
        receiving thread from inside `Thread.start`.
        """
        self._watching.add(thread)

    def _opened(self) -> dict:
        """This thread's doors entered in this window and not yet left, per code object.

        `sys.monitoring` reports every return, where `sys.settrace` hands one only to a frame it was
        asked about; counting the doors entered is how the two close the same windows."""
        opened = getattr(self._depth, "opened", None)
        if opened is None:
            opened = self._depth.opened = {}
        return opened

    def _here(self) -> list:
        """This thread's entry depth, as a one-element box."""
        box = getattr(self._depth, "box", None)
        if box is None:
            box = self._depth.box = [0]
        return box

    def _mine(self) -> bool:
        """Is this thread one this window may watch? Decided once, then remembered.

        `threading.settrace` installs this recorder on **every** thread created while it is set,
        which is broader than `dev07-1-3` allows. The narrowing happens here rather than there: a
        thread nobody handed work to detaches itself on its first event and costs nothing after.

        Deciding by *identity* and not by what the first frame looks like matters. A thread's first
        frames are always `threading._bootstrap`, so a rule like *detach on the first
        non-production frame* detaches from every thread before it reaches production code — which
        benchmarks beautifully and records nothing.
        """
        decided = getattr(self._depth, "mine", None)
        if decided is None:
            decided = self._depth.mine = threading.current_thread() in self._watching
        return decided

    def __call__(self, frame: FrameType, event: str, arg: object) -> "_Recorder | None":
        """The global trace hook. **Returning ``None`` is the point**, not an oversight.

        Whatever this returns becomes the *local* trace function for that frame, receiving a
        callback for every line it executes. Returning ``self`` unconditionally — which this did
        — means line-tracing the entire process for the whole traced window. Plumb needs only
        ``call`` events, which arrive here regardless of what a previous frame returned, plus
        ``return`` for entry points so their depth window can close. Everything else is
        answering a question nobody asked, and it cost a 164x slowdown when the traced window
        happened to contain a nested test session.
        """
        if self._stepped_aside():
            return None
        if self._closed or not self._mine():
            # Not ours to watch. Detach from this thread rather than filter it forever.
            sys.settrace(None)
            return None
        code = frame.f_code
        if event == "call":
            if self._passes_by(code):
                return None
            self._enter(code)
            self._note_edge(frame, code)
            # Only an entry point needs its own return event.
            return self if self._is_door(code) else None
        if event == "return" and self._is_door(code):
            self._here()[0] -= 1
        return None

    def _far(self) -> list:
        """The depth of doors entered on **this** thread by a thread this window did not start.

        Its own box, because the one in :meth:`_here` is read by the frame trace of a thread the
        window watches and must mean only that."""
        box = getattr(self._depth, "far", None)
        if box is None:
            box = self._depth.far = [0]
        return box

    def credit_enter(self, code) -> None:
        """A thread this window does not watch entered a door: name it, if it is the outermost.

        Outermost on *that* thread, as for the watched ones: a door reached along the way is not
        where the request arrived (`dev07-1-4-ur3`)."""
        here = self._far()
        if here[0] == 0:
            name = self._name(code)
            if name not in self.entered_through:
                self.entered_through.append(name)
            self._credited = True
        here[0] += 1

    def credit_leave(self) -> None:
        here = self._far()
        if here[0] > 0:
            here[0] -= 1

    def absorb(self, names) -> None:
        """Take in the doors that processes lent this window entered, in the order they said."""
        for name in names:
            if name not in self.entered_through:
                self.entered_through.append(name)
            self._credited = True

    def _passes_by(self, code) -> bool:
        """Code this window never records, on any thread: not production, or the tracer's own."""
        return (code.co_filename in _SELF or qualname_of(code) in self._ignore
                or not self._owns(code.co_filename))

    def _name(self, code) -> str:
        # The surface remembers the answer for the whole run (`dev07-1-3-nfr1`).
        return self.surface.qualify(code)

    def _is_door(self, code) -> bool:
        """Is this frame a declared door? Asked on every production call, so of the remembered name."""
        return self._name(code) in self.surface.entry_points

    def _enter(self, code) -> None:
        name = self._name(code)
        self.executed.append(name)
        here = self._here()
        if name in self.surface.entry_points:
            # Outermost only. Depth is still 0 here, so this frame was entered from outside every
            # open window — the arrival rather than a door reached along the way (`dev07-1-4`). Taking
            # the innermost instead would let a later declaration rewrite the fact for a test that
            # never changed.
            #
            # Read from this thread's box rather than a shared counter (`dev07-1-3`): with a window
            # carried to a thread the work started, "outside every open window" is a question about
            # this call stack, and a counter shared across threads answers it for whichever
            # interleaved last.
            if here[0] == 0 and name not in self.entered_through:
                self.entered_through.append(name)
            here[0] += 1
        if here[0] > 0:
            self._under_entry = True
            self.under_entry.append(name)
        else:
            # Entered with nothing declared above it. The entry point's own frame increments the
            # depth first, so it is never counted here — only code no entry point reached.
            self._outside_entry = True

    def _note_edge(self, frame: FrameType, code) -> None:
        """Record who called this production frame, when the caller is production too.

        **Bounded, because this runs on every production call event.** The nearest production frame
        is usually the immediate parent, but a decorator, a comprehension or a generator puts one
        or two frames of somebody else's code in between, and stopping at ``f_back`` alone loses
        those edges entirely. An unbounded walk is the other error: it makes the cost of a call
        event proportional to stack depth, and this module has already paid once for letting the
        trace hook do more work than it had to.

        Recorded once per distinct pair (``dev07-1-3``), so the cost is per edge and not per call.

        A call arriving from outside the production surface — a test, a framework, the interpreter —
        records no edge. It is a real entry into the system, but its far end is not a node in the
        graph being built, and inventing one would put the test suite's own shape into a drawing of
        the system under it.
        """
        caller = frame.f_back
        for _ in range(CALLER_SEARCH_DEPTH):
            if caller is None:
                return
            parent = caller.f_code
            if parent.co_filename not in _SELF and self._owns(parent.co_filename):
                # A definition calling itself is not a join. Folding an expression into the
                # definition containing it (`dev07-1-3-ur09`) makes one wherever a comprehension or
                # a lambda calls out of its own function.
                #
                # The JVM probe refuses self-edges too, but at a coarser grain: `Pointcut.joins`
                # is handed the two *classes*, so it drops every call whose target is in the
                # calling class — a one-class surface draws no edges there at all. The two
                # adapters are not yet the same rule, which `dev07-1-3-sr08` says they must be.
                names = (self._name(parent), self._name(code))
                if names[0] != names[1]:
                    self.edges[names] = None
                return
            caller = caller.f_back

    def sealed(self) -> Trace:
        return Trace(
            executed=tuple(self.executed),
            reads=tuple(self.reads),
            ran_under_entry_point=self._under_entry or self._credited,
            executed_under_entry=tuple(self.under_entry),
            ran_outside_entry_point=self._outside_entry,
            entered_through=tuple(self.entered_through),
            accounted_for_all_threads=not self._other_threads,
            edges=tuple(self.edges),
        )

    def note_threads(self) -> None:
        """Sampled at both ends of the window rather than watched continuously.

        Deliberately conservative and deliberately cheap: a thread that lived entirely between
        the two samples is missed, and any thread that merely *existed* counts even if it did
        nothing. Both errors push toward `dispatched`, which costs a story the top status and
        never grants it — the only direction a wrong guess is allowed to go here.

        **Uniform across every supported runtime, on purpose.** Python 3.12 added
        ``threading.settrace_all_threads``, which would let this watch the pool threads and answer
        `grounded` or `inert` properly instead of withholding. Using it where available would mean
        the same test on the same code yielding a *different grounding fact* depending on the
        interpreter — into a manifest with no field naming which runtime observed it, so a board
        could mix measurements from instruments it cannot tell apart. Better answers on some
        runtimes are not worth facts that silently disagree across them. When the manifest carries
        provenance, this is the first thing to revisit.
        """
        # A thread this window started is no longer one we cannot speak for: it is watched, so it
        # is accounted for (`dev07-1-3`). Only an unwatched one still withholds toward `dispatched`.
        here = threading.current_thread()
        for other in threading.enumerate():
            if other is not here and other not in self._watching:
                self._other_threads = True
                return


@contextmanager
def _propagating(recorder: "_Recorder") -> Iterator[None]:
    """Carry the window to a thread this work starts and a task it queues (``dev07-1-3``).

    **Two primitives, and they need different answers.** A started thread is named at the moment it
    is started, so the window is filed against the *thread*. A pooled task names no thread at
    submission — the pool picks one later, and the same worker serves every submitter — so filing
    the window under a thread there would hand this test's window to whatever the pool ran next.
    That one is filed against the *task*. The Java probe splits it exactly here, for exactly this
    reason.

    Both wrappers are installed for the traced window and removed after, and each defers to what it
    replaced, so a host that has wrapped these itself is left working.
    """
    # The pool's own `submit`, which `map`, `run_in_executor` and every other way into a thread
    # pool runs (`dev07-1-4-sr5`) — the JVM adapter carries on `ThreadPoolExecutor.execute` for the
    # same reason. `Executor.submit` is the interface, and the pool overrides it, so carrying there
    # followed no task at all. A process pool is not this: its task crosses into another process,
    # and a wrapper would have to be pickled to get there.
    from concurrent.futures import ThreadPoolExecutor

    started, submitted = threading.Thread.start, ThreadPoolExecutor.submit

    def start(thread, *args, **kwargs):
        # On the STARTING thread, which is the only side that knows whether a window is open.
        # **Never while a pool is spinning up a worker.** A pool started inside the window would
        # otherwise have its worker marked as a thread this test started — and that worker outlives
        # the task, serves every other submitter, and is precisely what filing against the task
        # avoids. Measured: without this the recorder stayed bound to the worker after the window
        # closed, and the next thing the pool ran reported into a sealed trace.
        if recorder._mine() and not getattr(recorder._depth, "pooling", False):
            recorder.watch(thread)
        return started(thread, *args, **kwargs)

    def submit(pool, fn, /, *args, **kwargs):
        if not recorder._mine():
            return submitted(pool, fn, *args, **kwargs)
        recorder._depth.pooling = True
        try:
            return submitted(pool, _carrying(recorder, fn), *args, **kwargs)
        finally:
            recorder._depth.pooling = False

    threading.Thread.start, ThreadPoolExecutor.submit = start, submit
    try:
        yield
    finally:
        threading.Thread.start, ThreadPoolExecutor.submit = started, submitted


def _carrying(recorder: "_Recorder", task):
    """Wrap a queued callable so the window travels with it and is released on any path.

    Released in a ``finally`` **by whichever path**: a task that raises has still done the work it
    did, and a window left open would follow that worker into whatever the pool ran next — the
    imprecision this exists to remove, reintroduced by an exception.
    """
    def carried(*args, **kwargs):
        was_traced, was_mine = sys.gettrace(), getattr(recorder._depth, "mine", None)
        recorder._depth.mine = True
        if not recorder._monitored:
            sys.settrace(recorder)
        try:
            return task(*args, **kwargs)
        finally:
            if not recorder._monitored:
                sys.settrace(was_traced)
            recorder._depth.mine = was_mine

    return carried


@contextmanager
def tracing(surface: ProductionSurface,
            ignore: frozenset[str] = frozenset()) -> Iterator["_Recorder"]:
    """Trace one test. Yields the recorder; read ``.sealed()`` after the block.

    Nests by saving and restoring whatever tracer was already installed, so a host that
    traces for its own reasons is left as it was found. That now includes ``threading``'s own
    hook, which is how a thread started inside the window is traced at all: ``sys.settrace``
    binds one thread, and the hook is what a new thread consults when it bootstraps.
    """
    # Lent before anything observes and given back after it stops: setting the environment is the
    # tracer's own work, and where Plumb is its own subject it would otherwise be a test that ran
    # production code no entry point reaches.
    with lend(surface) as lent:
        global _active
        _install_audit_hook()
        monitored = INSTRUMENT == "monitoring" and _claim_tool() is not None
        recorder = _Recorder(surface, _ignore=ignore, _monitored=monitored)
        recorder.watch(threading.current_thread())
        previous_tracer, previous_active = sys.gettrace(), _active
        # Reading the module's global hook back is 3.10 and up, and looked up by name rather than
        # written as an attribute so that it reads as optional to a person and to the floor gate
        # alike. Below 3.10 a host that installed one does not get it returned — the capability the
        # floor cannot carry (`dev07-3-1-sr3`). The per-thread hook above is restored either way.
        read_global_hook = getattr(threading, "gettrace", None)
        previous_hook = read_global_hook() if read_global_hook is not None else None
        _active = recorder
        recorder.note_threads()
        if monitored:
            _open_monitoring(recorder)
        else:
            threading.settrace(recorder)
            sys.settrace(recorder)
        try:
            with _propagating(recorder):
                yield recorder
        finally:
            recorder._closed = True
            if monitored:
                _close_monitoring(recorder)
            else:
                sys.settrace(previous_tracer)
                threading.settrace(previous_hook)
            recorder.note_threads()
            _active = previous_active
            # Last, and after the window has closed: what a process the test started entered is read
            # from a file, and that reading is not something the test did (`dev07-1-4-sr7`).
            recorder.absorb(lent.names())


# ---- `sys.monitoring`, where the runtime has it (`dev07-1-3-sr18`) ---------------------------------
#
# The same observations as `_Recorder.__call__`, mapped event for event onto what `sys.settrace` is
# itself built from on these runtimes: a start, a resume or a throw is its `call`; a return, a yield
# or an unwind is its `return`. The difference is the answer a callback may give. Code that is not
# production returns DISABLE and is never reported again, where `sys.settrace` asks about it on every
# call for the rest of the run.

#: The tool ids no conventional tool is assigned. 0, 1, 2 and 5 are the debugger's, coverage's, the
#: profiler's and the optimizer's, and holding one would turn that tool away.
_FREE_TOOLS = (3, 4)
_tool: "int | None" = None
#: Windows open under `sys.monitoring`, innermost last.
_monitoring: list = []
#: The windows code has been switched off for, as (surface, ignored names): every switched-off
#: location passes by all of them. Switched off is global per location, so it holds only while each
#: open window is one of these. Closing a window keeps that true; opening one for another surface
#: does not, and switches everything back on. None means nothing is switched off.
_switched_off_for: "list | None" = None


def _claim_tool() -> "int | None":
    """A tool id for the run, or None — and None observes through `sys.settrace` instead."""
    global _tool
    if _tool is None:
        monitoring = sys.monitoring
        for tool in _FREE_TOOLS:
            if monitoring.get_tool(tool) is None:
                monitoring.use_tool_id(tool, "plumb")
                events = monitoring.events
                for event in (events.PY_START, events.PY_RESUME):
                    monitoring.register_callback(tool, event, _on_call)
                monitoring.register_callback(tool, events.PY_THROW, _on_throw)
                for event in (events.PY_RETURN, events.PY_YIELD):
                    monitoring.register_callback(tool, event, _on_return)
                monitoring.register_callback(tool, events.PY_UNWIND, _on_unwind)
                _tool = tool
                break
    return _tool


def _production_somewhere(code) -> bool:
    """Is this code production to any open window? Asked **before** which window owns the thread.

    A new thread reports events from inside `threading`'s own bootstrap, before the thread is
    registered, and asking `current_thread()` there makes a stand-in that no window watches — so the
    thread was decided *not mine* and its work went unrecorded. `sys.settrace` never sees that code:
    `threading` installs the hook after registering the thread. Production code always runs later.
    """
    return any(not recorder._passes_by(code) for recorder in _monitoring)


def _owner():
    """The open window this thread reports to: the innermost one watching it, as with
    `sys.settrace`, where an inner window replaces the hook on its own thread and no other."""
    for recorder in reversed(_monitoring):
        if not recorder._closed and recorder._mine():
            return recorder
    return None


def _credit_far(code, owner, entering: bool) -> None:
    """Carry a door entered on a thread a window does not watch to that window (`dev07-1-4-sr6`).

    **Every** open window that does not watch the thread, not only the innermost: a server's thread
    is started inside the board's window around the whole test, so the board watches it, and a
    window the test opens for itself is exactly the one that does not. The owner is left to its own
    frame trace, so a door is never named twice.
    """
    for window in _monitoring:
        if window is owner or window._closed or not window._is_door(code) or window._mine():
            continue
        if entering:
            if not window._stepped_aside():
                window.credit_enter(code)
        else:
            window.credit_leave()


def _switch_off(code, leaving: bool = False) -> bool:
    """May this code's events go for good? When every open window passes it by — or, for a return,
    when it is a door to none of them, since only a door's return closes anything."""
    if not _monitoring:
        return False
    for recorder in _monitoring:
        if not (recorder._passes_by(code) or (leaving and not recorder._is_door(code))):
            return False
    global _switched_off_for
    open_now = [(recorder.surface, recorder._ignore) for recorder in _monitoring]
    _switched_off_for = open_now if _switched_off_for is None else [
        key for key in _switched_off_for if _among(key, open_now)]
    return True


def _among(key, keys) -> bool:
    return any(key[0] is surface and key[1] == ignored for surface, ignored in keys)


def _on_call(code, offset):
    if _switch_off(code):
        return sys.monitoring.DISABLE
    if not _production_somewhere(code):
        return None
    recorder = _owner()
    if recorder is None or len(_monitoring) > 1:  # one window and an owner leaves nobody to credit
        _credit_far(code, recorder, entering=True)
    if recorder is None or recorder._stepped_aside() or recorder._passes_by(code):
        return None
    recorder._enter(code)
    recorder._note_edge(sys._getframe(1), code)
    if recorder._is_door(code):
        opened = recorder._opened()
        opened[code] = opened.get(code, 0) + 1
    return None


def _on_throw(code, offset, exception):
    # The same `call` with the exception beside it. A throw cannot be switched off, so whatever
    # `_on_call` answers is not handed back.
    _on_call(code, offset)


def _leave(code) -> None:
    if not _production_somewhere(code):
        return
    recorder = _owner()
    if recorder is None or len(_monitoring) > 1:
        _credit_far(code, recorder, entering=False)
    if recorder is None or recorder._stepped_aside():
        return
    # Only a door entered in this window closes one, as only a frame `sys.settrace` was asked about
    # is handed its return.
    opened = recorder._opened()
    if opened.get(code):
        opened[code] -= 1
        recorder._here()[0] -= 1


def _on_return(code, offset, value):
    if _switch_off(code, leaving=True):
        return sys.monitoring.DISABLE
    _leave(code)
    return None


def _on_unwind(code, offset, exception):
    # An unwind cannot be switched off — the runtime refuses DISABLE for it.
    _leave(code)


def _open_monitoring(recorder: "_Recorder") -> None:
    global _switched_off_for
    if _switched_off_for is not None and not _among(
            (recorder.surface, recorder._ignore), _switched_off_for):
        # What was switched off was decided without this window, and may be its production code.
        sys.monitoring.restart_events()
        _switched_off_for = None
    _monitoring.append(recorder)
    events = sys.monitoring.events
    sys.monitoring.set_events(_tool, events.PY_START | events.PY_RESUME | events.PY_THROW
                              | events.PY_RETURN | events.PY_YIELD | events.PY_UNWIND)


def _close_monitoring(recorder: "_Recorder") -> None:
    _monitoring.remove(recorder)
    if not _monitoring:
        sys.monitoring.set_events(_tool, 0)


@contextmanager
def watching_reads(surface: ProductionSurface) -> Iterator["_Recorder"]:
    """Record **reads only**, with no frame trace at all (``dev07-4-2``).

    A structural test proves by reading the artifact, and it is entitled to do that reading in a
    fixture — which is where a suite naturally puts it, because the file is the same for every test
    in the module. The call-phase trace cannot see that: setup is somebody else's frames by
    design, so a test that read its subject in a fixture reported having touched nothing, and once
    `inert` became a positive claim it stopped being provable.

    Reads only, and deliberately not frames. *Did this test inspect the artifact* is answered the
    same wherever the open happened; *did production code run under this test* is not, and widening
    the frame trace to fixtures would quietly change what `grounded` and `ungrounded` mean.
    """
    global _active
    _install_audit_hook()
    recorder = _Recorder(surface)
    previous_active = _active
    _active = recorder
    try:
        yield recorder
    finally:
        _active = previous_active


def trace_call(surface: ProductionSurface, fn, *args, **kwargs) -> Trace:
    """Run ``fn`` under the trace and return what it touched."""
    with tracing(surface) as recorder:
        fn(*args, **kwargs)
    return recorder.sealed()
