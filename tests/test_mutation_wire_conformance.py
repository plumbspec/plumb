"""The mutation wire, held to every registered worker: framing, the handshake, sites, the life of a mutant, a trial, a cancel,
and what happens when the client goes. The wire itself is described in ``wire_conformance``; these tests are what it means."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from wire_conformance import (CANCELLED, INSTRUCTIONS, INVALID_PARAMS, INVALID_REQUEST, NO_SUCH_METHOD, NOT_INITIALIZED, PARSE_ERROR,
                              PROTOCOL, Wire, initialize, mutated, snapshot)
from wire_workers import WORKERS


@pytest.fixture(params=WORKERS, ids=lambda worker: worker.name)
def worker(request):
    return request.param


@pytest.fixture
def fixture(worker, tmp_path):
    return worker.fixture(tmp_path / "worker")


@pytest.fixture
def fresh(worker, fixture, tmp_path):
    """A worker that has been started and not yet spoken to, from a folder that is not the project's."""
    wire = Wire(worker.command(tmp_path / "worker"), tmp_path / "elsewhere", tmp_path / "stderr.log")
    yield wire
    wire.close()


@pytest.fixture
def wire(fresh, fixture):
    initialize(fresh, fixture)
    return fresh


def _applied(wire, fixture, mutation=None) -> str:
    handle = wire.call("mutant.prepare", {"mutation": mutation or fixture.mutation})["mutant"]
    wire.call("mutant.apply", {"mutant": handle})
    return handle


def _sites(wire, fixture) -> list:
    return wire.call("sites", {"scope": list(fixture.scope)})["sites"]


# ---- framing --------------------------------------------------------------------------------------------------------------


def test_a_request_is_answered_once_under_its_own_id(wire, fixture):
    for id in (7, "seven", 0):
        wire.ask("sites", {"scope": []}, id=id)
        answer = wire.read()
        assert answer["id"] == id and type(answer["id"]) is type(id) and answer["result"] == {"sites": []}
    assert wire.silent()


def test_blank_lines_are_ignored(wire):
    wire.send_raw("")
    wire.send_raw("   ")
    assert wire.call("sites", {"scope": []}) == {"sites": []}


def test_a_line_that_is_not_json_is_a_parse_error_and_the_worker_goes_on(wire):
    wire.send_raw("{this is not json")
    error = wire.read()
    assert error["id"] is None and error["error"]["code"] == PARSE_ERROR
    assert wire.call("sites", {"scope": []}) == {"sites": []}


@pytest.mark.parametrize("line", ['[{"jsonrpc":"2.0","id":1,"method":"sites"}]', "42", '"sites"', "null"])
def test_a_line_that_is_not_one_request_is_an_invalid_request(wire, line):
    wire.send_raw(line)
    error = wire.read()
    assert error["id"] is None and error["error"]["code"] == INVALID_REQUEST
    assert wire.call("sites", {"scope": []}) == {"sites": []}


@pytest.mark.parametrize("message", [{"jsonrpc": "2.0", "id": 5}, {"jsonrpc": "2.0", "id": 5, "method": 9}])
def test_an_invalid_request_is_answered_under_the_id_it_gave(wire, message):
    wire.send(message)
    error = wire.read()
    assert error["id"] == 5 and error["error"]["code"] == INVALID_REQUEST


def test_an_unknown_method_is_refused_and_the_worker_goes_on(wire):
    wire.refused("mutant.teleport", {}, code=NO_SUCH_METHOD)
    assert wire.call("sites", {"scope": []}) == {"sites": []}


def test_a_notification_is_never_answered(wire):
    wire.notify("something.nobody.defined", {"x": 1})
    wire.notify("sites", {"scope": []})
    assert wire.silent()
    assert wire.call("sites", {"scope": []}) == {"sites": []}


def test_params_that_are_not_an_object_are_refused(wire):
    wire.send({"jsonrpc": "2.0", "id": 1, "method": "sites", "params": [1]})
    assert wire.read()["error"]["code"] == INVALID_PARAMS


def test_a_long_line_is_read_whole(wire):
    scope = [f"member{n}:with:a:long:name" for n in range(40_000)]
    assert len(json.dumps(scope)) > 1_000_000
    assert wire.call("sites", {"scope": scope}) == {"sites": []}


# ---- the handshake --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["sites", "mutant.prepare", "mutant.apply", "mutant.revert", "mutant.trial",
                                    "mutant.teleport"])
def test_nothing_is_served_before_initialize(fresh, method):
    fresh.refused(method, {}, code=NOT_INITIALIZED)


def test_initialize_says_who_answers_and_what_it_can_do(fresh, fixture):
    result = initialize(fresh, fixture)
    assert result["protocol"] == PROTOCOL
    assert isinstance(result["worker"]["name"], str) and result["worker"]["name"]
    assert isinstance(result["worker"]["language"], str) and result["worker"]["language"]
    instructions = result["capabilities"]["instructions"]
    assert instructions and all(isinstance(name, str) and name for name in instructions)
    assert len(set(instructions)) == len(instructions)
    assert result["capabilities"]["concurrency"] == 1


def test_a_protocol_the_worker_does_not_speak_is_answered_with_its_own(fresh, fixture):
    result = fresh.call("initialize", {"protocol": PROTOCOL + 98, "root": str(fixture.root)})
    assert result["protocol"] == PROTOCOL


def test_initialize_ignores_what_it_does_not_know(fresh, fixture):
    result = initialize(fresh, fixture, flavour="grape", _meta={"anything": [1, 2]}, client={"name": "x", "mood": "ok"})
    assert result["protocol"] == PROTOCOL


def test_a_worker_is_initialized_once(wire, fixture):
    wire.refused("initialize", {"protocol": PROTOCOL, "root": str(fixture.root)}, code=INVALID_REQUEST)
    assert wire.call("sites", {"scope": []}) == {"sites": []}


@pytest.mark.parametrize("params", [{"protocol": PROTOCOL}, {"protocol": PROTOCOL, "root": 5},
                                    {"protocol": PROTOCOL, "root": "/there/is/no/such/folder"}])
def test_initialize_needs_a_folder_that_is_there(fresh, params):
    fresh.refused("initialize", params, code=INVALID_PARAMS)


def test_a_refused_initialize_leaves_the_worker_ready_for_another(fresh, fixture):
    fresh.refused("initialize", {"protocol": PROTOCOL, "root": "/there/is/no/such/folder"}, code=INVALID_PARAMS)
    assert initialize(fresh, fixture)["protocol"] == PROTOCOL


# ---- sites ----------------------------------------------------------------------------------------------------------------


def test_a_worker_reports_the_sites_of_the_project_in_the_order_it_found_them(wire, fixture):
    assert _sites(wire, fixture) == list(fixture.sites)


def test_the_sites_are_the_same_each_time(wire, fixture):
    assert _sites(wire, fixture) == _sites(wire, fixture)


def test_sites_are_asked_for_by_scope(wire, fixture):
    assert wire.call("sites", {"scope": []}) == {"sites": []}
    for member in fixture.scope:
        assert wire.call("sites", {"scope": [member]})["sites"] == [s for s in fixture.sites if s["member"] == member]
    assert wire.call("sites", {"scope": ["nothing:here"]}) == {"sites": []}


def test_a_site_names_a_file_inside_the_project(wire, fixture):
    for site in _sites(wire, fixture):
        name = site["file"]
        assert not name.startswith("/") and "\\" not in name and ".." not in name.split("/"), name
        assert (fixture.root / name).is_file()
        assert all(isinstance(site[key], int) and not isinstance(site[key], bool) for key in ("line", "position"))


@pytest.mark.parametrize("params", [{}, {"scope": "calc:over"}, {"scope": [1]}, {"scope": None}])
def test_sites_need_a_scope_of_names(wire, params):
    wire.refused("sites", params, code=INVALID_PARAMS)


def test_asking_for_sites_leaves_the_project_as_found(wire, fixture):
    before = snapshot(fixture)
    _sites(wire, fixture)
    assert snapshot(fixture) == before


# ---- the life of a mutant -------------------------------------------------------------------------------------------------


def test_preparing_a_mutant_names_it_and_touches_nothing(wire, fixture):
    before = snapshot(fixture)
    result = wire.call("mutant.prepare", {"mutation": fixture.mutation})
    assert result["built"] is True and isinstance(result["mutant"], str) and result["mutant"]
    assert snapshot(fixture) == before


def test_two_mutants_prepared_are_two_handles(wire, fixture):
    one = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    two = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    assert one != two


def test_a_mutant_that_will_not_build_is_a_result_and_not_an_error(wire, fixture):
    before = snapshot(fixture)
    result = wire.call("mutant.prepare", {"mutation": fixture.unbuildable})
    assert result["built"] is False and "mutant" not in result
    assert snapshot(fixture) == before


def test_an_instruction_the_worker_never_declared_is_refused_and_is_not_a_build_failure(wire, fixture):
    wire.refused("mutant.prepare", {"mutation": mutated(fixture.mutation, instruction={"type": "teleport"})},
                 code=INVALID_PARAMS)
    wire.refused("mutant.prepare", {"mutation": mutated(fixture.mutation, instruction={})}, code=INVALID_PARAMS)


def test_an_instruction_the_wire_has_and_the_worker_did_not_declare_is_refused_whichever_it_is(fresh, fixture):
    declared = set(initialize(fresh, fixture)["capabilities"]["instructions"])
    assert declared <= set(INSTRUCTIONS) | {"future_thing"}
    for name in sorted(set(INSTRUCTIONS) - declared):
        fresh.refused("mutant.prepare", {"mutation": mutated(fixture.mutation, instruction={"type": name, "to": "=="})},
                      code=INVALID_PARAMS)


def test_a_mutation_names_the_operator_that_made_it(wire, fixture):
    before = snapshot(fixture)
    wire.refused("mutant.prepare", {"mutation": {**fixture.mutation, "operator": ""}}, code=INVALID_PARAMS)
    wire.refused("mutant.prepare", {"mutation": {**fixture.mutation, "operator": 7}}, code=INVALID_PARAMS)
    assert snapshot(fixture) == before


def test_a_mutation_made_from_a_reading_that_has_gone_stale_is_refused_and_not_built_near_the_site(wire, fixture):
    before = snapshot(fixture)
    wire.refused("mutant.prepare", {"mutation": mutated(fixture.mutation, position=fixture.mutation["site"]["position"] + 50)},
                 code=INVALID_PARAMS)
    wire.refused("mutant.prepare", {"mutation": mutated(fixture.mutation, line=fixture.mutation["site"]["line"] + 50)},
                 code=INVALID_PARAMS)
    assert snapshot(fixture) == before
    assert wire.call("mutant.prepare", {"mutation": fixture.mutation})["built"] is True


@pytest.mark.parametrize("file", ["../outside.txt", "/etc/hostname", "a/../../outside.txt", "..\\outside.txt", "nowhere.py"])
def test_a_file_outside_the_project_is_refused_and_left_alone(wire, fixture, file):
    outside = fixture.root.parent / "outside.txt"
    outside.write_text("untouched")
    if "\\" in file:
        (fixture.root / file).write_text("a file, on a system where that is a name")
    wire.refused("mutant.prepare", {"mutation": mutated(fixture.mutation, file=file)}, code=INVALID_PARAMS)
    assert outside.read_text() == "untouched"


def test_a_file_that_leads_out_of_the_project_by_a_link_is_refused_and_left_alone(wire, fixture):
    """The file linked to is a copy of one the mutation is made for, so a worker that followed the link would find its site."""
    outside = fixture.root.parent / "outside-copy"
    outside.write_bytes((fixture.root / fixture.mutation["site"]["file"]).read_bytes())
    (fixture.root / "link.src").symlink_to(outside)
    before = outside.read_bytes()
    wire.refused("mutant.prepare", {"mutation": mutated(fixture.mutation, file="link.src")}, code=INVALID_PARAMS)
    assert outside.read_bytes() == before


@pytest.mark.parametrize("params", [{}, {"mutation": 5}, {"mutation": {}}, {"mutation": {"id": "x", "site": {}}}])
def test_a_mutation_that_is_not_one_is_refused(wire, params):
    wire.refused("mutant.prepare", params, code=INVALID_PARAMS)


def test_applying_a_mutant_changes_what_the_tests_see_and_reverting_puts_it_back(wire, fixture):
    before = snapshot(fixture)
    handle = _applied(wire, fixture)
    tests = [*fixture.notices, *fixture.passes]
    assert set(wire.call("mutant.trial", {"mutant": handle, "tests": tests})["noticed"]) == set(fixture.notices)
    wire.call("mutant.revert", {"mutant": handle})
    assert snapshot(fixture) == before


def test_a_reverted_mutant_is_gone_whether_or_not_it_was_applied(wire, fixture):
    applied = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    prepared = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    wire.call("mutant.apply", {"mutant": applied})
    for handle in (applied, prepared):
        wire.call("mutant.revert", {"mutant": handle})
        wire.refused("mutant.apply", {"mutant": handle}, code=INVALID_PARAMS)
        wire.refused("mutant.trial", {"mutant": handle, "tests": []}, code=INVALID_PARAMS)


def test_revert_is_always_safe(wire, fixture):
    before = snapshot(fixture)
    prepared = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    for handle in (prepared, prepared, "never-issued"):
        assert wire.call("mutant.revert", {"mutant": handle}) == {}
    assert snapshot(fixture) == before


def test_a_mutant_that_is_not_known_is_refused(wire):
    wire.refused("mutant.apply", {"mutant": "never-issued"}, code=INVALID_PARAMS)
    wire.refused("mutant.trial", {"mutant": "never-issued", "tests": []}, code=INVALID_PARAMS)
    wire.refused("mutant.apply", {}, code=INVALID_PARAMS)


def test_one_mutant_is_applied_at_a_time(wire, fixture):
    before = snapshot(fixture)
    first = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    second = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    wire.call("mutant.apply", {"mutant": first})
    wire.refused("mutant.apply", {"mutant": second}, code=INVALID_REQUEST)
    wire.refused("mutant.apply", {"mutant": first}, code=INVALID_REQUEST)
    wire.call("mutant.revert", {"mutant": first})
    assert snapshot(fixture) == before
    wire.call("mutant.apply", {"mutant": second})      # and once the first is gone, the second may be
    wire.call("mutant.revert", {"mutant": second})
    assert snapshot(fixture) == before


# ---- a trial --------------------------------------------------------------------------------------------------------------


def test_a_trial_needs_a_mutant_that_is_applied(wire, fixture):
    handle = wire.call("mutant.prepare", {"mutation": fixture.mutation})["mutant"]
    wire.refused("mutant.trial", {"mutant": handle, "tests": list(fixture.notices)}, code=INVALID_REQUEST)


def test_a_trial_reports_each_test_by_name(wire, fixture):
    handle = _applied(wire, fixture)
    tests = [fixture.passes[0], *fixture.notices, fixture.passes[1]]
    result = wire.call("mutant.trial", {"mutant": handle, "tests": tests})
    assert set(result["noticed"]) == set(fixture.notices)
    assert result["unfinished"] == [] and result["unstarted"] == []
    assert result.get("reached") is None or set(result["reached"]) <= set(tests)


def test_what_a_trial_reports_is_drawn_from_what_it_was_asked_and_never_twice(wire, fixture):
    handle = _applied(wire, fixture)
    asked = [fixture.notices[0], fixture.passes[0]]
    result = wire.call("mutant.trial", {"mutant": handle, "tests": asked})
    lists = [result["noticed"], result["unfinished"], result["unstarted"]]
    reported = [test for each in lists for test in each]
    assert set(reported) <= set(asked) and len(reported) == len(set(reported))
    assert result["noticed"] == [fixture.notices[0]]


def test_a_test_asked_for_twice_is_reported_once(wire, fixture):
    handle = _applied(wire, fixture)
    tests = [fixture.notices[0], fixture.passes[0], fixture.notices[0]]
    result = wire.call("mutant.trial", {"mutant": handle, "tests": tests})
    assert result["noticed"] == [fixture.notices[0]] and result["unfinished"] == [] and result["unstarted"] == []


def test_a_trial_over_no_tests_reports_none(wire, fixture):
    handle = _applied(wire, fixture)
    result = wire.call("mutant.trial", {"mutant": handle, "tests": []})
    assert (result["noticed"], result["unfinished"], result["unstarted"]) == ([], [], [])


def test_a_trial_may_be_run_again_on_the_mutant_still_applied(wire, fixture):
    handle = _applied(wire, fixture)
    first = wire.call("mutant.trial", {"mutant": handle, "tests": list(fixture.notices)})
    again = wire.call("mutant.trial", {"mutant": handle, "tests": [fixture.notices[0]]})
    assert set(first["noticed"]) == set(fixture.notices) and again["noticed"] == [fixture.notices[0]]


def test_groups_are_advice_a_worker_may_take_or_leave(wire, fixture):
    handle = _applied(wire, fixture)
    tests = [*fixture.notices, *fixture.passes]
    result = wire.call("mutant.trial", {"mutant": handle, "tests": tests, "groups": [list(fixture.notices)]})
    assert set(result["noticed"]) <= set(fixture.notices) and result["noticed"]
    assert set(result["noticed"]) | set(result["unstarted"]) >= set(fixture.notices)
    assert not set(result["unfinished"])


@pytest.mark.parametrize("params", [{}, {"tests": []}, {"mutant": 3, "tests": []}])
def test_a_trial_names_a_mutant_and_its_tests(wire, fixture, params):
    wire.refused("mutant.trial", params, code=INVALID_PARAMS)
    handle = _applied(wire, fixture)
    wire.refused("mutant.trial", {"mutant": handle}, code=INVALID_PARAMS)
    wire.refused("mutant.trial", {"mutant": handle, "tests": "all of them"}, code=INVALID_PARAMS)
    wire.refused("mutant.trial", {"mutant": handle, "tests": [1]}, code=INVALID_PARAMS)
    wire.refused("mutant.trial", {"mutant": handle, "tests": [], "groups": "all"}, code=INVALID_PARAMS)
    wire.refused("mutant.trial", {"mutant": handle, "tests": [], "groups": [[1]]}, code=INVALID_PARAMS)
    wire.refused("mutant.trial", {"mutant": handle, "tests": [], "groups": {}}, code=INVALID_PARAMS)
    wire.refused("mutant.trial", {"mutant": handle, "tests": [], "bound_ms": "soon"}, code=INVALID_PARAMS)
    wire.refused("mutant.trial", {"mutant": handle, "tests": [], "bound_ms": -1}, code=INVALID_PARAMS)


def test_a_test_that_outlasts_the_bound_is_unfinished_and_each_other_test_is_said_once_for_what_became_of_it(wire, fixture):
    """The slow test is the one still running; what became of the others depends on whether the runner runs tests one at a time.

    A runner that does leaves the tests after the slow one **unstarted**, and a runner that runs several at once may have
    begun them, and finished them: both are right, because what a trial promises is that each test is said once, in the
    place that says what happened to it. The test asked first is never held back by one asked after it.
    """
    handle = _applied(wire, fixture)
    tests = [fixture.notices[0], fixture.slow, fixture.notices[1]]
    result = wire.call("mutant.trial", {"mutant": handle, "tests": tests, "bound_ms": fixture.bound_ms})
    assert result["unfinished"] == [fixture.slow]
    assert fixture.notices[0] in result["noticed"]
    said = [*result["noticed"], *result["unstarted"]]
    assert sorted(said) == sorted(fixture.notices)


def test_unknown_keys_are_ignored_wherever_they_are_sent(fresh, fixture):
    before = snapshot(fixture)
    grease = {"_meta": {"x": 1}, "flavour": "grape"}
    initialize(fresh, fixture, **grease)
    assert fresh.call("sites", {"scope": list(fixture.scope), **grease})["sites"] == list(fixture.sites)
    mutation = {**fixture.mutation, **grease, "site": {**fixture.mutation["site"], **grease},
                "instruction": {**fixture.mutation["instruction"], **grease}}
    handle = fresh.call("mutant.prepare", {"mutation": mutation, **grease})["mutant"]
    fresh.call("mutant.apply", {"mutant": handle, **grease})
    result = fresh.call("mutant.trial", {"mutant": handle, "tests": [*fixture.notices, *fixture.passes], **grease})
    assert set(result["noticed"]) == set(fixture.notices)
    fresh.call("mutant.revert", {"mutant": handle, **grease})
    assert snapshot(fixture) == before


# ---- cancelling -----------------------------------------------------------------------------------------------------------


def test_a_cancelled_trial_is_answered_once_as_cancelled_and_the_worker_goes_on(wire, fixture):
    before = snapshot(fixture)
    handle = _applied(wire, fixture)
    id = wire.ask("mutant.trial", {"mutant": handle, "tests": [fixture.slow]}, id=41)
    wire.notify("cancel", {"id": id})
    answer = wire.answer(41)
    assert answer["error"]["code"] == CANCELLED
    assert wire.silent()
    wire.call("mutant.revert", {"mutant": handle})
    assert snapshot(fixture) == before


def test_a_trial_cancelled_while_it_runs_stops_when_asked(wire, fixture):
    handle = _applied(wire, fixture)
    id = wire.ask("mutant.trial", {"mutant": handle, "tests": [fixture.slow]})
    assert wire.silent(0.5)                 # it is running, and nothing is said
    wire.notify("cancel", {"id": id})
    assert wire.answer(id, timeout=5)["error"]["code"] == CANCELLED


def test_cancelling_what_is_over_or_was_never_asked_is_ignored(wire, fixture):
    handle = _applied(wire, fixture)
    id = wire.ask("mutant.trial", {"mutant": handle, "tests": list(fixture.notices)})
    assert "result" in wire.answer(id)
    wire.notify("cancel", {"id": id})
    wire.notify("cancel", {"id": 99999})
    wire.notify("cancel", {})
    wire.notify("cancel")
    assert wire.silent()
    assert wire.call("mutant.revert", {"mutant": handle}) == {}


# ---- the end --------------------------------------------------------------------------------------------------------------


def test_shutdown_puts_the_project_back_and_the_worker_ends(wire, fixture):
    before = snapshot(fixture)
    _applied(wire, fixture)
    assert wire.call("shutdown") == {}
    assert wire.finish() == 0
    assert snapshot(fixture) == before


def test_a_lease_that_runs_out_while_a_trial_runs_stops_it_and_puts_the_project_back(wire, fixture):
    before = snapshot(fixture)
    handle = _applied(wire, fixture)
    wire.ask("mutant.trial", {"mutant": handle, "tests": [fixture.slow]})
    assert wire.silent(0.5)                 # it is running, and a minute is what the test needs
    assert wire.finish() == 0               # and the worker is gone long before that: nobody is left to read the answer
    assert snapshot(fixture) == before


def test_a_closed_input_is_a_lease_that_has_run_out(wire, fixture):
    before = snapshot(fixture)
    _applied(wire, fixture)
    assert wire.finish() == 0
    assert snapshot(fixture) == before


def test_a_worker_that_was_never_asked_anything_ends_when_its_input_closes(fresh):
    assert fresh.finish() == 0
