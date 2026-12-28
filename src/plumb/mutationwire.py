"""The core's side of the mutation wire: it speaks to a language's worker so the engine can run over code it cannot read.

The engine (:mod:`plumb.core.mutate`) takes sites, a *realiser* and a *trial*. A language whose code is mutated in
another process supplies none of the three in this one; a **worker** does, and this module is the three, over a pipe. The
wire is specified by the suite in ``tests/wire_conformance.py``, and this reads exactly what that says a worker may write.

Four small objects, each handed what it touches and none inheriting from another:

* :class:`Channel` is the process and its lines: one request at a time (a worker's ``concurrency`` is 1), answers matched to
  requests by id, and anything that is not an answer to one read as noise and dropped. It is where an interrupt and a bound
  become a ``cancel``, because they are the same act at this level.
* :class:`Remote` is a worker as the engine sees it: its sites, what it can express, and the two ports below.
* :class:`RemoteRealiser` and :class:`RemoteTrial` are the engine's own ``Realiser`` and ``Trial``.

What is *read* is read loosely and what is *sent* is sent exactly. A key, a capability or an enumeration value the core has
never heard of is ignored, never an error, so a worker newer than the core still serves it; a site the core has no word for
is left out and never guessed at. What a worker does that cannot be read at all (an answer that is not an answer, a
process that has gone) is a fault of the worker and is raised as one, never turned into a verdict about the tests.
"""

from __future__ import annotations

import itertools
import json
import queue
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Iterable

from plumb.core.mutate import (Instruction, Kind, Mutation, NegateCondition, NegateValue, NeverMatch, NextValue, NoValue,
                               Relation, ReplaceRelation, Results, Returned, Site, SomeValue)

PROTOCOL = 1

#: How long a trial is bounded when the caller does not say, and how long past its bound a worker is given to answer.
DEFAULT_BOUND_MS = 60_000
GRACE_SECONDS = 30.0
#: How long a worker is given to answer a cancel, or to end when asked to, before it is killed.
STOP_SECONDS = 5.0

CANCELLED = -32800


class WireError(Exception):
    """A worker refused a request, or answered one in a way that is not an answer. ``code`` is its own, where it gave one."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class WorkerLost(Exception):
    """The worker is gone: it could not be started, or it ended with a request unanswered."""


# ---- how things are written -------------------------------------------------------------------------------------------------

_INSTRUCTIONS = {
    ReplaceRelation: "replace_relation", NegateCondition: "negate_condition", NeverMatch: "never_match",
    NegateValue: "negate_value", NextValue: "next_value", NoValue: "no_value", SomeValue: "some_value",
}


def instruction_to_wire(instruction: Instruction) -> dict:
    written = {"type": _INSTRUCTIONS[type(instruction)]}
    if isinstance(instruction, ReplaceRelation):
        written["to"] = instruction.to.value
    return written


def instruction_from_wire(written) -> Instruction:
    """What a client asked a worker to do, as the worker reads it. An instruction it has no word for is refused and never
    guessed at: building the wrong mutant is a false result, and not building one would be counted as killed."""
    kind = written.get("type") if isinstance(written, dict) else None
    for made, name in _INSTRUCTIONS.items():
        if name == kind:
            if made is ReplaceRelation:
                relation = _known(Relation, written.get("to"))
                if relation is None:
                    raise WireError(f"replace_relation to {written.get('to')!r}, which is no relation")
                return ReplaceRelation(relation)
            return made()
    raise WireError(f"no instruction {kind!r}")


def site_to_wire(site: Site) -> dict:
    written = {"kind": site.kind.value, "member": site.member, "file": site.file, "line": site.line, "position": site.position}
    if site.relation is not None:
        written["relation"] = site.relation.value
    if site.returned is not None:
        written["returned"] = site.returned.value
    if site.binds:
        written["binds"] = True
    return written


def mutation_to_wire(mutation: Mutation) -> dict:
    return {"id": mutation.id, "operator": mutation.operator, "site": site_to_wire(mutation.site),
            "instruction": instruction_to_wire(mutation.instruction)}


def mutation_from_wire(written) -> Mutation:
    if not isinstance(written, dict):
        raise WireError("a mutation is an object")
    operator, site = written.get("operator"), site_from_wire(written.get("site"))
    if not isinstance(operator, str) or not operator or site is None:
        raise WireError("a mutation names its operator and the site it changes")
    return Mutation(operator, site, instruction_from_wire(written.get("instruction")))


def _known(enum, value):
    try:
        return enum(value)
    except ValueError:
        return None


def site_from_wire(written) -> Site | None:
    """A site as the worker wrote it, or ``None`` where the core has no word for it.

    A kind it does not know leaves the site out, because no rule could say what to do there. A relation or a return it does
    not know leaves the site in without one, which no rule will touch: the worker found something, and the core will not
    guess what it is.
    """
    if not isinstance(written, dict):
        return None
    kind = _known(Kind, written.get("kind"))
    member, file, line, position = (written.get(key) for key in ("member", "file", "line", "position"))
    if kind is None or not isinstance(member, str) or not isinstance(file, str):
        return None
    if not all(isinstance(number, int) and not isinstance(number, bool) for number in (line, position)):
        return None
    return Site(kind, member, file, line, position, relation=_known(Relation, written.get("relation")),
                returned=_known(Returned, written.get("returned")), binds=written.get("binds") is True)


def results_from_wire(answer) -> Results:
    """What a trial reported. The three lists are required; ``reached`` is not, and its absence is not a claim that none was."""
    if not isinstance(answer, dict):
        raise WireError("a trial's answer is not an object")

    def tests(key: str, *, optional: bool = False):
        value = answer.get(key)
        if value is None and optional:
            return None
        if not isinstance(value, list) or not all(isinstance(test, str) for test in value):
            raise WireError(f"a trial's answer holds {key} as a list of test names, and this is {value!r}")
        return frozenset(value)

    return Results(noticed=tests("noticed"), unfinished=tests("unfinished"), unstarted=tests("unstarted"),
                   reached=tests("reached", optional=True))


# ---- the process and its lines -----------------------------------------------------------------------------------------------


class Channel:
    """A worker's process, spoken to one request at a time."""

    def __init__(self, command: Iterable[str], cwd: Path | None = None):
        self._command = tuple(command)
        self._log = tempfile.TemporaryFile()
        try:
            self._process = subprocess.Popen(self._command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=self._log)
        except OSError as failure:
            self._log.close()
            raise WorkerLost(f"cannot start the worker {self._command[0]!r}: {failure}") from None
        self._ids = itertools.count(1)
        self._waiting: dict = {}
        self._lock = threading.Lock()
        self._ended = False
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        for line in self._process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue                       # not the protocol: a worker's own output, or a test's
            if not isinstance(message, dict) or "method" in message:
                continue
            with self._lock:
                inbox = self._waiting.get(message.get("id"))
            if inbox is not None:
                inbox.put(message)
        with self._lock:
            self._ended = True
            inboxes = list(self._waiting.values())
        for inbox in inboxes:
            inbox.put(None)

    def _send(self, message: dict) -> None:
        try:
            self._process.stdin.write(json.dumps(message).encode() + b"\n")
            self._process.stdin.flush()
        except (OSError, ValueError):
            raise WorkerLost(f"the worker has gone{self._said()}") from None

    def notify(self, method: str, params: dict | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, **({} if params is None else {"params": params})})

    def request(self, method: str, params: dict | None = None, *, wait: float | None = None) -> dict:
        """Ask and return the result. ``wait`` bounds how long to listen: past it, the request is cancelled and a
        :class:`WireError` raised. An interrupt cancels it too, and is raised again once the worker has stopped."""
        id = next(self._ids)
        inbox: queue.Queue = queue.Queue()
        with self._lock:
            if self._ended:
                raise WorkerLost(f"the worker has gone{self._said()}")
            self._waiting[id] = inbox
        try:
            self._send({"jsonrpc": "2.0", "id": id, "method": method, **({} if params is None else {"params": params})})
            try:
                message = inbox.get(timeout=wait)
            except queue.Empty:
                self._abandon(id, inbox)
                raise WireError(f"{method} was not answered in {wait}s and was cancelled") from None
            except BaseException:
                self._abandon(id, inbox)
                raise
        finally:
            with self._lock:
                self._waiting.pop(id, None)
        if message is None:
            raise WorkerLost(f"the worker ended without answering {method}{self._said()}")
        if "error" in message:
            error = message["error"] if isinstance(message["error"], dict) else {}
            raise WireError(str(error.get("message", "refused")), error.get("code"))
        if not isinstance(message.get("result"), dict):
            raise WireError(f"{method} was answered with something that is not a result")
        return message["result"]

    def _abandon(self, id: int, inbox: queue.Queue) -> None:
        """Ask for a request to stop and wait for the worker to say it has; a worker that does not is killed."""
        try:
            self.notify("cancel", {"id": id})
            inbox.get(timeout=STOP_SECONDS)
        except (queue.Empty, WorkerLost):
            self._process.kill()

    def _said(self) -> str:
        try:
            self._log.seek(0, 2)
            self._log.seek(max(0, self._log.tell() - 1000))
            said = self._log.read().decode(errors="replace").strip()
        except (OSError, ValueError):
            return ""
        return f": {said}" if said else ""

    def close(self) -> None:
        """Say goodbye, and see the worker out. Quiet when it has gone already, and safe to say twice."""
        if self._process.poll() is None:
            try:
                self.request("shutdown", wait=STOP_SECONDS)
            except (WireError, WorkerLost):
                pass
        try:
            self._process.stdin.close()
        except OSError:
            pass
        try:
            self._process.wait(STOP_SECONDS)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._log.close()


# ---- the engine's parts ------------------------------------------------------------------------------------------------------


class RemoteMutant:
    """A mutant a worker holds. One the project could not build has no handle, and applying or trying it is nothing."""

    def __init__(self, channel: Channel, mutation: Mutation, handle: str | None):
        self._channel, self.mutation, self._handle = channel, mutation, handle

    @property
    def built(self) -> bool:
        return self._handle is not None

    @property
    def handle(self) -> str | None:
        return self._handle

    def apply(self) -> None:
        if self._handle is not None:
            self._channel.request("mutant.apply", {"mutant": self._handle})

    def revert(self) -> None:
        """Always safe to say. A worker that has gone cannot be told, and there is nothing to raise over the loss that the
        run has not already met: what it left in the tree is in its rescue file."""
        if self._handle is not None:
            try:
                self._channel.request("mutant.revert", {"mutant": self._handle}, wait=STOP_SECONDS)
            except WorkerLost:
                pass


class RemoteRealiser:
    def __init__(self, channel: Channel):
        self._channel = channel

    def realise(self, mutation: Mutation) -> RemoteMutant:
        answer = self._channel.request("mutant.prepare", {"mutation": mutation_to_wire(mutation)})
        if answer.get("built") is not True:
            return RemoteMutant(self._channel, mutation, None)
        handle = answer.get("mutant")
        if not isinstance(handle, str) or not handle:
            raise WireError("a mutant was built and not named")
        return RemoteMutant(self._channel, mutation, handle)


class RemoteTrial:
    """Runs the tests against an applied mutant and reads back what each did. The bound is the run's, sent with every trial."""

    def __init__(self, channel: Channel, bound_ms: int = DEFAULT_BOUND_MS):
        self._channel, self._bound_ms = channel, bound_ms

    def run(self, mutant: RemoteMutant, tests: tuple, groups: tuple = ()) -> Results:
        if not mutant.built:
            return Results(built=False)
        params = {"mutant": mutant.handle, "tests": list(tests), "bound_ms": self._bound_ms}
        if groups:
            params["groups"] = [list(group) for group in groups]
        answer = self._channel.request("mutant.trial", params, wait=self._bound_ms / 1000 + GRACE_SECONDS)
        return results_from_wire(answer)


class Remote:
    """A worker, started and introduced: what it is, what it can express, and the engine's parts over it."""

    def __init__(self, channel: Channel, root: Path):
        self.channel = channel
        answer = channel.request("initialize", {"protocol": PROTOCOL, "root": str(root), "client": {"name": "plumb"}})
        if answer.get("protocol") != PROTOCOL:
            channel.close()
            raise WireError(f"the worker speaks protocol {answer.get('protocol')!r} and this speaks {PROTOCOL}")
        worker = answer.get("worker")
        self.worker = worker if isinstance(worker, dict) else {}
        capabilities = answer.get("capabilities")
        names = capabilities.get("instructions") if isinstance(capabilities, dict) else None
        #: What the worker can express, so the engine asks for no other (``Factory.mutations(can=...)``).
        self.declared = frozenset(name for name in names if isinstance(name, str)) if isinstance(names, list) else frozenset()

    def sites(self, scope: Iterable[str]) -> tuple:
        answer = self.channel.request("sites", {"scope": list(scope)})
        written = answer.get("sites")
        if not isinstance(written, list):
            raise WireError("sites were answered with something that is not a list")
        return tuple(site for site in map(site_from_wire, written) if site is not None)

    def can(self, site: Site, instruction: Instruction) -> bool:
        return _INSTRUCTIONS[type(instruction)] in self.declared

    def realiser(self) -> RemoteRealiser:
        return RemoteRealiser(self.channel)

    def trial(self, bound_ms: int = DEFAULT_BOUND_MS) -> RemoteTrial:
        return RemoteTrial(self.channel, bound_ms)

    def close(self) -> None:
        self.channel.close()

    def __enter__(self) -> "Remote":
        return self

    def __exit__(self, *failure) -> None:
        self.close()


def connect(command: Iterable[str], root: Path, *, cwd: Path | None = None) -> Remote:
    """Start a worker and introduce this to it. The worker is told the project's root and finds it there, whatever folder it
    was started in."""
    channel = Channel(command, cwd)
    try:
        return Remote(channel, root)
    except BaseException:
        channel.close()
        raise
