"""Python's half of the mutation rules: the sites its code has, and how it renders what a rule asks (`dev07-2-3`).

`plumb.core.mutate` holds the rules and knows no language. This adapter reports the **sites** Python source has — a
comparison per operator, a branch, a return — in that module's vocabulary, and **realises** an instruction by rewriting
one node of a fresh parse. It decides nothing about what to mutate, so these tests are about two things only: that
what it reports is what the source holds, and that what it renders is what the instruction says.

The file-and-test-run half — a mutant written in place, put back byte for byte, tried by the citing tests — is tried
at the foot against a real file and a stand-in for the runner.
"""

from __future__ import annotations

import json
import threading
import time
import subprocess
from pathlib import Path

import pytest

from plumb.adapters.python import mutants as py
from plumb.adapters.python import mutation, outcomes
from plumb.core import mutate
from plumb.core.mutate import (Factory, Kind, NegateCondition, NegateValue, NextValue, NoValue, Relation,
                               ReplaceRelation, Returned, SomeValue)

pytestmark = pytest.mark.proves("dev07-2-3", depth="unit")


def sites_of(source: str, scope=("f",)):
    return py.sites(source, module="m", scope=scope, file="m.py")


def render(source: str, which: int = 0, scope=("f",)) -> str:
    """The module's text with the `which`th mutation the rules make of it applied."""
    made = Factory().mutations(sites_of(source, scope))
    return py.render(source, module="m", mutation=made[which])


def _flip(made):
    """The comparison's mutation: a node is reported before its children, so a `return a < b` reports the return first."""
    return next(m for m in made if m.operator == mutate.FLIP_COMPARISON)


def changed_lines(before: str, after: str) -> list:
    import ast
    a, b = ast.unparse(ast.parse(before)).splitlines(), ast.unparse(ast.parse(after)).splitlines()
    assert len(a) == len(b)
    return [(x.strip(), y.strip()) for x, y in zip(a, b) if x != y]


# ---- the comparisons ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("written, relation", [
    ("a == b", Relation.EQ), ("a != b", Relation.NE), ("a < b", Relation.LT), ("a <= b", Relation.LE),
    ("a > b", Relation.GT), ("a >= b", Relation.GE), ("a in b", Relation.IN), ("a not in b", Relation.NOT_IN),
    ("a is b", Relation.IS), ("a is not b", Relation.IS_NOT),
])
def test_every_comparison_operator_python_has_is_a_site_of_its_relation(written, relation):
    (one,) = sites_of(f"def f(a, b):\n    x = {written}\n")
    assert (one.kind, one.relation) == (Kind.COMPARISON, relation)


def test_a_chain_of_comparisons_is_a_site_for_each_operator_in_it():
    sites = sites_of("def f(a, b, c):\n    x = a < b <= c\n")
    assert [(s.relation, s.line, s.position) for s in sites] == [(Relation.LT, 2, 0), (Relation.LE, 2, 1)]


@pytest.mark.parametrize("written, flipped", [("a < b", "a >= b"), ("a == b", "a != b"), ("a in b", "a not in b"),
                                              ("a is b", "a is not b"), ("a >= b", "a < b")])
def test_a_comparison_is_rendered_as_the_negation_of_its_relation(written, flipped):
    assert changed_lines(f"def f(a, b):\n    x = {written}\n", render(f"def f(a, b):\n    x = {written}\n")) == \
           [(f"x = {written}", f"x = {flipped}")]


def test_the_second_operator_of_a_chain_is_the_one_changed_when_it_is_the_one_asked_for():
    source = "def f(a, b, c):\n    x = a < b <= c\n"
    assert changed_lines(source, render(source, which=1)) == [("x = a < b <= c", "x = a < b > c")]


# ---- the branches -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("head", ["if a:", "while a:"])
def test_an_if_and_a_while_are_each_a_branch_and_lose_their_condition(head):
    source = f"def f(a):\n    {head}\n        pass\n"
    (one,) = sites_of(source)
    assert (one.kind, one.binds) == (Kind.BRANCH, False)
    assert changed_lines(source, render(source)) == [(head, head.replace("a:", "not a:"))]


def test_a_walrus_in_a_guard_is_not_a_binding_that_negation_takes_out_of_scope():
    """Python binds a walrus in the enclosing function, so `not (m := ...)` keeps `m` where it was and the mutant builds."""
    source = "def f(g):\n    if (m := g()):\n        return m\n"
    branch = [s for s in sites_of(source) if s.kind is Kind.BRANCH]
    assert [s.binds for s in branch] == [False]
    compile(render(source, which=0), "m.py", "exec")


# ---- the returns --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("written, returned", [
    ("return", Returned.NOTHING), ("return None", Returned.NOTHING),
    ("return True", Returned.BOOLEAN), ("return False", Returned.BOOLEAN),
    ("return 5", Returned.NUMERIC), ("return 2.5", Returned.NUMERIC), ("return -1", Returned.NUMERIC),
    ("return x", Returned.OTHER), ("return 'a'", Returned.OTHER), ("return x + 1", Returned.OTHER),
    ("return [1]", Returned.OTHER), ("return -True", Returned.OTHER),
])
def test_a_return_is_classified_by_what_it_hands_back(written, returned):
    (one,) = sites_of(f"def f(x):\n    {written}\n")
    assert (one.kind, one.returned) == (Kind.RETURN, returned)


@pytest.mark.parametrize("written, rendered", [
    ("return", "return True"), ("return None", "return True"),
    ("return True", "return False"), ("return False", "return True"),
    ("return 5", "return 6"), ("return 2.5", "return 3.5"), ("return -1", "return 0"),
    ("return x", "return None"), ("return 'a'", "return None"), ("return x + 1", "return None"),
])
def test_a_return_is_rendered_as_a_different_value_never_the_same_one(written, rendered):
    """`return None` becoming `return None` is a test run spent to learn nothing (`dev07-2-4`)."""
    source = f"def f(x):\n    {written}\n"
    assert changed_lines(source, render(source)) == [(written, rendered)]


def test_a_number_that_is_not_a_literal_is_stepped_by_adding_one():
    tree = py.ast.parse("def f(x):\n    return x\n")
    node = tree.body[0].body[0]
    node.value = py._next(node.value)
    assert py.ast.unparse(node) == "return x + 1"


# ---- one site, from a fresh parse -------------------------------------------------------------------------------------------


def test_exactly_one_line_differs_for_each_mutant_of_a_function_with_several_sites():
    source = "def f(a, b):\n    if a < b:\n        return a\n    return 7\n"
    made = Factory().mutations(sites_of(source))
    assert len(made) == 4
    for one in made:
        assert len(changed_lines(source, py.render(source, module="m", mutation=one))) == 1


def test_a_mutant_is_made_from_the_source_as_it_is_and_not_from_the_one_before():
    source = "def f(a, b):\n    return a < b\n"
    one = Factory().mutations(sites_of(source))[0]
    first = py.render(source, module="m", mutation=one)
    assert first == py.render(source, module="m", mutation=one)


def test_a_site_the_source_no_longer_has_is_refused_and_not_applied_to_whatever_stands_there():
    """A mutant applied to the wrong node is a silent false result."""
    stale = _flip(Factory().mutations(sites_of("def f(a, b):\n    return a < b\n")))
    with pytest.raises(py.StaleSite):
        py.render("def f(a, b):\n    return a <= b\n", module="m", mutation=stale)


def test_what_is_reported_is_in_the_order_the_source_reads_and_names_its_function_the_way_the_runtime_does():
    source = ("class C:\n    def f(self, a):\n        return a < 1\n"
              "def g(a):\n    def inner(b):\n        return b > 2\n    return inner\n")
    sites = py.sites(source, module="m", scope=("C.f", "g.<locals>.inner"), file="m.py")
    assert [(s.member, s.line) for s in sites] == [("m:C.f", 3), ("m:C.f", 3), ("m:g.<locals>.inner", 6), ("m:g.<locals>.inner", 6)]


def test_a_function_inside_a_named_one_is_its_own_scope_and_is_not_reported_with_its_parent():
    source = "def f(a):\n    def inner(b):\n        return b < 1\n    return a > 0\n"
    assert {(s.member, s.line) for s in sites_of(source)} == {("m:f", 4)}
    assert {s.member for s in sites_of(source, scope=("f.<locals>.inner",))} == {"m:f.<locals>.inner"}


def test_only_the_named_functions_are_looked_at():
    source = "def f(a):\n    return a < 1\ndef g(a):\n    return a < 2\n"
    assert {s.member for s in sites_of(source)} == {"m:f"}


def test_the_mutants_python_lists_are_the_rules_applied_to_the_sites_it_reports():
    source = "def f(a, b):\n    if a < b:\n        return a\n    return 7\n"
    listed = [(m.operator, m.where, m.line) for m in py.mutants(source, module="m", scope=("f",))]
    made = [(m.operator, m.site.member, m.site.line) for m in Factory().mutations(sites_of(source))]
    assert listed == made and py.site_count(source, module="m", scope=("f",)) == len(made)


def test_the_operator_names_are_the_cores_and_not_a_second_list():
    assert py.OPERATORS == mutate.OPERATORS


# ---- writing a mutant, and putting the file back ---------------------------------------------------------------------------------


def _target(tmp_path, text: bytes = b"def f(a, b):\n    return a < b\n"):
    path = tmp_path / "m.py"
    path.write_bytes(text)
    target = mutation.Target(path=path, module="m", qualnames=("f",))
    one = _flip(Factory().mutations(py.sites(mutation.source_text(path), module="m", scope=("f",), file="m.py")))
    return path, target, one


def test_applying_a_mutant_writes_it_and_keeps_the_original_where_a_dead_run_can_find_it(tmp_path):
    path, target, one = _target(tmp_path)
    mutant = mutation.FileRealiser({"m.py": target}, tmp_path).realise(one)
    mutant.apply()
    assert "a >= b" in path.read_text()
    assert (tmp_path / mutation.RESCUE).read_bytes().endswith(b"def f(a, b):\n    return a < b\n")


@pytest.mark.parametrize("original", [b"def f(a, b):\n    return a < b\n", b"def f(a, b):\r\n    return a < b\r\n",
                                      b"\xef\xbb\xbfdef f(a, b):\n    return a < b\n",
                                      b"# -*- coding: latin-1 -*-\n# caf\xe9\ndef f(a, b):\n    return a < b\n"])
def test_reverting_puts_back_the_files_own_bytes_whatever_they_were_and_removes_the_rescue(tmp_path, original):
    """`dev07-2-3-sr10`: byte for byte, whatever the encoding and the line endings."""
    path, target, one = _target(tmp_path, original)
    mutant = mutation.FileRealiser({"m.py": target}, tmp_path).realise(one)
    mutant.apply()
    mutant.revert()
    assert path.read_bytes() == original and not (tmp_path / mutation.RESCUE).exists()


def test_reverting_a_mutant_that_was_never_applied_touches_nothing(tmp_path):
    path, target, one = _target(tmp_path)
    mutation.FileRealiser({"m.py": target}, tmp_path).realise(one).revert()
    assert path.read_bytes() == b"def f(a, b):\n    return a < b\n" and not (tmp_path / mutation.RESCUE).exists()


def test_a_write_that_failed_halfway_is_still_put_back(tmp_path, monkeypatch):
    path, target, one = _target(tmp_path)
    mutant = mutation.FileRealiser({"m.py": target}, tmp_path).realise(one)
    real = Path.write_text

    def dies_after_writing(self, text, *a, **k):
        real(self, text, *a, **k)
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", dies_after_writing)
    with pytest.raises(OSError):
        mutant.apply()
    monkeypatch.undo()
    mutant.revert()
    assert path.read_bytes() == b"def f(a, b):\n    return a < b\n" and not (tmp_path / mutation.RESCUE).exists()


# ---- the trial: the citing tests, in a fresh interpreter, reported test by test ----------------------------------------------


def _seen(collected=(), started=(), done=None):
    return list(collected), set(started), dict(done or {})


@pytest.mark.parametrize("seen, status, expected", [
    # ran, and none failed
    (_seen(["t::a"], ["t::a"], {"t::a": False}), 0, {}),
    # one failed
    (_seen(["t::a"], ["t::a"], {"t::a": True}), 1, {"noticed": {"t::a"}}),
    # a test id that names several is judged by all of them: any failed
    (_seen(["t::a[1]", "t::a[2]"], ["t::a[1]", "t::a[2]"], {"t::a[1]": False, "t::a[2]": True}), 1, {"noticed": {"t::a"}}),
    # and passed only when every one ran and passed
    (_seen(["t::a[1]", "t::a[2]"], ["t::a[1]", "t::a[2]"], {"t::a[1]": False, "t::a[2]": False}), 0, {}),
    # a test id with several cases is not passed on the strength of the first: one never began, so the id did not finish
    (_seen(["t::a[1]", "t::a[2]"], ["t::a[1]"], {"t::a[1]": False}), 1, {"unstarted": {"t::a"}}),
    # the run stopped once every story had its kill: what it never began is unstarted, not passed
    (_seen(["t::a", "t::b"], ["t::a"], {"t::a": False}), 1, {"unstarted": {"t::b"}}),
    # collected nothing and said so: a mutant that cannot even be imported is noticed
    (_seen(), 2, {"noticed": {"t::a"}}),
    # the interpreter itself broke part-way: what it had not finished did not pass over the mutant unmoved
    (_seen(["t::a", "t::b"], ["t::a"], {"t::a": False}), -11, {"noticed": {"t::b"}}),
])
def test_what_each_test_did_is_read_off_what_the_run_recorded(seen, status, expected):
    results = mutation._results(("t::a", "t::b") if len(seen[0]) > 1 and "t::b" in seen[0] else ("t::a",), seen, status)
    assert {k: set(v) for k, v in {"noticed": results.noticed, "unfinished": results.unfinished,
                                   "unstarted": results.unstarted}.items() if v} == expected


@pytest.mark.parametrize("seen, expected", [
    # the bound was reached while it was running — and a test never even collected had not begun
    (_seen(["t::a"], ["t::a"], {}), {"unfinished": {"t::a"}, "unstarted": {"t::b"}}),
    # and one that had not begun is unstarted, and is run again without the one that hung
    (_seen(["t::a", "t::b"], ["t::a"], {}), {"unfinished": {"t::a"}, "unstarted": {"t::b"}}),
    # a test id with several cases: the first finished and the second was running, so the id did not finish
    (_seen(["t::a[1]", "t::a[2]"], ["t::a[1]", "t::a[2]"], {"t::a[1]": False}), {"unfinished": {"t::a"}, "unstarted": {"t::b"}}),
    # a test that finished keeps its own result
    (_seen(["t::a", "t::b"], ["t::a", "t::b"], {"t::a": False}), {"unfinished": {"t::b"}}),
    (_seen(["t::a", "t::b"], ["t::a", "t::b"], {"t::a": True}), {"noticed": {"t::a"}, "unfinished": {"t::b"}}),
    # a hang before anything was collected: nothing began
    (_seen(), {"unstarted": {"t::a", "t::b"}}),
])
def test_a_run_that_reaches_its_bound_kills_only_the_tests_that_had_not_finished(seen, expected):
    results = mutation._results(("t::a", "t::b"), seen, None)
    assert {k: set(v) for k, v in {"noticed": results.noticed, "unfinished": results.unfinished,
                                   "unstarted": results.unstarted}.items() if v} == expected


@pytest.mark.parametrize("arg, nodeid, covers", [
    ("t.py::a", "t.py::a", True), ("t.py::a", "t.py::a[1]", True), ("t.py::C", "t.py::C::m", True),
    ("t.py", "t.py::a", True), ("tests", "tests/t.py::a", True), ("tests/", "tests/t.py::a", True),
    ("t.py::a", "t.py::ab", False), ("t.py::a", "t.py::b", False), ("t.py", "t.pyc::a", False),
])
def test_a_test_id_names_itself_its_cases_and_what_is_beneath_it_and_nothing_else(arg, nodeid, covers):
    assert outcomes.covers(arg, nodeid) is covers


def test_this_adapter_never_reports_how_far_a_mutant_was_reached():
    """Saying nothing is not a claim it was unreachable (`dev07-2-4-ur7`)."""
    assert mutation._results(("t::a",), _seen(["t::a"], ["t::a"], {"t::a": False}), 0).reached is None


def _sleeper(tmp_path) -> Path:
    (tmp_path / "test_slow.py").write_text("import time\n\n\ndef test_forever():\n    time.sleep(60)\n")
    return tmp_path


def test_a_run_that_does_not_finish_inside_its_bound_is_reported_as_having_none(tmp_path):
    started = time.monotonic()
    assert mutation._pytest(("test_slow.py",), _sleeper(tmp_path), bound=1.0) is None
    assert time.monotonic() - started < 30


def test_a_trial_of_no_tests_runs_none_and_never_starts_a_process(monkeypatch):
    monkeypatch.setattr(mutation.subprocess, "Popen", lambda *a, **k: pytest.fail("a process was started"))
    assert mutation.PytestTrial(Path(".")).run(None, ()) == mutate.Results()


def test_a_run_that_is_told_to_stop_stops_and_a_run_that_is_not_runs_to_its_end(tmp_path):
    (tmp_path / "test_fast.py").write_text("def test_it():\n    assert True\n")
    assert mutation._pytest(("test_fast.py",), tmp_path, stop=threading.Event()) == 0
    stop = threading.Event()
    timer = threading.Timer(1.0, stop.set)
    timer.start()
    started = time.monotonic()
    assert mutation._pytest(("test_slow.py",), _sleeper(tmp_path), stop=stop) != 0
    assert time.monotonic() - started < 30
    timer.cancel()


def test_every_citing_test_is_run_in_a_fresh_interpreter_that_cannot_keep_a_cached_original(monkeypatch, tmp_path):
    seen = {}

    class Ran:
        def __init__(self, command, **kwargs):
            seen["command"], seen["kwargs"] = command, kwargs

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(mutation.subprocess, "Popen", Ran)
    record = tmp_path / "outcomes.tsv"
    mutation._pytest(("a.py::t1", "b.py::t2"), tmp_path, outcomes=record, groups=(("a.py::t1",), ("b.py::t2",)))
    assert seen["command"][1:3] == ["-m", "pytest"] and {"a.py::t1", "b.py::t2"} <= set(seen["command"])
    assert "plumb.adapters.python.outcomes" in seen["command"]
    env = seen["kwargs"]["env"]
    assert env["PYTHONDONTWRITEBYTECODE"] == "1" and env[outcomes.OUTCOMES] == str(record)
    assert json.loads(env[outcomes.GROUPS]) == [["a.py::t1"], ["b.py::t2"]]
    assert seen["kwargs"]["cwd"] == tmp_path


# ---- the recorder, in a real pytest run ----------------------------------------------------------------------------------


def _project(tmp_path, body: str) -> Path:
    (tmp_path / "test_rec.py").write_text(body)
    return tmp_path


def _recorded(tmp_path, *args, groups=()):
    record = tmp_path / "outcomes.tsv"
    record.touch()
    status = mutation._pytest(args or ("test_rec.py",), tmp_path, outcomes=record, groups=groups)
    return status, mutation._read(record)


BODY = """import pytest

def test_ok():
    assert True

def test_bad():
    assert False

@pytest.mark.parametrize("n", [1, 2])
def test_cases(n):
    assert n < 2

@pytest.mark.skip
def test_skipped():
    assert False
"""


def test_the_recorder_writes_what_each_test_did_as_it_happens(tmp_path):
    status, (collected, started, done) = _recorded(_project(tmp_path, BODY))
    assert status == 1 and len(collected) == 5 and started == set(collected)
    assert done == {"test_rec.py::test_ok": False, "test_rec.py::test_bad": True, "test_rec.py::test_cases[1]": False,
                    "test_rec.py::test_cases[2]": True, "test_rec.py::test_skipped": False}, "a skip is not a failure"


def test_a_real_run_is_read_back_test_by_test(tmp_path):
    root = _project(tmp_path, BODY)
    ids = ("test_rec.py::test_ok", "test_rec.py::test_bad", "test_rec.py::test_cases", "test_rec.py::test_skipped")
    results = mutation.PytestTrial(root).run(None, ids)
    assert results.noticed == {"test_rec.py::test_bad", "test_rec.py::test_cases"}
    assert not results.unfinished and not results.unstarted


def test_the_run_stops_once_every_group_holds_a_test_that_failed_and_says_what_it_never_began(tmp_path):
    root = _project(tmp_path, "def test_a():\n    assert False\n\ndef test_b():\n    assert False\n\n"
                              "def test_c():\n    assert True\n")
    ids = ("test_rec.py::test_a", "test_rec.py::test_b", "test_rec.py::test_c")
    results = mutation.PytestTrial(root).run(None, ids, groups=((ids[0],), (ids[1],)))
    assert results.noticed == {ids[0], ids[1]} and results.unstarted == {ids[2]}, \
        "both groups had their kill after the second test, so the third never began"


def test_a_group_with_no_kill_keeps_the_run_going(tmp_path):
    root = _project(tmp_path, "def test_a():\n    assert False\n\ndef test_b():\n    assert True\n")
    ids = ("test_rec.py::test_a", "test_rec.py::test_b")
    results = mutation.PytestTrial(root).run(None, ids, groups=((ids[0],), (ids[1],)))
    assert results.noticed == {ids[0]} and not results.unstarted, "the second group has no kill, so test_b ran"


def test_a_test_that_errors_in_its_fixture_failed_all_the_same(tmp_path):
    root = _project(tmp_path, "import pytest\n\n@pytest.fixture\ndef broken():\n    raise RuntimeError('no')\n\n"
                              "def test_a(broken):\n    assert True\n")
    results = mutation.PytestTrial(root).run(None, ("test_rec.py::test_a",))
    assert results.noticed == {"test_rec.py::test_a"}, "a mutant that breaks setup is noticed, not passed over"


def test_a_mutant_that_cannot_be_imported_is_noticed_by_every_test(tmp_path):
    root = _project(tmp_path, "import no_such_module_anywhere\n\ndef test_a():\n    assert True\n")
    results = mutation.PytestTrial(root).run(None, ("test_rec.py::test_a",))
    assert results.noticed == {"test_rec.py::test_a"}


def test_a_site_is_numbered_by_its_file_and_never_by_what_was_asked_about():
    """The wire names a site by its file and position alone, so asking about fewer functions must not renumber them."""
    source = "def a(x):\n    return x < 1\n\n\ndef b(x):\n    if x:\n        return x > 2\n    return x\n"
    everything = py.sites(source, module="m", scope=("a", "b"), file="f.py")
    only_b = py.sites(source, module="m", scope=("b",), file="f.py")
    assert [s.position for s in everything] == list(range(len(everything))) and len(everything) == 6
    assert only_b == [s for s in everything if s.member == "m:b"] and [s.position for s in only_b] == [2, 3, 4, 5]
    mutation = Factory().mutations(only_b)[0]
    assert py.render(source, module="m", mutation=mutation) != source        # rendered by the position it was reported at
