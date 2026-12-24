"""``plumb mcp`` — the tool's verbs, served to an agent over the Model Context Protocol (`dev00-1-6`).

**An open standard, and no client named.** Whatever agent a developer runs, on a model they run
themselves or one they reach, speaks the protocol; nothing here knows or prefers which (`ur1`).
Both eras of it are served from one process, as the protocol's own compatibility rules describe:
the current revision is stateless, every request carrying its version in ``_meta``, and the
earlier revisions open with an ``initialize`` handshake that clients in use still send.

**The tools are the verbs** (`ur2`, `sr3`). ``board`` *is* the run: it is ``plumb board``, called
in this process, and hands back exactly what the command prints. ``story`` re-derives one story from
the manifest that board left, through the same command with ``--manifest``, so asking about a story
costs no second run of the suite (`nfr1`) and is told nothing the board would not say.

**The folder the client has open is served** (`ur5`, `sr6`, `sr7`). A client that declares roots
is asked for them — in the handshake era by a ``roots/list`` this server sends when a call needs
them, held until the client says they changed; in the current revision inside the call itself, as
its multi-round-trip requests are — and each call runs in the folder chosen, so the tool reads what
it would had it been started there. A client that names none is served the folder the server
started in.

**stdout is the protocol's alone.** The suite Plumb runs is somebody else's code and prints what it
likes, and so do runners. Where stdout is a real descriptor, the protocol takes a private copy of it
and descriptor 1 is pointed at stderr, so everything anything else writes, in this process or a
child, lands where a client logs it (`sr1`).

Written on the standard library, so it runs on the tool's floor and from inside the artifact
(`sr2`).
"""

from __future__ import annotations

import contextlib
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

from plumb import __version__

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

INSTRUCTIONS = (
    "Plumb says whether each story a project's tests cite is proven. Call `board` where you would "
    "run the tests: it runs the project's suite under observation and returns, per story, "
    "PROVEN or UNPROVEN with what to do next. Then call `story` with one id for that story's "
    "evidence, test by test; it reads the last board and runs nothing. Where goldspec's `gates` tool "
    "is connected too, check the spec with it before writing the tests that cite it.")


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


def _folders(roots: Any) -> list[Path]:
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


def _choose(folders: list[Path], marker: str) -> tuple[Path | None, str]:
    """The folder to serve, and — when the client has more than one open — a line saying why."""
    if len(folders) < 2:
        return (folders[0] if folders else None), ""
    holding = [folder for folder in folders if (folder / marker).exists()]
    chosen = holding[0] if holding else folders[0]
    why = (f"the first holding {marker}" if holding else f"none holds {marker}, so the first")
    return chosen, f"Serving {chosen}: {why} of the {len(folders)} folders the client has open."


def serve(tools: list[Tool], reader: BinaryIO, writer: BinaryIO, *, name: str, version: str,
          instructions: str, marker: str = "") -> None:
    """Answer requests from ``reader`` on ``writer`` until the client closes its end.

    Tool calls run on one worker, in the order they arrived, so a ping is still answered while a
    suite runs and a call sent after another sees what the first one did — a client may send its
    next call before the last is answered. One at a time, too, because a board is a whole suite.
    A client's word that its roots changed joins the same queue, so it lands between the calls it
    was sent between. ``marker`` is what the tools' common call reads in a project, by which one
    root is chosen among several.
    """
    by_name = {tool.name: tool for tool in tools}
    out = threading.Lock()
    calls: "queue.Queue[tuple | None]" = queue.Queue()
    handshake: list[str] = []  # the legacy revision an `initialize` chose, once one has
    declared: list[bool] = []  # whether that `initialize` declared the roots capability
    held: list[list] = []  # the roots a handshake-era client last named, until it says they changed
    replies: dict = {}  # answers to this server's own requests, by id
    replied = threading.Condition()
    closed: list[bool] = []
    numbered = [0]

    def send(message: dict) -> None:
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
        with out:
            writer.write(line.encode("utf-8"))
            writer.flush()

    def answer(rid, result: dict, modern: bool) -> None:
        send({"jsonrpc": "2.0", "id": rid,
              "result": {"resultType": "complete", **result} if modern else result})

    def fail(rid, code: int, message: str, data: Any = None) -> None:
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        send({"jsonrpc": "2.0", "id": rid, "error": error})

    def ask_for_roots() -> list:
        """A handshake-era client's roots: what it last named, or asked for now and held."""
        if held:
            return held[0]
        numbered[0] += 1
        rid = f"roots-{numbered[0]}"
        send({"jsonrpc": "2.0", "id": rid, "method": "roots/list"})
        with replied:
            replied.wait_for(lambda: rid in replies or bool(closed), timeout=ROOTS_WAIT)
            reply = replies.pop(rid, None)
        result = reply.get("result") if isinstance(reply, dict) else None
        roots = result.get("roots") if isinstance(result, dict) else None
        held[:] = [roots if isinstance(roots, list) else []]
        return held[0]

    def call(rid, params: dict, modern: bool) -> None:
        tool = by_name.get(params.get("name"))
        if tool is None:
            fail(rid, INVALID_PARAMS, f"Unknown tool: {params.get('name')}; this server has "
                                      f"{', '.join(by_name)}")
            return
        arguments = params.get("arguments") or {}
        refused = tool.refused(arguments)
        if refused:
            answer(rid, {"content": [{"type": "text", "text": refused}], "isError": True}, modern)
            return
        roots: Any = []
        if modern:
            meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
            capabilities = meta.get(CAPABILITIES_KEY)
            if isinstance(capabilities, dict) and "roots" in capabilities:
                given = params.get("inputResponses")
                if not isinstance(given, dict) or "roots" not in given:
                    send({"jsonrpc": "2.0", "id": rid,
                          "result": {"resultType": "input_required",
                                     "inputRequests": {"roots": {"method": "roots/list"}}}})
                    return
                roots = given["roots"].get("roots") if isinstance(given["roots"], dict) else []
        elif declared:
            roots = ask_for_roots()
        folder, why = _choose(_folders(roots), marker)
        started = os.getcwd()
        try:
            if folder is not None:
                os.chdir(folder)
            text, is_error = tool.run(arguments)
        except Exception as broke:  # a defect of ours, said as one rather than dropped
            text, is_error = f"{tool.name} failed inside {name}: {type(broke).__name__}: {broke}", True
        finally:
            os.chdir(started)
        if why:
            text = f"{why}\n{text}"
        answer(rid, {"content": [{"type": "text", "text": text}], "isError": is_error}, modern)

    def work() -> None:
        while True:
            taken = calls.get()
            if taken is None:
                return
            if taken == ("roots changed",):
                held.clear()
                continue
            call(*taken)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()

    for raw in reader:
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            fail(None, PARSE_ERROR, "Parse error: each line must be one JSON-RPC message")
            continue
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            fail(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST,
                 "Invalid request: expected one JSON-RPC 2.0 object")
            continue
        method = message.get("method")
        if method is None and "id" in message:
            with replied:  # an answer to this server's own request
                replies[message["id"]] = message
                replied.notify_all()
            continue
        if method == "notifications/roots/list_changed":
            calls.put(("roots changed",))
            continue
        if not isinstance(method, str) or "id" not in message:
            continue  # a notification no answer is owed for
        rid = message["id"]
        params = message.get("params") if isinstance(message.get("params"), dict) else {}

        if method == "initialize":
            asked = params.get("protocolVersion")
            chosen = asked if asked in LEGACY else LEGACY[0]
            handshake[:] = [chosen]
            capabilities = params.get("capabilities")
            declared[:] = [True] if isinstance(capabilities, dict) and isinstance(
                capabilities.get("roots"), dict) else []
            answer(rid, {"protocolVersion": chosen,
                         "capabilities": {"tools": {"listChanged": False}},
                         "serverInfo": {"name": name, "version": version},
                         "instructions": instructions}, False)
            continue

        requested = (params.get("_meta") or {}).get(VERSION_KEY) \
            if isinstance(params.get("_meta"), dict) else None
        if requested is None and handshake:
            modern = False
        elif requested in MODERN:
            modern = True
        else:
            fail(rid, UNSUPPORTED_VERSION, "Unsupported protocol version",
                 {"supported": [*MODERN, *LEGACY], "requested": requested})
            continue

        if method == "server/discover":
            answer(rid, {"supportedVersions": [*MODERN, *LEGACY],
                         "capabilities": {"tools": {"listChanged": False}},
                         "_meta": {"io.modelcontextprotocol/serverInfo":
                                   {"name": name, "version": version}},
                         "instructions": instructions}, modern)
        elif method == "ping":
            answer(rid, {}, modern)
        elif method == "tools/list":
            answer(rid, {"tools": [tool.listed() for tool in tools]}, modern)
        elif method == "tools/call":
            calls.put((rid, params, modern))
        else:
            fail(rid, NO_SUCH_METHOD, f"Method not found: {method}")

    with replied:  # nothing more will be answered: a call waiting on the client stops waiting
        closed.append(True)
        replied.notify_all()
    calls.put(None)  # the client closed its end: finish what it asked for, then stop
    worker.join()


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


# ----------------------------------------------------------------------------------------------
# plumb's own tools


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    """``plumb`` itself, in this process, with what it prints to each stream kept apart."""
    from plumb import cli

    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = cli.main(argv)
        except SystemExit as leaving:
            code = leaving.code if isinstance(leaving.code, int) else 2
    return code, printed.getvalue(), said.getvalue()


def _project_root(project: str) -> Path:
    """The folder a project's boards are kept under, outside it (`dev00-1-1`)."""
    from plumb.config import Config

    return Config.find(project).root


def _cannot(code: int, said: str) -> str:
    tail = "\n".join(said.strip().splitlines()[-30:])
    return f"Plumb could not board this project (exit {code}):\n{tail}"


def _board(arguments: dict) -> tuple[str, bool]:
    from plumb.cli import EXIT_CANNOT_BOARD
    from plumb.config import InvalidConfig

    from plumb import runs

    project = arguments.get("project", ".")
    try:
        root = _project_root(project)
    except InvalidConfig as bad:
        return f"Plumb could not read the project at {project}: {bad}", True
    # This board's own file, published whole when it finishes (`dev00-1-6-sr8`): a second board
    # never begins over this one's, and `story` reads the last to finish.
    began, kept = runs.kept_name(root), runs.kept_new(root)
    argv = ["board", "--project", project, "--emit-manifest", str(kept)]
    if arguments.get("scope"):
        argv += ["--scope", arguments["scope"]]
    code, printed, said = _run_cli(argv)
    if code == EXIT_CANNOT_BOARD or not printed.strip() or not kept.is_file():
        runs.unkeep_if_unchanged(root, began)
        return _cannot(code, said), True
    runs.keep(root, kept)
    return printed.rstrip("\n"), False


def _story(arguments: dict) -> tuple[str, bool]:
    from plumb.config import InvalidConfig

    from plumb import runs

    project, wanted = arguments.get("project", "."), arguments["id"]
    try:
        kept = runs.kept(_project_root(project))
    except InvalidConfig as bad:
        return f"Plumb could not read the project at {project}: {bad}", True
    if kept is None:
        return (f"no board has been run for {project} yet — call `board` first; `story` reads the "
                "last board and runs nothing"), True
    code, printed, said = _run_cli(["board", "--json", "--manifest", str(kept), "--project", project])
    try:
        stories = json.loads(printed)["stories"]
    except (ValueError, KeyError, TypeError):
        return _cannot(code, said), True
    story = stories.get(wanted)
    if story is None:
        return (f"{wanted} is not on the last board. It carries: "
                f"{', '.join(sorted(stories)) or 'no stories'}"), True
    return _render_story(wanted, story), False


def _render_story(wanted: str, story: dict) -> str:
    """One story from the board's JSON, in the board's own words, a line per fact."""
    achieved = ", ".join(story.get("achieved") or []) or "none"
    lines = [f"{wanted} — {story.get('label') or story.get('status')} (reached: {achieved})"]
    for condition in story.get("conditions") or []:
        lines.append(f"  [{condition['code']}] {condition.get('what', '')}")
        if condition.get("next_step"):
            lines.append(f"      next · {condition['next_step']}")
    evidence = story.get("evidence") or []
    lines.append(f"evidence — {len(evidence)} citing test(s):")
    for cited in evidence:
        through = ", ".join(cited.get("entered_through") or []) or "-"
        lines.append(f"  {cited.get('result')} · {cited.get('depth')} · {cited.get('grounding')} · "
                     f"through {through} · {cited.get('test')}"
                     + (f" · case {cited['case']}" if cited.get("case") else ""))
    if story.get("mutation"):
        lines.append(f"mutation — {json.dumps(story['mutation'], ensure_ascii=False)}")
    return "\n".join(lines)


PROJECT = {"type": "string", "description": "omit to board the folder the client has open; give "
                                            "a directory only for a different project"}

TOOLS = [
    Tool("board", "Run the suite and board it",
         "Run the project's test suite under observation and report, for each story its tests "
         "cite, whether it is PROVEN, with what to do next. This IS the test run: call it where "
         "you would run the tests, not as well as. It takes as long as the suite. Writes: the "
         "run's scratch under the user's cache directory, never inside the project; and the "
         "series file, only if the project's plumb.toml names one. Sends nothing anywhere.",
         {"project": PROJECT,
          "scope": {"type": "string",
                    "description": "show only stories whose id begins with this, for a project "
                                   "carrying more than one spec"}},
         [], _board),
    Tool("story", "One story's evidence",
         "One story from the last board: its status, every condition with its next step, and "
         "each citing test with its result, depth and what it reached. Reads the last `board` "
         "and runs nothing. Writes nothing.",
         {"id": {"type": "string", "description": "the story id, as the board prints it"},
          "project": PROJECT},
         ["id"], _story),
]


def main(args=None) -> int:
    return stdio(TOOLS, name="plumb", version=__version__, instructions=INSTRUCTIONS,
                 marker="plumb.toml")
