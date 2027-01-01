"""An agent has the tool's verbs as tools (`dev00-1-6`).

Driven through ``plumb.cli:main``, in-process, as `test_end_to_end.py` explains: the tracer lives in
this process, so a subprocess would ground nothing. The protocol's streams are handed in as the
process's own ``sys.stdin`` and ``sys.stdout``, which is how a client meets them. One case does run
the server as a separate process, because what it checks — that nothing but protocol reaches the
real stdout while a suite prints — is a property of file descriptors, not of Python objects.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from plumb import cli

from test_end_to_end import project

REPO = Path(__file__).resolve().parent.parent

MODERN = "2026-07-28"
LEGACY = "2025-06-18"

COUNTED = '''
import pytest
from pathlib import Path

@pytest.mark.proves("APP-1", depth="unit")
def test_one():
    from {pkg}.core import double
    with open(Path(__file__).with_name("ran.txt"), "a") as ran:
        ran.write("x")
    print("a line the suite prints, which must never reach the protocol")
    assert double(2) == 4
'''


def _meta(version=MODERN):
    return {"_meta": {"io.modelcontextprotocol/protocolVersion": version,
                      "io.modelcontextprotocol/clientInfo": {"name": "a-client", "version": "1"},
                      "io.modelcontextprotocol/clientCapabilities": {}}}


def _request(rid, method, params=None, version=MODERN):
    merged = dict(params or {})
    if version:
        merged.update(_meta(version))
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": merged}


def _serve(monkeypatch, *messages) -> dict:
    """Every answer the server gives to ``messages``, by request id, served through the entry point."""
    stdin = io.TextIOWrapper(io.BytesIO(
        "".join(m if isinstance(m, str) else json.dumps(m) + "\n" for m in messages).encode()))
    raw = io.BytesIO()
    stdout = io.TextIOWrapper(raw, write_through=True)
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", stdout)
    assert cli.main(["mcp"]) == 0
    lines = raw.getvalue().decode().splitlines()
    answers = [json.loads(line) for line in lines]
    return {answer.get("id"): answer for answer in answers}


def _text(answer) -> str:
    return "\n".join(item["text"] for item in answer["result"]["content"])


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_a_client_of_either_era_is_served(monkeypatch):
    """`dev00-1-6-ur1`: the open standard, as the clients a developer runs speak it — the current
    revision, stateless with its version on every request, and the handshake earlier revisions
    open with, which clients in use today still send."""
    answers = _serve(monkeypatch,
                     _request(1, "server/discover"),
                     _request(2, "tools/list"))
    discovered = answers[1]["result"]
    assert MODERN in discovered["supportedVersions"] and LEGACY in discovered["supportedVersions"]
    assert "tools" in discovered["capabilities"]
    assert discovered["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "plumb"
    assert "board" in discovered["instructions"], "the server says what the agent should do first"
    assert [t["name"] for t in answers[2]["result"]["tools"]] == ["board", "story"]

    answers = _serve(monkeypatch,
                     {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": LEGACY, "capabilities": {},
                                 "clientInfo": {"name": "a-client", "version": "1"}}},
                     {"jsonrpc": "2.0", "method": "notifications/initialized"},
                     {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                     {"jsonrpc": "2.0", "id": 3, "method": "ping"})
    assert answers[1]["result"]["protocolVersion"] == LEGACY
    assert answers[1]["result"]["serverInfo"]["name"] == "plumb"
    assert [t["name"] for t in answers[2]["result"]["tools"]] == ["board", "story"]
    assert answers[3]["result"] == {}
    assert None not in answers, "a notification is never answered"


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_a_version_it_does_not_speak_is_refused_naming_those_it_does(monkeypatch):
    answers = _serve(monkeypatch, _request(1, "tools/list", version="1900-01-01"),
                     _request(2, "tools/list", version=None))
    for rid in (1, 2):
        error = answers[rid]["error"]
        assert error["code"] == -32022 and MODERN in error["data"]["supported"], error
    assert answers[1]["error"]["data"]["requested"] == "1900-01-01"


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_a_line_that_is_not_a_request_is_answered_as_the_protocol_says(monkeypatch):
    answers = _serve(monkeypatch, "this is not json\n",
                     _request(2, "no/such-method"),
                     _request(3, "tools/call", {"name": "no-such-tool", "arguments": {}}))
    assert answers[None]["error"]["code"] == -32700
    assert answers[2]["error"]["code"] == -32601
    assert answers[3]["error"]["code"] == -32602 and "no-such-tool" in answers[3]["error"]["message"]


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_the_server_tells_an_agent_where_a_spec_is_checked(monkeypatch):
    """`dev00-1-6-ur6`: an agent connected to this one hears of goldspec's gates too."""
    answered = _serve(monkeypatch, _request(1, "initialize", {"protocolVersion": MODERN}))
    said = json.dumps(answered[1]["result"])
    assert "goldspec" in said and "gates" in said


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_each_tool_says_what_it_writes(monkeypatch):
    """`dev00-1-6-sr4`: as the footprint does — so a client asking a person to approve a call shows
    them what it will leave behind."""
    tools = {t["name"]: t for t in _serve(monkeypatch, _request(1, "tools/list"))[1]["result"]["tools"]}
    assert "Writes" in tools["board"]["description"] and "cache" in tools["board"]["description"]
    assert "Writes nothing" in tools["story"]["description"]
    assert tools["story"]["inputSchema"]["required"] == ["id"]


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_the_board_tool_is_the_run_and_answers_what_the_command_line_does(monkeypatch, capsys, tmp_path):
    """`dev00-1-6-ur2`, `sr3`: running the board is running the suite, and the agent is handed the
    board a developer is printed — derived by the same code, so the two cannot disagree."""
    root = project(tmp_path, COUNTED)
    monkeypatch.syspath_prepend(root + "/src")
    monkeypatch.chdir(root)

    answers = _serve(monkeypatch, _request(1, "tools/call", {"name": "board", "arguments": {}}))
    result = answers[1]["result"]
    assert result["isError"] is False and result["resultType"] == "complete"
    handed = _text(answers[1])
    assert (Path(root) / "ran.txt").read_text() == "x", "the board ran the suite, once"
    assert "APP-1" in handed and "BOARD" in handed
    assert "a line the suite prints" not in handed, "the suite's own output is not the board"

    monkeypatch.undo()
    monkeypatch.syspath_prepend(root + "/src")
    monkeypatch.chdir(root)
    capsys.readouterr()
    assert cli.main(["board"]) == 0
    printed = capsys.readouterr().out
    assert _board_lines(handed) == _board_lines(printed)


def _board_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if "PROVEN" in line or line.startswith("  proven:")]


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_one_story_is_read_back_from_the_last_board_without_running_again(monkeypatch, tmp_path):
    """`dev00-1-6-ur3`, `nfr1`: the summary first, one story's evidence when asked — and asking
    costs no second run of the suite."""
    root = project(tmp_path, COUNTED)
    monkeypatch.syspath_prepend(root + "/src")
    monkeypatch.chdir(root)
    answers = _serve(monkeypatch,
                     _request(1, "tools/call", {"name": "board", "arguments": {"project": root}}),
                     _request(2, "tools/call", {"name": "story",
                                                "arguments": {"id": "APP-1", "project": root}}),
                     _request(3, "tools/call", {"name": "story",
                                                "arguments": {"id": "APP-9", "project": root}}))
    told = _text(answers[2])
    assert answers[2]["result"]["isError"] is False, told
    assert told.splitlines()[0].startswith("APP-1")
    assert "test_one" in told and "passed" in told
    assert (Path(root) / "ran.txt").read_text() == "x", "reading a story ran nothing"
    assert answers[3]["result"]["isError"] is True and "APP-1" in _text(answers[3]), (
        "an id the board does not carry is named, with the ids it does")


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_a_call_that_cannot_run_is_a_result_naming_why_and_the_repair(monkeypatch, tmp_path):
    """`dev00-1-6-sr5`: answered as a result the model can read and act on, never as a protocol
    error it cannot."""
    unboarded = project(tmp_path / "unboarded", COUNTED)
    misdeclared = project(tmp_path / "misdeclared", COUNTED, config="adapter = 'cobol'\n")
    monkeypatch.chdir(unboarded)
    answers = _serve(monkeypatch,
                     _request(1, "tools/call", {"name": "story",
                                                "arguments": {"id": "APP-1", "project": unboarded}}),
                     _request(2, "tools/call", {"name": "board", "arguments": {"project": misdeclared}}),
                     _request(3, "tools/call", {"name": "story", "arguments": {"id": 7}}))
    assert answers[1]["result"]["isError"] is True and "call `board` first" in _text(answers[1])
    assert answers[2]["result"]["isError"] is True and "'cobol' is not one of" in _text(answers[2])
    assert answers[3]["result"]["isError"] is True and "id" in _text(answers[3])


@pytest.mark.proves("dev00-1-6", depth="smoke")
def test_nothing_but_protocol_reaches_the_clients_stdout_while_a_suite_prints(tmp_path):
    """The stdio transport's one hard rule: the server's stdout carries protocol messages and nothing
    else. The suite plumb runs is somebody else's code and prints what it likes, and so does the
    runner; all of it has to land on stderr, where a client logs it."""
    root = project(tmp_path, COUNTED)
    messages = [_request(1, "server/discover"),
                _request(2, "tools/call", {"name": "board", "arguments": {"project": root}})]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(REPO / "src"), root + "/src"])}
    done = subprocess.run([sys.executable, "-m", "plumb.cli", "mcp"], cwd=root, env=env,
                          input="".join(json.dumps(m) + "\n" for m in messages),
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    lines = done.stdout.splitlines()
    assert len(lines) == 2, done.stdout[-2000:]
    answers = {json.loads(line)["id"]: json.loads(line) for line in lines}
    assert "APP-1" in _text(answers[2])
    assert "a line the suite prints" not in done.stdout


WRITES_PAST_PYTHON = '''
import os, subprocess, sys
from plumb import mcp, mcpwire

def noisy(arguments):
    os.write(1, b"written straight to descriptor 1\\n")
    subprocess.run([sys.executable, "-c", "print('printed by a child that inherited stdout')"])
    print("printed by this process")
    return "the result", False

raise SystemExit(mcpwire.stdio([mcpwire.Tool("noisy", "noisy", "writes everywhere", {}, [], noisy)],
                           name="t", version="0", instructions=""))
'''


@pytest.mark.proves("dev00-1-6", depth="smoke")
def test_a_write_past_python_lands_on_stderr_and_never_on_the_protocol(tmp_path):
    """The guard itself, which the board case above cannot reach: the Python runner keeps its own
    output, so nothing it does arrives at descriptor 1. A native library, or a child started with
    stdout inherited, writes there directly, and only the descriptor being moved keeps the protocol
    clean."""
    script = tmp_path / "noisy_server.py"
    script.write_text(WRITES_PAST_PYTHON)
    messages = [_request(1, "tools/call", {"name": "noisy", "arguments": {}})]
    done = subprocess.run([sys.executable, str(script)], cwd=tmp_path,
                          env={**os.environ, "PYTHONPATH": str(REPO / "src")},
                          input="".join(json.dumps(m) + "\n" for m in messages),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["result"]["content"][0]["text"] == "the result", (
        done.stdout)
    for noise in ("descriptor 1", "inherited stdout", "this process"):
        assert noise in done.stderr, (noise, done.stderr)


@pytest.mark.proves("dev00-1-6", depth="unit")
def test_calls_sent_before_the_last_is_answered_run_in_the_order_sent():
    """A client may send its next call before the last is answered. A call that reads what an
    earlier one did — a story after the board that made it — must run after it, however long the
    earlier one takes. Forty calls wait behind a slow one, which is where a lock alone gives no
    order: the board caught a story answered before the board that made it."""
    import time

    from plumb import mcp, mcpwire

    ran: list[int] = []

    def slow(arguments):
        time.sleep(0.3)
        ran.append(0)
        return "first", False

    def quick(arguments):
        ran.append(int(arguments["n"]))
        return str(len(ran)), False

    tools = [mcpwire.Tool("slow", "slow", "", {}, [], slow),
             mcpwire.Tool("quick", "quick", "", {"n": {"type": "string"}}, ["n"], quick)]
    sent = [_request(0, "tools/call", {"name": "slow", "arguments": {}})] + [
        _request(n, "tools/call", {"name": "quick", "arguments": {"n": str(n)}}) for n in range(1, 41)]
    reader = io.BytesIO("".join(json.dumps(m) + "\n" for m in sent).encode())
    writer = io.BytesIO()
    mcpwire.serve(tools, reader, writer, name="t", version="0", instructions="")
    assert ran == [0, *range(1, 41)], ran


# ----------------------------------------------------------------------------------------------
# The folder the client has open (`dev00-1-6-ur5`)


def _where(arguments):
    return os.getcwd(), False


def _where_tools():
    from plumb import mcp, mcpwire

    return [mcpwire.Tool("where", "where", "", {}, [], _where)]


def _served(*messages, marker="plumb.toml") -> list[dict]:
    """Everything the server writes for ``messages``, in order: answers and its own requests."""
    from plumb import mcp, mcpwire

    reader = io.BytesIO("".join(json.dumps(m) + "\n" for m in messages).encode())
    writer = io.BytesIO()
    mcpwire.serve(_where_tools(), reader, writer, name="t", version="0", instructions="",
              marker=marker)
    return [json.loads(line) for line in writer.getvalue().decode().splitlines()]


def _initialize(roots=True):
    capabilities = {"roots": {"listChanged": True}} if roots else {}
    return [{"jsonrpc": "2.0", "id": "i", "method": "initialize",
             "params": {"protocolVersion": LEGACY, "capabilities": capabilities,
                        "clientInfo": {"name": "a-client", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"}]


def _call(rid, name="where", arguments=None, **params):
    return {"jsonrpc": "2.0", "id": rid, "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}, **params}}


def _roots(rid, *folders):
    """The client's answer to the server's ``rid``-th `roots/list`, ids as the server numbers them."""
    return {"jsonrpc": "2.0", "id": f"roots-{rid}",
            "result": {"roots": [{"uri": Path(f).as_uri(), "name": Path(f).name} for f in folders]}}


def _answer(sent, rid):
    return next(m for m in sent if m.get("id") == rid and "result" in m)


@pytest.mark.proves("dev00-1-6", depth="unit")
def test_a_handshake_client_that_declares_roots_is_served_its_open_folder(tmp_path):
    """`dev00-1-6-sr6`: asked for when a call needs it, held while nothing changes, and asked for
    again after the client says the roots changed — a call sent after the change sees it."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir(), second.mkdir()
    sent = _served(*_initialize(),
                   _call(1), _roots(1, first),
                   _call(2),
                   {"jsonrpc": "2.0", "method": "notifications/roots/list_changed"},
                   _call(3), _roots(2, second))
    asked = [m for m in sent if m.get("method") == "roots/list"]
    assert [m["id"] for m in asked] == ["roots-1", "roots-2"], sent
    assert _text(_answer(sent, 1)) == str(first)
    assert _text(_answer(sent, 2)) == str(first), "nothing changed, so nothing was asked again"
    assert _text(_answer(sent, 3)) == str(second)
    assert os.getcwd() != str(second), "the server's own folder is put back after the call"


@pytest.mark.proves("dev00-1-6", depth="unit")
def test_a_current_revision_client_is_asked_for_its_roots_inside_the_call(tmp_path):
    """`dev00-1-6-sr6`: the current revision has no server-sent request; the call is answered as
    needing input, naming `roots/list`, and the client's retry carries the roots."""
    folder = tmp_path / "open"
    folder.mkdir()
    declares = {"_meta": {**_meta()["_meta"],
                          "io.modelcontextprotocol/clientCapabilities": {"roots": {}}}}
    sent = _served(_call(1, **declares),
                   _call(2, **declares, inputResponses={
                       "roots": {"roots": [{"uri": folder.as_uri()}]}}))
    needs = _answer(sent, 1)["result"]
    assert needs["resultType"] == "input_required", needs
    assert needs["inputRequests"] == {"roots": {"method": "roots/list"}}
    done = _answer(sent, 2)
    assert done["result"]["resultType"] == "complete" and _text(done) == str(folder)


@pytest.mark.proves("dev00-1-6", depth="unit")
def test_among_several_roots_the_one_holding_the_project_is_served_and_named(tmp_path):
    """`dev00-1-6-sr7`: the first root holding `plumb.toml`, or the first when none does; either
    way the result says which folder it served and why."""
    docs, app, other = tmp_path / "docs", tmp_path / "app", tmp_path / "other"
    for folder in (docs, app, other):
        folder.mkdir()
    (app / "plumb.toml").write_text("")
    sent = _served(*_initialize(), _call(1), _roots(1, docs, app, other))
    told = _text(_answer(sent, 1)).splitlines()
    assert told[-1] == str(app), told
    assert str(app) in told[0] and "plumb.toml" in told[0] and "3" in told[0], told

    (app / "plumb.toml").unlink()
    sent = _served(*_initialize(), _call(1), _roots(1, docs, app, other))
    told = _text(_answer(sent, 1)).splitlines()
    assert told[-1] == str(docs) and str(docs) in told[0] and "plumb.toml" in told[0], told


@pytest.mark.proves("dev00-1-6", depth="unit")
def test_a_client_that_names_no_folder_is_served_the_one_the_server_started_in(tmp_path, monkeypatch):
    """`dev00-1-6-sr6`: no roots declared, roots refused, an empty list, or a client gone before it
    answered — each serves the folder the server was started in, as before roots were asked."""
    monkeypatch.chdir(tmp_path)
    here = str(tmp_path)
    no_roots = _served(*_initialize(roots=False), _call(1))
    assert not [m for m in no_roots if m.get("method") == "roots/list"], "nothing undeclared is asked"
    assert _text(_answer(no_roots, 1)) == here
    refused = _served(*_initialize(), _call(1),
                      {"jsonrpc": "2.0", "id": "roots-1",
                       "error": {"code": -32601, "message": "Method not found"}})
    assert _text(_answer(refused, 1)) == here
    assert _text(_answer(_served(*_initialize(), _call(1), _roots(1)), 1)) == here
    assert _text(_answer(_served(*_initialize(), _call(1)), 1)) == here, "the client closed"
    modern = _served(_call(1, **_meta()))
    assert _answer(modern, 1)["result"]["resultType"] == "complete", "no roots declared, none asked"


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_the_board_is_of_the_folder_the_client_has_open_wherever_the_server_started(
        monkeypatch, tmp_path):
    """`dev00-1-6-ur5`: a client that starts its servers with no project folder still has its
    project boarded, and no path was typed for it."""
    root = project(tmp_path / "open", COUNTED)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.syspath_prepend(root + "/src")
    monkeypatch.chdir(elsewhere)
    answers = _serve(monkeypatch, *_initialize(),
                     _call(1, "board"), _roots(1, root))
    assert answers[1]["result"]["isError"] is False, _text(answers[1])
    assert "APP-1" in _text(answers[1])
    assert (Path(root) / "ran.txt").read_text() == "x"


@pytest.mark.proves("dev00-1-6", depth="wiring")
def test_each_board_the_server_runs_is_kept_whole_and_story_reads_the_last(monkeypatch, tmp_path):
    """`dev00-1-6-sr8`: a second board never overwrote the first's file, and a board that could not
    run left the earlier one to be read back as though it were the last."""
    from plumb import runs

    root = project(tmp_path, COUNTED)
    monkeypatch.syspath_prepend(root + "/src")
    monkeypatch.chdir(root)
    call = lambda n, name, **args: _request(n, "tools/call", {"name": name, "arguments": {"project": root, **args}})
    _serve(monkeypatch, call(1, "board"), call(2, "board"))

    kept = sorted(f for f in (runs.project_dir(root) / "boards").iterdir() if f.suffix == ".json")
    assert len(kept) == 2, f"two boards, and {len(kept)} kept — the second began over the first"

    told = _serve(monkeypatch, call(3, "story", id="APP-1"))[3]
    assert told["result"]["isError"] is False, _text(told)

    # A board that cannot run, for a reason about the run: a test module that will not import.
    broken = next(Path(root).glob("test_*.py"))
    broken.write_text("this is not python (\n")
    answers = _serve(monkeypatch, call(4, "board"), call(5, "story", id="APP-1"))
    assert answers[4]["result"]["isError"] is True
    assert answers[5]["result"]["isError"] is True and "call `board` first" in _text(answers[5]), (
        "story answered from a board older than the one that just failed")


@pytest.mark.proves("dev00-1-7", depth="wiring")
def test_a_story_is_one_answer_from_the_shell_and_from_the_tool(monkeypatch, capsys, tmp_path):
    """`dev00-1-7-sr1`, `sr2`: a board run from the shell is the one both then read."""
    root = project(tmp_path, COUNTED)
    monkeypatch.syspath_prepend(root + "/src")
    monkeypatch.chdir(root)
    assert cli.main(["board"]) == 0
    assert "manifest →" not in capsys.readouterr().err, "keeping a board is not announced"

    assert cli.main(["story", "APP-1"]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("APP-1") and "test_one" in printed

    answers = _serve(monkeypatch, _request(1, "tools/call", {"name": "story",
                                                             "arguments": {"id": "APP-1", "project": root}}))
    assert _text(answers[1]).rstrip() == printed.rstrip()
    assert (Path(root) / "ran.txt").read_text() == "x", "reading a story ran nothing"


@pytest.mark.proves("dev00-1-7", depth="wiring")
def test_a_story_that_cannot_be_answered_says_why(monkeypatch, capsys, tmp_path):
    """`dev00-1-7-sr2`: no board yet is exit 2, as a board that cannot run is; an unknown id is 1."""
    root = project(tmp_path, COUNTED)
    monkeypatch.syspath_prepend(root + "/src")
    monkeypatch.chdir(root)
    assert cli.main(["story", "APP-1"]) == 2
    assert "plumb board" in capsys.readouterr().err
    assert cli.main(["board"]) == 0
    capsys.readouterr()
    assert cli.main(["story", "APP-9"]) == 1
    said = capsys.readouterr()
    assert "APP-1" in said.err and not said.out
