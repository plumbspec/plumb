"""The protocol layer an agent's tools are served through: lines in, lines out, the roots a client has open.

**An open standard, and no client named.** Whatever agent an author writes through, on a model they run
themselves or one they reach, speaks the protocol; nothing here knows or prefers which. Both eras of it are
served from one process, as the protocol's own compatibility rules describe: the current revision is
stateless, every request carrying its version in ``_meta``, and the earlier revisions open with an
``initialize`` handshake that clients in use still send.

**The folder the client has open is served.** A client that declares roots is asked for them — in the
handshake era by a ``roots/list`` this server sends when a call needs them, held until the client says they
changed; in the current revision inside the call itself, as its multi-round-trip requests are — and each call
runs in the folder chosen, so a tool reads what it would had it been started there. A client that names none
is served the folder the server started in.

**stdout is the protocol's alone.** Where stdout is a real descriptor, the protocol takes a private copy of it
and descriptor 1 is pointed at stderr, so anything else written lands where a client logs it.

Written on the standard library, so it runs on the floor of the products that carry it. **It is one text in
each of them**: the two share no code, so each carries its own copy, and a copy names no product and imports
nothing from either, so that the two can be compared byte for byte.

The parts are handed what they touch. A :class:`Wire` is given its stream; :class:`Roots` its wire and how
long to wait for a client; a :class:`Server` its tools and who it says it is. :func:`serve` and :func:`stdio`
are the two ways of starting one.
"""

from __future__ import annotations

import io
import json
import os
import queue
import sys
import threading
from pathlib import Path
from typing import Any, BinaryIO, Callable
from urllib.parse import urlparse
from urllib.request import url2pathname

#: The revisions served. The current one first; the handshake revisions after it, newest first,
#: so a handshake asking for one we do not speak is offered the newest we do.
MODERN = ("2026-07-28",)
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"

PARSE_ERROR, INVALID_REQUEST, NO_SUCH_METHOD, INVALID_PARAMS = -32700, -32600, -32601, -32602
UNSUPPORTED_VERSION = -32022
CAPABILITIES_KEY = "io.modelcontextprotocol/clientCapabilities"

#: How long a call waits for a handshake-era client to answer ``roots/list`` — long enough for a
#: client to ask its user before it shares a folder — before the server's own folder is served.
ROOTS_WAIT = 60.0


class Tool:
    """One verb as the protocol lists it, and the function that answers a call to it."""

    def __init__(self, name: str, title: str, description: str, properties: dict,
                 required: list[str], run: Callable[[dict], tuple[str, bool]]):
        self.name, self.title, self.description = name, title, description
        self.properties, self.required, self.run = properties, required, run

    def listed(self) -> dict:
        return {"name": self.name, "title": self.title, "description": self.description,
                "inputSchema": {"type": "object", "properties": self.properties,
                                "required": self.required, "additionalProperties": False}}

    def refused(self, arguments: Any) -> str | None:
        """What is wrong with the arguments, said so a model can correct the call — or nothing."""
        if not isinstance(arguments, dict):
            return "arguments must be an object"
        for name in self.required:
            if name not in arguments:
                return f"`{name}` is required"
        for name, value in arguments.items():
            declared = self.properties.get(name)
            if declared is None:
                return f"`{name}` is not an argument of {self.name}; it takes {', '.join(self.properties)}"
            kind = declared["type"]
            if kind == "string" and not isinstance(value, str):
                return f"`{name}` must be a string"
            if kind == "boolean" and not isinstance(value, bool):
                return f"`{name}` must be true or false"
            if kind == "array" and not (isinstance(value, list)
                                        and all(isinstance(v, str) for v in value)):
                return f"`{name}` must be a list of strings"
        return None


def folders(roots: Any) -> list[Path]:
    """The folders a ``roots/list`` result names that exist here; anything else is passed over."""
    found = []
    for root in roots if isinstance(roots, list) else []:
        uri = root.get("uri") if isinstance(root, dict) else None
        parsed = urlparse(uri) if isinstance(uri, str) else None
        if parsed is None or parsed.scheme != "file":
            continue
        folder = Path(url2pathname(parsed.path))
        if folder.is_dir():
            found.append(folder)
    return found


def choose(open_folders: list[Path], marker: str,
           holds: Callable[[Path], bool] | None = None) -> tuple[Path | None, str]:
    """The folder to serve, and — when the client has more than one open — a line saying why."""
    if len(open_folders) < 2:
        return (open_folders[0] if open_folders else None), ""
    holds = holds or (lambda folder: (folder / marker).exists())
    holding = [folder for folder in open_folders if holds(folder)]
    chosen = holding[0] if holding else open_folders[0]
    why = (f"the first holding {marker}" if holding else f"none holds {marker}, so the first")
    return chosen, f"Serving {chosen}: {why} of the {len(open_folders)} folders the client has open."


class Wire:
    """JSON-RPC 2.0 lines out, one at a time, whichever thread is speaking."""

    def __init__(self, writer: BinaryIO):
        self._writer, self._lock = writer, threading.Lock()

    def send(self, message: dict) -> None:
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._lock:
            self._writer.write(line.encode("utf-8"))
            self._writer.flush()

    def answer(self, rid, result: dict, modern: bool) -> None:
        self.send({"jsonrpc": "2.0", "id": rid,
                   "result": {"resultType": "complete", **result} if modern else result})

    def fail(self, rid, code: int, message: str, data: Any = None) -> None:
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        self.send({"jsonrpc": "2.0", "id": rid, "error": error})


class Roots:
    """A handshake-era client's roots: what it last named, or asked for now and held until it says they changed."""

    def __init__(self, wire: Wire, wait: float = ROOTS_WAIT):
        self._wire, self._wait = wire, wait
        self._held: list[list] = []
        self._replies: dict = {}  # answers to this server's own requests, by id
        self._replied = threading.Condition()
        self._closed = False
        self._numbered = 0

    def ask(self) -> list:
        if self._held:
            return self._held[0]
        self._numbered += 1
        rid = f"roots-{self._numbered}"
        self._wire.send({"jsonrpc": "2.0", "id": rid, "method": "roots/list"})
        with self._replied:
            self._replied.wait_for(lambda: rid in self._replies or self._closed, timeout=self._wait)
            reply = self._replies.pop(rid, None)
        result = reply.get("result") if isinstance(reply, dict) else None
        roots = result.get("roots") if isinstance(result, dict) else None
        self._held[:] = [roots if isinstance(roots, list) else []]
        return self._held[0]

    def reply(self, message: dict) -> None:
        """An answer to a request this server sent."""
        with self._replied:
            self._replies[message["id"]] = message
            self._replied.notify_all()

    def changed(self) -> None:
        self._held.clear()

    def close(self) -> None:
        """Nothing more will be answered: a call waiting on the client stops waiting."""
        with self._replied:
            self._closed = True
            self._replied.notify_all()


class Server:
    """Answers requests until the client closes its end.

    Tool calls run on one worker, in the order they arrived, so a ping is still answered while a suite runs and
    a call sent after another sees what the first one did — a client may send its next call before the last is
    answered. One at a time, too, because a board is a whole suite. A client's word that its roots changed joins
    the same queue, so it lands between the calls it was sent between. ``marker`` is what the tools' common call
    reads in a project, by which one root is chosen among several, and ``holds`` says whether a root has it
    where a path of that name is not the whole test.
    """

    def __init__(self, tools: list[Tool], writer: BinaryIO, *, name: str, version: str, instructions: str,
                 marker: str = "", holds: Callable[[Path], bool] | None = None, wait: float = ROOTS_WAIT):
        self._tools = tools
        self._by_name = {tool.name: tool for tool in tools}
        self._name, self._version, self._instructions = name, version, instructions
        self._marker, self._holds = marker, holds
        self._wire = Wire(writer)
        self._roots = Roots(self._wire, wait)
        self._calls: "queue.Queue[tuple | None]" = queue.Queue()
        self._handshake: list[str] = []  # the legacy revision an `initialize` chose, once one has
        self._declared: list[bool] = []  # whether that `initialize` declared the roots capability

    def run(self, reader: BinaryIO) -> None:
        worker = threading.Thread(target=self._work, daemon=True)
        worker.start()
        for raw in reader:
            self._read(raw)
        self._roots.close()
        self._calls.put(None)  # the client closed its end: finish what it asked for, then stop
        worker.join()

    # ---- what arrives ----------------------------------------------------------------------------

    def _read(self, raw: bytes) -> None:
        line = raw.strip()
        if not line:
            return
        try:
            message = json.loads(line)
        except ValueError:
            self._wire.fail(None, PARSE_ERROR, "Parse error: each line must be one JSON-RPC message")
            return
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            self._wire.fail(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST,
                            "Invalid request: expected one JSON-RPC 2.0 object")
            return
        method = message.get("method")
        if method is None and "id" in message:
            self._roots.reply(message)  # an answer to this server's own request
            return
        if method == "notifications/roots/list_changed":
            self._calls.put(("roots changed",))
            return
        if not isinstance(method, str) or "id" not in message:
            return  # a notification no answer is owed for
        rid = message["id"]
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if method == "initialize":
            self._initialize(rid, params)
            return
        modern = self._revision(rid, params)
        if modern is None:
            return
        self._dispatch(rid, method, params, modern)

    def _initialize(self, rid, params: dict) -> None:
        asked = params.get("protocolVersion")
        chosen = asked if asked in LEGACY else LEGACY[0]
        self._handshake[:] = [chosen]
        capabilities = params.get("capabilities")
        self._declared[:] = [True] if isinstance(capabilities, dict) and isinstance(
            capabilities.get("roots"), dict) else []
        self._wire.answer(rid, {"protocolVersion": chosen,
                                "capabilities": {"tools": {"listChanged": False}},
                                "serverInfo": {"name": self._name, "version": self._version},
                                "instructions": self._instructions}, False)

    def _revision(self, rid, params: dict) -> bool | None:
        """Whether the request is in the current revision; ``None`` once it has been refused."""
        requested = (params.get("_meta") or {}).get(VERSION_KEY) \
            if isinstance(params.get("_meta"), dict) else None
        if requested is None and self._handshake:
            return False
        if requested in MODERN:
            return True
        self._wire.fail(rid, UNSUPPORTED_VERSION, "Unsupported protocol version",
                        {"supported": [*MODERN, *LEGACY], "requested": requested})
        return None

    def _dispatch(self, rid, method: str, params: dict, modern: bool) -> None:
        if method == "server/discover":
            self._wire.answer(rid, {"supportedVersions": [*MODERN, *LEGACY],
                                    "capabilities": {"tools": {"listChanged": False}},
                                    "_meta": {"io.modelcontextprotocol/serverInfo":
                                              {"name": self._name, "version": self._version}},
                                    "instructions": self._instructions}, modern)
        elif method == "ping":
            self._wire.answer(rid, {}, modern)
        elif method == "tools/list":
            self._wire.answer(rid, {"tools": [tool.listed() for tool in self._tools]}, modern)
        elif method == "tools/call":
            self._calls.put((rid, params, modern))
        else:
            self._wire.fail(rid, NO_SUCH_METHOD, f"Method not found: {method}")

    # ---- what runs -------------------------------------------------------------------------------

    def _work(self) -> None:
        while True:
            taken = self._calls.get()
            if taken is None:
                return
            if taken == ("roots changed",):
                self._roots.changed()
                continue
            self._call(*taken)

    def _call(self, rid, params: dict, modern: bool) -> None:
        tool = self._by_name.get(params.get("name"))
        if tool is None:
            self._wire.fail(rid, INVALID_PARAMS, f"Unknown tool: {params.get('name')}; this server has "
                                                 f"{', '.join(self._by_name)}")
            return
        arguments = params.get("arguments") or {}
        refused = tool.refused(arguments)
        if refused:
            self._wire.answer(rid, {"content": [{"type": "text", "text": refused}], "isError": True}, modern)
            return
        asked, roots = self._roots_of_client(rid, params, modern)
        if asked:
            return
        folder, why = choose(folders(roots), self._marker, self._holds)
        started = os.getcwd()
        try:
            if folder is not None:
                os.chdir(folder)
            text, is_error = tool.run(arguments)
        except Exception as broke:  # a defect of ours, said as one rather than dropped
            text, is_error = f"{tool.name} failed inside {self._name}: {type(broke).__name__}: {broke}", True
        finally:
            os.chdir(started)
        if why:
            text = f"{why}\n{text}"
        self._wire.answer(rid, {"content": [{"type": "text", "text": text}], "isError": is_error}, modern)

    def _roots_of_client(self, rid, params: dict, modern: bool) -> tuple[bool, Any]:
        """The roots a call is to be served from, and whether the client was instead asked for them."""
        if modern:
            meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
            capabilities = meta.get(CAPABILITIES_KEY)
            if isinstance(capabilities, dict) and "roots" in capabilities:
                given = params.get("inputResponses")
                if not isinstance(given, dict) or "roots" not in given:
                    self._wire.send({"jsonrpc": "2.0", "id": rid,
                                     "result": {"resultType": "input_required",
                                                "inputRequests": {"roots": {"method": "roots/list"}}}})
                    return True, []
                return False, given["roots"].get("roots") if isinstance(given["roots"], dict) else []
            return False, []
        if self._declared:
            return False, self._roots.ask()
        return False, []


def serve(tools: list[Tool], reader: BinaryIO, writer: BinaryIO, *, name: str, version: str,
          instructions: str, marker: str = "",
          holds: Callable[[Path], bool] | None = None) -> None:
    """Answer requests from ``reader`` on ``writer`` until the client closes its end."""
    Server(tools, writer, name=name, version=version, instructions=instructions,
           marker=marker, holds=holds).run(reader)


def stdio(tools: list[Tool], **identity) -> int:
    """Serve on this process's stdin and stdout, keeping stdout for the protocol alone."""
    sys.stdout.flush()
    try:
        descriptor = sys.stdout.fileno()
    except (AttributeError, OSError, io.UnsupportedOperation):
        descriptor = None
    if descriptor is None:
        # Not a descriptor — a stream handed in whole. Nothing else can write to it but Python.
        writer = sys.stdout.buffer
    else:
        writer = os.fdopen(os.dup(descriptor), "wb", buffering=0)
        os.dup2(sys.stderr.fileno(), descriptor)
    serve(tools, sys.stdin.buffer, writer, **identity)
    return 0
