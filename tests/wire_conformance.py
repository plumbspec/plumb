"""What it takes to hold a mutation worker to the wire, whatever language it is written in.

The core's mutation engine (``plumb.core.mutate``) decides what to mutate and what a result means; a language's
**worker** is the long-lived process that knows its code: it reports the sites it has, writes a mutant, runs the
citing tests against it, and puts the code back. They speak JSON-RPC 2.0, one message to a line, over the worker's
standard input and output. **These tests are the specification of that wire**; a worker is correct when it passes them,
and the suite does not know which worker it is holding.

The wire, in the order a run uses it. Every name is snake_case, every number an integer (a duration in milliseconds),
every path relative to the project and written with ``/``, and every enumeration an open string.

``initialize`` (request, first and once) ``{protocol, root, client?}`` answers ``{protocol, worker: {name, language},
capabilities: {instructions, concurrency}}``. A worker asked for a protocol it does not speak answers with its own and
leaves the client to decide. Growth is by **capability**, never by a minor number: ``instructions`` names the
instructions the worker can render, so the core asks for no other (the engine's ``can``), and ``concurrency`` is 1 until
a worker says more.

``sites`` ``{scope: [member]}`` answers ``{sites: [{kind, member, file, line, position, relation?, returned?, binds?}]}``,
the same sites in the same order every time.

``mutant.prepare`` ``{mutation: {id, operator, site, instruction: {type, ...}}}`` answers ``{built: true, mutant}``, or
``{built: false, reason?}`` where the project could not build it: a mutant that does not build is a *result*, because
no test ran and none could notice it, and an error would read as a broken worker. Preparing touches nothing in the
project, and reads it as it stands, so a client prepares a mutant while none is applied. ``mutant.apply`` puts the mutant where the tests will find it; ``mutant.revert`` puts everything back and is
always safe, so a client may send it without knowing how far it got. One mutant is applied at a time.

``mutant.trial`` ``{mutant, tests, groups?, bound_ms?}`` answers ``{noticed, unfinished, unstarted, reached?}``, each a
list drawn from the tests asked for: the ones that failed, the ones still running when the bound was reached, the ones
never begun. ``reached`` is absent where a worker cannot say, which is not the same as saying nothing was reached.
``groups`` is each story's own tests, and a worker *may* stop once every group holds a failure.

``cancel`` (notification) ``{id}`` asks for the request with that id to stop; it is answered once, with error -32800.
``shutdown`` answers ``{}`` and the worker exits. A closed input is a **lease** that has run out: the worker reverts
what it applied and exits.

Anything a worker does not understand in what it is sent it ignores, and ``_meta`` is the place for what is meant to be
ignored; one thing it never ignores is an *instruction* it did not declare, which is an error and never ``built: false``,
because a mutant "not built" counts as killed and would flatter the tests it never ran.

A worker is held to this by being **registered** in ``wire_workers`` with the facts of a small project of its own.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import queue
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

PROTOCOL = 1
#: Every instruction the wire has a word for. A worker declares the ones it can render, and is refused the rest.
INSTRUCTIONS = ("replace_relation", "negate_condition", "never_match", "negate_value", "next_value", "no_value", "some_value")
PARSE_ERROR, INVALID_REQUEST, NO_SUCH_METHOD, INVALID_PARAMS = -32700, -32600, -32601, -32602
NOT_INITIALIZED, CANCELLED = -32002, -32800

#: How long the suite waits on a worker for anything it is entitled to expect at once.
WAIT = 20.0


@dataclass(frozen=True)
class Fixture:
    """What the suite may know of a worker's project, and the only thing a worker has to supply to be held to the wire."""

    root: Path
    #: The files a mutant is written into: their bytes must come back after every revert.
    watch: tuple
    #: Two or more members, so a scope can be told from the whole.
    scope: tuple
    #: Every site of ``scope``, as the wire spells them, in the order a worker reports them.
    sites: tuple
    #: A mutation the project builds and at least one of its tests notices.
    mutation: dict
    #: A mutation the project cannot build.
    unbuildable: dict
    #: The tests that fail under ``mutation``, and some that do not; none of these is slow.
    notices: tuple
    passes: tuple
    #: A test that does not finish inside a minute, so a bound can reach it and a cancel can find it running.
    slow: str
    #: A bound, in milliseconds, long enough for this worker to run one fast test and short enough that ``slow`` outlasts it.
    bound_ms: int

    def facts(self) -> dict:
        """What a recorded exchange may name, as ``$name``: the transcripts are written once and run against every worker."""
        return {"root": str(self.root), "scope": list(self.scope), "sites": list(self.sites),
                "mutation": self.mutation, "unbuildable": self.unbuildable,
                "teleport": {**self.mutation, "instruction": {"type": "teleport"}}, "notices": list(self.notices),
                "passes": list(self.passes), "tests": [*self.notices, *self.passes], "slow": self.slow,
                "bound_ms": self.bound_ms}


@dataclass(frozen=True)
class Worker:
    name: str
    #: The command that starts it, given the folder its fixture was built in, with whatever it needs to find its own code.
    command: Callable[[Path], tuple]
    #: Builds its small project under the folder it is given.
    fixture: Callable[[Path], Fixture]


class Wire:
    """A worker's process, spoken to by line. Every line it writes is read as the protocol and held to it."""

    def __init__(self, command: tuple, cwd: Path, log: Path):
        cwd.mkdir(parents=True, exist_ok=True)
        self._log = log
        self._process = subprocess.Popen(list(command), cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=log.open("wb"))
        self._lines: queue.Queue = queue.Queue()
        self._ids = itertools.count(1)
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        for line in self._process.stdout:
            self._lines.put(line)
        self._lines.put(None)

    # -- sending --------------------------------------------------------------------------------------------------------

    def send_raw(self, text: str) -> None:
        self._process.stdin.write(text.encode() + b"\n")
        self._process.stdin.flush()

    def send(self, message: dict) -> None:
        self.send_raw(json.dumps(message))

    def notify(self, method: str, params: dict | None = None) -> None:
        self.send({"jsonrpc": "2.0", "method": method, **({} if params is None else {"params": params})})

    def ask(self, method: str, params: dict | None = None, *, id=None) -> object:
        """Send a request and return its id, without waiting for the answer."""
        id = next(self._ids) if id is None else id
        self.send({"jsonrpc": "2.0", "id": id, "method": method, **({} if params is None else {"params": params})})
        return id

    # -- reading --------------------------------------------------------------------------------------------------------

    def read(self, timeout: float = WAIT) -> dict | None:
        """The next message, or ``None`` where the worker has closed its output. A line that is not a message fails here."""
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError(f"the worker said nothing in {timeout}s\n{self.stderr()}") from None
        if line is None:
            return None
        try:
            message = json.loads(line)
        except ValueError:
            raise AssertionError(f"stdout carries the protocol alone, and this line is not JSON: {line!r}") from None
        assert isinstance(message, dict) and message.get("jsonrpc") == "2.0", f"not a JSON-RPC 2.0 message: {line!r}"
        assert ("result" in message) != ("error" in message) and "method" not in message, \
            f"a response holds a result or an error, one of them: {line!r}"
        return message

    def silent(self, quiet: float = 0.4) -> bool:
        """Whether the worker says nothing for a moment: used to show that a notification, and a cancel, are never answered."""
        try:
            line = self._lines.get(timeout=quiet)
        except queue.Empty:
            return True
        self._lines.put(line)   # so the failure that follows can show it
        return False

    def answer(self, id, timeout: float = WAIT) -> dict:
        message = self.read(timeout)
        assert message is not None, f"the worker closed its output\n{self.stderr()}"
        assert message["id"] == id, f"expected the answer to {id!r}, read {message!r}"
        return message

    def call(self, method: str, params: dict | None = None, **more) -> dict:
        """Ask, and require a result."""
        message = self.answer(self.ask(method, params, **more))
        assert "error" not in message, f"{method} was refused: {message['error']}"
        return message["result"]

    def refused(self, method: str, params: dict | None = None, *, code: int) -> dict:
        """Ask, and require an error of this code; the worker must be in a state to be asked again."""
        message = self.answer(self.ask(method, params))
        assert "result" not in message, f"{method} should have been refused, and answered {message['result']!r}"
        assert message["error"]["code"] == code, f"{method}: expected error {code}, read {message['error']!r}"
        assert isinstance(message["error"]["message"], str)
        return message["error"]

    # -- ending ---------------------------------------------------------------------------------------------------------

    def alive(self) -> bool:
        return self._process.poll() is None

    def finish(self, timeout: float = WAIT) -> int:
        """Close the input, as a client that has gone would, and return how the worker ended."""
        try:
            self._process.stdin.close()
        except OSError:
            pass
        try:
            return self._process.wait(timeout)
        except subprocess.TimeoutExpired:
            raise AssertionError(f"the worker did not end when its input closed\n{self.stderr()}") from None

    def close(self) -> None:
        """For the suite's own tidying: nothing here asserts."""
        if self._process.poll() is None:
            self._process.kill()
        self._process.wait()

    def stderr(self) -> str:
        return self._log.read_text(errors="replace")[-2000:] if self._log.exists() else ""


def snapshot(fixture: Fixture) -> dict:
    """The bytes of every file a mutant is written into, to say afterwards whether they came back."""
    return {name: hashlib.sha256((fixture.root / name).read_bytes()).hexdigest() for name in fixture.watch}


def initialize(wire: Wire, fixture: Fixture, **more) -> dict:
    return wire.call("initialize", {"protocol": PROTOCOL, "root": str(fixture.root),
                                    "client": {"name": "plumb-conformance"}, **more})


def mutated(mutation: dict, **changes) -> dict:
    """A copy of a mutation with its site or its instruction changed: ``mutated(m, file="../x")``, ``mutated(m, instruction={...})``."""
    copy = json.loads(json.dumps(mutation))
    if "instruction" in changes:
        copy["instruction"] = changes.pop("instruction")
    copy["site"].update(changes)
    return copy


# ---- recorded exchanges --------------------------------------------------------------------------------------------------


def resolve(value, facts: dict):
    """A recorded message names a worker's facts as ``"$name"`` (or ``"$name.key"``) and the whole string is replaced."""
    if isinstance(value, str) and value.startswith("$"):
        found = facts
        for part in value[1:].split("."):
            found = found[part]
        return found
    if isinstance(value, list):
        return [resolve(item, facts) for item in value]
    if isinstance(value, dict):
        return {key: resolve(item, facts) for key, item in value.items()}
    return value


def disagreement(expected, actual, where: str = "") -> str | None:
    """Where an answer differs from the recording, or ``None``. The shape is exact; a recorded ``"*"`` accepts any value
    there (a worker's own name, its message in words), and a key recorded as ``"?"`` may be absent.

    ``_meta`` is ignored wherever it appears: it is where a worker puts what is meant to be ignored.
    """
    if expected == "*":
        return None
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return f"{where or 'message'}: expected an object, read {actual!r}"
        wanted = {key for key, value in expected.items() if value != "?"}
        have = {key for key in actual if key != "_meta"}
        extra = have - set(expected)
        if wanted - have or extra:
            return f"{where or 'message'}: expected keys {sorted(wanted)}, read {sorted(have)}"
        for key, value in expected.items():
            if key in actual and value != "?":
                found = disagreement(value, actual[key], f"{where}.{key}" if where else key)
                if found:
                    return found
        return None
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return f"{where}: expected {expected!r}, read {actual!r}"
        for index, (one, other) in enumerate(zip(expected, actual)):
            found = disagreement(one, other, f"{where}[{index}]")
            if found:
                return found
        return None
    return None if expected == actual and type(expected) is type(actual) else f"{where}: expected {expected!r}, read {actual!r}"
