"""The protocol layer an agent's tools are served through: lines in, lines out, the roots a client has open.

`mcp.py` held the wire, the roots negotiation, the handshake and the dispatch in one 178-line function
(`serve`), so it could only be tried by running the whole of it. Each is now a part handed what it touches:
a `Wire` its stream, `Roots` its wire and how long to wait, a `Server` its tools and its identity. The
end-to-end tests in `test_mcp.py` still drive the whole of it, unchanged.

The module is **the same file in goldspec and in plumb**: the two products share no code and each carries its
own copy, so the copy is one text with no product's name in it, and a test in each repo compares it to the
other's when both are checked out. goldspec's is the one to change; plumb takes a copy.

**Technical, so in tests and not in the spec:** a developer is told the agent's tools are the verbs, served over
an open protocol (`dev00-1-6`). How the serving is divided is not something they are told.
"""

from __future__ import annotations

import ast
import io
import json
import os
import threading
import time
from pathlib import Path

import pytest

from plumb import mcpwire as wire

SRC = Path(wire.__file__).parent
MODERN = wire.MODERN[0]
LEGACY = wire.LEGACY[0]


# ---- Tool: one verb as the protocol lists it ---------------------------------------------------


def _tool(**over):
    args = dict(name="t", title="T", description="d", properties={"a": {"type": "string"}}, required=["a"],
                run=lambda arguments: ("ok", False))
    args.update(over)
    return wire.Tool(**args)


def test_a_tool_is_listed_with_a_schema_that_refuses_what_it_does_not_declare():
    assert _tool().listed() == {"name": "t", "title": "T", "description": "d", "inputSchema": {
        "type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"],
        "additionalProperties": False}}


@pytest.mark.parametrize("arguments, said", [
    ("x", "arguments must be an object"),
    ({}, "`a` is required"),
    ({"a": "x", "b": 1}, "`b` is not an argument of t; it takes a"),
    ({"a": 1}, "`a` must be a string"),
])
def test_arguments_that_are_wrong_are_told_so_a_model_can_correct_the_call(arguments, said):
    assert _tool().refused(arguments) == said


def test_a_boolean_and_a_list_of_strings_are_checked_for_what_they_are():
    tool = _tool(properties={"b": {"type": "boolean"}, "l": {"type": "array"}}, required=[])
    assert tool.refused({"b": "yes"}) == "`b` must be true or false"
    assert tool.refused({"l": "x"}) == "`l` must be a list of strings"
    assert tool.refused({"l": ["x", 2]}) == "`l` must be a list of strings"
    assert tool.refused({"b": True, "l": ["x"]}) is None


def test_arguments_that_are_right_are_not_refused():
    assert _tool().refused({"a": "x"}) is None


# ---- folders and choose: which of the client's roots is served ---------------------------------


def test_a_root_is_a_folder_that_exists_named_by_a_file_uri(tmp_path):
    here = tmp_path / "here"
    here.mkdir()
    elsewhere = "https://example.invalid" + str(here)        # a folder that exists, named by a scheme that is not a file
    roots = [{"uri": here.as_uri()}, {"uri": (tmp_path / "gone").as_uri()}, {"uri": elsewhere},
             {"uri": 3}, {"name": "no uri"}, "text", None]
    assert wire.folders(roots) == [here]


def test_roots_that_are_not_a_list_name_no_folder():
    assert wire.folders(None) == [] and wire.folders({"uri": "file:///"}) == []


def test_no_folder_or_one_folder_is_served_without_a_reason(tmp_path):
    assert wire.choose([], "m") == (None, "")
    assert wire.choose([tmp_path], "m") == (tmp_path, "")


def test_among_several_the_first_holding_the_marker_is_served_and_the_reason_says_so(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    (b / "spec").mkdir()
    chosen, why = wire.choose([a, b], "spec")
    assert chosen == b and why == f"Serving {b}: the first holding spec of the 2 folders the client has open."


def test_among_several_none_holding_the_marker_the_first_is_served_and_the_reason_says_so(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    assert wire.choose([a, b], "spec") == (a, f"Serving {a}: none holds spec, so the first of the 2 folders the client has open.")


def test_what_holds_the_marker_can_be_decided_by_the_caller(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    assert wire.choose([a, b], "x", lambda folder: folder == b)[0] == b


# ---- Wire: lines out, one at a time ------------------------------------------------------------


def _lines(out: io.BytesIO) -> list[dict]:
    return [json.loads(line) for line in out.getvalue().decode("utf-8").splitlines()]


def test_a_message_is_one_compact_line_and_what_is_not_ascii_is_kept_as_written():
    out = io.BytesIO()
    wire.Wire(out).send({"a": "é", "b": [1]})
    assert out.getvalue() == '{"a":"é","b":[1]}\n'.encode("utf-8")


def test_an_answer_in_the_current_revision_says_it_is_complete_and_in_the_earlier_ones_does_not():
    out = io.BytesIO()
    one = wire.Wire(out)
    one.answer(1, {"x": 1}, True)
    one.answer(2, {"x": 1}, False)
    assert _lines(out) == [{"jsonrpc": "2.0", "id": 1, "result": {"resultType": "complete", "x": 1}},
                           {"jsonrpc": "2.0", "id": 2, "result": {"x": 1}}]


def test_a_failure_carries_its_data_only_when_it_has_some():
    out = io.BytesIO()
    one = wire.Wire(out)
    one.fail(1, -32601, "no")
    one.fail(2, -32022, "old", {"supported": []})
    assert _lines(out) == [{"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "no"}},
                           {"jsonrpc": "2.0", "id": 2, "error": {"code": -32022, "message": "old", "data": {"supported": []}}}]


class Descriptor:
    """A stream whose write and flush are two steps, as a real descriptor's are: a second writer arriving between
    them is the interleaving the lock exists to prevent, and a BytesIO, whose write is atomic, cannot show it."""

    def __init__(self):
        self.lines, self.pending, self.collisions = [], None, 0

    def write(self, data):
        if self.pending is not None:
            self.collisions += 1
        self.pending = data
        time.sleep(0.0002)

    def flush(self):
        if self.pending is not None:
            self.lines.append(self.pending)
            self.pending = None


def test_lines_sent_from_several_threads_are_never_mixed():
    out = Descriptor()
    one = wire.Wire(out)
    threads = [threading.Thread(target=lambda n=n: [one.send({"n": n, "i": i, "pad": "x" * 200}) for i in range(25)])
               for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert out.collisions == 0 and len(out.lines) == 200


# ---- Roots: what the client has open, asked for when a call needs it ---------------------------


def _roots(wait=5.0):
    out = io.BytesIO()
    return wire.Roots(wire.Wire(out), wait=wait), out


def _answer(roots, rid, folders):
    roots.reply({"jsonrpc": "2.0", "id": rid, "result": {"roots": folders}})


def test_the_client_is_asked_once_and_what_it_names_is_held_until_it_says_they_changed():
    roots, out = _roots()
    _answer(roots, "roots-1", [{"uri": "file:///a"}])
    assert roots.ask() == [{"uri": "file:///a"}]
    assert roots.ask() == [{"uri": "file:///a"}], "held, not asked again"
    assert [m["method"] for m in _lines(out)] == ["roots/list"] and _lines(out)[0]["id"] == "roots-1"
    roots.changed()
    _answer(roots, "roots-2", [{"uri": "file:///b"}])
    assert roots.ask() == [{"uri": "file:///b"}]
    assert [m["id"] for m in _lines(out)] == ["roots-1", "roots-2"]


@pytest.mark.parametrize("reply", [None, "no", {"result": "no"}, {"result": {"roots": "no"}}, {"error": {"code": 1}}])
def test_a_client_that_answers_with_something_that_is_not_a_list_of_roots_names_none(reply):
    roots, _ = _roots()
    if reply is not None:
        roots.reply({"jsonrpc": "2.0", "id": "roots-1", **(reply if isinstance(reply, dict) else {"result": reply})})
    roots.close()
    assert roots.ask() == []


def test_a_client_that_never_answers_is_waited_for_no_longer_than_it_is_told_to():
    roots, _ = _roots(wait=0.1)
    started = time.time()
    assert roots.ask() == []
    assert time.time() - started < 3


def test_a_client_that_closes_its_end_stops_the_wait_at_once():
    roots, _ = _roots(wait=60)
    threading.Timer(0.1, roots.close).start()
    started = time.time()
    assert roots.ask() == []
    assert time.time() - started < 5


# ---- Server: the protocol, through scripted streams --------------------------------------------


def _say(message) -> str:
    return message if isinstance(message, str) else json.dumps(message)


def _request(rid, method, params=None, version=MODERN):
    merged = dict(params or {})
    if version:
        merged["_meta"] = {**merged.get("_meta", {}), wire.VERSION_KEY: version}
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": merged}


def _serve(script, tools=(), **identity):
    reader = io.BytesIO(("\n".join(_say(m) for m in script) + "\n").encode("utf-8"))
    out = io.BytesIO()
    wire.Server(list(tools), out, name="t", version="9", instructions="read me", **identity).run(reader)
    return _lines(out)


def _by_id(replies):
    return {m["id"]: m for m in replies if "id" in m}


def test_a_handshake_chooses_the_revision_asked_for_when_it_is_served_and_the_newest_when_it_is_not():
    for asked, chosen in ((wire.LEGACY[1], wire.LEGACY[1]), ("1999-01-01", wire.LEGACY[0]), (None, wire.LEGACY[0])):
        got = _serve([{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": asked}}])[0]["result"]
        assert got["protocolVersion"] == chosen
        assert got["serverInfo"] == {"name": "t", "version": "9"} and got["instructions"] == "read me"
        assert got["capabilities"] == {"tools": {"listChanged": False}} and "resultType" not in got


def test_a_request_naming_no_revision_and_no_handshake_before_it_is_refused_saying_what_is_served():
    got = _serve([_request(1, "ping", version=None)])[0]["error"]
    assert got["code"] == wire.UNSUPPORTED_VERSION and got["data"] == {
        "supported": [*wire.MODERN, *wire.LEGACY], "requested": None}


def test_a_request_naming_a_revision_that_is_not_served_is_refused_naming_it():
    assert _serve([_request(1, "ping", version="1999-01-01")])[0]["error"]["data"]["requested"] == "1999-01-01"


def test_after_a_handshake_a_request_needs_no_revision_and_is_answered_in_the_earlier_form():
    replies = _by_id(_serve([{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                             _request(2, "ping", version=None)]))
    assert replies[2]["result"] == {}


def test_in_the_current_revision_an_answer_says_it_is_complete():
    assert _serve([_request(1, "ping")])[0]["result"] == {"resultType": "complete"}


def test_the_server_describes_itself_to_a_client_that_asks_which_revisions_it_speaks():
    got = _serve([_request(1, "server/discover")])[0]["result"]
    assert got["supportedVersions"] == [*wire.MODERN, *wire.LEGACY] and got["instructions"] == "read me"
    assert got["_meta"] == {"io.modelcontextprotocol/serverInfo": {"name": "t", "version": "9"}}


def test_the_tools_are_listed_as_each_describes_itself():
    got = _serve([_request(1, "tools/list")], [_tool()])[0]["result"]
    assert got["tools"] == [_tool().listed()]


def test_a_method_nobody_serves_is_said_not_to_exist():
    got = _serve([_request(1, "resources/list")])[0]["error"]
    assert got == {"code": wire.NO_SUCH_METHOD, "message": "Method not found: resources/list"}


def test_a_line_that_is_not_json_is_a_parse_error_and_the_server_goes_on():
    replies = _serve(["{not json", "", _request(2, "ping")])
    assert replies[0]["error"]["code"] == wire.PARSE_ERROR and replies[0]["id"] is None
    assert replies[1]["id"] == 2, "a blank line is skipped, and the next request is answered"


@pytest.mark.parametrize("message", ['[1]', '{"id": 5}', '{"jsonrpc": "1.0", "id": 5, "method": "ping"}'])
def test_a_message_that_is_not_a_json_rpc_two_object_is_an_invalid_request(message):
    assert _serve([message])[0]["error"]["code"] == wire.INVALID_REQUEST


def test_a_notification_is_owed_no_answer_and_neither_is_an_answer_to_a_request_the_server_never_sent():
    assert _serve([{"jsonrpc": "2.0", "method": "notifications/initialized"},
                   {"jsonrpc": "2.0", "id": 7, "result": {}}]) == []


def test_a_call_to_a_tool_there_is_not_names_the_tools_there_are():
    got = _serve([_request(1, "tools/call", {"name": "nope"})], [_tool(name="a"), _tool(name="b")])[0]["error"]
    assert got["code"] == wire.INVALID_PARAMS and got["message"] == "Unknown tool: nope; this server has a, b"


def test_a_call_with_arguments_that_are_wrong_is_answered_as_an_error_result_saying_what_is_wrong():
    got = _serve([_request(1, "tools/call", {"name": "t", "arguments": {}})], [_tool()])[0]["result"]
    assert got["isError"] is True and got["content"] == [{"type": "text", "text": "`a` is required"}]


def test_a_call_is_answered_with_what_the_tool_returned():
    tool = _tool(run=lambda arguments: (f"got {arguments['a']}", False))
    got = _serve([_request(1, "tools/call", {"name": "t", "arguments": {"a": "x"}})], [tool])[0]["result"]
    assert got == {"resultType": "complete", "content": [{"type": "text", "text": "got x"}], "isError": False}


def test_a_tool_that_breaks_is_said_to_have_broken_and_the_server_goes_on():
    def broken(arguments):
        raise ValueError("boom")
    replies = _serve([_request(1, "tools/call", {"name": "t", "arguments": {"a": "x"}}), _request(2, "ping")],
                     [_tool(run=broken)])
    assert _by_id(replies)[1]["result"]["content"][0]["text"] == "t failed inside t: ValueError: boom"
    assert _by_id(replies)[1]["result"]["isError"] is True and 2 in _by_id(replies)


def test_calls_are_answered_in_the_order_they_were_sent():
    order = []
    tool = _tool(run=lambda arguments: (order.append(arguments["a"]) or arguments["a"], False))
    _serve([_request(n, "tools/call", {"name": "t", "arguments": {"a": str(n)}}) for n in range(1, 6)], [tool])
    assert order == ["1", "2", "3", "4", "5"]


def _where(arguments):
    return os.getcwd(), False


def _folder(tmp_path, name, holding=False):
    folder = tmp_path / name
    folder.mkdir()
    if holding:
        (folder / "spec").mkdir()
    return folder


def _roots_given(*folders):
    return {"roots": {"roots": [{"uri": f.as_uri()} for f in folders]}}


def _call_modern(rid, given=None, declare=True):
    meta = {wire.CAPABILITIES_KEY: {"roots": {}}} if declare else {}
    params = {"name": "t", "arguments": {"a": "x"}, "_meta": meta}
    if given is not None:
        params["inputResponses"] = given
    return _request(rid, "tools/call", params)


def test_a_client_that_can_name_its_roots_is_asked_inside_the_call_when_it_has_not_yet():
    got = _serve([_call_modern(1)], [_tool(run=_where)])[0]["result"]
    assert got == {"resultType": "input_required", "inputRequests": {"roots": {"method": "roots/list"}}}


def test_the_folder_a_client_names_is_where_the_tool_runs_and_the_process_comes_back_after(tmp_path):
    here, before = _folder(tmp_path, "here"), os.getcwd()
    got = _serve([_call_modern(1, _roots_given(here))], [_tool(run=_where)])[0]["result"]
    assert Path(got["content"][0]["text"]).resolve() == here.resolve() and os.getcwd() == before


def test_the_process_comes_back_even_when_the_tool_breaks_in_the_folder_it_was_sent_to(tmp_path):
    here, before = _folder(tmp_path, "here"), os.getcwd()
    def broken(arguments):
        raise RuntimeError("x")
    _serve([_call_modern(1, _roots_given(here))], [_tool(run=broken)])
    assert os.getcwd() == before


def test_among_several_roots_the_answer_says_which_was_served_and_why(tmp_path):
    a, b = _folder(tmp_path, "a"), _folder(tmp_path, "b", holding=True)
    text = _serve([_call_modern(1, _roots_given(a, b))], [_tool(run=_where)], marker="spec")[0]["result"]["content"][0]["text"]
    assert text.startswith(f"Serving {b}: the first holding spec of the 2 folders the client has open.\n")


def test_a_client_that_does_not_declare_roots_is_served_the_folder_the_process_is_in(tmp_path):
    got = _serve([_call_modern(1, declare=False)], [_tool(run=_where)])[0]["result"]
    assert got["content"][0]["text"] == os.getcwd()


def _handshake(declare=True):
    return {"jsonrpc": "2.0", "id": 0, "method": "initialize",
            "params": {"capabilities": {"roots": {}} if declare else {}}}


def _reply(rid, *folders):
    return {"jsonrpc": "2.0", "id": rid, "result": {"roots": [{"uri": f.as_uri()} for f in folders]}}


def test_after_a_handshake_a_client_that_declared_roots_is_sent_a_request_for_them_when_a_call_needs_them(tmp_path):
    here = _folder(tmp_path, "here")
    call = _request(1, "tools/call", {"name": "t", "arguments": {"a": "x"}}, version=None)
    replies = _serve([_handshake(), call, _reply("roots-1", here)], [_tool(run=_where)])
    assert {"jsonrpc": "2.0", "id": "roots-1", "method": "roots/list"} in replies
    served = _by_id(replies)[1]["result"]["content"][0]["text"]
    assert Path(served).resolve() == here.resolve()


def test_roots_a_client_says_have_changed_are_asked_for_again_on_the_next_call(tmp_path):
    a, b = _folder(tmp_path, "a"), _folder(tmp_path, "b")
    call = lambda n: _request(n, "tools/call", {"name": "t", "arguments": {"a": "x"}}, version=None)
    replies = _serve([_handshake(), call(1), _reply("roots-1", a), call(2),
                      {"jsonrpc": "2.0", "method": "notifications/roots/list_changed"}, call(3), _reply("roots-2", b)],
                     [_tool(run=_where)])
    got = _by_id(replies)
    asked = [m["id"] for m in replies if m.get("method") == "roots/list"]
    assert asked == ["roots-1", "roots-2"], "asked once, held for the second call, asked again after the change"
    assert Path(got[3]["result"]["content"][0]["text"]).resolve() == b.resolve()


def test_a_client_that_closes_while_a_call_waits_for_its_roots_does_not_leave_the_server_waiting():
    call = _request(1, "tools/call", {"name": "t", "arguments": {"a": "x"}}, version=None)
    started = time.time()
    replies = _serve([_handshake(), call], [_tool(run=_where)])
    assert time.time() - started < 10 and _by_id(replies)[1]["result"]["content"][0]["text"] == os.getcwd()


# ---- the module is one text in two products ----------------------------------------------------


def _tree() -> ast.Module:
    return ast.parse((SRC / "mcpwire.py").read_text(encoding="utf-8"))


def test_the_wire_names_no_product_so_that_one_text_serves_both():
    text = (SRC / "mcpwire.py").read_text(encoding="utf-8").lower()
    assert "goldspec" not in text and "plumb" not in text


def test_the_wire_imports_nothing_from_either_product():
    for node in ast.walk(_tree()):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
        assert not any(n.split(".")[0] in {"goldspec", "plumb"} or getattr(node, "level", 0) for n in names), names


def test_the_two_products_carry_the_same_text_when_both_are_checked_out():
    other = SRC.parents[2] / "goldspec" / "src" / "goldspec" / "mcpwire.py"
    if not other.is_file():
        pytest.skip("goldspec's copy is not here: nothing to compare")
    assert other.read_bytes() == (SRC / "mcpwire.py").read_bytes(), (
        "plumb's mcpwire.py and goldspec's differ; goldspec's is the one to change, and plumb takes a copy")
