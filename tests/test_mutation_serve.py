"""The worker's server alone, over a handler that is a stand-in: what it does with a handler that breaks, refuses, or is slow.

The conformance suite holds a worker to the wire from the outside, with a real process. These are the parts only a
stand-in can reach: a handler that raises, one that refuses with a code of its own, and an input that ends with a mutant down.
"""

from __future__ import annotations

import io
import json
import threading

from plumb import mutationserve as serve
from plumb.core.mutate import Kind, Results, Site


class Mutant:
    def __init__(self):
        self.applied = self.reverted = 0

    def apply(self):
        self.applied += 1

    def revert(self):
        self.reverted += 1


class Handler:
    name, language, instructions = "stand-in", "none", ("negate_condition",)

    def __init__(self, **breaks):
        self.breaks, self.mutant = breaks, Mutant()

    def open(self, root):
        pass

    def sites(self, scope):
        if "sites" in self.breaks:
            raise self.breaks["sites"]
        return [Site(Kind.BRANCH, "m:f", "f.py", 1, 0)]

    def prepare(self, mutation):
        return self.mutant

    def trial(self, mutant, tests, groups, bound_ms, stop):
        return Results(noticed=frozenset(tests))


def _talk(handler, tmp_path, *requests):
    (tmp_path / "f.py").write_text("x\n")
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocol": 1, "root": str(tmp_path)}}]
    lines += [{"jsonrpc": "2.0", "id": n, "method": method, "params": params} for n, (method, params) in enumerate(requests, 2)]
    sink = io.StringIO()
    serve.Server(handler, io.BytesIO("".join(json.dumps(line) + "\n" for line in lines).encode()), sink).serve()
    return {message["id"]: message for message in map(json.loads, sink.getvalue().splitlines())}


MUTATION = {"id": "negate-branch:f.py:1:0", "operator": "negate-branch", "instruction": {"type": "negate_condition"},
            "site": {"kind": "branch", "member": "m:f", "file": "f.py", "line": 1, "position": 0}}


def test_a_handler_that_breaks_fails_the_request_and_not_the_worker(tmp_path):
    answers = _talk(Handler(sites=RuntimeError("the parser fell over")), tmp_path,
                    ("sites", {"scope": ["m:f"]}), ("shutdown", {}))
    assert answers[2]["error"]["code"] == serve.INTERNAL_ERROR and "the parser fell over" in answers[2]["error"]["message"]
    assert answers[3]["result"] == {}


def test_a_handler_that_refuses_is_heard_with_its_own_code(tmp_path):
    answers = _talk(Handler(sites=serve.Refused("not that", serve.INVALID_REQUEST)), tmp_path, ("sites", {"scope": []}))
    assert answers[2]["error"] == {"code": serve.INVALID_REQUEST, "message": "not that"}


def test_what_a_handler_returns_is_written_in_the_order_the_tests_were_asked_and_never_twice(tmp_path):
    answers = _talk(Handler(), tmp_path, ("mutant.prepare", {"mutation": MUTATION}),
                    ("mutant.apply", {"mutant": "m1"}), ("mutant.trial", {"mutant": "m1", "tests": ["b", "a", "b"]}))
    assert answers[4]["result"] == {"noticed": ["b", "a"], "unfinished": [], "unstarted": []}


def test_a_mutant_down_when_the_input_ends_is_put_back_once(tmp_path):
    handler = Handler()
    _talk(handler, tmp_path, ("mutant.prepare", {"mutation": MUTATION}), ("mutant.apply", {"mutant": "m1"}))
    assert (handler.mutant.applied, handler.mutant.reverted) == (1, 1)


def test_a_mutant_that_failed_part_way_down_is_still_put_back(tmp_path):
    handler = Handler()
    handler.mutant.apply = lambda: (_ for _ in ()).throw(OSError("disk full"))
    answers = _talk(handler, tmp_path, ("mutant.prepare", {"mutation": MUTATION}), ("mutant.apply", {"mutant": "m1"}))
    assert answers[3]["error"]["code"] == serve.INTERNAL_ERROR and handler.mutant.reverted == 1


def test_a_mutation_for_an_instruction_the_handler_cannot_render_is_refused_before_it_is_asked(tmp_path):
    other = {**MUTATION, "instruction": {"type": "no_value"}}
    answers = _talk(Handler(), tmp_path, ("mutant.prepare", {"mutation": other}))
    assert answers[2]["error"]["code"] == serve.INVALID_PARAMS and "cannot render" in answers[2]["error"]["message"]
