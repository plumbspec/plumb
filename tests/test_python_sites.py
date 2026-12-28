"""Python's half of the mutation rules: the sites its code has, and how it renders what a rule asks (`dev07-2-3`).

`plumb.core.mutate` holds the rules and knows no language. This adapter reports the **sites** Python source has — a
comparison per operator, a branch, a return — in that module's vocabulary, and **realises** an instruction by rewriting
one node of a fresh parse. It decides nothing about what to mutate, so these tests are about two things only: that
what it reports is what the source holds, and that what it renders is what the instruction says.

The file-and-test-run half — a mutant written in place, put back byte for byte, tried by the citing tests — is tried
at the foot against a real file and a stand-in for the runner.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from plumb.adapters.python import mutants as py
from plumb.adapters.python import mutation
from plumb.core import mutate
from plumb.core.mutate import (Factory, Kind, NegateCondition, NegateValue, NextValue, NoValue, Outcome, Relation,
                               ReplaceRelation, Returned, SomeValue)

pytestmark = pytest.mark.proves("dev07-2-3", depth="unit")


def sites_of(source: str, scope=("f",)):
    return py.sites(source, module="m", scope=scope, file="m.py")


def render(source: str, which: int = 0, scope=("f",)) -> str:
    """The module's text with the `which`th mutation the rules make of it applied."""
    made = Factory().mutations(sites_of(source, scope))
    return py.render(source, module="m", scope=scope, mutation=made[which])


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
        assert len(changed_lines(source, py.render(source, module="m", scope=("f",), mutation=one))) == 1


def test_a_mutant_is_made_from_the_source_as_it_is_and_not_from_the_one_before():
    source = "def f(a, b):\n    return a < b\n"
    one = Factory().mutations(sites_of(source))[0]
    first = py.render(source, module="m", scope=("f",), mutation=one)
    assert first == py.render(source, module="m", scope=("f",), mutation=one)


def test_a_site_the_source_no_longer_has_is_refused_and_not_applied_to_whatever_stands_there():
    """A mutant applied to the wrong node is a silent false result."""
    stale = _flip(Factory().mutations(sites_of("def f(a, b):\n    return a < b\n")))
    with pytest.raises(py.StaleSite):
        py.render("def f(a, b):\n    return a <= b\n", module="m", scope=("f",), mutation=stale)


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
    one = _flip(Factory().mutations(py.sites(mutation._source(path), module="m", scope=("f",), file="m.py")))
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


# ---- the trial: the citing tests, in a fresh interpreter --------------------------------------------------------------------------


class _Ran:
    def __init__(self, code):
        self.returncode = code


def _trial(monkeypatch, outcome):
    seen = {}

    def fake(args, **kwargs):
        seen["args"], seen["kwargs"] = args, kwargs
        if isinstance(outcome, BaseException):
            raise outcome
        return _Ran(outcome)

    monkeypatch.setattr(mutation.subprocess, "run", fake)
    return seen


@pytest.mark.parametrize("returncode, expected", [(0, Outcome.SURVIVED), (1, Outcome.KILLED), (2, Outcome.KILLED)])
def test_tests_that_pass_against_a_mutant_let_it_survive_and_tests_that_fail_kill_it(monkeypatch, tmp_path, returncode, expected):
    _trial(monkeypatch, returncode)
    verdict = mutation.PytestTrial(tmp_path).run(object(), ("t.py::test_a",))
    assert verdict == mutate.Verdict(expected)


def test_a_run_that_does_not_finish_inside_its_bound_is_a_timeout(monkeypatch, tmp_path):
    _trial(monkeypatch, subprocess.TimeoutExpired("pytest", 1))
    assert mutation.PytestTrial(tmp_path).run(object(), ("t.py::test_a",)).outcome is Outcome.TIMEOUT


def test_every_citing_test_is_run_in_a_fresh_interpreter_that_cannot_keep_a_cached_original(monkeypatch, tmp_path):
    seen = _trial(monkeypatch, 0)
    mutation.PytestTrial(tmp_path).run(object(), ("a.py::t1", "b.py::t2"))
    assert seen["args"][1:3] == ["-m", "pytest"] and {"a.py::t1", "b.py::t2"} <= set(seen["args"])
    assert seen["kwargs"]["cwd"] == tmp_path and seen["kwargs"]["env"]["PYTHONDONTWRITEBYTECODE"] == "1"


def test_this_adapter_never_reports_how_far_a_mutant_was_reached(monkeypatch, tmp_path):
    """Saying nothing is not a claim it was unreachable (`dev07-2-4-ur7`)."""
    _trial(monkeypatch, 0)
    assert mutation.PytestTrial(tmp_path).run(object(), ("t.py::test_a",)).reached is None
