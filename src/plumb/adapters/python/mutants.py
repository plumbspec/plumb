"""Python's half of the mutation rules (``dev07-2-3``): the sites its code has, and how it renders what a rule asks.

What a comparison, a branch and a return *become* is :mod:`plumb.core.mutate`'s to say, once, for every language. This
module is the part only Python can do. It reports the **sites** Python source holds — a comparison per operator, a
branch, a return — in the core's vocabulary, and it **renders** the instruction a rule asked of one of them by rewriting
that node in Python's own parse tree. No PIT, no mutmut, no engine to take a version on: the same principle as the
grounding tracer (``dev07-1-3``).

Nothing here runs anything, and nothing here chooses what to mutate. Which sites become mutants, in what order and
how the result is scored are the core's; whether a citing test notices is :mod:`plumb.adapters.python.mutation`.

Mutation is **scoped to named functions** (``dev07-2-1``), never to a whole file. The names are the ones the trace
already produced, so what gets mutated is the code the citing test was observed to run, and nothing else.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Iterator

from plumb.core import mutate
from plumb.core.mutate import (FLIP_COMPARISON, NEGATE_BRANCH, OPERATORS, SWAP_RETURN, Factory, Kind, Relation,
                               Returned, Site)

__all__ = ["FLIP_COMPARISON", "NEGATE_BRANCH", "SWAP_RETURN", "OPERATORS", "Mutant", "StaleSite", "MODULE_SCOPE",
           "sites", "render", "mutants", "site_count"]

#: The frame name CPython gives module-level code. A test that imports production code during the
#: traced window grounds into this, so it is a mutable scope like any other.
MODULE_SCOPE = "<module>"

#: A nested function and a nested class are separate scope units with their own qualified names,
#: so they are mutated only when separately grounded. A lambda is not — it has no frame the trace
#: names, so it belongs to the function that encloses it.
_OWN_SCOPE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

_RELATION = {
    ast.Eq: Relation.EQ, ast.NotEq: Relation.NE, ast.Lt: Relation.LT, ast.LtE: Relation.LE,
    ast.Gt: Relation.GT, ast.GtE: Relation.GE, ast.In: Relation.IN, ast.NotIn: Relation.NOT_IN,
    ast.Is: Relation.IS, ast.IsNot: Relation.IS_NOT,
}
_OPERATOR = {relation: op for op, relation in _RELATION.items()}


@dataclass(frozen=True)
class Mutant:
    """One mutated rendering of a module, and where the change was made.

    ``source`` is the whole module, not a patch: what runs a mutant is a file on disk and a
    fresh interpreter, so a mutant that cannot be written out is no mutant at all.
    """

    operator: str
    where: str
    line: int
    source: str


class StaleSite(RuntimeError):
    """The source no longer has the site a mutation was made for.

    Refused, never applied to whatever stands in its place: a mutant applied to the wrong node is a silent false result.
    """


@dataclass(frozen=True)
class _Entry:
    site: Site
    node: ast.AST
    at: int
    scope: str


# ---- the sites -----------------------------------------------------------------------------------------------------------


def sites(source: str, *, module: str, scope: tuple[str, ...], file: str) -> list[Site]:
    """Every mutable point within the named functions, in the order the source reads and in a stable one.

    The order is the only thing tying a site found in one parse to the same site in the next, and a mutant
    applied to the wrong node is a silent false result — so a site carries its position in it (``dev07-2-3-sr01``).
    The position belongs to the **file**: it counts every function's points, whichever were asked about, so a site is the
    same site however it was found and a client that holds only its file and position can name it again.
    """
    wanted = frozenset(scope)
    return [entry.site for entry in _entries(ast.parse(source), module, file) if entry.scope in wanted]


def _entries(tree: ast.Module, module: str, file: str) -> list[_Entry]:
    found: list[_Entry] = []
    for qualname, unit in _scopes(tree):
        member = f"{module}:{qualname}"
        for node in _own_nodes(unit):
            for kind, at, extra in _sites_of(node):
                found.append(_Entry(Site(kind, member, file, node.lineno, len(found), **extra), node, at, qualname))
    return found


def _sites_of(node: ast.AST) -> Iterator[tuple]:
    """``(kind, sub-position, what the site reports)`` for each mutable point in this node."""
    if isinstance(node, ast.Compare):
        for at, op in enumerate(node.ops):
            if type(op) in _RELATION:
                yield Kind.COMPARISON, at, {"relation": _RELATION[type(op)]}
    elif isinstance(node, (ast.If, ast.While)):
        # A walrus in the guard binds in the enclosing function, so negating it keeps the binding where it was:
        # Python has no guard whose binding negation takes out of scope (`dev07-2-3-sr09` is the JVM's).
        yield Kind.BRANCH, 0, {"binds": False}
    elif isinstance(node, ast.Return):
        yield Kind.RETURN, 0, {"returned": _returned(node.value)}


def _returned(value: ast.expr | None) -> Returned:
    if value is None or (isinstance(value, ast.Constant) and value.value is None):
        return Returned.NOTHING
    if isinstance(value, ast.Constant) and isinstance(value.value, bool):
        return Returned.BOOLEAN
    if _is_number(value):
        return Returned.NUMERIC
    return Returned.OTHER


def _is_number(value: ast.expr) -> bool:
    if isinstance(value, ast.UnaryOp) and isinstance(value.op, (ast.USub, ast.UAdd)):
        value = value.operand
    return (isinstance(value, ast.Constant) and isinstance(value.value, (int, float, complex))
            and not isinstance(value.value, bool))


# ---- rendering what a rule asked ---------------------------------------------------------------------------------------------


def render(source: str, *, module: str, mutation: mutate.Mutation) -> str:
    """The module with exactly one site changed as the mutation says, from a fresh parse of ``source``.

    A fresh parse each time rather than a copied tree, so a mutant can never carry a previous mutant's change:
    one mutant, one difference, or a survivor means nothing (``dev07-2-3-sr01``).
    """
    tree = ast.parse(source)
    entries = _entries(tree, module, mutation.site.file)
    position = mutation.site.position
    if position >= len(entries) or entries[position].site != mutation.site:
        raise StaleSite(f"{mutation.id} is not in the source as it stands")
    _apply(entries[position], mutation.instruction)
    return ast.unparse(ast.fix_missing_locations(tree))


def _apply(entry: _Entry, instruction: mutate.Instruction) -> None:
    node = entry.node
    if isinstance(instruction, mutate.ReplaceRelation) and isinstance(node, ast.Compare):
        node.ops[entry.at] = _OPERATOR[instruction.to]()
    elif isinstance(instruction, mutate.NegateCondition) and isinstance(node, (ast.If, ast.While)):
        node.test = ast.UnaryOp(op=ast.Not(), operand=node.test)
    elif isinstance(node, ast.Return) and isinstance(instruction, mutate.NegateValue):
        node.value = _negated(node.value)
    elif isinstance(node, ast.Return) and isinstance(instruction, mutate.NextValue):
        node.value = _next(node.value)
    elif isinstance(node, ast.Return) and isinstance(instruction, mutate.NoValue):
        node.value = ast.Constant(None)
    elif isinstance(node, ast.Return) and isinstance(instruction, mutate.SomeValue):
        node.value = ast.Constant(True)
    else:
        raise ValueError(f"Python cannot render {instruction!r} at a {type(node).__name__}")


def _negated(value: ast.expr) -> ast.expr:
    if isinstance(value, ast.Constant) and isinstance(value.value, bool):
        return ast.Constant(not value.value)
    return ast.UnaryOp(op=ast.Not(), operand=value)


def _next(value: ast.expr) -> ast.expr:
    """The next number: a literal is stepped to its successor, anything else has one added."""
    if _is_number(value):
        return ast.Constant(ast.literal_eval(value) + 1)
    return ast.BinOp(left=value, op=ast.Add(), right=ast.Constant(1))


# ---- what the rest of the adapter asks ------------------------------------------------------------------------------------------


def mutants(source: str, *, module: str, scope: tuple[str, ...]) -> Iterator[Mutant]:
    """Every mutant of ``source`` within the named functions, one site at a time: the core's rules, applied to the
    sites this module reports."""
    for one in Factory().mutations(sites(source, module=module, scope=scope, file="")):
        yield Mutant(operator=one.operator, where=one.site.member, line=one.site.line,
                     source=render(source, module=module, mutation=one))


def site_count(source: str, *, module: str, scope: tuple[str, ...]) -> int:
    """How many mutants :func:`mutants` would yield, for one parse instead of one per mutant.

    The count is what a cost estimate is made of, and an estimate that costs as much as the run
    it is estimating is not an estimate.
    """
    return len(Factory().mutations(sites(source, module=module, scope=scope, file="")))


def _scopes(tree: ast.Module) -> Iterator[tuple[str, ast.AST]]:
    """``(qualified name, node)`` for module-level code and every function under it.

    The names are built the way CPython builds ``co_qualname`` — ``Class.method``, and
    ``outer.<locals>.inner`` for a closure — because the trace reports what the *runtime* called a
    frame, and a scope this cannot name is a scope that can never be mutated.
    """
    yield MODULE_SCOPE, tree
    yield from _functions(tree, "")


def _functions(node: ast.AST, prefix: str) -> Iterator[tuple[str, ast.AST]]:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            yield from _functions(child, f"{prefix}{child.name}.")
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield f"{prefix}{child.name}", child
            yield from _functions(child, f"{prefix}{child.name}.<locals>.")
        else:
            yield from _functions(child, prefix)


def _own_nodes(unit: ast.AST) -> Iterator[ast.AST]:
    """Every node belonging to this scope unit, stopping at anything that owns its own."""
    for child in ast.iter_child_nodes(unit):
        if isinstance(child, _OWN_SCOPE):
            continue
        yield child
        yield from _own_nodes(child)
