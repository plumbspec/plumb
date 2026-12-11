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
from plumb import mcp

def noisy(arguments):
    os.write(1, b"written straight to descriptor 1\\n")
    subprocess.run([sys.executable, "-c", "print('printed by a child that inherited stdout')"])
    print("printed by this process")
    return "the result", False

raise SystemExit(mcp.stdio([mcp.Tool("noisy", "noisy", "writes everywhere", {}, [], noisy)],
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

    from plumb import mcp

    ran: list[int] = []

    def slow(arguments):
        time.sleep(0.3)
        ran.append(0)
        return "first", False

    def quick(arguments):
        ran.append(int(arguments["n"]))
        return str(len(ran)), False

    tools = [mcp.Tool("slow", "slow", "", {}, [], slow),
             mcp.Tool("quick", "quick", "", {"n": {"type": "string"}}, ["n"], quick)]
    sent = [_request(0, "tools/call", {"name": "slow", "arguments": {}})] + [
        _request(n, "tools/call", {"name": "quick", "arguments": {"n": str(n)}}) for n in range(1, 41)]
    reader = io.BytesIO("".join(json.dumps(m) + "\n" for m in sent).encode())
    writer = io.BytesIO()
    mcp.serve(tools, reader, writer, name="t", version="0", instructions="")
    assert ran == [0, *range(1, 41)], ran
