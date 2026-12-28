"""What each test did against a mutant, written as it happens (``dev07-2-3``).

A mutation trial is a pytest process the adapter starts in the project's own interpreter. Its exit status is one bit,
and a mutant that several stories scope is run once over all of their tests, so the bit has to be taken apart: which
tests failed, which were still running when the bound was reached, which never began. This plugin is loaded into that
process (``-p plumb.adapters.python.outcomes``) and appends one line per event to the file the adapter names, flushed as
it goes — a run killed at its bound leaves what it had seen, which is the whole point of writing it incrementally.

It also does the one thing ``-x`` did for a single story, for several at once: when every group of tests the adapter
named holds a test that failed, it stops the run, because nothing more would change any story's answer.

Lines are tab-separated: ``collected<TAB>id``, ``start<TAB>id``, ``done<TAB>id<TAB>failed|passed``. A skipped test is a
test that did not fail. Standard library only, because it runs inside someone else's environment.
"""

from __future__ import annotations

import json
import os

OUTCOMES = "PLUMB_MUTATION_OUTCOMES"
GROUPS = "PLUMB_MUTATION_GROUPS"


def covers(arg: str, nodeid: str) -> bool:
    """Whether the test id the adapter was given names this collected test: itself, one of its parametrized cases, or
    one beneath it (a class, a file, a folder)."""
    arg = arg.rstrip("/")
    return nodeid == arg or nodeid.startswith((arg + "[", arg + "::", arg + "/"))


class Recorder:
    def __init__(self, path: str, groups: list):
        self._out = open(path, "a", encoding="utf-8", buffering=1)
        self._groups = groups
        self._failed: set = set()
        self._now: dict = {}
        self._session = None

    def _write(self, *fields: str) -> None:
        self._out.write("\t".join(fields) + "\n")
        self._out.flush()

    def pytest_sessionstart(self, session) -> None:
        self._session = session

    def pytest_collection_finish(self, session) -> None:
        for item in session.items:
            self._write("collected", item.nodeid)

    def pytest_runtest_logstart(self, nodeid, location) -> None:
        self._now[nodeid] = False
        self._write("start", nodeid)

    def pytest_runtest_logreport(self, report) -> None:
        if report.failed:
            self._now[report.nodeid] = True

    def pytest_runtest_logfinish(self, nodeid, location) -> None:
        failed = self._now.pop(nodeid, False)
        if failed:
            self._failed.add(nodeid)
        self._write("done", nodeid, "failed" if failed else "passed")
        if failed and self._groups and self._every_group_has_a_kill() and self._session is not None:
            # The same stop `-x` makes: the exit status stays that of a run with failures.
            self._session.shouldfail = "every story already has a test that noticed this mutant"

    def _every_group_has_a_kill(self) -> bool:
        return all(any(covers(arg, failed) for arg in group for failed in self._failed) for group in self._groups)


def pytest_configure(config) -> None:
    path = os.environ.get(OUTCOMES)
    if not path:
        return
    groups = json.loads(os.environ.get(GROUPS) or "[]")
    config.pluginmanager.register(Recorder(path, groups), "plumb-mutation-outcomes")
