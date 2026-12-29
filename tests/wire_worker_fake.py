"""A reference mutation worker for the wire, on the standard library alone: the suite's first worker and its fake.

It is a worker for **no language**: its "project" is a few files, its "tests" are named in a scenario file, and each says
what it does (pass, fail under certain mutants, take a long time). What it does with files is real: ``apply`` writes
into the file a mutation names and ``revert`` puts the bytes back, and the original is parked in a rescue file first, so
the suite's checks that a tree comes back are checks of something. Run as ``python wire_worker_fake.py SCENARIO``.

A scenario may also ask it to misbehave, so the client that speaks to it can be tried against what a worker might do:
``"grease"`` sends everything a client must ignore (noise on stdout, an answer to a request nobody made, keys and
capabilities it has never heard of); ``"protocol"`` answers with another protocol; ``"die_on"`` ends the process,
as a kill would, when that method arrives; ``"log"`` names a file each method it serves is appended to.

Requests are read on the main thread so that a ``cancel`` is seen while a trial runs; everything else waits its turn
on one executor thread, which is also what "one mutant at a time" and "answered exactly once" mean in code.
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
from pathlib import Path

PROTOCOL = 1
INSTRUCTIONS = ["replace_relation", "negate_condition", "never_match", "negate_value", "next_value", "no_value", "some_value"]
PARSE_ERROR, INVALID_REQUEST, NO_SUCH_METHOD, INVALID_PARAMS = -32700, -32600, -32601, -32602
NOT_INITIALIZED, CANCELLED = -32002, -32800
RESCUE = ".fake-worker-rescue"


class Refused(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _need(params: dict, key: str, kind: type):
    value = params.get(key)
    if not isinstance(value, kind) or isinstance(value, bool):
        raise Refused(INVALID_PARAMS, f"{key} must be {kind.__name__}")
    return value


class Worker:
    def __init__(self, scenario: dict, out):
        self._scenario, self._out = scenario, out
        self._write = threading.Lock()
        self._root: Path | None = None
        self._count = 0
        self._prepared: dict = {}
        self._applied: str | None = None
        self._original: bytes | None = None
        self._cancelled: dict = {}      # request id -> event, for what is queued or running
        self._guard = threading.Lock()
        self._work: queue.Queue = queue.Queue()
        self._exit = threading.Event()

    # ---- the two threads --------------------------------------------------------------------------------------------

    def serve(self, source) -> int:
        threading.Thread(target=self._execute, daemon=True).start()
        for raw in source:
            self._read(raw.strip())
            if self._exit.is_set():
                break
        else:
            self._work.put(None)        # the input closed: a lease that has run out
        self._exit.wait(10)
        self._revert()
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
        if method is not None and method == self._scenario.get("die_on"):
            os._exit(3)
        if not isinstance(method, str) or (id is not None and not isinstance(id, (int, str))) or isinstance(id, bool):
            return self._error(id if isinstance(id, (int, str)) else None, INVALID_REQUEST, "not a request")
        if method == "cancel":
            params = message.get("params")
            target = params.get("id") if isinstance(params, dict) else None
            with self._guard:
                event = self._cancelled.get(json.dumps(target))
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
                self._exit.set()
                return
            message, method, id = item
            params = message.get("params", {})
            try:
                if not isinstance(params, dict):
                    raise Refused(INVALID_PARAMS, "params is an object")
                result = self._dispatch(method, params, id)
                if "id" in message:
                    with self._guard:
                        was_cancelled = self._cancelled[json.dumps(id)].is_set()
                    self._respond(id, error=(CANCELLED, "cancelled")) if was_cancelled else self._respond(id, result=result)
            except Refused as refusal:
                if "id" in message:
                    self._error(id, refusal.code, str(refusal))
            finally:
                if "id" in message:
                    with self._guard:
                        self._cancelled.pop(json.dumps(id), None)
            if method == "shutdown":
                self._exit.set()
                return

    # ---- what a request means ---------------------------------------------------------------------------------------

    def _dispatch(self, method: str, params: dict, id):
        if self._scenario.get("log"):
            with open(self._scenario["log"], "a") as log:
                log.write(method + "\n")
        if method == "initialize":
            return self._initialize(params)
        if method == "shutdown":
            self._revert()
            return {}
        if self._root is None:
            raise Refused(NOT_INITIALIZED, "initialize first")
        if method not in ("sites", "mutant.prepare", "mutant.apply", "mutant.revert", "mutant.trial"):
            raise Refused(NO_SUCH_METHOD, f"no method {method}")
        return getattr(self, "_" + method.replace(".", "_"))(params, id)

    def _initialize(self, params: dict) -> dict:
        if self._root is not None:
            raise Refused(INVALID_REQUEST, "already initialized")
        root = Path(_need(params, "root", str))
        if not root.is_dir():
            raise Refused(INVALID_PARAMS, "root is not a folder")
        self._root = root
        return {"protocol": self._scenario.get("protocol", PROTOCOL), "worker": {"name": "fake", "language": "none"},
                "capabilities": {"instructions": INSTRUCTIONS + (["future_thing"] if self._scenario.get("grease") else []),
                                 "concurrency": 1}}

    def _sites(self, params: dict, id) -> dict:
        scope = _need(params, "scope", list)
        if not all(isinstance(member, str) for member in scope):
            raise Refused(INVALID_PARAMS, "scope names members")
        return {"sites": [site for site in self._scenario["sites"] if site["member"] in scope]}

    def _inside(self, name: str) -> Path:
        if not isinstance(name, str) or name.startswith("/") or "\\" in name or ".." in name.split("/") or ":" in name:
            raise Refused(INVALID_PARAMS, "a mutation names a file inside the project")
        path = self._root / name
        if not path.is_file() or self._root.resolve() not in path.resolve().parents:
            raise Refused(INVALID_PARAMS, "no such file in the project")
        return path

    def _mutant_prepare(self, params: dict, id) -> dict:
        mutation = _need(params, "mutation", dict)
        site, instruction = _need(mutation, "site", dict), _need(mutation, "instruction", dict)
        if not isinstance(mutation.get("operator"), str) or not mutation["operator"]:
            raise Refused(INVALID_PARAMS, "a mutation names its operator")
        if instruction.get("type") not in INSTRUCTIONS:
            raise Refused(INVALID_PARAMS, f"no instruction {instruction.get('type')!r}")
        path = self._inside(site.get("file"))
        if not any(all(site.get(key) == known.get(key) for key in ("kind", "member", "file", "line", "position"))
                   for known in self._scenario["sites"]):
            raise Refused(INVALID_PARAMS, "the site is not in the project as it stands")
        if mutation.get("id") in self._scenario.get("unbuildable", []):
            return {"built": False, "reason": "the scenario says this one does not build"}
        self._count += 1
        handle = f"m{self._count}"
        self._prepared[handle] = (mutation["id"], path)
        return {"built": True, "mutant": handle}

    def _known(self, params: dict) -> str:
        handle = _need(params, "mutant", str)
        if handle not in self._prepared:
            raise Refused(INVALID_PARAMS, "no such mutant")
        return handle

    def _mutant_apply(self, params: dict, id) -> dict:
        handle = self._known(params)
        if self._applied is not None:
            raise Refused(INVALID_REQUEST, "a mutant is applied already")
        path = self._prepared[handle][1]
        self._original = path.read_bytes()
        (self._root / RESCUE).write_bytes(str(path).encode() + b"\n" + self._original)
        path.write_bytes(self._original + b"\n# mutated by " + handle.encode() + b"\n")
        self._applied = handle
        return {}

    def _mutant_revert(self, params: dict, id) -> dict:
        _need(params, "mutant", str)
        self._revert(params["mutant"])
        return {}

    def _revert(self, handle: str | None = None) -> None:
        if self._applied is None or (handle is not None and handle != self._applied):
            if handle is not None:
                self._prepared.pop(handle, None)
            return
        path = self._prepared.pop(self._applied)[1]
        path.write_bytes(self._original)
        (self._root / RESCUE).unlink(missing_ok=True)
        self._applied = self._original = None

    def _mutant_trial(self, params: dict, id) -> dict:
        handle = self._known(params)
        tests = list(dict.fromkeys(_need(params, "tests", list)))
        if not all(isinstance(test, str) for test in tests):
            raise Refused(INVALID_PARAMS, "tests names tests")
        groups = params.get("groups")
        if groups is not None and not (isinstance(groups, list) and all(
                isinstance(group, list) and all(isinstance(test, str) for test in group) for group in groups)):
            raise Refused(INVALID_PARAMS, "groups is a list of lists of names")
        bound = params.get("bound_ms")
        if bound is not None and (not isinstance(bound, int) or isinstance(bound, bool) or bound < 0):
            raise Refused(INVALID_PARAMS, "bound_ms is a number of milliseconds")
        if handle != self._applied:
            raise Refused(INVALID_REQUEST, "the mutant is not applied")
        deadline = None if not isinstance(bound, int) else time.monotonic() + bound / 1000
        mutation_id = self._prepared[handle][0]
        cancelled = self._cancelled[json.dumps(id)]
        noticed, unfinished, unstarted, reached = [], [], [], []
        behaviours = self._scenario["tests"]
        for position, test in enumerate(tests):
            behaviour = behaviours.get(test, {})
            if deadline is not None and time.monotonic() >= deadline:
                unstarted.append(test)
                continue
            if behaviour.get("slow"):
                limit = None if deadline is None else max(0.0, deadline - time.monotonic())
                if cancelled.wait(limit if limit is not None else 30):
                    return {}
                if deadline is not None and time.monotonic() >= deadline:
                    unfinished.append(test)
                    continue
            if mutation_id in behaviour.get("reaches", []):
                reached.append(test)
            if mutation_id in behaviour.get("fails_under", []):
                noticed.append(test)
        return {"noticed": noticed, "unfinished": unfinished, "unstarted": unstarted, "reached": reached}

    # ---- speaking ---------------------------------------------------------------------------------------------------

    def _respond(self, id, *, result=None, error=None) -> None:
        body = {"jsonrpc": "2.0", "id": id}
        body.update({"error": {"code": error[0], "message": error[1]}} if error else {"result": result})
        with self._write:
            if self._scenario.get("grease"):
                self._out.write("INFO a line that is not the protocol\n")
                self._out.write(json.dumps({"jsonrpc": "2.0", "id": 4242424, "result": {}}) + "\n")
                body["_meta"] = {"x": 1}
                (body["result"] if "result" in body else body["error"])["x_future"] = {"a": [1]}
            self._out.write(json.dumps(body) + "\n")
            self._out.flush()

    def _error(self, id, code: int, message: str) -> None:
        self._respond(id, error=(code, message))


def main(argv: list) -> int:
    scenario = json.loads(Path(argv[1]).read_text())
    # The protocol takes a private copy of stdout, and anything else that prints lands on stderr.
    out = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return Worker(scenario, out).serve(sys.stdin.buffer)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
