"""The core's side of the mutation wire: what it sends, what it makes of the answers, and the engine run over a real process.

The pieces are tried apart — how a site and a mutation are written, how an answer is read — and then together: a
:class:`~plumb.core.mutate.Session` is run over a worker in another process, and its verdicts are the ones the spec asks
of the engine, whatever language the worker is written in (``dev07-2-3``). The worker here is the suite's reference one; a
scenario file makes it misbehave in the ways a real worker might.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from plumb import mutationwire as wire
from plumb.core import mutate
from plumb.core.mutate import (Factory, Kind, NegateCondition, NegateValue, NeverMatch, NextValue, NoValue, ReplaceRelation,
                               Relation, Results, Returned, Session, SomeValue, Site, Story)
from plumb.core.manifest import Survivor
from wire_conformance import snapshot
from wire_workers import WORKERS

FAKE = WORKERS[0]


# ---- how a site and a mutation are written ------------------------------------------------------------------------------


def test_every_instruction_the_engine_can_ask_for_has_a_name_of_its_own():
    asked = [ReplaceRelation(Relation.LE), NegateCondition(), NeverMatch(), NegateValue(), NextValue(), NoValue(), SomeValue()]
    names = [wire.instruction_to_wire(instruction)["type"] for instruction in asked]
    assert names == ["replace_relation", "negate_condition", "never_match", "negate_value", "next_value", "no_value", "some_value"]
    assert wire.instruction_to_wire(ReplaceRelation(Relation.NOT_IN)) == {"type": "replace_relation", "to": "not in"}


def test_every_site_the_engine_can_report_survives_the_wire():
    sites = [Site(Kind.COMPARISON, "m:f", "a/b.py", 3, 0, relation=relation) for relation in Relation]
    sites += [Site(Kind.RETURN, "m:f", "a/b.py", 4, 1, returned=returned) for returned in Returned]
    sites += [Site(Kind.BRANCH, "m:f", "a/b.py", 5, 2), Site(Kind.BRANCH, "m:f", "a/b.py", 6, 3, binds=True)]
    for site in sites:
        assert wire.site_from_wire(json.loads(json.dumps(wire.site_to_wire(site)))) == site


def test_a_site_is_written_with_only_what_it_has():
    assert wire.site_to_wire(Site(Kind.BRANCH, "m:f", "f.py", 2, 0)) == {
        "kind": "branch", "member": "m:f", "file": "f.py", "line": 2, "position": 0}
    assert wire.site_to_wire(Site(Kind.BRANCH, "m:f", "f.py", 2, 0, binds=True))["binds"] is True


def test_the_sites_the_conformance_suite_expects_are_the_ones_the_core_reads_and_writes(tmp_path):
    fixture = FAKE.fixture(tmp_path / "w")
    for written in fixture.sites:
        assert wire.site_to_wire(wire.site_from_wire(written)) == written


def test_a_mutation_is_written_as_the_conformance_suite_expects_it(tmp_path):
    fixture = FAKE.fixture(tmp_path / "w")
    site = wire.site_from_wire(fixture.sites[0])
    flip = Factory().mutations([site])[0]
    assert wire.mutation_to_wire(flip) == fixture.mutation


@pytest.mark.parametrize("instruction", [ReplaceRelation(relation) for relation in Relation]
                         + [NegateCondition(), NeverMatch(), NegateValue(), NextValue(), NoValue(), SomeValue()])
def test_every_instruction_the_engine_can_ask_for_is_read_back_as_it_was_written(instruction):
    assert wire.instruction_from_wire(json.loads(json.dumps(wire.instruction_to_wire(instruction)))) == instruction


def test_a_mutation_is_read_back_as_it_was_written():
    mutation = mutate.Mutation("flip-comparison", Site(Kind.COMPARISON, "m:f", "a/b.py", 3, 7, relation=Relation.LT),
                               ReplaceRelation(Relation.GE))
    assert wire.mutation_from_wire(json.loads(json.dumps(wire.mutation_to_wire(mutation)))) == mutation


@pytest.mark.parametrize("written", [
    5, {}, {"id": "x", "operator": "o", "site": {}, "instruction": {"type": "never_match"}},
    {"id": "x", "operator": "o", "instruction": {"type": "never_match"}, "site": {"kind": "branch", "member": "m", "file": "f",
                                                                                  "line": 1, "position": 0}, "operator": 3},
    {"operator": "o", "site": {"kind": "branch", "member": "m", "file": "f", "line": 1, "position": 0},
     "instruction": {"type": "teleport"}},
    {"operator": "o", "site": {"kind": "branch", "member": "m", "file": "f", "line": 1, "position": 0},
     "instruction": {"type": "replace_relation", "to": "~="}},
    {"operator": "o", "site": {"kind": "branch", "member": "m", "file": "f", "line": 1, "position": 0}, "instruction": "x"},
])
def test_a_mutation_that_is_not_one_the_core_can_make_is_refused(written):
    with pytest.raises(wire.WireError):
        wire.mutation_from_wire(written)


def test_a_site_a_worker_describes_that_the_core_has_no_word_for_is_left_out_and_not_guessed_at():
    base = {"member": "m:f", "file": "f.py", "line": 1, "position": 0}
    assert wire.site_from_wire({**base, "kind": "loop"}) is None
    assert wire.site_from_wire({"kind": "branch", **{k: v for k, v in base.items() if k != "file"}}) is None
    assert wire.site_from_wire({**base, "kind": "branch", "line": "one"}) is None
    assert wire.site_from_wire({**base, "kind": "branch", "line": True}) is None
    assert wire.site_from_wire("branch") is None
    kept = wire.site_from_wire({**base, "kind": "comparison", "relation": "~=", "future": 1, "_meta": {}})
    assert kept == Site(Kind.COMPARISON, "m:f", "f.py", 1, 0)           # no relation it knows: no rule will touch it
    assert wire.site_from_wire({**base, "kind": "return", "returned": "table"}) == Site(Kind.RETURN, "m:f", "f.py", 1, 0)


@pytest.mark.parametrize("answer, expected", [
    ({"noticed": ["a"], "unfinished": ["b"], "unstarted": ["c"], "reached": ["a"]},
     Results(frozenset("a"), frozenset("b"), frozenset("c"), frozenset("a"))),
    ({"noticed": [], "unfinished": [], "unstarted": []}, Results()),
    ({"noticed": [], "unfinished": [], "unstarted": [], "reached": None}, Results()),
    ({"noticed": [], "unfinished": [], "unstarted": [], "reached": []}, Results(reached=frozenset())),
    ({"noticed": ["a"], "unfinished": [], "unstarted": [], "x": 1, "_meta": {}}, Results(noticed=frozenset("a"))),
])
def test_an_answer_is_read_test_by_test_and_an_absent_reach_is_not_a_claim_that_none_was_reached(answer, expected):
    assert wire.results_from_wire(answer) == expected


@pytest.mark.parametrize("answer", [{}, {"noticed": "a", "unfinished": [], "unstarted": []},
                                    {"noticed": [1], "unfinished": [], "unstarted": []},
                                    {"noticed": [], "unfinished": [], "unstarted": [], "reached": "a"}])
def test_an_answer_that_is_not_one_is_a_fault_of_the_worker_and_not_a_result(answer):
    with pytest.raises(wire.WireError):
        wire.results_from_wire(answer)


# ---- speaking to a worker --------------------------------------------------------------------------------------------------


def _start(tmp_path, **scenario):
    fixture = FAKE.fixture(tmp_path / "worker")
    path = tmp_path / "worker" / "scenario.json"
    changed = json.loads(path.read_text())
    changed.update(scenario)
    path.write_text(json.dumps(changed))
    return fixture, wire.connect(FAKE.command(tmp_path / "worker"), fixture.root)


@pytest.fixture
def started(tmp_path):
    fixture, remote = _start(tmp_path)
    yield fixture, remote
    remote.close()


def test_a_worker_is_asked_for_its_sites_and_what_it_can_do(started):
    fixture, remote = started
    assert remote.worker == {"name": "fake", "language": "none"}
    sites = remote.sites(fixture.scope)
    assert [wire.site_to_wire(site) for site in sites] == list(fixture.sites)
    assert remote.can(sites[0], ReplaceRelation(Relation.LE))
    assert remote.sites([]) == ()


def test_what_a_worker_did_not_declare_is_not_asked_of_it(tmp_path):
    fixture, remote = _start(tmp_path)
    with remote:
        remote.declared = frozenset({"replace_relation"})
        site = remote.sites(fixture.scope)[0]
        assert remote.can(site, ReplaceRelation(Relation.LE)) and not remote.can(site, NegateCondition())
        assert [m.operator for m in Factory().mutations(remote.sites(fixture.scope), can=remote.can)] == ["flip-comparison"]


def test_a_worker_that_speaks_another_protocol_is_refused_by_name(tmp_path):
    with pytest.raises(wire.WireError, match="protocol 9"):
        _start(tmp_path, protocol=9)


def test_a_worker_that_cannot_be_started_is_said_to_be_so(tmp_path):
    with pytest.raises(wire.WorkerLost, match="no-such-worker-anywhere"):
        wire.connect(("no-such-worker-anywhere",), tmp_path)


def test_a_refusal_carries_the_workers_code_and_words(started):
    fixture, remote = started
    with pytest.raises(wire.WireError) as refused:
        remote.channel.request("sites", {"scope": 5})
    assert refused.value.code == -32602 and "scope" in str(refused.value)


def test_a_request_that_is_not_answered_in_time_is_cancelled_and_the_worker_goes_on(started):
    fixture, remote = started
    mutant = remote.realiser().realise(Factory().mutations(remote.sites(fixture.scope)[:1])[0])
    mutant.apply()
    with pytest.raises(wire.WireError, match="not answered"):
        remote.channel.request("mutant.trial", {"mutant": mutant.handle, "tests": [fixture.slow]}, wait=0.3)
    mutant.revert()
    assert remote.sites([]) == ()


class _Said:
    """A channel that answers nothing and remembers what it was asked."""

    def __init__(self, answer):
        self.asked, self._answer = [], answer

    def request(self, method, params=None, *, wait=None):
        self.asked.append((method, params, wait))
        return self._answer


@pytest.mark.parametrize("answer", [{"built": True}, {"built": True, "mutant": ""}, {"built": True, "mutant": 4}])
def test_a_mutant_that_was_built_and_not_named_is_a_fault_of_the_worker(answer):
    with pytest.raises(wire.WireError, match="not named"):
        wire.RemoteRealiser(_Said(answer)).realise(
            mutate.Mutation("negate-branch", Site(Kind.BRANCH, "m:f", "f.py", 1, 0), NegateCondition()))


def test_an_answer_that_is_not_a_result_is_a_fault_of_the_worker():
    script = ("import sys,json\nfor line in sys.stdin:\n    m=json.loads(line)\n"
              "    print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':5}),flush=True)\n")
    channel = wire.Channel([sys.executable, "-c", script])
    try:
        with pytest.raises(wire.WireError, match="not a result"):
            channel.request("sites", {"scope": []})
    finally:
        channel.close()


def test_a_trial_sends_the_run_s_bound_and_each_story_s_tests_and_waits_a_little_longer_than_the_bound():
    channel = _Said({"noticed": ["a"], "unfinished": [], "unstarted": []})
    mutant = wire.RemoteMutant(channel, None, "m1")
    results = wire.RemoteTrial(channel, bound_ms=4000).run(mutant, ("a", "b"), (("a",), ("b",)))
    assert results.noticed == frozenset("a")
    assert channel.asked == [("mutant.trial", {"mutant": "m1", "tests": ["a", "b"], "bound_ms": 4000,
                                               "groups": [["a"], ["b"]]}, 4000 / 1000 + wire.GRACE_SECONDS)]


def test_a_trial_with_no_groups_sends_none():
    channel = _Said({"noticed": [], "unfinished": [], "unstarted": []})
    wire.RemoteTrial(channel).run(wire.RemoteMutant(channel, None, "m1"), ("a",))
    assert "groups" not in channel.asked[0][1] and channel.asked[0][1]["bound_ms"] == wire.DEFAULT_BOUND_MS


def test_everything_a_client_must_ignore_is_ignored(tmp_path):
    fixture, remote = _start(tmp_path, grease=True,
                             sites=[*FAKE.fixture(tmp_path / "other").sites,
                                    {"kind": "loop", "member": "calc:over", "file": "calc.py", "line": 9, "position": 4},
                                    {"kind": "comparison", "member": "calc:over", "file": "calc.py", "line": 8, "position": 3,
                                     "relation": "~=", "future": True}])
    with remote:
        assert "future_thing" in remote.declared
        sites = remote.sites(fixture.scope)
        assert [wire.site_to_wire(site) for site in sites[:3]] == list(fixture.sites)
        assert len(sites) == 4 and sites[3].relation is None              # the loop is left out, the odd relation is not guessed
        mutation = Factory().mutations(sites[:1])[0]
        mutant = remote.realiser().realise(mutation)
        mutant.apply()
        results = remote.trial(bound_ms=5000).run(mutant, (*fixture.notices, *fixture.passes))
        mutant.revert()
    assert results.noticed == frozenset(fixture.notices)


def test_a_worker_that_dies_is_a_lost_worker_and_the_original_is_left_for_the_rescue_file(tmp_path):
    fixture, remote = _start(tmp_path, die_on="mutant.trial")
    before = snapshot(fixture)
    mutant = remote.realiser().realise(Factory().mutations(remote.sites(fixture.scope)[:1])[0])
    mutant.apply()
    with pytest.raises(wire.WorkerLost):
        remote.trial(bound_ms=5000).run(mutant, list(fixture.notices))
    mutant.revert()                                  # nothing to say it to, and nothing to raise over the loss
    assert snapshot(fixture) != before and (fixture.root / ".fake-worker-rescue").exists()
    remote.close()
    remote.close()                                    # and closing a lost worker, twice, is quiet


def test_closing_a_worker_puts_back_what_it_had_applied(tmp_path):
    fixture, remote = _start(tmp_path)
    before = snapshot(fixture)
    remote.realiser().realise(Factory().mutations(remote.sites(fixture.scope)[:1])[0]).apply()
    assert snapshot(fixture) != before
    remote.close()
    assert snapshot(fixture) == before


# ---- the engine's two parts, over the wire -----------------------------------------------------------------------------------


def test_a_mutant_the_project_cannot_build_is_never_applied_and_no_test_is_run_against_it(tmp_path):
    fixture, remote = _start(tmp_path, log=str(tmp_path / "calls.log"))
    with remote:
        mutation = Factory().mutations([site for site in remote.sites(fixture.scope) if site.kind is Kind.BRANCH])[0]
        mutant = remote.realiser().realise(mutation)
        assert mutant.built is False
        mutant.apply()
        assert remote.trial(bound_ms=5000).run(mutant, list(fixture.notices)) == Results(built=False)
        mutant.revert()
    assert (tmp_path / "calls.log").read_text().split() == ["initialize", "sites", "mutant.prepare", "shutdown"]


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_test_that_does_not_finish_inside_the_bound_counts_as_killed_over_the_wire(tmp_path):
    fixture, remote = _start(tmp_path)
    with remote:
        mutation = Factory().mutations(remote.sites(fixture.scope)[:1])[0]
        stories = [Story("s", (fixture.slow, fixture.passes[0]), frozenset({"calc:over"}))]
        session = Session(remote.sites(fixture.scope)[:1], remote.realiser(), remote.trial(bound_ms=300), can=remote.can)
        done = session.run(stories)["s"]
    assert done.mutation.killed == 1 and done.mutation.total == 1
    assert (mutation.id, ) == ("flip-comparison:calc.py:2:0",)


@pytest.mark.proves("dev07-2-3", depth="component")
def test_a_run_its_user_interrupts_stops_the_worker_and_puts_the_original_back(tmp_path):
    fixture, remote = _start(tmp_path)
    before = snapshot(fixture)
    mutation = Factory().mutations(remote.sites(fixture.scope)[:1])[0]
    session = Session(remote.sites(fixture.scope)[:1], remote.realiser(), remote.trial(bound_ms=60_000), can=remote.can)
    timer = threading.Timer(0.5, os.kill, (os.getpid(), signal.SIGINT))   # a real one: it breaks a wait, as Ctrl-C does
    timer.start()
    try:
        with pytest.raises(KeyboardInterrupt):
            session.run([Story("s", (fixture.slow,), frozenset({"calc:over"}))])
    finally:
        timer.cancel()
    assert snapshot(fixture) == before                       # the session's own revert put it back
    assert remote.channel.request("sites", {"scope": []}) == {"sites": []}      # and the worker is still there to be asked
    remote.close()


def _calls(path: Path) -> list:
    return path.read_text().split()


def _stories(fixture):
    return [Story("a", (fixture.notices[0], fixture.passes[0]), frozenset({"calc:over"})),
            Story("b", (fixture.notices[1],), frozenset({"calc:over"})),
            Story("c", (fixture.passes[1],), frozenset({"rules:allowed"}))]


@pytest.mark.proves("dev07-2-3", depth="component")
@pytest.mark.proves("dev07-2-2", depth="component")
def test_the_engine_run_over_a_worker_gives_each_story_its_own_verdict_and_runs_a_shared_mutant_once(tmp_path):
    fixture, remote = _start(tmp_path, log=str(tmp_path / "calls.log"))
    before = snapshot(fixture)
    with remote:
        sites = remote.sites(fixture.scope)
        session = Session(sites, remote.realiser(), remote.trial(bound_ms=5000), can=remote.can)
        stories = _stories(fixture)
        finished = []
        done = session.run(stories, finished=lambda name, result: finished.append(name))
        priced = session.distinct(stories)
    flip, swap = "flip-comparison", "swap-return"
    # a and b share both mutants of calc:over: the first is noticed by each story's own test, the second by neither.
    assert done["a"].mutation.total == 2 and done["a"].mutation.killed == 1
    assert done["b"].mutation.total == 2 and done["b"].mutation.killed == 1
    assert [s.operator for s in done["a"].mutation.survivors] == [swap] == [s.operator for s in done["b"].mutation.survivors]
    assert done["a"].mutation.survivors[0] == Survivor(swap, "calc:over", "calc.py", 3, False)
    # c's only mutant is one the project cannot build: left out of the count, and the score is not a zero over zero.
    assert done["c"] == mutate.Done(None, 1)
    assert priced == 3 and sorted(finished) == ["a", "b", "c"]
    assert _calls(tmp_path / "calls.log").count("mutant.trial") == 2        # the two shared mutants, once each, for two stories
    assert snapshot(fixture) == before
    assert flip in {m.operator for m in Factory().mutations(sites)}
