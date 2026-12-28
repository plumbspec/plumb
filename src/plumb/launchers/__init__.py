"""Launchers: one module per language, each able to run a project's tests and to read what they cite.

A launcher is a module with two entry points, the same for every language:

    produce(config, *, pytest_args, mutation, report, tests) -> (Manifest, observation_failed)
    cited(config, *, pytest_args, report) -> list[str]

An argument that is one language's alone (``pytest_args`` is Python's) is accepted and not read by the
others, so the orchestration in :mod:`plumb.launch` asks every language the same question and knows none
of their answers. A fourth language is a module here and a line below.

Adapter parity is standing — every adapter gets every feature — and with one contract "every" is a test:
a launcher missing an entry point is a failure in ``tests/test_launchers.py``, not a function nobody wrote.
"""

from __future__ import annotations

from types import MappingProxyType

from plumb.config import DOTNET, JAVA, PYTHON
from plumb.launch import LaunchFailed
from plumb.launchers import dotnet, java, python

_BY_NAME = MappingProxyType({PYTHON: python, JAVA: java, DOTNET: dotnet})

#: The adapters there is a launcher for, in the order the config lists them.
NAMES = tuple(_BY_NAME)


def for_adapter(name: str):
    """The launcher for an adapter, or a refusal in a sentence."""
    try:
        return _BY_NAME[name]
    except KeyError:
        raise LaunchFailed(f"no adapter named {name!r}") from None
