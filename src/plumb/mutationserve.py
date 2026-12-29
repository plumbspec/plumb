"""A worker's side of the mutation wire, for a language that is written in Python: everything but the language.

:mod:`plumb.mutationwire` is the core's client; this is the server it speaks to, with the protocol in it and nothing of any
language. A worker hands a :class:`Server` a **handler** and the server does what the wire asks of every worker: reads and
answers a line at a time, refuses what is malformed by the code the suite in ``tests/wire_conformance.py`` names, keeps the
table of mutants and the rule that one is applied at a time, answers each request once, stops a trial when it is cancelled,
and puts the project back when it is told to shut down or its input closes.

The handler is what only the language knows, and is four things: what the worker is and can render; the sites of the
members asked about; a mutant for a mutation, or ``None`` where the project cannot build it; and a trial of tests against
an applied mutant. It is handed core values (:class:`~plumb.core.mutate.Site`, :class:`~plumb.core.mutate.Mutation`) and
returns them, so it never reads or writes a line of JSON.

A request is read on one thread so a ``cancel`` is seen while a trial runs; everything else waits its turn on another.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import sys
import threading
from pathlib import Path
from typing import BinaryIO, Protocol, TextIO

from plumb import mutationwire as wire
from plumb.core.mutate import Mutation, Results, Site

PROTOCOL = wire.PROTOCOL
PARSE_ERROR, INVALID_REQUEST, NO_SUCH_METHOD, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603
NOT_INITIALIZED, CANCELLED = -32002, -32800

#: How long a worker waits for its executor to finish what it was given when its input closes.
DRAIN_SECONDS = 30.0


class Refused(Exception):
    """A request a handler will not serve, with the code the wire names for it (usually invalid params)."""

    def __init__(self, message: str, code: int = INVALID_PARAMS):
        super().__init__(message)
        self.code = code


class Applied(Protocol):
    """A mutant that can be put where the tests will find it, and taken away again."""

    def apply(self) -> None: ...

    def revert(self) -> None: ...


class Handler(Protocol):
    name: str
    language: str
    #: The wire names of the instructions it can render.
    instructions: tuple

    def open(self, root: Path) -> None:
        """Told where the project is, once. Refuse (:class:`Refused`) a folder it cannot work in."""

    def sites(self, scope: tuple) -> list[Site]:
        """The sites of these members, each numbered by its file and never by what was asked about."""

    def prepare(self, mutation: Mutation) -> Applied | None:
        """The mutant, or ``None`` where the project cannot build it. Touches nothing in the project."""

    def trial(self, mutant: Applied, tests: tuple, groups: tuple, bound_ms: int | None, stop: threading.Event) -> Results:
        """Run the tests against the applied mutant; return early if ``stop`` is set (the answer is then never read)."""


def _need(params: dict, key: str, kind: type):
    value = params.get(key)
    if not isinstance(value, kind) or isinstance(value, bool):
        raise Refused(f"{key} must be {kind.__name__}")
    return value


def _names(params: dict, key: str, *, optional: bool = False) -> tuple:
    value = params.get(key)
    if value is None and optional:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise Refused(f"{key} must be a list of names")
    return tuple(value)


class Server:
    def __init__(self, handler: Handler, source: BinaryIO, sink: TextIO):
        self._handler, self._source, self._sink = handler, source, sink
        self._write = threading.Lock()
        self._guard = threading.Lock()
        self._work: queue.Queue = queue.Queue()
        self._cancelled: dict = {}              # request id (as JSON) -> event, for what is queued or running
        self._finished = threading.Event()
        self._root: Path | None = None
        self._mutants: dict = {}                # handle -> (mutation, mutant)
        self._applied: str | None = None
        self._issued = 0
        self._running: str | None = None        # the request being served, as JSON, so a lease that runs out can stop it

    # ---- the two threads --------------------------------------------------------------------------------------------

    def serve(self) -> int:
        threading.Thread(target=self._execute, daemon=True).start()
        for line in self._source:
            self._read(line.strip())
            if self._finished.is_set():
                break
        else:
            # The input closed: a lease that has run out. What is running is stopped, because nobody is left to read it; what
            # was already sent and has not begun is still answered, as a client that wrote its requests and closed expects.
            with self._guard:
                event = self._cancelled.get(self._running)
            if event is not None:
                event.set()
            self._work.put(None)
        self._finished.wait(DRAIN_SECONDS)
        self._put_back()
        return 0

    def _read(self, raw: bytes) -> None:
        if not raw:
            return
        try:
            message = json.loads(raw)
        except ValueError:
            return self._error(None, PARSE_ERROR, "not JSON")
        if not isinstance(message, dict):
            return self._error(None, INVALID_REQUEST, "a request is an object")
        method, id = message.get("method"), message.get("id")
        well_formed_id = isinstance(id, (int, str)) and not isinstance(id, bool)
        if not isinstance(method, str) or ("id" in message and id is not None and not well_formed_id):
            return self._error(id if well_formed_id else None, INVALID_REQUEST, "not a request")
        if method == "cancel":
            params = message.get("params")
            with self._guard:
                event = self._cancelled.get(json.dumps(params.get("id") if isinstance(params, dict) else None))
            if event is not None:
                event.set()
            return
        if "id" in message:
            with self._guard:
                self._cancelled[json.dumps(id)] = threading.Event()
        self._work.put((message, method, id))

    def _execute(self) -> None:
        while True:
            item = self._work.get()
            if item is None:
                self._finished.set()
                return
            message, method, id = item
            asked = "id" in message
            self._running = json.dumps(id) if asked else None
            try:
                params = message.get("params", {})
                if not isinstance(params, dict):
                    raise Refused("params is an object")
                result = self._dispatch(method, params, id)
                if asked:
                    self._answer(id, result)
            except Refused as refusal:
                if asked:
                    self._error(id, refusal.code, str(refusal))
            except wire.WireError as malformed:
                if asked:
                    self._error(id, INVALID_PARAMS, str(malformed))
            except Exception as failure:        # a handler's bug is the request's failure, and the worker goes on
                if asked:
                    self._error(id, INTERNAL_ERROR, f"{type(failure).__name__}: {failure}")
            finally:
                if asked:
                    with self._guard:
                        self._cancelled.pop(json.dumps(id), None)
            if method == "shutdown":
                self._finished.set()
                return

    # ---- what a request means ---------------------------------------------------------------------------------------

    def _dispatch(self, method: str, params: dict, id):
        if method == "initialize":
            return self._initialize(params)
        if method == "shutdown":
            self._put_back()
            return {}
        if self._root is None:
            raise Refused("initialize first", NOT_INITIALIZED)
        served = {"sites": self._sites, "mutant.prepare": self._prepare, "mutant.apply": self._apply,
                  "mutant.revert": self._revert, "mutant.trial": self._trial}
        if method not in served:
            raise Refused(f"no method {method}", NO_SUCH_METHOD)
        return served[method](params, id)

    def _initialize(self, params: dict) -> dict:
        if self._root is not None:
            raise Refused("already initialized", INVALID_REQUEST)
        root = Path(_need(params, "root", str))
        if not root.is_dir():
            raise Refused("root is not a folder")
        self._handler.open(root)
        self._root = root
        return {"protocol": PROTOCOL, "worker": {"name": self._handler.name, "language": self._handler.language},
                "capabilities": {"instructions": list(self._handler.instructions), "concurrency": 1}}

    def _sites(self, params: dict, id) -> dict:
        scope = _names(params, "scope")
        return {"sites": [wire.site_to_wire(site) for site in self._handler.sites(scope)]}

    def _prepare(self, params: dict, id) -> dict:
        mutation = wire.mutation_from_wire(_need(params, "mutation", dict))
        name = wire.instruction_to_wire(mutation.instruction)["type"]
        if name not in self._handler.instructions:
            raise Refused(f"this worker cannot render {name}")
        self._inside(mutation.site.file)
        mutant = self._handler.prepare(mutation)
        if mutant is None:
            return {"built": False}
        self._issued += 1
        handle = f"m{self._issued}"
        self._mutants[handle] = (mutation, mutant)
        return {"built": True, "mutant": handle}

    def _inside(self, name: str) -> None:
        """A mutation changes a file of the project and no other, whatever it is told: a path is written with ``/``, and
        what it names, followed through any link, is a file beneath the project's root."""
        if "\\" in name:
            raise Refused("a mutation names a file inside the project")
        path = self._root / name
        if not path.is_file() or self._root.resolve() not in path.resolve().parents:
            raise Refused("a mutation names a file inside the project")

    def _known(self, params: dict) -> str:
        handle = _need(params, "mutant", str)
        if handle not in self._mutants:
            raise Refused("no such mutant")
        return handle

    def _apply(self, params: dict, id) -> dict:
        handle = self._known(params)
        if self._applied is not None:
            raise Refused("a mutant is applied already", INVALID_REQUEST)
        self._applied = handle                  # before it goes down, so a failure part-way is still put back
        self._mutants[handle][1].apply()
        return {}

    def _revert(self, params: dict, id) -> dict:
        self._put_back(_need(params, "mutant", str))
        return {}

    def _put_back(self, handle: str | None = None) -> None:
        """Always safe: what is not applied has nothing to put back, and what is gone has nothing to say."""
        if handle is not None and handle != self._applied:
            self._mutants.pop(handle, None)
            return
        if self._applied is None:
            return
        _, mutant = self._mutants.pop(self._applied)
        self._applied = None
        mutant.revert()

    def _trial(self, params: dict, id) -> dict:
        handle = self._known(params)
        tests = _names(params, "tests")
        written = params.get("groups")
        if written is not None and not isinstance(written, list):
            raise Refused("groups must be a list of lists of names")
        groups = tuple(_names({"group": group}, "group") for group in written or ())
        bound = params.get("bound_ms")
        if bound is not None and (not isinstance(bound, int) or isinstance(bound, bool) or bound < 0):
            raise Refused("bound_ms must be a number of milliseconds")
        if handle != self._applied:
            raise Refused("the mutant is not applied", INVALID_REQUEST)
        with self._guard:
            stop = self._cancelled[json.dumps(id)]
        results = self._handler.trial(self._mutants[handle][1], tests, groups, bound, stop)
        if stop.is_set():
            return {}
        asked = tuple(dict.fromkeys(tests))
        answer = {"noticed": [t for t in asked if t in results.noticed],
                  "unfinished": [t for t in asked if t in results.unfinished],
                  "unstarted": [t for t in asked if t in results.unstarted]}
        if results.reached is not None:
            answer["reached"] = [t for t in asked if t in results.reached]
        return answer

    # ---- speaking ---------------------------------------------------------------------------------------------------

    def _answer(self, id, result: dict) -> None:
        with self._guard:
            cancelled = self._cancelled[json.dumps(id)].is_set()
        self._send({"jsonrpc": "2.0", "id": id, "error": {"code": CANCELLED, "message": "cancelled"}} if cancelled
                   else {"jsonrpc": "2.0", "id": id, "result": result})

    def _error(self, id, code: int, message: str) -> None:
        self._send({"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}})

    def _send(self, body: dict) -> None:
        with self._write:
            self._sink.write(json.dumps(body) + "\n")
            self._sink.flush()


def serve_stdio(handler: Handler) -> int:
    """Serve on this process's own input and output. The protocol takes a private copy of stdout and descriptor 1 is pointed at
    stderr, so anything else that prints, a test among it, lands where a client logs it and not in the protocol."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)       # a Ctrl-C belongs to the client, which cancels and then closes us
    sink = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return Server(handler, sys.stdin.buffer, sink).serve()
